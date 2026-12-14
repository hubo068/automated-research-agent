"""Exercise the deployed v51 fixture and the actual inspection / copy code offline."""

import hashlib
import json
import os
from pathlib import Path
import shlex
import subprocess
import sys
import threading
import unittest
from unittest.mock import patch

import experiment_repair as repair
import repair_probe as probe
import resource_cache
import server
import test_experiment_repair as original

PINS = ["97b0c614be4d77ee51c0cef4e5f07c00f9eb65b3", "0c351dd01ed87e9c1b53cbc748cba10e6187ff3b"]
ENTRY = original.ENTRY.replace(
    'if not (model / "config.json").is_file() or not (model / "model.safetensors").is_file():',
    """config = model / "config.json"
    weights = list(model.glob("*.safetensors"))
    if (model.resolve() not in config.resolve().parents or not weights
            or any(p.resolve().parent != model.resolve() for p in weights)):""",
)
RUN = "attempt-2-aabbccddeeff"
DENIED = {"decision": "unresolved", "diagnosis": "需要核对实际文件归属。", "fixIds": [], "edits": []}
FIX = {
    "decision": "repair",
    "diagnosis": "共享链接无法通过原实验的归属检查。",
    "fixIds": [repair.CACHE_FIX],
    "edits": [],
}


