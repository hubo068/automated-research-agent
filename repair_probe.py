"""Trusted, standalone SSH helper. Inspection never executes experiment code or creates files."""

import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import stat
import sys
import tempfile
import time


class Refused(ValueError):
    pass


def require(condition, reason):
    if not condition:
        raise Refused(reason)


def plain_folder(path):
    return path.is_dir() and path.resolve(strict=True) == path


def open_regular(path):
    require(path.resolve(strict=True) == path, "LINK_TARGET_CHANGED")
    fd = os.open(path, os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_NONBLOCK", 0))
    handle = os.fdopen(fd, "rb")
    if not stat.S_ISREG(os.fstat(fd).st_mode):
        handle.close()
        raise Refused("NOT_REGULAR_FILE")
    return handle


def read_small(path, limit=4_000_000):
    with open_regular(path) as stream:
        data = stream.read(limit + 1)
        require(len(data) <= limit, "METADATA_TOO_LARGE")
        return data


def sha(value):
    return hashlib.sha256(value.encode("utf-8")).hexdigest()


def deployment(request):
    """Only accept the recorded attempt, or one unambiguous deployment of the same attempt."""
    code = Path(request["codeDir"]).expanduser().resolve(strict=True)
    task_id = request["taskId"]
    require(re.fullmatch("[a-f0-9]{32}", task_id), "TASK_MISMATCH")
    projects = []
    legacy = code / ("research-" + task_id)
    if legacy.exists():
        require(plain_folder(legacy), "TASK_MISMATCH")
        projects.append(legacy)
    else:
        for n in (12, 20, 32):
            project = code / ("r-" + task_id[:n])
            if plain_folder(project) and read_small(project / ".research-task-id", 64) == task_id.encode():
                projects.append(project)
    require(len(projects) == 1, "TASK_MISMATCH")
    project = projects[0]
    pattern = r"attempt-" + str(int(request["attempt"])) + "-[0-9a-f]{12}"
    name = request.get("run")
    if not name:
        choices = [p.name for p in project.iterdir() if re.fullmatch(pattern, p.name)]
        require(len(choices) == 1, "DEPLOYMENT_AMBIGUOUS")
        name = choices[0]
    require(re.fullmatch(pattern, name), "ATTEMPT_MISMATCH")
    run = project / name
    require(plain_folder(run) and plain_folder(run / "src"), "DEPLOYMENT_MISSING")
    config = json.loads(read_small(run / ".research-config.json"))
    for filename, expected in request["sources"].items():
        path = run / "src" / filename
        require(".." not in Path(filename).parts and (run / "src") in path.parents, "SOURCE_MISMATCH")
        require(hashlib.sha256(read_small(path, 256000)).hexdigest() == expected, "SOURCE_MISMATCH")
    return run, config


def cache_targets(folder, assets, repo, pin):
    # resource_cache._publish_view hashes the provider, repository, exact revision,
    # sorted file-to-blob mapping and list of copied files. Models use no copies.
    cache = assets / ".research-resource-cache"
    store = cache / "files"
    require(folder.parent == cache and plain_folder(store) and plain_folder(folder), "UNTRUSTED_VIEW")
    match = re.fullmatch(r"view-([0-9a-f]{64})(?:\.verified)?", folder.name)
    require(match and re.fullmatch("[0-9a-f]{40}", pin), "UNTRUSTED_VIEW")
    targets = {}
    for item in folder.iterdir():
        require(
            len(targets) < 500
            and re.fullmatch(
                r"[A-Za-z0-9_][A-Za-z0-9_.-]*\.(?:safetensors|json|txt|model|tiktoken|jinja|yaml|yml)", item.name
            ),
            "UNEXPECTED_MEMBER",
        )
        require(item.is_symlink(), "UNEXPECTED_MEMBER")
        raw = os.readlink(item)
        target = Path(raw)
        # Windows readlink returns the extended-length substitute name. Accept
        # that spelling only for the exact expected blob, never a resolved alias.
        if os.name == "nt" and raw == "\\\\?\\" + str(store / target.name):
            target = store / target.name
        require(
            target.parent == store and re.fullmatch(r"[0-9a-f]{64}(?:\.verified)?", target.name), "EXTERNAL_TARGET"
        )
        require(
            target.resolve(strict=True) == target and stat.S_ISREG(target.lstat().st_mode), "LINK_TARGET_CHANGED"
        )
        targets[item.name] = str(target)
    identity = json.dumps(
        ["huggingface", repo, pin, sorted(targets.items()), []], ensure_ascii=False, separators=(",", ":")
    )
    require(sha(identity) == match[1], "VIEW_MANIFEST_MISMATCH")
    return targets


def check_layout(row, assets, paths, pins, datasets, result):
    alias, repo, pin = row["alias"], row["repo"], row["pin"]
    root = Path(row["path"])
    result.update(
        aliasMatches=paths.get(alias) == str(root),
        repoMatches=paths.get(repo) == str(root),
        pinMatches=pins.get(alias) == pin and pins.get(repo) == pin and bool(pin),
        inputMatches=all(item.get("source") == str(root) for item in datasets if item.get("name") == alias),
        inputMounted=any(item.get("name") == alias for item in datasets),
    )
    require(result["aliasMatches"] and result["repoMatches"] and result["inputMatches"], "BINDING_MISMATCH")
    require(result["pinMatches"] or (not pin and not pins), "REVISION_MISMATCH")
    require(assets in root.parents and plain_folder(root), "UNTRUSTED_ROOT")
    result["directory"] = True
    managed = root.parent == assets / ".research-resource-cache" and root.name.startswith("view-")
    targets = cache_targets(root, assets, repo, pin) if managed else {}
    result["viewVerified"] = managed

    def member(name):
        path = Path(targets[name]) if managed else root / name
        require(path.resolve(strict=True) == path and path.is_file(), "EXTERNAL_TARGET")
        return path

    cfg = member("config.json")
    result["configInside"] = root in cfg.parents
    result["configObject"] = isinstance(json.loads(read_small(cfg, 32_000_000)), dict)
    require(result["configObject"], "CONFIG_INVALID")
    weights = sorted(p.name for p in root.glob("*.safetensors"))
    result["weights"] = len(weights)
    require(0 < len(weights) <= 500 and (not row.get("count") or len(weights) == row["count"]), "WEIGHT_COUNT")
    outside = 0
    for name in weights:
        path = member(name)
        outside += int(root not in path.parents)
        with open_regular(path) as stream:
            size = os.fstat(stream.fileno()).st_size
            require(0 < int.from_bytes(stream.read(8), "little") < size - 8, "WEIGHT_HEADER")
    result["weightsOutside"] = outside
    index = "model.safetensors.index.json"
    if (root / index).exists():
        mapping = json.loads(read_small(member(index), 32_000_000))["weight_map"]
        require(isinstance(mapping, dict) and set(mapping.values()) == set(weights), "INDEX_MISMATCH")
    else:
        require(weights == ["model.safetensors"], "INDEX_MISMATCH")
    result["indexMatches"] = True
    result["finding"] = (
        "CACHE_LINK_OUTSIDE_MODEL_DIR"
        if managed and (outside or not result["configInside"])
        else "NO_LAYOUT_CONFLICT"
    )
    return targets


def inspect(request):
    info = {"sourceMatches": False, "models": {}, "python": list(sys.version_info[:3])}
    plans = {}
    try:
        run, config = deployment(request)
        info.update(sourceMatches=True, run=run.name)
        env = config["runEnvironment"]
        paths = json.loads(env.get("RESEARCH_MODEL_PATHS", "{}"))
        pins = json.loads(env.get("RESEARCH_MODEL_REVISIONS", "{}"))
        assets = (
            Path(request["assets"] or run.parent.parent / "assets").resolve(strict=True)
            if request["models"]
            else None
        )
        if assets:
            require(env.get("RESEARCH_ASSET_ROOT") == str(assets), "ASSET_ROOT_CHANGED")
        for row in request["models"]:
            entry = info["models"][row["alias"]] = {}
            try:
                targets = check_layout(row, assets, paths, pins, config["datasets"], entry)
                if targets:
                    plans[row["path"]] = targets
            except Refused as exc:
                entry["finding"] = str(exc)
            except Exception as exc:
                entry.update(finding="INSPECTION_FAILED", exception=type(exc).__name__)
    except Refused as exc:
        info["error"] = str(exc)
    except Exception as exc:
        info["error"] = type(exc).__name__
    return info, plans


def verify_blob(stream, key, until):
    # Match the content-addressed cache keys in resource_cache._file_key.
    size = os.fstat(stream.fileno()).st_size
    sha256 = hashlib.sha256()
    git = hashlib.sha1(("blob " + str(size) + "\0").encode()) if size <= 32_000_000 else None
    for block in iter(lambda: stream.read(4 * 1024 * 1024), b""):
        require(time.monotonic() < until, "DEADLINE")
        sha256.update(block)
        if git:
            git.update(block)
    hashes = {sha("sha256:" + sha256.hexdigest())}
    if git:
        hashes.add(sha("git-sha1:" + git.hexdigest()))
        hashes.add(sha("sha256:" + sha256.hexdigest() + ":git-sha1:" + git.hexdigest()))
    require(key.split(".")[0] in hashes, "CONTENT_MISMATCH")


def clone(src, dst, until):
    # Hard links would let experiment writes modify the shared cache.
    with open_regular(src) as original, dst.open("xb") as output:
        try:
            import fcntl

            fcntl.ioctl(output.fileno(), 0x40049409, original.fileno())  # Linux FICLONE
        except (ImportError, OSError):
            size = os.fstat(original.fileno()).st_size
            require(shutil.disk_usage(dst.parent).free >= size + 512 * 1024 * 1024, "LOW_DISK")
            for block in iter(lambda: original.read(4 * 1024 * 1024), b""):
                require(time.monotonic() < until, "DEADLINE")
                output.write(block)


def materialize(path, targets, until):
    folder = Path(path)
    destination = folder.with_name("strict-" + folder.name[5:])

    def verify(directory):
        require(
            plain_folder(directory) and {p.name for p in directory.iterdir()} == set(targets), "UNSAFE_DESTINATION"
        )
        for name, target in targets.items():
            with open_regular(directory / name) as stream:
                st = os.fstat(stream.fileno())
                require(st.st_nlink == 1, "UNSAFE_DESTINATION")
                verify_blob(stream, Path(target).name, until)

    if destination.exists() or destination.is_symlink():
        verify(destination)
        return "reused"
    temp = Path(tempfile.mkdtemp(prefix=".strict-", dir=folder.parent))
    try:
        for name, target in targets.items():
            require(time.monotonic() < until, "DEADLINE")
            clone(Path(target), temp / name, until)
        verify(temp)
        require(not os.path.lexists(destination), "DESTINATION_CHANGED")
        temp.rename(destination)
    finally:
        if temp.exists():
            shutil.rmtree(temp)
    return "created"


def execute(request):
    until = time.monotonic() + float(request["seconds"])
    info, plans = inspect(request)
    if request.get("publish"):
        require(info == request["publish"] and not info.get("error") and info["sourceMatches"], "EVIDENCE_CHANGED")
        require(
            plans
            and all(
                r["finding"] in {"CACHE_LINK_OUTSIDE_MODEL_DIR", "NO_LAYOUT_CONFLICT"}
                for r in info["models"].values()
            ),
            "EVIDENCE_CHANGED",
        )
        return {"views": [materialize(path, targets, until) for path, targets in plans.items()]}
    return info


if __name__ == "__main__":
    try:
        response = execute(json.loads(sys.argv[1]))
    except Refused as exc:
        response = {"error": str(exc)}
    except Exception as exc:
        response = {"error": type(exc).__name__}
    print("REPAIR_EVIDENCE " + json.dumps(response, separators=(",", ":")))
