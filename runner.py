"""Run approved foreground experiments and read their UTF-8 output.

A command can emit a line such as:
    METRIC {"name":"mAP","value":0.85,"step":5,"progress":50}
Plain JSON with those fields, or a progress-only JSON object, also works.
"""

import json
import math
import os
import queue
import re
import shlex
import signal
import subprocess
import threading
import time
from pathlib import Path

from gpu_resources import GpuCommand


PROJECT_ROOT = Path(__file__).resolve().parent
STOPPED = -15
CHUNK_SIZE = 8192


def _log(emit, message, level="info"):
    emit({"kind": "log", "level": level, "message": message})


def _number(value):
    if type(value) not in (float, int):
        return None
    try:
        return float(value) if math.isfinite(value) else None
    except OverflowError:
        return None


def _read_event(line, emit):
    payload = line.removeprefix("METRIC ").strip()
    if not payload.startswith("{"):
        return False
    try:
        event = json.loads(payload)
    except (ValueError, RecursionError):
        return False

    emitted = False
    name = event.get("name", event.get("metric"))
    value = _number(event.get("value"))
    if isinstance(name, str) and name.strip() and value is not None:
        metric = {"kind": "metric", "name": name.strip()[:80], "value": value}
        step = _number(event.get("step"))
        if step is not None:
            metric["step"] = step
        emit(metric)
        emitted = True
    progress = _number(event.get("progress"))
    if progress is not None and 0 <= progress <= 100:
        emit({"kind": "progress", "value": progress})
        emitted = True
    return emitted


class _OutputLines:
    def __init__(self, emit, level):
        self.emit = emit
        self.level = level
        self.pending = b""

    def push(self, chunk):
        *lines, self.pending = re.split(rb"[\r\n]", self.pending + chunk)
        for line in lines:
            self._line(line)
        if len(self.pending) > CHUNK_SIZE * 2:
            self._line(self.pending, allow_event=False)
            self.pending = b""

    def flush(self):
        self._line(self.pending)
        self.pending = b""

    def _line(self, raw, allow_event=True):
        line = raw.decode("utf-8", errors="replace").rstrip("\r")
        if line and (not allow_event or not _read_event(line, self.emit)):
            _log(self.emit, line, self.level)


def _local_command(command):
    if os.name == "nt":
        return command
    try:
        return shlex.split(command)
    except ValueError as exc:
        raise RuntimeError(f"命令引号不完整：{exc}") from exc


def _terminate_local(process, emit):
    if os.name == "nt":
        taskkill = Path(os.environ.get("SystemRoot", r"C:\Windows")) / "System32" / "taskkill.exe"
        if process.poll() is None:
            try:
                result = subprocess.run(
                    [str(taskkill), "/PID", str(process.pid), "/T", "/F"],
                    stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=3,
                    creationflags=subprocess.CREATE_NO_WINDOW,
                )
            except (OSError, subprocess.TimeoutExpired):
                result = None
            if (result is None or result.returncode) and process.poll() is None:
                process.kill()
                _log(emit, "主进程已停止，子进程状态需要在 Windows 上核实。", "warning")
    else:
        try:
            os.killpg(process.pid, signal.SIGTERM)
        except ProcessLookupError:
            return
        time.sleep(0.2)
        try:
            os.killpg(process.pid, signal.SIGKILL)
        except ProcessLookupError:
            pass
    try:
        process.wait(timeout=2)
    except subprocess.TimeoutExpired:
        _log(emit, "停止请求已发出，进程退出尚未确认。", "warning")


def _read_pipe(pipe, label, chunks, finished):
    def send(data):
        while not finished.is_set():
            try:
                chunks.put((label, data), timeout=0.1)
                return
            except queue.Full:
                continue

    with pipe:
        try:
            while not finished.is_set():
                data = pipe.read1(CHUNK_SIZE)
                if not data:
                    break
                send(data)
        finally:
            send(None)


def _run_local(settings, command, emit, stop, deadline, *, reviewed_argv=None):
    directory = Path(settings.get("codeDir") or PROJECT_ROOT).expanduser().resolve()
    if not directory.is_dir():
        raise RuntimeError("本地代码目录不存在或无法访问。")
    environment = os.environ.copy() if reviewed_argv is None else {
        key: value for key, value in os.environ.items()
        if key.upper() in {"SYSTEMROOT", "WINDIR", "TEMP", "TMP", "PATH", "LANG", "LC_ALL"}
    }
    environment.pop("RESEARCH_HF_TOKEN", None)
    environment["PYTHONIOENCODING"] = "utf-8"
    environment["PYTHONUNBUFFERED"] = "1"
    environment.update(_run_environment(settings))
    _log(emit, f"启动本地实验，工作目录 {directory}")
    options = {"creationflags": subprocess.CREATE_NO_WINDOW} if os.name == "nt" else {"start_new_session": True}
    process = subprocess.Popen(
        _local_command(command) if reviewed_argv is None else reviewed_argv,
        cwd=directory, env=environment, stdin=subprocess.DEVNULL,
        stdout=subprocess.PIPE, stderr=subprocess.PIPE, **options,
    )
    chunks = queue.Queue(maxsize=256)
    finished = threading.Event()
    streams = {"stdout": _OutputLines(emit, "info"), "stderr": _OutputLines(emit, "warning")}
    try:
        for label, pipe in (("stdout", process.stdout), ("stderr", process.stderr)):
            threading.Thread(target=_read_pipe, args=(pipe, label, chunks, finished), daemon=True).start()
        while streams or process.poll() is None:
            if stop.is_set():
                _terminate_local(process, emit)
                return STOPPED
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                _terminate_local(process, emit)
                raise TimeoutError("本地实验已达到本轮时间上限。")
            try:
                stream, data = chunks.get(timeout=min(0.1, remaining))
            except queue.Empty:
                continue
            if data is None:
                streams.pop(stream).flush()
            else:
                streams[stream].push(data)
        return process.returncode
    finally:
        finished.set()
        if process.poll() is None:
            _terminate_local(process, emit)


