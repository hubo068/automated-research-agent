"""Model choice regressions with synthetic task history, read-only SFTP and a fixed public API."""
import copy
import json
import threading
import time
import unittest
from unittest.mock import patch

import experiment_protocol as protocol
import guided_research
import guided_runner
import model_recommendations as rec
import server
from model_assets import model_requirements
from model_hub import ModelFailure
from test_experiment_protocol import REPORT, REV, VALUES, VLM
import test_experiment_repair as fixture

EMBED = "Qwen/Qwen3-Embedding-0.6B"
FILES = ["config.json", "tokenizer.json", "preprocessor_config.json", "model.safetensors", "video_preprocessor_config.json"]
ALIAS = "shared-vlm"


def public(repo, pin=REV, tag="image-text-to-text", files=FILES, **fields):
    return json.dumps(dict(id=repo, sha=pin, pipeline_tag=tag, siblings=[{"rfilename": f} for f in files],
                           **fields)).encode()


class RecommendationTests(unittest.TestCase):
    def setUp(self):
        t = self.t = fixture.ExperimentRepairTests()
        t.setUp()
        self.addCleanup(t.doCleanups)
        self.stop = threading.Event()
        g = t.guided
        g["design"]["files"][0]["content"] = "# legacy entry"
        t.task["lastRunExitCode"] = None
        g.pop("executionBlocker")
        g.pop("inputRequirements")
        g.update(stage="data_error", inputRepairReason=REPORT,
                 modelAssets=[dict(repoId=ALIAS, key="c"*20, status="blocked")])
        server._capture_input_requirements(g, REPORT, "run")
        self.hub = self.enterContext(patch.object(rec, "read_public_resource", side_effect=OSError("offline")))
        self.enterContext(patch.object(guided_runner, "_protected_ssh", t.ssh))
        self.settings = dict(t.settings, assetRoot="/assets")
        self.logs = [f"[MODEL] {repo} · 离线核验通过，资源绑定成功 · /data/private/view-" + "1"*64
                     for repo in (EMBED, VLM)]

    def store(self, repo=VLM, pin=REV):
        path = self.t.sftp.path("/assets/models/" + repo + "/" + pin)
        path.mkdir(parents=True)
        for f in FILES:
            (path / f).write_bytes(b"{}")
        config = ({"model_type": "qwen3_vl", "text_config": {}, "vision_config": {}}
                  if repo != EMBED else {"model_type": "qwen3"})
        (path / "config.json").write_text(json.dumps(config))
        return path

    def draft(self, reply=None, logs=()):
        task = self.t.task
        draft = protocol.draft(task, protocol.request(task), {}, "unit", "now")
        context = rec.gather(task, logs, self.settings, self.stop)
        rec.recommend(draft, context, reply or {}, self.stop)
        return draft

    def test_upgrade_preserves_edits_and_reads_older_history(self):
        t = self.t
        for msg in self.logs:
            t.ws._record(t.task, msg, source="runner")
        with t.ws.history._connect() as db:
            db.executemany("INSERT INTO research_log(task_id,time,level,source,message) VALUES (?,?,?,?,?)",
                           [(t.id, "now", "info", "system", "noise")]*510)
        t.guided.update(stage="protocol_review", experimentProtocol=protocol.draft(
            t.task, protocol.request(t.task), {}, "previous", "now"))
        previous = t.guided["experimentProtocol"]
        self.assertFalse(previous["bindings"][0]["repoId"])
        t.ws._save()
        t.ws.close()
        t.ws = server.Workspace(t.root / "state", seed_demo=False)
        t.addCleanup(t.ws.close)
        t.ws.ai_services[t.service["id"]]["apiKey"] = "dummy"
        self.hub.side_effect = None
        self.hub.return_value = public(VLM)
        with patch.object(guided_research, "_ask", return_value={"parameters": [{"key": "seed", "value": 99}]}) as ask:
            t.ws.update_protocol(t.id, {"action": "recommend", "id": previous["id"], "values": VALUES})
            t.wait()
            self.assertEqual(ask.call_count, 1, t.task["logs"][-2:])
            payload = ask.call_args.args[3]
            self.assertNotIn("/data/private", str(payload))
            self.assertIn("历史加载通过", str(payload["modelSelection"]))
        new = t.guided["experimentProtocol"]
        self.assertNotEqual(previous["id"], new["id"])
        self.assertEqual([r["draftValue"] for r in new["rows"] if r["key"] == "seed"], ["17"])
        chosen = new["bindings"][0]
        self.assertEqual((chosen["repoId"], chosen["revision"]), (VLM, REV))
        self.assertNotIn("modelRepositories", t.guided)
        self.assertEqual(t.guided["stage"], "protocol_review")
        self.assertEqual(len(chosen["recommendations"]), 1)

    def test_shared_first_no_download_and_approval_required(self):
        self.store(EMBED, "1"*40)
        self.store()
        t = self.t
        draft = self.draft(logs=self.logs)
        self.hub.assert_not_called()
        choices = draft["bindings"][0]["recommendations"]
        self.assertEqual([r["repoId"] for r in choices], [VLM])
        self.assertTrue(choices[0]["local"])
        self.assertIn("历史加载通过", choices[0]["sources"])
        t.guided["experimentProtocol"] = draft
        body = dict(id=draft["id"], values=VALUES, models={ALIAS: dict(repoId=VLM, revision=REV)})
        with self.assertRaises(ValueError):
            protocol.freeze(t.task, body, "now")
        self.assertNotIn("modelRepositories", t.guided)
        body["confirmed"] = True
        wrong = copy.deepcopy(body)
        wrong["models"][ALIAS]["revision"] = "a"*40
        with self.assertRaises(ValueError):
            protocol.freeze(t.task, wrong, "now")
        protocol.freeze(t.task, body, "now")
        self.assertEqual(t.guided["modelRepositories"][ALIAS], VLM)
        rows = model_requirements(t.guided)
        self.assertEqual(rows[0]["interfaces"], ["vision_logits"])
        self.assertEqual(rows[0]["requested"], REV)
        self.assertIn(ALIAS, rows[0]["aliases"])

    def test_paper_code_agent_candidates_bounded_and_validated(self):
        g = self.t.guided
        g["papers"] = [dict(excerpt="https://huggingface.co/lab/Paper-VL/tree/" + REV)]
        g["design"]["files"][0]["content"] = "model_id = 'lab/Code-VL'"
        g["analyses"] = [dict(methods=["Uses lab/Additional-VL"])]
        def answer(url, **kwargs):
            repo = url.split("/models/")[1].split("/revision/")[0]
            return public(repo, "b"*40 if repo.endswith("Idea-VL") else REV)
        self.hub.side_effect = answer
        response = {"modelRecommendations": [
            dict(alias=ALIAS, repoId="lab/Idea-VL", revision="e"*40, reason="candidate"),
            dict(alias=ALIAS, repoId="../../secret"), dict(alias="other", repoId="lab/Ignored")]}
        options = self.draft(response)["bindings"][0]["recommendations"]
        self.assertEqual(len(options), 3)
        self.assertEqual({r["repoId"] for r in options}, {"lab/Idea-VL", "lab/Additional-VL", "lab/Code-VL"})
        self.assertTrue(any("lab/Paper-VL/revision/" + REV in c.args[0] for c in self.hub.call_args_list))
        self.assertEqual(next(r["revision"] for r in options if r["repoId"] == "lab/Idea-VL"), "b"*40)
        self.assertNotIn("secret", str(self.hub.call_args_list))

    def test_untrusted_public_or_incomplete_asset_never_accepted(self):
        folder = self.store()
        (folder / "preprocessor_config.json").unlink()
        self.hub.side_effect = None
        for raw in [public(VLM, tag="text-generation"), public(VLM, files=["config.json"]),
                    public(VLM, gated=True), public(VLM, pin="main"), public("other/vlm")]:
            self.hub.return_value = raw
            response = {"modelRecommendations": [dict(alias=ALIAS, repoId=VLM)]}
            row = self.draft(response)["bindings"][0]
            self.assertFalse(row["recommendations"])
            self.assertFalse(row["repoId"])

    def test_sftp_does_not_follow_external_links(self):
        self.store()
        sftp = self.t.sftp
        normalize = sftp.normalize
        def outside(name):
            return "/outside/private" if name.endswith("config.json") else normalize(name)
        with patch.object(sftp, "normalize", outside), patch.object(sftp, "open", wraps=sftp.open) as read:
            self.assertEqual(rec._inventory(sftp, "/assets", [VLM], self.stop, time.monotonic()+3), [])
            read.assert_not_called()

    def test_embedding_alias_and_multiple_versions(self):
        self.store()
        self.store(VLM, "a"*40)
        self.store(EMBED, "b"*40)
        visual = self.draft()["bindings"][0]
        self.assertEqual(len(visual["recommendations"]), 2)
        self.assertFalse(visual["revision"])
        self.t.guided.pop("inputRequirements")
        server._capture_input_requirements(self.t.guided, json.dumps(
            {"requirements": [{"role":"model","alias":"text-embedding","detail":"文本向量"}]}))
        row = self.draft()["bindings"][0]
        self.assertEqual([m["repoId"] for m in row["recommendations"]], [EMBED])

    def test_confirmed_snapshot_is_reused_and_failing_probe_blocks(self):
        self.store()
        t = self.t
        draft = self.draft()
        t.guided["experimentProtocol"] = draft
        protocol.freeze(t.task, dict(id=draft["id"], values=VALUES, confirmed=True,
                                     models={ALIAS: dict(repoId=VLM, revision=REV)}), "now")
        probe = self.enterContext(patch.object(guided_runner, "check_remote"))
        resolve = self.enterContext(patch.object(guided_runner, "public_model"))
        settings = dict(self.settings, remotePython="/usr/bin/python3")
        probe.return_value = {"load":"ok", "verifiedInterfaces":["vision_logits"]}
        rows = t.ws._check_models(t.id, copy.deepcopy(t.guided), [], settings, self.stop, time.monotonic()+10, policy="auto")
        self.assertEqual(rows[0]["status"], "ready", rows)
        self.assertEqual(settings["preparedModels"][ALIAS], f"/assets/models/{VLM}/{REV}")
        self.assertEqual(probe.call_args.args[-1]["interfaces"], ["vision_logits"])
        probe.side_effect = ModelFailure("MODEL_INTERFACE_MISMATCH", "无法获得 logits")
        rows = t.ws._check_models(t.id, copy.deepcopy(t.guided), [], settings, self.stop, time.monotonic()+10, policy="auto")
        self.assertEqual(rows[0]["reasonCode"], "MODEL_INTERFACE_MISMATCH")
        self.assertNotIn(ALIAS, settings["preparedModels"])
        resolve.assert_not_called()

    def test_legacy_lookup_recovers_contract_from_history(self):
        t = self.t
        t.guided.pop("inputRepairReason")
        t.guided.pop("protocolEnabled")
        t.guided["inputRequirements"] = server.parse_resource_blocker(REPORT.replace('"protocol"', '"unknown"'))
        t.ws._record(t.task, "Experiment blocked: " + REPORT, source="runner")
        for msg in self.logs:
            t.ws._record(t.task, msg, source="runner")
        self.store()
        with patch.object(guided_research, "_ask", return_value={"parameters":[]}), patch.object(server, "discover_catalog") as catalog:
            t.ws.update_models(t.id, {"action": "lookup"})
            t.wait()
            self.assertEqual(t.guided["stage"], "protocol_review", t.task["logs"][-2:])
            self.assertEqual(len(t.guided["experimentProtocol"]["rows"]), 5)
            self.assertEqual(t.guided["experimentProtocol"]["bindings"][0]["revision"], REV)
            catalog.assert_not_called()
