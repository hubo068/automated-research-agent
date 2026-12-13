"""Source binding and local execution for a reviewed paper reproduction adapter."""

import hashlib
import importlib.util
import json
import math
import platform
import re
import shutil
import sys
from numbers import Real
from pathlib import Path
from time import monotonic
from urllib.parse import quote


MAX_ASSET_BYTES = 16 * 1024 * 1024
MAX_REPO_BYTES = 512 * 1024
MAX_SOURCE_CHARS = 60_000
_FILENAME = re.compile(r"[A-Za-z0-9_-][A-Za-z0-9_.-]{0,127}\Z")
_RESERVED = re.compile(r"(?:con|prn|aux|nul|com[0-9]|lpt[0-9])(?:\..*)?\Z", re.I)
_SHA256 = re.compile(r"[a-f0-9]{64}\Z")


def _digest(contents):
    return hashlib.sha256(contents).hexdigest()


def _json_bytes(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True, allow_nan=False).encode("utf-8")


def _filename(name):
    return (isinstance(name, str) and _FILENAME.fullmatch(name)
            and not _RESERVED.fullmatch(name) and not name.endswith("."))


def repository_paths(value, mode):
    if not isinstance(value, list) or len(value) > 10:
        raise ValueError("请选择最多 10 个仓库文件。")
    if value and mode != "github":
        raise ValueError("仅论文入口不能绑定仓库实现文件。")
    seen = set()
    for path in value:
        if (not isinstance(path, str) or len(path) > 220 or not all(_filename(part) for part in path.split("/"))
                or path.casefold() in seen or any(
                    path.casefold().startswith(other + "/") or other.startswith(path.casefold() + "/")
                    for other in seen)):
            raise ValueError("仓库文件须为互不冲突的相对文件路径。")
        seen.add(path.casefold())
    return list(value)


def repository_url(state, path):
    return (f"https://raw.githubusercontent.com/{state['repository'].rstrip('/').split('github.com/', 1)[1]}/"
            f"{state['revision']}/{quote(path)}")


def validate_adapter(state, body):
    from dataset_transfer import validate_public_dataset_url
    from paper_reproduction import adapter_source

    source = body.get("source")
    if not isinstance(source, str) or not source.strip() or len(source) > MAX_SOURCE_CHARS:
        raise ValueError("请输入有效的 Python 实验适配器，最多 60,000 字符。")
    code = adapter_source(source)
    try:
        compile(source, "adapter.py", "exec")
    except SyntaxError as error:
        raise ValueError(f"适配器语法错误。第 {error.lineno} 行：{error.msg}。") from None
    paths = repository_paths(body.get("repoFiles", []), state["mode"])
    if state["mode"] == "github" and not paths:
        raise ValueError("GitHub 入口须绑定至少一个在固定提交中的源码文件。")
    assets = body.get("assets", [])
    if not isinstance(assets, list) or len(assets) > 8:
        raise ValueError("请提供最多 8 个公开数据文件。")
    checked = []
    names = {}
    for item in assets:
        if not isinstance(item, dict):
            raise ValueError("公开数据文件格式无效。")
        name, phase = item.get("name"), item.get("phase", "shared")
        if not _filename(name) or phase not in ("shared", "validation", "formal"):
            raise ValueError("数据文件须使用有效文件名及共享、验证或正式评估阶段。")
        previous = names.setdefault(name.casefold(), set())
        if phase in previous or "shared" in previous or (phase == "shared" and previous):
            raise ValueError("同一运行阶段的数据文件名必须唯一。")
        previous.add(phase)
        url = item.get("url")
        parsed = validate_public_dataset_url(url)
        if parsed.port not in (None, 443):
            raise ValueError("公开数据地址须使用 HTTPS 默认端口。")
        checksum = item.get("sha256") or ""
        if not isinstance(checksum, str) or (checksum and not _SHA256.fullmatch(checksum.lower())):
            raise ValueError("数据 SHA-256 须为 64 位十六进制值。")
        checked.append({"name": name, "url": url, "phase": phase, "sha256": checksum.lower()})
    adapter = {**code, "repoFiles": paths, "assets": checked}
    return {**adapter, "configurationSha256": _digest(_json_bytes(adapter))}


