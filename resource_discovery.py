"""Resolve experiment assets from references and immutable public provider metadata."""

import json
import re
from collections import deque
from pathlib import PurePosixPath
from time import monotonic
from urllib.parse import quote, unquote

import experiment_dependencies as dependencies
from dataset_transfer import DatasetTransferError, read_public_resource, validate_public_dataset_url
from github_client import RepositoryAPI
from github_datasets import github_documentation_media, is_github_explanatory_media_source, is_github_non_dataset_source
from resource_requirements import RESOURCE_ROLES


RESOURCE_KINDS = RESOURCE_ROLES
RESOURCE_PHASE = "查找并准备实验资源"
RESOURCE_LIMIT = 16
FILE_LIMIT = 500
ALIAS = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,63}\Z")
SLUG = re.compile(r"[A-Za-z0-9_][A-Za-z0-9_.-]{0,99}\Z")
COMMIT = re.compile(r"[a-f0-9]{40}\Z")
SHA256 = re.compile(r"[a-f0-9]{64}\Z")
URL = re.compile(r"https://(?:github\.com|raw\.githubusercontent\.com|huggingface\.co)/[^\s\"'`<>[\]{}()]+", re.I)
CODE_SUFFIXES = {".py", ".json", ".yaml", ".yml", ".txt", ".toml", ".cfg", ".ini", ".md"}
MODEL_SUFFIXES = {".safetensors", ".bin", ".pth", ".pt", ".ckpt", ".gguf", ".json", ".txt", ".model", ".tiktoken", ".jinja", ".yaml", ".yml"}
VIDEO_SUFFIXES = {".mp4", ".mov", ".mkv", ".webm", ".avi", ".m4v"}
FRAME_SUFFIXES = {".jpg", ".jpeg", ".png", ".webp"}
RECORD_SUFFIXES = {".json", ".jsonl", ".ndjson", ".csv", ".tsv", ".parquet", ".arrow"}
TAR = re.compile(r"(?P<base>.+\.(?:tar|tgz|tar\.gz|tar\.bz2|tar\.xz))(?P<part>\.part[a-z]{2}|\.[0-9]{3})?\Z", re.I)
_RAW_MEDIA = re.compile(r"(?:^|[_. -])(?:raw|original|source|src)(?:[_. -]|$)", re.I)
_DERIVED_MEDIA = re.compile(r"(?:^|[_. -])(?:chunked?|clips?|derived|processed|frames|samples?)(?:[_. -]|$)", re.I)

# Published dataset facts, keyed by the verified annotation digest. Other
# datasets can use explicit units in their annotations/config and provider files.
_OVO_ANNOTATION = "dc4a90daf26764dc8ab8b228ea4af864ba2ea50c2833ead8c9af6573f78ccf97"
_OVO_REPOSITORY = "JoeLeelyf/OVO-Bench"
_OVO_MEDIA_REVISION = "fec29e3385747b5642d995370143ba92d2819bd2"
_OVO_PARTS = (
    (10737418240, "440388e5bb67d169f54d1298a189128aa1ade29b874de8279a680a8494cbb4c0"),
    (10737418240, "d545ff026a1b4dffa2a197f24b8ad451268e74596c09100dd806215e58188703"),
    (10737418240, "f5e3b5d21d3f68d146c0ac89c0cedb06a8aa2f150eb2e285331e17dc1e695142"),
    (10737418240, "3a38ead4ccf2eed7ba37abdee01ca19b51891dea07c049366663e8c3546ea1fc"),
    (3392071680, "ede5cbcc4f4099eb42c4df5f316799c01ccb9f1cb07e347017e1eb354e6e5d6b"),
)


def media_annotation_contracts(datasets):
    return {item["name"]: {"sha256": _OVO_ANNOTATION, "units": {"realtime": "seconds"}}
            for item in datasets if (item["name"].casefold() == "ovo_bench_new.json"
                                      or item["source"].rsplit("/", 1)[-1] == "ovo_bench_new.json")}


def _published_ovo_media():
    base = f"https://huggingface.co/datasets/{_OVO_REPOSITORY}"
    files = []
    for letter, (size, digest) in zip("abcde", _OVO_PARTS):
        path = f"src_videos.tar.parta{letter}"
        files.append({"path": path, "size": size, "sha256": digest,
                      "source": f"{base}/resolve/{_OVO_MEDIA_REVISION}/{path}"})
    return {"source": f"{base}/tree/{_OVO_MEDIA_REVISION}", "provider": "huggingface", "repoKind": "dataset",
            "repoId": _OVO_REPOSITORY, "revision": _OVO_MEDIA_REVISION, "entry": "src_videos.tar",
            "archive": "tar", "files": files, "evidence": "OVO-Bench 发布方文档及固定版本文件清单"}


