"""Deploy an approved generated experiment into a new SSH run directory."""

from __future__ import annotations

import ast
import errno
import hashlib
import json
import math
import posixpath
import os
import re
import shlex
import stat
import time
from datetime import datetime, timezone
from pathlib import Path, PurePosixPath
from uuid import uuid4

from asset_reuse import AssetReuseError, prepare_experiment_inputs
from dataset_inspection import inspect_prepared_datasets
from dataset_transfer import stage_dataset_relay, validate_public_dataset_url
from experiment_plan import STAGES, execution_commands, preflight_execution_plan, validate_execution_plan
from experiment_workflow import WORKFLOW_LAUNCHER
from gpu_resources import GpuCommand, GpuResourceError
from media_annotations import extract_media_requirements
from media_validation import MEDIA_PROBE_CUTOFF, MEDIA_PROBE_RESULT, media_probe_command, media_probe_source
from asset_catalog import publish_asset
import model_hub
from model_assets import bind_models, bind_arguments, model_files, public_model, repo_id
from model_hub import ModelFailure
from model_transfer import partial, retry, stage_model_file
from model_check import check_remote
from model_reuse import model_search_targets, reuse_model_files, _matches_model
from asset_reuse import prepare_shared_asset_root
from remote_assets import scan_remote_assets
from remote_conda import CONDA_PROBE
import remote_project_cleanup
import experiment_dependencies as dependencies
import research_steps
from resource_cache import stage_resolved_resources
from resource_discovery import RESOURCE_LIMIT, RESOURCE_PHASE, media_annotation_contracts, published_media_time_policy
from resource_requirements import RESOURCE_BLOCKER_LIMIT, parse_resource_blocker
from runner import STOPPED, _log, _run_environment, _ssh_operation, _stream_ssh


PATH_PART = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,63}\Z")
FILE_TYPES = {".py", ".json", ".yaml", ".yml", ".txt", ".md"}
PACKAGE = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,79}(?:==[0-9][A-Za-z0-9_.+!-]{0,63})?\Z")
BAD_CONTROL = re.compile(r"[\x00-\x1f\x7f]")
PROBE_PREFIX = "RESEARCH_GUIDED_PROBE "
RUN_MARKER = "RESEARCH_GUIDED_RUN_BEGIN"
DATASET_PREPARATION_PHASE = "数据与模型准备"
DATASET_INSPECTION_PHASE = "核验并分析数据集"
ASSET_PREPARATION_PHASE = "准备数据集与模型"


class GuidedRunError(RuntimeError):
    """A user-facing guided deployment failure with no raw transport output."""


class DatasetPreparationError(GuidedRunError):
    """The configured data could not be prepared before the experiment started."""


class ExecutionPlanError(GuidedRunError):
    """The experiment runner rejected the configured plan or its prerequisites."""


def validate_design(design) -> dict:
    if not isinstance(design, dict):
        raise ValueError("实验设计须为对象。")
    summary = design.get("summary", "")
    if not isinstance(summary, str) or len(summary) > 12000:
        raise ValueError("实验设计摘要格式或长度不正确。")

    files = design.get("files")
    if not isinstance(files, list) or not 1 <= len(files) <= 32:
        raise ValueError("实验代码需要 1 至 32 个文件。")
    seen = set()
    results = []
    total = 0
    entry = False
    for item in files:
        if not isinstance(item, dict):
            raise ValueError("实验源文件格式不正确。")
        path, content = item.get("path"), item.get("content")
        if not isinstance(path, str) or len(path) > 240 or not all(PATH_PART.fullmatch(part) for part in path.split("/")):
            raise ValueError("实验源文件必须使用相对于运行目录的普通文件名。")
        suffix = PurePosixPath(path).suffix.lower()
        if suffix not in FILE_TYPES:
            raise ValueError("实验代码仅接受 .py、.json、.yaml、.yml、.txt、.md 文件。")
        key = path.casefold()
        if key in seen:
            raise ValueError("实验设计含重复文件路径。")
        seen.add(key)
        if not isinstance(content, str) or "\0" in content:
            raise ValueError("实验代码文件内容须为文本。")
        try:
            size = len(content.encode("utf-8"))
        except UnicodeError as exc:
            raise ValueError("实验代码文件含无效 UTF-8 字符。") from exc
        total += size
        if size > 256_000 or total > 800_000:
            raise ValueError("实验代码文件超出自动部署支持的大小。")

        if suffix == ".py":
            try:
                tree = ast.parse(content, filename=path)
                compile(tree, path, "exec")
            except (SyntaxError, ValueError, RecursionError) as exc:
                line = getattr(exc, "lineno", None)
                location = f"第 {line} 行" if line else "源代码"
                raise ValueError(f"Python 源文件 {path} 的{location}语法有误。") from exc
            if path == "experiment.py":
                entry = True
                literals = {node.value for node in ast.walk(tree)
                            if isinstance(node, ast.Constant) and isinstance(node.value, str)}
                if not {"--data-dir", "--output-dir"}.issubset(literals):
                    raise ValueError("experiment.py 必须接受 --data-dir 和 --output-dir 参数。")
        results.append({"path": path, "content": content})

    if any(str(parent) in seen for path in seen for parent in PurePosixPath(path).parents):
        raise ValueError("实验代码不能将同一路径同时用作文件和目录。")
    if not entry:
        raise ValueError("实验设计必须包含根目录下的 experiment.py。")

    requirements = design.get("requirements")
    if requirements is None:
        requirements = []
    if not isinstance(requirements, list) or len(requirements) > 32:
        raise ValueError("依赖格式须为最多 32 条 PyPI 包名或固定版本。")
    normalized = {}
    for item in requirements:
        if not isinstance(item, str) or not PACKAGE.fullmatch(item.strip()):
            raise ValueError("依赖只接受包名或 包名==版本，不能填写 URL、路径或安装选项。")
        item = item.strip()
        pkg = re.sub(r"[-_.]+", "-", item.split("==", 1)[0]).lower()
        if pkg in normalized and normalized[pkg] != item:
            raise ValueError("实验设计含同一 PyPI 包的不同依赖条目。")
        normalized[pkg] = item
    return {"summary": summary.strip(), "files": results, "requirements": list(normalized.values())}


def _validate_dataset_source(source):
    if not isinstance(source, str) or len(source) > 1600 or BAD_CONTROL.search(source):
        raise ValueError("数据来源须为远程 Linux 绝对路径或直接 HTTPS 下载地址。")
    source = source.strip()
    if (source.startswith("/") and not source.startswith("//")
            and source.rstrip("/") and ".." not in PurePosixPath(source).parts and "\\" not in source):
        return source
    validate_public_dataset_url(source)
    return source


def validate_datasets(rows, *, limit=16) -> list:
    if rows is None:
        return []
    if not isinstance(rows, list) or len(rows) > limit:
        raise ValueError(f"数据来源须为最多 {limit} 条记录。")
    normalized = []
    seen = {}
    for item in rows:
        if not isinstance(item, dict):
            raise ValueError("数据来源记录格式不正确。")
        name = item.get("name")
        if not isinstance(name, str) or not PATH_PART.fullmatch(name.strip()):
            raise ValueError("数据别名限 1 至 64 个英文字母、数字、点、短横线或下划线，须以字母或数字开头。")
        name = name.strip()
        if name.casefold() in seen:
            raise ValueError(f"数据别名不能重复。请区分「{seen[name.casefold()]}」和「{name}」，仅大小写不同也会冲突。")
        seen[name.casefold()] = name
        normalized.append({"name": name, "source": _validate_dataset_source(item.get("source"))})
    return normalized


def execution_resource_inputs(prepared, bindings):
    """Project many requirement bindings onto the single remote data directory."""
    seen = {row["name"].casefold(): (row["name"], row["source"], "已选数据") for row in prepared}
    resources, stages = [], {}
    for binding in bindings:
        [item] = validate_datasets([{"name": binding["id"], "source": binding["path"]}])
        name, path = item["name"], item["source"]
        kind = {"model": "模型", "video": "视频", "data": "数据集"}.get(binding.get("kind"), "自动资源")
        key = name.casefold()
        stage = binding.get("stage")
        if key in seen:
            old_name, old_path, old_kind = seen[key]
            # Linux aliases are literal filenames. Never rename one behind generated code's back.
            same_path = (path.startswith("/") and old_path.startswith("/")
                         and posixpath.normpath(path) == posixpath.normpath(old_path))
            if name != old_name or not same_path:
                cause = "仅大小写不同" if name != old_name else "指向不同路径"
                raise DatasetPreparationError(
                    f"数据别名不能重复。{old_kind}「{old_name}」与{kind}「{name}」{cause}。"
                    "请在数据与模型准备中核对来源。同一资产请统一别名和路径，不同资产请使用不同别名。")
            # Direct inputs and unscoped resources are available from the first step.
            if name in stages:
                if stage not in STAGES:
                    del stages[name]
                elif STAGES.index(stage) < STAGES.index(stages[name]):
                    stages[name] = stage
            continue
        seen[key] = name, path, kind
        resources.append(item)
        if stage in STAGES:
            stages[name] = stage
    return resources, stages


