"""Protocol decisions on actual workspace, model planner and launcher, with offline transports."""
import copy
import json
import threading
import unittest
from unittest.mock import patch

import experiment_protocol as protocol
import guided_research
import guided_runner
import model_recommendations
import server
import test_experiment_repair as fixture

VLM = "Qwen/Qwen3-VL-8B-Instruct"
REV = "0c351dd01ed87e9c1b53cbc748cba10e6187ff3b"
REPORT = '''{"requirements":[{"role":"protocol","label":"split","alias":"split","detail":"需确认按完整视频互斥的开发及留出划分、时间单位和固定种子","stage":"freeze"},{"role":"protocol","label":"scoring","alias":"scoring","detail":"需正式任务分组、选项编码、答案解析及平均规则","stage":"freeze"},{"role":"protocol","label":"sampling","alias":"sampling","detail":"需确认因果采样率、文字记忆及关键帧保存参数","stage":"freeze"},{"role":"protocol","label":"budget","alias":"budget","detail":"需确认目标触发预算、单次图片数、检索深度与校准规则","stage":"freeze"},{"role":"protocol","label":"seed","alias":"seed","detail":"需预先确认随机消融种子","stage":"freeze"},{"role":"model","label":"shared-vlm","alias":"shared-vlm","detail":"尚未授权共享视觉语言骨干。需确认仓库 ID、版本、本地完整权重与处理器，以及支持充分性二元 logits 的加载接口","stage":"freeze"}],"routes":[]}'''
VALUES = {"split": "按完整视频互斥，时间单位为秒", "scoring": "按任务分组宏平均",
          "sampling": '{"fps":1}', "budget": '{"top_k":3}', "seed": "17"}
CODE = """import os, json
args = ['--data-dir', '--output-dir']
protocol = json.loads(os.environ['RESEARCH_PROTOCOL'])
assert protocol['seed'] == 17 and protocol['budget']['top_k'] == 3
assert protocol['sampling']['fps'] == 1 and protocol['split'] and protocol['scoring']
paths = json.loads(os.environ['RESEARCH_MODEL_PATHS'])
assert paths['shared-vlm'] == paths['Qwen/Qwen3-VL-8B-Instruct']
print('protocol accepted')
"""
MANIFEST = {"summary": "Evaluation", "requirements": [], "files": [
    {"path": "experiment.py", "role": "Entry", "contract": "Run with the authorized aliases."}]}