def is_pinned_ovo_media(resource):
    official = _published_ovo_media()
    fields = ("provider", "repoId", "revision", "entry", "archive", "files")
    return all(resource.get(field) == official[field] for field in fields)


def published_media_time_policy(resource, contract):
    """Check the source identity before granting a route's published EOF behavior."""
    if (resource.get("timePolicy") != "clip-at-video-end"
            or not contract.get("trusted_inventory") or not contract.get("trusted_sources")):
        return "strict"
    if is_pinned_ovo_media(resource):
        # The pinned OVO preparation script limits clips to the video duration.
        # OASIS's published evaluation metadata and runner also handle EOF.
        return "clip-at-video-end"
    return "strict"


def reference_links(text):
    return list(dict.fromkeys(match.split("#", 1)[0].rstrip(".,;:。；，/") for match in URL.findall(text or "")))[:20]


def blocked_resource_kinds(diagnostic):
    """Recover explicit missing roles from legacy generated entry-point diagnostics."""
    text = str(diagnostic or "")
    patterns = {
        "video": r"(?:no|missing|缺少)[^.!。]{0,100}(?:video(?:s| files)|timestamped frame|视频|帧序列)",
        "model": r"(?:no|missing|缺少)[^.!。]{0,100}(?:backbone checkpoint|model checkpoint|模型权重|检查点)",
        "baseline": r"(?:no|missing|缺少)[^.!。]{0,100}(?:original [^.!。]{0,60}implementation|原始基线|原版实现)",
        "scorer": r"(?:no|missing|缺少)[^.!。]{0,100}(?:scoring script|evaluation script|评分脚本|评测代码)",
    }
    return {kind for kind, pattern in patterns.items() if re.search(pattern, text, re.I)}


def _safe_path(path):
    return (isinstance(path, str) and 0 < len(path) <= 400
            and all(re.fullmatch(r"[A-Za-z0-9_+. @=-][A-Za-z0-9_+. @=-]{0,127}", p)
                    and p not in {".", ".."} for p in path.split("/")))


def _reference(url):
    try:
        parsed = validate_public_dataset_url(url)
    except ValueError:
        return None
    if parsed.port not in (None, 443):
        return None
    parts = [unquote(part) for part in parsed.path.strip("/").split("/")]
    host = parsed.hostname
    if host in {"github.com", "raw.githubusercontent.com"}:
        provider, kind = "github", "repo"
        owner_repo, rest = parts[:2], parts[2:]
        if host == "github.com" and rest:
            if rest[0] not in {"tree", "blob"} or len(rest) < 2:
                return None
            rest = rest[1:]
        if owner_repo:
            owner_repo[-1] = owner_repo[-1].removesuffix(".git")
    elif host == "huggingface.co":
        provider, kind = "huggingface", "model"
        if parts[0] == "datasets":
            kind = "dataset"
            parts.pop(0)
        owner_repo, rest = parts[:2], parts[2:]
        if rest:
            if rest[0] not in {"tree", "resolve", "blob"} or len(rest) < 2:
                return None
            rest = rest[1:]
    else:
        return None
    if len(owner_repo) != 2 or any(not SLUG.fullmatch(p) or p in {".", ".."} for p in owner_repo):
        return None
    revision = rest[0] if rest else ""
    path = "/".join(rest[1:])
    if ((revision and (not SLUG.fullmatch(revision) or revision in {".", ".."}))
            or (path and not _safe_path(path))):
        return None
    return provider, kind, "/".join(owner_repo), revision, path


def _github(ref, github):
    _, _, repo, revision, _ = ref
    api = f"/repos/{repo}"
    if not revision or github.client.configured:
        metadata = github.get(api)
    if not revision:
        revision = metadata.get("default_branch", "")
        if not isinstance(revision, str) or not SLUG.fullmatch(revision):
            raise ValueError("default branch")
    commit = github.get(f"{api}/commits/{revision}")
    pin, tree = commit.get("sha", ""), commit["commit"]["tree"]["sha"]
    if not COMMIT.fullmatch(pin) or not COMMIT.fullmatch(tree) or (COMMIT.fullmatch(revision) and revision != pin):
        raise ValueError("commit")
    listing = github.get(f"{api}/git/trees/{tree}?recursive=1", max_bytes=6 * 1024 * 1024)
    if listing.get("truncated") or not isinstance(listing.get("tree"), list):
        raise ValueError("incomplete tree")
    base = f"https://raw.githubusercontent.com/{repo}/{pin}/"
    files = {}
    for row in listing["tree"]:
        path, size, digest = row.get("path"), row.get("size"), row.get("sha", "")
        if (row.get("type") == "blob" and row.get("mode") in {"100644", "100755"} and _safe_path(path)
                and type(size) is int and size >= 0 and COMMIT.fullmatch(digest)):
            files[path] = {"path": path, "size": size, "gitSha": digest, "source": base + quote(path)}
    return pin, files, f"https://github.com/{repo}/tree/{pin}"