_PROBE = CONDA_PROBE + r'''
import csv
import importlib.util
import json
import os
import platform
import shutil
import subprocess
import sys

if sys.version_info < (3, 8):
    raise SystemExit(1)


def disk_space(code_dir, asset_root):
    code_dir = os.path.realpath(os.path.expanduser(code_dir))
    assets = asset_root or os.path.join(code_dir, "assets")
    rows = []
    for kind, configured in (("code", code_dir), ("assets", assets)):
        try:
            path = os.path.realpath(os.path.expanduser(configured))
            if not os.path.isdir(path):
                continue
            usage = shutil.disk_usage(path)
        except OSError:
            continue
        rows.append({"kind": kind, "path": path, "freeBytes": usage.free, "totalBytes": usage.total})
    return rows


def emit_info(info):
    payload = json.dumps(info, ensure_ascii=True)
    while len(payload) > 14_000:
        if info.get("gpus"):
            info["gpus"].pop()
        elif info.get("condaEnvironments"):
            info["condaEnvironments"].pop()
            info["condaInventoryPartial"] = True
        elif info.get("diskSpace"):
            info["diskSpace"].pop()
        else:
            break
        payload = json.dumps(info, ensure_ascii=True)
    print("RESEARCH_GUIDED_PROBE " + payload, flush=True)


code_dir, asset_root, mode = sys.argv[2:5]
info = {
    "pythonVersion": platform.python_version(),
    "pythonExecutable": os.path.abspath(sys.argv[1]),
}
if mode == "conda":
    info.update(collect_conda_environments(code_dir))
    emit_info(info)
    raise SystemExit(0)
info["diskSpace"] = disk_space(code_dir, asset_root)
if mode == "disk":
    emit_info(info)
    raise SystemExit(0)

prefix = sys.prefix
if os.path.isdir(os.path.join(prefix, "conda-meta")):
    environment = "conda"
elif prefix != sys.base_prefix or hasattr(sys, "real_prefix"):
    environment = "venv"
else:
    environment = "system"

info.update({
    "pythonPrefix": prefix,
    "pythonEnvironment": environment,
    "pipAvailable": importlib.util.find_spec("pip") is not None,
    "cpuCount": os.cpu_count(),
    "cpuModel": platform.processor(),
    "memoryGiB": None,
    "platform": platform.platform(),
    "gpus": [],
})
try:
    with open("/proc/cpuinfo") as proc:
        info["cpuModel"] = next((line.split(":", 1)[1].strip() for line in proc
                                 if line.split(":", 1)[0].strip() == "model name"), info["cpuModel"])
    with open("/proc/meminfo") as proc:
        kib = next((int(line.split()[1]) for line in proc if line.startswith("MemTotal:")), 0)
        info["memoryGiB"] = round(kib / 1048576, 2) if kib else None
except (OSError, ValueError):
    pass
try:
    if shutil.which("nvidia-smi"):
        check = subprocess.run(
            ["nvidia-smi", "--query-gpu=index,uuid,name,memory.total,driver_version", "--format=csv,noheader,nounits"],
            capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=5, check=False,
        )
        if check.returncode == 0:
            for row in list(csv.reader(check.stdout.splitlines()))[:128]:
                columns = [column.strip() for column in row]
                if len(columns) == 5:
                    index, device, name, memory, driver = columns
                    info["gpus"].append({"index": int(index) if index.isdigit() else None, "uuid": device,
                                         "name": name, "memoryMiB": int(memory) if memory.isdigit() else None,
                                         "driver": driver, "driverVersion": driver})
except (OSError, ValueError, subprocess.TimeoutExpired, csv.Error):
    pass
if mode == "inventory":
    info.update(collect_conda_environments(code_dir))
emit_info(info)
'''


_FIND_PYTHON = r'''
probe=$1
chosen=$2
project=$3
assets=$4
mode=$5
unset PYTHONHOME PYTHONPATH

try_python() {
    case "$1" in
        /*) [ -f "$1" ] && [ -x "$1" ] || return 1 ;;
        *) return 1 ;;
    esac
    output=$("$1" -B -u -c "$probe" "$1" "$project" "$assets" "$mode" 2>/dev/null) || return 1
    case "$output" in
        *"RESEARCH_GUIDED_PROBE "*) printf '%s\n' "$output"; exit 0 ;;
    esac
    return 1
}

case "$project" in
    "~") project=$HOME ;;
    "~/"*) project=$HOME/${project#??} ;;
    /*) ;;
    *) project=$PWD/$project ;;
esac
if [ -n "$chosen" ]; then
    try_python "$chosen"
    exit 1
fi

for env_dir in "${VIRTUAL_ENV:-}" "${CONDA_PREFIX:-}" "$project/.venv" "$project/venv"; do
    if [ -n "$env_dir" ]; then
        try_python "$env_dir/bin/python"
    fi
done

if [ -n "${HOME:-}" ] && [ -f "$HOME/.conda/environments.txt" ] && [ -r "$HOME/.conda/environments.txt" ]; then
    count=0
    while IFS= read -r env_dir || [ -n "$env_dir" ]; do
        if [ -n "$env_dir" ]; then
            try_python "$env_dir/bin/python"
        fi
        count=$((count + 1))
        [ "$count" -lt 24 ] || break
    done < "$HOME/.conda/environments.txt"
fi

count=0
extra_env_root=${CONDA_ENVS_PATH%%:*}
case "$extra_env_root" in
    /*) ;;
    *) extra_env_root=$HOME/.conda/envs ;;
esac
mamba_base=${MAMBA_ROOT_PREFIX:-$HOME/.local/share/mamba}
conda_base=$HOME/.conda
conda_exe=${CONDA_EXE:-$(command -v conda)}
case "$conda_exe" in
    /*/bin/conda|/*/condabin/conda)
        candidate_base=${conda_exe%/*/*}
        if [ -d "$candidate_base/conda-meta" ]; then
            conda_base=$candidate_base
        fi
        ;;
esac
for env_dir in \
    "$extra_env_root"/* "$conda_base/envs"/* "$mamba_base/envs"/* "${WORKON_HOME:-$HOME/.virtualenvs}"/* \
    "$HOME/.venvs"/* "$HOME/venvs"/* "$HOME/.local/share/virtualenvs"/* \
    "$HOME/conda/envs"/* "$HOME/miniconda3/envs"/* "$HOME/anaconda3/envs"/* \
    "$HOME/miniforge3/envs"/* "$HOME/mambaforge/envs"/* "$HOME/micromamba/envs"/* \
    /opt/conda/envs/* /opt/miniconda3/envs/* /opt/anaconda3/envs/* /opt/miniforge3/envs/* /opt/micromamba/envs/* \
    "${PYENV_ROOT:-$HOME/.pyenv}/versions"/*; do
    case "$env_dir" in
        /*) ;;
        *) continue ;;
    esac
    [ -x "$env_dir/bin/python" ] || continue
    try_python "$env_dir/bin/python"
    count=$((count + 1))
    [ "$count" -lt 40 ] || break
done

for env_dir in "$conda_base" "$mamba_base" "$HOME/conda" "$HOME/miniconda3" "$HOME/anaconda3" \
    "$HOME/miniforge3" "$HOME/mambaforge" /opt/conda /opt/miniconda3 /opt/anaconda3 /opt/miniforge3; do
    try_python "$env_dir/bin/python"
done
try_python "$(command -v python3)"
for version in 3.14 3.13 3.12 3.11 3.10 3.9 3.8; do
    try_python "$(command -v "python$version")"
done
try_python "$(command -v python)"
exit 1
'''


_LAUNCHER_SETUP = r'''
# Fixed platform launcher. Generated source files cannot supply a shell command.
import importlib.metadata
import json
import os
import re
import signal
import stat
import subprocess
import sys
import time
from pathlib import Path


class RunDeadline(Exception):
    pass


class DependencySetupError(Exception):
    pass


def stop_on_signal(signum, frame):
    raise RunDeadline("Remote launcher reached its time limit or received a stop signal.")


def remaining():
    seconds = deadline - time.monotonic()
    if seconds <= 0:
        raise RunDeadline("Remote launcher reached its time limit.")
    return seconds


def report_output_directory(path):
    print("\n" + config["workflow"]["eventMarker"] + json.dumps({"outputPath": str(path)}), flush=True)


def check_derived_outputs(output, workflow, stage="run"):
    for item in workflow.get("derivedArtifacts", []):
        if item.get("stage", "run") != stage:
            continue
        alias = item["alias"]
        path = output / "derived" / (alias + ".jsonl")
        try:
            if (not re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9_.-]{0,63}", alias)
                    or path.parent.is_symlink() or not stat.S_ISREG(path.lstat().st_mode)):
                raise ValueError()
            count = 0
            with path.open("rb") as stream:
                while line := stream.readline(4 * 1024 * 1024 + 1):
                    if len(line) > 4 * 1024 * 1024:
                        raise ValueError()
                    row = json.loads(line.decode("utf8"))
                    if not isinstance(row, dict) or not row:
                        raise ValueError()
                    count += 1
            if not count:
                raise ValueError()
        except (OSError, ValueError, RecursionError):
            raise WorkflowSetupError(f"实验未按约定生成有效的 derived/{alias}.jsonl。"
                                     "每行须为非空 JSON 对象，单行不超过 4 MB。请修正生成代码。") from None
        print(f"已核验实验派生产物 derived/{alias}.jsonl，共 {count} 条记录。", flush=True)


def terminate(child):
    try:
        os.killpg(child.pid, signal.SIGTERM)
    except ProcessLookupError:
        return
    try:
        child.wait(timeout=0.6)
    except subprocess.TimeoutExpired:
        pass
    try:
        os.killpg(child.pid, signal.SIGKILL)
    except ProcessLookupError:
        pass
    try:
        child.wait(timeout=0.6)
    except subprocess.TimeoutExpired:
        pass


def run(argv, cwd, *, consume=None, hold_fds=(), quiet=False):
    remaining()
    capture = {"stdout": subprocess.PIPE, "stderr": subprocess.STDOUT} if consume is not None else {}
    child = subprocess.Popen(argv, cwd=cwd, env=environment, start_new_session=True,
                             pass_fds=(*gpu_lock_fds, *hold_fds), **capture)
    try:
        if child.stdout is not None:
            with child.stdout as output:
                for line in iter(lambda: output.readline(8192), b""):
                    remaining()
                    if not quiet:
                        sys.stdout.buffer.write(line)
                        sys.stdout.buffer.flush()
                    consume(line)
        code = child.wait(timeout=remaining())
        if code:
            raise subprocess.CalledProcessError(code, argv[0])
    finally:
        terminate(child)


def installed_version(name):
    try:
        return importlib.metadata.version(name)
    except importlib.metadata.PackageNotFoundError:
        return None


def install_project_dependencies(requirements, target):
    missing = []
    for requirement in requirements:
        name, _, required = requirement.partition("==")
        installed = installed_version(name)
        if installed is None or (required and installed != required and installed.partition("+")[0] != required):
            missing.append(requirement)
    if not missing:
        return

    pip_version = installed_version("pip")
    if pip_version is None:
        raise DependencySetupError("The selected Python has no pip for missing project dependencies.")
    pip_install = [sys.executable, "-B", "-m", "pip", "--isolated", "install", "--no-input", "--no-cache-dir",
                   "--disable-pip-version-check", "--index-url", "https://pypi.org/simple"]
    pip_release = re.match(r"^(\d+)\.(\d+)", pip_version)
    if pip_release and tuple(map(int, pip_release.groups())) >= (22, 2):
        report = root / ".pip-report.json"
        try:
            run(pip_install + ["--dry-run", "--report", str(report), *requirements], root)
            pending = json.loads(report.read_text(encoding="utf-8"))["install"]
            missing = [item["metadata"]["name"] + "==" + item["metadata"]["version"] for item in pending]
        finally:
            report.unlink(missing_ok=True)
        if not missing:
            return
        pip_install.append("--no-deps")
    run(pip_install + ["--target", str(target), *missing], root)
'''


_DATASET_ERRORS = r'''
import errno


class DatasetSetupError(Exception):
    def __init__(self, message, *, retryable=False):
        super().__init__(message)
        self.retryable = retryable


def dataset_storage_error(error):
    if error.errno in {errno.ENOSPC, errno.EDQUOT}:
        return DatasetSetupError("实验服务器的存储空间或磁盘配额不足。")
    if error.errno == errno.EFBIG:
        return DatasetSetupError("文件大小超过实验服务器的文件系统限制。")
    if isinstance(error, PermissionError) or error.errno == errno.EROFS:
        return DatasetSetupError("当前 SSH 用户无法写入实验服务器的数据目录。")
    return DatasetSetupError("实验服务器无法写入或创建数据文件。")
'''


