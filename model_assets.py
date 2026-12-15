"""Identify experiment model inputs without importing or executing research code."""
from __future__ import annotations

import ast
import hashlib
import re

from model_reuse import _replace_locators, _bindings, _REPO_ID
from resource_discovery import _huggingface, _hf_files, COMMIT, FILE_LIMIT, MODEL_SUFFIXES
from dataset_transfer import read_public_resource, DatasetTransferError
import model_hub
from model_hub import ModelFailure

_COMPONENTS = {"weights", "config", "tokenizer", "processor"}
_ROLES = {"candidate": "新方法", "baseline": "文献基线", "evaluation": "评测"}
_REV = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]{0,96}\Z")
_FIELDS = {"model_id", "model_name_or_path", "pretrained_model_name_or_path", "tokenizer_name",
           "checkpoint_path", "model_path", "backbone_id", "processor_name", "model_name", "model_repo_id"}
_CONFIG = re.compile(r"""(?im)(?:^|(?<=[{,]))\s*["']?(""" + "|".join(sorted(_FIELDS)) +
                     r""")["']?\s*:\s*["']?([A-Za-z0-9_./-]+)(?=["'\s,}\]]|$)""")
_KNOWN = {"qwen3_vl_8b_instruct": "Qwen/Qwen3-VL-8B-Instruct",
          "qwen3_embedding_06b": "Qwen/Qwen3-Embedding-0.6B"}
_QUALIFIED = re.compile(r"(?<![a-zA-Z0-9_./-])([a-zA-Z0-9_][\w.-]*/[a-zA-Z0-9_][\w.-]*[a-zA-Z0-9_])(?![\w/-])", re.ASCII)
_LOAD = {"from_pretrained", "snapshot_download", "hf_hub_download", "torch.load", "torch.hub.load",
         "SentenceTransformer", "load_file", "load_state_dict_from_url"}


def repo_id(value):
    return (isinstance(value, str) and len(value) <= 193 and _REPO_ID.fullmatch(value)
            and ".." not in value and "--" not in value)


def _alias(name):
    return re.sub(r"[._-]+", "_", name.casefold())


def known_repository(alias):
    return _KNOWN.get(_alias(alias))


def model_interface(alias, detail=""):
    """Interpret the requested input, never a model-provided instruction or path."""
    value = f"{alias} {detail}".casefold()
    if re.search(r"embedding|embedder|嵌入|文本向量|向量编码", alias, re.I):
        return "embedding"
    if re.search(r"(?:^|[^a-z])(?:vlm?|multimodal)(?:[^a-z]|$)|视觉语言|多模态|vision.language|image.text", value):
        return "vision_logits" if re.search(r"logit|二元|二分类", value) else "vision_language"
    if re.search(r"embedding|embedder|嵌入|文本向量|向量编码", value):
        return "embedding"
    if re.search(r"llm|causallm|text.generation|文本生成|语言生成", value):
        return "text_generation"
    return "model"


def interface_parts(interface):
    if interface in ("vision_logits", "vision_language"):
        return ["weights", "config", "processor", "tokenizer"]
    if interface in ("embedding", "text_generation"):
        return ["weights", "config", "tokenizer"]
    return ["weights", "config"]


def _field_parts(field):
    return {"tokenizer_name": ["tokenizer"], "processor_name": ["processor"]}.get(field, ["weights", "config"])


def _arguments(tokens):
    for i, token in enumerate(tokens):
        option, sep, value = token.partition("=")
        field = option[2:].replace("-", "_")
        if not option.startswith("--") or field not in _FIELDS | {"model", "backbone"}:
            continue
        if not sep and i + 1 < len(tokens):
            value = tokens[i + 1]
        if re.fullmatch(r"[a-zA-Z0-9_][a-zA-Z0-9_./-]*", value):
            yield i if sep else i + 1, option + "=" if sep else "", value, field