def prepare_inputs(state, storage, emit, stop, deadline):
    from dataset_transfer import read_public_resource

    adapter = state["adapter"]
    source_binding = {"adapterSha256": adapter["sha256"], "configurationSha256": adapter["configurationSha256"],
                      "repository": state.get("repository", ""),
                      "revision": state.get("revision", "")}
    cache = storage / "inputs" / _digest(_json_bytes(source_binding))
    cache.mkdir(parents=True, exist_ok=True)
    manifest = cache / "manifest.json"
    descriptors = [{"path": f"repo/{path}", "phase": "shared", "url": repository_url(state, path)}
                   for path in adapter["repoFiles"]]
    descriptors.extend({"path": f"assets/{row['name']}", "phase": row["phase"], "url": row["url"],
                        "expectedSha256": row["sha256"]} for row in adapter["assets"])
    if manifest.is_file():
        binding = json.loads(manifest.read_bytes())
        if (any(binding.get(key) != value for key, value in source_binding.items())
                or len(binding["files"]) != len(descriptors)):
            raise ValueError("输入清单与适配器绑定不一致，请检查运行记录。")
        for record, spec in zip(binding["files"], descriptors):
            if any(record.get(key) != value for key, value in spec.items()):
                raise ValueError("输入清单与声明的文件不一致。")
    else:
        if state.get("frozen"):
            raise ValueError("冻结的输入清单已丢失，须重新准备验证方案。")
        files = []
        for index, item in enumerate(descriptors):
            limit = MAX_REPO_BYTES if item["path"].startswith("repo/") else MAX_ASSET_BYTES
            emit({"kind": "log", "message": f"准备公开输入 {item['path']}"})
            contents = read_public_resource(item["url"], stop=stop, deadline=min(deadline, monotonic() + 40),
                                            max_bytes=limit)
            if contents.lstrip().lower().startswith((b"<!doctype html", b"<html", b"version https://git-lfs")) and not item["path"].endswith(".html"):
                raise ValueError(f"{item['path']} 返回网页或 Git LFS 指针，请使用实际文件。")
            digest = _digest(contents)
            if not contents or (item.get("expectedSha256") and digest != item["expectedSha256"]):
                raise ValueError(f"{item['path']} 为空或 SHA-256 与声明不符。")
            (cache / f"{index}.bin").write_bytes(contents)
            files.append({**item, "sha256": digest, "size": len(contents)})
        binding = {**source_binding, "files": files,
                   "runtime": {"python": platform.python_version(), "platform": platform.system()}}
        pending = cache / "manifest.tmp"
        pending.write_bytes(_json_bytes(binding))
        pending.replace(manifest)
    if binding["runtime"] != {"python": platform.python_version(), "platform": platform.system()}:
        raise ValueError("当前 Python 版本或操作系统与验证环境不一致。")
    for index, item in enumerate(binding["files"]):
        file = cache / f"{index}.bin"
        if not file.is_file() or _digest(file.read_bytes()) != item["sha256"]:
            raise ValueError(f"已固定的输入文件损坏或发生变化。{item['path']}")
    return cache, binding


def execute_trials(state, phase, trials, cache, binding, directory, emit, stop, deadline):
    from runner import STOPPED, run_reviewed_local_argv

    directory.mkdir(parents=True, exist_ok=False)
    for index, item in enumerate(binding["files"]):
        if item["phase"] in ("shared", phase):
            path = directory / item["path"]
            path.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(cache / f"{index}.bin", path)
    (directory / "adapter.py").write_text(state["adapter"]["source"], encoding="utf-8")
    visible_binding = dict(binding, files=[item for item in binding["files"] if item["phase"] in ("shared", phase)])
    (directory / "run.json").write_bytes(_json_bytes({"phase": phase, "trials": trials,
                                                        "metric": state["metric"], "binding": visible_binding}))
    argv = [sys.executable, "-X", "utf8", "-I", "-B", "-u", str(Path(__file__).resolve()), "--trials"]
    code = run_reviewed_local_argv({"codeDir": str(directory)}, argv, emit, stop, deadline)
    if code == STOPPED or stop.is_set():
        return None
    if code:
        raise RuntimeError(f"实验适配器退出码 {code}。请检查运行日志及失败前的逐次记录。")
    output = directory / "results.jsonl"
    rows = [json.loads(line) for line in output.read_bytes().splitlines()]
    if [row.get("trialId") for row in rows] != [trial["id"] for trial in trials]:
        raise ValueError("运行结果与已登记的试验矩阵不一致。")
    return rows


def _run_trial_file():
    spec = json.loads(Path("run.json").read_bytes())
    root = Path.cwd()
    sys.path[:0] = [str(root), str(root / "repo")]
    loader = importlib.util.spec_from_file_location("reproduction_adapter", root / "adapter.py")
    module = importlib.util.module_from_spec(loader)
    sys.modules[loader.name] = module
    loader.loader.exec_module(module)
    with Path("results.jsonl").open("x", encoding="utf-8") as output:
        for index, trial in enumerate(spec["trials"], 1):
            print(f"运行 {trial['id']}（{index}/{len(spec['trials'])}）", flush=True)
            values = module.run_trial(trial["config"], trial["seed"], trial["split"], spec["phase"])
            if not isinstance(values, dict):
                raise ValueError("run_trial 须返回 method 和 baseline 数值。")
            row = {"trialId": trial["id"]}
            for name in ("method", "baseline"):
                value = values.get(name)
                if isinstance(value, bool) or not isinstance(value, Real) or not math.isfinite(value):
                    raise ValueError(f"{name} 须为有限数值。")
                row[name] = float(value)
            output.write(json.dumps(row, allow_nan=False) + "\n")
            output.flush()
            print("METRIC " + json.dumps({"name": spec["metric"], "value": row["method"], "step": index,
                                          "progress": index * 100 / len(spec["trials"])}), flush=True)


if __name__ == "__main__" and sys.argv[1:] == ["--trials"]:
    _run_trial_file()