_DATASET_MAPPING = r'''
import filecmp
import shutil
import tempfile


INLINE_DATASET_BYTES = 16 * 1024 * 1024


def mount_local_dataset(source, destination):
    try:
        path = Path(source).resolve(strict=True)
        details = path.stat()
    except (FileNotFoundError, NotADirectoryError):
        raise DatasetSetupError("数据路径在实验服务器上不存在，请核对挂载和目录。") from None
    except PermissionError:
        raise DatasetSetupError("当前 SSH 用户没有权限访问数据路径。") from None
    except (OSError, RuntimeError):
        raise DatasetSetupError("实验服务器无法访问数据路径，请检查挂载和链接。") from None
    directory = stat.S_ISDIR(details.st_mode)
    if not directory and not stat.S_ISREG(details.st_mode):
        raise DatasetSetupError("数据路径必须指向普通文件或目录。")
    if not os.access(path, os.R_OK | (os.X_OK if directory else 0)):
        raise DatasetSetupError("当前 SSH 用户没有权限读取数据路径。")
    if directory or details.st_size > INLINE_DATASET_BYTES:
        destination.symlink_to(path, target_is_directory=directory)
        return
    # Keep compact annotations and config files physically inside --data-dir.
    with tempfile.NamedTemporaryFile(dir=destination.parent, prefix=".input-", delete=False) as output:
        staging = Path(output.name)
        try:
            with path.open("rb") as original:
                shutil.copyfileobj(original, output)
            if output.tell() != details.st_size:
                raise DatasetSetupError("数据文件在准备期间发生变化，请重新验证。")
            output.close()
            staging.replace(destination)
        finally:
            staging.unlink(missing_ok=True)


def prepare_dataset(item, destination):
    try:
        mount_local_dataset(item["source"], destination)
    except OSError as error:
        raise dataset_storage_error(error) from None


def prepared_dataset_matches(destination, source):
    source = Path(source)
    try:
        if destination.resolve(strict=True) == source.resolve(strict=True):
            return True
        return (not destination.is_symlink() and destination.is_file() and source.is_file()
                and source.stat().st_size <= INLINE_DATASET_BYTES and filecmp.cmp(destination, source, shallow=False))
    except OSError:
        return False
'''


_LAUNCHER = _LAUNCHER_SETUP + _DATASET_ERRORS + _DATASET_MAPPING + WORKFLOW_LAUNCHER + r'''
root = Path(__file__).resolve().parent
source_dir, data_dir, result_dir = (root / name for name in ("src", "data", "output"))
config = json.loads((root / ".research-config.json").read_text(encoding="utf-8"))
budget = float(sys.argv[1])
if budget <= 0:
    raise SystemExit(124)
deadline = time.monotonic() + budget
for sig in (signal.SIGHUP, signal.SIGTERM, signal.SIGALRM):
    signal.signal(sig, stop_on_signal)
signal.setitimer(signal.ITIMER_REAL, budget)
gpu_lock_fds = ()
if "RESEARCH_GPU_LOCK_FD" in os.environ:
    try:
        gpu_lock_fd = int(os.environ["RESEARCH_GPU_LOCK_FD"])
        if gpu_lock_fd < 3:
            raise ValueError("invalid GPU reservation descriptor")
        os.fstat(gpu_lock_fd)
        gpu_lock_fds = (gpu_lock_fd,)
    except (OSError, ValueError):
        print("The remote GPU reservation could not be retained.", file=sys.stderr, flush=True)
        raise SystemExit(1)
environment = {key: os.environ[key] for key in ("PATH", "HOME", "LANG", "LC_ALL", "LD_LIBRARY_PATH",
                                                "CUDA_HOME", "CUDA_VISIBLE_DEVICES", "NVIDIA_VISIBLE_DEVICES",
                                                "ROCR_VISIBLE_DEVICES", "HIP_VISIBLE_DEVICES")
               if key in os.environ}
environment["PATH"] = str(Path(sys.executable).parent) + os.pathsep + environment.get("PATH", os.defpath)
hub_home = Path(os.environ.get("HF_HOME") or (Path(os.environ.get("XDG_CACHE_HOME") or Path.home() / ".cache") / "huggingface"))
environment["HF_HUB_CACHE"] = (os.environ.get("HF_HUB_CACHE") or os.environ.get("HUGGINGFACE_HUB_CACHE")
                               or str(hub_home / "hub"))
environment.update(config["runEnvironment"])
environment.update(PYTHONUNBUFFERED="1", PYTHONIOENCODING="utf-8", PYTHONDONTWRITEBYTECODE="1",
                   XDG_CACHE_HOME=str(root / ".cache"), MPLCONFIGDIR=str(root / ".cache" / "matplotlib"),
                   TMPDIR=str(root / ".tmp"), PIP_CONFIG_FILE=os.devnull)
phase = "remote dependency setup"
try:
    workflow = config["workflow"]
    phase = "configured dataset preparation"
    try:
        data_dir.mkdir(mode=0o700)
    except OSError as error:
        raise dataset_storage_error(error) from None
    for item in config["datasets"]:
        name = item["name"]
        print(f"正在准备数据集 {name}。", flush=True)
        try:
            prepare_dataset(item, data_dir / name)
        except DatasetSetupError as error:
            raise DatasetSetupError(f"数据集 {name} 准备失败。{error}") from None
        print(f"数据集 {name} 已就绪。", flush=True)
    phase = "execution input preflight"
    check_input_mappings(workflow["plan"])
    phase = "remote dependency setup"
    (root / ".tmp").mkdir()
    project_packages = root / ".packages"
    print("Reusing the selected Python interpreter.", flush=True)
    if config["requirements"]:
        install_project_dependencies(config["requirements"], project_packages)
    if project_packages.is_dir():
        environment["PYTHONPATH"] = str(project_packages)
        environment["PATH"] = str(project_packages / "bin") + os.pathsep + environment.get("PATH", os.defpath)
    phase = "experiment execution"
    base_argv = [sys.executable, "-B", "-u", str(source_dir / "experiment.py")]
    if workflow.get("dependencyPlan"):
        pilot_workflow(workflow, base_argv)
    if workflow["plan"]["mode"] == "staged":
        execute_workflow(workflow, base_argv)
    else:
        result_dir.mkdir(mode=0o700)
        report_output_directory(result_dir)
        args = resolved_arguments(workflow["steps"][0], data_dir, "")
        setup_dependencies(workflow, result_dir, "run")
        print("RESEARCH_GUIDED_RUN_BEGIN", flush=True)
        run([*base_argv, "--data-dir", str(data_dir), "--output-dir", str(result_dir), *args], source_dir)
        verify_dependencies(workflow, result_dir, "run")
except DependencyError as error:
    print(f"DependencyError: {error}", file=sys.stderr, flush=True)
    raise SystemExit(1)
except (RunDeadline, subprocess.TimeoutExpired):
    print("The experiment launcher stopped after its time limit or a stop request.", file=sys.stderr, flush=True)
    raise SystemExit(124)
except subprocess.CalledProcessError as error:
    print(f"{phase} exited with status {error.returncode}.", file=sys.stderr, flush=True)
    raise SystemExit(error.returncode if 0 < error.returncode < 124 else 1)
except WorkflowSetupError as error:
    print("\n" + workflow["eventMarker"] + json.dumps({"error": str(error)}), flush=True)
    raise SystemExit(1)
except (DependencySetupError, DatasetSetupError) as error:
    print(error, file=sys.stderr, flush=True)
    raise SystemExit(1)
except (OSError, ValueError):
    print(f"{phase} failed. Check the experiment setup log.", file=sys.stderr, flush=True)
    raise SystemExit(1)
finally:
    signal.setitimer(signal.ITIMER_REAL, 0)
'''


def _protected_ssh(settings, emit, stop, deadline, operation, label, runs_process=True):
    secrets = [
        value for key in ("apiKey", "remotePassword")
        if isinstance((value := settings.get(key)), str) and value
    ]

    def forward(event):
        field = {"log": "message", "metric": "name"}.get(event.get("kind"))
        if field and secrets:
            event = dict(event)
            message = str(event.get(field, ""))
            for value in secrets:
                pattern = re.escape(value) if len(value) >= 4 else rf"(?<!\w){re.escape(value)}(?!\w)"
                message = re.sub(pattern, "[已隐藏]", message)
            event[field] = message
        emit(event)

    try:
        return _ssh_operation(settings, forward, stop, deadline, operation, label, runs_process=runs_process)
    except (TimeoutError, GuidedRunError, GpuResourceError):
        raise
    except Exception as exc:
        # Mapped messages are platform-owned; raw SSH exceptions may contain remote details.
        allowed = ("SSH 认证失败", "SSH 主机密钥验证失败", "SSH 模式需先安装", "SSH 连接需要有效",
                   "SSH 连接已断开")
        if type(exc) is RuntimeError and str(exc).startswith(allowed):
            raise GuidedRunError(str(exc)) from None
        raise GuidedRunError(f"{label}失败。请检查 SSH 地址、网络、已知主机和远程权限。") from None


def search_remote_files(settings, root, targets, *, stop, timeout=20):
    """Trace assets inside the authorized search root over the task's SSH connection."""
    evidence = {"root": root, "status": "failed", "paths": [], "candidates": [], "inventory": [], "message": ""}
    if (not isinstance(root, str) or not 1 < len(root) <= 1200 or not root.startswith("/")
            or root.startswith("//") or root != posixpath.normpath(root) or "\\" in root or BAD_CONTROL.search(root)):
        return dict(evidence, message="搜索目录须为规范的 Linux 绝对路径。")
    deadline = time.monotonic() + timeout

    def operation(client, _send, abort, until):
        try:
            with client.open_sftp() as sftp:
                return scan_remote_assets(sftp, root, targets, abort=abort, deadline=until, evidence=evidence)
        except InterruptedError:
            if abort.is_set():
                return STOPPED
            raise

    try:
        outcome = _protected_ssh(settings, lambda _event: None, stop, deadline,
                                 operation, "SSH 资产查找", runs_process=False)
    except TimeoutError:
        return dict(evidence, status="partial", message="资产搜索达到时间上限，显示已核对的线索。")
    except GuidedRunError as error:
        return dict(evidence, message=str(error))
    if outcome == STOPPED:
        return dict(evidence, message="已取消 SSH 资产搜索。")
    return outcome


def _valid_python_path(path):
    return isinstance(path, str) and 1 < len(path) <= 2400 and path.startswith("/") and not BAD_CONTROL.search(path)


