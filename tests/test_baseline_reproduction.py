import hashlib
import threading
import unittest
from unittest.mock import patch

import baseline_reproduction
import guided_research


PAPER = "https://example.org/paper"
QUOTE = "For each row, calculate the mean of its observed values."
ADAPTER = """def run_baseline(data, seed):
    observations = [sum(row) / len(row) for row in data["values"]]
    return {"observations": observations}
"""


def paper_task(excerpt=""):
    return {
        "title": "Reference-method study",
        "guided": {
            "selectedDirectionId": "direction",
            "directions": [{"id": "direction", "referencePaperId": "paper"}],
            "papers": [{"id": "paper", "title": "Published method", "url": PAPER, "excerpt": excerpt}],
            "datasets": [{"name": "values.csv", "source": "/assets/values.csv"}],
        },
    }


def ready_result(quote=QUOTE):
    return {
        "status": "ready",
        "evidence": quote,
        "contract": "data['values'] contains numeric rows. observations contains their means.",
        "content": ADAPTER,
        "requirements": [],
    }


class BaselineReproductionTests(unittest.TestCase):
    def setUp(self):
        self.materials = {"documents": [], "repositories": [], "code": [], "warnings": []}
        collect = patch("baseline_reproduction.collect_baseline_materials", return_value=self.materials)
        collect.start()
        self.addCleanup(collect.stop)

    @patch("guided_research._ask")
    def test_builds_adapter_from_a_continuous_quote_in_the_selected_paper(self, ask):
        ask.return_value = ready_result()
        task = paper_task("The method uses fixed weights. " + QUOTE)

        receipt = baseline_reproduction.reproduce_baseline(task, {}, stop=threading.Event())

        self.assertEqual(receipt["status"], "ready")
        self.assertEqual(receipt["source"], PAPER)
        self.assertEqual(receipt["evidence"], QUOTE)
        self.assertEqual(receipt["files"], [{"path": "baseline.py", "content": ADAPTER}])
        context = ask.call_args.args[3]
        self.assertIn(QUOTE, context["methodEvidence"][0])
        self.assertEqual(context["providedInputs"], [{"name": "values.csv", "type": "existing-server-path"}])

    @patch("baseline_reproduction.read_public_resource")
    @patch("guided_research._ask")
    def test_reproduces_the_explicit_paper_without_other_direction_sources(self, ask, read):
        selected_url = "https://example.org/selected-method"
        task = paper_task("Directional reference uses a different method.")
        task["guided"].update(
            baselineSelection={"mode": "reproduce", "paperId": "related"},
            analyses=[{"paperId": "related", "evidence": [QUOTE], "sourceType": "uploaded_text"}],
            automaticResources=[{"id": "direction-code", "kind": "baseline", "state": "ready",
                                 "repoId": "other/method", "revision": "a" * 40}],
            resourcePlan={"manifest": [{"id": "direction-code", "revision": "a" * 40}]},
        )
        task["guided"]["papers"].append({"id": "related", "title": "Selected method", "url": selected_url})
        ask.return_value = ready_result()

        receipt = baseline_reproduction.reproduce_baseline(task, {}, stop=threading.Event())

        self.assertEqual((receipt["status"], receipt["paperId"], receipt["source"]), ("ready", "related", selected_url))
        self.assertEqual(ask.call_args.args[3]["methodEvidence"], [QUOTE])
        read.assert_not_called()

    @patch("guided_research._ask")
    def test_missing_method_source_fails_without_requesting_generated_code(self, ask):
        task = paper_task()
        task["guided"]["papers"].append({"id": "other", "excerpt": QUOTE})

        receipt = baseline_reproduction.reproduce_baseline(task, {}, stop=threading.Event())

        self.assertEqual(receipt["status"], "failed")
        self.assertIn("缺少可核对", receipt["message"])
        self.assertNotIn("files", receipt)
        ask.assert_not_called()

    @patch("guided_research._ask")
    def test_rejects_a_quote_absent_from_the_source(self, ask):
        ask.return_value = ready_result("The article describes an invented robust median estimator.")

        receipt = baseline_reproduction.reproduce_baseline(paper_task(QUOTE), {}, stop=threading.Event())

        self.assertEqual(receipt["status"], "failed")
        self.assertIn("未能对应", receipt["message"])
        self.assertNotIn("files", receipt)

    @patch("guided_research._ask")
    def test_materials_lead_to_explicit_confirmation_then_are_used_by_the_adapter(self, ask):
        supplement = "https://example.org/supplement.pdf"
        self.materials["documents"] = [
            {"kind": "paper", "source": PAPER, "pages": [{"page": 3, "text": QUOTE}]},
            {"kind": "supplement", "source": supplement,
             "pages": [{"page": 2, "text": "Retain only values that exceed the selected cutoff."}]},
        ]
        threshold = {"id": "cutoff", "label": "Cutoff", "kind": "threshold",
                     "detail": "The supplement defines retention but leaves the cutoff open.", "suggested": .75}
        model = {"id": "model_revision", "label": "Model and revision", "kind": "model",
                 "detail": "The model revision must be selected for local use."}
        task = paper_task()
        ask.return_value = dict(ready_result(), assumptions=[threshold, model])
        pending = baseline_reproduction.reproduce_baseline(task, {}, stop=threading.Event())
        self.assertEqual((pending["status"], pending["mode"]), ("needs_confirmation", "independent"))
        self.assertEqual(pending["assumptions"], [threshold, model])
        self.assertEqual([row["source"] for row in pending["materials"]], [PAPER, supplement])
        self.assertNotIn("files", pending)
        self.assertEqual(ask.call_args.args[3]["referenceDocuments"], self.materials["documents"])

        confirmed = [{"id": row["id"], "label": row["label"], "kind": row["kind"], "value": value}
                     for row, value in zip((threshold, model), (1.5, "research/group-model@d8aa309"))]
        task["guided"]["baselineReproduction"] = dict(pending, confirmedSettings=confirmed)
        ask.return_value = dict(ready_result(), content=(
            '"""Apply the selected study configuration."""\nfrom __future__ import annotations\n\n'
            'def run_baseline(data, seed):\n'
            '    cutoff = BASELINE_SETTINGS["cutoff"]\n'
            '    model = data["models"][BASELINE_SETTINGS["model_revision"]]\n'
            '    return {"observations": [model(x) for x in data["values"] if x > cutoff]}\n'
        ))
        ready = baseline_reproduction.reproduce_baseline(task, {}, stop=threading.Event())
        self.assertEqual(ready["status"], "ready")
        self.assertEqual(ready["confirmedSettings"], confirmed)
        self.assertEqual(ask.call_args.args[3]["confirmedSettings"], confirmed)
        namespace = {}
        exec(ready["files"][0]["content"], namespace)
        inputs = {"values": [1, 2, 3], "models": {"research/group-model@d8aa309": lambda x: 2*x}}
        self.assertEqual(namespace["run_baseline"](inputs, 0), {"observations": [4, 6]})

        ask.return_value = ready_result()
        rejected = baseline_reproduction.reproduce_baseline(task, {}, stop=threading.Event())
        self.assertEqual(rejected["status"], "failed")
        self.assertIn("逐项引用", rejected["message"])

    @patch("guided_research._ask")
    def test_prefers_author_linked_code_when_the_adapter_cites_verified_source(self, ask):
        pinned = "https://github.com/paper-authors/published-method/tree/" + "a" * 40
        self.materials["repositories"] = [{"source": pinned, "repoId": "paper-authors/published-method",
                                            "revision": "a" * 40, "provenance": "Paper code link"}]
        self.materials["code"] = [{"source": pinned, "repoId": "paper-authors/published-method",
                                   "revision": "a" * 40, "path": "original.py", "content": f"# {QUOTE}\n{ADAPTER}"}]
        ask.return_value = ready_result()
        receipt = baseline_reproduction.reproduce_baseline(paper_task(), {}, stop=threading.Event())
        self.assertEqual((receipt["status"], receipt["mode"], receipt["source"], receipt["revision"]),
                         ("ready", "official", pinned, "a" * 40))
        self.assertEqual(receipt["materials"][0]["status"], "verified")

    @patch("baseline_reproduction.discover_baseline_model_choices")
    @patch("guided_research._ask")
    def test_review_keeps_verified_paper_values_and_selectable_independent_options(self, ask, discover):
        published = "For neighbourhood weighting use gamma = 0.5 in all reported runs."
        self.materials["documents"] = [{"kind": "paper", "source": PAPER,
                                        "pages": [{"page": 4, "text": published}]}]
        revision = "a" * 40
        source = "https://huggingface.co/example/encoder/tree/" + revision
        pool = [
            {"value": "/assets/encoder", "label": "Local encoder", "availability": "server", "revision": revision},
            {"value": "example/encoder@" + revision, "label": "Public encoder", "availability": "public",
             "revision": revision, "source": source},
        ]
        discover.return_value = ({"encoder": pool}, [])
        hints = {"pipeline": "sentence-similarity", "terms": ["encoder"], "repoIds": ["example/encoder"]}
        ask.return_value = {
            "status": "needs_confirmation",
            "assumptions": [
                {"id": "high", "label": "High threshold", "kind": "threshold", "detail": "Separates the top bin.",
                 "greaterThan": "low",
                 "options": [{"value": .67, "label": "Trial", "detail": "Exercise the high branch."},
                             {"value": .75, "label": "Strict", "detail": "Checks the high branch at a stricter cutoff."},
                             {"value": .67, "detail": "Duplicate"},
                             {"value": "outside", "detail": "Invalid"}]},
                {"id": "low", "label": "Low threshold", "kind": "threshold", "detail": "Separates the bottom bin.",
                 "options": [{"value": .33, "label": "Trial", "detail": "Exercise the low branch."}]},
                {"id": "encoder", "label": "Text encoder", "kind": "model", "detail": "Computes similarity.",
                 "suggested": "unverified/encoder", "modelSearch": hints},
            ],
            "publishedSettings": [
                {"label": "Weight gamma", "value": "0.5", "evidence": published},
                {"label": "Extra window", "value": "30", "evidence": "An absent source sentence with 30."},
            ],
        }
        prepared = baseline_reproduction.reproduce_baseline(paper_task(), {}, stop=threading.Event())
        self.assertEqual(prepared["status"], "needs_confirmation")
        high, low, model = prepared["assumptions"]
        self.assertEqual(high["greaterThan"], low["id"])
        self.assertEqual([option["value"] for option in high["options"]], [.67, .75])
        self.assertTrue(all(option["availability"] == "trial" for option in high["options"]))
        self.assertEqual(model["options"], pool)
        self.assertNotIn("suggested", model)
        self.assertEqual(discover.call_args.args[1][0]["modelSearch"], hints)
        self.assertEqual(prepared["publishedSettings"], [
            {"label": "Weight gamma", "value": "0.5", "source": PAPER, "page": 4, "detail": published},
        ])
        self.assertNotIn("files", prepared)

    @patch("baseline_reproduction.read_public_resource")
    @patch("guided_research._ask")
    def test_verifies_publisher_bytes_before_using_them_as_source_evidence(self, ask, fetch):
        source = "https://github.com/team/benchmark/tree/" + "a" * 40
        direct = "https://raw.githubusercontent.com/team/benchmark/" + "a" * 40 + "/method.py"
        upstream = f"# {QUOTE}\n{ADAPTER}".encode("utf-8")
        task = paper_task()
        manifest = {
            "id": "published-method", "revision": "a" * 40, "entry": "method.py",
            "files": [{"path": "method.py", "source": direct, "size": len(upstream),
                       "sha256": hashlib.sha256(upstream).hexdigest()}],
        }
        task["guided"].update(
            automaticResources=[{"id": manifest["id"], "state": "ready", "kind": "baseline",
                                 "revision": manifest["revision"], "source": source}],
            resourcePlan={"manifest": [manifest]},
        )
        fetch.return_value = upstream
        ask.return_value = ready_result()

        receipt = baseline_reproduction.reproduce_baseline(task, {}, stop=threading.Event())

        self.assertEqual((receipt["status"], receipt["source"], receipt["revision"]),
                         ("ready", source, manifest["revision"]))
        self.assertEqual(fetch.call_args.args[0], direct)
        self.assertEqual(ask.call_args.args[3]["verifiedSourceFiles"][0]["content"], upstream.decode("utf-8"))

        ask.reset_mock()
        fetch.return_value = b"x" + upstream[1:]
        rejected = baseline_reproduction.reproduce_baseline(task, {}, stop=threading.Event())

        self.assertEqual(rejected["status"], "failed")
        ask.assert_not_called()

    def test_static_check_rejects_invalid_syntax_wrong_entry_and_placeholders(self):
        self.assertEqual(baseline_reproduction.validate_baseline_code(ADAPTER)["path"], "baseline.py")
        invalid = (
            "def run_baseline(data, seed)\n    return data",
            "def different(data, seed):\n    return data",
            "def run_baseline(data, seed, options=None):\n    return data",
            "async def run_baseline(data, seed):\n    return data",
            "def run_baseline(data, seed):\n    pass",
            "def run_baseline(data, seed):\n    return {}",
            "def run_baseline(data, seed):\n    return 0",
            "def run_baseline(data, seed):\n    return {'observations': [1, 2, 3]}",
            "def run_baseline(data, seed):\n    def _unused():\n        return data['values']",
            "def run_baseline(data, seed):\n    yield data\n    return {'observations': data['values']}",
        )
        for content in invalid:
            with self.subTest(content=content), self.assertRaises(ValueError):
                baseline_reproduction.validate_baseline_code(content)

    def test_experiment_keeps_the_verified_adapter_and_calls_it(self):
        verified = {"path": "baseline.py", "content": ADAPTER}
        receipt = {"status": "ready", "files": [verified], "requirements": []}
        coupled = {"path": "experiment.py", "content": "from baseline import run_baseline as original\noriginal(data, seed)\n"}
        design = {"files": [verified, coupled]}
        self.assertIs(baseline_reproduction.validate_experiment_baseline(design, receipt), design)

        modified = dict(verified, content=ADAPTER + "\n# altered during candidate generation\n")
        with self.assertRaisesRegex(ValueError, "须沿用"):
            baseline_reproduction.validate_experiment_baseline({"files": [modified, coupled]}, receipt)

        unused = dict(coupled, content="from baseline import run_baseline as original\n")
        with self.assertRaisesRegex(ValueError, "未接入"):
            baseline_reproduction.validate_experiment_baseline({"files": [verified, unused]}, receipt)

    def test_candidate_only_requires_a_skip_and_prevents_using_the_local_baseline(self):
        candidate = {"path": "experiment.py", "content": "from candidate import run_candidate\nrun_candidate(data, seed)\n"}
        design = {"files": [candidate]}
        skipped = {"status": "skipped"}
        self.assertIs(baseline_reproduction.validate_experiment_baseline(design, skipped), design)
        with self.assertRaisesRegex(ValueError, "先处理"):
            baseline_reproduction.validate_experiment_baseline(design, {"status": "failed"})

        old = {"path": "baseline.py", "content": ADAPTER}
        with self.assertRaisesRegex(ValueError, "不能包含本地基线"):
            baseline_reproduction.validate_experiment_baseline({"files": [candidate, old]}, skipped)

        import_old = dict(candidate, content="import baseline as original\noriginal.run_baseline(data, seed)\n")
        with self.assertRaisesRegex(ValueError, "不能调用"):
            baseline_reproduction.validate_experiment_baseline({"files": [import_old]}, skipped)