def run_reviewed_local_argv(settings, argv, emit, stop, deadline):
    """Share local logging, deadline handling and cancellation for a reviewed argv."""
    return _run_local(settings, "", emit, stop, deadline, reviewed_argv=argv)


def _run_environment(settings):
    return {
        "RESEARCH_TASK_ID": str(settings.get("taskId", "")),
        "RESEARCH_ATTEMPT": str(settings.get("attempt", "1")),
        "RESEARCH_VARIANT": str(settings.get("variant", "primary")),
    }


def _configure_known_hosts(client):
    if os.name == "nt":
        system = Path(os.environ.get("ProgramData", r"C:\ProgramData")) / "ssh" / "ssh_known_hosts"
    else:
        system = Path("/etc/ssh/ssh_known_hosts")
    client.load_system_host_keys()
    if system.is_file():
        client.load_system_host_keys(str(system))


def _connect_ssh(settings, deadline, client):
    from paramiko import AuthenticationException, BadHostKeyException, SSHException

    host = str(settings.get("remoteHost") or "").strip()
    user = str(settings.get("remoteUser") or "").strip()
    port = int(settings.get("remotePort") or 22)
    password = settings.get("remotePassword") or None
    if not host or not user or not 1 <= port <= 65535:
        raise RuntimeError("SSH 连接需要有效的服务器地址、端口和用户名。")
    _configure_known_hosts(client)
    timeout = max(0.1, min(12, deadline - time.monotonic()))
    try:
        client.connect(
            host, port=port, username=user, password=password,
            timeout=timeout, banner_timeout=timeout, auth_timeout=timeout, channel_timeout=timeout,
            allow_agent=password is None, look_for_keys=password is None,
        )
    except AuthenticationException as exc:
        raise RuntimeError("SSH 认证失败，请核对用户名和密码或 SSH 密钥。") from exc
    except BadHostKeyException as exc:
        raise RuntimeError("SSH 主机密钥验证失败，请核对主机指纹并更新本机 known_hosts。") from exc
    except SSHException as exc:
        if "known_hosts" in str(exc):
            raise RuntimeError("SSH 主机密钥验证失败，请核对主机指纹并更新本机 known_hosts。") from exc
        raise
    return host, port


def _ssh_session(settings, command, emit, abort, deadline, client):
    directory = str(settings.get("codeDir") or "").strip()
    if not directory:
        raise RuntimeError("SSH 实验需要远程代码目录。")

    # SSH exec uses the server's Unix shell. The user supplies the command;
    # the directory is passed as a quoted argument to cd.
    if directory == "~":
        directory_arg = '"$HOME"'
    elif directory.startswith("~/"):
        directory_arg = '"$HOME"/' + shlex.quote(directory[2:])
    else:
        directory_arg = shlex.quote(directory)
    run_env = " ".join(f"{name}={shlex.quote(value)}" for name, value in _run_environment(settings).items())
    remote = f"cd -- {directory_arg} && export PYTHONUNBUFFERED=1 PYTHONIOENCODING=utf-8 {run_env} && {command}"
    job = GpuCommand(settings, remote, emit, login_shell=True)
    return job.result(_stream_ssh(client, job.script, job.receive, abort, deadline))


def _stream_ssh(client, command, emit, abort, deadline):
    if abort.is_set():
        return STOPPED
    remaining = deadline - time.monotonic()
    if remaining <= 0:
        raise TimeoutError("SSH 操作已达到时间上限。")
    transport = client.get_transport()
    if transport is None or not transport.is_active():
        raise RuntimeError("SSH 连接已断开。")
    with transport.open_session(timeout=min(12, remaining)) as channel:
        channel.exec_command(command)
        channel.shutdown_write()
        stdout = _OutputLines(emit, "info")
        stderr = _OutputLines(emit, "warning")
        while not abort.is_set():
            received = False
            if channel.recv_ready():
                stdout.push(channel.recv(CHUNK_SIZE))
                received = True
            if channel.recv_stderr_ready():
                stderr.push(channel.recv_stderr(CHUNK_SIZE))
                received = True
            if channel.exit_status_ready() and not channel.recv_ready() and not channel.recv_stderr_ready():
                stdout.flush()
                stderr.flush()
                return channel.recv_exit_status()
            if not received:
                abort.wait(0.05)
    return STOPPED


