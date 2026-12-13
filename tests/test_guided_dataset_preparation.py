import hashlib
import json
import os
import posixpath
import stat
import tempfile
import threading
import time
import unittest
from contextlib import nullcontext
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import guided_runner
from asset_reuse import AssetReuseError, prepare_experiment_inputs, prepare_shared_asset_root


class FakeSFTP:
    def __init__(self, root):
        self.root = root

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return None

    def path(self, name):
        return self.root / name.lstrip("/")

    def get_channel(self):
        return self

    def settimeout(self, _):
        pass

    def normalize(self, name):
        self.path(name).stat()
        return posixpath.normpath(name)

    def lstat(self, name):
        path = self.path(name)
        info = path.lstat()
        mode = (stat.S_IFDIR | 0o700) if path.is_dir() else (stat.S_IFREG | 0o600)
        return SimpleNamespace(st_size=info.st_size, st_uid=1000, st_mode=mode, filename=path.name)

    stat = lstat

    def listdir_iter(self, name, **_):
        return (self.lstat(posixpath.join(name, item.name)) for item in self.path(name).iterdir())

    def open(self, name, mode):
        return self.path(name).open("xb" if mode == "wbx" else mode)

    def mkdir(self, name, mode=0o700):
        self.path(name).mkdir()

    def rename(self, source, target):
        if self.path(target).exists():
            raise FileExistsError(target)
        self.path(source).rename(self.path(target))

    def remove(self, name):
        self.path(name).unlink()

    def rmdir(self, name):
        self.path(name).rmdir()