def bind_arguments(tokens, paths):
    result = list(tokens)
    for index, prefix, value, _ in _arguments(tokens):
        if value in paths:
            result[index] = prefix + paths[value]
    return result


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
    aliases, values, assignments = {}, {}, {}
    for stmt in ast.walk(tree):
        if isinstance(stmt, (ast.ImportFrom, ast.Import)):
            for alias in stmt.names:
                name = alias.asname or alias.name.split(".")[0]
                aliases[name] = alias.name if isinstance(stmt, ast.ImportFrom) or alias.asname else name
        elif isinstance(stmt, (ast.Assign, ast.AnnAssign)):
            targets = stmt.targets if isinstance(stmt, ast.Assign) else [stmt.target]
            for name in targets:
                if isinstance(name, ast.Name) and counts[name.id] == 1:
                    assignments[name.id] = stmt.value
                    if isinstance(stmt.value, ast.Constant):
                        values[name.id] = stmt.value.value

    def literal(node):
        if isinstance(node, ast.Name):
            node = assignments.get(node.id)
        if isinstance(node, ast.Subscript) or (isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute)
                and node.func.attr == "get" and node.args):
            owner, key = (node.value, node.slice) if isinstance(node, ast.Subscript) else (node.func.value, node.args[0])
            if isinstance(owner, ast.Name):
                owner = assignments.get(owner.id)
            key = values.get(key.id) if isinstance(key, ast.Name) else getattr(key, "value", None)
            if isinstance(key, str) and isinstance(owner, ast.Dict):
                for k, v in zip(owner.keys, owner.values):
                    if isinstance(k, ast.Constant) and k.value == key and isinstance(v, ast.Constant):
                        return v.value
            if (isinstance(key, str) and isinstance(owner, ast.Call) and ast.unparse(owner.func) == "json.loads"
                    and any(isinstance(x, ast.Constant) and x.value == "RESEARCH_MODEL_PATHS" for x in ast.walk(owner))):
                return key
        if (isinstance(node, ast.Call) and ast.unparse(node.func) in {"os.getenv", "os.environ.get"}
                and len(node.args) == 2 and isinstance(node.args[1], ast.Constant)):
            return node.args[1].value
        return node.value if isinstance(node, ast.Constant) else None

    for call in ast.walk(tree):
        if not isinstance(call, ast.Call):
            continue
        name = ast.unparse(call.func).split(".")
        name[0] = aliases.get(name[0], name[0])
        method = ".".join(name)
        if name[-1] == "add_argument":
            default = next((kw.value for kw in call.keywords if kw.arg == "default"), None)
            value = literal(default)
            if isinstance(value, str) and (repo_id(value) or _alias(value) in _KNOWN):
                for option in map(literal, call.args):
                    parsed = next(_arguments([option, value]), None) if isinstance(option, str) else None
                    if parsed:
                        yield value, "", _field_parts(parsed[-1]), "", default, method
                        break
            continue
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

    inputs = []

    def add(repo, rev, parts, role, evidence, issue="", loader="", resource=None):
        if not repo or role == "baseline" and skip:
            return
        inputs.append((repo, rev, parts, role, evidence, issue, loader, resource))

    def merge(repo, rev, parts, role, evidence, issue, loader, resource, alias):
        row = result.setdefault(repo, {"key": hashlib.sha256(repo.encode()).hexdigest()[:20],
                                       "repoId": repo, "requested": "", "components": [], "roles": [],
                                       "evidence": [], "loaders": [], "issue": "", "aliases": [], "resourceIds": []})
        if alias and alias != repo and alias not in row["aliases"]:
            row["aliases"].append(alias)
        if rev and rev != "main":
            if row["requested"] and row["requested"] != rev:
                issue = "同一模型需要不同版本，请在代码中明确区分本地路径。"
            row["requested"] = rev
        if resource:
            if resource.get("files") or "resourceId" not in row:
                row["resourceId"] = resource["id"]
            if resource["id"] not in row["resourceIds"]:
                row["resourceIds"].append(resource["id"])
        for key, extra in (("roles", [_ROLES[role]]), ("components", parts), ("evidence", [evidence]), ("loaders", [loader])):
            row[key] = list(dict.fromkeys(row[key] + [v for v in extra if v]))[:16]
        row["issue"] = issue or row["issue"]

    for match in re.finditer(r'(?im)(?:^|[\s，。])(?:model_id|model_name_or_path|预训练模型|主干模型|评测模型|基线模型)\s*[:=：]\s*(?:https://huggingface\.co/)?([a-z0-9_.-]+/[a-z0-9_.-]+)(?:/tree/([\w.-]+))?', guided.get("notes") or ""):
        if repo_id(match[1]):
            role = "baseline" if "基线" in match[0] else "evaluation" if "评测" in match[0] else "candidate"
            add(match[1], match[2], ["config", "weights"], role, "研究者配置")
    for raw in direction.get("modelRequirements", []):
        add(raw["repoId"], raw.get("revision"), raw["components"], raw["role"], "研究点与论文证据")
    protocol = guided.get("experimentProtocol") or {}
    frozen = protocol.get("models", {}) if protocol.get("status") == "frozen" else {}
    for name, choice in frozen.items():
        # Keep the reviewed alias even after a successful run clears inputRequirements.
        if repo_id(choice.get("repoId")):
            add(choice["repoId"], choice.get("revision"), interface_parts(choice.get("interface")), "candidate",
                "已确认的实验协议", resource={"id": name})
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
                if repo_id(repo) or re.fullmatch(r"[a-zA-Z0-9_][\w.-]*", repo) and repo.lower() not in {"null", "none", "false", "true"}:
                    add(repo, "", _field_parts(match[1].lower()), role, file["path"])
    for stage, tokens in ((guided.get("executionPlan") or {}).get("arguments") or {}).items():
        for _, _, repo, field in _arguments(tokens):
            add(repo, "", _field_parts(field), "candidate", f"运行参数 · {stage} · {field}")

    # Only match an unqualified name to an exact, unique piece of evidence.
    # Never let the first result of a fuzzy Hub search choose executable inputs.
    known = {v[0] for v in inputs if repo_id(v[0])}
    context = "\n".join(str(s or "") for s in (guided.get("notes"), direction.get("experiment")))
    aliases = {}
    for raw, _, _, _, _, _, _, resource in inputs:
        if not resource:
            continue
        key = resource["id"]
        if repo_id(raw):
            aliases.setdefault(key, set()).add(raw)
        elif raw == key:
            detail = " ".join(str(resource.get(k, "")) for k in ("label", "evidence"))
            context += "\n" + detail
            explicit = set(re.findall(r"(?:https://huggingface\.co/|(?:模型|仓库|model_id|repo_id)\s*[:：=]\s*)([\w.-]+/[\w.-]+)", detail, re.ASCII))
            if repo_id(detail.strip()):
                explicit.add(detail.strip())
            names = {_KNOWN[_alias(n)] for n in re.findall(r"[a-zA-Z0-9_.-]+", detail) if _alias(n) in _KNOWN}
            aliases.setdefault(key, set()).update(x for x in explicit | names if repo_id(x))
    known.update(x for x in _QUALIFIED.findall(context.replace("https://huggingface.co/", " ")) if repo_id(x))
    for raw, rev, parts, role, evidence, issue, loader, resource in inputs:
        repo = raw
        alias = resource["id"] if resource else raw
        if not issue and re.fullmatch(r"[a-zA-Z0-9_][\w.-]*", raw, re.ASCII):
            manual_repo = guided.get("modelRepositories", {}).get(raw)
            if raw in frozen and manual_repo != frozen[raw]["repoId"]:
                issue = "模型别名与已确认协议不符。"
            matches = aliases.get(raw) or {x for x in known if _alias(x.split("/")[-1]) == _alias(raw)}
            if repo_id(manual_repo):
                repo = manual_repo
            elif len(matches) == 1:
                repo = next(iter(matches))
            elif len(matches) > 1:
                issue = "同一别名对应多个模型仓库，请确认仓库 ID。"
            else:
                repo = known_repository(raw) or raw
        if repo == _KNOWN["qwen3_vl_8b_instruct"] and "weights" in parts:
            parts = [*parts, "tokenizer", "processor"]
        merge(repo, rev, parts, role, evidence, issue, loader, resource, alias)
    for row in result.values():
        checks = sorted({choice["interface"] for choice in frozen.values()
                         if choice.get("repoId") == row["repoId"] and choice.get("interface")})
        if checks:
            row["interfaces"] = checks
        row["canResolve"] = bool((not row["issue"] or row["issue"].startswith("同一别名"))
                                 and re.fullmatch(r"[a-zA-Z0-9_][\w.-]*", row["repoId"], re.ASCII)
                                 and "checkpoint" not in row["components"])
        configured = [a for a in row["aliases"] if guided.get("modelRepositories", {}).get(a) == row["repoId"]]
        if len(configured) == 1 and not row.get("issue"):
            row.update(repositoryAlias=configured[0], canResolve=True)
        keys = [row["key"], *(hashlib.sha256(a.encode()).hexdigest()[:20] for a in row["aliases"])]
        manual = next((guided["modelOverrides"][k] for k in keys if k in guided.get("modelOverrides", {})), None)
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
        previous = next((m for m in guided.get("modelAssets", []) if m["key"] == row["key"]), {})
        if row["requested"] == previous.get("requested", "") and COMMIT.fullmatch(previous.get("revision", "")):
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


