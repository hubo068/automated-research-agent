import ast
import json
import shlex
import subprocess
import sys
import tempfile
import threading
import unittest
from pathlib import Path
from unittest.mock import patch

from guided_runner import _PROBE, PROBE_PREFIX, probe_conda_environments, probe_disk_space, probe_environment
from server import InputError, Workspace


class SettingsCodeSpaceTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.work = Workspace(Path(folder.name), seed_demo=False)
        self.addCleanup(self.work.close)
        self.work.settings.update(codeDir="/code", remoteHost="lab.invalid", remoteUser="user",
                                  remotePassword="fixture-password", githubToken="fixture-token")

    def test_saved_remote_without_task_only_reports_code_disk(self):
        facts = {"diskSpace": [{"kind": "assets", "freeBytes": 123}, {"kind": "code", "freeBytes": 0}],
                 "diskCheckedAt": "2026-12-15T03:04:05+00:00"}
        with patch("server.probe_disk_space", return_value=facts) as probe:
            result = self.work.code_directory_space()
        self.assertEqual(result, {"freeBytes": 0, "diskCheckedAt": facts["diskCheckedAt"], "remote": True})
        settings = probe.call_args.args[0]
        self.assertEqual(settings["codeDir"], "/code")
        self.assertNotIn("githubToken", settings)
        self.assertNotIn("apiKey", settings)
        self.assertFalse(self.work.tasks)

    def test_unavailable_remote_never_reports_local_or_assets(self):
        with patch("server.probe_disk_space", side_effect=[
                {"diskSpace": [{"kind": "assets", "freeBytes": 123}]}, TimeoutError("fixture-password")]) as probe:
            with self.assertRaisesRegex(InputError, "服务器代码目录"):
                self.work.code_directory_space()
            with self.assertRaises(InputError) as error:
                self.work.code_directory_space()
            self.assertNotIn("fixture-password", str(error.exception))
            self.work.settings["remoteUser"] = ""
            with self.assertRaisesRegex(InputError, "SSH 用户"):
                self.work.code_directory_space()
            self.assertEqual(probe.call_count, 2)

    def test_reject_result_when_settings_changed_during_probe(self):
        def change(*args):
            self.work.settings["codeDir"] = "/other"
            return {"diskSpace": [{"kind": "code", "freeBytes": 123}], "diskCheckedAt": "2026-12-15"}
        with patch("server.probe_disk_space", side_effect=change), self.assertRaisesRegex(InputError, "已更改"):
            self.work.code_directory_space()

    def test_local_and_missing_directory(self):
        self.work.settings.update(remoteHost="", remoteUser="", codeDir=str(self.work.data_dir))
        with patch("server.probe_disk_space") as probe:
            result = self.work.code_directory_space()
            self.assertFalse(result["remote"])
            self.assertGreaterEqual(result["freeBytes"], 0)
            for path in ("", str(self.work.data_dir / "missing")):
                self.work.settings["codeDir"] = path
                with self.assertRaises(InputError):
                    self.work.code_directory_space()
            probe.assert_not_called()


class GuidedDiskSpaceTests(unittest.TestCase):
    def test_disk_only_probe_checks_existing_code_and_asset_directories(self):
        ast.parse(_PROBE, feature_version=(3, 8))
        with tempfile.TemporaryDirectory(prefix=".disk-probe-", dir=Path.cwd()) as temporary:
            code = Path(temporary).resolve()
            assets = code / "assets"
            assets.mkdir()

            def checked(asset_root):
                result = subprocess.run([sys.executable, "-B", "-c", _PROBE, sys.executable,
                                         str(code), asset_root, "disk"],
                                        check=True, capture_output=True, text=True, timeout=10)
                return json.loads(result.stdout.strip().removeprefix(PROBE_PREFIX))

            facts = checked("")
            self.assertNotIn("gpus", facts)
            self.assertEqual([(row["kind"], Path(row["path"])) for row in facts["diskSpace"]],
                             [("code", code), ("assets", assets)])
            for row in facts["diskSpace"]:
                self.assertGreater(row["totalBytes"], 0)
                self.assertLessEqual(0, row["freeBytes"])
                self.assertLessEqual(row["freeBytes"], row["totalBytes"])
            self.assertEqual([row["kind"] for row in checked(str(code / "missing"))["diskSpace"]], ["code"])

    def test_ssh_probe_preserves_verified_disk_values_and_marks_the_check_time(self):
        settings = {"remotePython": "/opt/venv/bin/python", "codeDir": "/mnt/run files", "assetRoot": "/data/assets"}
        expected = {"kind": "code", "path": "/mnt/run files", "freeBytes": 10, "totalBytes": 500}
        seen = []

        def ssh(_settings, emit, stop, deadline, operation, _label, *, runs_process):
            self.assertFalse(runs_process)
            return operation(None, emit, stop, deadline)

        def stream(_client, command, emit, _stop, _deadline):
            argv = shlex.split(command)
            self.assertEqual(argv[-4:-1], [settings["remotePython"], settings["codeDir"], settings["assetRoot"]])
            seen.append(argv[-1])
            facts = {"pythonVersion": "3.8.20", "pythonExecutable": settings["remotePython"],
                     "diskSpace": [expected, dict(expected, path="bad"), dict(expected, freeBytes=501)], "cpuCount": 2}
            emit({"kind": "log", "message": PROBE_PREFIX + json.dumps(facts)})
            return 0

        with patch("guided_runner._protected_ssh", ssh), patch("guided_runner._stream_ssh", stream):
            environment = probe_environment(settings, lambda _: None, threading.Event())
            capacity = probe_disk_space(settings, lambda _: None, threading.Event())
        self.assertEqual(seen, ["inventory", "disk"])
        self.assertEqual(environment["cpuCount"], 2)
        self.assertEqual(environment["diskSpace"], [expected])
        self.assertEqual(capacity["diskSpace"], [expected])
        self.assertTrue(capacity["diskCheckedAt"].endswith("+00:00"))
        self.assertNotIn("cpuCount", capacity)

    def test_conda_scan_uses_bootstrap_and_only_returns_bound_interpreters(self):
        settings = {"remotePython": "/old/env/bin/python", "codeDir": "/mnt/experiments"}
        expected = {"name": "vision", "prefix": "/opt/conda/envs/vision",
                    "pythonExecutable": "/opt/conda/envs/vision/bin/python", "pythonVersion": "3.11.10",
                    "packages": {"torch": "2.5.1+cu121", "torchvision": "0.20.1"}, "compatible": True}

        def ssh(_settings, emit, stop, deadline, operation, _label, *, runs_process):
            self.assertFalse(runs_process)
            return operation(None, emit, stop, deadline)

        def stream(_client, command, emit, _stop, _deadline):
            self.assertEqual(shlex.split(command)[-4:], ["", settings["codeDir"], "", "conda"])
            facts = {"pythonVersion": "3.8.20", "pythonExecutable": "/usr/bin/python3",
                     "condaEnvironments": [dict(expected, pythonExecutable="/usr/bin/python3"), expected],
                     "condaInventoryPartial": True}
            emit({"kind": "log", "message": PROBE_PREFIX + json.dumps(facts)})
            return 0

        with patch("guided_runner._protected_ssh", ssh), patch("guided_runner._stream_ssh", stream):
            inventory = probe_conda_environments(settings, lambda _: None, threading.Event())
        self.assertEqual(inventory["condaEnvironments"], [expected])
        self.assertTrue(inventory["condaInventoryPartial"])


if __name__ == "__main__":
    unittest.main()