def _huggingface(ref, fetch):
    _, kind, repo, revision, _ = ref
    namespace = "datasets/" if kind == "dataset" else ""
    api = f"https://huggingface.co/api/{kind}s/{repo}"
    metadata = json.loads(fetch(f"{api}/revision/{revision or 'main'}"))
    pin = metadata.get("sha", "")
    if (not COMMIT.fullmatch(pin) or (COMMIT.fullmatch(revision) and revision != pin)
            or metadata.get("private") or metadata.get("gated")):
        raise ValueError("public immutable revision")
    # The provider's sibling manifest lets us detect a paginated or incomplete tree.
    siblings = {row.get("rfilename") for row in metadata["siblings"] if isinstance(row, dict)}
    listing = json.loads(fetch(f"{api}/tree/{pin}?recursive=true&expand=false&limit=1000", max_bytes=6 * 1024 * 1024))
    if not isinstance(listing, list) or not siblings or siblings - {row.get("path") for row in listing}:
        raise ValueError("incomplete tree")
    return _hf_files(namespace, repo, pin, listing)


def _hf_files(namespace, repo, pin, listing):
    base = f"https://huggingface.co/{namespace}{repo}"
    files = {}
    for row in listing:
        path, size = row.get("path"), row.get("size")
        if row.get("type") != "file" or not _safe_path(path) or type(size) is not int or size < 0:
            continue
        file = {"path": path, "size": size, "source": f"{base}/resolve/{pin}/{quote(path)}"}
        lfs = row.get("lfs")
        if lfs:
            digest = lfs.get("oid", "")
            if not SHA256.fullmatch(digest) or lfs.get("size") != size:
                continue
            file["sha256"] = digest
        else:
            digest = row.get("oid", "")
            if not COMMIT.fullmatch(digest):
                continue
            file["gitSha"] = digest
        files[path] = file
    return pin, files, f"{base}/tree/{pin}"


def _readme(files):
    return next((file for path, file in files.items() if path.lower() == "readme.md" and file["size"] <= 384_000), None)


def _archive_sets(files):
    groups = {}
    for path in files:
        match = TAR.fullmatch(path)
        if match:
            groups.setdefault(match["base"], {})[match["part"] or ""] = path
    result = {}
    for base, members in groups.items():
        parts = sorted(members)
        if parts == [""]:
            result[base] = [members[""]]
        elif parts and (parts == [f".part{chr(97 + i // 26)}{chr(97 + i % 26)}" for i in range(len(parts))]
                        or parts == [f".{i:03d}" for i in range(1, len(parts) + 1)]):
            result[base] = [members[part] for part in parts]
    return result


def _candidate_summary(entry):
    provider, kind, repo, _, _ = entry["ref"]
    files = entry["files"]
    return {"id": entry["id"], "source": entry["source"], "from": entry["evidence"], "provider": provider,
            "repositoryKind": kind, "repository": repo, "revision": entry["pin"],
            "readme": entry["readme"], "referencedPaths": entry["selected"],
            "archiveSets": [*list(_archive_sets(files)), *(path for path in files if path.lower().endswith('.zip'))][:20],
            "files": sorted(files, key=lambda path: (not bool(re.search(r"score|eval|annot|split|video|config", path, re.I)), path))[:60]}


