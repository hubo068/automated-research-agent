"""Resolve static Hugging Face model locators for an experiment's deployment copy."""

from __future__ import annotations

import ast
import posixpath
import re
from collections import Counter

from runner import _log


_HUB_LIBRARIES = {"transformers", "diffusers", "sentence_transformers", "peft"}
_REPO_ID = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.-]*/[A-Za-z0-9][A-Za-z0-9_.-]*\Z")
_SNAPSHOT = re.compile(r"[a-f0-9]{7,64}\Z", re.I)


def _import_name(alias):
    return alias.asname or alias.name.split(".", 1)[0]


def _bindings(tree):
    names = Counter()
    for node in ast.walk(tree):
        if isinstance(node, ast.Name) and isinstance(node.ctx, (ast.Store, ast.Del)):
            names[node.id] += 1
        elif isinstance(node, ast.arg):
            names[node.arg] += 1
        elif isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            names[node.name] += 1
        elif isinstance(node, ast.alias):
            names[_import_name(node)] += 1
        elif isinstance(node, (ast.ExceptHandler, ast.MatchAs, ast.MatchStar)) and node.name:
            names[node.name] += 1
        elif isinstance(node, ast.MatchMapping) and node.rest:
            names[node.rest] += 1
    return names


def _hub_bindings(tree):
    counts = _bindings(tree)
    libraries = {}
    constants = {}
    for stmt in tree.body:
        if isinstance(stmt, ast.Import):
            libraries.update({_import_name(alias): alias.name if alias.asname else _import_name(alias)
                              for alias in stmt.names if alias.name.split(".", 1)[0] in _HUB_LIBRARIES})
        elif isinstance(stmt, ast.ImportFrom) and not stmt.level and stmt.module:
            if stmt.module.split(".", 1)[0] in _HUB_LIBRARIES:
                libraries.update({_import_name(alias): alias.name for alias in stmt.names})
        elif isinstance(stmt, ast.Assign) and len(stmt.targets) == 1 and isinstance(stmt.targets[0], ast.Name):
            constants[stmt.targets[0].id] = stmt.value
        elif isinstance(stmt, ast.AnnAssign) and isinstance(stmt.target, ast.Name):
            constants[stmt.target.id] = stmt.value
    return ({name: loader for name, loader in libraries.items() if counts[name] == 1},
            {name: value for name, value in constants.items() if counts[name] == 1})


def _hub_call_locator(call, libraries):
    if not isinstance(call.func, ast.Attribute) or call.func.attr != "from_pretrained":
        return None
    owner = call.func.value
    loader = owner.attr if isinstance(owner, ast.Attribute) else None
    while isinstance(owner, ast.Attribute):
        owner = owner.value
    if not isinstance(owner, ast.Name) or owner.id not in libraries:
        return None
    locator = None
    for keyword in call.keywords:
        if keyword.arg is None:
            return None
        if keyword.arg in {"revision", "subfolder", "variant"} and not (
                isinstance(keyword.value, ast.Constant) and keyword.value.value in (None, "")):
            return None
        if keyword.arg in {"pretrained_model_name_or_path", "model_id", "model_name_or_path"}:
            if locator is not None or call.args:
                return None
            locator = keyword.value
    if locator is None and call.args and not isinstance(call.args[0], ast.Starred):
        locator = call.args[0]
    return (locator, loader or libraries[owner.id]) if locator is not None else None


def _locators(file):
    if not file["path"].lower().endswith(".py"):
        return
    try:
        tree = ast.parse(file["content"], filename=file["path"])
    except (SyntaxError, ValueError, RecursionError):
        return
    libraries, constants = _hub_bindings(tree)
    for node in ast.walk(tree):
        if not isinstance(node, ast.Call):
            continue
        binding = _hub_call_locator(node, libraries)
        if binding is None:
            continue
        locator, loader = binding
        value = constants.get(locator.id) if isinstance(locator, ast.Name) else locator
        if isinstance(value, ast.Constant) and isinstance(value.value, str):
            repo = value.value
            if len(repo) <= 193 and _REPO_ID.fullmatch(repo) and ".." not in repo and "--" not in repo:
                yield repo, locator, loader


def model_search_targets(files):
    identifiers = dict.fromkeys(repo for file in files for repo, _, _ in _locators(file))
    by_leaf = {}
    for repo in identifiers:
        by_leaf.setdefault(repo.split("/", 1)[1], []).append(repo)
    return [{"kind": "model", "terms": [leaf], "extension": "", "aliases": [], "repoIds": repos}
            for leaf, repos in by_leaf.items()]


def _normalized_component(value):
    return re.sub(r"[-_.]+", "-", value.casefold())


