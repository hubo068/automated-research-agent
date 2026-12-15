"""End-to-end workbench test with deterministic external-service responses."""

import json
import os
import re
import secrets
import shutil
import subprocess
import sys
import threading
import time
import unittest
from http.cookiejar import CookieJar
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch
from urllib.error import HTTPError
from urllib.request import HTTPCookieProcessor, ProxyHandler, Request, build_opener
from uuid import uuid4

import baseline_reproduction
import guided_research
import guided_runner
import server
from runner import _OutputLines
from test_guided_dataset_preparation import FakeSFTP


SEED_TITLE = "Fixed smoothing of simulated sensor measurements"
SEED_TEXT = "Fixed smoothing computes a preset window mean of each sequence. Mean absolute error is recorded on held out signals."
RELATED_TITLE = "Rolling mean smoothing for noisy sensor measurements"
RELATED_TEXT = "The comparison method averages the trailing window of sensor measurements. Mean absolute error is recorded on held out signals."
RELATED_URL = "https://doi.org/10.1234/rolling-smoothing"
REFRESHED_TITLE = "Robust window smoothing for sensor measurements with missing samples"
REFRESHED_TEXT = "The robust method rejects missing sensor samples before smoothing. Mean absolute error is recorded on held out signals."
REFRESHED_URL = "https://doi.org/10.1234/robust-window-smoothing"
DATASET = {"name": "sensor.json", "source": "/assets/sensor.json"}
BASELINE_CODE = '''def run_baseline(data, seed):
    values = data["values"]
    width = int(BASELINE_SETTINGS["width"])
    means = [sum(values[max(0, i + 1 - width):i + 1]) / min(i + 1, width) for i in range(len(values))]
    return {"observations": means}
'''
ENTRY = '''import argparse
import json
import os
from pathlib import Path

{import_baseline}
protocol = json.loads(os.environ['RESEARCH_PROTOCOL'])
assert protocol["scoring"] == "mean"
parser = argparse.ArgumentParser()
parser.add_argument("--data-dir", required=True)
parser.add_argument("--output-dir", required=True)
args = parser.parse_args()
data = json.loads((Path(args.data_dir) / "sensor.json").read_text(encoding="utf-8"))
candidate = sum(data["values"]) / len(data["values"])
result = {{"candidate": candidate}}
{evaluate_baseline}
(Path(args.output_dir) / "metrics.json").write_text(json.dumps(result), encoding="utf-8")
for name, value in result.items():
    print("METRIC " + json.dumps({{"name": name, "value": value}}))
'''


