import json
import threading
import unittest
from contextlib import ExitStack
from unittest.mock import patch

import server


_COMMIT = "1" * 40
_HF_REVISION = "fec29e3385747b5642d995370143ba92d2819bd2"
_ANNOTATION = {"name": "ovo_bench_new.json", "source": "/assets/annotation.json"}
_MEDIA = {"id": "clip.mp4", "path": "split/clip.mp4", "max_seconds": 3.0, "start_seconds": None,
          "time_unit": "seconds"}


class RouteMediaTests(unittest.TestCase):
    def setUp(self):
        self.workspace = server.Workspace.__new__(server.Workspace)
        self.workspace.github = server.GitHubClient()
        self.workspace.lock = threading.RLock()
        self.workspace.ai_services = {}
        self.workspace.settings = server.DEFAULTS.copy()
        self.workspace.workers = {}
        self.workspace.project_deletions = {}
        self.workspace.run_configs = {}
        self.task = server.new_task({"title": "Video evaluation", "goal": "Check selected video route", "mode": "ssh",
                                     "guided": True})
        self.task.update(status="planning", attempt=2)
        self.task_id = self.task["id"]
        self.workspace.tasks = {self.task_id: self.task}
        self.guided = {"stage": "data", "design": {"files": []}, "datasets": [_ANNOTATION.copy()], "papers": [],
                       "notes": "", "selectedDirectionId": "direction", "directions": [{"id": "direction", "title": "Video"}]}
        self.task["guided"] = self.guided
        self.settings = server.DEFAULTS.copy()
        self.stop = threading.Event()
        patches = ExitStack()
        self.addCleanup(patches.close)
        for name in ("_save", "_events", "_record", "_dispatch"):
            patches.enter_context(patch.object(self.workspace, name))
        patches.enter_context(patch.object(self.workspace, "_guided_target_matches", return_value=True))
        patches.enter_context(patch.object(self.workspace, "_experiment_asset_root", return_value="/assets"))
        self.prepare_annotations = patches.enter_context(patch.object(server, "prepare_guided_datasets",
                                                                      return_value=([_ANNOTATION.copy()], [])))
        self.check_media = patches.enter_context(patch.object(server, "prepare_route_media"))
        self.catalog = patches.enter_context(patch.object(server, "discover_catalog", return_value=([], [], [])))
        self.plan = patches.enter_context(patch.object(server, "plan_experiment_resources", return_value={"requirements": []}))
        self.download = patches.enter_context(patch.object(server, "prepare_guided_resources", return_value=([], [])))
        self.launch = patches.enter_context(patch.object(server, "run_generated"))

    def select_route(self, *, with_support=False):
        required = [{"role": "video", "label": "原始视频", "detail": "需要与标注匹配的视频，覆盖提问时间。",
                     "alias": "raw_video", "stage": "freeze"}]
        if with_support:
            required.append({"role": "model", "label": "评分模型", "detail": "需要指定的离线模型。",
                             "alias": "judge", "stage": "run"})
        blocker = {"routes": [{"label": "正式评测", "requirements": required},
                             {"label": "证据审计", "requirements": [{"role": "labels", "label": "人工标注",
                                                                    "detail": "需要另外的人工标注。", "alias": "audit"}]}]}
        server._capture_input_requirements(self.guided, json.dumps(blocker, ensure_ascii=False), "freeze")
        self.guided["evaluationRoute"] = self.guided["inputRequirements"]["routes"][0]
        return server._active_input_requirements(self.guided)[0]

    def test_shared_raw_video_is_bound_before_unresolved_support_and_unused_route_is_ignored(self):
        intent = self.select_route(with_support=True)
        self.guided["datasets"].append({"name": "VideoCoT.png", "source":
                                        f"https://raw.githubusercontent.com/team/video-dataset/{_COMMIT}/assets/VideoCoT.png"})
        contract = {"references": [_MEDIA], "complete": True, "notes": [], "trusted_sources": []}
        checked = {"status": "verified", "path": "/assets/published/raw", "total": 1, "matched": 1, "shape": "directory"}
        calls = []

        def verify(*args):
            self.assertEqual(args[1], [_ANNOTATION])
            self.assertEqual(args[2], [_ANNOTATION])
            self.assertEqual(args[3], [intent])
            calls.append("verify")
            return contract, {intent["id"]: checked}

        def discover(*args, **kwargs):
            self.assertIs(kwargs["github"], self.workspace.github)
            calls.append("discover")
            return [], [], []

        self.check_media.side_effect = verify
        self.catalog.side_effect = discover
        self.workspace._work(self.task_id, self.stop, self.settings)

        self.assertEqual(calls, ["verify", "discover"])
        self.assertEqual(self.download.call_args.args[1], [])
        self.assertEqual([row["role"] for row in self.plan.call_args.kwargs["required_inputs"]], ["model"])
        ready, = self.guided["automaticResources"]
        self.assertEqual((ready["id"], ready["state"], ready["serverPath"], ready["verifiedVideos"]),
                         ("raw_video", "ready", "/assets/published/raw", 1))
        receipt, = self.guided["mediaVerification"]
        self.assertEqual((receipt["status"], receipt["path"], receipt["shape"]), ("verified", "/assets/published/raw", "directory"))
        self.assertEqual([row["kind"] for row in self.guided["missingResources"]], ["model"])
        self.assertEqual(self.task["status"], "decision")
        self.assertEqual(self.guided["stage"], "data_error")
        self.launch.assert_not_called()

    def test_unverified_annotation_does_not_enable_published_fallback(self):
        intent = self.select_route()
        contract = {"references": [], "complete": False, "notes": ["时间基准未核实"], "trusted_sources": []}
        self.check_media.return_value = (contract, {intent["id"]: {"status": "incomplete", "detail": "时间基准未核实"}})
        self.workspace._work(self.task_id, self.stop, self.settings)

        self.catalog.assert_not_called()
        self.assertEqual(self.download.call_args.args[1], [])
        self.assertEqual(self.guided["automaticResources"], [])
        missing, = self.guided["missingResources"]
        self.assertEqual(missing["evidence"], "时间基准未核实")
        self.launch.assert_not_called()

    def _preview_failure(self, *, legacy=False):
        self.workspace.default_ai_service_id = ""
        self.workspace.workflow_inputs = {}
        self.guided.update(workflowVersion=1, baselineReproduction={"status": "skipped"})
        self.guided["datasets"][0]["source"] = "https://example.org/ovo_bench_new.json"
        message = json.dumps({"requirements": [
            {"role": "annotation", "alias": "ovo_bench_new.json", "label": "ovo_bench_new.json",
             "stage": "freeze", "detail": "标注、视频相对路径或时间核验失败：ValueError"},
            {"role": "video", "alias": "ovo_bench_src_videos", "label": "ovo_bench_src_videos",
             "stage": "freeze", "detail": "需要与标注匹配且可解码的带时标视频"}], "routes": []})
        server._capture_input_requirements(self.guided, message, "run")
        self.guided["inputRepairReason"] = message
        annotation, video = server._active_input_requirements(self.guided)
        self.assertEqual(annotation["role"], "data")
        if legacy:
            annotation.pop("annotation")
            annotation.update(role="unknown", id="preview-1-annotation")
        contract = {"references": [_MEDIA], "complete": True, "notes": [],
                    "trusted_sources": [_ANNOTATION["name"]], "trusted_inventory": True}
        mismatch = dict(status="mismatch", matched=641, matchedPaths=644, total=644, timeMismatchVideos=3,
                        unreadableVideos=0, detail="3 项视频时间范围与标注不符。")
        self.check_media.side_effect = lambda *a: (contract, {video["id"]: dict(mismatch)})
        observed = []

        def prepare(_, manifest, *args, **kwargs):
            if not manifest:
                return [], []
            from resource_discovery import published_media_time_policy
            resource, = manifest
            policy = published_media_time_policy(resource, kwargs["media_contract"])
            observed.append(policy)
            check = dict(mismatch)
            if policy == "clip-at-video-end":
                check.update(status="verified", matched=644, timeMismatchVideos=0, clampedVideos=3,
                             timePolicy=policy, cutoffLimits={"star/VUOQF.mp4": 31.7667, "b.mp4": 3, "c.mp4": 4})
            return [dict(id=resource["id"], kind="video", path="/assets/videos", shape="directory", mediaCheck=check,
                         revision=resource["revision"], reusedFiles=5, downloadedFiles=0)], []

        self.download.side_effect = prepare
        self.workspace._work(self.task_id, self.stop, self.settings)
        self.assertEqual(observed, ["strict"])
        self.assertEqual(self.guided["verifiedAnnotationInputs"], {annotation["id"]: _ANNOTATION["name"]})
        self.assertEqual([r["kind"] for r in self.guided["missingResources"]], ["video"])
        self.catalog.assert_not_called()
        self.plan.assert_not_called()
        self.assertEqual(self.guided["stage"], "data_error")
        self.launch.assert_not_called()
        return contract, observed

    def test_preview_legacy_annotation_and_explicit_end_decision(self):
        contract, observed = self._preview_failure(legacy=True)
        option = server._media_end_option(self.task)
        self.workspace.decide(self.task_id, {"option": option["id"]})
        with self.assertRaises(server.InputError):
            self.workspace.decide(self.task_id, {"option": option["id"]})
        self.workspace._work(self.task_id, self.stop, self.workspace.run_configs.pop(self.task_id))
        self.assertEqual(observed, ["strict", "clip-at-video-end"])
        self.assertEqual(self.guided["missingResources"], [])
        self.assertTrue(self.guided["regenerateForInputs"])
        self.assertEqual(self.guided["automaticResources"][0]["clampedVideos"], 3)
        self.launch.assert_not_called()
        from guided_runner import _prepared_media_timing
        timings = _prepared_media_timing(self.workspace.run_configs[self.task_id]["preparedResources"])
        self.assertEqual(timings["ovo_bench_src_videos"]["availableUntilSeconds"]["star/VUOQF.mp4"], 31.7667)
        self.assertNotIn("cutoffLimits", contract)

    def test_preview_regular_retry_retains_strict_rule(self):
        _, observed = self._preview_failure()
        self.workspace.decide(self.task_id, {"option": "revise"})
        self.workspace._work(self.task_id, self.stop, self.workspace.run_configs.pop(self.task_id))
        self.assertEqual(observed, ["strict", "strict"])
        self.launch.assert_not_called()

    def test_generic_annotation_with_selected_video_and_no_remote_catalog(self):
        self.workspace.default_ai_service_id = ""
        self.workspace.workflow_inputs = {}
        self.guided.update(workflowVersion=1, baselineReproduction={"status": "skipped"},
                           datasets=[dict(name="records.csv", source="/input/records.csv"),
                                     dict(name="videos", source="/input/videos")])
        message = json.dumps({"requirements": [{"role": "annotations", "alias": "records.csv"},
                                               {"role": "video", "alias": "videos"}]})
        server._capture_input_requirements(self.guided, message, "freeze")
        ann, vid = server._active_input_requirements(self.guided)
        contract = dict(references=[_MEDIA], complete=True, trusted_sources=[], trusted_inventory=False,
                        inventory_digest="b" * 64, parsed_sources=["records.csv"])
        self.prepare_annotations.return_value = (self.guided["datasets"], [])
        review_key = "c" * 64
        def check(settings, *args):
            receipt = dict(status="mismatch", detail="截止时间越界", matched=0, matchedPaths=1, total=1, shape="directory",
                           timeMismatchVideos=1, unreadableVideos=0, selectedInput=True, timingReviewKey=review_key)
            if settings.get("mediaEndKey") == review_key:
                receipt.update(status="verified", timePolicy="clip-at-video-end", clampedVideos=1, matched=1,
                               path="/input/videos", cutoffLimits={"split/clip.mp4": 2.5}, timeMismatchVideos=0)
            return contract, {vid["id"]: receipt}
        self.check_media.side_effect = check
        self.workspace._work(self.task_id, self.stop, self.settings)
        self.assertEqual(self.guided["verifiedAnnotationInputs"], {ann["id"]: "records.csv"})
        choice = server._media_end_option(self.task)
        self.assertIsNotNone(choice)
        self.workspace.decide(self.task_id, {"option": choice["id"]})
        self.workspace._work(self.task_id, self.stop, self.workspace.run_configs.pop(self.task_id))
        self.assertEqual(self.guided["missingResources"], [])
        self.assertEqual(self.guided["automaticResources"][0]["clampedVideos"], 1)
        self.assertTrue(self.guided["regenerateForInputs"])
        config = self.workspace.run_configs[self.task_id]
        from guided_runner import _prepared_media_timing, execution_resource_inputs
        self.assertEqual(execution_resource_inputs(config["preparedDatasets"], config["preparedResources"])[0], [])
        self.assertEqual(_prepared_media_timing(config["preparedResources"])["videos"]["availableUntilSeconds"],
                         {"split/clip.mp4": 2.5})
        self.catalog.assert_not_called()
        self.plan.assert_not_called()
        self.launch.assert_not_called()

    def test_preview_refuses_stale_or_unverifiable_decision(self):
        contract, _ = self._preview_failure(legacy=True)
        choice = server._media_end_option(self.task)
        intent = server._active_input_requirements(self.guided)
        self.assertFalse(server._verified_annotation_inputs(self.guided, intent, dict(contract, trusted_inventory=False)))
        self.assertFalse(server._verified_annotation_inputs(self.guided, intent, dict(contract, trusted_sources=["other.json"])))
        self.assertFalse(server._verified_annotation_inputs(dict(self.guided, inputRepairReason=""), intent, contract))
        check, = self.guided["mediaVerification"]
        with patch.dict(check, uncoveredStarts=1):
            self.assertIsNone(server._media_end_option(self.task))
        with patch.dict(check, unreadableVideos=1):
            self.assertIsNone(server._media_end_option(self.task))
        with patch.dict(self.guided["resourcePlan"]["manifest"][0], revision="a" * 40):
            self.assertIsNone(server._media_end_option(self.task))
        self.guided["selectedDirectionId"] = "other"
        with self.assertRaises(server.InputError):
            self.workspace.decide(self.task_id, {"option": choice["id"]})

    def test_published_ovo_media_is_pinned_and_failed_time_check_keeps_route_unbound(self):
        intent = self.select_route()
        contract = {"references": [_MEDIA], "complete": True, "notes": [], "trusted_sources": [_ANNOTATION["name"]],
                    "trusted_inventory": True}
        self.check_media.return_value = (contract, {intent["id"]: {"status": "missing", "detail": "共享目录缺少原始视频"}})

        def download(_, manifest, *args, **kwargs):
            if not manifest:
                return [], []
            source, = manifest
            self.assertEqual(kwargs["media_contract"], contract)
            self.assertEqual((source["id"], source["entry"], source["archive"], source["revision"]),
                             ("raw_video", "src_videos.tar", "tar", _HF_REVISION))
            self.assertEqual(len(source["files"]), 5)
            self.assertTrue(all(len(row["sha256"]) == 64 and f"/resolve/{_HF_REVISION}/" in row["source"]
                                for row in source["files"]))
            return [{"id": source["id"], "mediaCheck": {"status": "mismatch", "detail": "视频时长短于标注时间点。",
                                                       "path": "/assets/.research-resource-cache/view-archive-tar",
                                                       "shape": "directory", "matched": 0, "total": 1}}], []

        self.download.side_effect = download
        self.workspace._work(self.task_id, self.stop, self.settings)

        self.catalog.assert_not_called()
        self.assertEqual(self.download.call_count, 2)
        self.assertEqual(self.guided["automaticResources"], [])
        self.assertEqual(self.guided["missingResources"][0]["evidence"], "视频时长短于标注时间点。")
        self.assertEqual(self.guided["mediaVerification"], [
            {"requirementId": intent["id"], "alias": "raw_video", "label": "原始视频",
             "status": "mismatch", "detail": "视频时长短于标注时间点。",
             "path": "/assets/.research-resource-cache/view-archive-tar", "shape": "directory", "matched": 0, "total": 1}
        ])
        self.assertEqual(self.task["status"], "decision")
        self.launch.assert_not_called()

    def test_media_transfer_failure_keeps_its_cause_in_the_log_and_resource_panel(self):
        intent = self.select_route()
        contract = {"references": [_MEDIA], "complete": True, "notes": [],
                    "trusted_sources": [_ANNOTATION["name"]], "trusted_inventory": True}
        self.check_media.return_value = (contract, {intent["id"]: {"status": "missing", "detail": "共享目录缺少视频"}})
        failure = "归档分卷 partad 未下载成功。工作台访问 us.aws.cdn.hf.co 失败（HTTP 503）。"
        self.download.side_effect = [server.DatasetPreparationError(failure), ([], [])]

        self.workspace._work(self.task_id, self.stop, self.settings)

        missing, = self.guided["missingResources"]
        self.assertEqual((missing["status"], missing["evidence"]), ("中转或解包失败", failure))
        self.assertTrue(any(failure in call.args[1].get("message", "")
                            for call in self.workspace._events.call_args_list))
        self.launch.assert_not_called()

    def test_generic_dataset_publisher_with_matching_paths_is_downloaded_and_bound(self):
        intent = self.select_route()
        self.guided["datasets"] = [{"name": "test.jsonl", "source": f"https://huggingface.co/datasets/team/example/resolve/{_COMMIT}/test.jsonl"}]
        contract = {"references": [_MEDIA], "complete": True, "notes": [], "trusted_sources": []}
        self.check_media.return_value = (contract, {intent["id"]: {"status": "missing", "detail": "共享目录缺少原始视频"}})
        publisher = f"https://huggingface.co/datasets/team/example/tree/{_COMMIT}"
        file = {"path": "source_videos/split/clip.mp4", "size": 8200, "sha256": "2" * 64,
                "source": publisher.replace("/tree/", "/resolve/") + "/source_videos/split/clip.mp4"}
        provider = {"id": "source-1", "datasetSource": True, "ref": ("huggingface", "dataset", "team/example", _COMMIT, ""),
                    "source": publisher, "pin": _COMMIT, "evidence": "所选数据集的固定版本", "files": {file["path"]: file},
                    "readme": ""}
        self.catalog.return_value = ([provider], [], [])
        binding = {"id": "raw_video", "path": "/assets/source_videos", "shape": "directory", "reusedFiles": 0,
                   "downloadedFiles": 1, "mediaCheck": {"status": "verified", "total": 1, "matched": 1}}

        def download(_, manifest, *args, **kwargs):
            if not manifest:
                return [], []
            source, = manifest
            self.assertEqual((source["revision"], source["entry"], source["files"]), (_COMMIT, "source_videos", [file]))
            self.assertIs(kwargs["media_contract"], contract)
            return [binding], []

        self.download.side_effect = download
        self.workspace._work(self.task_id, self.stop, self.settings)

        self.assertEqual(self.guided["missingResources"], [])
        ready, = self.guided["automaticResources"]
        self.assertEqual((ready["id"], ready["serverPath"], ready["downloadedFiles"]), ("raw_video", binding["path"], 1))
        self.assertEqual(self.workspace.run_configs[self.task_id]["preparedResources"], [binding])
        self.assertEqual(self.task["status"], "queued")
        self.assertEqual(self.task["attempt"], 2)
        self.launch.assert_not_called()

    def _assert_preparation_preserves_run_budget(self, run_budget):
        self.task.update(budgetMinutes=30, plan=[{"title": "Evaluate video"}])
        self.settings.update(dataPreparationBudgetHours=6, gpuRequest={"mode": "cpu", "uuid": ""})
        clock = 100.0

        def prepare(_settings, _datasets, _emit, _stop, budget, *, with_inspection):
            nonlocal clock
            self.assertEqual(budget, 6 * 3600)
            clock += 45 * 60
            return [_ANNOTATION.copy()], []

        self.prepare_annotations.side_effect = prepare
        self.launch.return_value = 0
        with patch.object(server.time, "monotonic", side_effect=lambda: clock):
            self.workspace._work(self.task_id, self.stop, self.settings)
            self.assertEqual(self.task["status"], "queued")
            self.assertEqual(self.guided["dataPreparation"]["durationSeconds"], 45 * 60)
            self.launch.assert_not_called()
            queued_config = self.workspace.run_configs.pop(self.task_id)
            self.workspace._work(self.task_id, self.stop, queued_config)

        self.launch.assert_called_once()
        self.assertEqual(self.launch.call_args.args[5], run_budget)
        self.assertEqual(self.launch.call_args.kwargs["prepared_datasets"], [_ANNOTATION])
        self.prepare_annotations.assert_called_once()

    def test_preparation_can_outlast_the_experiment_budget(self):
        self._assert_preparation_preserves_run_budget(30 * 60)

    def test_new_verified_timing_policy_refreshes_the_design_and_furnishes_runtime_timing(self):
        resource = {"id": "raw_video", "kind": "video", "revision": "pinned", "entry": "src_videos.tar",
                    "requirementId": "required", "aliasFromContract": True}
        self.guided["resourcesUsedByDesign"] = [{key: resource[key] for key in ("id", "revision", "entry")}]
        check = {"status": "verified", "total": 1, "timePolicy": "clip-at-video-end", "clampedVideos": 1,
                 "cutoffLimits": {"star/VUOQF.mp4": 31.7667}}
        binding = {"id": "raw_video", "shape": "directory", "path": "/assets/videos", "reusedFiles": 5,
                   "downloadedFiles": 0, "mediaCheck": check}
        self.workspace._store_resource_bindings(self.task_id, [resource], [binding], complete=True)
        self.assertTrue(self.guided["regenerateForInputs"])
        self.assertEqual(self.guided["automaticResources"][0]["clampedVideos"], 1)
        from guided_runner import _prepared_media_timing
        self.assertEqual(_prepared_media_timing([binding]), {
            "raw_video": {"policy": "clip-at-video-end", "availableUntilSeconds": {"star/VUOQF.mp4": 31.7667}}
        })

    def test_preparation_does_not_consume_the_recovery_run_budget(self):
        self.settings.update(resourceRecovery=True, recoveryBudgetSeconds=45)
        self._assert_preparation_preserves_run_budget(45)

    def test_data_preparation_timeout_uses_its_own_limit(self):
        self.settings["dataPreparationBudgetHours"] = 1
        clock = 100.0

        def time_out(_settings, _datasets, _emit, _stop, budget, *, with_inspection):
            nonlocal clock
            self.assertEqual(budget, 3600)
            clock += budget
            raise TimeoutError("expired")

        self.prepare_annotations.side_effect = time_out
        with patch.object(server.time, "monotonic", side_effect=lambda: clock):
            self.workspace._work(self.task_id, self.stop, self.settings)

        self.assertEqual(self.task["status"], "decision")
        self.assertEqual(self.guided["stage"], "data_error")
        preparation = self.guided["dataPreparation"]
        self.assertEqual((preparation["status"], preparation["budgetHours"], preparation["durationSeconds"]),
                         ("failed", 1, 3600))
        self.assertTrue(preparation["timedOut"])
        self.assertIn("1 小时的数据准备时限", preparation["message"])
        self.assertFalse(self.guided["lastExperiment"]["executionReached"])
        self.assertEqual(self.task["decision"]["options"][0]["label"], "重试数据准备")
        self.launch.assert_not_called()


if __name__ == "__main__":
    unittest.main()
