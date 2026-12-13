"""Install and switch a pinned research-workstation release on Windows."""

from __future__ import annotations

import argparse
import contextlib
import hashlib
import http.client
import importlib.util
import json
import os
import re
import shutil
import socket
import stat
import subprocess
import sys
import tempfile
import time
import traceback
import unicodedata
import webbrowser
from datetime import datetime
from pathlib import Path
from uuid import uuid4


DEFAULT_PORT = 8791
READY_TIMEOUT = 30
STOP_REPLY_TIMEOUT = 12
STOP_EXIT_TIMEOUT = 30
MANIFEST_NAME = ".release-manifest.json"
STARTER_NAME = "启动联调版.cmd"
PORTABLE_STARTER_NAME = "start-integration.cmd"
MANAGER_NAME = "integration_installer.py"
BOOTSTRAP_PYTHON = "bootstrap-python.txt"
PACKAGED_PYTHON = Path("runtime") / "python.exe"
SERVER_BOOTSTRAP = (
    "import pathlib, runpy, sys;"
    "script = pathlib.Path(sys.argv.pop(1)).resolve();"
    "sys.path.insert(0, str(script.parent));"
    "sys.argv[0] = str(script);"
    "runpy.run_path(str(script), run_name='__main__')"
)
HEX_ID = re.compile(r"[a-f0-9]{32}\Z")
VERSION = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]{0,63}\Z")
HEX_SHA = re.compile(r"[A-Fa-f0-9]{64}\Z")
WINDOWS_DEVICE = {"AUX", "CON", "CONIN$", "CONOUT$", "NUL", "PRN",
                  *(prefix + str(n) for prefix in ("COM", "LPT") for n in "123456789¹²³")}


class InstallError(RuntimeError):
    pass


class ConsoleLog:
    def __init__(self, console, log):
        self.console = console
        self.log = log

    def __getattr__(self, name):
        return getattr(self.console, name)

    def write(self, text):
        size = self.console.write(text)
        try:
            self.log.write(text)
            self.log.flush()
        except OSError:
            pass
        return size


def log_invocation(args):
    chosen = os.environ.get("RESEARCH_INTEGRATION_LOG")
    management = any(flag in args for flag in ("--start", "--stop", "--rollback"))
    directory = Path(tempfile.gettempdir())
    default = directory / ("research-platform-management.log" if management else "research-platform-update.log")
    log_path = Path(chosen) if chosen else default
    try:
        log = log_path.open("a" if chosen else "w", encoding="utf-8", errors="backslashreplace")
    except OSError:
        print(f"无法创建诊断日志 {log_path}，本次输出仍会显示在窗口。", file=sys.stderr)
        return main(args)
    with log, contextlib.redirect_stdout(ConsoleLog(sys.stdout, log)), contextlib.redirect_stderr(ConsoleLog(sys.stderr, log)):
        print(f"自动化科研平台联调工具 · {datetime.now().astimezone():%Y-%m-%d %H:%M:%S %z}", flush=True)
        print(f"诊断日志 {log_path}", flush=True)
        try:
            return main(args)
        except Exception:
            print("联调工具遇到未预期的错误。详细信息已记录。", file=sys.stderr)
            traceback.print_exc()
            return 1


def package_starter(package):
    for name in (PORTABLE_STARTER_NAME, STARTER_NAME):
        starter = package / name
        if starter.is_file():
            return starter
    raise InstallError("缺少联调版启动脚本。请将 ZIP 全部解压到普通文件夹后再运行更新。")


def json_read(path):
    with path.open("r", encoding="utf-8-sig") as handle:
        return json.load(handle)


def try_json(path):
    try:
        result = json_read(path)
        return result if isinstance(result, dict) else {}
    except (OSError, ValueError):
        return {}


