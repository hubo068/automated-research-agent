"""Identify experiment model inputs without importing or executing research code."""
from __future__ import annotations

import ast
import hashlib
import re

from model_reuse import _replace_locators, _bindings, _REPO_ID
from resource_discovery import _huggingface, _pick, COMMIT, FILE_LIMIT
from dataset_transfer import read_public_resource

_COMPONENTS = {"weights", "config", "tokenizer", "processor"}
_ROLES = {"candidate": "新方法", "baseline": "文献基线", "evaluation": "评测"}
_REV = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]{0,96}\Z")
_CONFIG = re.compile(r"""(?im)(?:^|(?<=[{,]))\s*["']?(model_id|model_name_or_path|pretrained_model_name_or_path|tokenizer_name|checkpoint_path|model_path|backbone_id)["']?\s*:\s*["']?([A-Za-z0-9_./-]+)""")
_LOAD = {"from_pretrained", "snapshot_download", "hf_hub_download", "torch.load", "torch.hub.load",
         "SentenceTransformer", "load_file", "load_state_dict_from_url"}


def repo_id(value):
    return (isinstance(value, str) and len(value) <= 193 and _REPO_ID.fullmatch(value)
            and ".." not in value and "--" not in value)


def declared_models(rows, evidence):
    """The planner can choose concrete evidence, never grant access to a path or a URL."""
    result = []
    for row in rows[:12] if isinstance(rows, list) else []:
        if not isinstance(row, dict):
            continue
        repo, role = row.get("repoId"), row.get("role", "candidate")
        revision = row.get("revision") or ""
        if (not repo_id(repo) or repo not in evidence or not isinstance(role, str) or role not in _ROLES
                or not isinstance(revision, str) or revision and (not _REV.fullmatch(revision) or revision not in evidence)):
            continue
        components = row.get("components")
        parts = sorted(x for x in _COMPONENTS if isinstance(components, list) and x in components)
        result.append({"repoId": repo, "role": role, "revision": revision, "components": parts or ["weights", "config"]})
    return result


def _components(loader):
    if "Tokenizer" in loader:
        return ["tokenizer"]
    if "Processor" in loader or "Extractor" in loader:
        return ["processor"]
    if "Config" in loader:
        return ["config"]
    if "SentenceTransformer" in loader:
        return ["weights", "config", "tokenizer"]
    return ["weights", "config"]


def _calls(file):
    if not file["path"].endswith(".py"):
        return
    try:
        tree = ast.parse(file["content"])
    except (ValueError, SyntaxError, RecursionError):
        return
    counts = _bindings(tree)
    aliases, values = {}, {}
    for stmt in ast.walk(tree):
        if isinstance(stmt, (ast.ImportFrom, ast.Import)):
            for alias in stmt.names:
                name = alias.asname or alias.name.split(".")[0]
                aliases[name] = alias.name if isinstance(stmt, ast.ImportFrom) or alias.asname else name
        elif isinstance(stmt, (ast.Assign, ast.AnnAssign)):
            targets = stmt.targets if isinstance(stmt, ast.Assign) else [stmt.target]
            for name in targets:
                if isinstance(name, ast.Name) and counts[name.id] == 1 and isinstance(stmt.value, ast.Constant):
                    values[name.id] = stmt.value.value

    def literal(node):
        if isinstance(node, ast.Name):
            return values.get(node.id)
        return node.value if isinstance(node, ast.Constant) else None

    for call in ast.walk(tree):
        if not isinstance(call, ast.Call):
            continue
        name = ast.unparse(call.func).split(".")
        name[0] = aliases.get(name[0], name[0])
        method = ".".join(name)
        loader = method if method in _LOAD else name[-1]
        if loader not in _LOAD:
            continue
        kw = {k.arg: k.value for k in call.keywords}
        arg = call.args[0] if call.args else next((kw[k] for k in (
            "pretrained_model_name_or_path", "repo_id", "model_name_or_path", "model_id", "repo_or_dir", "f", "filename"
        ) if k in kw), None)
        value = literal(arg)
        rev = literal(kw.get("revision"))
        issue = ""
        parts = _components(method)
        if loader == "torch.hub.load":
            if literal(kw.get("source")) == "local":
                continue
            issue = "torch.hub.load 需要仓库代码，请核对实现后改用本地仓库和本地权重。"
        elif loader == "load_state_dict_from_url":
            issue = "请改用已核验的本地权重，移除运行时下载。"
        elif loader in ("torch.load", "load_file"):
            parts = ["checkpoint"]
            if not isinstance(value, str) or not value.lower().endswith((".pt", ".pth", ".ckpt", ".bin", ".safetensors")):
                continue
            if loader == "torch.load":
                issue = "请人工核对检查点来源与格式，使用 safetensors 的本地加载器读取已审核的权重。"
        elif loader in ("snapshot_download", "hf_hub_download"):
            if literal(kw.get("repo_type")) not in (None, "model"):
                continue
            if loader == "hf_hub_download":
                issue = "单文件下载需改为读取已准备的本地文件。"
        if "trust_remote_code" in kw and literal(kw["trust_remote_code"]) is not False:
            issue = "需要执行额外模型代码，请审查后改用支持离线加载的实现。"
        if any(key in kw for key in ("variant", "subfolder")) or (
                "revision" in kw and rev is None and not isinstance(kw["revision"], ast.Constant)):
            issue = "模型版本或子目录无法静态确认，请明确本地加载路径。"
        if rev and (not isinstance(rev, str) or not _REV.fullmatch(rev)):
            issue, rev = "无法识别模型版本，请核对。", ""
        if not isinstance(value, str) or not 1 <= len(value) <= 512:
            if not issue:
                # The generated program may already use a checked data alias or an environment binding.
                continue
            value = f"{file['path']}@{call.lineno}"
        if "://" in value or any(ord(ch) < 32 for ch in value):
            value, issue = f"{file['path']}@{call.lineno}", issue or "请改用模型标识或本地路径。"
        yield value, rev or "", parts, issue, call if loader == "snapshot_download" else arg, method


