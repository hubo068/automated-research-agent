"""Remote NVIDIA inventory and same-account GPU reservations."""

import json
import re
from secrets import token_hex
import shlex
from threading import Event
from time import monotonic


GPU_WAITING = -76
_GPU_UUID = re.compile(r"GPU-[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}\Z", re.IGNORECASE)
_CPU_MASK = ("CUDA_VISIBLE_DEVICES", "NVIDIA_VISIBLE_DEVICES", "ROCR_VISIBLE_DEVICES", "HIP_VISIBLE_DEVICES")
_ERRORS = {
    "inventory": "无法读取远程 NVIDIA GPU，请检查 nvidia-smi 和驱动状态。",
    "lock": "无法安全锁定远程 GPU，请检查此 SSH 账号对 GPU 锁目录的权限。",
    "launch": "已选择 GPU，但无法启动远程实验命令。",
    "python": "读取 GPU 需要可运行的远程 Python 3，请检查运行设置。",
}


def normalize_gpu_uuid(value):
    if isinstance(value, str) and _GPU_UUID.fullmatch(value):
        return "GPU-" + value[4:].lower()
    return None


class GpuResourceError(RuntimeError):
    pass


_REMOTE = r'''
import csv
import ctypes
import errno
import fcntl
import json
import os
import re
import stat
import subprocess
import sys
import uuid


prefix, action, mode, requested, allowed = sys.argv[1:6]
allowed = set(json.loads(allowed))
uuid_pattern = re.compile(r"GPU-[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}\Z", re.I)


def emit(kind, **payload):
    payload["kind"] = kind
    print(prefix + json.dumps(payload, ensure_ascii=True, separators=(",", ":")), flush=True)


def as_uuid(value):
    return "GPU-" + value[4:].lower() if uuid_pattern.fullmatch(value) else None


def number(value):
    return int(value) if re.fullmatch(r"[0-9]{1,9}", value) else None


def query(option, fields):
    try:
        result = subprocess.run(
            ["nvidia-smi", option + "=" + fields, "--format=csv,noheader,nounits"],
            stdout=subprocess.PIPE, stderr=subprocess.PIPE, encoding="utf-8", errors="replace",
            timeout=5, check=False,
        )
    except FileNotFoundError:
        return None, []
    if "no devices were found" in (result.stderr + result.stdout).lower():
        return False, []
    if result.returncode:
        return None, []
    return True, ([value.strip() for value in row] for row in csv.reader(result.stdout.splitlines()))


def cuda_ordinals():
    try:
        lib = ctypes.CDLL("libcuda.so.1")
        get_uuid = getattr(lib, "cuDeviceGetUuid_v2", None) or getattr(lib, "cuDeviceGetUuid")
        count = ctypes.c_int()
        if lib.cuInit(0) or lib.cuDeviceGetCount(ctypes.byref(count)) or not 0 <= count.value <= 128:
            return None
        uuids = set()
        for ordinal in range(count.value):
            device = ctypes.c_int()
            identifier = (ctypes.c_ubyte * 16)()
            if lib.cuDeviceGet(ctypes.byref(device), ordinal) or get_uuid(ctypes.byref(identifier), device):
                return None
            uuids.add("GPU-" + str(uuid.UUID(bytes=bytes(identifier))))
        return uuids
    except (OSError, AttributeError, ValueError):
        return None


def visible_cards(cards):
    inherited = os.environ.get("CUDA_VISIBLE_DEVICES")
    if inherited is None:
        return {row["uuid"] for row in cards}
    tokens = inherited.split(",")
    if any(re.fullmatch(r"[0-9]{1,4}", token.strip()) for token in tokens):
        resolved = cuda_ordinals()
        if resolved is not None:
            return resolved
    # nvidia-smi's ordering may differ from CUDA's. A lone device is unambiguous.
    indexes = {0: cards[0]["uuid"]} if len(cards) == 1 else {}
    visible = set()
    for token in tokens:
        token = token.strip().lower()
        if re.fullmatch(r"[0-9]{1,4}", token):
            matches = [indexes[int(token)]] if int(token) in indexes else []
        elif re.fullmatch(r"gpu-[0-9a-f-]+", token):
            matches = [row["uuid"] for row in cards if row["uuid"].lower().startswith(token)]
        else:
            break
        if len(matches) != 1:
            break
        visible.add(matches[0])
    return visible


def inventory():
    fields = "index,uuid,name,memory.total,memory.free"
    state, rows = query("--query-gpu", fields + ",utilization.gpu")
    if state is None:
        state, rows = query("--query-gpu", fields)
    if state is None:
        raise RuntimeError("inventory")
    cards = {}
    for row in rows:
        if len(row) not in (5, 6):
            continue
        index, device, name, total, free = row[:5]
        device, index, total, free = as_uuid(device), number(index), number(total), number(free)
        if device is None or index is None or len(cards) >= 128:
            continue
        utilization = number(row[5]) if len(row) == 6 else None
        name = "".join(char for char in name if char.isprintable()).strip()[:150]
        cards[device] = {
            "uuid": device, "index": index, "name": name,
            "memoryTotalMiB": total, "memoryFreeMiB": free,
            "utilization": utilization if utilization is None or utilization <= 100 else None,
            "processes": None,
        }
    if not cards:
        return []
    process_state, processes = query("--query-compute-apps", "gpu_uuid,pid")
    if process_state:
        counts = {}
        complete = True
        for row in processes:
            if not row or all(not value for value in row) or row[0].lower().startswith("no running processes"):
                continue
            device = as_uuid(row[0])
            if len(row) != 2 or device not in cards or number(row[1]) is None:
                complete = False
                continue
            counts[device] = counts.get(device, 0) + 1
        for device, row in cards.items():
            row["processes"] = counts.get(device, 0 if complete else None)
    visible = visible_cards(list(cards.values()))
    for device, row in cards.items():
        total, free = row["memoryTotalMiB"], row["memoryFreeMiB"]
        utilization, processes = row["utilization"], row["processes"]
        row["visible"] = device in visible
        row["available"] = False
        if row["visible"] and total and free is not None and 0 <= free <= total:
            if processes == 0:
                row["available"] = free >= max(256, total * 9 // 10) and (utilization is None or utilization <= 5)
            elif processes is None:
                row["available"] = total - free <= max(256, total // 100) and utilization is not None and utilization <= 5
    return sorted(cards.values(), key=lambda row: row["index"])


def lock_gpu(device):
    uid = os.geteuid()
    directory = "/tmp/research-workstation-gpu-" + str(uid)
    try:
        os.mkdir(directory, 0o700)
    except FileExistsError:
        pass
    folder = os.open(directory, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        status = os.fstat(folder)
        if status.st_uid != uid or stat.S_IMODE(status.st_mode) != 0o700:
            raise OSError("unsafe GPU lock directory")
        fd = os.open(device + ".lock", os.O_CREAT | os.O_RDWR | os.O_NOFOLLOW, 0o600, dir_fd=folder)
        try:
            status = os.fstat(fd)
            if (status.st_uid != uid or not stat.S_ISREG(status.st_mode) or status.st_nlink != 1
                    or stat.S_IMODE(status.st_mode) != 0o600):
                raise OSError("unsafe GPU lock file")
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
            return fd
        except OSError as error:
            os.close(fd)
            if error.errno in (errno.EAGAIN, errno.EWOULDBLOCK):
                return None
            raise
    finally:
        os.close(folder)


def main():
    if action != "inventory" and (not allowed or mode == "specific" and requested not in allowed):
        emit("wait")
        return 75
    try:
        cards = inventory()
    except (RuntimeError, OSError, subprocess.TimeoutExpired, csv.Error):
        emit("error", code="inventory")
        return 78
    try:
        if action == "inventory":
            for row in cards:
                if row["available"]:
                    fd = lock_gpu(row["uuid"])
                    row["available"] = fd is not None
                    if fd is not None:
                        os.close(fd)
                emit("card", gpu=row)
            emit("ready")
            return 0
        for row in sorted(cards, key=lambda row: (-(row["memoryFreeMiB"] or 0), row["index"])):
            device = row["uuid"]
            if not row["available"] or device not in allowed or (mode == "specific" and device != requested):
                continue
            fd = lock_gpu(device)
            if fd is None:
                continue
            if action == "check":
                os.close(fd)
                emit("ready")
                return 0
            os.set_inheritable(fd, True)
            os.environ["RESEARCH_GPU_LOCK_FD"] = str(fd)
            os.environ["CUDA_VISIBLE_DEVICES"] = device
            emit("allocation", gpu=row)
            try:
                os.execvp(sys.argv[6], sys.argv[6:])
            except OSError:
                emit("error", code="launch")
                return 78
        emit("wait")
        return 75
    except OSError:
        emit("error", code="lock")
        return 78


sys.exit(main())
'''


