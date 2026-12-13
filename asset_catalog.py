"""Readable names and immutable receipts for shared server assets. Never move user files."""
import hashlib
import json
import posixpath
import re
import stat
from uuid import uuid4

from asset_reuse import AssetReuseError, _cache_directory, _missing, prepare_shared_asset_root
from runner import _log


def _part(value):
    name = re.sub(r"[^a-zA-Z0-9._-]", "_", value).strip(".")[:110]
    return name if name and name == value else (name or "item") + "-" + hashlib.sha256(value.encode()).hexdigest()[:10]


def publish_asset(sftp, root, item, path, emit, stop, deadline):
    """Publish only verified, canonical targets. A conflicting name is never replaced."""
    try:
        base = prepare_shared_asset_root(sftp, root, stop, deadline, create=True)
        target = sftp.normalize(path)
        if not target.startswith(base.rstrip("/") + "/") and not item.get("hubCache"):
            return path
        kind = item.get("repoKind") or item.get("kind", "data")
        category = {"model": "models", "baseline": "repositories", "code": "repositories",
                    "scorer": "evaluation", "generator": "evaluation", "labels": "evaluation",
                    "events": "evaluation", "config": "evaluation"}.get(kind, "datasets")
        # GitHub's repoKind can be 'repository' even for a scorer.
        if kind != "model" and item.get("kind") in {"baseline", "code", "scorer", "generator"}:
            category = "repositories" if item["kind"] in {"baseline", "code"} else "evaluation"
        dirs = {key: _cache_directory(sftp, base, stop, deadline, name=key, create=True)
                for key in ("datasets", "models", "repositories", "evaluation", "manifests")}
        identity = {key: item[key] for key in ("repoId", "revision", "kind", "id", "name", "sha256") if item.get(key)}
        identity.update(target=target, category=category)
        encoded = json.dumps(identity, ensure_ascii=False, sort_keys=True).encode()
        digest = hashlib.sha256(encoded).hexdigest()
        parent = dirs[category]
        repo = item.get("repoId", "")
        if repo and re.fullmatch(r"[\w.-]+/[\w.-]+", repo):
            for part in repo.split("/"):
                parent = _cache_directory(sftp, parent, stop, deadline, name=_part(part), create=True)
            name = _part(item.get("revision") or "local-" + digest[:12])
        else:
            name = digest[:12] + "-" + _part(item.get("name") or item.get("id") or kind)
        alias = posixpath.join(parent, name)
        if target != alias:
            for link in (alias, alias + "-" + digest[:12]):
                try:
                    sftp.lstat(link)
                except OSError as error:
                    if not _missing(error):
                        raise
                    try:
                        sftp.symlink(target, link)
                    except OSError:
                        sftp.lstat(link)  # concurrent publication
                if sftp.normalize(link) == target:
                    alias = link
                    break
            else:
                raise AssetReuseError("资产别名已被占用。")
        receipt = posixpath.join(dirs["manifests"], digest + ".json")
        try:
            mode = sftp.lstat(receipt).st_mode
            if not stat.S_ISREG(mode):
                raise AssetReuseError("资产清单路径无效。")
        except OSError as error:
            if not _missing(error):
                raise
            tmp = receipt + "." + uuid4().hex[:12]
            with sftp.open(tmp, "wbx") as handle:
                handle.write(json.dumps(dict(identity, path=alias), ensure_ascii=False, sort_keys=True).encode())
            try:
                sftp.rename(tmp, receipt)
            except OSError:
                sftp.lstat(receipt)
                sftp.remove(tmp)
        return alias
    except (TimeoutError, InterruptedError):
        raise
    except (OSError, EOFError, AssetReuseError, AttributeError):
        _log(emit, "共享目录无法建立分类索引，继续使用已核实的原路径。请检查目录权限和符号链接支持。", "warning")
        return path
