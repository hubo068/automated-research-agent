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
