"""Find selectable checkpoint versions for literature reproduction."""

import json
import posixpath
import re
from concurrent.futures import ThreadPoolExecutor
from time import monotonic
from urllib.parse import urlencode

from dataset_transfer import DatasetTransferError, read_public_resource
from model_reuse import _cached_component_available, _checkpoint_weight, _matches_model
from remote_assets import _complete_weights, find_huggingface_models, is_within_remote_root, scan_remote_assets
from resource_discovery import COMMIT, SLUG


_HUB = "https://huggingface.co/"
_SEARCH_TERM = re.compile(r"[A-Za-z0-9][A-Za-z0-9_. -]{1,63}\Z")
_ARCHITECTURE = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,79}\Z")
_VISION = {"image-feature-extraction", "image-classification", "object-detection", "image-segmentation",
           "video-classification"}
_MULTIMODAL = {"image-text-to-text", "video-text-to-text", "image-to-text", "visual-question-answering",
               "document-question-answering", "zero-shot-image-classification"}
_AUDIO = {"audio-classification", "automatic-speech-recognition", "audio-feature-extraction"}
_TEXT = {"text-generation", "text2text-generation", "feature-extraction", "sentence-similarity",
         "text-classification", "token-classification", "question-answering", "fill-mask", "translation",
         "summarization", "zero-shot-classification"}
_PIPELINE_VARIANTS = {
    "image-text-to-text": ("image-text-to-text", "visual-question-answering"),
    "video-text-to-text": ("video-text-to-text", "image-text-to-text"),
    "image-feature-extraction": ("image-feature-extraction", "image-classification"),
    "sentence-similarity": ("sentence-similarity", "feature-extraction"),
    "text-generation": ("text-generation", "text2text-generation"),
}
_ERRORS = (DatasetTransferError, OSError, ValueError, TypeError, KeyError)
_CASE_LIMIT = 12
_PUBLIC_LIMIT = 4
_LOCAL_LIMIT = 4


def _repo_id(value):
    if (isinstance(value, str) and len(value) <= 193 and ".." not in value and "--" not in value
            and len(parts := value.split("/")) == 2 and all(SLUG.fullmatch(part) for part in parts)):
        return value
    return ""


def _hints(row):
    hints = row.get("modelSearch")
    if not isinstance(hints, dict):
        return None
    tag = hints.get("pipeline")
    if not isinstance(tag, str) or tag not in _VISION | _MULTIMODAL | _AUDIO | _TEXT:
        return None

    def items(key, valid):
        values = hints.get(key)
        return tuple(dict.fromkeys(value for value in values[:3]
                                   if isinstance(value, str) and valid(value))) if isinstance(values, list) else ()

    return {
        "id": row["id"], "label": row["label"], "pipeline": tag,
        "repoIds": items("repoIds", _repo_id), "terms": items("terms", _SEARCH_TERM.fullmatch),
        "architectures": items("architectures", _ARCHITECTURE.fullmatch),
    }


def _model_loaders(pipeline):
    if pipeline in _AUDIO:
        return ("FeatureExtractor", "Tokenizer") if pipeline == "automatic-speech-recognition" else ("FeatureExtractor",)
    if pipeline in _VISION:
        return ("ImageProcessor",)
    if pipeline in _MULTIMODAL:
        return ("Processor",)
    return ("Tokenizer",)


def _complete_checkpoint(names, pipeline):
    names = {name for name in names if isinstance(name, str) and "/" not in name}
    markers = {name: name for name in names if _checkpoint_weight(name) or name.endswith(".index.json")}
    if "config.json" not in names or not _complete_weights(markers):
        return False
    info = {"cachedFiles": names}
    return all(_cached_component_available(info, loader) for loader in _model_loaders(pipeline))


def _hub_metadata(repo, request, fetch):
    metadata = fetch(f"api/models/{repo}/revision/main")
    if not isinstance(metadata, dict):
        return None
    pin = metadata.get("sha")
    public_id = metadata.get("id") or metadata.get("modelId")
    tag = metadata.get("pipeline_tag")
    pipeline = request["pipeline"]
    tags = metadata.get("tags")
    tags = tags if isinstance(tags, list) else []
    if (not _repo_id(public_id) or public_id.casefold() != repo.casefold()
            or not isinstance(pin, str) or not COMMIT.fullmatch(pin)
            or metadata.get("private") or metadata.get("gated") or metadata.get("disabled")
            or tag not in _PIPELINE_VARIANTS.get(pipeline, (pipeline,))
            or "custom_code" in tags):
        return None
    if request["architectures"]:
        config = metadata.get("config")
        config = config if isinstance(config, dict) else {}
        architecture_names = {value.casefold() for value in tags if isinstance(value, str)}
        architecture_names.update(value.casefold() for value in config.get("architectures", []) if isinstance(value, str))
        architecture_names.add(str(config.get("model_type", "")).casefold())
        if not any(name.casefold() in architecture_names for name in request["architectures"]):
            return None
    siblings = metadata.get("siblings")
    if not isinstance(siblings, list):
        return None
    names = [row.get("rfilename") for row in siblings if isinstance(row, dict)]
    if not _complete_checkpoint(names, pipeline):
        return None
    return {
        "value": f"{public_id}@{pin}", "label": public_id, "repoId": public_id,
        "detail": f"公开仓库固定版本，已核对模型用途（{tag}）和加载文件清单，运行前需准备权重。",
        "availability": "public", "source": f"{_HUB}{public_id}/tree/{pin}", "revision": pin,
    }