def discover_catalog(datasets, evidence, stop, *, deadline, read=read_public_resource, github=None,
                     confirmed_models=(), suggestions=None):
    """Only selected inputs and approved model sources may initiate provider requests.

    A paper citation is evidence, not permission. A selected project's README can
    point to its own distribution on another host, but not authorize other projects.
    """
    queue = deque()
    selected_repos = set()
    suggested = set()

    def suggest(url, origin):
        if suggestions is None or len(suggestions) >= 12:
            return
        ref = _reference(url)
        if not ref or ref[1] == "model" or ref[:3] in selected_repos or ref[:3] in suggested:
            return
        provider, kind, repo = ref[:3]
        if kind == "repo" and not re.search(r"bench|dataset|corpus|annotations?", repo + "/" + ref[4], re.I):
            return
        base = "https://github.com/" if provider == "github" else "https://huggingface.co/datasets/"
        suggestions.append({"repoId": repo, "source": base + repo, "origin": origin[:140]})
        suggested.add(ref[:3])

    def related_links(text, ref, origin):
        related = []
        for link in reference_links(text):
            child = _reference(link)
            if not child or child[:3] in selected_repos:
                continue
            # A matching name alone or a mention in a comparison table is insufficient.
            if (child[0] != ref[0] and child[1] != "model" and ref[1] != "model"
                    and child[2].casefold() == ref[2].casefold()):
                related.append((link, origin, False, True, text[:64000]))
            else:
                suggest(link, origin)
        return related

    for item in datasets:
        source = item["source"]
        if not is_github_non_dataset_source(source):
            queue.append((source, f"已选输入 {item['name']}", True, True, ""))
            if ref := _reference(source):
                selected_repos.add(ref[:3])
    for url in confirmed_models:
        if (ref := _reference(url)) and ref[1] == "model":
            queue.append((url, "已确认的文献模型版本", False, False, ""))
    for label, material in evidence:
        for url in reference_links(material):
            suggest(url, label)

    def fetch(url, max_bytes=1024 * 1024):
        return read(url, stop=stop, deadline=deadline, max_bytes=max_bytes, allow_query="?" in url)

    api = RepositoryAPI(github, read, stop, deadline)
    catalog, attempted, warnings = {}, set(), []
    while queue and len(attempted) < 12 and monotonic() < deadline:
        if stop.is_set():
            raise InterruptedError("已停止查找实验资源。")
        url, origin, expand, dataset_source, dataset_document = queue.popleft()
        if (ref := _reference(url)) is None:
            continue
        key, selected = ref[:4], ref[4]
        if key in attempted:
            if key in catalog:
                entry = catalog[key]
                entry["datasetSource"] |= dataset_source
                if dataset_document and dataset_document not in entry["datasetDocs"]:
                    entry["datasetDocs"].append(dataset_document)
                if selected in entry["files"] and selected not in entry["selected"]:
                    entry["selected"].append(selected)
            continue
        attempted.add(key)
        try:
            if ref[0] == "github":
                pin, files, source = _github(ref, api)
            else:
                pin, files, source = _huggingface(ref, fetch)
        except (DatasetTransferError, OSError, ValueError, TypeError, KeyError, AttributeError) as error:
            detail = f" {error}" if isinstance(error, DatasetTransferError) else ""
            warnings.append(f"无法核实公开仓库 {ref[2]} 的版本和文件清单。来源为{origin}。{detail}")
            if dataset_source and expand and ref[0] == "github" and COMMIT.fullmatch(ref[3]):
                # Public API rate limits can differ from raw fixed-version access.
                readme_url = f"https://raw.githubusercontent.com/{ref[2]}/{ref[3]}/README.md"
                try:
                    readme = fetch(readme_url, max_bytes=384_000).decode("utf-8", errors="replace")
                    links = related_links(readme, ref, f"{ref[2]} 固定版本说明")
                    queue.extendleft(reversed(links))
                except (DatasetTransferError, OSError, ValueError):
                    pass
            continue
        readme = ""
        if (document := _readme(files)) is not None:
            try:
                readme = fetch(document["source"], max_bytes=384_000).decode("utf-8", errors="replace")
            except (DatasetTransferError, OSError, ValueError):
                pass
        if ref[0] == "github" and readme:
            documentation_media = github_documentation_media(readme, repository=ref[2])
            files = {path: file for path, file in files.items() if not is_github_explanatory_media_source(
                file["source"], documentation_media=documentation_media)}
        catalog[key] = {"id": f"source-{len(catalog) + 1}", "ref": ref, "files": files, "pin": pin, "direct": expand,
                        "source": source, "evidence": origin, "selected": [selected] if selected in files else [],
                        "readme": readme[:4200], "datasetSource": dataset_source,
                        "datasetDocs": [dataset_document] if dataset_document else []}
        if expand and dataset_source and readme:
            queue.extendleft(reversed(related_links(readme, ref, f"{ref[2]} 官方说明")))
    if suggestions:
        # A citation can also be a selected project's authorized distribution.
        visited = {key[:3] for key in attempted}
        suggestions[:] = [item for item in suggestions if _reference(item["source"])[:3] not in visited]
    entries = list(catalog.values())
    return entries, [_candidate_summary(entry) for entry in entries], warnings


