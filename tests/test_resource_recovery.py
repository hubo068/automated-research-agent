import json
import tempfile
import threading
import unittest
from pathlib import Path
from time import monotonic
from unittest.mock import patch

import server
from resource_discovery import resolve_requirements
from resource_requirements import parse_resource_blocker


OVO_BLOCKER = (
    "media [unbound]: need matching videos or a timestamped 1 fps frame bank with verified video IDs and time base; "
    "event descriptions [unbound]: need causal per-video events with completion times and frame references or a verified local descriptor; "
    "formal QA route [unbound]: need the protocol-matched StreamRAG implementation, shared local answer generator and scorer; "
    "retrieval proxy route [unbound]: need independent held-out state-change labels with entity, value and evidence intervals"
)


class ResourceRecoveryTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory(prefix=".route-test-", dir=Path.cwd())
        self.addCleanup(folder.cleanup)
        self.workspace = server.Workspace(Path(folder.name))
        self.addCleanup(self.workspace.close)
        self.task = next(iter(self.workspace.tasks.values()))
        self.task_id = self.task["id"]
        self.task.update(status="decision", mode="ssh", attempt=1, lastRunExitCode=69,
                         gpuRequest={"mode": "cpu", "uuid": ""})
        self.task["guided"] = {
            "stage": "finished", "design": {"files": []}, "notes": "", "selectedDirectionId": "direction-1",
            "directions": [{"id": "direction-1", "title": "OVO benchmark"}], "papers": [],
            "datasets": [{"name": "annotations.json", "source": "/assets/annotations.json"}, {
                "name": "VideoCoT.png", "source": "https://raw.githubusercontent.com/JoeLeelyf/OVO-Bench/"
                                                 + "a" * 40 + "/images/VideoCoT.png"}],
            "executionBlocker": {"attempt": 1, "message": OVO_BLOCKER},
        }

    def test_upgraded_ovo_task_prepares_only_the_chosen_route_and_skips_the_figure(self):
        workspace, guided = self.workspace, self.task["guided"]
        workspace._recover_execution_blocker(self.task)
        routes = guided["inputRequirements"]["routes"]
        self.assertEqual(len(routes), 2)
        route = next(row for row in routes if row["label"] == "retrieval proxy route")
        self.assertEqual([row["name"] for row in server._experiment_datasets(guided)], ["annotations.json"])
        with patch.object(workspace, "_check_guided_target"), patch.object(workspace, "_dispatch"), \
             patch.object(workspace, "_checked_execution_plan"):
            with self.assertRaisesRegex(server.InputError, "请先选择"):
                workspace.decide(self.task_id, {"option": "revise"})
            workspace.decide(self.task_id, {"option": "revise", "evaluationRouteId": route["id"]})
        seen = []

        def plan(*args, required_inputs, **kwargs):
            seen.extend(row["role"] for row in required_inputs)
            return {"requirements": []}

        with patch.object(server, "discover_catalog", return_value=([], [], [])), \
             patch.object(server, "plan_experiment_resources", side_effect=plan):
            known, missing = workspace._resolve_guided_resources(self.task_id, self.task, workspace._task_settings(),
                                                                 threading.Event(), monotonic() + 30)
        self.assertEqual(known, [])
        self.assertEqual(seen, ["video", "events", "labels"])
        self.assertEqual([row["kind"] for row in missing], seen)
        self.assertEqual(guided["evaluationRoute"], route)

    def test_bound_contract_does_not_regenerate_unrelated_experiment_stages(self):
        guided = self.task["guided"]
        detail = json.dumps({"requirements": [{"role": "model", "detail": "Missing a model checkpoint",
                                               "alias": "backbone", "stage": "run"}]})
        guided["inputRepairReason"] = detail
        server._capture_input_requirements(guided, detail, "run")
        req = guided["inputRequirements"]["requirements"][0]
        self.assertEqual(resolve_requirements({"requirements": []}, [], [{"name": "backbone", "source": "/assets/model"}],
                                              cited_material=detail, required_rows=[req]), ([], []))
        asset = {"id": "backbone", "revision": "1" * 40, "entry": "", "requirementId": req["id"], "aliasFromContract": True}
        guided["automaticResources"] = [asset.copy()]
        binding = {"id": "backbone", "path": "/assets/model", "shape": "directory", "reusedFiles": 1, "downloadedFiles": 0}
        self.workspace._store_resource_bindings(self.task_id, [asset], [binding], complete=True)
        self.assertNotIn("regenerateForInputs", guided)
        self.assertEqual(guided["automaticResources"][0]["state"], "ready")

    def test_single_unbound_resource_automatically_requeues_once_in_the_same_attempt(self):
        workspace, guided = self.workspace, self.task["guided"]
        guided.update(stage="deploy", executionSteps=[{"step": "freeze", "state": "completed"}])
        guided.pop("executionBlocker")
        self.task.update(status="running", lastRunExitCode=None)
        settings = workspace._task_settings(self.task)
        settings["gpuRequest"] = self.task["gpuRequest"]
        settings["preparedDatasets"] = server._experiment_datasets(guided)

        def fail(*args, **kwargs):
            args[3]({"kind": "execution_blocked", "message": "media [unbound]: need matching videos", "step": "run"})
            return 69

        with patch.object(workspace, "_guided_target_matches", return_value=True), patch.object(workspace, "_dispatch"), \
             patch.object(workspace, "_experiment_asset_root", return_value="/assets"), \
             patch.object(workspace, "_gpu_permission_wait", return_value=""), patch.object(server, "run_generated", side_effect=fail):
            workspace._work(self.task_id, threading.Event(), settings)
            self.assertEqual(self.task["status"], "queued")
            self.assertEqual(self.task["attempt"], 1)
            self.assertTrue(workspace.run_configs[self.task_id]["resourceRecovery"])
            self.assertEqual(guided["inputRequirements"]["failedStep"], "run")
            self.assertNotIn("preparedDatasets", settings)
            settings["preparedDatasets"] = server._experiment_datasets(guided)
            workspace._work(self.task_id, threading.Event(), settings)
        self.assertEqual(self.task["status"], "decision")
        self.assertEqual(self.task["lastRunExitCode"], 69)
        self.assertEqual(self.task["attempt"], 1)

    def test_verified_resource_is_bound_even_when_another_required_source_is_unknown(self):
        workspace, guided = self.workspace, self.task["guided"]
        guided.update(stage="data", inputRepairReason=OVO_BLOCKER)
        guided.pop("executionBlocker")
        self.task.update(status="planning", lastRunExitCode=None)
        asset = {"id": "video", "kind": "video", "revision": "1" * 40, "entry": ""}
        guided["automaticResources"] = [dict(asset, state="located")]
        ready = dict(id="video", path="/assets/.research-resource-cache/view-videos", shape="directory",
                     reusedFiles=2, downloadedFiles=0)
        settings = workspace._task_settings(self.task)
        with patch.object(workspace, "_guided_target_matches", return_value=True), patch.object(workspace, "_dispatch"), \
             patch.object(workspace, "_resolve_guided_resources", return_value=([asset], [{"label": "事件描述"}])), \
             patch.object(server, "prepare_guided_datasets", return_value=([], [])), \
             patch.object(server, "prepare_guided_resources", return_value=([ready], [])) as prepare, \
             patch.object(server, "run_generated") as launch:
            workspace._work(self.task_id, threading.Event(), settings)
        self.assertEqual(prepare.call_args.args[1], [asset])
        self.assertEqual(guided["automaticResources"][0]["serverPath"], ready["path"])
        self.assertEqual(self.task["status"], "decision")
        self.assertEqual(guided["stage"], "data_error")
        launch.assert_not_called()

    def test_prepare_and_inspect_actual_data_before_planning_and_generating(self):
        workspace, guided = self.workspace, self.task["guided"]
        guided.update(stage="data", design=None, environment={})
        guided.pop("executionBlocker")
        self.task.update(status="planning", lastRunExitCode=None)
        settings = workspace._task_settings(self.task)
        settings["gpuRequest"] = self.task["gpuRequest"]
        receipt = {"name": "annotations.json", "source": "/assets/a", "kind": "file", "status": "complete",
                   "format": "json", "structure": {"fields": ["video_id", "timestamp"]}}
        calls = []

        def prepare(_, datasets, emit, stop, budget, *, with_inspection):
            self.assertTrue(with_inspection)
            self.assertEqual([row["name"] for row in datasets], ["annotations.json"])
            calls.append("read_selected_data")
            return [{"name": receipt["name"], "source": receipt["source"]}], [receipt]

        def resolve(task_id, snapshot, settings, stop, deadline):
            self.assertEqual(snapshot["guided"]["datasetInspection"], [receipt])
            calls.append("plan_resources")
            return [], []

        def generate(task_id, snapshot, stop, settings):
            self.assertEqual(snapshot["guided"]["datasetInspection"], [receipt])
            calls.append("generate_code")
            return {"files": []}

        with patch.object(workspace, "_guided_target_matches", return_value=True), patch.object(workspace, "_dispatch"), \
             patch.object(workspace, "_resolve_guided_resources", side_effect=resolve), \
             patch.object(workspace, "_design_guided_experiment", side_effect=generate), \
             patch.object(workspace, "_gpu_permission_wait", return_value=""), \
             patch.object(server, "prepare_guided_datasets", side_effect=prepare), \
             patch.object(server, "prepare_guided_resources", return_value=([], [])), \
             patch.object(server, "run_generated", return_value=0):
            workspace._work(self.task_id, threading.Event(), settings)
            self.assertEqual(self.task["status"], "queued")
            workspace._work(self.task_id, threading.Event(), settings)
        self.assertEqual(calls, ["read_selected_data", "plan_resources", "generate_code"])
