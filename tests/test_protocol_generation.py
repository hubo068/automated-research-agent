"""Cross-file protocol reads, repairs and restart of a six-file experiment."""

import copy
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

import experiment_protocol
import guided_research
from protocol_access import ProtocolAccessError


PATHS = ["data.py", "vlm.py", "retrieval_policy.py", "gating.py", "evaluation.py", "experiment.py"]
MANIFEST = {"summary": "Evaluate the frozen retrieval policy.", "requirements": [], "files": [
    {"path": path, "role": path[:-3], "contract": "Use the shared protocol."} for path in PATHS]}
KEY = "retrieval_policy"
ENTRY = """import json, os
from retrieval_policy import choose as select
args = ('--data-dir', '--output-dir')
protocol = json.loads(os.environ['RESEARCH_PROTOCOL'])
print(protocol['budget']['top_k'], select(protocol))
"""
BAD = "def choose(protocol):\n    return protocol['retrieval_policy']\n"
GOOD = "def choose(protocol):\n    return protocol['budget']['retrieval_policy']\n"
PARAMS = {"budget": {"top_k": 3, KEY: "causal"}}


def six_files(policy=BAD, entry=ENTRY):
    return {**dict.fromkeys(PATHS, '"""Shared experiment module."""\n'), PATHS[2]: policy, PATHS[-1]: entry}