def _same_repo(value, repos):
    return any(value.casefold() == repo.casefold() for repo in repos)


def _stored_choices(guided, request, known_repos):
    manifest = (guided.get("resourcePlan") or {}).get("manifest", ())
    ready = {row.get("id"): row for row in guided.get("automaticResources", ())
             if row.get("kind") == "model" and row.get("state") == "ready"}
    options = []
    for resource in manifest:
        bound = ready.get(resource.get("id"))
        if not bound or resource.get("provider") != "huggingface" or resource.get("repoKind") != "model":
            continue
        repo, pin = resource.get("repoId"), resource.get("revision")
        path = bound.get("serverPath")
        if (not _repo_id(repo) or not _same_repo(repo, known_repos)
                or not isinstance(pin, str) or not COMMIT.fullmatch(pin) or pin != bound.get("revision")
                or not isinstance(path, str) or len(path) > 300 or not is_within_remote_root("/", path)
                or "\\" in path):
            continue
        names = [item.get("path") for item in resource.get("files", ())]
        if _complete_checkpoint(names, request["pipeline"]):
            options.append({"value": path, "label": repo, "availability": "server", "repoId": repo,
                            "detail": "任务已准备的固定版本，模型文件来自服务器资产目录。",
                            "revision": pin, "source": f"{_HUB}{repo}/tree/{pin}"})
    return options


def search_baseline_models_on_server(settings, repo_ids, *, stop, deadline):
    """Check the configured shared assets and the existing model cache over read-only SFTP."""
    from guided_runner import BAD_CONTROL, _protected_ssh
    from runner import STOPPED

    repo_ids = tuple(dict.fromkeys(repo for repo in repo_ids if _repo_id(repo)))[:_CASE_LIMIT]
    if not repo_ids or not settings.get("remoteHost") or not settings.get("remoteUser"):
        return []
    root = settings.get("assetRoot") or posixpath.join(settings.get("codeDir") or "", "assets")
    if (not isinstance(root, str) or not 1 < len(root) <= 1200 or not root.startswith("/")
            or root.startswith("//") or posixpath.normpath(root) != root or "\\" in root or BAD_CONTROL.search(root)):
        root = ""

    def operation(client, _emit, abort, until):
        observed = {}
        with client.open_sftp() as sftp:
            try:
                candidates = find_huggingface_models(sftp, repo_ids, [root] if root else [], abort=abort,
                                                      deadline=min(until, monotonic() + 3))
            except TimeoutError:
                candidates = []
            if root:
                targets = [{"kind": "model", "terms": [repo.split("/", 1)[1]]} for repo in repo_ids]
                result = scan_remote_assets(
                    sftp, root, targets, abort=abort, deadline=until, evidence={}, validate_paths=False,
                    on_directory=lambda directory, files: observed.update({directory: files}),
                    exact_names=("tokenizer.json", "tokenizer_config.json", "tokenizer.model",
                                 "vocab.json", "vocab.txt", "merges.txt", "spiece.model",
                                 "preprocessor_config.json", "processor_config.json"),
                )
                for candidate in result["candidates"]:
                    cached_files = observed.get(candidate["path"])
                    if cached_files:
                        candidates.append(dict(candidate, cachedFiles=cached_files + candidate["signals"]))
        return candidates

    result = _protected_ssh(settings, lambda _event: None, stop, deadline, operation,
                            "实验模型查找", runs_process=False)
    if result == STOPPED or stop.is_set():
        raise InterruptedError("已停止查找实验模型。")
    return result