def model_requirements(guided, resources=()):
    """Combine evidence and code requirements. A skipped comparison contributes no model."""
    result = {}
    baseline = guided.get("baselineReproduction") or {}
    skip = baseline.get("status") == "skipped" or (not baseline and (guided.get("baselineSelection") or {}).get("mode") == "skip")
    direction = next((d for d in guided.get("directions", []) if d["id"] == guided.get("selectedDirectionId")), {})

    def add(repo, rev, parts, role, evidence, issue="", loader="", resource=None):
        if not repo or role == "baseline" and skip:
            return
        row = result.setdefault(repo, {"key": hashlib.sha256(repo.encode()).hexdigest()[:20],
                                       "repoId": repo, "requested": "", "components": [], "roles": [],
                                       "evidence": [], "loaders": [], "issue": ""})
        if rev and rev != "main":
            if row["requested"] and row["requested"] != rev:
                issue = "同一模型需要不同版本，请在代码中明确区分本地路径。"
            row["requested"] = rev
        if resource:
            row["resourceId"] = resource["id"]
        for key, extra in (("roles", [_ROLES[role]]), ("components", parts), ("evidence", [evidence]), ("loaders", [loader])):
            row[key] = list(dict.fromkeys(row[key] + [v for v in extra if v]))[:16]
        row["issue"] = issue or row["issue"]

    for match in re.finditer(r'(?im)(?:^|[\s，。])(?:model_id|model_name_or_path|预训练模型|主干模型|评测模型|基线模型)\s*[:=：]\s*(?:https://huggingface\.co/)?([a-z0-9_.-]+/[a-z0-9_.-]+)(?:/tree/([\w.-]+))?', guided.get("notes") or ""):
        if repo_id(match[1]):
            role = "baseline" if "基线" in match[0] else "evaluation" if "评测" in match[0] else "candidate"
            add(match[1], match[2], ["config", "weights"], role, "研究者配置")
    for raw in direction.get("modelRequirements", []):
        add(raw["repoId"], raw.get("revision"), raw["components"], raw["role"], "研究点与论文证据")
    for row in resources:
        if row.get("kind") == "model" or row.get("repoKind") == "model":
            add(row.get("repoId") or row["id"], row.get("revision"), ["weights", "config"],
                row.get("modelRole", "candidate"), row.get("label", "资源清单"), resource=row)
    if baseline.get("status") == "ready":
        for raw in baseline.get("confirmedSettings", []):
            option = raw.get("option") or {}
            if raw.get("kind") == "model":
                source = option.get("source") or raw.get("value") or ""
                if isinstance(source, str) and "@" in source and not source.startswith("/"):
                    repo, revision = source.rsplit("@", 1)
                    if repo_id(repo) and COMMIT.fullmatch(revision):
                        add(repo, revision, ["config", "weights"], "baseline", "基线确认版本")
                        continue
                match = re.fullmatch(r"https://huggingface\.co/([^/]+/[^/]+)(?:/tree/([^/]+))?/?", str(source))
                if match or repo_id(source) or isinstance(source, str) and source.startswith("/"):
                    add(match[1] if match else source, match[2] if match else "", ["weights", "config"], "baseline", "基线确认配置")
    files = list((guided.get("design") or {}).get("files", []))
    if baseline.get("status") == "ready" and not any(f["path"] == "baseline.py" for f in files):
        files.extend(f for f in baseline.get("files", []) if f["path"] == "baseline.py")
    for file in files:
        role = "baseline" if file["path"] == "baseline.py" else "candidate"
        for repo, rev, parts, issue, node, method in _calls(file):
            add(repo, rev, parts, role, f"{file['path']} 第 {node.lineno} 行 · {method}", issue, method)
        if file["path"].endswith((".yaml", ".yml", ".json")):
            for match in _CONFIG.finditer(file["content"]):
                repo = match[2]
                if repo_id(repo):
                    add(repo, "", _components("Tokenizer" if match[1].lower() == "tokenizer_name" else ""), role, file["path"])
    for row in result.values():
        manual = guided.get("modelOverrides", {}).get(row["key"])
        if manual:
            row["manualPath"] = manual
        if not manual:
            for raw in baseline.get("confirmedSettings", []):
                option = raw.get("option") or {}
                if (raw.get("kind") == "model" and option.get("repoId") == row["repoId"]
                        and isinstance(raw.get("value"), str) and raw["value"].startswith("/")):
                    row["manualPath"] = raw["value"]
        if not manual and row["repoId"].startswith("/"):
            confirmed = [r.get("value") for r in baseline.get("confirmedSettings", []) if r.get("kind") == "model"]
            confirmed.extend(d.get("source") for d in guided.get("datasets", []))
            if row["repoId"] in confirmed:
                row["manualPath"] = row["repoId"]
        if not row.get("requested"):
            previous = next((m for m in guided.get("modelAssets", []) if m["key"] == row["key"]), {})
            if COMMIT.fullmatch(previous.get("revision", "")):
                row["pinned"] = previous["revision"]
    return list(result.values())


