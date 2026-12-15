"""Deletion is scoped to a recorded task, independent of run settings and UI state."""

import json
import os
from pathlib import Path
import shlex
import subprocess
import sys
import tempfile
import threading
import unittest
from unittest.mock import patch

import guided_runner
import remote_project_cleanup as cleanup
from server import InputError, Workspace


class DeleteTaskTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.work = Workspace(Path(folder.name))
        self.addCleanup(self.work.close)
        self.work.settings.update(remoteHost="compute.test", remoteUser="lab", codeDir="/data/lab",
                                  assetRoot="/data/lab/assets", remotePassword="test-ssh-secret",
                                  githubToken="test-github-secret")
        task = next(iter(self.work.tasks.values()))
        self.task_id = task["id"]
        self.path = "/data/lab/r-" + self.task_id[:12]
        task.update(mode="ssh", guided=dict(papers=[], target=self.work._remote_target(), remoteProjectPath=self.path,
                                          stage="data", directions=[], analyses=[], projectAssetRoots=["/old/assets"]))
        self.task = task
        self.body = dict(confirm=True, deleteRemoteProject=True, expectedProjectPath=self.path)

    def delete(self, **overrides):
        return self.work.delete_task(self.task_id, {**self.body, **overrides})

    def test_archived_task_both_scopes(self):
        self.work.archive_task(self.task_id)
        row = next(r for r in self.work.state(self.task_id)["tasks"] if r["id"] == self.task_id)
        self.assertEqual(row["deletionProjectPath"], self.path)

        def remove(settings, path, assets, stop):
            self.assertEqual(path, self.path)
            self.assertEqual(settings["taskId"], self.task_id)
            self.assertNotIn("githubToken", settings)
            self.assertEqual(assets, ["/data/lab/assets", "/old/assets"])
            self.assertIn(self.task_id, self.work.tasks)
            self.assertFalse(stop.is_set())
            return "deleted"

        with patch("server.delete_guided_project", side_effect=remove) as remote:
            self.assertEqual(self.delete()["remoteProject"], "deleted")
            remote.assert_called_once()
        self.assertNotIn(self.task_id, self.work.tasks)

    def test_keep_project_works_offline(self):
        self.work.settings.update(remoteHost="")
        with patch("server.delete_guided_project") as remote:
            self.assertEqual(self.delete(deleteRemoteProject=False)["remoteProject"], "kept")
            remote.assert_not_called()
        self.assertNotIn(self.task_id, self.work.tasks)

    def test_running_task_stale_dialog_and_mismatched_target_cannot_delete(self):
        with patch("server.delete_guided_project") as remote:
            for changes in (dict(confirm=False), dict(deleteRemoteProject="false"), dict(expectedProjectPath="/data")):
                with self.assertRaises(InputError):
                    self.delete(**changes)
            with self.assertRaises(InputError):
                self.work.delete_task(self.task_id, {"confirm": True})
            self.work.workers[self.task_id] = threading.Event()
            with self.assertRaises(InputError):
                self.delete()
            self.work.workers.pop(self.task_id)
            with patch.object(self.work, "_save", side_effect=OSError):
                with self.assertRaises(OSError):
                    self.delete()
            self.work.settings["remoteHost"] = "changed.test"
            with self.assertRaises(InputError):
                self.delete()
            remote.assert_not_called()
        self.assertIn(self.task_id, self.work.tasks)

    def test_timeout_preserves_local_files_then_absent_project_is_retryable(self):
        paper = self.work.data_dir / "guided" / self.task_id / "papers" / "test.txt"
        paper.parent.mkdir(parents=True)
        paper.write_bytes(b"retained")
        with patch("server.delete_guided_project", side_effect=[TimeoutError("timeout"), "absent"]):
            with self.assertRaisesRegex(InputError, "本地任务已保留"):
                self.delete()
            self.assertTrue(paper.exists())
            self.assertIn(self.task_id, self.work.tasks)
            self.assertEqual(self.delete()["remoteProject"], "absent")
        self.assertFalse(paper.exists())

    def test_remote_wait_only_locks_this_task(self):
        entered, release = threading.Event(), threading.Event()

        def wait(*args):
            entered.set()
            self.assertTrue(release.wait(5))
            return "deleted"

        results = []
        with patch("server.delete_guided_project", side_effect=wait):
            worker = threading.Thread(target=lambda: results.append(self.delete()))
            worker.start()
            try:
                self.assertTrue(entered.wait(5))
                with self.assertRaises(InputError):
                    self.delete(deleteRemoteProject=False)
                with self.assertRaises(InputError):
                    self.work._task(self.task_id, writable=True)
                self.assertFalse(self.work._can_manage_task_lifecycle(self.task))
                other = next(k for k in self.work.tasks if k != self.task_id)
                self.assertTrue(self.work.archive_task(other)["archivedAt"])
            finally:
                release.set()
                worker.join(5)
        self.assertTrue(results[0]["ok"])

    def test_legacy_record_only_and_no_guess_from_logs(self):
        g = self.task["guided"]
        del g["remoteProjectPath"]
        project = "/data/lab/research-" + self.task_id
        self.task["logs"].append(dict(message="实验目录：" + project + "/attempt-1-abcd"))
        self.assertEqual(self.work._recorded_project(self.task), "")
        g["remotePath"] = project + "/attempt-1-abcd"
        self.assertEqual(self.work._recorded_project(self.task), project)
        with patch("server.delete_guided_project", return_value="deleted") as remote:
            self.delete(expectedProjectPath=project)
            self.assertEqual(remote.call_args.args[1], project)

    def test_ssh_cleanup_receipt_required_and_arguments_are_quoted(self):
        self.path = "/data/lab's code/r-" + self.task_id[:12]
        self.work.settings["codeDir"] = "/data/lab's code"
        self.task["guided"].update(target=self.work._remote_target(), remoteProjectPath=self.path)
        self.body["expectedProjectPath"] = self.path
        responses = iter([("owner", 0), ("deleted", 1), ("", 0), ("deleted", 0)])
        commands = []

        def connection(settings, emit, stop, deadline, operation, label, **kwargs):
            return operation(None, emit, stop, deadline)

        def execute(client, command, receive, abort, deadline):
            commands.append(command)
            result, status = next(responses)
            if result:
                receive(dict(kind="log", message="RESEARCH_PROJECT_CLEANUP " + result))
            return status

        with (patch.object(guided_runner, "_ssh_operation", side_effect=connection),
              patch.object(guided_runner, "_select_python", return_value=dict(pythonExecutable="/bin/python3")),
              patch.object(guided_runner, "_stream_ssh", side_effect=execute)):
            for _ in range(3):
                with self.assertRaises(InputError):
                    self.delete()
                self.assertIn(self.task_id, self.work.tasks)
            self.assertEqual(self.delete()["remoteProject"], "deleted")
        self.assertEqual(len(commands), 4)
        for command in commands:
            self.assertNotIn("test-ssh-secret", command)
            parts = shlex.split(command)
            self.assertEqual(parts[:5], ["/bin/python3", "-I", "-S", "-B", "-c"])
            self.assertEqual(json.loads(parts[-1])["path"], self.path)