class EvidenceTests(unittest.TestCase):
    def setUp(self):
        t = self.t = original.ExperimentRepairTests()
        t.setUp()
        self.addCleanup(t.doCleanups)
        self.assets = t.root / "assets"
        self.cache = self.assets / ".research-resource-cache"
        files = self.cache / "files"
        files.mkdir(parents=True)
        self.links = {}
        self.rows = []
        self.paths = {}
        self.pins = {}
        for i, (alias, repo) in enumerate(original.NAMES.items()):
            pin = PINS[i]
            t.resources[i]["revision"] = pin
            blobs = {"config.json": b'{"model_type":"test"}'}
            names = (
                ["model.safetensors"] if not i else [f"model-{k + 1:05}-of-00004.safetensors" for k in range(4)]
            )
            if i:
                blobs["model.safetensors.index.json"] = json.dumps({"weight_map": dict(enumerate(names))}).encode()
            for k, name in enumerate(names):
                blobs[name] = (2).to_bytes(8, "little") + b"{}" + bytes([k, i])
            targets = {}
            for name, content in blobs.items():
                attrs = (
                    {"sha256": hashlib.sha256(content).hexdigest()}
                    if name.endswith("safetensors")
                    else {"gitSha": hashlib.sha1(f"blob {len(content)}\0".encode() + content).hexdigest()}
                )
                path = files / resource_cache._file_key(attrs)
                path.write_bytes(content)
                targets[name] = str(path)
            identity = json.dumps(
                ["huggingface", repo, pin, sorted(targets.items()), []], ensure_ascii=False, separators=(",", ":")
            )
            folder = self.cache / ("view-" + resource_cache._key(identity))
            folder.mkdir()
            for name, src in targets.items():
                f = folder / name
                try:
                    f.symlink_to(src)
                except OSError as exc:
                    if os.name != "nt" or getattr(exc, "winerror", None) != 1314:
                        raise
                    # Windows without SeCreateSymbolicLinkPrivilege: simulate only readlink/lstat.
                    f.touch()
                    # Match the substitute name returned by Windows os.readlink.
                    self.links[f] = "\\\\?\\" + src
            self.paths[alias] = self.paths[repo] = str(folder)
            self.pins[alias] = self.pins[repo] = pin
            self.rows.append(dict(alias=alias, repo=repo, path=str(folder), pin=pin, count=len(names)))
        if self.links:
            orig_link, orig_read = Path.is_symlink, os.readlink
            self.enterContext(patch.object(Path, "is_symlink", lambda p: p in self.links or orig_link(p)))
            self.enterContext(
                patch.object(
                    os,
                    "readlink",
                    lambda p, *a, **kw: self.links[p] if p in self.links else orig_read(p, *a, **kw),
                )
            )
        t.design["files"][0]["content"] = ENTRY
        self.project = t.root / "experiments" / ("r-" + t.id[:12])
        self.run = self.project / RUN
        t.failed_run = RUN
        (self.run / "src").mkdir(parents=True)
        (self.project / ".research-task-id").write_text(t.id, encoding="ascii")
        (self.run / "src" / "experiment.py").write_bytes(ENTRY.encode())
        self.request = dict(
            models=self.rows,
            codeDir=str(t.root / "experiments"),
            taskId=t.id,
            assets=str(self.assets),
            attempt=2,
            run=RUN,
            sources={"experiment.py": hashlib.sha256(ENTRY.encode()).hexdigest()},
            seconds=90,
        )
        self.save_config()
        self.calls = []
        self.actions = []
        t.ws._record(t.task, f"已上传实验源文件至 /experiments/r-{t.id[:12]}/{RUN}。", source="runner")

    def save_config(self):
        env = dict(
            RESEARCH_MODEL_PATHS=json.dumps(self.paths),
            RESEARCH_MODEL_REVISIONS=json.dumps(self.pins),
            RESEARCH_ASSET_ROOT=str(self.assets),
            PRIVATE="never-send-this",
        )
        doc = dict(runEnvironment=env, datasets=[dict(name=a, source=self.paths[a]) for a in original.NAMES])
        (self.run / ".research-config.json").write_text(json.dumps(doc), encoding="utf8")

    def install(self, answers):
        t = self.t

        def check(settings, rows, *args, **kwargs):
            for row in rows:
                repo = row["repoId"]
                row.update(
                    status="ready",
                    serverPath="/assets/.research-resource-cache/" + Path(self.paths[repo]).name,
                    revision=self.pins[repo],
                    load="CPU 离线加载通过",
                )
            return rows

        t.check = check
        smoke = t.probe

        def remote(client, command, send, abort, until):
            if "REPAIR_EVIDENCE " in command:
                args = shlex.split(command)
                data = json.loads(args[-1])
                self.assertEqual(data["run"], RUN)
                self.actions.append("publish" if data.get("publish") else "inspect")
                data.update(assets=str(self.assets), codeDir=str(t.root / "experiments"))
                for r in data["models"]:
                    r["path"] = str(t.sftp.path(r["path"]))
                if self.links:
                    answer = probe.execute(data)
                    send(dict(kind="log", message="REPAIR_EVIDENCE " + json.dumps(answer)))
                    return 0
                result = subprocess.run(
                    [sys.executable, "-I", "-B", "-S", "-c", args[-2], json.dumps(data)],
                    capture_output=True,
                    text=True,
                    timeout=10,
                )
                for line in result.stdout.splitlines():
                    send(dict(kind="log", message=line))
                return result.returncode
            if "ASSET_CHECK " in command:
                self.actions.append("cpu")
                send(dict(kind="log", message='ASSET_CHECK {"load":"CPU"}'))
                return 0
            return smoke(client, command, send, abort, until)

        t.probe = remote
        t.install_transport()

        def llm(task, settings, instructions, payload, **kw):
            self.calls.append(payload)
            self.assertEqual(settings["aiModel"], "test-model")
            self.assertNotIn("never-send-this", json.dumps(payload))
            self.assertNotIn(str(self.cache), str(payload))
            return answers[len(self.calls) - 1]

        self.enterContext(patch.object(repair, "_model_json", side_effect=llm))

    def legacy(self):
        t = self.t
        rows = server.model_requirements(t.guided, t.resources)
        for row in rows:
            path = "/assets/.research-resource-cache/" + Path(self.paths[row["repoId"]]).name
            row.update(status="ready", serverPath=path, revision=row["requested"], assetRoot="/assets", load="CPU")
        t.guided["modelAssets"] = rows
        old = dict(
            key="previous",
            status="review",
            round=1,
            diagnosis=DENIED["diagnosis"],
            reason="未取得部署信息",
            step="freeze",
            model="test-model",
            exitCode=69,
            base=server._workflow_design_identity(t.design),
            observed=dict(zip(original.NAMES, [1, 4])),
        )
        t.guided["experimentRepair"] = dict(attempt=2, history=[old], status="review", id="legacy")
        t.ws._save()
        t.ws.close()
        t.ws = server.Workspace(t.root / "state", seed_demo=False)
        t.addCleanup(t.ws.close)
        # The test workspace intentionally has no persistent Windows credential store.
        t.ws.save_ai_service(dict(apiKey="local-test-key"), t.service["id"])
        actions = t.ws.state(t.id)["tasks"][0]["guided"]["repairActions"]
        self.assertIn("investigate", actions)
        self.assertNotIn("start", actions)

    def verify_resume(self):
        t = self.t
        history = t.guided["experimentRepair"]["history"]
        self.assertEqual(t.guided["experimentRepair"]["status"], "success", (history, t.task["logs"][-5:]))
        self.assertEqual(t.task["attempt"], 2)
        self.assertEqual(len(history), 1)
        self.assertEqual(t.task["lastRunExitCode"], 0)
        self.assertEqual(self.actions, ["inspect", "publish", "cpu", "cpu"])
        self.assertEqual(t.guided["design"]["files"][0]["content"], ENTRY)
        self.assertEqual(history[0]["cacheViews"], ["created", "created"])
        self.assertEqual(history[0]["checks"], dict(zip(original.NAMES, [1, 4])))
        self.assertEqual(self.calls[-1]["fixes"][0]["id"], repair.CACHE_FIX)
        self.assertIn("firstDiagnosis", self.calls[-1]["failure"])
        self.assertEqual(len(t.runs), 1)
        deployment = json.loads(t.runs[0].read_text(encoding="utf8"))
        bindings = json.loads(deployment["runEnvironment"]["RESEARCH_MODEL_PATHS"])
        for alias, repo in original.NAMES.items():
            self.assertEqual(bindings[alias], bindings[repo])
            self.assertIn("/strict-", bindings[alias])
            self.assertEqual(
                bindings[alias], next(r["source"] for r in deployment["datasets"] if r["name"] == alias)
            )
            self.assertTrue((Path(self.paths[alias]) / "config.json").is_symlink())

    def test_first_diagnosis_collects_redacted_evidence_and_resumes(self):
        self.install([DENIED, FIX])
        self.t.action("start")
        self.t.wait()
        self.assertEqual(len(self.calls), 2)
        self.verify_resume()

    def test_live_failure_enters_the_same_flow_without_a_button(self):
        t = self.t
        self.install([DENIED, FIX])
        run = server.run_generated
        t.guided.pop("executionBlocker")
        t.task["lastRunExitCode"] = None

        def launch(settings, design, datasets, emit, *args, **kwargs):
            if not self.calls:
                emit(dict(kind="deployment", path=f"/experiments/r-{t.id[:12]}/{RUN}"))
                emit(dict(kind="execution_blocked", message=original.MESSAGE, step="freeze"))
                return 69
            return run(settings, design, datasets, emit, *args, **kwargs)

        with patch.object(server, "run_generated", side_effect=launch) as deployed:
            with t.ws.lock:
                t.ws._queue_workflow_step(t.task, "data", t.ws._task_settings(t.task), approve=True, recheck=True)
            t.wait()
        self.assertEqual(deployed.call_count, 2, t.task["logs"][-4:])
        self.assertEqual(len(self.calls), 2)
        self.verify_resume()

    def test_existing_v51_review_finishes_same_round(self):
        self.legacy()
        # Restore the original attempt from durable history even when no longer visible.
        self.t.task["logs"].clear()
        (self.project / "attempt-2-000000000000").mkdir()
        self.install([FIX])
        self.t.action("investigate")
        self.t.wait()
        self.assertEqual(len(self.calls), 1)
        self.verify_resume()

    def test_second_diagnosis_scientific_edit_is_never_automatic(self):
        edit = dict(
            decision="repair",
            diagnosis="调整参数",
            edits=[dict(path="experiment.py", before="seed = 42", after="seed = 1")],
        )
        self.install([DENIED, edit])
        self.t.action("start")
        self.t.wait()
        self.assertEqual(self.actions, ["inspect"])
        self.assertFalse(self.t.runs)
        self.assertIn("approve", self.t.ws._repair_actions(self.t.task))
        self.assertNotIn("investigate", self.t.ws._repair_actions(self.t.task))
        self.assertIn("seed = 42", self.t.guided["design"]["files"][0]["content"])

    def test_no_second_evidence_cycle(self):
        self.install([DENIED, DENIED])
        self.t.action("start")
        self.t.wait()
        self.assertEqual(self.actions, ["inspect"])
        self.assertEqual(len(self.calls), 2)
        self.assertEqual(self.t.guided["experimentRepair"]["status"], "review")
        self.assertNotIn("investigate", self.t.ws._repair_actions(self.t.task))

    def test_missing_source_or_different_attempt_prevents_publication(self):
        for key, value in (("run", "attempt-9-aabbccddeeff"), ("sources", {"experiment.py": "0" * 64})):
            result = probe.execute(dict(self.request, **{key: value}))
            self.assertTrue(result["error"])
            self.assertFalse(repair.evidence_options(result, self.request, [{}], []))
        self.assertFalse(list(self.cache.glob("strict-*")))

    def test_read_only_then_reuse_and_reject_changed_copy(self):
        original_files = set(self.cache.rglob("*"))
        evidence = probe.execute(self.request)
        self.assertEqual(original_files, set(self.cache.rglob("*")))
        for alias, expected in zip(original.NAMES, [1, 4]):
            row = evidence["models"][alias]
            self.assertEqual(row["weightsOutside"], expected)
            self.assertTrue(row["viewVerified"])
            self.assertFalse(row["configInside"])
        publish = dict(self.request, publish=evidence)
        self.assertEqual(probe.execute(publish)["views"], ["created", "created"])
        self.assertEqual(probe.execute(publish)["views"], ["reused", "reused"])
        copy = next(self.cache.glob("strict-*/config.json"))
        copy.write_bytes(b'{"changed":true}')
        with self.assertRaisesRegex(probe.Refused, "CONTENT_MISMATCH"):
            probe.execute(publish)

    def test_no_disk_for_private_copy_keeps_the_cache_intact(self):
        evidence = probe.execute(self.request)
        original_files = set(self.cache.rglob("*"))
        with patch.dict(sys.modules, {"fcntl": None}), patch.object(probe.shutil, "disk_usage") as disk:
            disk.return_value.free = 0
            with self.assertRaisesRegex(probe.Refused, "LOW_DISK"):
                probe.execute(dict(self.request, publish=evidence))
        self.assertEqual(set(self.cache.rglob("*")), original_files)

    def test_failed_recheck_never_launches_the_experiment(self):
        self.install([DENIED, FIX])
        with patch.object(repair, "check_remote", side_effect=ValueError("recheck failed")):
            self.t.action("start")
            self.t.wait()
        self.assertFalse(self.t.runs)
        self.assertEqual(self.t.guided["experimentRepair"]["status"], "failed")
        self.assertNotIn("cacheViews", self.t.guided["experimentRepair"]["history"][0])
        self.assertEqual(self.t.guided["design"]["files"][0]["content"], ENTRY)

    def test_retargeted_link_and_wrong_revision_are_blocked(self):
        alias = next(iter(original.NAMES))
        root = Path(self.paths[alias])
        evidence = probe.execute(self.request)
        self.pins[alias] = "a" * 40
        self.save_config()
        self.assertEqual(probe.execute(self.request)["models"][alias]["finding"], "REVISION_MISMATCH")
        self.pins[alias] = PINS[0]
        self.save_config()
        link = root / "config.json"
        if self.links:
            self.links[link] = "\\\\?\\" + str(self.project / ".research-task-id")
        else:
            link.unlink()
            link.symlink_to(self.project / ".research-task-id")
        self.assertEqual(probe.execute(self.request)["models"][alias]["finding"], "EXTERNAL_TARGET")
        with self.assertRaisesRegex(probe.Refused, "EVIDENCE_CHANGED"):
            probe.execute(dict(self.request, publish=evidence))
        self.assertFalse(list(self.cache.glob("strict-*")))

    def test_cache_content_change_is_caught_before_resume(self):
        self.legacy()
        self.install([FIX])
        first = Path(self.paths[next(iter(original.NAMES))]) / "model.safetensors"
        target = Path(os.readlink(first))
        target.write_bytes(target.read_bytes()[:-1] + b"X")
        self.t.action("investigate")
        self.t.wait()
        self.assertFalse(self.t.runs)
        self.assertIn("CONTENT_MISMATCH", self.t.guided["experimentRepair"]["message"])
        self.assertFalse(list(self.cache.glob(".strict-*")))
        self.assertEqual(self.t.guided["design"]["files"][0]["content"], ENTRY)

    def test_probe_cancelled_before_any_ssh(self):
        stop = threading.Event()
        stop.set()
        with patch.object(repair, "_protected_ssh", return_value=repair.STOPPED):
            with self.assertRaises(InterruptedError):
                repair.remote_evidence({}, self.request, lambda _: None, stop, 1)

    def test_probe_cli_is_isolated_and_does_not_execute_the_entry(self):
        data = dict(self.request, models=[])
        result = subprocess.run(
            [
                sys.executable,
                "-I",
                "-B",
                "-S",
                "-c",
                Path(probe.__file__).read_text(encoding="utf8"),
                json.dumps(data),
            ],
            capture_output=True,
            text=True,
            timeout=15,
            check=True,
        )
        self.assertTrue(result.stdout.startswith("REPAIR_EVIDENCE "))
        self.assertEqual(json.loads(result.stdout.partition(" ")[2]), probe.execute(data))
        self.assertNotIn("never-send-this", result.stdout)

    def test_unconfirmed_version_and_ambiguous_run_are_not_accepted(self):
        self.pins.clear()
        self.save_config()
        result = probe.execute(self.request)
        self.assertTrue(all(r["finding"] == "REVISION_MISMATCH" for r in result["models"].values()))
        self.assertEqual(repair.evidence_options(result, self.request, [{}], []), [])
        (self.project / "attempt-2-000000000000").mkdir()
        self.assertEqual(probe.execute(dict(self.request, run=""))["error"], "DEPLOYMENT_AMBIGUOUS")

    def test_model_cannot_supply_a_command_or_weaken_checks(self):
        evidence = probe.execute(self.request)
        options = repair.evidence_options(evidence, self.request, repair.containment_checks(self.t.design), [])
        self.assertTrue(repair.select_cache_view(FIX, options))
        self.assertFalse(repair.evidence_options(evidence, self.request, [], []))
        for reply in (dict(FIX, command="untrusted"), dict(FIX, edits=[{}]), dict(FIX, decision="review")):
            with self.assertRaises(ValueError):
                repair.select_cache_view(reply, options)
        self.assertNotIn(
            "/data/researcher", repair._redact("已上传实验源文件至 /data/researcher/r-abcdef/attempt-2-000000000000。")
        )