def _filtered_conda_environments(payload):
    rows = payload.get("condaEnvironments")
    environments = {}
    for row in rows if isinstance(rows, list) else ():
        if not isinstance(row, dict):
            continue
        prefix, executable = row.get("prefix"), row.get("pythonExecutable")
        version, name = row.get("pythonVersion"), row.get("name")
        if (not _valid_python_path(prefix) or not _valid_python_path(executable) or posixpath.normpath(prefix) != prefix
                or posixpath.dirname(executable) != posixpath.join(prefix, "bin")
                or not re.fullmatch(r"python(?:\d(?:\.\d+)?)?", posixpath.basename(executable))
                or not isinstance(name, str) or not name or len(name) > 160 or BAD_CONTROL.search(name)
                or not isinstance(version, str)):
            continue
        version_parts = re.fullmatch(r"(\d{1,2})\.(\d{1,2})\.\d{1,3}[A-Za-z0-9.+-]{0,20}", version)
        if not version_parts:
            continue
        packages = row.get("packages")
        versions = {}
        for key, value in packages.items() if isinstance(packages, dict) else ():
            if (re.fullmatch(r"[a-z0-9][a-z0-9-]{0,39}", key) and isinstance(value, str)
                    and 0 < len(value) <= 100 and not BAD_CONTROL.search(value)):
                versions[key] = value
        compatible = tuple(map(int, version_parts.groups())) >= (3, 8) and row.get("compatible") is not False
        environments.setdefault(prefix, {"name": name, "prefix": prefix, "pythonExecutable": executable,
                                         "pythonVersion": version, "packages": versions, "compatible": compatible})
    return list(environments.values())[:20]


def _select_python(settings, client, emit, abort, deadline, *, mode="environment"):
    selected = settings.get("remotePython") or ""
    if selected and not _valid_python_path(selected):
        raise GuidedRunError("远程 Python 路径必须是解释器的 Linux 绝对路径。")
    facts = None

    def receive(event):
        nonlocal facts
        message = event.get("message", "")
        if event.get("kind") != "log" or not message.startswith(PROBE_PREFIX):
            return
        try:
            result = json.loads(message.removeprefix(PROBE_PREFIX))
        except ValueError:
            return
        if (isinstance(result, dict) and isinstance(result.get("pythonVersion"), str)
                and _valid_python_path(result.get("pythonExecutable"))):
            facts = result

    command = shlex.join(["sh", "-c", _FIND_PYTHON, "research-python", _PROBE, selected,
                          str(settings.get("codeDir") or "."), str(settings.get("assetRoot") or ""),
                          mode])
    code = _stream_ssh(client, command, receive, abort, deadline)
    if code == STOPPED:
        return STOPPED
    if code != 0 or facts is None:
        if selected:
            raise GuidedRunError("配置的远程 Python 无法运行环境检查。请核对路径、执行权限及 Python 3.8 或更新版本。")
        raise GuidedRunError("SSH 已连接，未找到可运行的 Python 3.8 或更新版本。可在运行设置中填写现有 Python 的绝对路径。")
    rows = facts.get("diskSpace")
    disk = []
    for row in rows if isinstance(rows, list) else ():
        if not isinstance(row, dict):
            continue
        kind, path = row.get("kind"), row.get("path")
        free, total = row.get("freeBytes"), row.get("totalBytes")
        if (kind in ("code", "assets") and isinstance(path, str) and path.startswith("/")
                and len(path) <= 2400 and not BAD_CONTROL.search(path)
                and type(free) is int and type(total) is int and 0 <= free <= total and total > 0):
            disk.append({"kind": kind, "path": path, "freeBytes": free, "totalBytes": total})
    checked_at = datetime.now(timezone.utc).isoformat(timespec="seconds")
    if mode != "conda":
        facts["diskSpace"] = disk[:2]
        facts["diskCheckedAt"] = checked_at
    if mode in ("conda", "inventory"):
        facts["condaEnvironments"] = _filtered_conda_environments(facts)
        facts["condaInventoryPartial"] = facts.get("condaInventoryPartial") is True
        facts["condaCheckedAt"] = checked_at
    if mode in ("environment", "inventory"):
        _log(emit, f"已选择远程 Python {facts['pythonVersion']}，并检查 CPU、内存、磁盘空间及可识别的 NVIDIA GPU。")
    return facts


def probe_environment(settings, emit, stop, timeout_seconds=25) -> dict:
    deadline = time.monotonic() + timeout_seconds

    def operation(client, send, abort, until):
        return _select_python(settings, client, send, abort, until, mode="inventory")

    result = _protected_ssh(settings, emit, stop, deadline, operation, "SSH 环境探测", runs_process=False)
    if result == STOPPED:
        return {}
    return result


def probe_disk_space(settings, emit, stop, timeout_seconds=15) -> dict:
    deadline = time.monotonic() + timeout_seconds

    def operation(client, send, abort, until):
        return _select_python(settings, client, send, abort, until, mode="disk")

    result = _protected_ssh(settings, emit, stop, deadline, operation, "SSH 磁盘空间探测", runs_process=False)
    if result == STOPPED:
        return {}
    return {key: result[key] for key in ("diskSpace", "diskCheckedAt")}


def probe_conda_environments(settings, emit, stop, timeout_seconds=18) -> dict:
    deadline = time.monotonic() + timeout_seconds
    bootstrap = dict(settings, remotePython="")

    def operation(client, send, abort, until):
        return _select_python(bootstrap, client, send, abort, until, mode="conda")

    result = _protected_ssh(settings, emit, stop, deadline, operation, "SSH Conda 环境探测", runs_process=False)
    if result == STOPPED:
        return {}
    return {key: result[key] for key in ("condaEnvironments", "condaInventoryPartial", "condaCheckedAt")}


def _checkpoint(abort, deadline):
    if abort.is_set():
        return False
    if time.monotonic() >= deadline:
        raise TimeoutError("远程部署已达到本轮时间上限。")
    return True


def _write_sftp(sftp, name, content):
    with sftp.open(name, "wbx") as remote:
        remote.write(content.encode("utf-8"))


def _project_location(settings):
    task_id = settings.get("taskId")
    directory = settings.get("codeDir")
    if not isinstance(task_id, str) or not re.fullmatch(r"[a-f0-9]{32}", task_id):
        raise GuidedRunError("研究任务缺少有效的任务 ID。")
    if not isinstance(directory, str) or not directory.strip() or BAD_CONTROL.search(directory):
        raise GuidedRunError("请设置已存在且可写入的远程代码目录。")
    return directory.strip(), task_id


def delete_guided_project(settings, path, asset_roots, stop, timeout=120):
    """Remove an existing project without creating, searching for or guessing a directory."""
    directory, task_id = _project_location(settings)
    try:
        remote_project_cleanup.project_name(task_id, path)
    except remote_project_cleanup.Refused:
        raise GuidedRunError("记录的项目路径与任务 ID 不符，已拒绝删除。") from None

    def operation(client, send, abort, until):
        facts = _select_python(settings, client, send, abort, until, mode="disk")
        if facts == STOPPED or abort.is_set() or until - time.monotonic() < 5:
            raise GuidedRunError("服务器未完成删除前的检查。")
        payload = {"task_id": task_id, "path": path, "code_dir": directory,
                   "asset_roots": asset_roots, "timeout": int(until - time.monotonic()) - 2}
        source = Path(remote_project_cleanup.__file__).read_text(encoding="utf-8")
        command = shlex.join([facts["pythonExecutable"], "-I", "-S", "-B", "-c", source, json.dumps(payload)])
        results = []

        def receive(event):
            line = event.get("message", "")
            if event["kind"] == "log" and line.startswith("RESEARCH_PROJECT_CLEANUP "):
                results.append(line.split(" ", 1)[1])

        status = _stream_ssh(client, command, receive, abort, until)
        if status != 0 or len(results) != 1:
            raise GuidedRunError("未收到服务器项目目录清理结果，请核对目录后重试。")
        result = results[0]
        if result not in {"deleted", "absent"}:
            raise GuidedRunError({
                "owner": "项目目录或任务归属标记不匹配，已拒绝删除。",
                "path": "项目目录位置异常或已发生变化，已停止删除。",
                "assets": "项目目录与共享资产目录重叠，已拒绝删除。",
                "mount": "项目目录包含独立挂载点，已停止删除。",
            }.get(result, "未能完成服务器目录清理，请检查目录权限及文件占用。"))
        return result

    result = _protected_ssh(settings, lambda _: None, stop, time.monotonic() + timeout,
                            operation, "删除服务器项目目录", runs_process=False)
    if result not in ("deleted", "absent"):
        raise GuidedRunError("服务器项目目录删除结果未确认。")
    return result


def _create_project(sftp, directory, task_id):
    if directory in {"~", "~/"}:
        directory = "."
    elif directory.startswith("~/"):
        directory = posixpath.join(sftp.normalize("."), directory[2:])
    try:
        directory = sftp.normalize(directory)
        if not stat.S_ISDIR(sftp.stat(directory).st_mode):
            raise GuidedRunError("配置的远程代码目录不是一个目录。")
    except OSError:
        raise GuidedRunError("远程代码目录不存在或当前 SSH 用户无法读取。") from None
    legacy = posixpath.join(directory, f"research-{task_id}")
    try:
        attrs = sftp.lstat(legacy)
    except OSError as error:
        if not isinstance(error, FileNotFoundError) and error.errno != errno.ENOENT:
            raise GuidedRunError("无法核对现有远程项目目录，请检查上级目录读权限。") from None
    else:
        if stat.S_ISDIR(attrs.st_mode or 0) and sftp.normalize(legacy) == legacy:
            return legacy
        raise GuidedRunError("原有远程项目路径已被占用，请检查同名文件或链接。")
    for length in (12, 20, 32):
        project_dir = posixpath.join(directory, f"r-{task_id[:length]}")
        marker = posixpath.join(project_dir, ".research-task-id")
        try:
            sftp.mkdir(project_dir, mode=0o700)
        except OSError:
            try:
                if (stat.S_ISDIR(sftp.lstat(project_dir).st_mode or 0) and sftp.normalize(project_dir) == project_dir
                        and stat.S_ISREG(sftp.lstat(marker).st_mode or 0)):
                    with sftp.open(marker, "rb") as owner:
                        if owner.read(33) == task_id.encode("ascii"):
                            return project_dir
            except OSError:
                pass
        else:
            try:
                _write_sftp(sftp, marker, task_id)
            except OSError:
                raise GuidedRunError("无法保存远程任务目录的归属标记，请检查磁盘空间和权限。") from None
            return project_dir
    raise GuidedRunError("无法新建远程项目目录，请检查上级目录写权限、磁盘空间和同名路径。")


