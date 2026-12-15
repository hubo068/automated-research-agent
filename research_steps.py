"""Platform runtime shipped with generated experiments. Standard library only."""
import hashlib
import json
import os
from pathlib import Path
import re
import stat
from uuid import uuid4


class DependencyError(ValueError):
    pass


def _directory(path):
    path.mkdir(mode=0o700, exist_ok=True)
    if not stat.S_ISDIR(path.lstat().st_mode):
        raise DependencyError("派生产物目录不能是链接。")
    return path


def _atomic(path, data):
    temporary = path.with_name(".tmp-" + uuid4().hex)
    try:
        with temporary.open("xb") as out:
            out.write(data)
        temporary.replace(path)
    finally:
        temporary.unlink(missing_ok=True)


def _json(value):
    return json.dumps(value, sort_keys=True, allow_nan=False, ensure_ascii=False, separators=(",", ":")).encode("utf8")


def _metadata(path):
    info = path.lstat()
    if not stat.S_ISREG(info.st_mode) or not 0 < info.st_size <= 16 * 1024 ** 2:
        raise DependencyError("步骤记录损坏。")
    return json.loads(path.read_bytes())


def _digest(path, copy_to=None):
    if not stat.S_ISREG(path.lstat().st_mode):
        raise DependencyError("产物须为普通文件。")
    digest = hashlib.sha256()
    with path.open("rb") as source:
        for block in iter(lambda: source.read(1024 * 1024), b""):
            digest.update(block)
            if copy_to is not None:
                copy_to.write(block)
    return digest.hexdigest()


def _cfg():
    return json.loads(os.environ["RESEARCH_STEPS"])


def _receipts(output):
    return _directory(output / ".step-receipts")


def sample(rows, group_key=None):
    """Select real cases at the first input boundary. Full runs are never truncated."""
    cfg = _cfg()
    if cfg["stage"] != cfg["first"]:
        raise DependencyError("只在最早的样本入口进行分组，后续阶段须复用冻结清单。")
    if not cfg["pilot"]:
        return rows
    # Keep temporal order while representing several groups even for sorted inputs.
    groups = {}
    limit = cfg["pilot"]["samples"]
    for index, row in enumerate(rows):
        group = _json(group_key(row)) if group_key else b"all"
        if group in groups or len(groups) < cfg["pilot"]["groups"]:
            bucket = groups.setdefault(group, [])
            if len(bucket) < limit:
                bucket.append((index, row))
        if ((len(groups) == cfg["pilot"]["groups"] or not group_key)
                and all(len(bucket) >= limit for bucket in groups.values())):
            break
        if index >= 4999:
            break
    picked = [bucket[i] for i in range(limit) for bucket in groups.values() if i < len(bucket)]
    chosen = [row for _, row in sorted(picked[:limit])]
    if not chosen:
        raise DependencyError("没有可用于预实验的真实样本。")
    receipt = _receipts(Path(cfg["output"])) / "@sample"
    with receipt.open("xb") as stream:
        stream.write(_json(dict(count=len(chosen), groups=len(groups))))
    return chosen


def _lookup(alias):
    if isinstance(alias, str) and re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,63}", alias):
        for node in _cfg()["nodes"]:
            if node["alias"] == alias:
                return node
    raise DependencyError(f"未声明的内部依赖 {alias}。")


_initialized = set()


def _start(alias, delivery):
    cfg = _cfg()
    node = _lookup(alias)
    if node["delivery"] != delivery or node["stage"] != cfg["stage"]:
        raise DependencyError(f"{alias} 应在 {node['stage']} 阶段按 {node['delivery']} 初始化。")
    output = Path(cfg["output"])
    receipts = _receipts(output)
    if cfg["pilot"] and not (receipts / "@sample").is_file():
        raise DependencyError("请先用 research_steps.sample 选择真实样本。")
    dependencies, states = {}, set()
    by_name = {n["alias"]: n for n in cfg["nodes"]}
    for name in node["inputs"]:
        parent = by_name.get(name)
        if parent and parent["delivery"] == "state":
            if cfg["stage"] != "run" or parent["stage"] != "run":
                raise DependencyError(f"{alias} 无法跨阶段读取内存状态 {name}。")
            states.add(name)
        elif parent:
            try:
                dependencies[name] = _metadata(receipts / name)["digest"]
            except (OSError, ValueError, KeyError) as exc:
                raise DependencyError(f"{alias} 缺少上游步骤 {name}。") from exc
    return cfg, output, receipts / alias, dependencies, states


def _check_states(output, names):
    missing = sorted(n for n in names if (output, n) not in _initialized)
    if missing:
        raise DependencyError("当前进程尚未初始化所需状态 " + "、".join(missing))


def state(alias, factory):
    """Always construct a new in-process instance. Never restore memory from another group."""
    _, output, receipt, _, parents = _start(alias, "state")
    _check_states(output, parents)
    instance = factory()
    if instance is None:
        raise DependencyError(f"{alias} 的初始化函数没有返回状态。")
    if not receipt.exists():
        _atomic(receipt, _json(dict(status="initialized", digest="state", count=0)))
    _initialized.add((output, alias))
    return instance


