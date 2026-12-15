"""Durable task activity history, separate from the recent log preview."""

import sqlite3
from contextlib import closing, contextmanager


RECENT_LOGS = 500
MAX_LOG_PAGE = 250
LAST_SEQUENCE = 2**63 - 1
LOG_COLUMNS = "sequence, time, level, source, message"


class ResearchLogs:
    def __init__(self, path):
        self.path = path
        with self._connect() as db:
            db.execute("PRAGMA journal_mode=WAL")
            db.executescript("""
                CREATE TABLE IF NOT EXISTS research_log (
                    sequence INTEGER PRIMARY KEY AUTOINCREMENT,
                    task_id TEXT NOT NULL,
                    time TEXT NOT NULL,
                    level TEXT NOT NULL,
                    source TEXT NOT NULL,
                    message TEXT NOT NULL
                );
                CREATE INDEX IF NOT EXISTS research_log_task
                ON research_log(task_id, sequence);
            """)

    @contextmanager
    def _connect(self):
        with closing(sqlite3.connect(self.path, timeout=5.0)) as db, db:
            db.row_factory = sqlite3.Row
            db.execute("PRAGMA synchronous=NORMAL")
            yield db

    @staticmethod
    def _values(task_id, entry):
        return task_id, entry["time"], entry["level"], entry.get("source", "recorded"), entry["message"]

    def restore(self, task_id, existing):
        """Import the previous workspace's retained entries exactly once."""
        with self._connect() as db:
            found = db.execute("SELECT 1 FROM research_log WHERE task_id = ? LIMIT 1", (task_id,)).fetchone()
            if not found and existing:
                db.executemany(
                    "INSERT INTO research_log(task_id, time, level, source, message) VALUES (?, ?, ?, ?, ?)",
                    (self._values(task_id, entry) for entry in existing),
                )
            rows = db.execute(f"SELECT {LOG_COLUMNS} FROM research_log WHERE task_id = ? ORDER BY sequence DESC LIMIT ?",
                              (task_id, RECENT_LOGS)).fetchall()
            return [dict(row) for row in reversed(rows)]

    def append(self, task_id, entry):
        with self._connect() as db:
            cursor = db.execute("INSERT INTO research_log(task_id, time, level, source, message) VALUES (?, ?, ?, ?, ?)",
                                self._values(task_id, entry))
            return dict(entry, sequence=cursor.lastrowid)

    def delete_task(self, task_id):
        with self._connect() as db:
            db.execute("DELETE FROM research_log WHERE task_id = ?", (task_id,))

    def last_deployment(self, task_id, attempt):
        """A v51 review can outlive the recent log preview."""
        with self._connect() as db:
            row = db.execute(
                "SELECT source, message FROM research_log WHERE task_id = ? AND source = 'runner' "
                "AND message LIKE ? ORDER BY sequence DESC LIMIT 1",
                (task_id, f"已上传实验源文件至 %/attempt-{attempt}-____________。"),
            ).fetchone()
            return [dict(row)] if row else []

    def model_evidence(self, task_id):
        """Recover older bindings even when retries have filled the recent log window."""
        with self._connect() as db:
            rows = db.execute(
                "SELECT substr(message, 1, 1000) FROM research_log WHERE task_id = ? AND source = 'runner' "
                "AND message LIKE '[MODEL] %' AND (message LIKE '%识别依赖%' OR message LIKE '%核验通过%' "
                "OR message LIKE '%固定版本%') ORDER BY sequence DESC LIMIT 160", (task_id,))
            return [row[0] for row in rows]

    def latest_blocker(self, task_id):
        with self._connect() as db:
            row = db.execute(
                "SELECT message FROM research_log WHERE task_id = ? AND source = 'runner' "
                "AND message LIKE 'Experiment blocked: {%' ORDER BY sequence DESC LIMIT 1", (task_id,)).fetchone()
            return row[0] if row else ""

    def page(self, task_id, before, limit):
        if before is not None and (not before.isascii() or not before.isdecimal() or len(before) > 19):
            raise ValueError("无效的日志位置。")
        if not limit.isascii() or not limit.isdecimal() or len(limit) > 3 or not 1 <= int(limit) <= MAX_LOG_PAGE:
            raise ValueError("每次可读取 1 至 250 条日志。")
        bound = int(before) - 1 if before is not None else LAST_SEQUENCE
        if not 0 <= bound <= LAST_SEQUENCE:
            raise ValueError("无效的日志位置。")
        limit = int(limit)
        with self._connect() as db:
            rows = db.execute(f"SELECT {LOG_COLUMNS} FROM research_log WHERE task_id = ? AND sequence <= ? "
                              "ORDER BY sequence DESC LIMIT ?", (task_id, bound, limit + 1)).fetchall()
        result = [dict(row) for row in reversed(rows[:limit])]
        return {"logs": result, "nextBefore": str(result[0]["sequence"]) if len(rows) > limit else None}

    def iter_entries(self, task_id):
        with self._connect() as db:
            for row in db.execute(f"SELECT {LOG_COLUMNS} FROM research_log WHERE task_id = ? ORDER BY sequence", (task_id,)):
                yield row