def resolve_route_media(intent, contract, catalog, *, confirmed_end=False):
    """Choose only a single published source tied to the selected annotations."""
    if contract.get("trusted_sources"):
        if not contract.get("trusted_inventory"):
            return None, "已准备的标注包含不同来源的视频引用，单个原始视频发布版本无法对应整份清单。"
        selected = _published_ovo_media()
        if confirmed_end or re.search(r"(?<![A-Za-z0-9])OASIS(?![A-Za-z0-9])", intent.get("routeLabel", ""), re.I):
            selected["timePolicy"] = "clip-at-video-end"
    else:
        references = contract["references"]
        paths = {row.get("path") for row in references}
        loose, archives = {}, {}
        for entry in catalog:
            provider, repo_kind, repo, _, _ = entry["ref"]
            if not entry.get("datasetSource") or repo_kind == "model":
                continue
            common = {"source": entry["source"], "provider": provider, "repoKind": repo_kind, "repoId": repo,
                      "revision": entry["pin"], "evidence": entry["evidence"]}
            files = entry["files"]
            first = min(paths) if paths and None not in paths else ""
            if first and len(paths) <= FILE_LIMIT:
                for file in files:
                    if file != first and not file.endswith("/" + first):
                        continue
                    prefix = file[:-len(first)]
                    if _DERIVED_MEDIA.search(prefix.replace("/", " ")):
                        continue
                    candidates = [files.get(prefix + name) for name in sorted(paths)]
                    if all(candidates):
                        loose[(entry["source"], prefix)] = dict(common, entry=prefix.rstrip("/"), archive="",
                                                               files=candidates)
            for path in [*_archive_sets(files), *(name for name in files if name.lower().endswith(".zip"))]:
                name = PurePosixPath(path).name
                documents = [entry["readme"], *entry.get("datasetDocs", ())]
                if (not _RAW_MEDIA.search(name) or _DERIVED_MEDIA.search(name)
                        or not any(name in document for document in documents)
                        or not re.search(r"video|media|视频", name, re.I)):
                    continue
                members, archive = _pick(entry, "video", path)
                if members and len(members) <= FILE_LIMIT:
                    archives[(entry["source"], path)] = dict(common, entry=path, archive=archive, files=members)
        choices = loose or archives
        selected = next(iter(choices.values())) if len(choices) == 1 else None
        if selected is None:
            detail = ("找到多个可用的发布来源，无法唯一确认应使用的原始视频版本。" if choices
                      else "所选数据集的发布清单尚未提供可确认的原始视频来源。")
            return None, detail
    return dict(selected, id=intent.get("alias") or intent["id"], kind="video", label=intent["label"],
                requirementId=intent["id"], stage=intent.get("stage", ""),
                aliasFromContract=bool(intent.get("alias"))), ""


def _pick(entry, kind, path):
    provider, repository_kind, _, _, _ = entry["ref"]
    files = entry["files"]
    if kind == "generator":
        kind = "model" if repository_kind == "model" else "code"
    if kind == "events" and path.endswith(".py"):
        kind = "code"
    if kind in {"baseline", "scorer", "code"}:
        if (provider != "github" or not entry["direct"] or (kind == "scorer" and not path)
                or (path and (path not in files or not path.endswith(".py")))):
            return [], ""
        return [file for p, file in files.items() if PurePosixPath(p).suffix.lower() in CODE_SUFFIXES
                and not any(part.startswith(".") or part.lower() in {"examples", "docs", "tests", "results", "outputs", "predictions"}
                            for part in PurePosixPath(p).parts[:-1])], ""
    if kind == "model":
        if repository_kind != "model" or path:
            return [], ""
        selected = [file for p, file in files.items() if PurePosixPath(p).suffix.lower() in MODEL_SUFFIXES
                    and not p.startswith(".")]
        weights = [file for file in selected if PurePosixPath(file["path"]).suffix.lower() in
                   {".safetensors", ".bin", ".pth", ".pt", ".ckpt", ".gguf"}]
        if any(file["path"].endswith(".safetensors") for file in weights):
            # Prefer the non-executable weight format when repositories mirror the same weights as PyTorch binaries.
            selected = [file for file in selected if not file["path"].endswith((".bin", ".bin.index.json"))]
        return (selected if weights else []), ""
    if kind in {"data", "video"} and path in _archive_sets(files):
        return [files[p] for p in _archive_sets(files)[path]], "tar"
    if path in files and is_github_non_dataset_source(files[path]["source"]):
        return [], ""
    if kind in {"data", "video"} and path in files and path.lower().endswith(".zip"):
        return [files[path]], "zip"
    if path in files:
        suffix = PurePosixPath(path).suffix.lower()
        if (kind in {"video", "events", "labels", "unknown"}
                and suffix not in (VIDEO_SUFFIXES if kind == "video" else RECORD_SUFFIXES if kind != "unknown" else ())):
            return [], ""
        return [files[path]], ""
    if kind == "video":
        files_in_scope = [file for p, file in files.items() if (not path or p.startswith(path.rstrip("/") + "/"))
                          and not is_github_non_dataset_source(file["source"])]
        clips = [file for file in files_in_scope if PurePosixPath(file["path"]).suffix.lower() in VIDEO_SUFFIXES]
        if clips or not path:
            return clips, ""
        # A directory of image files can only be a timed frame bank with a corresponding index.
        frames = [file for file in files_in_scope if PurePosixPath(file["path"]).suffix.lower() in FRAME_SUFFIXES]
        indices = [file for file in files_in_scope if PurePosixPath(file["path"]).suffix.lower() in RECORD_SUFFIXES
                   and re.search(r"timestamp|frame.?index|manifest", PurePosixPath(file["path"]).stem, re.I)]
        return (frames + indices if frames and indices else []), ""
    return [], ""