_PYTHON = r'''
python_path=$1
shift
if [ -n "$python_path" ]; then
    exec "$python_path" -B -u -c "$@"
fi
if command -v python3 >/dev/null 2>&1; then
    exec python3 -B -u -c "$@"
fi
for base in "${CONDA_PREFIX:-}" "$HOME/miniconda3" "$HOME/anaconda3" "$HOME/miniforge3" /opt/conda; do
    if [ -n "$base" ] && [ -x "$base/bin/python" ]; then
        exec "$base/bin/python" -B -u -c "$@"
    fi
done
printf '%s%s\n' "$2" '{"kind":"error","code":"python"}'
exit 78
'''
_ACCOUNT_SHELL = r'''
shell=${SHELL:-/bin/sh}
if [ ! -x "$shell" ]; then shell=/bin/sh; fi
exec "$shell" -c "$1"
'''


class GpuCommand:
    def __init__(self, settings, command, emit, *, interpreter=None, check=False, inventory=False,
                 login_shell=False):
        self.emit = emit
        self.marker = "RESEARCH_GPU_" + token_hex(12) + " "
        self.action = "inventory" if inventory else "check" if check else "run"
        self.packets = []
        request = settings.get("gpuRequest")
        if request is None and not inventory:
            self.script = command
            self.marker = ""
            return
        mode = request.get("mode") if isinstance(request, dict) and not inventory else None
        if not inventory and mode not in ("cpu", "auto", "specific"):
            raise ValueError("实验设备须为自动选卡、指定 GPU 或仅 CPU。")
        requested = normalize_gpu_uuid(request.get("uuid")) if mode == "specific" else None
        if mode == "specific" and requested is None:
            raise ValueError("指定 GPU 缺少有效的 NVIDIA UUID。")
        target = ["sh", "-c", _ACCOUNT_SHELL, "research-shell", command] if login_shell else ["sh", "-c", command]
        if mode == "cpu":
            if check:
                self.script = shlex.join(["printf", "%s\n", self.marker + '{"kind":"ready"}'])
            else:
                notice = shlex.join(["printf", "%s\n", self.marker + '{"kind":"allocation","gpu":null}'])
                masks = " ".join(name + "=''" for name in _CPU_MASK)
                self.script = f"unset RESEARCH_GPU_LOCK_FD; export {masks}; {notice}; exec " + shlex.join(target)
            return
        allowed = settings.get("allowedGpuUuids")
        allowed = sorted({uuid for item in allowed if (uuid := normalize_gpu_uuid(item))}) if isinstance(allowed, list) else []
        python_path = interpreter or settings.get("remotePython") or ""
        if python_path and (not isinstance(python_path, str) or not python_path.startswith("/")
                            or any(ord(char) < 32 or ord(char) == 127 for char in python_path)):
            raise ValueError("远程 Python 路径必须是解释器的 Linux 绝对路径。")
        args = ["sh", "-c", _PYTHON, "research-gpu", python_path, _REMOTE, self.marker,
                self.action, mode or "", requested or "", json.dumps(allowed)]
        if command:
            args.extend(target)
        self.script = shlex.join(args)

    def receive(self, event):
        message = event.get("message", "")
        if not self.marker or event.get("kind") != "log" or not message.startswith(self.marker):
            self.emit(event)
            return
        try:
            packet = json.loads(message.removeprefix(self.marker))
        except (ValueError, RecursionError):
            return
        if not isinstance(packet, dict):
            return
        self.packets.append(packet)
        if packet.get("kind") == "allocation":
            self.emit({"kind": "gpu_allocation", "gpu": packet.get("gpu")})

    def result(self, code):
        if not self.marker or code < 0:
            return code
        kinds = {packet.get("kind") for packet in self.packets}
        if code == 75 and "wait" in kinds:
            return GPU_WAITING
        if "error" in kinds:
            error = next(packet.get("code") for packet in self.packets if packet.get("kind") == "error")
            raise GpuResourceError(_ERRORS.get(error, "远程 GPU 管理未完成。"))
        expected = "allocation" if self.action == "run" else "ready"
        if expected not in kinds:
            raise GpuResourceError("远程 GPU 管理未返回设备状态，请检查远程 Python 和 SSH 权限。")
        return code


def list_remote_gpus(settings, stop=None, *, timeout=24):
    from runner import STOPPED, _ssh_operation, _stream_ssh

    def operation(client, emit, abort, until):
        inventory = GpuCommand(settings, None, lambda event: None, inventory=True)
        code = inventory.result(_stream_ssh(client, inventory.script, inventory.receive, abort, until))
        if code == STOPPED:
            return STOPPED
        if code != 0:
            raise RuntimeError("无法读取远程 NVIDIA GPU。")
        return [packet["gpu"] for packet in inventory.packets if packet.get("kind") == "card"]

    result = _ssh_operation(settings, lambda event: None, stop or Event(), monotonic() + timeout,
                            operation, "读取远程 GPU", runs_process=False)
    return [] if result == STOPPED else result