class ProjectBoundaryTests(unittest.TestCase):
    def test_project_names_are_exact(self):
        task_id = "abcd" * 8
        for name in ["r-" + task_id[:n] for n in (12, 20, 32)] + ["research-" + task_id]:
            self.assertEqual(cleanup.project_name(task_id, "/work/" + name), name)
        for path in ("/", "/work/assets", "/work/../r-" + task_id, "/work/r-" + "1" * 12,
                     "/work/r-" + task_id[:11], "r-" + task_id, "/work/research-" + task_id + "/run"):
            with self.assertRaises(cleanup.Refused):
                cleanup.project_name(task_id, path)

    @unittest.skipUnless(sys.platform == "linux", "Linux SSH helper requires dir_fd and /proc")
    def test_native_helper_isolation(self):
        task_id = "a" * 32
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder).resolve()
            shared = root / "assets"
            shared.mkdir()
            weights = shared / "weights"
            weights.write_bytes(b"shared")
            project = root / ("r-" + task_id[:12])
            other = root / ("r-" + "b" * 12)
            other.mkdir()

            def run(expected, path=project, assets=()):
                payload = dict(task_id=task_id, path=str(path), code_dir=str(root), asset_roots=assets, timeout=10)
                result = subprocess.check_output(
                    [sys.executable, "-I", "-S", "-B", "-c", Path(cleanup.__file__).read_text("utf-8"),
                     json.dumps(payload)], timeout=15)
                self.assertEqual(result.decode().strip(), "RESEARCH_PROJECT_CLEANUP " + expected)
                self.assertEqual(weights.read_bytes(), b"shared")
                self.assertTrue(other.is_dir())

            run("absent")
            project.symlink_to(shared)
            run("owner")
            project.unlink()
            project.mkdir()
            marker = project / cleanup.MARKER
            run("owner")
            marker.symlink_to(weights)
            run("owner")
            marker.unlink()
            marker.write_bytes(b"a" * 12 + b"b" * 20)
            run("owner")
            marker.write_bytes(task_id.encode())
            run("assets", assets=[str(project / "nested-assets")])
            run("path", path=other / project.name)
            run_dir = project / "attempt-1-abcd"
            run_dir.mkdir()
            (run_dir / "model").symlink_to(shared)
            (run_dir / "data").symlink_to(weights)
            (run_dir / "cycle").symlink_to(project)
            (run_dir / "other").symlink_to(other)
            os.link(weights, run_dir / "hardlink")
            (run_dir / "experiment.py").write_text("pass")
            run("deleted")
            self.assertFalse(project.exists())
            run("absent")
            legacy = root / ("research-" + task_id)
            legacy.mkdir()
            run("deleted", path=legacy)
            self.assertFalse(legacy.exists())