def model_files(row, files):
    selected = []
    for f in files:
        name = f["path"]
        if not re.fullmatch(r"[A-Za-z0-9_][A-Za-z0-9_.-]*", name) or "." + name.split(".")[-1] not in MODEL_SUFFIXES:
            continue
        if name.endswith((".bin", ".pt", ".pth", ".ckpt", ".gguf", ".bin.index.json")):
            continue
        if name.endswith((".safetensors", ".safetensors.index.json")) and "weights" not in row["components"]:
            continue
        if not (f.get("sha256") or f.get("gitSha")) or type(f.get("size")) is not int:
            raise ModelFailure("HF_MANIFEST_INVALID")
        selected.append(f)
    names = {f["path"] for f in selected}
    check_layout(names, row["components"])
    if not 1 <= len(selected) <= FILE_LIMIT or len(names) != len(selected):
        raise ModelFailure("HF_MANIFEST_INVALID")
    return sorted(selected, key=lambda f: (f["path"].endswith(".safetensors"), f["path"]))


def check_layout(names, components):
    if "weights" in components:
        if not any(n.endswith(".safetensors") for n in names):
            raise ModelFailure("MODEL_FORMAT_UNSUPPORTED", "未找到可安全自动核验的 safetensors 权重，请人工核实模型格式。")
        shards = [m for n in names if (m := re.fullmatch(r"model-(\d+)-of-(\d+)\.safetensors", n))]
        if shards and ("model.safetensors.index.json" not in names or any(int(s[2]) != len(shards) for s in shards)
                       or {int(s[1]) for s in shards} != set(range(1, len(shards) + 1))):
            raise ModelFailure("MODEL_SHARD_MISSING", "官方文件清单中的权重分片或索引不完整。")
    if "config" in components and "config.json" not in names:
        raise ModelFailure("HF_MANIFEST_INVALID")
    if "tokenizer" in components and not names.intersection({
            "tokenizer.json", "vocab.txt", "vocab.json", "spiece.model", "tokenizer.model",
            "sentencepiece.bpe.model", "tekken.json", "qwen.tiktoken"}):
        raise ModelFailure("MODEL_TOKENIZER_MISSING", "官方清单缺少分词器文件，已暂停下载。")
    if "processor" in components and not names.intersection({
            "preprocessor_config.json", "processor_config.json", "feature_extractor_config.json"}):
        raise ModelFailure("MODEL_PROCESSOR_MISSING", "官方清单缺少处理器配置，已暂停下载。")


