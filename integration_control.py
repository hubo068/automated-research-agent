"""Protect workspace ownership and coordinate updates of a managed instance."""

import json
import os
import re
import threading
from contextlib import contextmanager


class WorkspaceInUse(RuntimeError):
    pass


@contextmanager
def workspace_lease(directory):
    directory.mkdir(parents=True, exist_ok=True)
    with (directory / ".server.lock").open("a+b") as lock:
        lock.seek(0)
        try:
            if os.name == "nt":
                import msvcrt

                msvcrt.locking(lock.fileno(), msvcrt.LK_NBLCK, 1)
            else:
                import fcntl

                fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError as exc:
            raise WorkspaceInUse("该数据目录正在被另一个工作台使用，请先关闭原实例。") from exc
        yield


class IntegrationControl:
    def __init__(self, server, directory):
        self.server = server
        self.directory = directory
        self.finished = threading.Event()
        self.last_request = ""

    def _write(self, filename, body):
        target = self.directory / filename
        temporary = target.with_suffix(".tmp")
        temporary.write_text(json.dumps(body, ensure_ascii=False), encoding="utf-8")
        os.replace(temporary, target)

    def _status(self, state):
        self._write("status.json", {"status": state, "pid": os.getpid(), "port": self.server.server_port})

    def start(self):
        self._status("ready")
        threading.Thread(target=self._listen, daemon=True).start()

    def finish(self):
        self.finished.set()
        try:
            self._status("stopped")
        except OSError:
            pass

    def _listen(self):
        request_path = self.directory / "stop.request.json"
        while not self.finished.wait(0.2):
            try:
                request = json.loads(request_path.read_text(encoding="utf-8-sig"))
            except (OSError, ValueError):
                continue
            request_id = request.get("id") if isinstance(request, dict) else None
            if (not isinstance(request_id, str) or request_id == self.last_request
                    or not re.fullmatch(r"[a-zA-Z0-9_-]{1,80}", request_id)):
                continue
            self.last_request = request_id
            workspace = self.server.workspace
            accepted, message = workspace.reserve_update()
            try:
                self._write("stop.response.json", {"id": request_id, "status": "stopping" if accepted else "busy",
                                                   "message": message})
            except OSError:
                if accepted:
                    workspace.cancel_update()
                continue
            if accepted:
                self.server.shutdown()
                return
