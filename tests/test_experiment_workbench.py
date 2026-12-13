import json
import shutil
import threading
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch
from uuid import uuid4

import server
import guided_runner
from test_guided_dataset_preparation import FakeSFTP


ENTRY = """import argparse
parser = argparse.ArgumentParser()
parser.add_argument('--data-dir', required=True)
parser.add_argument('--output-dir', required=True)
args = parser.parse_args()
"""
CANDIDATE = "def run_candidate(data, seed):\n    return {'observations': data['rows']}\n"
DESIGN = {"files": [{"path": "experiment.py", "content": ENTRY}, {"path": "candidate.py", "content": CANDIDATE}],
          "requirements": []}


class ExperimentWorkbenchTests(unittest.TestCase):
    def setUp(self):
        path = Path.cwd() / (".test-workbench-" + uuid4().hex[:10])
        path.mkdir()
        self.addCleanup(shutil.rmtree, path)
        self.workspace = server.Workspace(path, seed_demo=False)
        self.addCleanup(self.workspace.close)
        pause_persistence = patch.object(self.workspace, "_save")
        pause_persistence.start()
        self.addCleanup(pause_persistence.stop)
        self.workspace.settings.update(remoteHost="lab.example.org", remoteUser="researcher", codeDir="/experiments",
                                       assetRoot="/assets")
        task = server.new_task({"title": "Video comparison", "goal": "Check matched data", "mode": "ssh",
                                "guided": True, "evaluationMode": "open"})
        task.update(plan=[{"title": "Compare methods"}], gpuRequest={"mode": "cpu", "uuid": ""})
        task["guided"] = {
            "workflowVersion": 1, "stage": "data", "selectedDirectionId": "chosen", "environmentNotes": "",
            "environment": {}, "papers": [], "analyses": [], "notes": "", "design": None,
            "directions": [{"id": "chosen"}], "target": self.workspace._remote_target(),
            "datasets": [{"name": "questions.json", "source": "/assets/questions.json"}],
        }
        self.task_id = task["id"]
        self.workspace.tasks[self.task_id] = task
        self.workspace.run_configs[self.task_id] = self.workspace._task_settings(task)
        self.jobs = []

    @property
    def task(self):
        return self.workspace.tasks[self.task_id]

    def pending_thread(self, target, args, daemon):
        return Mock(start=lambda: self.jobs.append((target, args)))

    def execute_pending(self):
        while self.jobs:
            target, args = self.jobs.pop(0)
            target(*args)

    def generate(self, task_id, snapshot, stop, settings):
        self.workspace.tasks[task_id]["guided"]["design"] = DESIGN.copy()
        return DESIGN.copy()

    def start_reproduction(self):
        self.assertEqual(self.task["guided"]["stage"], "baseline_review")
        self.assertEqual(self.task["guided"]["baselineReproduction"]["status"], "optional")
        self.workspace.update_baseline_reproduction(self.task_id, {"action": "start"})
        self.execute_pending()

    def test_failed_reproduction_can_be_skipped_then_reviewed_without_starting_an_experiment(self):
        source = self.task["guided"]["datasets"]
        baseline = {"status": "failed", "message": "发布代码缺少入口。", "source": "reference", "revision": ""}
        with (
            patch.object(server.threading, "Thread", side_effect=self.pending_thread),
            patch.object(server, "prepare_guided_datasets", return_value=(source, [])) as prepare,
            patch.object(server, "prepare_guided_resources", return_value=([], [])),
            patch.object(server, "reproduce_baseline", return_value=baseline) as reproduce,
            patch.object(self.workspace, "_resolve_guided_resources", return_value=([], [])),
            patch.object(self.workspace, "_design_guided_experiment", side_effect=self.generate),
            patch.object(server, "run_generated", return_value=1) as launch,
        ):
            self.workspace._dispatch()
            self.execute_pending()
            reproduce.assert_not_called()
            self.start_reproduction()
            self.assertEqual(self.task["guided"]["stage"], "baseline_review")
            self.assertEqual(self.task["guided"]["baselineReproduction"]["message"], "发布代码缺少入口。")
            self.assertEqual(self.task["attempt"], 1)
            launch.assert_not_called()
            self.workspace.update_baseline_reproduction(self.task_id, {"action": "skip", "reason": "先独立验证候选方法。"})
            self.execute_pending()
            self.assertEqual(self.task["guided"]["stage"], "candidate_review")
            self.assertEqual(self.task["guided"]["baselineReproduction"]["status"], "skipped")
            self.assertEqual(self.task["guided"]["baselineReproduction"]["failure"], "发布代码缺少入口。")
            self.assertEqual(self.task["guided"]["candidateImplementation"]["status"], "ready")
            launch.assert_not_called()
            with self.assertRaises(server.InputError):
                self.workspace.update_candidate_implementation(self.task_id, {
                    "action": "save", "files": [{"path": "candidate.py", "content": "def broken("}],
                })
            self.workspace.update_candidate_implementation(self.task_id, {"action": "save", "files": [
                {"path": "candidate.py", "content": CANDIDATE + "\n# Researcher checked the inputs.\n"}]})
            messages = self.workspace.discuss_decision(self.task_id, {"message": "请运行实验。"})
            self.assertEqual(messages[-1]["taskAction"]["action"], "run_experiment")
            self.execute_pending()
            self.assertEqual(prepare.call_count, 1)
            self.assertEqual(reproduce.call_count, 1)
            launch.assert_called_once()
            self.assertIn("Researcher checked", launch.call_args.args[1]["files"][1]["content"])
            self.assertEqual(self.task["attempt"], 1)

    def test_47_task_missing_model_edit_bind_recheck_and_run_without_regeneration(self):
        source = self.task["guided"]["datasets"]
        events = []
        def check(settings, rows, resources, emit, stop, until, progress, *, policy):
            self.assertNotIn("gpuAllocation", self.task)
            self.assertEqual(self.task["guided"]["stage"], "data")
            self.assertGreater(until, 0)
            for row in rows:
                events.append((row["repoId"], policy))
                if row.get("manualPath"):
                    row.update(status="ready", serverPath=row["manualPath"], load="CPU 离线加载通过")
                else:
                    row.update(status="blocked", message="缺少权重分片")
            return rows
        with (
            patch.object(server.threading, "Thread", side_effect=self.pending_thread),
            patch.object(server, "prepare_guided_datasets", return_value=(source, [])),
            patch.object(server, "prepare_guided_resources", return_value=([], [])),
            patch.object(server, "prepare_guided_models", side_effect=check),
            patch.object(self.workspace, "_resolve_guided_resources", return_value=([], [])),
            patch.object(self.workspace, "_design_guided_experiment", side_effect=self.generate) as generate,
            patch.object(server, "run_generated", return_value=1) as run,
        ):
            self.workspace._dispatch()
            self.execute_pending()
            self.workspace.update_baseline_reproduction(self.task_id, {"action": "skip"})
            self.execute_pending()
            # Simulate an old candidate after restarting the service, before model receipts existed.
            guided = self.task["guided"]
            guided.pop("modelAssets", None)
            self.workspace.workflow_inputs.clear()
            code = CANDIDATE + "\nfrom transformers import AutoModel\nm=AutoModel.from_pretrained('lab/model')\n"
            self.workspace.update_candidate_implementation(self.task_id, {"action": "save", "files": [
                {"path": "candidate.py", "content": code}]})
            self.execute_pending()
            self.assertEqual(self.task["guided"]["stage"], "data_error")
            self.assertEqual(self.task["guided"]["dataPreparation"]["status"], "failed")
            run.assert_not_called()
            [row] = self.task["guided"]["modelAssets"]
            with self.assertRaises(server.InputError):
                self.workspace.update_models(self.task_id, {"action": "bind", "key": row["key"], "path": "../unsafe"})
            self.workspace.update_models(self.task_id, {"action": "bind", "key": row["key"], "path": "/models/local"})
            self.execute_pending()
            self.assertEqual(self.task["guided"]["stage"], "candidate_review")
            self.assertEqual(self.task["guided"]["dataPreparation"]["modelReady"], 1)
            self.assertEqual(self.task["guided"]["design"]["files"][1]["content"], code)
            run.assert_not_called()
            self.workspace.update_candidate_implementation(self.task_id, {"action": "run"})
            self.execute_pending()
            self.assertEqual(events, [("lab/model", "auto"), ("lab/model", "lookup"), ("lab/model", "auto")])
            run.assert_called_once()
            self.assertEqual(run.call_args.args[0]["preparedModels"], {"lab/model": "/models/local"})
            self.assertEqual(self.task["attempt"], 1)
            generate.assert_called_once()

    def test_model_in_new_code_returns_to_preparation_without_gpu_or_lost_design(self):
        source = self.task["guided"]["datasets"]
        def generate(*_):
            design = dict(DESIGN, files=[DESIGN["files"][0], {"path": "candidate.py",
                          "content": CANDIDATE + "\nmodel = AutoModel.from_pretrained('group/main')\n"}])
            self.task["guided"]["design"] = design
            return design
        def missing(settings, rows, *args, **options):
            return [dict(r, status="blocked", message="缺少权重") for r in rows]
        with (
            patch.object(server.threading, "Thread", side_effect=self.pending_thread),
            patch.object(server, "prepare_guided_datasets", return_value=(source, [])),
            patch.object(server, "prepare_guided_resources", return_value=([], [])),
            patch.object(server, "prepare_guided_models", side_effect=missing),
            patch.object(self.workspace, "_resolve_guided_resources", return_value=([], [])),
            patch.object(self.workspace, "_design_guided_experiment", side_effect=generate),
            patch.object(server, "run_generated") as run,
        ):
            self.workspace._dispatch()
            self.execute_pending()
            self.workspace.update_baseline_reproduction(self.task_id, {"action": "skip"})
            self.execute_pending()
            guided = self.task["guided"]
            self.assertEqual(guided["stage"], "data_error")
            self.assertIn("group/main", guided["design"]["files"][1]["content"])
            self.assertEqual(guided["candidateImplementation"]["status"], "ready")
            self.assertTrue(self.workspace._can_prepare_models(self.task))
            run.assert_not_called()

    def test_model_alias_is_bound_to_the_input_contract_before_run(self):
        source = self.task["guided"]["datasets"]
        alias = "qwen3_vl_8b_instruct"
        repo = "Qwen/Qwen3-VL-8B-Instruct"
        path = "/assets/models/" + repo + "/" + "c"*40
        missing = [{"kind": "model", "alias": alias, "label": "视觉模型", "required": True,
                    "evidence": "协议所需模型", "requirementId": "req1", "stage": "run"}]
        def check(settings, rows, resources, emit, stop, until, progress, *, policy):
            [row] = rows
            self.assertEqual(row["repoId"], repo)
            self.assertEqual(row["aliases"], [alias])
            self.assertNotIn("gpuAllocation", self.task)
            row.update(status="ready", serverPath=path, revision="c"*40, source="https://huggingface.co/" + repo)
            return rows
        with (
            patch.object(server.threading, "Thread", side_effect=self.pending_thread),
            patch.object(server, "prepare_guided_datasets", return_value=(source, [])),
            patch.object(server, "prepare_guided_resources", return_value=([], [])),
            patch.object(server, "prepare_guided_models", side_effect=check),
            patch.object(self.workspace, "_resolve_guided_resources", return_value=([], missing)),
            patch.object(self.workspace, "_design_guided_experiment", side_effect=self.generate),
            patch.object(server, "run_generated", return_value=1) as run,
        ):
            self.workspace._dispatch()
            self.execute_pending()
            guided = self.task["guided"]
            self.assertEqual(guided["stage"], "baseline_review")
            self.assertEqual(guided["missingResources"], [])
            [row] = guided["automaticResources"]
            self.assertEqual((row["id"], row["repoId"], row["revision"]), (alias, repo, "c"*40))
            self.workspace.update_baseline_reproduction(self.task_id, {"action": "skip"})
            self.execute_pending()
            run.assert_not_called()
            self.workspace.update_candidate_implementation(self.task_id, {"action": "run"})
            self.execute_pending()
            run.assert_called_once()
            self.assertEqual(run.call_args.args[0]["preparedModels"], {repo: path, alias: path})
            [resource] = run.call_args.kwargs["prepared_resources"]
            self.assertEqual((resource["id"], resource["path"], resource["stage"]), (alias, path, "run"))

    def test_exit_69_recovery_reuses_both_pinned_models_under_their_original_aliases(self):
        guided = self.task["guided"]
        guided.update(baselineReproduction={"status": "skipped"}, environment={"pythonExecutable": "/usr/bin/python3"})
        names = {"qwen3_embedding_06b": "Qwen/Qwen3-Embedding-0.6B", "qwen3_vl_8b_instruct": "Qwen/Qwen3-VL-8B-Instruct"}
        pinned = [{"id": name, "kind": "model", "repoId": repo, "revision": "c"*40, "entry": "",
                   "label": name, "source": "https://huggingface.co/" + repo} for name, repo in names.items()]
        detail = json.dumps({"requirements": [
            {"role": "model", "label": name, "alias": name, "stage": "freeze",
             "detail": "需要指定版本的 config.json 和本地 safetensors 权重"} for name in names]})
        sftp = FakeSFTP(self.workspace.data_dir)
        sftp.mkdir("/experiments")
        deployments = []

        def check(settings, rows, *args, **kwargs):
            for row in rows:
                row.update(status="ready", serverPath="/assets/" + row["aliases"][0], revision="c"*40)
            return rows

        def ssh(settings, emit, stop, deadline, operation, label, **kwargs):
            return operation(SimpleNamespace(open_sftp=lambda: sftp), emit, stop, deadline)

        def experiment(client, command, emit, abort, deadline):
            configs = sftp.path("/experiments").glob("r-*/attempt-*/.research-config.json")
            config = next(path for path in configs if path not in deployments)
            deployments.append(config)
            emit({"kind": "log", "message": emit.__self__.marker + '{"kind":"allocation","gpu":null}'})
            emit({"kind": "log", "message": guided_runner.RUN_MARKER})
            if len(deployments) == 1:
                emit({"kind": "log", "message": "Experiment blocked: " + detail})
                return 69
            return 0

        with (
            patch.object(server.threading, "Thread", side_effect=self.pending_thread),
            patch.object(server, "prepare_guided_datasets", return_value=(guided["datasets"], [])),
            patch.object(server, "discover_catalog", return_value=([], [], [])),
            patch.object(server, "plan_experiment_resources", return_value={"requirements": []}),
            patch.object(server, "prepare_guided_models", side_effect=check),
            patch.object(self.workspace, "_design_guided_experiment", side_effect=self.generate) as generate,
            patch.object(guided_runner, "_protected_ssh", ssh),
            patch.object(guided_runner, "_select_python", return_value=guided["environment"]),
            patch.object(guided_runner, "_stream_ssh", experiment),
        ):
            with patch.object(server, "resolve_requirements", return_value=(pinned, [])):
                self.workspace._dispatch()
                self.execute_pending()
            guided = self.task["guided"]
            guided["resourcesUsedByDesign"] = server._resources_used_by_design(guided["automaticResources"])
            self.workspace.update_candidate_implementation(self.task_id, {"action": "run"})
            self.execute_pending()
            self.assertEqual(len(deployments), 2, self.task.get("decision"))
            generate.assert_called_once()
            first, retry = [json.loads(p.read_text(encoding="utf-8")) for p in deployments]
            self.assertEqual(first["datasets"], retry["datasets"])
            self.assertEqual([row["name"] for row in retry["datasets"]], ["questions.json", *names])
            bindings = json.loads(retry["runEnvironment"]["RESEARCH_RESOURCE_BINDINGS"])
            self.assertCountEqual(bindings.values(), names)
            self.assertEqual(self.task["attempt"], 1)

    def test_49_retry_shares_a_model_across_requirements_without_regenerating_code(self):
        guided = self.task["guided"]
        guided.update(stage="finished", design=DESIGN.copy(), baselineReproduction={"status": "skipped"})
        alias = "qwen3_vl_8b_instruct"
        detail = json.dumps({"requirements": [{"role": "model", "alias": alias, "stage": step}
                                             for step in ("report", "run")]})
        server._capture_input_requirements(guided, detail)
        requirements = guided["inputRequirements"]["requirements"]
        proposal = {"requirements": [{"kind": "model", "requirementId": req["id"]} for req in requirements]}
        self.task.update(status="decision", decision=server.decision_for(self.task, "数据别名不能重复。"))

        def check(settings, rows, resources, emit, stop, until, progress, *, policy):
            [row] = rows
            row.update(status="ready", serverPath="/assets/net", revision="c" * 40)
            return rows

        with (
            patch.object(server.threading, "Thread", side_effect=self.pending_thread),
            patch.object(server, "prepare_guided_datasets", return_value=(guided["datasets"], [])),
            patch.object(server, "discover_catalog", return_value=([], [], [])),
            patch.object(server, "plan_experiment_resources", return_value=proposal),
            patch.object(server, "prepare_guided_models", side_effect=check),
            patch.object(self.workspace, "_design_guided_experiment") as generate,
            patch.object(server, "run_generated", return_value=1) as run,
        ):
            self.workspace.decide(self.task_id, {"option": "revise"})
            self.execute_pending()
            self.assertEqual(self.task["guided"]["stage"], "candidate_review", self.task.get("decision"))
            self.workspace.update_candidate_implementation(self.task_id, {"action": "run"})
            self.execute_pending()
            generate.assert_not_called()
            run.assert_called_once()
            kwargs = run.call_args.kwargs
            bindings = kwargs["prepared_resources"]
            self.assertEqual({row["requirementId"] for row in bindings}, {row["id"] for row in requirements})
            self.assertEqual(server.execution_resource_inputs(kwargs["prepared_datasets"], bindings),
                             ([{"name": alias, "source": "/assets/net"}], {alias: "run"}))

    def test_conflicting_models_cannot_overwrite_one_another_by_alias(self):
        resources = [{"id": "backbone", "kind": "model", "repoId": repo} for repo in ("group/one", "group/two")]
        with patch.object(server, "prepare_guided_models") as prepare:
            with self.assertRaisesRegex(server.DatasetPreparationError, "backbone"):
                self.workspace._check_models(self.task_id, self.task["guided"], resources, {},
                                             threading.Event(), 30, policy="auto")
            prepare.assert_not_called()

    def test_conflicting_dataset_and_model_stop_during_preparation(self):
        guided = self.task["guided"]
        source = guided["datasets"]
        alias = source[0]["name"]
        missing = [{"kind": "model", "alias": alias, "required": True, "label": "模型", "evidence": "模型: lab/net"}]

        def check(settings, rows, *args, **kwargs):
            [row] = rows
            row.update(status="ready", serverPath="/assets/net")
            return rows

        with (
            patch.object(server.threading, "Thread", side_effect=self.pending_thread),
            patch.object(server, "prepare_guided_datasets", return_value=(source, [])),
            patch.object(self.workspace, "_resolve_guided_resources", return_value=([], missing)),
            patch.object(server, "prepare_guided_models", side_effect=check),
            patch.object(server, "run_generated") as run,
        ):
            self.workspace._dispatch()
            self.execute_pending()
            self.assertEqual(guided["stage"], "data_error")
            self.assertIn(alias, guided["error"])
            self.assertIn("不同路径", guided["error"])
            self.assertFalse(guided["lastExperiment"]["executionReached"])
            run.assert_not_called()

    def test_model_auto_download_is_persisted_and_mirror_must_be_a_public_origin(self):
        with self.assertRaises(server.InputError):
            self.workspace.update_settings({"modelMirror": "https://127.0.0.1"})
        with self.assertRaises(server.InputError):
            self.workspace.update_settings({"modelAutoDownload": "true"})
        self.workspace.update_settings({"modelAutoDownload": False, "modelMirror": "https://models.example.org/"})
        settings = self.workspace._task_settings()
        self.assertIs(settings["modelAutoDownload"], False)
        self.assertEqual(settings["modelMirror"], "https://models.example.org")

    def test_optional_execution_assets_do_not_prevent_code_review_or_bypass_required_run_inputs(self):
        source = self.task["guided"]["datasets"]
        missing = [{"kind": "model", "label": "共享模型", "evidence": "固定版本尚未核实。"}]
        with (
            patch.object(server.threading, "Thread", side_effect=self.pending_thread),
            patch.object(server, "prepare_guided_datasets", return_value=(source, [])),
            patch.object(server, "prepare_guided_resources", return_value=([], [])),
            patch.object(server, "reproduce_baseline", return_value={"status": "failed", "message": "文献来源待核实。"}),
            patch.object(self.workspace, "_resolve_guided_resources", return_value=([], missing)),
            patch.object(self.workspace, "_design_guided_experiment", side_effect=self.generate),
            patch.object(server, "run_generated") as launch,
        ):
            self.workspace._dispatch()
            self.execute_pending()
            self.assertEqual(self.task["guided"]["dataPreparation"]["status"], "ready")
            self.workspace.update_baseline_reproduction(self.task_id, {"action": "skip"})
            self.execute_pending()
            self.workspace.update_candidate_implementation(self.task_id, {"action": "run"})
            self.execute_pending()
            self.assertEqual(self.task["guided"]["stage"], "candidate_review")
            self.assertIn("共享模型", self.task["guided"]["candidateImplementation"]["message"])
            launch.assert_not_called()

    def test_skipped_reproduction_leaves_historical_comparison_requirements_for_review(self):
        guided = self.task["guided"]
        guided["baselineReproduction"] = {"status": "skipped"}
        guided["missingResources"] = [{"kind": "baseline", "label": "文献方法"}]
        self.assertEqual(self.workspace._workflow_run_blocker(guided), "")
        requirement = {"id": "baseline", "role": "baseline", "routeId": "", "alias": "published"}
        guided["inputRequirements"] = {"requirements": [requirement]}
        self.assertEqual(server._active_input_requirements(guided), [])
        self.assertEqual(server._active_input_requirements(guided, include_comparison=True), [requirement])
        self.assertEqual(self.workspace._workflow_run_blocker(guided), "")
        guided["executionPlan"] = {"inputs": [{"alias": "published"}]}
        self.assertIn("仍映射文献基线", self.workspace._workflow_run_blocker(guided))

    def test_new_method_can_be_selected_without_ever_running_literature_reproduction(self):
        prepared = self.task["guided"]["datasets"]
        with (
            patch.object(server.threading, "Thread", side_effect=self.pending_thread),
            patch.object(server, "prepare_guided_datasets", return_value=(prepared, [])) as prepare,
            patch.object(server, "prepare_guided_resources", return_value=([], [])),
            patch.object(server, "reproduce_baseline") as reproduce,
            patch.object(self.workspace, "_resolve_guided_resources", return_value=([], [])),
            patch.object(self.workspace, "_design_guided_experiment", side_effect=self.generate) as generate,
            patch.object(server, "run_generated") as launch,
        ):
            self.workspace._dispatch()
            self.execute_pending()
            self.assertEqual(self.task["guided"]["baselineReproduction"]["status"], "optional")
            self.assertEqual(self.task["status"], "decision")
            self.assertTrue(self.workspace._can_manage_workflow_stage(self.task, "baseline_review"))
            generate.assert_not_called()
            reproduce.assert_not_called()
            self.workspace.update_baseline_reproduction(self.task_id, {"action": "skip"})
            self.execute_pending()
            self.assertEqual(self.task["guided"]["stage"], "candidate_review")
            skipped = self.task["guided"]["baselineReproduction"]
            self.assertEqual(skipped["status"], "skipped")
            self.assertEqual(skipped["failure"], "")
            self.assertEqual(self.task["attempt"], 1)
            prepare.assert_called_once()
            generate.assert_called_once()
            reproduce.assert_not_called()
            launch.assert_not_called()

    def test_confirming_baseline_options_reuses_prepared_data_and_preserves_values_on_retry(self):
        materials = [{"kind": "paper", "title": "Article", "source": "https://example.org/paper", "status": "read"}]
        needs_confirmation = {
            "status": "needs_confirmation", "mode": "independent", "message": "请确认文献缺失的配置。",
            "materials": materials, "assumptions": [
                {"id": "cutoff", "kind": "threshold", "label": "阈值", "detail": "论文未给出数值。", "suggested": 0.3},
                {"id": "model_revision", "kind": "model", "label": "模型版本", "detail": "论文未固定版本。"},
            ],
        }
        failed = {"status": "failed", "message": "临时无法生成代码。"}
        ready = {"status": "ready", "mode": "independent", "message": "已完成语法和入口检查。",
                 "assumptions": [], "confirmedSettings": []}
        with (
            patch.object(server.threading, "Thread", side_effect=self.pending_thread),
            patch.object(server, "prepare_guided_datasets", return_value=(self.task["guided"]["datasets"], [])) as prepare,
            patch.object(server, "prepare_guided_resources", return_value=([], [])),
            patch.object(server, "reproduce_baseline", side_effect=[needs_confirmation, failed, ready]) as reproduce,
            patch.object(self.workspace, "_resolve_guided_resources", return_value=([], [])),
            patch.object(self.workspace, "_design_guided_experiment", side_effect=self.generate) as generate,
            patch.object(server, "run_generated") as launch,
        ):
            self.workspace._dispatch()
            self.execute_pending()
            self.start_reproduction()
            guided = self.task["guided"]
            receipt = guided["baselineReproduction"]
            self.assertEqual(guided["stage"], "baseline_review")
            self.assertEqual(self.task["status"], "decision")
            self.assertEqual(receipt["status"], "needs_confirmation")
            self.assertEqual(receipt["materials"], materials)
            self.assertNotIn("confirmedSettings", receipt)
            self.assertEqual(reproduce.call_args.kwargs["paper_dir"], self.workspace._paper_dir(self.task_id))

            threshold = {"id": "cutoff", "value": "0.25"}
            model = {"id": "model_revision", "value": "org/model@abc123"}
            for bad in ([], [threshold], [threshold, threshold], [threshold, model, model],
                        [threshold, dict(model, id="unknown")], [threshold, dict(model, value=" ")],
                        [dict(threshold, value="NaN"), model], [dict(threshold, value=True), model],
                        [dict(threshold, value="1e1000"), model]):
                with self.subTest(bad=bad), self.assertRaises(server.InputError):
                    self.workspace.update_baseline_reproduction(self.task_id, {"action": "confirm", "values": bad})
            with self.assertRaises(server.InputError):
                self.workspace.update_baseline_reproduction(
                    self.task_id, {"action": "confirm", "values": [threshold, model], "finishedAt": "old"})
            generate.assert_not_called()
            reproduce.assert_called_once()

            self.workspace.update_baseline_reproduction(
                self.task_id, {"action": "confirm", "values": [threshold, model], "finishedAt": receipt["finishedAt"]})
            self.execute_pending()
            confirmed = [{"id": "cutoff", "kind": "threshold", "label": "阈值", "value": 0.25},
                         {"id": "model_revision", "kind": "model", "label": "模型版本", "value": "org/model@abc123"}]
            self.assertEqual(self.task["guided"]["baselineReproduction"]["confirmedSettings"], confirmed)
            self.assertEqual(self.task["guided"]["stage"], "baseline_review")
            generate.assert_not_called()

            self.workspace.update_baseline_reproduction(self.task_id, {"action": "retry"})
            self.execute_pending()
            self.assertEqual(prepare.call_count, 1)
            self.assertEqual(reproduce.call_count, 3)
            for call in reproduce.call_args_list[1:]:
                self.assertEqual(call.args[0]["guided"]["baselineReproduction"]["confirmedSettings"], confirmed)
            receipt = self.task["guided"]["baselineReproduction"]
            self.assertEqual(receipt["confirmedSettings"], confirmed)
            self.assertEqual(receipt["materials"], materials)
            self.assertEqual(receipt["mode"], "independent")
            self.assertEqual(self.task["guided"]["stage"], "candidate_review")
            launch.assert_not_called()

    def test_confirmation_checks_threshold_order_and_records_the_selected_model_option(self):
        option = {"value": "author/model@abcd", "label": "Pinned model", "revision": "abcd",
                  "source": "https://huggingface.co/author/model/tree/abcd", "availability": "public"}
        receipt = {"assumptions": [
            {"id": "threshold_high", "kind": "threshold", "label": "Upper", "greaterThan": "threshold_low"},
            {"id": "threshold_low", "kind": "threshold", "label": "Lower"},
            {"id": "model_revision", "kind": "model", "label": "Model", "options": [option]},
        ]}
        values = [{"id": "threshold_high", "value": "0.67"}, {"id": "threshold_low", "value": 0.33},
                  {"id": "model_revision", "value": option["value"], "option": {"revision": "forged"}}]
        confirmed = server._baseline_confirmation_values(receipt, values)
        self.assertEqual(confirmed[0]["value"], 0.67)
        self.assertEqual(confirmed[2]["option"], {key: value for key, value in option.items() if key != "value"})
        with self.assertRaisesRegex(server.InputError, "Upper须大于Lower"):
            server._baseline_confirmation_values(receipt, [dict(values[0], value=0.33), *values[1:]])
        with self.assertRaisesRegex(server.InputError, "缺少有效"):
            changed = dict(receipt["assumptions"][0], greaterThan="nonexistent")
            server._baseline_confirmation_values(dict(receipt, assumptions=[changed, *receipt["assumptions"][1:]]), values)

    def test_live_chat_and_service_free_status_preserve_progress_during_reply(self):
        task = self.task
        task.update(status="running", phase="准备实验数据", attempt=1)
        task["activity"] = {"label": "正在核对标注", "kind": "prepare"}
        worker = threading.Event()
        self.workspace.workers[self.task_id] = worker
        self.addCleanup(self.workspace.workers.pop, self.task_id, None)

        def answer(settings, context, conversation, **_kwargs):
            self.assertEqual(context["taskState"]["phase"], "准备实验数据")
            self.assertEqual(context["taskState"]["activity"]["label"], "正在核对标注")
            self.workspace._events(self.task_id, {"kind": "log", "message": "已核对第一组视频。"}, settings)
            current = self.workspace.discuss_decision(self.task_id, {"action": "status"})
            self.assertIn("已核对第一组视频", current[-1]["text"])
            stopped = self.workspace.discuss_decision(self.task_id, {"message": "停止任务"})
            self.assertEqual(stopped[-1]["taskAction"]["action"], "stop")
            self.assertTrue(worker.is_set())
            return "平台当前在准备实验数据。", [], {"action": "stop", "reason": "停止"}

        with patch.object(self.workspace, "_require_ai"), patch.object(server, "discuss_research_task", side_effect=answer):
            messages = self.workspace.discuss_decision(self.task_id, {"message": "数据卡在什么地方？"})
        self.assertIs(self.task, task)
        self.assertEqual(len(messages), 6)
        self.assertEqual(messages[0]["text"], "查看进度")
        self.assertEqual(messages[2]["text"], "停止任务")
        self.assertIn("正在停止", messages[-1]["text"])
        self.assertNotIn("actionProposal", messages[-1])
        self.assertNotIn(self.task_id, self.workspace.decision_chat_jobs)

    def test_proposed_correction_persists_only_when_confirmed(self):
        task = self.task
        task.update(status="decision", phase="等待确认实验运行", attempt=1)
        task["guided"].update(stage="candidate_review", design=DESIGN.copy(),
                              baselineReproduction={"status": "skipped"})
        self.workspace.run_configs.clear()
        correction = "用按视频划分的验证集，不拆分同一视频。"
        proposal = {"action": "regenerate_candidate", "reason": "更正验证划分。",
                    "parameters": {"instruction": correction}}
        with (
            patch.object(self.workspace, "_require_ai"),
            patch.object(self.workspace, "_dispatch") as dispatch,
            patch.object(server, "discuss_research_task", return_value=("可以重生成。", [], proposal)),
        ):
            messages = self.workspace.discuss_decision(self.task_id, {"message": f"请修改实验。{correction}"})
            offered = messages[-1]["actionProposal"]
            self.assertIn(correction, offered["detail"])
            self.assertEqual(offered["status"], "pending")
            self.assertNotIn("candidateSteering", self.task["guided"])
            dispatch.assert_not_called()

            result = self.workspace.discuss_decision(self.task_id, {"action": "apply", "proposalId": offered["id"]})
            self.assertEqual(result[1]["actionProposal"]["status"], "applied")
            self.assertEqual(result[-1]["taskAction"]["action"], "regenerate_candidate")
            self.assertEqual(self.task["guided"]["candidateSteering"], correction)
            self.assertTrue(self.task["guided"]["regenerateForInputs"])
            dispatch.assert_called_once()
            with self.assertRaises(server.InputError):
                self.workspace.discuss_decision(self.task_id, {"action": "apply", "proposalId": offered["id"]})

    def test_chat_rejects_obsolete_proposal_after_execution_plan_changes(self):
        task = self.task
        task.update(status="decision", phase="等待确认实验运行", attempt=1)
        task["guided"].update(stage="candidate_review", design=DESIGN.copy(),
                              baselineReproduction={"status": "skipped"})
        self.workspace.run_configs.clear()
        proposed = {"action": "run_experiment", "reason": "已准备好开始。"}
        with (
            patch.object(self.workspace, "_require_ai"),
            patch.object(server, "discuss_research_task", return_value=("可以按当前计划运行。", [], proposed)),
            patch.object(self.workspace, "update_candidate_implementation") as execute,
        ):
            messages = self.workspace.discuss_decision(self.task_id, {"message": "可以开始按当前参数做实验了"})
            proposal_id = messages[-1]["actionProposal"]["id"]
            self.workspace.update_execution_plan(self.task_id, {"plan": {"mode": "single"}})
            result = self.workspace.discuss_decision(self.task_id, {"action": "apply", "proposalId": proposal_id})
            self.assertEqual(result[1]["actionProposal"]["status"], "stale")
            execute.assert_not_called()


if __name__ == "__main__":
    unittest.main()