def _filename(name):
    if not isinstance(name, str) or not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,159}", name):
        raise DependencyError("请为附件指定不含目录的文件名。")
    return name


_builds = {}


def attachment(alias, filename, data):
    if alias not in _builds or not isinstance(data, bytes) or not data:
        raise DependencyError("仅允许在本节点生成回调内保存非空附件。")
    base, files = _builds[alias]
    name = _filename(filename)
    if name in files:
        raise DependencyError("同一步骤中的附件名重复。")
    dest = _directory(base / (alias + ".files")) / name
    _atomic(dest, data)
    files[name] = hashlib.sha256(data).hexdigest()
    return dest.relative_to(base.parent).as_posix()


def _copy(source, dest, alias, record):
    def transfer(src, dst, expected):
        tmp = dst.with_name(".part-" + uuid4().hex)
        try:
            with tmp.open("xb") as stream:
                if _digest(src, stream) != expected:
                    raise DependencyError("缓存文件校验失败。")
            tmp.replace(dst)
        finally:
            tmp.unlink(missing_ok=True)

    name = alias + ".jsonl"
    transfer(source / name, dest / name, record["sha256"])
    files = record["files"]
    if files:
        src = source / (alias + ".files")
        if not stat.S_ISDIR(src.lstat().st_mode):
            raise DependencyError("附件目录不安全。")
        dst = _directory(dest / (alias + ".files"))
        for key, value in files.items():
            transfer(src / _filename(key), dst / key, value)


def _identity(record):
    return hashlib.sha256(_json([record[k] for k in ("key", "sha256", "files", "count")])).hexdigest()


def produce(alias, builder):
    cfg, output, receipt, parents, states = _start(alias, "derive")
    if receipt.exists() or alias in _builds:
        raise DependencyError(f"{alias} 在同一轮只能生成一次。")
    base = _directory(output / "derived")
    target = base / (alias + ".jsonl")
    key = hashlib.sha256(_json([alias, parents, cfg.get("manifestHash", "")])).hexdigest()
    cache = None
    # A prior receipt cannot stand in for the current in-memory computation.
    if not states and not cfg["pilot"] and cfg.get("cache"):
        try:
            cache = _directory(_directory(Path(cfg["cache"])) / key)
            if cfg.get("resume"):
                record = _metadata(cache / "current.json")
                if (not isinstance(record, dict) or not re.fullmatch("[0-9a-f]{32}", record["version"])
                        or record["key"] != key or record["digest"] != _identity(record)
                        or not isinstance(record["files"], dict) or not record["count"] > 0):
                    raise DependencyError("缓存记录失效。")
                source = cache / record["version"]
                if not stat.S_ISDIR(source.lstat().st_mode):
                    raise DependencyError("缓存目录无效。")
                _copy(source, base, alias, record)
                _atomic(receipt, _json(dict(record, status="reused")))
                return target
        except (OSError, ValueError, TypeError, KeyError, RecursionError):
            pass  # Incomplete or stale checkpoints are always recomputed.

    temporary = base / (".writing-" + uuid4().hex)
    files = {}
    _builds[alias] = base, files
    count, digest = 0, hashlib.sha256()
    try:
        with temporary.open("xb") as stream:
            for row in builder():
                if not isinstance(row, dict) or not row:
                    raise DependencyError(f"{alias} 每行须为非空字典。")
                line = _json(row) + b"\n"
                if len(line) > 4 * 1024 * 1024:
                    raise DependencyError(f"{alias} 单行超过 4 MB，请用 attachment 保存大文件。")
                stream.write(line)
                digest.update(line)
                count += 1
        if not count:
            raise DependencyError(f"{alias} 没有生成任何记录。")
        _check_states(output, states)
        temporary.replace(target)
    finally:
        _builds.pop(alias, None)
        temporary.unlink(missing_ok=True)
    record = dict(status="built", count=count, key=key, sha256=digest.hexdigest(), files=files, version=uuid4().hex)
    record["digest"] = _identity(record)
    if cache:
        try:
            # Publish a generation only after all files were verified. Readers see a complete snapshot.
            version = _directory(cache / record["version"])
            _copy(base, version, alias, record)
            _atomic(cache / "current.json", _json(record))
        except (OSError, ValueError):
            print(f"无法写入 {alias} 续跑缓存，保留本轮产物。", flush=True)
    _atomic(receipt, _json(record))
    return target


def read(alias):
    node = _lookup(alias)
    for consumer in _builds:
        if alias not in _lookup(consumer)["inputs"]:
            raise DependencyError(f"{consumer} 读取了未声明的上游节点 {alias}。")
    base = Path(_cfg()["output"])
    if node["delivery"] != "derive" or not (_receipts(base) / alias).is_file():
        raise DependencyError(f"请先生成文件节点 {alias}。")
    dest = _directory(base / "derived") / (alias + ".jsonl")
    if not stat.S_ISREG(dest.lstat().st_mode):
        raise DependencyError("派生文件不能为链接。")
    with dest.open(encoding="utf8") as stream:
        for line in stream:
            yield json.loads(line)