class GenerationTests(unittest.TestCase):
    def setUp(self):
        self.frozen = dict(status="frozen", parameters=copy.deepcopy(PARAMS), models={}, hash="test")
        self.g = dict(workflowVersion=1, baselineReproduction={"status": "skipped"},
                      experimentProtocol=self.frozen, datasets=[])
        self.events, self.saves, self.calls = [], [], []
        self.sources = six_files()

    def generate(self, fix=None, checkpoint=None):
        def ask(task, settings, prompt, data, **kwargs):
            self.calls.append(data)
            if "targetFile" not in data:
                return MANIFEST
            path = data["targetFile"]["path"]
            if "mismatch" in data:
                return dict(path=path, content=fix(data))
            return dict(path=path, content=self.sources[path])
        with patch.object(guided_research, "_ask", side_effect=ask):
            return guided_research.generate_experiment(
                {"guided": self.g}, {}, {"title": "OVO-Bench"}, "", {}, checkpoint=checkpoint,
                save_checkpoint=self.saves.append, on_event=self.events.append)

    def check(self, policy, entry=ENTRY):
        files = [dict(path=p, content=c) for p, c in six_files(policy, entry).items()]
        experiment_protocol.check_code(self.g, {"files": files})

    def test_nested_binding_and_cross_file_calls(self):
        self.check(GOOD, ENTRY.replace("protocol = json.loads(os.environ['RESEARCH_PROTOCOL'])",
                                       "def load(): return json.loads(os.environ['RESEARCH_PROTOCOL'])\nprotocol = load()"))
        self.check(BAD, ENTRY.replace("select(protocol)", "select(protocol['budget'])"))
        self.check("def choose(opts):\n    alias = opts\n    return alias.get('budget')['retrieval_policy']\n")
        self.check("def choose(opts):\n    return opts.get('budget')['retrieval_policy']\n",
                   ENTRY.replace("from retrieval_policy import choose as select", "import retrieval_policy as rp")
                   .replace("select(protocol)", "rp.choose(opts=protocol)"))
        self.frozen["parameters"][KEY] = "causal"
        self.sources[PATHS[2]] = "def choose(settings):\n    return settings.get('retrieval_policy')\n"
        self.generate()
        self.assertEqual(len(self.calls), 7)
        self.assertEqual(self.events[-1]["kind"], "protocol_checked")

    def test_extra_located_in_actual_file_and_corrected_design_runs(self):
        design = self.generate(lambda data: GOOD)
        call = self.calls[-1]
        self.assertEqual(call["targetFile"]["path"], PATHS[2])
        self.assertEqual(call["previous"]["content"], BAD)
        self.assertEqual(self.calls[-2]["protocolCoverage"]["allowed"], ["budget"])
        self.assertIn("retrieval_policy.py:2", call["mismatch"])
        self.assertEqual(call["protocolCheck"]["unexpected"], [KEY])
        self.assertEqual(call["protocolCheck"]["missing"], [])
        self.assertIn("protocol['budget']['retrieval_policy']", call["protocolCheck"]["nestedMatches"][KEY])
        self.assertEqual(self.events[-3]["index"], 3)
        self.assertEqual(self.frozen["parameters"], PARAMS)
        with tempfile.TemporaryDirectory() as directory:
            for row in design["files"]:
                Path(directory, row["path"]).write_text(row["content"], encoding="utf8")
            out = subprocess.check_output([sys.executable, "-B", "experiment.py"], cwd=directory,
                                          env=dict(os.environ, RESEARCH_PROTOCOL=json.dumps(PARAMS)))
            self.assertEqual(out.strip(), b"3 causal")

    def test_imported_protocol_respects_scope_and_mutation_checks(self):
        self.frozen["parameters"][KEY] = "causal"
        self.sources["data.py"] = "import os, json\nconfig = json.loads(os.environ['RESEARCH_PROTOCOL'])\n"
        self.sources[PATHS[2]] = "from data import config as cfg\ndef choose(protocol): return cfg.get('retrieval_policy')\n"
        self.sources[PATHS[-1]] = ENTRY.replace("protocol = json.loads(os.environ['RESEARCH_PROTOCOL'])",
                                               "import data as source\nprotocol = source.config")
        self.generate()
        for addition in ("cfg.pop('budget')", "def override(): cfg['budget']['top_k'] = 9"):
            files = [dict(path=p, content=c + (addition if p == PATHS[2] else "")) for p, c in self.sources.items()]
            with self.assertRaisesRegex(ProtocolAccessError, "不能改写"):
                experiment_protocol.check_code(self.g, {"files": files})

    def test_missing_is_not_extra_or_satisfied_by_unrelated_reads(self):
        self.frozen["parameters"][KEY] = "causal"
        for addition in ("protocol['retrieval_policy']", "def unused(protocol): return protocol['retrieval_policy']",
                         "other = {'retrieval_policy': 4}\nprint(other['retrieval_policy'])"):
            with self.assertRaises(ProtocolAccessError) as caught:
                self.check(GOOD, ENTRY + addition)
            self.assertEqual(caught.exception.report["missing"], [KEY])
            self.assertFalse(caught.exception.report["unexpected"])
            self.assertEqual(caught.exception.path, PATHS[2])
        self.sources[PATHS[2]] = GOOD
        self.generate(lambda data: BAD)
        self.assertEqual(self.calls[-1]["protocolCheck"]["missing"], [KEY])

    def test_invalid_access_is_not_authorization(self):
        for statement in ("print(opts.get('fake', 4))", "opts['budget']['top_k'] = 11", "opts.update({})",
                          "del opts['budget']", "opts['budget'].clear()", "opts = {}", "print(opts[key])"):
            with self.subTest(statement=statement), self.assertRaises(ProtocolAccessError):
                self.check(GOOD, ENTRY + "opts = protocol\n" + statement)

    def test_unproductive_repair_keeps_all_files_and_resumes(self):
        with self.assertRaisesRegex(ValueError, "修正内容重复"):
            self.generate(lambda data: BAD)
        self.assertEqual(len(self.calls), 8)
        saved = copy.deepcopy(self.saves[-1])
        self.assertEqual(len(saved["files"]), 6)
        self.calls.clear()
        self.generate(lambda data: GOOD, checkpoint=saved)
        self.assertEqual([d["targetFile"]["path"] for d in self.calls], [PATHS[2]])
        self.assertEqual(saved["files"][2]["content"], BAD)
        self.assertEqual(self.saves[-1]["files"][2]["content"], GOOD)

    def test_staged_multiple_fixes_do_not_overwrite_checkpoint_on_failure(self):
        self.sources[PATHS[-1]] += "print(protocol['unfrozen'])\n"
        def fix(data):
            return GOOD if data["targetFile"]["path"] == PATHS[2] else "def broken("
        with self.assertRaises(ValueError):
            self.generate(fix)
        self.assertEqual(self.saves[-1]["files"][2]["content"], BAD)
        self.assertEqual([row["targetFile"]["path"] for row in self.calls if "mismatch" in row],
                         [PATHS[2], PATHS[-1]])
        self.generate(lambda data: GOOD if data["targetFile"]["path"] == PATHS[2] else ENTRY,
                      checkpoint=self.saves[-1])
        self.assertEqual(self.events[-1]["paths"], [PATHS[2], PATHS[-1]])

    def test_repair_budget_and_legacy_partial_checkpoint(self):
        with self.assertRaisesRegex(ValueError, "已保留"):
            self.generate(lambda data: BAD + "# try " + str(data["repairAttempt"]))
        self.assertEqual(sum("mismatch" in data for data in self.calls), 3)
        partial = copy.deepcopy(self.saves[-1])
        partial["files"].pop()
        self.calls.clear()
        self.generate(lambda data: GOOD, checkpoint=partial)
        self.assertEqual([row["targetFile"]["path"] for row in self.calls], [PATHS[-1], PATHS[2]])
        self.assertIn("mismatch", self.calls[1])

    def test_changed_protocol_does_not_reuse_stale_checkpoint(self):
        self.generate(lambda data: GOOD)
        self.frozen["hash"] = "changed"
        self.calls.clear()
        self.generate(lambda data: GOOD, checkpoint=self.saves[-1])
        self.assertNotIn("targetFile", self.calls[0])

    def test_conflicting_plan_never_requests_code_changes(self):
        self.g["executionPlan"] = {"arguments": {"run": ["--seed", "7"]}}
        self.frozen["parameters"]["seed"] = 42
        with self.assertRaisesRegex(ValueError, "运行参数"):
            self.generate()
        self.assertEqual(self.calls, [])