def _create_run(sftp, directory, task_id, run_name):
    project_dir = _create_project(sftp, directory, task_id)
    run_dir = posixpath.join(project_dir, run_name)
    try:
        sftp.mkdir(run_dir, mode=0o700)
    except OSError:
        raise GuidedRunError("无法新建隔离运行目录。请检查代码目录写权限后重新运行。") from None
    return project_dir, run_dir


def _asset_directory(settings, project_dir):
    return settings.get("assetRoot") or posixpath.join(posixpath.dirname(project_dir), "assets")


def _prepare_inputs(settings, sftp, project_dir, datasets, models, emit, stop, deadline):
    cache_scope = (settings.get("remoteHost"), settings.get("remotePort", 22), settings.get("remoteUser"))
    try:
        return prepare_experiment_inputs(sftp, _asset_directory(settings, project_dir), datasets, project_dir,
                                         models, emit=emit, stop=stop, deadline=deadline, cache_scope=cache_scope)
    except AssetReuseError as error:
        raise DatasetPreparationError(str(error)) from None


def prepare_guided_datasets(settings, datasets, emit, stop, budget_seconds, *, with_inspection=False):
    """Prepare authorized datasets over SFTP before selecting a Python or GPU."""
    if stop.is_set():
        return None
    datasets = validate_datasets(datasets)
    if not datasets:
        return ([], []) if with_inspection else []
    deadline = time.monotonic() + budget_seconds
    emit({"kind": "phase", "phase": DATASET_PREPARATION_PHASE})

    def operation(client, send, abort, until):
        if abort.is_set():
            return STOPPED
        try:
            with client.open_sftp() as sftp:
                sftp.get_channel().settimeout(max(0.1, min(12, until - time.monotonic())))
                directory, task_id = _project_location(settings)
                project_dir = _create_project(sftp, directory, task_id)
                send({"kind": "deployment", "projectPath": project_dir})
                prepared, _ = _prepare_inputs(settings, sftp, project_dir, datasets, (), send, abort, until)
                for original, item in zip(datasets, prepared):
                    if (item["source"].startswith(_asset_directory(settings, project_dir).rstrip("/") + "/")
                            and (original["source"] != item["source"] or hasattr(sftp, "symlink"))):
                        publish_asset(sftp, _asset_directory(settings, project_dir), original, item["source"], send, abort, until)
                if with_inspection:
                    send({"kind": "phase", "phase": DATASET_INSPECTION_PHASE})
                    return prepared, inspect_prepared_datasets(sftp, prepared, stop=abort, deadline=until)
                return prepared
        except InterruptedError:
            if abort.is_set():
                return STOPPED
            raise

    try:
        outcome = _protected_ssh(settings, emit, stop, deadline, operation, DATASET_PREPARATION_PHASE, runs_process=False)
    except GuidedRunError as error:
        raise DatasetPreparationError(str(error)) from None
    return None if outcome == STOPPED else outcome


def _probe_media(settings, client, sftp, project_dir, root, references, emit, stop, deadline, *,
                 selected=False, time_policy="strict", inventory_digest=""):
    interpreter = settings.get("remotePython")
    interpreter = interpreter if _valid_python_path(interpreter) else "python3"
    stem = posixpath.join(project_dir, ".media-" + uuid4().hex)
    script, request = stem + ".py", stem + ".json"
    result = []
    cutoffs = {}
    expected_ends = {row.get("path") or row["id"]: row.get("max_seconds") for row in references}
    malformed = False
    approved = settings.get("mediaEndKey", "")

    def capture(event):
        nonlocal malformed
        message = event.get("message", "")
        if event.get("kind") == "log" and message.startswith(MEDIA_PROBE_RESULT):
            try:
                result.append(json.loads(message[len(MEDIA_PROBE_RESULT):]))
            except ValueError:
                malformed = True
        elif event.get("kind") == "log" and message.startswith(MEDIA_PROBE_CUTOFF):
            try:
                reference, end = json.loads(message[len(MEDIA_PROBE_CUTOFF):])
                if (not isinstance(reference, str) or reference in cutoffs or type(end) not in (int, float)
                        or not math.isfinite(end) or not 0 < end < expected_ends[reference]):
                    malformed = True
                else:
                    cutoffs[reference] = end
            except (ValueError, KeyError, TypeError, OverflowError):
                malformed = True
        else:
            emit(event)

    created = []
    try:
        _write_sftp(sftp, script, media_probe_source())
        created.append(script)
        payload = {"root": root, "references": references, "exact_root": selected,
                   "scope": root if selected else _asset_directory(settings, project_dir),
                   "time_policy": time_policy,
                   "inventory_digest": inventory_digest, "approved_key": approved,
                   "timeout": deadline - time.monotonic() - 1}
        _write_sftp(sftp, request, json.dumps(payload, ensure_ascii=True))
        created.append(request)
        code = _stream_ssh(client, media_probe_command(interpreter, script, request), capture, stop, deadline)
    finally:
        for name in created:
            try:
                sftp.remove(name)
            except OSError:
                pass
    if code == STOPPED:
        raise InterruptedError("已停止核对视频。")
    if code == 0 and len(result) == 1 and isinstance(result[0], dict) and result[0].get("status") in {
            "verified", "missing", "mismatch", "ambiguous", "incomplete"}:
        check = result[0]
        expected = check.get("clampedVideos", 0)
        matched_key = bool(approved and inventory_digest and check.get("timingReviewKey") == approved)
        clip_allowed = check.get("timePolicy") == "clip-at-video-end" and (time_policy == "clip-at-video-end" or matched_key)
        if not malformed and type(expected) is int and expected == len(cutoffs) and (not expected or clip_allowed):
            if cutoffs:
                check["cutoffLimits"] = cutoffs
            return check
        return {"status": "incomplete", "total": len(references), "matched": 0,
                "detail": "实验服务器返回的视频时间核验记录不完整。"}
    return {"status": "incomplete", "total": len(references), "matched": 0,
            "detail": "实验服务器未完成视频读取。"}


def _log_media_check(emit, label, check):
    total = check.get("total", 0)
    count = f"（已确认 {check.get('matched', 0)}/{total} 项视频引用）" if total else ""
    path = check.get("path")
    path_note = f" 核验路径为 {path}。" if path else ""
    if check["status"] == "verified":
        limits = check.get("cutoffLimits", {})
        note = ""
        if check.get("timePolicy") == "clip-at-video-end" and limits:
            examples = "、".join(f"{name[:100]} 截至 {end:g} 秒" for name, end in list(limits.items())[:5])
            note = f" 其中 {len(limits)} 项按实际片尾截止，原标注保留。{examples}。"
        _log(emit, f"视频资源「{label}」已通过核验{count}，可绑定。{note}{path_note}")
    else:
        _log(emit, f"视频资源「{label}」待核验{count}。{check['detail']}{path_note}", "warning")


def prepare_route_media(settings, datasets, prepared, requirements, emit, stop, budget_seconds):
    """Read the actual annotations and check video inputs on the experiment server."""
    if stop.is_set():
        return None
    deadline = time.monotonic() + budget_seconds
    emit({"kind": "phase", "phase": RESOURCE_PHASE})

    def operation(client, send, abort, until):
        with client.open_sftp() as sftp:
            sftp.get_channel().settimeout(max(0.1, min(12, until - time.monotonic())))
            directory, task_id = _project_location(settings)
            project_dir = _create_project(sftp, directory, task_id)
            send({"kind": "deployment", "projectPath": project_dir})
            root = _asset_directory(settings, project_dir)
            explicit_aliases = {row["alias"].casefold() for row in requirements if row.get("alias")}
            annotations = [row for row in prepared if row["name"].casefold() not in explicit_aliases]
            send({"kind": "log", "message": "正在读取实验标注里的视频路径、视频 ID 和时间基准。"})
            contract = extract_media_requirements(sftp, annotations, stop=abort, deadline=until,
                                                  trusted_units=media_annotation_contracts(datasets))
            if not (contract["complete"] and contract["references"]):
                detail = "；".join(dict.fromkeys(contract["notes"]))[:500] or "在已核验的标注中找不到可对应的视频路径和时间基准。"
                return contract, {row["id"]: {"status": "incomplete", "detail": detail} for row in requirements}
            chosen = {row["name"].casefold(): row["source"] for row in prepared}
            unbound = sum(row.get("alias", "").casefold() not in chosen for row in requirements)
            results = {}
            shared_check = None
            for row in requirements:
                manual = chosen.get(row.get("alias", "").casefold())
                limit = min(until, time.monotonic() + 180)
                if manual:
                    check = _probe_media(settings, client, sftp, project_dir, manual, contract["references"],
                                         send, abort, limit, selected=True, inventory_digest=contract.get("inventory_digest", ""))
                    if not check.get("path"):
                        try:
                            if stat.S_ISDIR(sftp.lstat(manual).st_mode or 0) and sftp.normalize(manual) == manual:
                                check = dict(check, path=manual, shape="directory")
                        except (TimeoutError, InterruptedError):
                            raise
                        except (OSError, EOFError):
                            pass
                elif unbound > 1:
                    check = {"status": "ambiguous", "detail": "所选路线需要多个视频输入，标注尚未区分各输入对应的视频集合。"}
                else:
                    if shared_check is None:
                        send({"kind": "log", "message": "正在从共享资产目录查找原始视频并核对标注时间点。"})
                        shared_check = _probe_media(settings, client, sftp, project_dir, root, contract["references"],
                                                    send, abort, limit, inventory_digest=contract.get("inventory_digest", ""))
                    check = shared_check
                results[row["id"]] = dict(check, selectedInput=bool(manual))
                _log_media_check(send, row.get("label") or row["id"], check)
            return contract, results

    try:
        outcome = _protected_ssh(settings, emit, stop, deadline, operation, "核对共享视频", runs_process=False)
    except InterruptedError:
        if stop.is_set():
            return None
        raise
    except GuidedRunError as error:
        raise DatasetPreparationError(str(error)) from None
    return None if outcome == STOPPED else outcome


_VERIFY_RESOURCE = r'''
import hashlib, json, os, signal, stat, sys
path, encoded, budget = sys.argv[1:4]
item = json.loads(encoded)
signal.setitimer(signal.ITIMER_REAL, float(budget))
try:
    fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    with os.fdopen(fd, "rb") as source:
        before = os.fstat(fd)
        if not stat.S_ISREG(before.st_mode) or item.get("size") not in (None, before.st_size):
            raise SystemExit(1)
        digests = {}
        if item.get("sha256"):
            digests["sha256"] = hashlib.sha256()
        if item.get("gitSha"):
            digests["gitSha"] = hashlib.sha1(f"blob {before.st_size}\0".encode("ascii"))
        if not digests:
            raise SystemExit(1)
        for block in iter(lambda: source.read(1024 * 1024), b""):
            for digest in digests.values():
                digest.update(block)
        after = os.fstat(fd)
        if (before.st_size != after.st_size or before.st_mtime_ns != after.st_mtime_ns
                or any(digest.hexdigest() != item[key] for key, digest in digests.items())):
            raise SystemExit(1)
except OSError:
    raise SystemExit(1) from None
'''