class CandidateGenerationTests(unittest.TestCase):
    @patch("guided_research._ask")
    def test_model_planned_candidate_reuses_verified_baseline_files_and_requirements(self, ask):
        task = paper_task(QUOTE)
        artifact = {"path": "baseline.py", "content": ADAPTER}
        receipt = {"status": "ready", "source": PAPER, "contract": "Use data['values'].",
                   "files": [artifact], "requirements": ["numpy"]}
        task["guided"].update(workflowVersion=1, baselineReproduction=receipt)
        experimental = {"path": "experiment.py",
                        "content": "from baseline import run_baseline\nARGS = ('--data-dir', '--output-dir')\n"
                                   "def run(data, seed):\n    return run_baseline(data, seed)\n"}
        ask.side_effect = [
            {"summary": "Fixed experiment", "files": [{"path": "experiment.py", "role": "Run each method",
                                                       "contract": "Define the experiment entry point."}],
             "requirements": ["scipy"]},
            experimental,
        ]
        checkpoints = []

        design = guided_research.generate_experiment(task, {}, {"title": "Compare means"}, "", {},
                                                     save_checkpoint=checkpoints.append)

        self.assertEqual(design["files"], [artifact, experimental])
        self.assertEqual(design["requirements"], ["scipy", "numpy"])
        self.assertEqual(ask.call_count, 2)
        observed = ask.call_args_list[0].args[3]["publishedBaseline"]
        self.assertEqual(observed["sha256"], hashlib.sha256(ADAPTER.encode()).hexdigest())
        self.assertEqual(checkpoints[-1]["files"], [artifact, experimental])

    def test_local_fallback_preserves_candidate_only_and_legacy_workflows(self):
        for candidate_only in (False, True):
            with self.subTest(candidate_only=candidate_only):
                task = paper_task(QUOTE)
                if candidate_only:
                    task["guided"].update(workflowVersion=1, baselineReproduction={"status": "skipped"})
                generated = []

                def ask(_task, _settings, _instructions, payload, **_):
                    if "targetFile" not in payload:
                        raise ValueError("Simulated manifest failure")
                    path = payload["targetFile"]["path"]
                    generated.append(path)
                    content = {
                        "experiment.py": "ARGS = ('--data-dir', '--output-dir')\n",
                        "candidate.py": "def run_candidate(data, seed):\n    return {'observations': data['values']}\n",
                        "baseline.py": ADAPTER,
                        "data.py": "def load_data(data_dir, seed):\n    return data_dir\n",
                        "evaluation.py": "def evaluate(data, outputs):\n    return outputs\n",
                    }[path]
                    return {"path": path, "content": content}

                with patch("guided_research._ask", side_effect=ask):
                    design = guided_research.generate_experiment(task, {}, {"title": "Compare means"}, "", {})

                files = {file["path"]: file["content"] for file in design["files"]}
                self.assertNotIn("methods.py", generated)
                self.assertEqual("baseline.py" in files, not candidate_only)
                if candidate_only:
                    self.assertNotIn("run_baseline", files["methods.py"])
                else:
                    self.assertIn("run_baseline", files["methods.py"])


if __name__ == "__main__":
    unittest.main()
