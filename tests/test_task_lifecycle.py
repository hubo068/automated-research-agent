import tempfile
import threading
import unittest
from pathlib import Path
from unittest.mock import patch

from server import InputError, Workspace


class TaskLifecycleTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory(prefix=".task-lifecycle-", dir=Path.cwd())
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name)
        self.workspace = Workspace(self.root)
        self.addCleanup(lambda: self.workspace.close())
        self.first, self.second = tuple(self.workspace.tasks)[:2]

    def reopen(self):
        self.workspace.close()
        self.workspace = Workspace(self.root)

    def local_files(self, task_id):
        paper = self.root / "guided" / task_id / "papers" / "source.txt"
        bundle = self.root / "submissions" / f"{task_id}.zip"
        paper.parent.mkdir(parents=True, exist_ok=True)
        bundle.parent.mkdir(parents=True, exist_ok=True)
        paper.write_text("Attached source", encoding="utf-8")
        bundle.write_bytes(b"submission artifact")
        return paper, bundle

    def test_archive_persists_and_restoring_keeps_task_status_and_evidence(self):
        work = self.workspace
        status = work.tasks[self.first]["status"]
        work._record(work.tasks[self.first], "Retained evidence")
        files = self.local_files(self.first)
        self.assertTrue(work.archive_task(self.first)["archivedAt"])
        self.assertTrue(all(path.is_file() for path in files))
        self.assertTrue(any(row["message"] == "Retained evidence" for row in work.log_page(self.first, None, "100")["logs"]))
        with self.assertRaises(InputError):
            work.decide(self.first, {"option": "revise"})

        self.reopen()
        work = self.workspace
        tasks = work.state()["tasks"]
        first = next(row for row in tasks if row["id"] == self.first)
        self.assertTrue(first["archivedAt"])
        self.assertEqual(first["status"], status)
        self.assertNotIn("logs", first)
        self.assertIn("logs", next(row for row in work.state(self.first)["tasks"] if row["id"] == self.first))
        self.assertEqual(work.restore_task(self.first)["archivedAt"], "")
        self.assertEqual(work.tasks[self.first]["status"], status)
        self.assertTrue(all(path.is_file() for path in files))

    def test_busy_tasks_and_unconfirmed_deletion_preserve_records(self):
        work = self.workspace
        work.workers[self.first] = threading.Event()
        self.addCleanup(work.workers.pop, self.first, None)
        with self.assertRaises(InputError):
            work.archive_task(self.first)
        with self.assertRaises(InputError):
            work.delete_task(self.first, {"confirm": True})
        work.workers.pop(self.first)
        with self.assertRaises(InputError):
            work.delete_task(self.first, {"confirm": False})
        self.assertIn(self.first, work.tasks)

    def test_delete_commits_before_cleaning_and_removes_only_the_selected_task(self):
        work = self.workspace
        target_files = self.local_files(self.first)
        other_files = self.local_files(self.second)
        shared = self.root / "assets" / "shared.csv"
        shared.parent.mkdir()
        shared.write_bytes(b"a,b\n1,2\n")
        work._record(work.tasks[self.first], "Target log")
        work._record(work.tasks[self.second], "Unrelated log")

        with patch.object(work, "_save", side_effect=OSError("simulated workspace save failure")):
            with self.assertRaises(OSError):
                work.delete_task(self.first, {"confirm": True})
        self.assertIn(self.first, work.tasks)
        self.assertTrue(all(path.is_file() for path in (*target_files, *other_files, shared)))
        self.assertTrue(work.log_page(self.first, None, "100")["logs"])

        result = work.delete_task(self.first, {"confirm": True})
        self.assertFalse(result["cleanupPending"])
        self.assertNotIn(self.first, work.tasks)
        self.assertTrue(all(not path.exists() for path in target_files))
        self.assertTrue(all(path.is_file() for path in (*other_files, shared)))
        self.assertFalse(work.history.page(self.first, None, "100")["logs"])
        self.assertTrue(work.log_page(self.second, None, "100")["logs"])
        self.reopen()
        self.assertNotIn(self.first, self.workspace.tasks)
        self.assertIn(self.second, self.workspace.tasks)

    def test_incomplete_cleanup_is_retried_after_restart(self):
        work = self.workspace
        target_files = self.local_files(self.first)
        with patch.object(work, "_cleanup_deleted_task", side_effect=PermissionError("temporary file lock")):
            result = work.delete_task(self.first, {"confirm": True})
        self.assertTrue(result["cleanupPending"])
        self.assertNotIn(self.first, work.tasks)
        self.assertTrue(all(path.is_file() for path in target_files))

        self.reopen()
        self.assertNotIn(self.first, self.workspace.tasks)
        self.assertNotIn(self.first, self.workspace.pending_task_deletions)
        self.assertTrue(all(not path.exists() for path in target_files))
        self.assertFalse(self.workspace.history.page(self.first, None, "100")["logs"])


if __name__ == "__main__":
    unittest.main()