def prepare_guided_resources(settings, resources, emit, stop, budget_seconds, *, with_inspection=False, media_contract=None):
    """Prepare verified provider artifacts before experiment code or GPU allocation."""
    if not resources:
        return ([], []) if with_inspection else []
    deadline = time.monotonic() + budget_seconds
    emit({"kind": "phase", "phase": RESOURCE_PHASE})

    def operation(client, send, abort, until):
        from resource_archives import archive_command

        def run_platform_helper(command, limit):
            return _stream_ssh(client, command, send, abort, limit)

        with client.open_sftp() as sftp:
            directory, task_id = _project_location(settings)
            project_dir = _create_project(sftp, directory, task_id)
            send({"kind": "deployment", "projectPath": project_dir})
            interpreter = settings.get("remotePython")
            interpreter = interpreter if _valid_python_path(interpreter) else "python3"
            asset_root = _asset_directory(settings, project_dir)
            cache_scope = (settings.get("remoteHost"), settings.get("remotePort", 22), settings.get("remoteUser"))

            def verify_large(path, item, cancelled, limit):
                if cancelled.is_set():
                    return False
                checks = {key: item[key] for key in ("size", "sha256", "gitSha") if key in item}
                command = "unset PYTHONHOME PYTHONPATH; exec " + shlex.join([
                    interpreter, "-I", "-B", "-c", _VERIFY_RESOURCE, path, json.dumps(checks),
                    str(max(0.1, limit - time.monotonic())),
                ])
                return run_platform_helper(command, limit) == 0

            try:
                staged = stage_resolved_resources(sftp, resources, project_dir, stage_file=stage_dataset_relay,
                                                  emit=send, stop=abort, deadline=until, asset_root=asset_root,
                                                  cache_scope=cache_scope, verify_large=verify_large)
            except AssetReuseError as error:
                raise DatasetPreparationError(str(error)) from None
            for resource, row in zip(resources, staged):
                for field in ("requirementId", "stage"):
                    if resource.get(field):
                        row[field] = resource[field]
                row["shape"] = "directory"
                if resource.get("archive"):
                    target = row["path"] + "-" + resource["archive"]
                    result = run_platform_helper(archive_command(interpreter, resource["archive"],
                                                                 [file["serverPath"] for file in row["files"]],
                                                                 target, until), until)
                    if result == STOPPED:
                        return STOPPED
                    if result == 124:
                        raise TimeoutError("解包实验资源时已用完本轮时间预算。")
                    if result != 0:
                        raise DatasetPreparationError(f"无法展开资源 {resource['id']}，请查看准备日志。")
                    row["path"] = target
                elif ((resource["kind"] in {"data", "config", "labels", "events"}
                       or resource["kind"] == "video" and media_contract is None)
                      and len(row["files"]) == 1 and not resource.get("entry", "").endswith(".py")):
                    row.update(path=row["files"][0]["serverPath"], shape="file")
                if resource.get("provider"):
                    row["catalogPath"] = publish_asset(sftp, asset_root, resource, row["path"], send, abort, until)
                if resource["kind"] == "video" and media_contract is not None:
                    references = media_contract["references"]
                    check = {"path": row["path"], "shape": row["shape"], "matched": 0, "total": len(references)}
                    if media_contract["complete"] and references:
                        time_policy = published_media_time_policy(resource, media_contract)
                        policy_note = " 已确认的原始视频按发布方的片尾规则复核。" if time_policy == "clip-at-video-end" else ""
                        _log(send, f"正在核对视频目录 {row['path']} 中的 {len(references)} 项视频引用和时长。{policy_note}")
                        check.update(_probe_media(settings, client, sftp, project_dir, row["path"],
                                                  references, send, abort, until, time_policy=time_policy,
                                                  inventory_digest=media_contract.get("inventory_digest", "")))
                    else:
                        check.update(status="incomplete", detail="缺少可核验的视频标注或时间基准。")
                    row["mediaCheck"] = check
                    if check["status"] == "verified":
                        row.update(path=check["path"], shape=check["shape"])
                    _log_media_check(send, resource.get("label") or resource["id"], check)
                if not _checkpoint(abort, until):
                    return STOPPED
            if with_inspection:
                datasets = [{"name": row["id"], "source": row["path"]} for row in staged
                            if row["kind"] in {"data", "video", "events", "labels", "config"}
                            and ("mediaCheck" not in row or row["mediaCheck"]["status"] == "verified")]
                if datasets:
                    send({"kind": "phase", "phase": DATASET_INSPECTION_PHASE})
                return staged, inspect_prepared_datasets(sftp, datasets, stop=abort, deadline=until)
            return staged

    try:
        outcome = _protected_ssh(settings, emit, stop, deadline, operation, RESOURCE_PHASE, runs_process=False)
    except GuidedRunError as error:
        raise DatasetPreparationError(str(error)) from None
    return None if outcome == STOPPED else outcome