_INDEPENDENT = re.compile(
    r"人工(?:编写|标注|审核)|独立(?:固定)?(?:评测|标注|真值)|标准答案|评测标签|真值|"
    r"\b(?:ground[ -]?truth|gold labels?|human[- ](?:labeled|annotated|written)|independent labels?)\b", re.I)
_EXCLUDED_LABELS = re.compile(
    r"(?:禁止|严禁|不得|不能|不要|无需|不可|不)(?:使用|读取|访问|利用|依赖|引入|接触|泄露|泄漏|暴露|包含|生成|构造|伪造|从)?"
    r"(?:问答|评测|测试|答案|问题|任何|官方|独立)?(?:真值|标准答案|人工标注|评测标签)|"
    r"(?:真值|标准答案|评测标签)(?:字段|信息)?(?:仅|只)(?:保留|提供|开放)?(?:用于|供|给|作)(?:官方)?(?:评分|评估|评测)|"
    r"(?:真值|标准答案|评测标签)(?:字段)?(?:不得|禁止|不能|不可|不)(?:进入|用于|参与|传入|提供给|泄露给)|"
    r"\b(?:without|do not|never)(?: using| use| reading| read| accessing| access)? (?:ground[ -]?truth|gold labels?)\b|"
    r"\b(?:ground[ -]?truth|gold labels?) (?:is |are )?(?:only for (?:evaluation|scoring)|for (?:evaluation|scoring) only)\b", re.I)


def _needs_annotation(text):
    # "禁止使用问答真值" describes a restriction on memory generation.
    return bool(_INDEPENDENT.search(_EXCLUDED_LABELS.sub("", text)))


def _label_boundary(text, stage):
    """A report may compare against existing references, never create its own truth."""
    text = re.sub(r"(?:禁止|不得|不能|不可|不)(?:生成|构造|伪造)(?:真值|标准答案|评测标签)", "", text)
    if re.search(r"(?:生成|构造|合成|编造|伪造|充当|替代)(?:新的|评测|独立|官方)?(?:真值|标准答案|评测标签)|"
                 r"(?:generate|invent|synthesize|fabricate) (?:the )?(?:ground[ -]?truth|gold labels?)", text, re.I):
        return True
    if stage == "report" and re.search(r"评分|评测|评估|统计|scor|evaluat|metric", text, re.I):
        text = re.sub(
            r"(?:依据|使用|基于|读取|对照|核对|比对|结合|匹配|与|和|按|根据)(?:已有|已绑定|原始|官方|冻结|独立|人工|问答|评测|的){0,4}"
            r"(?:真值|标准答案|评测标签)|(?:compare against|against|using|read) (?:the )?(?:official |existing )?"
            r"(?:ground[ -]?truth|gold labels?)", "", text, flags=re.I)
    return _needs_annotation(text)