def _run_ssh(settings, command, emit, stop, deadline):
    def operation(client, send, abort, until):
        return _ssh_session(settings, command, send, abort, until, client)

    return _ssh_operation(settings, emit, stop, deadline, operation, "SSH 实验")


def _ssh_operation(settings, emit, stop, deadline, operation, label, *, runs_process=True):
    if stop.is_set():
        return STOPPED
    if time.monotonic() >= deadline:
        raise TimeoutError(f"{label}已达到时间上限。")
    try:
        import paramiko
    except ImportError as exc:
        raise RuntimeError("SSH 模式需先安装依赖：python -m pip install -r requirements-ssh.txt") from exc

    client = paramiko.SSHClient()
    client.set_missing_host_key_policy(paramiko.RejectPolicy())
    abort = threading.Event()
    messages = queue.Queue(maxsize=257)

    def send(kind, value):
        while not abort.is_set():
            try:
                messages.put((kind, value), timeout=0.1)
                return
            except queue.Full:
                continue

    def worker():
        try:
            host, port = _connect_ssh(settings, deadline, client)
            if abort.is_set():
                return

            def forward(event):
                send("event", event)

            _log(forward, f"SSH 已连接 {host}:{port}。")
            result = operation(client, forward, abort, deadline)
        except Exception as exc:
            send("error", exc)
        else:
            send("result", result)
        finally:
            client.close()

    threading.Thread(target=worker, daemon=True).start()
    try:
        while not stop.is_set():
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                break
            try:
                kind, value = messages.get(timeout=min(0.1, remaining))
            except queue.Empty:
                continue
            if stop.is_set() or time.monotonic() >= deadline:
                break
            if kind == "error":
                raise value
            if kind == "result":
                return value
            emit(value)

        note = "正在关闭 SSH 会话。"
        if runs_process:
            note += "如训练已启动，请在服务器端核实退出状态。"
        _log(emit, note, "warning")
        if stop.is_set():
            return STOPPED
        raise TimeoutError(f"{label}已达到时间上限。")
    finally:
        abort.set()
        threading.Thread(target=client.close, daemon=True).start()


def _demo_track(name, direction, raw_target, improved):
    lower_is_better = direction in {"min", "lower", "decrease", "minimize"}
    try:
        target = _number(float(raw_target))
    except (TypeError, ValueError, OverflowError):
        target = None
    if target is None:
        target = 0.2 if lower_is_better else 0.85
    distance = max(abs(target) * 0.025, 0.001)
    orientation = -1 if lower_is_better else 1
    end = target + orientation * distance * (1 if improved else -1)
    return name, end, orientation * distance


def _run_demo(settings, emit, stop, deadline, variant):
    improved = variant not in {"primary", "baseline"}
    specs = settings.get("taskMetricSpecs") or [{
        "name": str(settings.get("taskMetric") or "score"),
        "direction": str(settings.get("taskMetricDirection", settings.get("metricDirection", "max"))).lower(),
        "target": settings.get("taskTarget", settings.get("target")),
    }]
    tracks = [_demo_track(row["name"], row["direction"], row.get("target"), improved) for row in specs]
    labels = (
        "就绪，加载演示配置",
        "生成初始曲线",
        "对齐演示基线",
        "记录中期指标",
        "计算验证指标",
        "生成本轮演示结果",
    )
    _log(emit, "演示模式：使用模拟数据，曲线仅用于展示工作流。")
    for index, label in enumerate(labels, start=1):
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            raise TimeoutError("演示实验已达到本轮时间上限。")
        if stop.wait(min(1.1, remaining)):
            return STOPPED
        if time.monotonic() >= deadline:
            raise TimeoutError("演示实验已达到本轮时间上限。")
        fraction = index / len(labels)
        emit({"kind": "progress", "value": round(fraction * 100)})
        display = []
        for name, end, difference in tracks:
            value = end - difference * 5 * (1 - fraction) ** 1.7
            emit({"kind": "metric", "name": name, "value": float(f"{value:.7g}"), "step": index})
            display.append(f"{name} {value:.5g}")
        _log(emit, f"[模拟 {index}/{len(labels)}] {label} · " + "，".join(display[:6]))
    return 0


def run_experiment(mode, settings, command, emit, stop, budget_seconds, variant="primary"):
    """Return the experiment exit code, or STOPPED when stopped by the user."""
    deadline = time.monotonic() + budget_seconds
    if stop.is_set():
        return STOPPED
    if mode == "demo":
        return _run_demo(settings, emit, stop, deadline, variant)
    command = str(command or "").strip()
    if not command:
        raise RuntimeError("请为真实实验提供显式的启动命令。")
    settings = dict(settings, variant=variant)
    if mode == "local":
        return _run_local(settings, command, emit, stop, deadline)
    if mode == "ssh":
        return _run_ssh(settings, command, emit, stop, deadline)
    raise RuntimeError("无法识别实验模式。")