def prepare_guided_models(settings, rows, resources, emit, stop, deadline, progress, *, policy="auto"):
    """Resolve each model before allocation, preserving successful checks if another one fails."""
    if not rows:
        return []
    by_id = {}
    for entry in resources:
        # A later step can repeat the alias without its own file manifest.
        if entry.get("files") or entry["id"] not in by_id:
            by_id[entry["id"]] = entry

    def operation(client, send, abort, until):
        directory, task_id = _project_location(settings)
        python = settings.get("remotePython")
        if not _valid_python_path(python):
            facts = _select_python(settings, client, send, abort, until)
            if facts == STOPPED:
                return STOPPED
            python = facts["pythonExecutable"]

        def probe(path, request):
            return check_remote(lambda cmd, receive: _stream_ssh(client, cmd, receive, abort, until),
                                python, path, request)

        def verify_large(path, item, cancelled, limit):
            checks = {key: item[key] for key in ("size", "sha256", "gitSha") if key in item}
            cmd = "unset PYTHONHOME PYTHONPATH; exec " + shlex.join([
                python, "-I", "-B", "-c", _VERIFY_RESOURCE, path, json.dumps(checks),
                str(max(0.1, limit - time.monotonic()))])
            return _stream_ssh(client, cmd, send, cancelled, limit) == 0

        with client.open_sftp() as sftp:
            project = _create_project(sftp, directory, task_id)
            send({"kind": "deployment", "projectPath": project})
            root = _asset_directory(settings, project)
            scope = (settings.get("remoteHost"), settings.get("remotePort", 22), settings.get("remoteUser"))
            candidates = None

            def local_models(row, pin):
                nonlocal candidates
                repo = row["repoId"]
                if row.get("manualPath"):
                    yield row["manualPath"], "研究者指定", ""
                    return
                if row.get("priorPath"):
                    yield row["priorPath"], "已绑定模型", pin
                if not repo_id(repo) or "checkpoint" in row["components"] or policy == "download":
                    return
                # Distinct local versions are not interchangeable.
                folder = posixpath.join(root, "models", repo)
                matches = {}
                try:
                    for index, entry in enumerate(sftp.listdir_iter(folder, read_aheads=1)):
                        if index >= 128:
                            raise ModelFailure("MODEL_AMBIGUOUS", "模型版本较多，请指定准确路径。")
                        if re.fullmatch("[0-9a-f]{40}", entry.filename) and (not pin or pin == entry.filename):
                            view = posixpath.join(folder, entry.filename)
                            if sftp.normalize(view).startswith(sftp.normalize(root).rstrip("/") + "/"):
                                matches[view] = entry.filename
                except (TimeoutError, InterruptedError):
                    raise
                except OSError:
                    pass
                if len(matches) > 1:
                    raise ModelFailure("MODEL_AMBIGUOUS", "找到多个版本，请指定所需提交或服务器路径。")
                for path, commit in matches.items():
                    yield path, "共享资产", commit
                if candidates is None:
                    targets = [{"kind": "model", "terms": [r["repoId"].split("/")[1]], "extension": "", "aliases": [],
                                "repoIds": [r["repoId"]]} for r in rows if repo_id(r["repoId"]) and not r.get("manualPath")
                               and not r.get("issue")]
                    candidates = _prepare_inputs(settings, sftp, project, [], targets, send, abort, until)[1]
                for hub in (True, False):
                    hits = {c["path"]: posixpath.basename(c["path"]) if hub else "" for c in candidates
                            if bool(c.get("cachedRevision")) == hub and _matches_model(repo, c, qualified_only=True)
                            and (not pin or hub and posixpath.basename(c["path"]) == pin)}
                    if len(hits) > 1:
                        raise ModelFailure("MODEL_AMBIGUOUS", "存在多个匹配的本地快照，请指定服务器路径。")
                    for path, version in hits.items():
                        yield path, "Hugging Face 缓存" if hub else "服务器目录", version

            def prepare_remote(row, resource, log):
                repo = row["repoId"]
                log("本地没有可用副本，正在获取固定版本和文件清单。")
                log("Hugging Face 官方客户端" + ("可用" if model_hub.available() else "未安装，使用公开 API") +
                    "，工作台专用认证" + ("已配置" if os.environ.get("RESEARCH_HF_TOKEN") else "未配置（匿名）") + "。")
                if not resource or not resource.get("files"):
                    for attempt in range(4):
                        try:
                            resource = public_model(row, abort, until)
                            break
                        except ModelFailure as error:
                            retry(error, attempt, send, abort, until)
                        except (TimeoutError, InterruptedError):
                            raise
                        except (KeyError, TypeError, RuntimeError, OSError, ValueError):
                            raise ModelFailure("HF_MANIFEST_INVALID") from None
                pin = resource["revision"]
                if (not re.fullmatch(r"[0-9a-f]{40}", pin) or resource.get("repoId") != repo
                        or re.fullmatch(r"[0-9a-f]{40}", row["requested"]) and row["requested"] != pin
                        or resource.get("provider") != "huggingface" or row.get("pinned", pin) != pin):
                    raise ModelFailure("HF_MANIFEST_INVALID")
                files = model_files(row, resource["files"])
                resource = dict(resource, files=files, repoKind="model")
                total = sum(f["size"] for f in files)
                base = prepare_shared_asset_root(sftp, root, abort, until, create=True)
                row.update(revision=pin, source=resource["source"], origin="固定版本", totalFiles=len(files),
                           bytes=total, status="downloading", message="核对已缓存文件和剩余空间", completedFiles=0)
                progress(rows)
                log(f"固定版本 {pin}，共 {len(files)} 个文件、{total:,} 字节。正在核验文件缓存和磁盘空间。")

                def space(folder, missing):
                    size = sum(f["size"] - partial(sftp, folder, f)[1] for f in missing)
                    row.update(probe(base, {"space": True}))
                    row["requiredBytes"] = size
                    log(f"复用 {len(files) - len(missing)} 个，缺失 {len(missing)} 个。需 {size:,} 字节，可用 {row['freeBytes']:,} 字节。")
                    progress(rows)
                    if size > row["freeBytes"]:
                        raise ModelFailure("MODEL_DISK_FULL")

                def transfer(item, channel, destination, forward, cancel, limit):
                    name, size = item["path"], item["size"]
                    if size - partial(channel, posixpath.dirname(destination), item)[1] > probe(base, {"space": True})["freeBytes"]:
                        raise ModelFailure("MODEL_DISK_FULL")
                    last = 0
                    def report(stage, count):
                        nonlocal last
                        now = time.monotonic()
                        if now - last < 3 and count != size:
                            return
                        last = now
                        message = f"{stage} · {name} · {count:,} / {size:,} 字节"
                        row.update(currentFile=name, fileBytes=size, transferredBytes=count, message=message)
                        progress(rows)
                        log(message)
                    report("准备下载", 0)
                    return stage_model_file(item, channel, destination, forward, cancel, limit,
                        repo=repo, pin=pin, verify_large=verify_large, report=report, mirror=settings.get("modelMirror", ""))

                def completed(count):
                    row["completedFiles"] = count
                    progress(rows)

                [binding] = stage_resolved_resources(sftp, [resource], project, stage_file=transfer,
                    emit=send, stop=abort, deadline=until, asset_root=root, cache_scope=scope,
                    verify_large=verify_large, file_progress=completed, preflight=space)
                row.update(serverPath=binding["path"], reusedFiles=binding["reusedFiles"], downloadedFiles=binding["downloadedFiles"])
                return binding["path"]

            for row in rows:
                if not _checkpoint(abort, until):
                    return STOPPED
                repo = row["repoId"]
                allowed = policy == "download" or policy == "auto" and settings.get("modelAutoDownload", True)
                row.update(status="checking", message="核对本地模型与版本", autoDownload=allowed)
                progress(rows)

                def log(message, level="info"):
                    _log(send, f"[MODEL] {repo} · {message}", level)

                def load(path):
                    row.update(status="checking", message="正在使用所选环境进行 CPU 离线加载")
                    progress(rows)
                    request = {"components": row["components"], "loaders": row["loaders"]}
                    if row.get("interfaces"):
                        request["interfaces"] = row["interfaces"]
                        log("按已确认的协议执行 CPU 接口测试，不使用实验样本。")
                    receipt = probe(path, request)
                    if not set(row.get("interfaces", [])) <= set(receipt.get("verifiedInterfaces", [])):
                        raise ModelFailure("MODEL_INTERFACE_MISMATCH", "未取得所需接口测试的有效结果。")
                    return receipt

                try:
                    names = "、".join(row.get("aliases", [])) or repo
                    log(f"识别依赖 {names}，仓库 {repo if repo_id(repo) else '待确认'}。自动下载策略 " +
                        ("enabled" if allowed else "disabled") + f"（{policy}）。")
                    if row["issue"] and not (row.get("canResolve") and row.get("manualPath")):
                        raise ModelFailure("MODEL_REVIEW_REQUIRED", row["issue"])
                    pin = row.get("pinned") or row["requested"]
                    resource = by_id.get(row.get("resourceId"))
                    checked = set()
                    failure = ""
                    for path, origin, version in local_models(row, pin):
                        if path in checked:
                            continue
                        checked.add(path)
                        log(f"核验候选 {len(checked)} · {origin} · {path}")
                        if origin == "研究者指定" and re.fullmatch("[0-9a-f]{40}", pin):
                            if resource and resource.get("files"):
                                from resource_cache import _exact_bytes
                                for file in model_files(row, resource["files"]):
                                    target = posixpath.join(path, file["path"])
                                    size = sftp.stat(target).st_size
                                    if size != file.get("size") or not _exact_bytes(sftp, sftp.normalize(target), size, file, abort, until, verify_large):
                                        raise ModelFailure("MODEL_VERSION_MISMATCH", "指定目录与已固定版本不一致。")
                            elif posixpath.basename(path) != pin:
                                raise ModelFailure("MODEL_VERSION_MISMATCH", "指定目录未标明所需提交，请选择对应快照。")
                            version = pin
                        try:
                            receipt = load(path)
                        except (TimeoutError, InterruptedError):
                            raise
                        except (OSError, ValueError) as error:
                            failure = str(error) if isinstance(error, ValueError) else "无法读取模型目录。"
                            log(f"候选核验失败。{failure}", "warning")
                            if isinstance(error, ModelFailure) and error.code in {"MODEL_ENVIRONMENT", "MODEL_INTERFACE_MISMATCH"}:
                                raise
                            if row.get("manualPath"):
                                raise ModelFailure("MODEL_MANUAL_PATH_INVALID", failure + " 请更换或清除指定路径。") from None
                            continue
                        row.update(receipt, serverPath=path, origin=origin, revision=version)
                        if origin == "共享资产":
                            row["catalogPath"] = path
                        break
                    else:
                        log(f"已检查 {len(checked)} 个本地候选，均不可用。")
                        if not repo_id(repo) or "checkpoint" in row["components"]:
                            raise ModelFailure("MODEL_REPOSITORY_UNRESOLVED", "仓库尚未确定，请先核对模型推荐、仓库 ID 或授权的服务器路径。")
                        if not allowed:
                            raise ModelFailure("AUTO_DOWNLOAD_DISABLED", failure + " 本次仅核验本地模型，可点击「下载缺失模型」。")
                        row.pop("catalogPath", None)
                        path = prepare_remote(row, resource, log)
                        origin = "固定版本"
                        log("文件校验完成，正在离线加载所需组件。")
                        row.update(load(path))
                    if origin not in ("研究者指定", "已绑定模型", "共享资产"):
                        row["catalogPath"] = publish_asset(sftp, root, dict(row, kind="model", hubCache=origin == "Hugging Face 缓存"),
                                                          path, send, abort, until)
                    row.update(status="ready", message=row["load"])
                    if row.get("revision"):
                        log(f"固定版本 {row['revision']}。{row['load']}")
                    log(f"离线核验通过，资源绑定成功 · {path}")
                except (TimeoutError, InterruptedError):
                    raise
                except (ValueError, AssetReuseError, OSError, EOFError) as error:
                    reason = str(error) if isinstance(error, (ValueError, AssetReuseError)) else "无法读取或写入模型文件，请核对路径和权限。"
                    code = getattr(error, "code", "MODEL_VERIFICATION_FAILED" if isinstance(error, ValueError) else "MODEL_STORAGE_ERROR")
                    row.update(status="blocked", reasonCode=code, message=reason[:350])
                    log(f"[REASON] {code} · {reason}", "warning")
                progress(rows)
            return rows

    result = _protected_ssh(settings, emit, stop, deadline, operation, "准备并核验实验模型", runs_process=False)
    return None if result == STOPPED else result


def _prepared_media_timing(resources):
    timing = {}
    for row in resources:
        check = row.get("mediaCheck") or {}
        if (check.get("status") == "verified" and check.get("timePolicy") == "clip-at-video-end"
                and check.get("clampedVideos")):
            limits = check.get("cutoffLimits")
            if not isinstance(limits, dict) or len(limits) != check["clampedVideos"]:
                raise DatasetPreparationError("已核验的视频时间清单不完整，请重新准备实验数据。")
            timing[row["id"]] = {"policy": check["timePolicy"], "availableUntilSeconds": limits}
    return timing