def resolve_requirements(proposal, catalog, datasets, *, cited_material, required_kinds=(), required_rows=(),
                         inspection=(), derived=None, model_aliases=(), pinned=(), external=None, parameters=None):
    """Validate model suggestions against source evidence and exact provider file manifests."""
    requirements = proposal.get("requirements")
    if not isinstance(requirements, list) or len(requirements) > RESOURCE_LIMIT:
        raise ValueError("实验资源需求清单无效。")
    sources = {item["id"]: item for item in catalog}
    selected = {item["name"].casefold(): item for item in datasets}
    requested = {row["id"]: row for row in required_rows}
    normalized = " ".join(cited_material.split()).casefold()
    fixed = {}
    for url in reference_links(cited_material):
        ref = _reference(url)
        if ref and COMMIT.fullmatch(ref[3]):
            fixed.setdefault(ref[:3], set()).add(ref[3])
    manifest, missing, seen, checked = [], [], {}, set()
    inspected = {r["name"] for r in inspection if r.get("status") in {"partial", "complete"}
                 and r.get("kind") in {"file", "directory"}}
    media_only = {r["name"] for r in inspection if r.get("format") in {"image", "video"} or
                  ((r.get("structure") or {}).get("mediaFiles", 0) > 0
                   and "labels" not in (r.get("structure") or {}).get("features", []))}
    pending_outputs = []
    aliases = {r["name"] for r in datasets} | {r["id"] for r in pinned} | set(model_aliases)
    aliases.update(r["alias"] for r in requirements if isinstance(r, dict) and isinstance(r.get("alias"), str))
    handled = set()
    for intent in required_rows:
        alias = intent.get("alias")
        bound = selected.get(alias.casefold()) if alias else None
        if not bound or bound["name"] != alias:
            continue
        if intent["role"] == "labels" and alias in media_only:
            continue
        if bound["source"].startswith("/") or (intent["role"] in {"labels", "events", "data"} and alias in inspected):
            handled.add(intent["id"])
    for row in requirements:
        if not isinstance(row, dict):
            raise ValueError("实验资源需求记录无效。")
        kind, alias = row.get("kind"), row.get("alias", "")
        requirement_id = row.get("requirementId")
        intent = requested.get(requirement_id) if isinstance(requirement_id, str) else None
        if requested and (not intent or kind != intent["role"] or requirement_id in handled):
            continue
        if intent and intent.get("alias"):
            alias = intent["alias"]
        quote_text = " ".join(str(row.get("evidence") or "").split())[:300]
        if not isinstance(kind, str) or kind not in RESOURCE_KINDS or not isinstance(alias, str) or not ALIAS.fullmatch(alias):
            raise ValueError("实验资源类型或别名无效。")
        # Distinct steps may explicitly request one model. The workbench verifies
        # the repository and path before exposing a shared alias to the runner.
        shared_model = kind == "model" and intent and intent.get("alias") == alias
        if alias.casefold() in seen and not (shared_model and seen[alias.casefold()] == alias):
            raise ValueError(f"实验资源别名「{alias}」重复，请为不同资源指定不同别名。")
        if len(quote_text) < 6 or quote_text.casefold() not in normalized:
            if intent:
                quote_text = intent["detail"]
            elif kind not in required_kinds:
                if derived is not None and kind in ("data", "events") and row.get("delivery") in ("derive", "state"):
                    missing.append(dict(kind=kind, alias=alias, label=str(row.get("label") or alias)[:140],
                                        dependencyIssue="plan", field="evidence", evidence=quote_text,
                                        status="evidence 需要引用至少 6 个字符的连续研究方案原文"))
                continue
            else:
                quote_text = "上轮实验明确要求此资源。"
        label = intent["label"] if intent else " ".join(str(row.get("label") or alias).split())[:140]
        seen[alias.casefold()] = alias if shared_model else None
        checked.add(kind)
        if intent:
            handled.add(requirement_id)
        existing = selected.get(alias.casefold())
        model_role = row.get("modelRole") if row.get("modelRole") in ("baseline", "evaluation") else "candidate"
        source = sources.get(str(row.get("candidate") or ""))
        path = row.get("path") or ""
        delivery = row.get("delivery")
        stage = row.get("stage") or ("freeze" if row.get("manifest") is True else "run")
        manual = kind == "labels" or _needs_annotation(label) or _label_boundary(quote_text, stage)
        if delivery in ("derive", "state") and derived is not None:
            # A proposed transformation cannot change a frozen input contract or
            # turn independent annotations into model-generated observations.
            inputs, keys = dependencies.split_inputs(row.get("inputs"), parameters or {}, aliases)
            method = row.get("method")
            primary = row.get("manifest") is True
            reason = dependencies.plan_error(row, inputs, method, stage, primary, existing)
            if not reason and _label_boundary(method, stage):
                reason = "method 涉及独立标注或真值，请明确隔离规则，仅在评分时读取已有答案，禁止用预测生成真值"
            if not reason and (intent or kind in required_kinds):
                reason = "已有外部输入约定，不能将其改为内部生成"
            if not reason and not manual and kind in {"events", "data"}:
                pending_outputs.append({"alias": alias, "kind": kind, "label": label, "evidence": quote_text,
                                        "inputs": list(dict.fromkeys(inputs)), "method": method.strip(),
                                        **({"protocolKeys": keys} if keys else {}),
                                        "delivery": delivery, "stage": stage, "manifest": primary,
                                        "needsMedia": delivery == "derive" and (row.get("needsMedia") is True or
                                            stage != "report" and bool(re.search(
                                            r"保存.{0,8}关键帧|读取.{0,8}画面|提取.{0,8}视频帧|从视频生成|视觉事件描述|extract (?:key ?)?frames",
                                            method + " " + quote_text, re.I))),
                                        "output": f"derived/{alias}.jsonl" if delivery == "derive" else ""})
                continue
            if not manual and kind in {"events", "data"}:
                missing.append(_unresolved(intent) if intent else dict(
                        kind=kind, label=label, alias=alias, evidence=quote_text, dependencyIssue="plan",
                        status=reason, stage=stage if stage in dependencies.STAGES else "", field=reason.split(" ")[0]))
                continue
        if manual and kind in {"data", "labels", "events"} and (delivery in ("derive", "state") or
                (existing and (alias in media_only or
                               (not intent and (existing["name"] != alias or alias not in inspected))))):
            missing.append(_unresolved(intent) if intent else dict(kind=kind, label=label, alias=alias, evidence=quote_text))
            continue
        if row.get("delivery") == "manual":
            source = None
        direct = kind in {"data", "config"} or (kind in {"labels", "events"} and alias in inspected)
        if existing and direct and existing["name"] == alias and not is_github_non_dataset_source(existing["source"]):
            continue
        # Manual absolute-path inputs carry user authorization, unlike guessed paths or provider search matches.
        if (existing and existing["source"].startswith("/") and not is_github_non_dataset_source(existing["source"])
                and ((intent and intent.get("alias") == alias) or _manual_role(existing, kind, quote_text))):
            continue
        if source and source["ref"][1] == "model" and kind not in {"model", "generator"}:
            source = None
        if source and source["pin"] not in fixed.get(source["ref"][:3], {source["pin"]}):
            source = None
        if source and (kind in {"model", "baseline"} or kind == "generator" and source["ref"][1] == "model"):
            repo = source["ref"][2]
            match = repo.rsplit("/", 1)[-1].casefold() in quote_text.casefold()
            if not match:
                source = None
        files, archive = _pick(source, kind, path) if source and isinstance(path, str) and (not path or _safe_path(path)) else ([], "")
        if not files or len(files) > FILE_LIMIT or existing:
            missing.append(_unresolved(intent) if intent else {"kind": kind, "label": label, "alias": alias, "evidence": quote_text})
            if kind == "model":
                missing[-1].update(modelRole=model_role, alias=alias, required=True)
            continue
        provider, repository_kind, repo, _, _ = source["ref"]
        manifest.append({"id": alias, "kind": kind, "label": label, "source": source["source"], "provider": provider,
                         "repoId": repo, "repoKind": repository_kind, "revision": source["pin"], "entry": path,
                         "evidence": source["evidence"], "archive": archive, "files": files})
        if repository_kind == "model":
            manifest[-1]["modelRole"] = model_role
        if intent:
            manifest[-1].update(requirementId=requirement_id, stage=intent.get("stage", ""),
                                aliasFromContract=bool(intent.get("alias")))
    missing.extend(_unresolved(row) for row in required_rows if row["id"] not in handled)
    for kind in sorted(set(required_kinds) - checked):
        missing.append({"kind": kind, "label": {"video": "视频或带时间戳的帧", "model": "协议指定的模型检查点",
                        "baseline": "原始基线实现", "scorer": "协议指定的评测代码"}.get(kind, kind),
                        "evidence": "上轮实验明确要求此资源。",
                        **({"alias": "required_model", "required": True} if kind == "model" else {})})
    sources, media = dependencies.external_inputs(datasets, inspection, [*pinned, *manifest], model_aliases)
    if external is not None:
        external.update(sources)
    if pending_outputs:
        dependencies.plan_nodes(pending_outputs, sources, media, missing, derived)
    for item in missing:
        if not item.get("dependencyIssue") and item["kind"] in {"events", "labels", "data"} and (item["kind"] == "labels" or
                _needs_annotation(item["label"] + " " + item.get("evidence", ""))):
            item.update(status="需要研究者确认标注来源", decision="annotation",
                        action="请绑定已有独立标注，或先完成独立标注。也可另选已有正式评测的方案，须重新确认评测口径。不能用模型输出替代真值。")
    return manifest, missing


def _manual_role(row, kind, evidence):
    name = row["name"].casefold()
    terms = {"video": ("video", "frames", "media"), "model": ("model", "weights", "checkpoint", "backbone"),
             "baseline": ("baseline", "implementation", "original", "method"), "scorer": ("score", "eval", "metric"),
             "code": ("code", "source", "implementation"), "events": ("event", "descriptor"),
             "labels": ("label", "ground-truth", "gold"), "generator": ("generator", "model")}
    return any(term in name for term in terms.get(kind, ())) or (len(name) >= 4 and name in evidence.casefold())


def _unresolved(requirement):
    return {**({"alias": requirement["alias"]} if requirement.get("alias") else {}),
            **({"alias": requirement.get("alias") or requirement["id"], "required": True} if requirement["role"] == "model" else {}),
            "requirementId": requirement["id"], "kind": requirement["role"], "label": requirement["label"],
            "evidence": requirement["detail"], "routeId": requirement["routeId"],
            **({"stage": requirement["stage"]} if requirement.get("stage") else {})}
