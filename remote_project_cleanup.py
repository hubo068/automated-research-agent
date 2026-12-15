"""Fixed Linux helper sent over SSH. Only remove the recorded managed project."""

import json
import os
import posixpath
import re
import signal
import stat
import sys
from contextlib import contextmanager


MARKER = ".research-task-id"


class Refused(Exception):
    pass


def project_name(task_id, path):
    if (not isinstance(task_id, str) or not re.fullmatch("[a-f0-9]{32}", task_id)
            or not isinstance(path, str) or not path.startswith("/") or path.startswith("//")
            or posixpath.normpath(path) != path or re.search(r"[\x00-\x1f\x7f]", path)):
        raise Refused("path")
    name = posixpath.basename(path)
    if name != "research-" + task_id and name not in {"r-" + task_id[:n] for n in (12, 20, 32)}:
        raise Refused("path")
    return name


def _mount(fd):
    # Even a bind mount on the same filesystem must never be traversed.
    with open("/proc/self/fdinfo/%d" % fd, "rb") as stream:
        for line in stream:
            if line.startswith(b"mnt_id:"):
                return int(line.split()[1])
    raise Refused("mount")


@contextmanager
def _directory(name, parent=None):
    fd = os.open(name, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW, dir_fd=parent)
    try:
        if parent is not None and _mount(fd) != _mount(parent):
            raise Refused("mount")
        yield fd
    finally:
        os.close(fd)


def _check_owner(fd, task_id, legacy):
    try:
        marker = os.open(MARKER, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=fd)
    except FileNotFoundError:
        if legacy:
            return False
        raise Refused("owner")
    except OSError:
        raise Refused("owner")
    try:
        info = os.fstat(marker)
        if not stat.S_ISREG(info.st_mode) or os.read(marker, 33) != task_id.encode("ascii"):
            raise Refused("owner")
        return True
    finally:
        os.close(marker)


def _unchanged(parent, name, fd):
    if not os.path.samestat(os.stat(name, dir_fd=parent, follow_symlinks=False), os.fstat(fd)):
        raise Refused("path")


def _empty(fd, keep_marker=False):
    for name in os.listdir(fd):
        if keep_marker and name == MARKER:
            continue
        info = os.stat(name, dir_fd=fd, follow_symlinks=False)
        if stat.S_ISDIR(info.st_mode):
            with _directory(name, fd) as child:
                if not os.path.samestat(info, os.fstat(child)):
                    raise Refused("path")
                _empty(child)
                _unchanged(fd, name, child)
                os.rmdir(name, dir_fd=fd)
        else:
            # Unlink the entry itself, including links to shared assets.
            os.unlink(name, dir_fd=fd)


def remove_project(task_id, path, code_dir, asset_roots):
    name = project_name(task_id, path)
    root = os.path.realpath(os.path.expanduser(code_dir))
    if root != posixpath.dirname(path) or os.path.realpath(root) != root:
        raise Refused("path")
    for asset in [posixpath.join(root, "assets"), *asset_roots]:
        for location in (posixpath.normpath(asset), os.path.realpath(asset)):
            if posixpath.commonpath([location, path]) in (location, path):
                raise Refused("assets")
    with _directory(root) as parent:
        try:
            info = os.stat(name, dir_fd=parent, follow_symlinks=False)
        except FileNotFoundError:
            return "absent"
        if not stat.S_ISDIR(info.st_mode) or info.st_uid != os.geteuid():
            raise Refused("owner")
        with _directory(name, parent) as fd:
            if not os.path.samestat(info, os.fstat(fd)):
                raise Refused("path")
            marked = _check_owner(fd, task_id, name == "research-" + task_id)
            _empty(fd, keep_marker=True)
            _unchanged(parent, name, fd)
            if marked:
                _check_owner(fd, task_id, False)
                os.unlink(MARKER, dir_fd=fd)
            try:
                os.rmdir(name, dir_fd=parent)
            except OSError:
                # Keep the project identifiable if a late write prevents rmdir.
                if marked:
                    with os.fdopen(os.open(MARKER, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600, dir_fd=fd), "wb") as out:
                        out.write(task_id.encode("ascii"))
                raise
    return "deleted"


if __name__ == "__main__":
    request = json.loads(sys.argv[1])
    signal.alarm(request.pop("timeout"))
    try:
        result = remove_project(**request)
    except Refused as error:
        result = str(error)
    except (OSError, ValueError, RecursionError):
        result = "failed"
    print("RESEARCH_PROJECT_CLEANUP " + result)