def bind_models(files, paths):
    deployed = []
    for file in files:
        edits = [(node, paths[repo]) for repo, _, _, issue, node, _ in _calls(file) if repo in paths and not issue]
        content = _replace_locators(file["content"], edits) if edits else file["content"]
        if file["path"].endswith((".yaml", ".yml", ".json")):
            content = _CONFIG.sub(lambda m: m[0][:-len(m[2])] + paths[m[2]] if m[2] in paths else m[0], content)
        deployed.append(dict(file, content=content))
    return deployed


def public_model(row, stop, deadline):
    repo = row["repoId"]
    if not repo_id(repo) or "checkpoint" in row["components"]:
        raise ValueError("请指定已核实的服务器模型路径。")
    ref = ("huggingface", "model", repo, row["requested"] or row.get("pinned", ""), "")
    def fetch(url, max_bytes=1024 * 1024):
        return read_public_resource(url, stop=stop, deadline=deadline, max_bytes=max_bytes, allow_query="?" in url)
    pin, tree, source = _huggingface(ref, fetch)
    files, _ = _pick({"files": tree, "ref": ref}, "model", "")
    if "weights" not in row["components"] and not files:
        files = [f for f in tree.values() if f["path"].endswith((".json", ".txt", ".model", ".jinja", ".tiktoken"))]
    files = [f for f in files if "/" not in f["path"] and not f["path"].endswith((".pt", ".pth", ".ckpt", ".gguf", ".bin"))]
    if "weights" not in row["components"]:
        files = [f for f in files if not f["path"].endswith((".safetensors", ".index.json"))]
    elif not any(f["path"].endswith(".safetensors") for f in files):
        raise ValueError("未找到可安全自动核验的 safetensors 权重，请人工核实模型格式。")
    if not 1 <= len(files) <= FILE_LIMIT:
        raise ValueError("模型文件清单不完整或超过上限。")
    return {"id": "model_" + row["key"], "kind": "model", "label": repo, "source": source, "provider": "huggingface",
            "repoId": repo, "repoKind": "model", "revision": pin, "files": files}
