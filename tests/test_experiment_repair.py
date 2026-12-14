import json
import os
from pathlib import Path
import secrets
import shlex
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from http.server import BaseHTTPRequestHandler, HTTPServer
from http.cookiejar import CookieJar
from types import SimpleNamespace
from unittest.mock import patch
from urllib.request import build_opener, HTTPCookieProcessor, ProxyHandler, Request

import experiment_repair as repair
import guided_runner
import server
from test_guided_dataset_preparation import FakeSFTP

NAMES = {"qwen3_embedding_06b": "Qwen/Qwen3-Embedding-0.6B", "qwen3_vl_8b_instruct": "Qwen/Qwen3-VL-8B-Instruct"}
MESSAGE = json.dumps(
    {
        "requirements": [
            {
                "role": "model",
                "label": alias,
                "alias": alias,
                "detail": "需要指定版本的 config.json 和本地 safetensors 权重",
                "stage": "freeze",
            }
            for alias in NAMES
        ],
        "routes": [],
    },
    ensure_ascii=False,
)
# A minimal reproduction, not the researcher's private generated code.
ENTRY = (
    """import argparse
from pathlib import Path
import os, json
p = argparse.ArgumentParser()
p.add_argument("--data-dir")
p.add_argument("--output-dir")
args = p.parse_args()
seed = 42
for alias in ("qwen3_embedding_06b", "qwen3_vl_8b_instruct"):
    model = Path(json.loads(os.environ["RESEARCH_MODEL_PATHS"])[alias])
    if not (model / "config.json").is_file() or not (model / "model.safetensors").is_file():
        print("Experiment blocked: " + %r)
        raise SystemExit(69)
print("two model checks complete")
"""
    % MESSAGE
)


def patch_reply(fixes):
    return {
        "diagnosis": "入口仅检查单文件权重。",
        "decision": "repair",
        "reason": "兼容分片权重。",
        "fixIds": [f["id"] for f in fixes if f["kind"] == "weight_shards"],
        "edits": [],
    }


class ExperimentRepairTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory(dir=Path.cwd(), prefix=".repair-test-")
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.sftp = FakeSFTP(self.root)
        self.sftp.mkdir("/experiments")
        self.sftp.mkdir("/assets")
        for i, name in enumerate(NAMES):
            folder = self.sftp.path("/assets/" + name)
            folder.mkdir()
            (folder / "config.json").write_text("{}", encoding="utf8")
            shards = ["model.safetensors"] if not i else ["a.safetensors", "b.safetensors"]
            if i:
                (folder / "model.safetensors.index.json").write_text(
                    json.dumps({"weight_map": dict(enumerate(shards))})
                )
            for shard in shards:
                (folder / shard).write_bytes((2).to_bytes(8, "little") + b"{}fixture")
        self.ws = server.Workspace(self.root / "state", seed_demo=False)
        self.addCleanup(self.ws.close)
        self.ws.settings.update(
            remoteHost="lab.example.org", remoteUser="researcher", codeDir="/experiments", assetRoot="/assets"
        )
        self.service = self.ws.save_ai_service(
            dict(
                name="Test repair service",
                aiModel="test-model",
                aiBaseUrl="http://127.0.0.1:1/v1",
                apiKey="local-test-key",
            )
        )
        self.ws.save_ai_service(
            dict(
                name="Other service",
                aiModel="wrong-default",
                aiBaseUrl="http://127.0.0.1:1/v1",
                apiKey="unused-fake-key",
                makeDefault=True,
            )
        )
        task = server.new_task(
            dict(title="OVO-Bench", goal="Compare models", mode="ssh", guided=True, evaluationMode="open")
        )
        task.update(
            status="decision",
            attempt=2,
            plan=[{"title": "Compare models"}],
            gpuRequest={"mode": "cpu", "uuid": ""},
            aiServiceId=self.service["id"],
            lastRunExitCode=69,
        )
        self.design = {"files": [dict(path="experiment.py", content=ENTRY)], "requirements": []}
        task["guided"] = dict(
            workflowVersion=1,
            stage="finished",
            selectedDirectionId="chosen",
            environmentNotes="",
            environment={},
            papers=[],
            analyses=[],
            notes="",
            design=self.design,
            baselineReproduction={"status": "skipped"},
            directions=[{"id": "chosen"}],
            target=self.ws._remote_target(),
            datasets=[dict(name="ovo_bench_new.json", source="/assets/q.json")],
            executionBlocker={"attempt": 2, "step": "run", "message": MESSAGE},
        )
        server._capture_input_requirements(task["guided"], MESSAGE, "run")
        task["guided"]["baselineReproduction"]["scope"] = server._workflow_baseline_scope(task["guided"], [], [])
        task["decision"] = server.decision_for(task, "实验输入前置检查未通过（退出码 69）。")
        self.id = task["id"]
        self.ws.tasks[self.id] = task
        self.ws._save()
        self.runs = []
        self.resources = [
            dict(
                id=alias,
                kind="model",
                repoId=repo,
                label=alias,
                entry="",
                revision="a" * 40,
                aliasFromContract=True,
                stage="freeze",
                requirementId=r["id"],
            )
            for (alias, repo), r in zip(NAMES.items(), task["guided"]["inputRequirements"]["requirements"])
        ]
        self.settings = self.ws._task_settings(task)
        self.settings.update(
            taskId=self.id,
            attempt=2,
            gpuRequest=task["gpuRequest"],
            preparedDatasets=task["guided"]["datasets"],
            preparedResources=[],
            workflowApprovedDesign=server._workflow_design_identity(self.design),
        )

    @property
    def task(self):
        return self.ws.tasks[self.id]

    @property
    def guided(self):
        return self.task["guided"]

    def check(self, settings, rows, *args, **kwargs):
        for row in rows:
            row.update(
                status="ready",
                serverPath="/assets/" + row["aliases"][0],
                revision="a" * 40,
                load="CPU 离线加载通过",
            )
        return rows

    def ssh(self, settings, send, stop, until, operation, *args, **kwargs):
        return operation(SimpleNamespace(open_sftp=lambda: self.sftp), send, stop, until)

    def probe(self, client, command, emit, abort, until):
        args = shlex.split(command)
        payload = self.sftp.path(args[-1])
        data = json.loads(payload.read_text(encoding="utf8"))
        data["paths"] = {k: str(self.sftp.path(v)) for k, v in data["paths"].items()}
        payload.write_text(json.dumps(data), encoding="utf8")
        result = subprocess.run(
            [sys.executable, "-I", "-B", "-c", args[-2], str(payload)], capture_output=True, text=True, timeout=10
        )
        for line in result.stdout.splitlines():
            emit({"kind": "log", "message": line})
        return result.returncode

    def launch(self, client, command, emit, abort, until):
        candidates = self.sftp.path("/experiments").glob("r-*/attempt-*/.research-config.json")
        config = next(
            path
            for path in candidates
            if path not in self.runs and path.parent.name != getattr(self, "failed_run", None)
        )
        self.runs.append(config)
        doc = json.loads(config.read_text(encoding="utf8"))
        env = doc["runEnvironment"]
        mapping = json.loads(env["RESEARCH_MODEL_PATHS"])
        env["RESEARCH_MODEL_PATHS"] = json.dumps({k: str(self.sftp.path(v)) for k, v in mapping.items()})
        emit({"kind": "log", "message": emit.__self__.marker + '{"kind":"allocation","gpu":null}'})
        emit({"kind": "log", "message": guided_runner.RUN_MARKER})
        entry = config.parent / "src" / "experiment.py"
        # The Windows embedded interpreter omits the script directory from sys.path.
        bootstrap = (
            "import os, runpy, sys; sys.argv.pop(0); entry = sys.argv[0]; "
            "sys.path.insert(0, os.path.dirname(entry)); runpy.run_path(entry, run_name='__main__')"
        )
        result = subprocess.run(
            [
                sys.executable,
                "-B",
                "-c",
                bootstrap,
                str(entry),
                "--data-dir",
                str(self.root / "assets"),
                "--output-dir",
                str(config.parent / "output"),
            ],
            cwd=config.parent / "src",
            env=dict(os.environ, PYTHONIOENCODING="utf-8", **env),
            capture_output=True,
            encoding="utf8",
            timeout=10,
        )
        for line in (result.stdout + result.stderr).splitlines():
            emit({"kind": "log", "message": line})
        return result.returncode

    def install_transport(self):
        for target, name, fn in [
            (server, "prepare_guided_datasets", lambda *a, **kw: (self.guided["datasets"], [])),
            (self.ws, "_resolve_guided_resources", lambda *a, **kw: (self.resources, [])),
            (server, "prepare_guided_models", self.check),
            (repair, "_stream_ssh", self.probe),
            (guided_runner, "_stream_ssh", self.launch),
            (repair, "_protected_ssh", self.ssh),
            (guided_runner, "_protected_ssh", self.ssh),
            (repair, "_select_python", lambda *a: {"pythonExecutable": "/usr/bin/python3"}),
            (guided_runner, "_select_python", lambda *a: {"pythonExecutable": "/usr/bin/python3"}),
        ]:
            item = patch.object(target, name, fn)
            item.start()
            self.addCleanup(item.stop)

    def action(self, name):
        return self.ws.update_experiment_repair(
            self.id,
            dict(
                action=name,
                attempt=self.task["attempt"],
                repairId=self.guided.get("experimentRepair", {}).get("id", ""),
            ),
        )

    def wait(self):
        deadline = time.monotonic() + 15
        while time.monotonic() < deadline:
            with self.ws.lock:
                if self.id not in self.ws.workers and self.task["status"] != "queued":
                    return
            time.sleep(0.025)
        self.fail(self.task.get("phase"))

    def test_old_task_uses_selected_service_checks_files_and_resumes(self):
        self.ws.close()
        self.ws = server.Workspace(self.root / "state", seed_demo=False)
        self.addCleanup(self.ws.close)
        self.install_transport()
        # Match the five mounted inputs, including the duplicate binding merged by v50.
        self.resources.append(dict(self.resources[1], requirementId="extra-model", stage="run"))
        for name, kind in (("ovo_bench_src_videos", "video"), ("ovo_bench_official_scorer", "scorer")):
            self.resources.append(
                dict(
                    id=name,
                    kind=kind,
                    label=name,
                    revision="b" * 40,
                    entry="",
                    aliasFromContract=True,
                    requirementId="req-" + name,
                    stage="freeze",
                )
            )

        def bound(settings, resources, *args, **kwargs):
            return [
                dict(
                    id=row["id"],
                    kind=row["kind"],
                    path="/assets/" + row["id"],
                    shape="directory",
                    reusedFiles=1,
                    downloadedFiles=0,
                    stage="freeze",
                )
                for row in resources
            ], []

        managed = patch.object(server, "prepare_guided_resources", side_effect=bound)
        managed.start()
        self.addCleanup(managed.stop)
        calls = []

        class Endpoint(BaseHTTPRequestHandler):
            def log_message(self, *a):
                pass

            def do_POST(self):
                data = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
                payload = json.loads(data["messages"][1]["content"])
                calls.append((self.path, self.headers["Authorization"], data["model"], payload))
                answer = patch_reply(payload["fixes"])
                raw = json.dumps(
                    {"choices": [{"message": {"content": json.dumps(answer)}, "finish_reason": "stop"}]}
                ).encode()
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(raw)))
                self.end_headers()
                self.wfile.write(raw)

        http = HTTPServer(("127.0.0.1", 0), Endpoint)
        self.addCleanup(http.server_close)
        threading.Thread(target=http.serve_forever, daemon=True).start()
        self.addCleanup(http.shutdown)
        self.ws.save_ai_service(
            {"aiBaseUrl": f"http://127.0.0.1:{http.server_port}/v1", "apiKey": "local-test-key"},
            self.service["id"],
        )
        workbench = server.LocalHTTPServer(("127.0.0.1", 0), server.Handler)
        workbench.workspace = self.ws
        self.addCleanup(workbench.server_close)
        threading.Thread(target=workbench.serve_forever, args=(0.05,), daemon=True).start()
        self.addCleanup(workbench.shutdown)
        client = build_opener(ProxyHandler({}), HTTPCookieProcessor(CookieJar()))

        def request(path, body=None):
            url = f"http://127.0.0.1:{workbench.server_port}" + path
            payload = None if body is None else json.dumps(body).encode()
            with client.open(Request(url, payload, {"Content-Type": "application/json"}), timeout=5) as result:
                return json.load(result)

        request("/api/auth/setup", {"username": "repair-test", "password": secrets.token_urlsafe(18)})
        detail = request(f"/api/state?taskId={self.id}")["tasks"][0]
        self.assertIn("start", detail["guided"]["repairActions"])
        endpoint = f"/api/tasks/{self.id}/repair"
        request(endpoint, {"action": "start", "attempt": detail["attempt"], "repairId": ""})
        self.wait()
        state = self.guided["experimentRepair"]
        self.assertEqual(state["status"], "success", (state, self.task["logs"][-4:]))
        self.assertEqual(self.task["attempt"], 2)
        self.assertEqual(self.task["lastRunExitCode"], 0)
        self.assertEqual(len(self.runs), 1)
        deployed = json.loads(self.runs[0].read_text(encoding="utf8"))
        self.assertCountEqual(
            [d["name"] for d in deployed["datasets"]],
            ["ovo_bench_new.json", "ovo_bench_src_videos", "ovo_bench_official_scorer", *NAMES],
        )
        self.assertEqual(
            json.loads(deployed["runEnvironment"]["RESEARCH_MODEL_REVISIONS"])["qwen3_embedding_06b"], "a" * 40
        )
        self.assertEqual(len(calls), 1)
        self.assertEqual(calls[0][:3], ("/v1/chat/completions", "Bearer local-test-key", "test-model"))
        self.assertEqual(calls[0][3]["verified"]["qwen3_vl_8b_instruct"]["verifiedWeightFiles"], 2)
        self.assertNotIn("local-test-key", json.dumps(calls[0][3]))
        self.assertNotIn("local-test-key", json.dumps(state))
        self.assertIn("weights_present", state["history"][0]["diff"])
        self.assertEqual(state["history"][0]["checks"], dict(zip(NAMES, [1, 2])))
        self.assertIn("seed = 42", self.guided["design"]["files"][0]["content"])
        self.assertEqual(self.guided["repairOriginal"]["design"], self.design)
        public = request(f"/api/state?taskId={self.id}")["tasks"][0]["guided"]
        self.assertNotIn("repairOriginal", public)
        self.assertIn("rollback", public["repairActions"])
        request(endpoint, {"action": "rollback", "attempt": 2, "repairId": public["experimentRepair"]["id"]})
        self.assertEqual(self.guided["design"], self.design)
        self.assertEqual(self.guided["stage"], "candidate_review")

    def test_active_failure_retries_once_without_an_extra_resource_cycle(self):
        self.install_transport()
        self.guided.pop("executionBlocker")
        self.task.update(status="running", decision=None, lastRunExitCode=None)
        self.guided.update(stage="deploy", automaticResources=self.resources)
        with patch.object(repair, "request_patch", side_effect=lambda *a: patch_reply(a[4])) as llm:
            self.ws._work(self.id, threading.Event(), self.settings)
        self.assertEqual(len(self.runs), 2, self.task["logs"][-5:])
        self.assertEqual(self.task["lastRunExitCode"], 0)
        self.assertEqual(self.guided["experimentRepair"]["status"], "success")
        llm.assert_called_once()

    def test_mislabeled_scientific_edit_cannot_autorun(self):
        self.install_transport()
        answer = dict(
            decision="repair",
            diagnosis="改变随机种子",
            edits=[dict(path="experiment.py", before="seed = 42", after="seed = 5")],
        )
        with patch.object(repair, "request_patch", return_value=answer):
            self.action("start")
            self.wait()
        self.assertEqual(self.guided["experimentRepair"]["status"], "review", self.task["logs"][-3:])
        self.assertEqual(self.guided["design"], self.design)
        self.assertFalse(self.runs)
        with self.assertRaises(server.InputError):
            self.ws.update_experiment_repair(self.id, dict(action="approve", attempt=2, repairId="stale"))
        self.action("approve")
        self.assertIn("seed = 5", self.guided["design"]["files"][0]["content"])
        self.assertEqual(self.guided["stage"], "candidate_review")
        self.assertFalse(self.runs)

    def test_failed_probe_keeps_original_design(self):
        self.install_transport()
        self.sftp.path("/assets/qwen3_vl_8b_instruct/b.safetensors").unlink()
        with patch.object(repair, "request_patch") as llm:
            self.action("start")
            self.wait()
            llm.assert_not_called()
        self.assertFalse(self.runs)
        self.assertEqual(self.guided["design"], self.design)
        self.assertEqual(self.guided["experimentRepair"]["status"], "failed")

    def test_failed_patch_probe_does_not_deploy_or_overwrite(self):
        self.install_transport()
        with (
            patch.object(repair, "request_patch", side_effect=lambda *a: patch_reply(a[4])),
            patch.object(repair, "smoke_test", side_effect=[dict(zip(NAMES, [1, 2])), ValueError("验证失败")]),
        ):
            self.action("start")
            self.wait()
        self.assertFalse(self.runs)
        self.assertEqual(self.guided["design"], self.design)
        self.assertNotIn("repairOriginal", self.guided)
        self.assertEqual(self.guided["experimentRepair"]["status"], "failed")

    def test_three_failed_repairs_stop_without_a_fourth_model_call(self):
        self.install_transport()
        self.guided["design"]["files"][0]["content"] = (
            ENTRY
            + "\n"
            + "\n".join('if not (model / "model.safetensors").is_file(): raise SystemExit(69)' for _ in range(3))
        )

        def choose(*args):
            reply = patch_reply(args[4])
            reply["fixIds"] = reply["fixIds"][:1]
            return reply

        def fail_again(*args, **kwargs):
            args[3]({"kind": "execution_blocked", "message": MESSAGE, "step": "freeze"})
            return 69

        with (
            patch.object(repair, "request_patch", side_effect=choose) as model,
            patch.object(server, "run_generated", side_effect=fail_again) as run,
        ):
            self.action("start")
            self.wait()
        self.assertEqual((model.call_count, run.call_count), (3, 3), self.task["logs"][-6:])
        self.assertEqual(self.task["attempt"], 2)
        self.assertEqual(self.task["status"], "decision")
        self.assertNotIn("start", self.ws._repair_actions(self.task))
        self.assertIn("上限", self.task["decision"]["question"])
        self.assertEqual(self.guided["experimentRepair"]["status"], "review")
        for item in self.guided["experimentRepair"]["history"]:
            self.assertIn("退出码 69", item["result"])

    def test_old_task_requires_eligible_error_and_no_partial_results(self):
        self.task["metrics"] = [{"attempt": 2, "name": "partial", "value": 1}]
        self.assertNotIn("start", self.ws._repair_actions(self.task))
        self.task["metrics"] = []
        self.task["lastRunExitCode"] = 124
        self.assertNotIn("start", self.ws._repair_actions(self.task))
        self.task["lastRunExitCode"] = 69
        self.guided["inputRequirements"]["requirements"][0]["role"] = "video"
        self.assertNotIn("start", self.ws._repair_actions(self.task))

    def test_reject_leaves_original_and_rejects_duplicate_approval(self):
        self.install_transport()
        proposal = dict(
            decision="review",
            diagnosis="请核对参数",
            edits=[dict(path="experiment.py", before="seed = 42", after="seed = 5")],
        )
        with patch.object(repair, "request_patch", return_value=proposal):
            self.action("start")
            self.wait()
        self.action("reject")
        self.assertNotIn("repairPending", self.guided)
        self.assertEqual(self.guided["design"], self.design)
        self.assertNotIn("start", self.ws._repair_actions(self.task))
        with self.assertRaises(server.InputError):
            self.action("approve")
        self.assertFalse(self.runs)

    def test_context_change_pauses_old_task_before_request(self):
        self.install_transport()
        self.guided["baselineReproduction"]["scope"] = "different"
        with patch.object(repair, "request_patch") as llm:
            self.action("start")
            self.wait()
            llm.assert_not_called()
        self.assertFalse(self.runs)
        self.assertEqual(self.guided["stage"], "candidate_review")
        self.assertEqual(self.guided["experimentRepair"]["status"], "paused")
        self.assertEqual(self.guided["design"], self.design)

    def test_unknown_repository_or_pin_cannot_be_chosen_automatically(self):
        alias = next(iter(NAMES))
        fault = repair.failure(self.task, 69, [])
        self.assertFalse(repair.can_diagnose(fault, {}))
        code = ENTRY + '\nif model_path.name != "' + "1" * 40 + '": raise SystemExit(69)\n'
        design = dict(self.design, files=[dict(path="experiment.py", content=code)])
        models = {alias: dict(components=["weights", "config"], revision="2" * 40)}
        self.assertNotIn("verified_revision", [r["kind"] for r in repair.candidates(design, fault, models)])
        models[alias]["revision"] = "1" * 40
        self.assertIn("verified_revision", [r["kind"] for r in repair.candidates(design, fault, models)])
        with self.assertRaises(ValueError):
            repair.make_patch(design, dict(decision="repair", fixIds=["forged"]), [])

    def test_import_compatibility_fix_and_traceback_scope(self):
        fault = repair.failure(
            self.task, 1, [{"source": "runner", "message": "ImportError: cannot import name 'Mapping'"}]
        )
        fault.update(blocker="", requirements=[])
        self.assertTrue(repair.can_diagnose(fault, {}))
        design = dict(
            self.design, files=[dict(path="experiment.py", content="from collections import Mapping\n" + ENTRY)]
        )
        choices = repair.candidates(design, fault, {})
        candidate, automatic, diff = repair.make_patch(design, dict(decision="repair", fixIds=["fix1"]), choices)
        self.assertTrue(automatic)
        self.assertIn("from collections.abc import Mapping", candidate["files"][0]["content"])
        self.assertIn("seed = 42", candidate["files"][0]["content"])

    def test_duplicate_and_fourth_round_blocked(self):
        fault = repair.failure(self.task, 69, [])
        settings = self.settings
        with (
            patch.object(
                repair, "request_patch", return_value={"decision": "unresolved", "diagnosis": "检查版本"}
            ) as llm,
            patch.object(repair, "remote_evidence", return_value={"sourceMatches": True, "models": {}}) as probe,
        ):
            for detail in ("a", "a", "b", "c", "d"):
                record = dict(fault, blocker=detail, requirements=[])
                self.ws._repair_experiment(self.id, settings, threading.Event(), record, time.monotonic() + 60)
            self.assertEqual(llm.call_count, 6)
            self.assertEqual(probe.call_count, 3)
        self.assertEqual(len(self.guided["experimentRepair"]["history"]), 3)
        self.assertIn("上限", self.guided["experimentRepair"]["message"])

    def test_freeform_changes_to_baseline_or_unrelated_files_are_rejected(self):
        for path in ("baseline.py", "../experiment.py", "new.py", repair.HELPER):
            with self.assertRaises(ValueError):
                repair.make_patch(
                    self.design, dict(decision="repair", edits=[dict(path=path, before="x", after="y")]), []
                )

    def test_cancellation_during_request_does_not_apply(self):
        self.install_transport()

        def cancel(*args):
            self.ws.stop(self.id)
            return patch_reply(args[4])

        with patch.object(repair, "request_patch", side_effect=cancel) as llm:
            self.action("start")
            self.wait()
            llm.assert_called_once()
        self.assertEqual(self.task["status"], "stopped")
        self.assertEqual(self.guided["experimentRepair"]["status"], "paused")
        self.assertFalse(self.runs)
        self.assertEqual(self.guided["design"], self.design)
        self.assertNotIn("repairPending", self.guided)