def atomic_bytes(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    descriptor, temporary = tempfile.mkstemp(prefix=f".{path.name}-", suffix=".tmp", dir=path.parent)
    try:
        with os.fdopen(descriptor, "wb") as handle:
            handle.write(data)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(temporary, path)
    finally:
        Path(temporary).unlink(missing_ok=True)


def json_write(path, value):
    atomic_bytes(path, (json.dumps(value, ensure_ascii=False, indent=2) + "\n").encode("utf-8"))


def _plain_path(path):
    info = path.lstat()
    if stat.S_ISLNK(info.st_mode) or getattr(info, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT:
        raise InstallError("联调安装目录和发布包不能包含符号链接或连接点。")
    return info


def _plain_directory(path, create=False):
    if create:
        path.mkdir(exist_ok=True)
    if not stat.S_ISDIR(_plain_path(path).st_mode):
        raise InstallError("预期的联调目录被其他文件占用。")
    return path


def _valid_component(name):
    return (bool(name) and name not in {".", ".."} and not name.endswith((".", " "))
            and all(ord(char) >= 32 and char not in '<>:"\\|?*' for char in name)
            and name.split(".", 1)[0].upper() not in WINDOWS_DEVICE)


def _manifest(path):
    try:
        if _plain_path(path).st_size > 2_000_000:
            raise InstallError("发布清单过大。")
        data = json_read(path)
    except (OSError, ValueError) as error:
        raise InstallError("找不到有效的 release.json。请先将完整发布包解压到普通文件夹。") from error
    if not isinstance(data, dict):
        raise InstallError("发布清单格式无效。")
    version = data.get("version")
    files = data.get("files")
    if (not isinstance(version, str) or not VERSION.fullmatch(version) or not _valid_component(version)
            or not isinstance(files, dict) or not 1 <= len(files) <= 20000 or "server.py" not in files):
        raise InstallError("发布清单缺少有效的版本、文件哈希或 server.py。")
    canonical = {}
    folded = set()
    for name, digest in files.items():
        if not isinstance(name, str) or len(name) > 240 or not isinstance(digest, str) or not HEX_SHA.fullmatch(digest):
            raise InstallError("发布清单中含无效文件名或 SHA-256。")
        parts = name.split("/")
        if (not all(_valid_component(part) for part in parts) or
                parts[0].casefold() in {MANIFEST_NAME.casefold(), ".research-data", ".integration"}):
            raise InstallError("发布清单中含越界、保留或无效的文件路径。")
        key = unicodedata.normalize("NFC", name).casefold()
        if key in folded:
            raise InstallError("发布清单包含 Windows 上会相互覆盖的文件名。")
        folded.add(key)
        canonical[name] = digest.lower()
    if any("/".join(name.split("/")[:index]) in folded
           for name in folded for index in range(1, len(name.split("/")))):
        raise InstallError("发布清单包含文件与目录发生冲突的路径。")
    return {"version": version, "files": canonical}


def _tree_files(root, *, installed=False):
    _plain_directory(root)
    files = {}

    def failed(error):
        raise error

    for current, subdirs, names in os.walk(root, onerror=failed):
        current = Path(current)
        for name in subdirs:
            _plain_directory(current / name)
        for name in names:
            path = current / name
            if not stat.S_ISREG(_plain_path(path).st_mode):
                raise InstallError("发布目录应只包含普通源文件。")
            relative = path.relative_to(root).as_posix()
            if not installed or relative != MANIFEST_NAME:
                files[relative] = path
    return files


def _verify_tree(root, manifest, *, installed=False, destination=None):
    paths = _tree_files(root, installed=installed)
    if paths.keys() != manifest["files"].keys():
        raise InstallError("发布目录和清单的文件列表不符，请重新解压未修改的包。")
    for name, expected in manifest["files"].items():
        digest = hashlib.sha256()
        target = None
        if destination is not None:
            target = destination.joinpath(*name.split("/"))
            target.parent.mkdir(parents=True, exist_ok=True)
        with contextlib.ExitStack() as handles:
            source = handles.enter_context(paths[name].open("rb"))
            copy = handles.enter_context(target.open("xb")) if target is not None else None
            while data := source.read(1024 * 1024):
                digest.update(data)
                if copy is not None:
                    copy.write(data)
        if digest.hexdigest() != expected:
            raise InstallError(f"发布包 SHA-256 校验失败（{name}）。")


def _discard_stage(path, releases):
    if path.exists() and path.resolve().parent == releases.resolve() and path.name.startswith(".staging-"):
        _plain_directory(path)
        shutil.rmtree(path)


def stage_release(package, releases):
    manifest = _manifest(package / "release.json")
    source = package / "payload"
    target = releases / manifest["version"]
    if target.exists():
        actual = _manifest(target / MANIFEST_NAME)
        if actual != manifest:
            raise InstallError("同一版本号对应了不同文件。请使用带新版本号的完整发布包。")
        _verify_tree(source, manifest)
        _verify_tree(target, actual, installed=True)
        return manifest["version"]
    staging = Path(tempfile.mkdtemp(prefix=".staging-", dir=releases))
    try:
        _verify_tree(source, manifest, destination=staging)
        json_write(staging / MANIFEST_NAME, manifest)
        os.replace(staging, target)
    finally:
        _discard_stage(staging, releases)
    return manifest["version"]


@contextlib.contextmanager
def manager_lock(path):
    with contextlib.suppress(FileNotFoundError):
        if not stat.S_ISREG(_plain_path(path).st_mode):
            raise InstallError("联调管理锁路径被其他文件占用。")
    with path.open("a+b") as handle:
        if handle.tell() == 0:
            handle.write(b"\0")
            handle.flush()
        handle.seek(0)
        try:
            if os.name == "nt":
                import msvcrt
                msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)
            else:
                import fcntl
                fcntl.flock(handle.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError as error:
            raise InstallError("另一个联调安装或启动操作正在进行，请稍后再试。") from error
        try:
            yield
        finally:
            handle.seek(0)
            if os.name == "nt":
                msvcrt.locking(handle.fileno(), msvcrt.LK_UNLCK, 1)
            else:
                fcntl.flock(handle.fileno(), fcntl.LOCK_UN)


def _preferences_path():
    local = os.environ.get("RESEARCH_INTEGRATION_HOME") or os.environ.get("LOCALAPPDATA")
    if local:
        return Path(local) / "ResearchPlatformIntegration" / "install.json"
    return Path.home() / "AppData" / "Local" / "ResearchPlatformIntegration" / "install.json"


def choose_install(requested, package, action):
    if requested:
        return Path(requested).expanduser().resolve()
    if package.name == ".integration":
        return package.parent
    saved = try_json(_preferences_path()).get("installDir")
    if isinstance(saved, str) and (Path(saved) / ".integration" / "state.json").is_file():
        return Path(saved).resolve()
    if action != "install":
        raise InstallError("尚未找到联调安装目录，请使用 --install-dir 指定。")
    proposed = package.parent if (package.parent / ".research-data").is_dir() else (
        Path.home() / "Documents" / "自动化科研联调版")
    try:
        chosen = input(f"请输入联调安装目录（回车使用 {proposed}）\n> ").strip().strip('"')
    except (EOFError, KeyboardInterrupt):
        raise InstallError("安装目录未选择。可通过 --install-dir 指定后重试。") from None
    return Path(chosen or proposed).expanduser().resolve()


def _port_open(port):
    try:
        with socket.create_connection(("127.0.0.1", port), timeout=0.3):
            return True
    except OSError:
        return False


def _healthy(port):
    connection = http.client.HTTPConnection("127.0.0.1", port, timeout=0.8)
    try:
        connection.request("GET", "/api/auth/status")
        response = connection.getresponse()
        if response.status != 200:
            return False
        payload = json.loads(response.read(8192))
        return isinstance(payload, dict) and all(type(payload.get(key)) is bool for key in ("configured", "authenticated"))
    except (OSError, ValueError, http.client.HTTPException):
        return False
    finally:
        connection.close()


def _status(control, port):
    status = try_json(control / "status.json")
    if status.get("port") == port and type(status.get("pid")) is int and status["pid"] > 0:
        return status
    return {}


def _confirmed_ready(control, port, pid=None):
    status = _status(control, port)
    return (status.get("status") == "ready" and (pid is None or status["pid"] == pid) and _healthy(port))


def _wait_until(condition, seconds):
    deadline = time.monotonic() + seconds
    while True:
        if result := condition():
            return result
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            return None
        time.sleep(min(0.18, remaining))


class Installation:
    def __init__(self, base, args):
        self.base = base
        self.args = args
        self.directory = _plain_directory(base / ".integration", create=True)
        self.releases = _plain_directory(self.directory / "releases", create=True)
        self.controls = _plain_directory(self.directory / "controls", create=True)
        self.state_path = self.directory / "state.json"
        self.state = self._state()
        self.port = self.state["port"]

    def _state(self):
        if self.state_path.exists():
            _plain_path(self.state_path)
            state = try_json(self.state_path)
            if (type(state.get("port")) is not int or not 1 <= state["port"] <= 65535
                    or not isinstance(state.get("dataDir"), str) or not Path(state["dataDir"]).is_absolute()
                    or not isinstance(state.get("python"), str)
                    or (not state.get("python") and bool(state.get("active")))
                    or (state.get("python") and not Path(state["python"]).is_absolute())
                    or not isinstance(state.get("pythonRelease", ""), str)
                    or any(not isinstance(state.get(key), str) for key in ("active", "previous", "control"))):
                raise InstallError("联调安装状态无法读取。原有数据保留，请核对 .integration/state.json。")
            if self.args.port is not None and self.args.port != state["port"]:
                raise InstallError("已有联调实例使用原配置端口。请省略 --port 或传入相同端口。")
            if self.args.data_dir is not None and self.args.data_dir.resolve() != Path(state["dataDir"]).resolve():
                raise InstallError("已有联调实例使用原数据目录。请省略 --data-dir 或传入相同目录。")
        else:
            data = self.args.data_dir.resolve() if self.args.data_dir else self.base / ".research-data"
            bootstrap_python = Path(sys.executable).resolve()
            extracted_python = Path(__file__).resolve().parent / "payload" / PACKAGED_PYTHON
            # Do not record the updater's interpreter when it is in the extracted ZIP.
            original_python = "" if bootstrap_python == extracted_python.resolve() else str(bootstrap_python)
            state = {"port": self.args.port or DEFAULT_PORT, "dataDir": str(data),
                     "python": original_python, "pythonRelease": "", "active": "", "previous": "", "control": ""}
        data_dir = Path(state["dataDir"]).resolve()
        if data_dir == self.directory or data_dir.is_relative_to(self.directory):
            raise InstallError("研究数据目录必须位于联调版本目录之外。")
        return state

    def _save(self):
        json_write(self.state_path, self.state)

    def _release(self, version):
        if not isinstance(version, str) or not VERSION.fullmatch(version) or not _valid_component(version):
            raise InstallError("没有可启动的联调版本。请先运行一键更新。")
        directory = self.releases / version
        manifest = _manifest(directory / MANIFEST_NAME)
        if manifest["version"] != version:
            raise InstallError("已安装版本的清单与目录不符。")
        _verify_tree(directory, manifest, installed=True)
        return directory

    def _control(self, control_id):
        if not isinstance(control_id, str) or not HEX_ID.fullmatch(control_id):
            return None
        control = self.controls / control_id
        if not control.is_dir():
            return None
        return _plain_directory(control)

    def _runtime(self, directory, version):
        candidate = directory / PACKAGED_PYTHON
        if candidate.is_file():
            _plain_directory(candidate.parent)
            if not stat.S_ISREG(_plain_path(candidate).st_mode):
                raise InstallError("内置 Python 须为经过发布校验的普通文件。")
            return candidate, version

        retained = self.state.get("pythonRelease", "")
        if retained:
            retained_exe = self._release(retained) / PACKAGED_PYTHON
            if not retained_exe.is_file():
                raise InstallError("保留的内置 Python 不可用。请使用含内置 Python 的完整联调包。")
            return retained_exe, retained

        recorded = self.state["python"]
        if recorded and Path(recorded).is_file():
            return Path(recorded), ""
        raise InstallError("没有可用的 Python。请使用含内置 Python 的完整联调包，或恢复原来的 Python 安装。")

    def _publish_bootstrap(self):
        pointer = self.directory / BOOTSTRAP_PYTHON
        runtime_version = self.state.get("pythonRelease", "")
        try:
            if runtime_version:
                relative = f"releases/{runtime_version}/runtime/python.exe"
                atomic_bytes(pointer, (relative + "\n").encode("ascii"))
            else:
                pointer.unlink(missing_ok=True)
        except OSError:
            print("无法写入日常启动用的 Python 路径。请检查联调目录权限后重新运行更新。")

    def _commit(self, version, control_id, runtime):
        old = self.state["active"]
        if old != version:
            self.state.update(active=version, previous=old)
        python, runtime_version = runtime
        self.state.update(control=control_id, python=str(python), pythonRelease=runtime_version)
        self.state.pop("pending", None)
        self._save()
        self._publish_bootstrap()

    def recover(self):
        pending = self.state.get("pending")
        if not pending:
            return
        if not isinstance(pending, dict):
            raise InstallError("发现无效的待启动状态，请核对联调安装目录。")
        control = self._control(pending.get("control"))
        version = pending.get("version")
        if control is not None and (
                _confirmed_ready(control, self.port) or
                (_port_open(self.port) and _wait_until(lambda: _confirmed_ready(control, self.port), READY_TIMEOUT))):
            directory = self._release(version)
            runtime = self._runtime(directory, version)
            self._commit(version, control.name, runtime)
            print(f"已恢复上次启动完成的联调版本 {version}。")
            return
        if _port_open(self.port):
            raise InstallError(f"端口 {self.port} 正在使用，待启动实例尚未确认。请核对旧工作台和启动日志。")
        self.state.pop("pending", None)
        self._save()

    def stop(self):
        if not _port_open(self.port):
            return False
        control = self._control(self.state.get("control"))
        if control is None or not _confirmed_ready(control, self.port):
            raise InstallError(f"端口 {self.port} 被未由联调管理的程序使用。请确认并正常关闭占用该端口的旧工作台，再重试。")
        request_id = uuid4().hex
        json_write(control / "stop.request.json", {"id": request_id})

        def reply():
            result = try_json(control / "stop.response.json")
            return result if result.get("id") == request_id else None

        result = _wait_until(reply, STOP_REPLY_TIMEOUT)
        if result is None:
            raise InstallError("现有联调工作台未确认停止。已保留原版本，请核查后再更新。")
        if result.get("status") == "busy":
            raise InstallError("工作台仍在执行研究任务或写入产物。原工作台保持运行，等待操作完成后再更新。")
        if result.get("status") != "stopping":
            raise InstallError("现有工作台未接受停止请求，已保留原版本。")
        if not _wait_until(lambda: _status(control, self.port).get("status") == "stopped"
                          and not _port_open(self.port), STOP_EXIT_TIMEOUT):
            raise InstallError("旧工作台尚未确认关闭，已保留原版本。请稍后再重试。")
        return True

    def _launch(self, directory, version, runtime):
        if _port_open(self.port):
            raise InstallError(f"端口 {self.port} 仍在使用，无法安全启动工作台。")
        python, runtime_version = runtime
        control_id = uuid4().hex
        control = self.controls / control_id
        control.mkdir(mode=0o700)
        self.state["pending"] = {"version": version, "control": control_id}
        self._save()
        output = control / "startup.log"
        entry = str(directory / "server.py")
        arguments = [str(python), "-B", "-X", "utf8"]
        if runtime_version:
            # Windows embedded Python ignores the script's directory under its ._pth.
            arguments += ["-c", SERVER_BOOTSTRAP]
        arguments += [entry, "--port", str(self.port), "--data-dir", self.state["dataDir"],
                      "--integration-control", str(control), "--remember-secrets"]
        flags = ({"creationflags": subprocess.CREATE_NO_WINDOW | subprocess.CREATE_NEW_PROCESS_GROUP}
                 if os.name == "nt" else {"start_new_session": True})
        process = None
        try:
            with output.open("ab") as log:
                process = subprocess.Popen(arguments, cwd=directory, stdin=subprocess.DEVNULL,
                                           stdout=log, stderr=subprocess.STDOUT, **flags)

            def started():
                if process.poll() is not None:
                    raise InstallError(f"工作台在启动过程中退出。启动日志位于 {output}。")
                return _confirmed_ready(control, self.port, process.pid)

            if not _wait_until(started, READY_TIMEOUT):
                raise InstallError(f"工作台未在限定时间内就绪。启动日志位于 {output}。")
        except (InstallError, OSError) as error:
            if process is not None and process.poll() is None:
                # Only a child launched by this call is stopped on startup failure.
                process.terminate()
                try:
                    process.wait(timeout=4)
                except subprocess.TimeoutExpired:
                    process.kill()
                    process.wait(timeout=4)
            self.state.pop("pending", None)
            self._save()
            if isinstance(error, InstallError):
                raise
            raise InstallError(f"无法启动联调工作台。启动日志位于 {output}。") from error
        self._commit(version, control_id, runtime)

    def switch(self, version):
        directory = self._release(version)
        old_version = self.state["active"]
        if old_version == version:
            current = self._control(self.state.get("control"))
            if current is not None and _confirmed_ready(current, self.port):
                self._publish_bootstrap()
                return
        runtime = self._runtime(directory, version)
        if _port_open(self.port):
            self.stop()
        try:
            self._launch(directory, version, runtime)
        except InstallError as error:
            if old_version and old_version != version and not _port_open(self.port):
                try:
                    old_directory = self._release(old_version)
                    self._launch(old_directory, old_version, self._runtime(old_directory, old_version))
                except (InstallError, OSError) as rollback:
                    raise InstallError(f"{error}旧版未能重新启动，仍保留原版本指针。{rollback}") from None
                raise InstallError(f"{error}已重新启动旧版 {old_version}，研究数据目录未移除。") from None
            raise

    def remember_install(self):
        try:
            json_write(_preferences_path(), {"installDir": str(self.base)})
        except OSError:
            print("无法保存当前账户的默认安装目录。仍可从安装目录启动联调版。")

    def record_launcher(self, package):
        launcher = package_starter(package)
        helper = package / MANAGER_NAME
        for path in (launcher, helper):
            if not stat.S_ISREG(_plain_path(path).st_mode):
                raise InstallError("发布包缺少更新助手或启动脚本。")
        atomic_bytes(self.directory / MANAGER_NAME, helper.read_bytes())
        contents = launcher.read_bytes()
        atomic_bytes(self.base / STARTER_NAME, contents)
        atomic_bytes(self.base / PORTABLE_STARTER_NAME, contents)
        self.remember_install()

    def dependency_hint(self):
        if Path(sys.executable).resolve() != Path(self.state["python"]).resolve():
            return
        optional = {"paramiko": "实验服务器 SSH", "pypdf": "PDF 文献读取", "matplotlib": "投稿图表 PNG/PDF", "docx": "Word 投稿稿件"}
        missing = [name for module, name in optional.items() if importlib.util.find_spec(module) is None]
        if missing:
            print("以下可选功能需要另行准备对应 Python 依赖。 " + "、".join(missing) + "。见发布说明。")

    def open_browser(self):
        address = f"http://127.0.0.1:{self.port}"
        print(f"工作台地址 {address}")
        print(f"研究数据目录 {self.state['dataDir']}")
        if not self.args.no_open:
            with contextlib.suppress(webbrowser.Error, OSError):
                webbrowser.open(address, new=2)


def main(argv=None):
    parser = argparse.ArgumentParser(description="自动化科研平台联调版安装及更新")
    selection = parser.add_mutually_exclusive_group()
    selection.add_argument("--start", action="store_true", help="启动当前联调版本")
    selection.add_argument("--stop", action="store_true", help="请求安全停止当前联调版本")
    selection.add_argument("--rollback", action="store_true", help="切回上一个可用联调版本")
    parser.add_argument("--install-dir", help="联调版安装根目录")
    parser.add_argument("--data-dir", type=Path, help="首次安装时指定独立的数据目录")
    parser.add_argument("--port", type=int, help=f"首次安装时指定端口，默认 {DEFAULT_PORT}")
    parser.add_argument("--no-open", action="store_true", help="完成后不打开浏览器")
    args = parser.parse_args(argv)
    if sys.version_info < (3, 10):
        parser.error("联调版要求 Python 3.10 或更新版本。")
    if args.port is not None and not 1 <= args.port <= 65535:
        parser.error("端口须为 1 至 65535。")
    package = Path(__file__).resolve().parent
    action = "start" if args.start else "stop" if args.stop else "rollback" if args.rollback else "install"
    try:
        if action == "install":
            if not (package / "release.json").is_file() or not (package / "payload" / "server.py").is_file():
                raise InstallError("缺少 release.json 或 payload/server.py。请先将 ZIP 全部解压，再进入解压后的文件夹运行更新。")
            package_starter(package)
            print(f"检测到联调包版本 {_manifest(package / 'release.json')['version']}。", flush=True)
        base = choose_install(args.install_dir, package, action)
        print(f"联调安装目录 {base}", flush=True)
        if action == "install":
            payload = (package / "payload").resolve()
            if base.is_relative_to(payload):
                raise InstallError("请将联调版安装在发布包 payload 目录外。")
            base.mkdir(parents=True, exist_ok=True)
        elif not (base / ".integration" / "state.json").is_file():
            raise InstallError("目录内没有已安装的联调版本。")
        integration = _plain_directory(base / ".integration", create=action == "install")
        with manager_lock(integration / "manager.lock"):
            installed = Installation(base, args)
            installed.recover()
            if action == "stop":
                print("联调工作台已安全停止。" if installed.stop() else "联调工作台未运行。")
                return 0
            first_install = not installed.state["active"]
            if action == "install":
                print("正在校验并暂存发布文件。", flush=True)
                version = stage_release(package, installed.releases)
                if not installed.state_path.exists():
                    installed._save()
                    installed.remember_install()
            else:
                version = installed.state["previous" if action == "rollback" else "active"]
            installed.switch(version)
            if action == "install":
                installed.record_launcher(package)
                if first_install:
                    installed.dependency_hint()
            print(f"当前联调版本 {installed.state['active']}。")
            installed.open_browser()
            return 0
    except (InstallError, OSError, ValueError) as error:
        print(f"联调操作未完成。{error}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(log_invocation(sys.argv[1:]))