def run_generated(settings, design, datasets, emit, stop, budget_seconds, *, environment=None,
                  execution_plan=None, resume=True, prepared_datasets=None, prepared_resources=()) -> int:
    deadline = time.monotonic() + budget_seconds
    if stop.is_set():
        return STOPPED
    design = validate_design(design)
    datasets = validate_datasets(datasets)
    if prepared_datasets is not None:
        prepared_datasets = validate_datasets(prepared_datasets)
        if ([row["name"] for row in prepared_datasets] != [row["name"] for row in datasets]
                or any(not row["source"].startswith("/") for row in prepared_datasets)):
            raise DatasetPreparationError("已准备的数据与本轮数据清单不一致，请重新准备数据。")
    effective = datasets if prepared_datasets is None else prepared_datasets
    resources, input_stages = execution_resource_inputs(effective, prepared_resources)
    media_timing = _prepared_media_timing(prepared_resources)
    inputs = validate_datasets(datasets + resources, limit=16 + RESOURCE_LIMIT)
    shared = len(prepared_resources) - len(resources)
    if shared:
        _log(emit, f"已合并 {shared} 条别名和路径相同的实验输入，保留各步骤的资源绑定。")
    emit({"kind": "phase", "phase": "检查实验启动参数"})
    try:
        plan = validate_execution_plan(execution_plan, inputs)
        if graph := settings.get("dependencyPlan"):
            dependencies.check_code({"dependencyPlan": graph, "executionPlan": plan}, design)
        preflight_execution_plan(design, plan)
    except ValueError as error:
        raise ExecutionPlanError(str(error)) from None
    steps = execution_commands(plan)
    staged = plan["mode"] == "staged"
    event_marker = f"RESEARCH_WORKFLOW_{uuid4().hex} "
    directory, task_id = _project_location(settings)
    attempt = settings.get("attempt")
    if type(attempt) is not int or attempt < 1:
        raise GuidedRunError("研究任务缺少有效的实验轮次。")
    run_name = f"attempt-{attempt}-{uuid4().hex[:12]}"
    variant = str(settings.get("variant") or "primary")
    if not PATH_PART.fullmatch(variant):
        raise GuidedRunError("实验轮次标记格式不正确。")
    verified = settings.get("preparedModels")
    model_targets = model_search_targets(design["files"]) if verified is None else []

    def operation(client, send, abort, until):
        if not _checkpoint(abort, until):
            return STOPPED
        facts = environment or {}
        executable = facts.get("pythonExecutable")
        selected = settings.get("remotePython")
        request = settings.get("gpuRequest") or {}
        if request.get("mode") in ("auto", "specific"):
            candidate = executable if _valid_python_path(executable) and (not selected or selected == executable) else None
            check = GpuCommand(settings, None, send, interpreter=candidate, check=True)
            code = check.result(_stream_ssh(client, check.script, check.receive, abort, until))
            if code != 0:
                return code
        send({"kind": "phase", "phase": "部署生成实验", "guidedStage": "deploy"})
        if not _valid_python_path(executable) or (selected and selected != executable):
            facts = _select_python(settings, client, send, abort, until)
            if facts == STOPPED:
                return STOPPED
            executable = facts["pythonExecutable"]
        send({"kind": "environment", "facts": facts})
        if not _checkpoint(abort, until):
            return STOPPED
        with client.open_sftp() as sftp:
            sftp.get_channel().settimeout(max(0.1, min(12, until - time.monotonic())))
            project_dir, run_dir = _create_run(sftp, directory, task_id, run_name)
            send({"kind": "deployment", "path": run_dir, "projectPath": project_dir})
            run_environment = _run_environment(dict(settings, variant=variant))
            run_environment["RESEARCH_ASSET_ROOT"] = _asset_directory(settings, project_dir)
            route = settings.get("evaluationRoute", "")
            if route:
                run_environment["RESEARCH_EVALUATION_ROUTE"] = route
            bindings = {row["requirementId"]: row["id"] for row in prepared_resources if row.get("requirementId")}
            if bindings:
                run_environment["RESEARCH_RESOURCE_BINDINGS"] = json.dumps(bindings, sort_keys=True)
            media_identity = {}
            if graph:
                runtime = Path(research_steps.__file__).read_text(encoding="utf-8")
                media_identity.update(dependencyPlan=graph, helper=hashlib.sha256(runtime.encode()).hexdigest(),
                                      variant=variant, route=route, bindings=bindings)
            if settings.get("derivedArtifacts"):
                media_identity["derivedArtifacts"] = settings["derivedArtifacts"]
            if frozen := settings.get("frozenProtocol"):
                run_environment["RESEARCH_PROTOCOL"] = json.dumps(
                    frozen["parameters"], ensure_ascii=False, sort_keys=True, separators=(",", ":"))
                run_environment["RESEARCH_PROTOCOL_SHA256"] = frozen["hash"]
                media_identity["protocolHash"] = frozen["hash"]
            if media_timing:
                timing_file = posixpath.join(run_dir, ".research-media-timing.json")
                content = json.dumps(media_timing, ensure_ascii=True, sort_keys=True, separators=(",", ":"))
                _write_sftp(sftp, timing_file, content)
                run_environment["RESEARCH_MEDIA_TIMING_FILE"] = timing_file
                media_identity["mediaTimingHash"] = hashlib.sha256(content.encode("ascii")).hexdigest()
            prepared = effective
            check_datasets = datasets if prepared_datasets is None else []
            model_paths = dict(verified or {})
            files = bind_models(design["files"], model_paths) if verified is not None else design["files"]
            if verified is not None:
                for step in steps:
                    step["arguments"] = bind_arguments(step["arguments"], model_paths)
                run_environment.update(HF_HUB_OFFLINE="1", TRANSFORMERS_OFFLINE="1", HF_DATASETS_OFFLINE="1")
            if check_datasets or model_targets:
                send({"kind": "phase", "phase": ASSET_PREPARATION_PHASE, "guidedStage": "deploy"})
                try:
                    checked, model_candidates = _prepare_inputs(settings, sftp, project_dir, check_datasets,
                                                                model_targets, send, abort, until)
                except TimeoutError as error:
                    raise DatasetPreparationError(str(error) or "准备数据集与模型时已用完本轮时间预算。") from None
                except InterruptedError:
                    if abort.is_set():
                        return STOPPED
                    raise
                if check_datasets:
                    prepared = checked
                if verified is None:
                    files, model_paths = reuse_model_files(files, model_candidates, send)
            if model_paths:
                run_environment["RESEARCH_MODEL_PATHS"] = json.dumps(model_paths, ensure_ascii=False, sort_keys=True)
                revisions = {key: value for key, value in settings.get("preparedModelRevisions", {}).items()
                             if key in model_paths and re.fullmatch(r"[0-9a-f]{40}", value)}
                if revisions:
                    run_environment["RESEARCH_MODEL_REVISIONS"] = json.dumps(revisions, sort_keys=True)
                    media_identity["modelRevisions"] = revisions
                if len(set(model_paths.values())) == 1:
                    run_environment["RESEARCH_MODEL_DIR"] = next(iter(model_paths.values()))
            if not _checkpoint(abort, until):
                return STOPPED
            sftp.get_channel().settimeout(max(0.1, min(12, until - time.monotonic())))
            src = posixpath.join(run_dir, "src")
            sftp.mkdir(src, mode=0o700)
            if graph:
                _write_sftp(sftp, posixpath.join(src, "research_steps.py"), runtime)
            known_dirs = {src}
            for file in files:
                if not _checkpoint(abort, until):
                    return STOPPED
                parts = file["path"].split("/")
                parent = src
                for part in parts[:-1]:
                    parent = posixpath.join(parent, part)
                    if parent not in known_dirs:
                        sftp.mkdir(parent, mode=0o700)
                        known_dirs.add(parent)
                _write_sftp(sftp, posixpath.join(parent, parts[-1]), file["content"])
            if not _checkpoint(abort, until):
                return STOPPED
            identity = json.dumps({"files": files, "requirements": design["requirements"], "datasets": inputs,
                                   "plan": plan, "python": [executable, facts.get("pythonVersion")],
                                   "device": request, "models": model_paths, **media_identity},
                                  ensure_ascii=False, sort_keys=True, separators=(",", ":"))
            workflow = {"plan": plan, "steps": steps, "resume": bool(resume), "eventMarker": event_marker,
                        "identity": hashlib.sha256(identity.encode("utf-8")).hexdigest(),
                        "modelPaths": sorted(set(model_paths.values()))}
            if settings.get("derivedArtifacts"):
                workflow["derivedArtifacts"] = settings["derivedArtifacts"]
            if graph:
                workflow["dependencyPlan"] = graph
            if staged:
                common = json.dumps({"files": files, "requirements": design["requirements"],
                                     "python": [executable, facts.get("pythonVersion")], "device": request,
                                     "models": model_paths, "evaluationRoute": route, **media_identity},
                                    ensure_ascii=False, sort_keys=True, separators=(",", ":"))
                workflow["commonIdentity"] = hashlib.sha256(common.encode("utf-8")).hexdigest()
                workflow["inputStages"] = input_stages
            config = {"requirements": design["requirements"], "datasets": prepared + resources, "runEnvironment": run_environment,
                      "workflow": workflow}
            _write_sftp(sftp, posixpath.join(run_dir, ".research-launcher.py"), _LAUNCHER)
            _write_sftp(sftp, posixpath.join(run_dir, ".research-config.json"),
                        json.dumps(config, ensure_ascii=False, separators=(",", ":")))
        _log(send, f"已上传实验源文件至 {run_dir}。")
        send({"kind": "phase", "phase": "准备远程依赖与本轮数据链接", "guidedStage": "deploy"})
        if not _checkpoint(abort, until):
            return STOPPED
        available = until - time.monotonic()
        launcher = posixpath.join(run_dir, ".research-launcher.py")
        command = ("unset PYTHONHOME PYTHONPATH; export PYTHONIOENCODING=utf-8; exec " + shlex.join(
            [executable, "-B", "-u", launcher, f"{math.floor(available * 1000) / 1000:.3f}"]
        ))
        started = False
        reused_run = finished = False
        current_step = workflow_error = blocked_inputs = ""
        internal = {n["alias"] for n in graph["nodes"]} if graph else set()
        internal_error = pilot_passed = False

        def receive(event):
            nonlocal started, reused_run, finished, current_step, workflow_error, blocked_inputs
            nonlocal internal_error, pilot_passed
            kind = event.get("kind")
            if kind == "log":
                message = event.get("message", "")
                if message.startswith("Experiment blocked:"):
                    detail = message.partition(":")[2].strip()[:RESOURCE_BLOCKER_LIMIT]
                    if internal:
                        parsed = parse_resource_blocker(detail)
                        needs = parsed["requirements"]
                        if (needs and not parsed["routes"] and all(
                                r.get("alias") in internal and r["role"] in {"events", "data"}
                                and not r.get("annotation") for r in needs)):
                            internal_error = True
                            send({"kind": "log", "level": "warning", "message":
                                  "DependencyError: 生成代码将计划内产物误报为外部输入，请检查生成顺序。" + detail})
                            return
                    blocked_inputs = detail
                if message == RUN_MARKER:
                    if not started:
                        started = True
                        send({"kind": "phase", "phase": "运行生成实验", "guidedStage": "run"})
                    return
                if message.startswith(event_marker):
                    try:
                        packet = json.loads(message[len(event_marker):])
                    except ValueError:
                        return
                    if not isinstance(packet, dict):
                        return
                    if isinstance(packet.get("dependency"), dict):
                        dep = packet["dependency"]
                        if dep.get("alias") == "@pilot" and dep.get("status") == "passed":
                            pilot_passed = True
                        send({"kind": "dependency", "alias": dep.get("alias"), "status": dep.get("status"),
                              "count": dep.get("count"), "stage": dep.get("stage")})
                        if dep.get("alias") == "@pilot" and dep.get("status") == "running":
                            send({"kind": "phase", "phase": "小样本预实验", "guidedStage": "deploy"})
                        if dep.get("alias") == "@pilot" and dep.get("status") == "failed":
                            current_step = dep.get("stage") or "run"
                        return
                    if packet.get("outputPath") == posixpath.join(run_dir, "output"):
                        send({"kind": "deployment", "outputPath": packet["outputPath"]})
                        return
                    if isinstance(packet.get("error"), str):
                        workflow_error = packet["error"][:500]
                        return
                    step, state = packet.get("step"), packet.get("state")
                    if step in ("freeze", "run", "report") and state in ("running", "completed", "reused", "failed"):
                        current_step = step
                        reused_run |= step == "run" and state == "reused"
                        finished |= step == "report" and state == "completed"
                        send({"kind": "execution_step", "step": step, "state": state,
                              "exitCode": packet.get("exitCode")})
                    return
            if current_step == "freeze" and kind in ("metric", "progress"):
                return
            send(event)

        job = GpuCommand(settings, command, receive, interpreter=executable)
        code = job.result(_stream_ssh(client, job.script, job.receive, abort, until))
        if code == 124:
            raise TimeoutError("远程运行已达到本轮时间上限。")
        if code > 0 and blocked_inputs:
            send({"kind": "execution_blocked", "message": blocked_inputs, "step": current_step or "run"})
        elif internal_error and code in (0, 69):
            return 1
        if code != 0 and workflow_error:
            raise ExecutionPlanError(workflow_error)
        if code == 0 and graph and not pilot_passed:
            raise GuidedRunError("未收到预实验通过记录，无法确认正式运行。")
        if code == 0 and (not (started or reused_run) or (staged and not finished)):
            raise GuidedRunError("远程启动程序未确认实验开始。请查看远程日志。")
        return code

    return _protected_ssh(settings, emit, stop, deadline, operation, "生成实验部署")