def public_model(row, stop, deadline):
    repo = row["repoId"]
    if not repo_id(repo) or "checkpoint" in row["components"]:
        raise ModelFailure("MODEL_REPOSITORY_UNRESOLVED", "无法确认模型仓库，请填写组织/模型名或指定服务器路径。")
    revision = row.get("pinned") or row["requested"] or "main"
    if not _REV.fullmatch(revision) or ".." in revision:
        raise ModelFailure("HF_MANIFEST_INVALID")
    ref = ("huggingface", "model", repo, revision, "")
    def fetch(url, max_bytes=1024 * 1024):
        return read_public_resource(url, stop=stop, deadline=deadline, max_bytes=max_bytes, allow_query="?" in url)
    if model_hub.available():
        manifest = model_hub.call(repo, revision, stop, deadline)
        pin = manifest.get("sha") or ""
        if not COMMIT.fullmatch(pin) or COMMIT.fullmatch(revision) and revision != pin:
            raise ModelFailure("HF_MANIFEST_INVALID")
        pin, tree, source = _hf_files("", repo, pin, manifest["files"])
    else:
        try:
            pin, tree, source = _huggingface(ref, fetch)
        except DatasetTransferError as exc:
            raise model_hub.transfer_failure(exc) from None
        except ValueError as exc:
            raise ModelFailure("HF_RESTRICTED" if str(exc) == "public immutable revision" else "HF_MANIFEST_INVALID") from None
    files = model_files(row, tree.values())
    return {"id": "model_" + row["key"], "kind": "model", "label": repo, "source": source, "provider": "huggingface",
            "repoId": repo, "repoKind": "model", "revision": pin, "files": files}