def _checkpoint_weight(signal):
    name = signal.casefold()
    return not name.startswith("adapter_") and (name.endswith(".safetensors") or (
        name.startswith("pytorch_model") and name.endswith(".bin")))


def _matches_model(repo, candidate, *, qualified_only=False):
    if not isinstance(candidate, dict) or candidate.get("kind") != "model":
        return False
    path = candidate.get("path")
    signals = candidate.get("signals")
    if (not isinstance(path, str) or not path.startswith("/") or path.startswith("//")
            or "\\" in path or posixpath.normpath(path) != path or any(ord(ch) < 32 or ord(ch) == 127 for ch in path)
            or not isinstance(signals, (list, tuple)) or not all(isinstance(name, str) for name in signals)
            or "config.json" not in signals or not any(_checkpoint_weight(name) for name in signals)):
        return False
    owner, leaf = map(_normalized_component, repo.split("/", 1))
    pieces = path.strip("/").split("/")
    for index, piece in enumerate(pieces):
        if not piece.casefold().startswith("models--"):
            continue
        namespace = piece[8:].split("--")
        if list(map(_normalized_component, namespace)) != [owner, leaf]:
            return False
        suffix = pieces[index + 1:]
        return not suffix or (len(suffix) == 2 and suffix[0] == "snapshots" and bool(_SNAPSHOT.fullmatch(suffix[1])))
    if _normalized_component(pieces[-1]) != leaf:
        return False
    return not qualified_only or (len(pieces) >= 2 and _normalized_component(pieces[-2]) == owner)


def _cached_component_available(candidate, loader):
    files = candidate.get("cachedFiles")
    if files is None:
        return True
    files = set(files)
    tokenizer = bool(files & {"tokenizer.json", "vocab.txt", "spiece.model", "tokenizer.model",
                              "sentencepiece.bpe.model", "tekken.json", "qwen.tiktoken"}
                     or {"vocab.json", "merges.txt"}.issubset(files))
    if "Tokenizer" in loader:
        return tokenizer
    if "ImageProcessor" in loader or "FeatureExtractor" in loader:
        return "preprocessor_config.json" in files
    if "Processor" in loader:
        return tokenizer and bool(files & {"preprocessor_config.json", "processor_config.json"})
    return True


def _replace_locators(source, replacements):
    encoded = source.encode("utf-8")
    offsets = [0]
    for line in encoded.splitlines(keepends=True):
        offsets.append(offsets[-1] + len(line))
    edits = []
    for node, path in replacements:
        first = offsets[node.lineno - 1] + node.col_offset
        last = offsets[node.end_lineno - 1] + node.end_col_offset
        edits.append((first, last, repr(path).encode("utf-8")))
    for first, last, value in sorted(edits, reverse=True):
        encoded = encoded[:first] + value + encoded[last:]
    return encoded.decode("utf-8")


def reuse_model_files(files, candidates, emit):
    """Bind an unambiguous checkpoint to matching calls in the deployment copy."""
    locators = [list(_locators(file)) for file in files]
    identifiers = dict.fromkeys(repo for references in locators for repo, _, _ in references)
    leaves = Counter(_normalized_component(repo.split("/", 1)[1]) for repo in identifiers)
    models = {}
    for repo in identifiers:
        shared_leaf = leaves[_normalized_component(repo.split("/", 1)[1])] > 1
        matches = {candidate["path"]: candidate for candidate in reversed(candidates)
                   if _matches_model(repo, candidate, qualified_only=True)}
        if len(matches) > 1:
            default_snapshots = {path: candidate for path, candidate in matches.items()
                                 if candidate.get("cachedRevision") == "main"}
            if len(default_snapshots) == 1:
                matches = default_snapshots
        if not matches and not shared_leaf:
            matches = {candidate["path"]: candidate for candidate in candidates if _matches_model(repo, candidate)}
        if len(matches) == 1:
            models[repo] = next(iter(matches.values()))
        elif matches:
            _log(emit, f"模型 {repo} 有多个本地检查点候选，保留实验代码中的模型来源。", "warning")
    prepared = []
    reused = {}
    incomplete = set()
    for file, references in zip(files, locators):
        replacements = []
        for repo, node, loader in references:
            candidate = models.get(repo)
            if candidate is None:
                continue
            if _cached_component_available(candidate, loader):
                path = candidate["path"]
                replacements.append((node, path))
                reused[repo] = path
            else:
                incomplete.add(repo)
        prepared.append(dict(file, content=_replace_locators(file["content"], replacements)) if replacements else dict(file))
    for repo, path in reused.items():
        _log(emit, f"复用实验服务器模型 {repo} · {path}")
    for repo in sorted(incomplete):
        _log(emit, f"模型 {repo} 的部分组件仍按实验代码配置加载。")
    return prepared, {repo: path for repo, path in reused.items() if repo not in incomplete}