class GuidedResearchFlowTests(unittest.TestCase):
    def setUp(self):
        self.root = Path.cwd() / (".test-guided-flow-" + uuid4().hex[:12])
        self.root.mkdir()
        # Nested dependency cache keys can take test paths beyond MAX_PATH.
        cleanup = str(self.root)
        if os.name == "nt" and not cleanup.startswith("\\\\?\\"):
            cleanup = "\\\\?\\" + cleanup
        self.addCleanup(shutil.rmtree, cleanup)
        self.workspace = server.Workspace(self.root / "workspace", seed_demo=False)
        self.addCleanup(self.workspace.close)
        self.sftp = FakeSFTP(self.root)
        self.sftp.mkdir("/assets")
        self.sftp.mkdir("/experiments")
        self.sftp.path(DATASET["source"]).write_text('{"values":[1,3,8,12]}', encoding="utf-8")
        self.server = server.LocalHTTPServer(("127.0.0.1", 0), server.Handler)
        self.server.workspace = self.workspace
        self.addCleanup(self.server.server_close)
        self.thread = threading.Thread(target=self.server.serve_forever, kwargs={"poll_interval": .05}, daemon=True)
        self.thread.start()
        self.addCleanup(self.stop_server)
        self.opener = build_opener(ProxyHandler({}), HTTPCookieProcessor(CookieJar()))
        self.request("/api/auth/setup", {"username": "guided-flow", "password": secrets.token_urlsafe(18)})
        self.request("/api/settings", {"remoteHost": "lab.example.invalid", "remoteUser": "test-researcher",
                                       "codeDir": "/experiments", "assetRoot": "/assets",
                                       "aiBaseUrl": "https://model.example.invalid/v1", "aiModel": "fixture-model",
                                       "apiKey": "fixture-only-not-a-service-token"})

    def stop_server(self):
        self.server.shutdown()
        self.thread.join(timeout=3)

    def request(self, endpoint, body=None, expected=200):
        data = None if body is None else json.dumps(body, ensure_ascii=False).encode("utf-8")
        request = Request(f"http://127.0.0.1:{self.server.server_port}{endpoint}", data,
                          {"Content-Type": "application/json"})
        try:
            response = self.opener.open(request, timeout=5)
        except HTTPError as error:
            response = error
        with response:
            result = json.load(response)
            self.assertEqual(response.status, expected, f"{endpoint}: {result}")
            return result

    def task(self, task_id):
        return next(row for row in self.request(f"/api/state?taskId={task_id}")["tasks"] if row["id"] == task_id)

    def source_editor_task(self, count=2):
        task = server.new_task(dict(title="Edit inputs", goal="Verify bindings", guided=True, mode="ssh"))
        rows = [dict(name=f"input{i}", source=f"/assets/input{i}.json") for i in range(count)]
        task.update(status="decision", guided=dict(
            stage="data_error", workflowVersion=1, datasets=rows, target=self.workspace._remote_target(),
            papers=[], analyses=[], directions=[dict(id="one", title="Verify")], selectedDirectionId="one", notes="",
            dataPreparation=dict(status="failed", total=count), datasetInspection=[{"name": "input0"}],
            executionSteps=[{"state": "success"}], codeGeneration={"scope": "old"},
            executionPlan=dict(inputs=[dict(parameter="first", alias="input0"),
                                       dict(parameter="last", alias=rows[-1]["name"])], oasisConfig="input0")))
        self.workspace.tasks[task["id"]] = task
        self.workspace._save()
        return task["id"], f"/api/tasks/{task['id']}/dataset-sources", rows

    def test_remove_selected_source_only_then_retry(self):
        tid, endpoint, rows = self.source_editor_task()
        self.workspace.workflow_inputs[tid] = {"preparedDatasets": rows}
        removal = dict(name="input0", currentSource=rows[0]["source"])
        self.request(endpoint, dict(removals=[removal]))
        g = self.task(tid)["guided"]
        self.assertEqual(g["datasets"], [rows[1]])
        self.assertEqual(g["dataPreparation"]["total"], 1)
        self.assertNotIn(tid, self.workspace.workflow_inputs)
        self.assertNotIn("codeGeneration", self.workspace.tasks[tid]["guided"])
        self.assertFalse(g.get("datasetInspection") or g.get("executionSteps"))
        self.assertEqual(g["executionPlan"]["inputs"], [dict(parameter="last", alias="input1")])
        self.assertFalse(g["executionPlan"]["oasisConfig"])
        self.assertTrue(g["canEditDatasetSources"])
        self.assertNotIn(tid, self.workspace.run_configs)
        with patch.object(self.workspace, "_dispatch") as dispatch:
            self.request(endpoint, dict(removals=[dict(name="input1", currentSource=rows[1]["source"])],
                                        additions=[dict(name="right", source="/assets/right")], retry=True))
            dispatch.assert_called_once()
        queued = self.workspace.tasks[tid]
        self.assertEqual(queued["status"], "queued")
        self.assertEqual(queued["guided"]["stage"], "data")
        self.assertEqual(queued["guided"]["datasets"], [dict(name="right", source="/assets/right")])

    def test_remove_replace_and_add_at_limit_preserves_reused_alias_mapping(self):
        tid, endpoint, rows = self.source_editor_task(16)
        self.request(endpoint, dict(removals=[dict(name="input0", currentSource=rows[0]["source"])],
                                    changes=[dict(name="input1", currentSource=rows[1]["source"], source="/assets/new")],
                                    additions=[dict(name="input0", source="/assets/right")]))
        g = self.task(tid)["guided"]
        self.assertEqual(len(g["datasets"]), 16)
        self.assertEqual(g["datasets"][0]["source"], "/assets/new")
        self.assertEqual(g["datasets"][-1], dict(name="input0", source="/assets/right"))
        self.assertEqual(g["executionPlan"]["oasisConfig"], "input0")
        self.assertEqual(len(g["executionPlan"]["inputs"]), 2)

    def test_invalid_source_removals_are_atomic(self):
        tid, endpoint, rows = self.source_editor_task()
        a, b = [dict(name=r["name"], currentSource=r["source"]) for r in rows]
        for body in (dict(removals=[a, b]), dict(removals=[a, a]), dict(removals=[dict(a, currentSource="/stale")]),
                     dict(removals=[dict(a, name="missing")]), dict(removals=[a], changes=[dict(a, source="/other")]),
                     dict(removals=[a], additions=[dict(name="INPUT1", source="/other")]), dict(removals="input0"),
                     dict(removals=[None]), dict(removals=[a], retry="true")):
            with self.subTest(body=body):
                self.request(endpoint, body, expected=400)
                self.assertEqual(self.task(tid)["guided"]["datasets"], rows)
                self.assertNotIn(tid, self.workspace.run_configs)
        self.workspace.tasks[tid]["status"] = "running"
        self.request(endpoint, dict(removals=[a]), expected=400)
        self.assertEqual(self.workspace.tasks[tid]["guided"]["datasets"], rows)

    def wait(self, task_id, predicate):
        deadline = time.monotonic() + 12
        while time.monotonic() < deadline:
            state = self.task(task_id)
            if predicate(state):
                return state
            self.assertNotIn(state["status"], {"guided_error", "failed", "stopped"}, state.get("logs"))
            time.sleep(.03)
        self.fail(f"Workflow did not reach expected state: {state['status']}, {state['guided']['stage']}, {state['logs'][-6:]}")

    def remote_operation(self, _settings, emit, stop, deadline, operation, _label, **_):
        return operation(SimpleNamespace(open_sftp=lambda: self.sftp), emit, stop, deadline)

    def remote_run(self, _client, command, emit, _stop, deadline):
        """Map the deployed POSIX paths onto the fixture and run the generated code."""
        launcher = re.search(r"(/experiments/r-[0-9a-f]+/attempt-[0-9]+-[0-9a-f]+/\.research-launcher\.py)", command)
        self.assertIsNotNone(launcher)
        remote_run = launcher[1].rsplit("/", 1)[0]
        local_run = self.sftp.path(remote_run)
        self.assertTrue(self.sftp.path(launcher[1]).is_file())
        config = json.loads((local_run / ".research-config.json").read_text(encoding="utf-8"))
        self.assertEqual(config["workflow"]["plan"]["mode"], "single")
        marker = re.search(r"RESEARCH_GPU_[0-9a-f]+", command)
        self.assertIsNotNone(marker)
        emit({"kind": "log", "message": marker[0] + ' {"kind":"allocation","gpu":null}'})
        data_dir, output_dir = local_run / "data", local_run / "output"
        data_dir.mkdir()
        output_dir.mkdir()
        for dataset in config["datasets"]:
            shutil.copyfile(self.sftp.path(dataset["source"]), data_dir / dataset["name"])
        event = {"outputPath": remote_run + "/output"}
        emit({"kind": "log", "message": config["workflow"]["eventMarker"] + json.dumps(event)})
        emit({"kind": "log", "message": guided_runner.RUN_MARKER})
        entry = local_run / "src" / "experiment.py"
        # Emulate the remote interpreter's script directory even under the Windows embedded runtime.
        bootstrap = ("import os, runpy, sys; sys.argv.pop(0); entry = sys.argv[0]; "
                     "sys.path.insert(0, os.path.dirname(entry)); runpy.run_path(entry, run_name='__main__')")
        result = subprocess.run([sys.executable, "-B", "-u", "-c", bootstrap, str(entry), "--data-dir", str(data_dir), "--output-dir",
                                 str(output_dir)], cwd=entry.parent, capture_output=True,
                                env={**os.environ, **config["runEnvironment"]},
                                timeout=max(1, min(8, deadline - time.monotonic())))
        for chunk, level in ((result.stdout, "info"), (result.stderr, "warning")):
            lines = _OutputLines(emit, level)
            lines.push(chunk)
            lines.flush()
        return result.returncode

    def model(self, _task, _settings, prompt, payload, **_):
        if "evidenceType" in payload:
            submitted = payload["paperTitle"] == SEED_TITLE
            phrase = SEED_TEXT.split(". ")[0] if submitted else RELATED_TEXT.split(". ")[0]
            self.assertIn(phrase, payload["text"])
            return {
                "methods": [{"value": "Fixed sensor smoothing" if submitted else "Rolling sensor smoothing", "quote": phrase}],
                "metrics": [{"value": "Mean absolute error", "quote": "Mean absolute error is recorded on held out signals"}],
            }
        if "analyses" in payload:
            papers = {paper["title"]: paper["paperId"] for paper in payload["analyses"]}
            self.assertEqual(set(papers), {SEED_TITLE, RELATED_TITLE})
            return {"directions": [{"paperId": papers[SEED_TITLE], "paperIds": list(papers.values()),
                                    "title": idea, "paperTitle": f"Signal evaluation of {idea}", "keywords": ["smoothing"],
                                    "novelty": "Compare the fixed and rolling assumptions with a common dataset.",
                                    "feasibility": "Run a single-process test using the prepared observations.",
                                    "experiment": "Evaluate the candidate with the original data and a matched reference.",
                                    "datasetQueries": ["sensor dataset"]}
                                   for idea in ("Adaptive smoothing", "Grouped smoothing", "Robust smoothing")]}
        if "dependencyContext" in payload:
            self.assertTrue(payload["datasetInspection"])
            self.assertIn("sensor.json", str(payload["currentInputs"]))
            self.assertEqual(payload["requiredInputs"], [])
            return {"requirements": [], "pilot": False}
        if "referenceTitle" in payload:
            self.assertEqual(payload["referenceTitle"], RELATED_TITLE)
            if not payload["confirmedSettings"]:
                return {"status": "needs_confirmation", "assumptions": [
                    {"id": "width", "kind": "threshold", "label": "Window width", "detail": "Width is not reported.",
                     "options": [{"value": 2, "label": "Two points", "detail": "Use the short calibration window."}]},
                ]}
            self.assertEqual(payload["confirmedSettings"][0]["value"], 2)
            return {"status": "ready", "assumptions": [], "content": BASELINE_CODE,
                    "evidence": RELATED_TEXT.split(". ")[0], "requirements": [],
                    "contract": "Read values and report trailing-window means."}
        if "required" in payload:
            self.assertIn("scoring", payload["required"])
            return {"parameters": [{"key": "scoring", "value": "mean"}]}
        if "targetFile" in payload:
            self.assertEqual(payload["frozenProtocol"]["parameters"], {"scoring": "mean"})
            with_baseline = "publishedBaseline" in payload
            comparison = ('reference = run_baseline(data, 0)["observations"]\n'
                          'result["baseline"] = sum(reference) / len(reference)')
            return {"path": "experiment.py", "content": ENTRY.format(
                import_baseline="from baseline import run_baseline" if with_baseline else "",
                evaluate_baseline=comparison if with_baseline else "")}
        if "只规划文件结构" in prompt:
            return {"summary": "Read the authorized sensor fixture and report measured scores.", "requirements": [],
                    "files": [{"path": "experiment.py", "role": "Evaluate the methods.",
                               "contract": "Accept --data-dir and --output-dir."}]}
        self.fail(f"Unexpected model call: {prompt[:120]}")

    def locate_baseline(self, paper, analysis, **_):
        self.assertEqual(paper["title"], RELATED_TITLE)
        self.assertEqual(analysis["paperId"], paper["id"])
        return {"documents": [{"kind": "paper", "source": RELATED_URL, "pages": [{"page": 1, "text": RELATED_TEXT}]}],
                "repositories": [], "code": [], "warnings": []}

    def provider_response(self, url, _deadline, kind, **_):
        if kind == "json" and url.startswith("https://api.crossref.org/works?"):
            self.assertIn("sensor", url)
            self.assertNotIn("Mean+absolute", url)
            return url, json.dumps({"message": {"items": [
                {"type": "journal-article", "title": [RELATED_TITLE], "DOI": "10.1234/rolling-smoothing",
                 "abstract": f"<jats:p>{RELATED_TEXT}</jats:p>"},
                {"type": "journal-article", "title": [SEED_TITLE], "DOI": "10.1234/same-seed",
                 "abstract": SEED_TEXT},
            ]}})
        if kind == "xml" and url.startswith("https://export.arxiv.org/api/query?"):
            return url, '<feed xmlns="http://www.w3.org/2005/Atom"/>'
        if kind == "json" and url.startswith("https://www.ebi.ac.uk/europepmc/"):
            return url, '{"resultList":{"result":[]}}'
        self.fail(f"Unexpected literature provider request: {url}")

    def run_route(self, reproduce):
        task_id = self.request("/api/tasks", {"guided": True, "title": "Sensor method study", "gpuRequest": {"mode": "cpu"},
                               "budgetMinutes": 1, "papers": [{"title": SEED_TITLE, "excerpt": SEED_TEXT}]}, 201)["id"]
        task = self.wait(task_id, lambda row: row["status"] == "direction")
        guided = task["guided"]
        self.assertEqual(len(guided["directions"]), 3)
        self.assertEqual(len(guided["analyses"]), 2)
        self.assertEqual(guided["literatureDiscovery"]["count"], 1)
        related, = (paper for paper in guided["papers"] if paper["origin"] == "discovered")
        self.assertEqual(related["discovery"]["provider"], "Crossref")
        self.assertEqual(related["url"], RELATED_URL)
        self.assertEqual(related["discovery"]["rank"], 1)
        self.assertIn(RELATED_TEXT.split(". ")[0], related["abstract"])
        related_id = related["id"]
        chosen = guided["directions"][0]
        self.assertIn(related_id, chosen["referencePaperIds"])
        self.assertNotEqual(chosen["referencePaperId"], related_id)
        endpoint = f"/api/tasks/{task_id}"
        if reproduce:
            self.assertTrue(guided["canRefreshRelatedLiterature"])
            self.assertEqual(self.request(endpoint + "/literature-discovery", {}), {"status": "searching"})
            refreshed = self.wait(task_id, lambda row: row["guided"]["literatureDiscovery"].get("results")
                                  and row["guided"]["literatureDiscovery"]["status"] != "searching")["guided"]
            preview, = refreshed["literatureDiscovery"]["results"]
            self.assertEqual((preview["url"], preview["discovery"]["rank"]), (RELATED_URL, 1))
            self.assertNotIn("discoveredEvidence", preview)
            self.assertEqual(refreshed["directions"], guided["directions"])
            self.assertEqual(refreshed["papers"], guided["papers"])
        selected = {"directionId": chosen["id"], "datasets": [DATASET]}
        self.request(endpoint + "/direction", dict(selected, baselinePaperId="unrelated-paper"), 400)
        self.request(endpoint + "/direction", dict(selected, baselinePaperId=related_id if reproduce else ""))
        if reproduce:
            review = self.wait(task_id, lambda row: row["guided"]["stage"] == "baseline_review"
                               and row["status"] == "decision")
            receipt = review["guided"]["baselineReproduction"]
            self.assertEqual(receipt["status"], "needs_confirmation", receipt)
            self.assertEqual([row["id"] for row in receipt["assumptions"]], ["width"])
            self.request(endpoint + "/baseline", {"action": "confirm", "finishedAt": receipt["finishedAt"],
                                                  "values": [{"id": "width", "value": 2}]})
        draft = self.wait(task_id, lambda row: row["guided"]["stage"] == "protocol_review"
                          and row["status"] == "decision")
        self.assertTrue(draft["guided"]["canManageProtocol"])
        self.assertFalse(draft["guided"].get("design"))
        self.request(endpoint + "/protocol", {"action": "confirm", "confirmed": True,
                     "id": draft["guided"]["experimentProtocol"]["id"], "values": {"scoring": "mean"}})
        ready = self.wait(task_id, lambda row: row["guided"]["stage"] == "candidate_review"
                          and row["status"] == "decision")
        guided = ready["guided"]
        self.assertEqual(guided["experimentProtocol"]["status"], "frozen")
        self.assertEqual(guided["baselineSelection"], {"mode": "reproduce" if reproduce else "skip",
                                                      "paperId": related_id if reproduce else ""})
        self.assertEqual(guided["dataPreparation"]["status"], "ready")
        self.assertTrue(guided["datasetInspection"])
        self.assertEqual(guided["baselineReproduction"]["status"], "ready" if reproduce else "skipped")
        self.assertEqual("baseline.py" in {item["path"] for item in guided["design"]["files"]}, reproduce)
        self.assertEqual(ready["metrics"], [])
        self.request(endpoint + "/candidate", {"action": "run"})
        completed = self.wait(task_id, lambda row: row["status"] == "completed")
        scores = {item["name"]: item["value"] for item in completed["metrics"]}
        expected = {"candidate": 6.0}
        if reproduce:
            expected["baseline"] = 4.625
        self.assertEqual(scores, expected)
        output_path = self.sftp.path(completed["guided"]["remoteOutputPath"]) / "metrics.json"
        self.assertEqual(json.loads(output_path.read_text(encoding="utf-8")), expected)

    def test_discover_select_and_run_with_and_without_reproduction(self):
        environment = {"pythonExecutable": "/usr/bin/python3", "pythonVersion": "3.13", "gpus": []}
        with (patch.object(guided_research, "_read_public", side_effect=self.provider_response) as search,
              patch.object(guided_research, "_ask", side_effect=self.model),
              patch.object(baseline_reproduction, "collect_baseline_materials", side_effect=self.locate_baseline) as baseline,
              patch.object(guided_runner, "_protected_ssh", side_effect=self.remote_operation),
              patch.object(guided_runner, "_select_python", return_value=environment),
              patch.object(guided_runner, "_stream_ssh", side_effect=self.remote_run) as run):
            self.run_route(True)
            self.run_route(False)
        self.assertEqual(sum(call.args[0].startswith("https://api.crossref.org/works?") for call in search.call_args_list), 3)
        self.assertEqual(baseline.call_count, 2)
        self.assertTrue(all(call.kwargs["github"] is self.workspace.github for call in baseline.call_args_list))
        self.assertEqual(run.call_count, 2)
        saved = json.loads(self.workspace.path.read_text(encoding="utf-8"))["tasks"]
        self.assertEqual({row["guided"]["baselineSelection"]["mode"]: row["status"] for row in saved},
                         {"reproduce": "completed", "skip": "completed"})

    def test_regenerate_directions_after_refresh_preserves_old_results_until_success(self):
        ideas = "Prioritize robustness to missing sensor samples."
        reading_new = threading.Event()
        release_model = threading.Event()
        self.addCleanup(release_model.set)
        refreshed_search = False
        fail_analysis = True
        proposal_count = 1

        def provider(url, deadline, kind, **kwargs):
            if refreshed_search and url.startswith("https://api.crossref.org/works?"):
                return url, json.dumps({"message": {"items": [
                    {"type": "journal-article", "title": [REFRESHED_TITLE], "DOI": "10.1234/robust-window-smoothing",
                     "abstract": f"<jats:p>{REFRESHED_TEXT}</jats:p>"},
                ]}})
            return self.provider_response(url, deadline, kind, **kwargs)

        def model(task, settings, prompt, payload, **kwargs):
            self.assertEqual(payload["project"]["context"], ideas)
            if payload.get("paperTitle") == REFRESHED_TITLE:
                self.assertIn(REFRESHED_TEXT, payload["text"])
                reading_new.set()
                self.assertTrue(release_model.wait(5), "regeneration test did not release the model call")
                if fail_analysis:
                    raise ValueError("Test model did not finish the new paper analysis.")
                return {"methods": [{"value": "Robust smoothing", "quote": REFRESHED_TEXT.split(". ")[0]}]}
            if refreshed_search and "analyses" in payload:
                papers = {paper["title"]: paper["paperId"] for paper in payload["analyses"]}
                self.assertIn(SEED_TITLE, papers)
                self.assertIn(REFRESHED_TITLE, papers)
                return {"coverageNote": "Only one focused direction in this response." if proposal_count == 1 else "",
                        "directions": [
                    {"paperId": papers[REFRESHED_TITLE], "paperIds": [papers[SEED_TITLE], papers[REFRESHED_TITLE]],
                     "title": f"Missing sensor experiment {number}", "paperTitle": f"Robust comparison {number}",
                     "keywords": ["smoothing"], "novelty": "Reject missing samples before filtering.",
                     "feasibility": "Use public sensor data.", "experiment": "Use paired comparisons."}
                    for number in range(proposal_count)
                ]}
            return self.model(task, settings, prompt, payload, **kwargs)

        environment = {"pythonExecutable": "/usr/bin/python3", "pythonVersion": "3.13", "gpus": []}
        with (patch.object(guided_research, "_read_public", side_effect=provider),
              patch.object(guided_research, "_ask", side_effect=model),
              patch.object(guided_runner, "_protected_ssh", side_effect=self.remote_operation),
              patch.object(guided_runner, "_select_python", return_value=environment)):
            task_id = self.request("/api/tasks", {"guided": True, "title": "Sensor method study", "ideas": ideas,
                                   "gpuRequest": {"mode": "cpu"},
                                   "papers": [{"title": SEED_TITLE, "excerpt": SEED_TEXT}]}, 201)["id"]
            endpoint = f"/api/tasks/{task_id}"
            regenerate = endpoint + "/directions-regenerate"
            refresh = endpoint + "/literature-discovery"
            original = self.wait(task_id, lambda row: row["status"] == "direction")["guided"]
            self.assertFalse(original["canRegenerateDirections"])
            self.request(regenerate, {}, 400)

            refreshed_search = True
            self.request(refresh, {})
            refreshed = self.wait(task_id, lambda row: row["guided"]["canRegenerateDirections"])["guided"]
            preview, = refreshed["literatureDiscovery"]["results"]
            self.assertEqual(preview["url"], REFRESHED_URL)
            self.assertNotIn("discoveredEvidence", preview)
            self.assertNotIn("analysisSources", refreshed["literatureDiscovery"])
            self.assertEqual(refreshed["directions"], original["directions"])
            self.request(regenerate, {})
            try:
                self.assertTrue(reading_new.wait(5), "new paper was not passed to the model")
                pending = self.task(task_id)["guided"]
                self.assertEqual(pending["directionRegeneration"]["status"], "running")
                self.assertEqual(pending["directions"], original["directions"])
                self.request(refresh, {}, 400)
                self.request(endpoint + "/direction", {"directionId": original["directions"][0]["id"],
                                                        "datasets": [DATASET]}, 400)
            finally:
                release_model.set()
            failed = self.wait(task_id, lambda row: row["guided"]["directionRegeneration"]["status"] == "error")["guided"]
            self.assertEqual(failed["directions"], original["directions"])
            self.assertEqual(failed["papers"], original["papers"])
            self.assertEqual(failed["analyses"], original["analyses"])
            self.assertTrue(failed["canRegenerateDirections"])

            fail_analysis = False
            self.request(regenerate, {})
            insufficient = self.wait(task_id, lambda row: row["guided"]["directionRegeneration"]["status"] == "error")["guided"]
            self.assertEqual(insufficient["directions"], original["directions"])

            proposal_count = 3
            self.request(regenerate, {})
            done = self.wait(task_id, lambda row: row["guided"]["directionRegeneration"]["status"] == "ready")["guided"]
            related, = (paper for paper in done["papers"] if paper["url"] == REFRESHED_URL)
            self.assertEqual(len(done["directions"]), 3)
            self.assertTrue(all(point["referencePaperId"] == related["id"] for point in done["directions"]))
            self.assertTrue(all(point["id"] not in {old["id"] for old in original["directions"]}
                                for point in done["directions"]))
            self.assertIn(related["id"], {analysis["paperId"] for analysis in done["analyses"]})
            with patch.object(self.workspace, "_dispatch"):
                self.request(endpoint + "/direction", {"directionId": done["directions"][0]["id"],
                                                        "datasets": [DATASET], "baselinePaperId": related["id"]})
                self.assertFalse(self.task(task_id)["guided"]["canRegenerateDirections"])
                self.request(regenerate, {}, 400)