class DatasetPreparationTests(unittest.TestCase):
    def test_archive_media_check_retains_the_unpacked_directory_when_binding_fails(self):
        task_id = "1" * 32
        stage_path = "/assets/.research-resource-cache/view-example"
        unpack_path = stage_path + "-tar"
        part_path = "/assets/.research-resource-cache/files/archive-part"
        settings = {"taskId": task_id, "codeDir": "/experiments", "assetRoot": "/assets"}
        resource = {"id": "videos", "kind": "video", "label": "原始视频", "archive": "tar"}
        staged = {"id": "videos", "kind": "video", "path": stage_path, "files": [{"serverPath": part_path}]}
        media_contract = {"complete": True, "references": [{"id": "one"}, {"id": "two"}]}
        report = {"status": "mismatch", "matched": 1, "total": 2, "detail": "视频时长与标注不符。"}
        sftp = object()
        client = SimpleNamespace(open_sftp=lambda: nullcontext(sftp))
        events = []

        def ssh(_settings, emit, stop, deadline, operation, _label, **_):
            return operation(client, emit, stop, deadline)

        with (patch.object(guided_runner, "_protected_ssh", ssh),
              patch.object(guided_runner, "_create_project", return_value="/experiments/r-task"),
              patch.object(guided_runner, "stage_resolved_resources", return_value=[staged]),
              patch("resource_archives.archive_command", return_value="unpack") as unpack,
              patch.object(guided_runner, "_stream_ssh", return_value=0),
              patch.object(guided_runner, "_probe_media", return_value=report) as probe,
              patch.object(guided_runner, "inspect_prepared_datasets", return_value=[]) as inspect):
            bindings, inspection = guided_runner.prepare_guided_resources(
                settings, [resource], events.append, threading.Event(), 30,
                with_inspection=True, media_contract=media_contract)

        self.assertEqual(unpack.call_args.args[2:4], ([part_path], unpack_path))
        self.assertEqual(probe.call_args.args[4], unpack_path)
        self.assertEqual(bindings[0]["mediaCheck"], dict(report, path=unpack_path, shape="directory"))
        self.assertEqual(inspect.call_args.args[1], [])
        self.assertEqual(inspection, [])
        logs = [event["message"] for event in events if event["kind"] == "log"]
        self.assertTrue(any(unpack_path in log and "1/2" in log and report["detail"] in log for log in logs))
        self.assertTrue(all(part_path not in log for log in logs))

    def test_probe_accepts_clip_values_only_with_the_requested_policy(self):
        with tempfile.TemporaryDirectory(prefix=".dataset-test-", dir=Path.cwd()) as temp:
            sftp = FakeSFTP(Path(temp))
            sftp.mkdir("/experiments")
            reference = "star/VUOQF.mp4"
            rows = [{"id": reference, "path": reference, "max_seconds": 33, "time_unit": "seconds"}]
            events = []

            def remote(_client, _command, emit, _stop, _deadline):
                request = next(sftp.path("/experiments").glob(".media-*.json"))
                self.assertEqual(json.loads(request.read_text(encoding="utf-8"))["time_policy"], policy)
                emit({"kind": "log", "message": guided_runner.MEDIA_PROBE_CUTOFF + json.dumps([reference, 31.7667])})
                verdict = {"status": "verified", "clampedVideos": 1, "timePolicy": "clip-at-video-end"}
                emit({"kind": "log", "message": guided_runner.MEDIA_PROBE_RESULT + json.dumps(verdict)})
                return 0

            with patch.object(guided_runner, "_stream_ssh", remote):
                for policy in ("clip-at-video-end", "strict"):
                    result = guided_runner._probe_media({"assetRoot": "/assets"}, None, sftp,
                                                        "/experiments", "/assets/video", rows,
                                                        events.append, threading.Event(), time.monotonic() + 30,
                                                        time_policy=policy)
                    if policy == "clip-at-video-end":
                        self.assertEqual(result["cutoffLimits"], {reference: 31.7667})
                    else:
                        self.assertEqual(result["status"], "incomplete")
            self.assertEqual(events, [])

    def test_server_projects_use_short_ids_with_collision_check_and_legacy_reuse(self):
        with tempfile.TemporaryDirectory(prefix=".project-test-", dir=Path.cwd()) as temp:
            sftp = FakeSFTP(Path(temp))
            sftp.path("/experiments").mkdir()
            first = "abcdeffedcba" + "1" * 20
            second = "abcdeffedcba" + "2" * 20
            old = "3" * 32
            legacy = f"/experiments/research-{old}"
            sftp.path(legacy).mkdir()
            self.assertEqual(guided_runner._create_project(sftp, "/experiments", old), legacy)
            self.assertEqual(guided_runner._create_project(sftp, "/experiments", first), "/experiments/r-abcdeffedcba")
            self.assertEqual(guided_runner._create_project(sftp, "/experiments", second), f"/experiments/r-{second[:20]}")
            self.assertEqual(guided_runner._create_project(sftp, "/experiments", first), "/experiments/r-abcdeffedcba")

    def test_small_annotations_are_regular_files_inside_the_run_directory(self):
        scope = {"Path": Path, "os": os, "stat": stat}
        exec(guided_runner._DATASET_ERRORS + guided_runner._DATASET_MAPPING, scope)
        with tempfile.TemporaryDirectory(prefix=".dataset-test-", dir=Path.cwd()) as temp:
            workspace = Path(temp)
            approved = workspace / "cached-annotations"
            approved.write_text('[{"id":1}]', encoding="utf-8")
            data_dir = workspace / "data"
            data_dir.mkdir()
            annotation = data_dir / "annotations.json"
            scope["prepare_dataset"]({"source": str(approved)}, annotation)

            self.assertTrue(annotation.is_file())
            self.assertFalse(annotation.is_symlink())
            self.assertEqual(annotation.resolve().parent, data_dir.resolve())
            self.assertTrue(scope["prepared_dataset_matches"](annotation, str(approved)))
            annotation.write_text('[{"id":99}]', encoding="utf-8")
            self.assertFalse(scope["prepared_dataset_matches"](annotation, str(approved)))
            self.assertEqual(approved.read_text(encoding="utf-8"), '[{"id":1}]')
            self.assertEqual(list(data_dir.iterdir()), [annotation])

    def test_different_sources_with_the_same_basename_are_not_bound_to_one_server_file(self):
        with tempfile.TemporaryDirectory(prefix=".dataset-test-", dir=Path.cwd()) as temp:
            sftp = FakeSFTP(Path(temp))
            sftp.mkdir("/experiments")
            sftp.mkdir("/assets")
            sftp.path("/assets/train.json").write_bytes(b'{"study":"one"}')
            settings = {"taskId": "1" * 32, "remoteHost": "lab.example.org", "remoteUser": "researcher",
                        "codeDir": "/experiments", "assetRoot": "/assets"}
            sources = [
                {"name": "train.json", "source": "https://data.example.org/one/train.json"},
                {"name": "study-two.json", "source": "https://data.example.org/two/train.json"},
            ]
            transferred = []
            client = SimpleNamespace(open_sftp=lambda: sftp)

            def ssh(settings, emit, stop, deadline, operation, label, **_):
                return operation(client, emit, stop, deadline)

            def transfer(item, channel, staging, emit, stop, deadline):
                transferred.append(item["source"])
                path = posixpath.join(staging, item["name"])
                sftp.path(path).write_text(json.dumps({"source": item["source"]}), encoding="utf-8")
                return path

            with patch.object(guided_runner, "_protected_ssh", ssh), patch("asset_reuse.stage_dataset_relay", transfer):
                prepared = guided_runner.prepare_guided_datasets(settings, sources, lambda _: None, threading.Event(), 30)

            self.assertEqual(transferred, [row["source"] for row in sources])
            self.assertNotEqual(prepared[0]["source"], prepared[1]["source"])
            self.assertTrue(all(row["source"] != "/assets/train.json" for row in prepared))

    def test_shared_aliases_deploy_once_with_all_requirements_and_earliest_stage(self):
        from test_experiment_workflow import DESIGN, PLAN, DATASETS

        with tempfile.TemporaryDirectory(prefix=".dataset-test-", dir=Path.cwd()) as temp:
            sftp = FakeSFTP(Path(temp))
            sftp.mkdir("/experiments")
            settings = {"taskId": "2" * 32, "attempt": 1, "remoteHost": "lab.example.org",
                        "remoteUser": "researcher", "codeDir": "/experiments", "assetRoot": "/assets",
                        "preparedModels": {"backbone": "/assets/model"}}
            prepared = [dict(row, source="/assets/" + row["name"]) for row in DATASETS]
            resources = [
                {"id": "backbone", "kind": "model", "path": "/assets/model", "requirementId": "evaluate", "stage": "report"},
                {"id": "backbone", "kind": "model", "path": "/assets/model/", "requirementId": "predict", "stage": "run"},
                {"id": prepared[0]["name"], "kind": "data", "path": prepared[0]["source"],
                 "requirementId": "labels", "stage": "report"},
            ]

            def ssh(settings, emit, stop, deadline, operation, label, *, runs_process=True):
                return operation(SimpleNamespace(open_sftp=lambda: sftp), emit, stop, deadline)

            args = {}

            def experiment(client, command, emit, abort, deadline):
                config = next(sftp.path("/experiments").glob("r-*/attempt-*/.research-config.json"))
                args.update(json.loads(config.read_text(encoding="utf-8")))
                emit({"kind": "log", "message": guided_runner.RUN_MARKER})
                done = json.dumps({"step": "report", "state": "completed"})
                emit({"kind": "log", "message": args["workflow"]["eventMarker"] + done})
                return 0

            with patch.object(guided_runner, "_protected_ssh", ssh), \
                 patch.object(guided_runner, "_stream_ssh", experiment):
                sources = [dict(row, source="https://data.example.org/" + row["name"]) for row in DATASETS]
                self.assertEqual(guided_runner.run_generated(
                    settings, DESIGN, sources, lambda _: None, threading.Event(), 30,
                    execution_plan=PLAN, prepared_datasets=prepared, prepared_resources=resources,
                    environment={"pythonExecutable": "/usr/bin/python3"}), 0)
            self.assertEqual(args["datasets"], [*prepared, {"name": "backbone", "source": "/assets/model"}])
            self.assertEqual(args["workflow"]["inputStages"], {"backbone": "run"})
            self.assertEqual(json.loads(args["runEnvironment"]["RESEARCH_RESOURCE_BINDINGS"]),
                             {"labels": prepared[0]["name"], "predict": "backbone", "evaluate": "backbone"})
            self.assertEqual(json.loads(args["runEnvironment"]["RESEARCH_MODEL_PATHS"]), settings["preparedModels"])

    def test_conflicting_resource_aliases_name_both_inputs_before_ssh(self):
        from test_experiment_workflow import DESIGN

        datasets = [{"name": "assets", "source": "/private/data"}]
        for alias, path in [("assets", "/private/model"), ("Assets", "/private/data")]:
            with self.subTest(alias=alias), patch.object(guided_runner, "_protected_ssh") as ssh:
                with self.assertRaises(guided_runner.DatasetPreparationError) as error:
                    guided_runner.run_generated({}, DESIGN, datasets, lambda _: None, threading.Event(), 30,
                                                prepared_datasets=datasets,
                                                prepared_resources=[{"id": alias, "kind": "model", "path": path}])
                for part in ("assets", alias, "数据", "模型"):
                    self.assertIn(part, str(error.exception))
                self.assertNotIn("/private", str(error.exception))
                ssh.assert_not_called()

    def test_selected_public_sources_are_staged_before_python_and_used_by_a_single_step(self):
        with tempfile.TemporaryDirectory(prefix=".dataset-test-", dir=Path.cwd()) as temp:
            sftp = FakeSFTP(Path(temp))
            sftp.mkdir("/experiments")
            sftp.mkdir("/assets")
            sftp.path("/assets/validation.tsv").write_bytes(b"x\ty\n1\t2\n")
            sftp.mkdir("/assets/model")
            sources = [
                {"name": "train.csv", "source": "https://data.example.org/dataset/observations.csv"},
                {"name": "validation.tsv", "source": "https://repo.example.com/public/test-split.tsv"},
            ]
            settings = {"taskId": "1" * 32, "attempt": 1, "remoteHost": "lab.example.org",
                        "remoteUser": "researcher", "codeDir": "/experiments", "assetRoot": "/assets"}
            calls, events, uploaded = [], [], []
            stop = threading.Event()
            client = SimpleNamespace(open_sftp=lambda: sftp)

            def ssh(settings, emit, stop, deadline, operation, label, *, runs_process=True):
                calls.append(("ssh", runs_process))
                return operation(client, emit, stop, deadline)

            def transfer(item, channel, staging, emit, stop, deadline):
                calls.append(("transfer", item["source"]))
                destination = posixpath.join(staging, item["name"])
                sftp.path(destination).write_bytes(b"x,y\n1,2\n")
                return destination

            def experiment(client, command, emit, abort, deadline):
                calls.append(("run", True))
                self.assertIn(".research-launcher.py", command)
                config = next(sftp.path("/experiments").glob("r-*/attempt-*/.research-config.json"))
                args = json.loads(config.read_text(encoding="utf-8"))
                uploaded.extend(args["datasets"])
                self.assertEqual(args["workflow"]["plan"]["mode"], "single")
                self.assertEqual(sftp.path(args["datasets"][0]["source"]).read_bytes(), b"x,y\n1,2\n")
                output = "/" + (config.parent / "output").relative_to(sftp.root).as_posix()
                emit({"kind": "log", "message": args["workflow"]["eventMarker"] + json.dumps({"outputPath": output})})
                emit({"kind": "log", "message": guided_runner.RUN_MARKER})
                return 0

            design = {"files": [{"path": "experiment.py", "content": """
import argparse
parser = argparse.ArgumentParser()
parser.add_argument('--data-dir', required=True)
parser.add_argument('--output-dir', required=True)
parser.parse_args()
"""}]}
            with patch.object(guided_runner, "_protected_ssh", ssh), \
                 patch.object(guided_runner, "_stream_ssh", experiment), \
                 patch("asset_reuse.stage_dataset_relay", transfer):
                prepared = guided_runner.prepare_guided_datasets(settings, sources, events.append, stop, 30)
                self.assertEqual(calls, [("ssh", False), ("transfer", sources[0]["source"])])
                self.assertIn({"kind": "deployment", "projectPath": "/experiments/r-" + settings["taskId"][:12]}, events)
                self.assertTrue(prepared[0]["source"].startswith("/assets/.research-dataset-cache/"))
                self.assertEqual(prepared[1]["source"], "/assets/validation.tsv")
                self.assertIsNotNone(prepared)
                self.assertEqual(guided_runner.run_generated(
                    settings, design, sources, events.append, stop, 30, prepared_datasets=prepared,
                    prepared_resources=[{"id": "backbone", "path": "/assets/model"}],
                    environment={"pythonExecutable": "/usr/bin/python3"}), 0)
                self.assertEqual(uploaded, [*prepared, {"name": "backbone", "source": "/assets/model"}])
                self.assertEqual(calls[-2:], [("ssh", True), ("run", True)])

                other_task = dict(settings, taskId="2" * 32)
                self.assertEqual(guided_runner.prepare_guided_datasets(other_task, sources, events.append, stop, 30),
                                 prepared)
                self.assertEqual([row for row in calls if row[0] == "transfer"], [("transfer", sources[0]["source"])])
                self.assertFalse(list(sftp.path("/experiments").rglob(".incoming-*")))
                self.assertFalse(list(sftp.path("/assets").rglob(".incoming-*")))
                self.assertTrue(any(event.get("guidedStage") == "run" for event in events))
                self.assertTrue(any(event.get("outputPath", "").endswith("/output") for event in events))

    def test_missing_asset_root_is_created_only_for_new_shared_downloads(self):
        with tempfile.TemporaryDirectory(prefix=".shared-root-test-", dir=Path.cwd()) as temp:
            sftp = FakeSFTP(Path(temp))
            for path in ("/storage", "/code-one", "/code-one/task", "/code-two", "/code-two/task",
                         "/code-one/.research-dataset-cache"):
                sftp.mkdir(path)
            legacy_source = "https://example.org/old.csv"
            legacy = "/code-one/.research-dataset-cache/" + hashlib.sha256(legacy_source.encode("ascii")).hexdigest()
            sftp.path(legacy).write_bytes(b"value\n1\n")
            downloads = []

            def download(item, channel, directory, _emit, _stop, _deadline):
                downloads.append(item["source"])
                path = posixpath.join(directory, item["name"])
                channel.path(path).write_bytes(b"value\n2\n")
                return path

            stop = threading.Event()
            root = "/storage/shared-assets"

            def prepare(source, project):
                rows, _ = prepare_experiment_inputs(sftp, root, [{"name": "data.csv", "source": source}], project,
                                                    (), emit=lambda _: None, stop=stop, deadline=time.monotonic() + 10,
                                                    stage_dataset=download)
                return rows[0]["source"]

            self.assertIsNone(prepare_shared_asset_root(sftp, root, stop, time.monotonic() + 10))
            self.assertEqual(prepare(legacy_source, "/code-one/task"), legacy)
            self.assertFalse(sftp.path(root).exists())
            self.assertEqual(downloads, [])

            new_source = "https://example.org/new.csv"
            stored = prepare(new_source, "/code-one/task")
            self.assertTrue(stored.startswith(root + "/.research-dataset-cache/"))
            self.assertEqual(prepare(new_source, "/code-two/task"), stored)
            self.assertEqual(downloads, [new_source])
            self.assertEqual(sftp.path(legacy).read_bytes(), b"value\n1\n")
            self.assertFalse(sftp.path("/code-two/.research-dataset-cache").exists())

    def test_failed_asset_root_write_keeps_code_directories_untouched(self):
        class ReadOnlyAssetSFTP(FakeSFTP):
            def mkdir(self, name, mode=0o700):
                if name == "/assets/.research-dataset-cache":
                    raise PermissionError(name)
                super().mkdir(name, mode)

        with tempfile.TemporaryDirectory(prefix=".shared-root-test-", dir=Path.cwd()) as temp:
            sftp = ReadOnlyAssetSFTP(Path(temp))
            for path in ("/assets", "/code", "/code/task"):
                sftp.mkdir(path)

            def unused_download(*_):
                self.fail("Requests cannot start until the shared asset cache is writable")

            rows = [{"name": "inputs.csv", "source": "https://example.org/inputs.csv"}]
            stop = threading.Event()
            with self.assertRaisesRegex(AssetReuseError, "实验资产目录"):
                prepare_experiment_inputs(sftp, "/assets", rows, "/code/task", (), emit=lambda _: None, stop=stop,
                                          deadline=time.monotonic() + 10, stage_dataset=unused_download)
            self.assertFalse(list(sftp.path("/code").rglob(".research-dataset-cache")))
            with self.assertRaisesRegex(AssetReuseError, "上级目录"):
                prepare_shared_asset_root(sftp, "/missing/parent/assets", stop, time.monotonic() + 10, create=True)
            self.assertFalse(sftp.path("/missing").exists())


if __name__ == "__main__":
    unittest.main()