def _local_choices(candidates, repos, request):
    options = []
    for row in candidates:
        if not isinstance(row, dict):
            continue
        path, files = row.get("path"), row.get("cachedFiles")
        if (not isinstance(path, str) or len(path) > 300 or not isinstance(files, (list, tuple))
                or not _complete_checkpoint(files, request["pipeline"])):
            continue
        matching = [repo for repo in repos if _matches_model(repo, row, qualified_only=True)]
        if not matching:
            matching = [repo for repo in repos if _matches_model(repo, row)]
        if len(matching) != 1:
            continue
        repo = matching[0]
        revision = posixpath.basename(path)
        pinned = bool(row.get("cachedRevision") and COMMIT.fullmatch(revision))
        option = {"value": path, "label": repo, "availability": "server", "repoId": repo,
                  "detail": "已核对服务器上的模型权重与加载文件。" if pinned else
                            "已核对服务器上的模型权重与加载文件，目录未记录提交版本。"}
        if pinned:
            option.update(revision=revision, source=f"{_HUB}{repo}/tree/{revision}")
        options.append(option)
    return options


def discover_baseline_model_choices(guided, assumptions, *, stop, deadline, local_lookup=None, read=read_public_resource):
    """Return verified model options per setting ID and concise discovery warnings."""
    rows = [row for row in assumptions[:_CASE_LIMIT] if row.get("kind") == "model"]
    requests = [request for row in rows if (request := _hints(row)) is not None]
    if not rows:
        return {}, []
    failures = {row["id"] for row in rows} - {request["id"] for request in requests}
    public_deadline = min(deadline - (7 if local_lookup else 0), monotonic() + 15)

    def fetch(path):
        if stop.is_set():
            raise InterruptedError("已停止查找实验模型。")
        until = min(public_deadline, monotonic() + 4)
        if until <= monotonic():
            raise TimeoutError()
        return json.loads(read(_HUB + path, stop=stop, deadline=until, max_bytes=768_000, allow_query="?" in path))

    def published(request):
        options = []
        attempted = set()
        failed = False

        def verify(repo):
            nonlocal failed
            key = repo.casefold()
            if key in attempted or len(attempted) >= 6 or len(options) >= _PUBLIC_LIMIT:
                return
            attempted.add(key)
            try:
                if (option := _hub_metadata(repo, request, fetch)) is not None:
                    options.append(option)
            except InterruptedError:
                raise
            except _ERRORS:
                failed = True

        for repo in request["repoIds"]:
            verify(repo)
        terms = request["terms"] or (("",) if len(options) < 2 else ())
        for term in terms[:2]:
            if len(attempted) >= 6 or len(options) >= _PUBLIC_LIMIT:
                break
            query = {"pipeline_tag": request["pipeline"], "sort": "downloads", "direction": -1, "limit": 5}
            if term:
                query["search"] = term
            try:
                result = fetch("api/models?" + urlencode(query))
                if isinstance(result, list):
                    for row in result[:5]:
                        if isinstance(row, dict) and (repo := _repo_id(row.get("id") or row.get("modelId"))):
                            verify(repo)
            except InterruptedError:
                raise
            except _ERRORS:
                failed = True
        return options, failed

    with ThreadPoolExecutor(max_workers=4) as executor:
        published_results = list(executor.map(published, requests))
    repos = {request["id"]: list(dict.fromkeys((*request["repoIds"], *(item["repoId"] for item in options))))
             for request, (options, _) in zip(requests, published_results)}
    queried_repos = list(dict.fromkeys(repo for request in requests for repo in repos[request["id"]]))
    server_candidates = []
    server_warning = ""
    if queried_repos and local_lookup is not None and not stop.is_set() and monotonic() < deadline:
        try:
            server_candidates = local_lookup(queried_repos[:_CASE_LIMIT], stop=stop, deadline=deadline) or []
        except InterruptedError:
            raise
        except (*_ERRORS, RuntimeError):
            server_warning = "本次未能完成实验服务器模型查找，可核对公开候选或填写已确认的路径。"
    options_by_id = {}
    warnings = [server_warning] if server_warning else []
    for request, (public, failed) in zip(requests, published_results):
        known = repos[request["id"]]
        distinct_local = {}
        for item in _stored_choices(guided, request, known) + _local_choices(server_candidates, known, request):
            distinct_local.setdefault(item["value"], item)
        local = list(distinct_local.values())[:_LOCAL_LIMIT]
        stored_versions = {(item["repoId"].casefold(), item["revision"]) for item in local if item.get("revision")}
        public = [item for item in public if (item["repoId"].casefold(), item["revision"]) not in stored_versions]
        options_by_id[request["id"]] = local + public
        if not (local or public):
            failures.add(request["id"])
        if failed:
            warnings.append(f"{request['label']} 的公开仓库查询未全部完成，请查看已有候选或稍后重试。")
    for row in rows:
        if row["id"] in failures:
            warnings.append(f"{row['label']} 尚无可核实的模型候选，可填写已确认的模型路径或版本。")
    return options_by_id, warnings