class ProtocolTests(unittest.TestCase):
    def setUp(self):
        self.inventory = self.enterContext(patch.object(model_recommendations, "server_models", return_value=[]))
        self.hub = self.enterContext(patch.object(model_recommendations, "read_public_resource", side_effect=OSError()))
        t = self.t = fixture.ExperimentRepairTests()
        t.setUp()
        self.addCleanup(t.doCleanups)
        g = t.guided
        t.task["lastRunExitCode"] = None
        g.pop("executionBlocker")
        g.pop("inputRequirements")
        t.task.setdefault("profile", {})["protocol"] = VALUES["split"]
        g.update(stage="data_error", inputRepairReason=REPORT, modelAssets=[
            {"key": "a"*20, "repoId": VLM, "revision": REV, "status": "ready", "components": ["processor"]},
            {"key": "b"*20, "repoId": "Qwen/Qwen3-Embedding-0.6B", "status": "ready"},
            {"key": "c"*20, "repoId": "shared-vlm", "status": "blocked"}])
        g["directions"][0].update(title="Video QA", experiment="Causal sampling")
        server._capture_input_requirements(g, REPORT, "run")
        self.payload = protocol.request(t.task)
        self.answer = {"parameters": [dict(key=k, value=v, source="研究者协议", quote=v) for k, v in VALUES.items()]}
        self.models = {"shared-vlm": {"repoId": VLM, "revision": REV}}

    def body(self):
        return dict(action="confirm", id=self.t.guided["experimentProtocol"]["id"],
                    confirmed=True, values=VALUES.copy(), models=copy.deepcopy(self.models))

    def stage(self):
        t = self.t
        t.guided["experimentProtocol"] = protocol.draft(t.task, self.payload, self.answer, "test", server.timestamp())

    def freeze(self):
        self.stage()
        return protocol.freeze(self.t.task, self.body(), server.timestamp())

    def test_only_explicit_legacy_protocol_is_upgraded(self):
        t = self.t
        g = t.guided
        g.pop("protocolEnabled")
        g["inputRequirements"] = server.parse_resource_blocker(REPORT.replace('"protocol"', '"unknown"'))
        g["missingResources"] = [{"kind": r["role"], "requirementId": r["id"]}
                                 for r in g["inputRequirements"]["requirements"]]
        t.ws._save()
        t.ws.close()
        t.ws = server.Workspace(t.root / "state", seed_demo=False)
        t.addCleanup(t.ws.close)
        detail = t.ws.state(t.id)["tasks"][0]["guided"]
        self.assertTrue(detail["canManageProtocol"] and detail["protocolPending"])
        self.assertEqual(set(protocol.required(detail)), set(VALUES))
        self.assertEqual(len(detail["missingResources"]), 1)
        self.assertEqual([r["alias"] for r in server._active_input_requirements(detail)], ["shared-vlm"])
        self.assertFalse(t.ws.workers)
        unrelated = {"inputRequirements": server.parse_resource_blocker(REPORT.replace('"protocol"', '"unknown"'))}
        protocol.classify(unrelated)
        self.assertFalse(protocol.required(unrelated))

    def test_evidence_and_scope(self):
        self.stage()
        t = self.t
        snapshot = t.guided["experimentProtocol"]
        sources = {r["key"]: r["source"] for r in snapshot["rows"]}
        self.assertEqual(sources["split"], "研究者协议")
        self.assertIn("未核实", sources["scoring"])
        self.assertEqual(snapshot["bindings"][0]["repoId"], VLM)
        self.assertEqual(snapshot["bindings"][0]["revision"], REV)
        self.assertNotIn("modelRepositories", t.guided)
        body = self.body()
        for raw in ("", "1.2", "-1", "4294967296"):
            body["values"]["seed"] = raw
            with self.assertRaises(ValueError):
                protocol.freeze(t.task, body, "now")
        body = self.body()
        body["models"]["shared-vlm"]["revision"] = "1"*40
        with self.assertRaises(ValueError):
            protocol.freeze(t.task, body, "now")
        t.guided["notes"] = "New split"
        with self.assertRaises(ValueError):
            protocol.freeze(t.task, self.body(), "now")

    def test_frozen_values_persist_and_change_invalidates(self):
        t = self.t
        frozen = self.freeze()
        self.assertTrue(protocol.valid(t.task))
        self.assertEqual(frozen["parameters"]["seed"], 17)
        self.assertTrue(protocol.valid(json.loads(json.dumps(t.task))))
        with self.assertRaises(ValueError):
            protocol.freeze(t.task, self.body(), "now")
        for field, value in (("evaluationRoute", {"id": "route"}), ("selectedDirectionId", "other"),
                             ("datasets", []), ("modelRepositories", {}), ("mediaEndKey", "changed")):
            task = copy.deepcopy(t.task)
            task["guided"][field] = value
            self.assertTrue(protocol.needs_review(task))
        frozen["parameters"]["seed"] = 98
        self.assertFalse(protocol.valid(t.task))

    def test_no_choice_between_two_visual_models(self):
        self.t.guided["modelAssets"].append({"repoId": "Other/Vision-Model", "components": ["processor"]})
        self.stage()
        self.assertEqual(self.t.guided["experimentProtocol"]["bindings"][0]["repoId"], "")

    def test_historical_alias_and_contract_recovery_requires_design_evidence(self):
        t = self.t
        g = t.guided
        g["modelAssets"] = [g["modelAssets"][-1]]
        g["resourcesUsedByDesign"] = [dict(id="qwen3_vl_8b_instruct", revision=REV), dict(id="videos")]
        report = '{"requirements":[{"role":"video","alias":"videos"},{"role":"scorer","alias":"other"}]}'
        t.task["logs"] = [dict(source="runner", message="Experiment blocked: " + report)]
        protocol.recover_contracts(t.task)
        protocol.recover_contracts(t.task)
        self.assertEqual([r["alias"] for r in server._active_input_requirements(g)], ["shared-vlm", "videos"])
        self.stage()
        row = g["experimentProtocol"]["bindings"][0]
        self.assertEqual((row["repoId"], row["revision"]), (VLM, REV))
        self.assertNotIn("modelRepositories", g)

    def test_verified_pin_is_immutable_and_confirmation_is_inherited(self):
        t = self.t
        g = t.guided
        g["modelAssets"][0].pop("revision")
        self.models["shared-vlm"]["revision"] = ""
        state = self.freeze()
        before = state["hash"]
        row = dict(repoId=VLM, status="ready", aliases=["shared-vlm"], revision=REV)
        self.assertFalse(protocol.pin_verified(t.task, [dict(row, status="blocked")]))
        self.assertEqual(protocol.pin_verified(t.task, [row]), ["shared-vlm"])
        self.assertNotEqual(before, state["hash"])
        self.assertFalse(protocol.pin_verified(t.task, [dict(row, revision="b"*40)]))
        self.assertTrue(protocol.valid(t.task))
        g.pop("inputRequirements")
        self.assertTrue(protocol.valid(t.task))
        g["protocolHistory"] = [g.pop("experimentProtocol")]
        self.assertEqual(protocol.request(t.task)["previous"]["seed"], 17)
        self.assertEqual(protocol.bindings(g)[0][0]["revision"], REV)

    def test_runtime_arguments_and_code_cannot_override_protocol(self):
        self.freeze()
        g = self.t.guided
        for extra in (["--seed=99"], ["--random-seed", "99"], ["--scoring", "micro"]):
            with self.assertRaises(ValueError):
                protocol.check_arguments(g, {"arguments": {"run": extra}})
        for content in (CODE.replace("protocol =", "unused ="), CODE.replace("RESEARCH_MODEL_PATHS", "DUMMY"),
                        CODE + "protocol['sampling']['fps'] = 10", CODE + "seed = 7", CODE + "protocol.clear()"):
            with self.assertRaises(ValueError):
                protocol.check_code(g, {"files": [{"path": "experiment.py", "content": content}]})

    def test_mixed_block_preserves_earlier_video(self):
        g = self.t.guided
        server._capture_input_requirements(g, '{"requirements":[{"role":"video","alias":"videos"}]}')
        server._capture_input_requirements(g, REPORT)
        self.assertEqual([r["alias"] for r in server._active_input_requirements(g)], ["shared-vlm", "videos"])
        self.assertEqual(len(protocol.required(g)), 5)

    def test_code_conflict_does_not_pass(self):
        self.freeze()
        for bad in ("", "import random; random.seed(99)", "obj.from_pretrained('Other/Unknown')",
                    "r = {'role':'protocol','alias':'seed'}"):
            design = {"files": [{"path": "experiment.py", "content": (CODE + bad) if bad else "# " + repr(CODE)}]}
            with self.assertRaises(ValueError, msg=bad):
                protocol.check_code(self.t.guided, design)

    def test_wrong_version_is_rejected_at_runtime(self):
        self.freeze()
        with self.assertRaisesRegex(ValueError, "固定版本"):
            protocol.verify_run(self.t.task, {"files": [{"path": "experiment.py", "content": CODE}]}, {
                "preparedModels": {VLM: "/same", "shared-vlm": "/same"},
                "preparedModelRevisions": {VLM: "a"*40, "shared-vlm": "a"*40}})

    def test_model_authorization_alone_is_not_a_missing_download(self):
        t = self.t
        t.guided.pop("protocolEnabled")
        model_only = json.dumps({"requirements": json.loads(REPORT)["requirements"][-1:]})
        server._capture_input_requirements(t.guided, model_only)
        self.assertTrue(protocol.needs_review(t.task))
        self.assertEqual(protocol.request(t.task)["required"], {})
        self.assertEqual(protocol.bindings(t.guided)[0][0]["repoId"], VLM)

    def test_repeat_request_inherits_frozen_decisions_and_requeues_for_code_review(self):
        t = self.t
        token = self.freeze()["hash"]
        t.guided.pop("regenerateForInputs")
        t.guided["design"] = {"files": [{"path": "experiment.py", "content": CODE}], "requirements": []}
        t.settings["workflowApprovedDesign"] = server._workflow_design_identity(t.guided["design"])
        def launch(settings, design, datasets, emit, *args, **kwargs):
            emit(dict(kind="execution_blocked", message=REPORT, step="run"))
            return 69
        def check(settings, rows, resources, *args, **kwargs):
            rows[0].update(status="ready", revision=REV, serverPath="/assets/vlm", verifiedInterfaces=["vision_logits"])
            return rows
        with (patch.object(t.ws, "_dispatch"), patch.object(server, "run_generated", side_effect=launch),
              patch.object(server, "prepare_guided_models", side_effect=check),
              patch.object(guided_research, "_ask") as ask):
            t.ws._work(t.id, threading.Event(), t.settings)
            ask.assert_not_called()
            self.assertEqual(t.task["status"], "queued", t.task["logs"][-3:])
            self.assertTrue(t.guided["regenerateForInputs"])
            self.assertNotIn("workflowApprovedDesign", t.ws.run_configs[t.id])
            self.assertEqual(t.guided["experimentProtocol"]["hash"], token)

    def test_live_mixed_exit_69_never_starts_download(self):
        t = self.t
        g = t.guided
        for k in ("protocolEnabled", "inputRequirements", "inputRepairReason", "modelAssets"):
            g.pop(k, None)
        def launch(settings, design, datasets, emit, *args, **kwargs):
            emit(dict(kind="execution_blocked", message=REPORT, step="run"))
            return 69
        with (patch.object(t.ws, "_dispatch"), patch.object(server, "run_generated", side_effect=launch),
              patch.object(guided_research, "_ask", return_value=self.answer),
              patch.object(server, "discover_catalog") as catalog):
            t.ws._work(t.id, threading.Event(), t.settings)
            self.assertEqual(g["stage"], "protocol_review", t.task["logs"][-3:])
            self.assertEqual(t.task["lastRunExitCode"], 69)
            self.assertEqual(len(g["experimentProtocol"]["rows"]), 5)
            catalog.assert_not_called()

    def test_legacy_review_regenerate_check_and_launch(self):
        t = self.t
        calls = []
        def ask(task, settings, prompt, data, **kwargs):
            calls.append(data)
            self.assertEqual(settings["aiModel"], "test-model")
            if "required" in data:
                return self.answer
            self.assertEqual(data["frozenProtocol"]["parameters"]["seed"], 17)
            if "targetFile" not in data:
                return MANIFEST
            return {"path": "experiment.py", "content": CODE if "mismatch" in data else CODE + "import random; random.seed(11)"}
        def models(settings, rows, resources, *args, **kwargs):
            self.assertEqual(len(rows), 1)
            self.assertEqual(rows[0]["requested"], REV)
            rows[0].update(status="ready", serverPath="/assets/qwen3_vl_8b_instruct", revision=REV,
                           verifiedInterfaces=["vision_logits"])
            return rows
        with (patch.object(server, "prepare_guided_datasets", return_value=(t.guided["datasets"], [])),
              patch.object(server, "discover_catalog", side_effect=AssertionError("No network for protocol")) as catalog,
              patch.object(server, "prepare_guided_resources", return_value=([], [])),
              patch.object(t.ws, "_guided_environment", return_value={"verified": True, "pythonVersion":"3.11"}),
              patch.object(server, "prepare_guided_models", side_effect=models),
              patch.object(guided_research, "_ask", side_effect=ask),
              patch.object(guided_runner, "_protected_ssh", t.ssh),
              patch.object(guided_runner, "_select_python", lambda *a: {"pythonExecutable": "/usr/bin/python3"}),
              patch.object(guided_runner, "_stream_ssh", t.launch)):
            t.ws.update_protocol(t.id, {"action": "prepare"})
            t.wait()
            self.assertEqual(t.guided["stage"], "protocol_review", t.task["logs"][-3:])
            t.ws.update_protocol(t.id, self.body())
            t.wait()
            self.assertEqual(t.guided["stage"], "candidate_review", t.task["logs"][-6:])
            self.assertFalse(t.runs)
            self.assertIn("mismatch", calls[-1])
            self.assertEqual(t.guided["design"]["files"][0]["content"], CODE)
            t.ws.update_candidate_implementation(t.id, {"action": "run"})
            t.wait()
            self.assertEqual(len(t.runs), 1, t.task["logs"][-6:])
            env = json.loads(t.runs[0].read_text(encoding="utf8"))["runEnvironment"]
            self.assertEqual(env["RESEARCH_PROTOCOL_SHA256"], t.guided["experimentProtocol"]["hash"])
            self.assertEqual(t.task["lastRunExitCode"], 0, t.task["logs"][-5:])
            self.assertEqual(sum("required" in row for row in calls), 1)
            catalog.assert_not_called()
