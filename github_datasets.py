"""Find public GitHub datasets and verified direct-file candidates."""

from base64 import b64decode
from binascii import Error as Base64Error
from bisect import bisect_right
from hashlib import sha256
from html.parser import HTMLParser
import posixpath
import re
from threading import Event
from time import monotonic
import unicodedata
from urllib.parse import quote, unquote, urlencode, urlsplit

from dataset_transfer import DatasetTransferError
from github_client import GitHubClient, GitHubError


SEARCH_LIMIT = 3
REPOSITORY_LIMIT = 5
FILES_PER_REPOSITORY = 6
CALL_LIMIT = SEARCH_LIMIT + REPOSITORY_LIMIT * 4
LOOKUP_SECONDS = 22.0
REQUEST_SECONDS = 3.5
SMALL_RESPONSE = 1_200_000
TREE_RESPONSE = 3_000_000
README_BYTES = 180_000

OWNER_NAME = re.compile(r"[A-Za-z0-9][A-Za-z0-9-]{0,38}")
REPOSITORY_NAME = re.compile(r"[A-Za-z0-9_][A-Za-z0-9_.-]{0,99}")
OBJECT_SHA = re.compile(r"[a-fA-F0-9]{40}(?:[a-fA-F0-9]{24})?")
TOKEN_WORDS = re.compile(r"\b(?:api\s*[-_.]?\s*key|password|secret|credential|private|token)\b", re.I)
SENSITIVE_WORD = re.compile(r"\b(?:sk[-_]|gh[pousr]_|github_pat_)[A-Za-z0-9_-]+", re.I)
ABBREVIATION = re.compile(
    r"\b(?:[A-Z]{2,}[A-Z0-9]*(?:[ -][A-Z0-9]{1,6})?|[A-Za-z]{2,}[0-9][A-Za-z0-9-]{0,20}|"
    r"[a-z]+[A-Z][A-Za-z0-9-]{2,20}|[A-Z][a-z]+[A-Z][A-Za-z0-9-]{1,20})\b"
)
PUBLIC_DATA_NAMES = re.compile(
    r"(?<![A-Za-z0-9])(?:Cityscapes|ImageNet|OpenImages|Open Images|Fashion[- ]?MNIST|"
    r"EuroSAT|Places365|MegaDepth|LAION|SQuAD|WikiText|Yelp Reviews|arXiv|PubMed|"
    r"Common Voice|LibriSpeech|ImageWoof|ImageNette|Stanford Cars|Caltech[- ]?101|"
    r"Oxford[- ]?IIIT Pet|HumanEva|Human3[.]6M|WholeBody|iNaturalist|Semi-Aves|"
    r"Kinetics[- ]?\d{3}|Food[- ]?101|WebVision|OpenMIC|MedMNIST)(?![A-Za-z0-9])",
    re.I,
)
GENERIC_WORDS = frozenset({
    "AI", "API", "CPU", "CV", "DATASET", "DL", "DOI", "GPU", "IOU", "JSON", "ML", "NONE", "PDF", "ROC",
    "RGB", "SOTA", "TBD", "UNKNOWN", "URL", "VALIDATION", "TRAIN", "TEST", "VOCABULARY",
})
SPECIFIC_DATA = frozenset({
    ".csv", ".csv.gz", ".tsv", ".tsv.gz", ".parquet", ".arrow", ".feather", ".jsonl", ".jsonl.gz",
    ".ndjson", ".h5", ".hdf5", ".hdf", ".mat", ".npz", ".npy", ".tfrecord", ".tfrecords", ".sav",
    ".geojson", ".shp", ".grib", ".grib2", ".nc", ".nc4", ".zarr", ".fasta", ".fastq", ".fits",
})
IMAGE_DATA = frozenset({".jpg", ".jpeg", ".png", ".webp", ".bmp", ".tif", ".tiff"})
MEDIA_DATA = IMAGE_DATA | frozenset({".wav", ".flac", ".mp3", ".mp4", ".webm"})
LABELED_DATA = MEDIA_DATA | frozenset({
    ".json", ".txt", ".xlsx", ".xls", ".xml", ".nii", ".nii.gz", ".dcm", ".ply", ".pcd", ".las",
})
ARCHIVES = frozenset({".zip", ".7z", ".tar.gz", ".tar.bz2", ".tar.xz", ".tgz", ".tar"})
DATA_SUFFIXES = tuple(sorted(SPECIFIC_DATA | LABELED_DATA | ARCHIVES, key=len, reverse=True))
DATA_PATH = re.compile(
    r"(?:^|[._/\-\s])(?:data|datasets?|benchmarks?|labels?|annotations?|ground[-_. ]?truth|train(?:ing)?|"
    r"val(?:idation)?|test(?:ing)?|splits?|sample[s]?|images?|videos?|frames?|audio|spectra|"
    r"measurements?|masks?|captions?|metadata|corpus|point[-_. ]?clouds?)(?=$|[._/\-\s])", re.I,
)
NON_DATA = re.compile(
    r"(?:^|[._/\-\s])(?:readme|license|changelog|logo|icon|website|node_modules|vendor|config|"
    r"metrics|checkpoint[s]?|weights?|executables?|installers?|binaries|binary|sdk|cli|source[-_. ]?code|"
    r"src|dist|build|wheels?)(?=$|[._/\-\s])", re.I,
)
SOURCE_ARCHIVE = re.compile(
    r"(?:^|[._/\-\s])(?:sources?|code|binary|bundle|release|installer|linux|win(?:32|64|dows)?|"
    r"macos|darwin|amd64|x86_64|arm64)(?=$|[._/\-\s])", re.I,
)
WINDOWS_DEVICE = re.compile(r"(?:CON|PRN|AUX|NUL|COM[1-9]|LPT[1-9])(?:\.|$)", re.I)
RESULT_DIRECTORIES = frozenset({"result", "results", "prediction", "predictions"})
DOCUMENTATION_MEDIA_DIRECTORIES = frozenset({
    ".github", "doc", "docs", "documentation", "paper", "papers", "fig", "figs", "figures", "plots",
    "charts", "demo", "demos", "screenshots", "readme-assets", "paper-figures", "leaderboard",
})
DATA_MEDIA_DIRECTORIES = frozenset({
    "data", "dataset", "datasets", "train", "training", "val", "valid", "validation", "test", "testing",
    "splits", "annotations", "labels", "ground-truth", "ground_truth", "masks", "frames", "samples",
})
GENERIC_IMAGE_DIRECTORIES = frozenset({"image", "images", "img", "imgs"})
PRESENTATION_MEDIA_NAMES = frozenset({
    "model", "method", "framework", "architecture", "pipeline", "workflow", "overview", "performance",
    "figure", "chart", "statistics", "distribution", "demo", "examples",
})
PRESENTATION_MEDIA_STEM = re.compile(
    r"(?:^|[._\-\s])(?:camera[._\-\s]*ready|leaderboards?|readme|screenshots?|teasers?|banners?|"
    r"logos?|icons?|visuali[sz]ations?|fig(?:ure)?[._\-\s]*\d+[a-z]?|demo[._\-\s]+(?:videos?|clips?)|"
    r"qualitative[._\-\s]+(?:comparisons?|results?))"
    r"(?=$|[._\-\s])"
    r"|^(?:data|dataset)[._\-\s]+(?:durations?|num(?:bers?)?|counts?|stats?|statistics?|distribution|composition|"
    r"overview|examples?)(?=$|[._\-\s])"
    r"|^video[._\-\s]*(?:cot|chain[._\-\s]*of[._\-\s]*time)$"
    r"|论文配图|示意图|排行榜|截图",
    re.I,
)
PRESENTATION_DESCRIPTION = re.compile(
    r"\b(?:figures?\s+(?:\d+[a-z]?|showing)|diagrams?|flowcharts?|illustrations?|infographics?|workflow|architecture|overview|teasers?|"
    r"leaderboards?|visuali[sz]ations?|statistics|distributions?|performance comparison|chain[- ]of[- ]time|"
    r"experimental results)\b|论文配图|示意图|排行榜|架构图|流程图|分布图|统计图",
    re.I,
)
DATA_SAMPLE_DESCRIPTION = re.compile(
    r"\b(?:sample|example|input|frame|image)\s+(?:from|in)\s+(?:the\s+)?"
    r"(?:dataset|training set|validation set|test set)\b|数据集样本|训练集样本|测试集样本",
    re.I,
)
MARKDOWN_IMAGE = re.compile(
    r'!\[([^\]\r\n]{0,400})\]\([ \t]*(?:<([^>\r\n]{1,600})>|([^()\s]{1,600}))'
    r'(?:[ \t]+["\']([^\r\n]{0,400}?)["\'])?[ \t]*\)'
)
STANDARD_SOURCE_FILES = frozenset({
    "package.json", "package-lock.json", "tsconfig.json", "composer.json", "pom.xml", "project.xml",
})


class _LookupStopped(ValueError):
    pass


class _CallFailure(ValueError):
    pass


def _safe_query(value):
    if not isinstance(value, str):
        return ""
    value = " ".join(unicodedata.normalize("NFKC", value).strip().split()).strip("-_.+")
    if not 2 <= len(value) <= 110 or TOKEN_WORDS.search(value) or SENSITIVE_WORD.search(value):
        return ""
    if not all(char.isalnum() or char in " -_.+" for char in value):
        return ""
    words = value.split()
    if len(words) > 8:
        return ""
    if sum(char.isalpha() for char in value) < 2 or value.lower() in {"unknown", "dataset", "data", "benchmark", "现有材料未说明"}:
        return ""
    return value


def _queries(direction, analyses):
    explicit = direction.get("datasetQueries") or []
    if not isinstance(explicit, list):
        explicit = []
    queries = []
    seen = set()

    def add(value):
        value = _safe_query(value)
        if value and value.casefold() not in seen and len(queries) < SEARCH_LIMIT:
            queries.append(value)
            seen.add(value.casefold())

    for value in explicit[:12]:
        add(value)
    if queries:
        return queries

    # Fall back to short named entities from public dataset evidence, never whole task text.
    paper_id = direction.get("paperId") or direction.get("referencePaperId")
    ordered = [row for row in analyses if isinstance(row, dict)] if isinstance(analyses, list) else []
    ordered.sort(key=lambda row: row.get("paperId") != paper_id)
    for row in ordered[:6]:
        fields = row.get("datasets")
        if not isinstance(fields, list):
            continue
        for label in fields[:8]:
            if not isinstance(label, str):
                continue
            sample = label[:350]
            names = sorted(
                (*ABBREVIATION.finditer(sample), *PUBLIC_DATA_NAMES.finditer(sample)),
                key=lambda match: (match.start(), -len(match.group())),
            )
            matched = [match.group() for match in names
                       if match.group().upper() not in GENERIC_WORDS and not TOKEN_WORDS.search(match.group())]
            for term in matched[:4]:
                add(term + " dataset")
            if not matched and len(label.split()) <= 4:
                term = _safe_query(label)
                if term:
                    add(term if "dataset" in term.casefold() or "数据集" in term else term + " dataset")
    keywords = direction.get("keywords")
    if isinstance(keywords, list):
        for label in keywords[:8]:
            term = _safe_query(label)
            if term:
                add(term if "dataset" in term.casefold() or "数据集" in term else term + " dataset")
    return queries


class _GitHub:
    def __init__(self, stop, client):
        self.stop = stop or Event()
        self.client = client
        self.deadline = monotonic() + LOOKUP_SECONDS
        self.calls = 0
        self.warning = ""

    def remaining(self):
        if self.stop is not None and self.stop.is_set():
            raise _LookupStopped("GitHub 数据查找已停止。")
        remaining = self.deadline - monotonic()
        if remaining <= 0:
            raise _LookupStopped("GitHub 查找已达到本轮时间上限。")
        return remaining

    def get(self, endpoint, limit=SMALL_RESPONSE):
        self.remaining()
        if self.calls >= CALL_LIMIT:
            raise _LookupStopped("GitHub 查找已达到本轮请求上限。")
        if not endpoint.startswith(("/search/repositories?", "/repos/")):
            raise _CallFailure("GitHub 查找接口路径无效。")
        self.calls += 1
        try:
            return self.client.get(endpoint, stop=self.stop, max_bytes=limit,
                                   deadline=min(self.deadline, monotonic() + REQUEST_SECONDS))
        except GitHubError as exc:
            if exc.status in (404, 409):
                return None
            if exc.halt:
                raise _LookupStopped(str(exc)) from exc
            raise _CallFailure(str(exc)) from exc
        except (DatasetTransferError, OSError) as exc:
            raise _CallFailure(f"GitHub 查找未完成。{exc}") from exc


def _text(value, limit):
    return " ".join(value.split())[:limit] if isinstance(value, str) else ""


def _repository(item):
    if not isinstance(item, dict) or item.get("private") is not False:
        return None
    slug = item.get("full_name")
    if not isinstance(slug, str) or slug.count("/") != 1:
        return None
    owner, name = slug.split("/")
    if not OWNER_NAME.fullmatch(owner) or not REPOSITORY_NAME.fullmatch(name):
        return None
    description = _text(item.get("description"), 380)
    branch = item.get("default_branch")
    if not isinstance(branch, str) or len(branch) > 180 or any(ord(ch) < 32 for ch in branch):
        branch = ""
    license = item.get("license") or {}
    repository_license = _text(license.get("spdx_id"), 40) if isinstance(license, dict) else ""
    topics = item.get("topics")
    signals = " ".join((slug, description, *[value for value in topics[:24] if isinstance(value, str)])) if isinstance(topics, list) else slug + " " + description
    return {
        "repository": slug, "title": name, "description": description,
        "repositoryUrl": "https://github.com/" + slug,
        "branch": branch,
        "repositoryLicense": repository_license if repository_license != "NOASSERTION" else "",
        "dataSignals": bool(DATA_PATH.search(signals) or re.search(r"\bdata\s*set[s]?\b", signals, re.I)),
    }


def _hash_id(url):
    return sha256(url.encode("utf-8")).hexdigest()[:24]


def _safe_segments(path):
    if not isinstance(path, str) or len(path) > 450 or "\\" in path or any(ord(char) < 32 or 0xD800 <= ord(char) <= 0xDFFF for char in path):
        return False
    return all(segment not in {"", ".", ".."} for segment in path.split("/"))


def _data_suffix(path):
    return next((suffix for suffix in DATA_SUFFIXES if path.endswith(suffix)), "")


def _dataset_media_path(directories):
    return (bool(DATA_MEDIA_DIRECTORIES.intersection(directories))
            or (len(directories) > 1 and directories[0] in GENERIC_IMAGE_DIRECTORIES))


def _is_explanatory_media_path(path, suffix, *, shown_in_documentation=False):
    directories = path.split("/")[:-1]
    basename = path.rsplit("/", 1)[-1]
    if suffix not in MEDIA_DATA:
        return False
    if DOCUMENTATION_MEDIA_DIRECTORIES.intersection(directories):
        return True
    if _dataset_media_path(directories):
        return False
    stem = basename[:-len(suffix)]
    return shown_in_documentation or stem in PRESENTATION_MEDIA_NAMES or bool(PRESENTATION_MEDIA_STEM.search(stem))


def _is_non_dataset_path(path, suffix, *, shown_in_documentation=False):
    directories = path.split("/")[:-1]
    if (RESULT_DIRECTORIES.intersection(directories) or path.rsplit("/", 1)[-1] in STANDARD_SOURCE_FILES
            or _is_explanatory_media_path(path, suffix, shown_in_documentation=shown_in_documentation)):
        return True
    return not (suffix in MEDIA_DATA and _dataset_media_path(directories)) and bool(NON_DATA.search(path))


def _github_file_path(source, *, repository=""):
    if not isinstance(source, str):
        return ""
    try:
        url = urlsplit(source)
    except ValueError:
        return ""
    parts = unquote(url.path).lstrip("/").split("/")
    if repository and "/".join(parts[:2]).casefold() != repository.casefold():
        return ""
    if url.hostname == "raw.githubusercontent.com" and len(parts) >= 4:
        return "/".join(parts[3:])
    if url.hostname == "github.com" and len(parts) >= 5 and parts[2] in {"blob", "raw"}:
        return "/".join(parts[4:])
    if url.hostname == "github.com" and len(parts) >= 6 and parts[2:4] == ["releases", "download"]:
        return parts[-1]
    return ""


def is_github_result_source(source):
    """Recognize a published inference output by its repository path."""
    return bool(RESULT_DIRECTORIES.intersection(_github_file_path(source).casefold().split("/")[:-1]))


def is_github_explanatory_media_source(source, *, documentation_media=()):
    """Recognize presentation media without classifying score or inference-result data."""
    path = _github_file_path(source)
    folded = path.casefold()
    return bool(path) and _is_explanatory_media_path(folded, _data_suffix(folded),
                                                     shown_in_documentation=path in documentation_media)


def is_github_non_dataset_source(source, *, documentation_media=()):
    """Recognize code, inference outputs, and presentation media in stored GitHub recommendations."""
    path = _github_file_path(source)
    folded = path.casefold()
    return bool(path) and _is_non_dataset_path(folded, _data_suffix(folded),
                                               shown_in_documentation=path in documentation_media)


class _ReadmeImages(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.images = []

    def handle_starttag(self, tag, attrs):
        if tag == "img":
            fields = dict(attrs)
            if fields.get("src"):
                description = " ".join(fields.get(key) or "" for key in ("alt", "title"))
                self.images.append((self.getpos()[0], fields["src"], description))


def _documentation_path(source, repository, readme_path):
    try:
        url = urlsplit(source)
    except ValueError:
        return ""
    if url.netloc or url.scheme:
        return _github_file_path(source, repository=repository) if repository and url.scheme == "https" else ""
    path = unquote(url.path)
    if not path or path.startswith("/") or "\\" in path:
        return ""
    return posixpath.normpath(posixpath.join(posixpath.dirname(readme_path), path))


def github_documentation_media(text, *, repository="", readme_path="README.md"):
    """Find image embeds identified as explanatory in a repository's documentation."""
    if not isinstance(text, str):
        return set()
    html = _ReadmeImages()
    headings = [(0, "")]
    markdown = []
    prose = []
    fence = ""
    source_text = re.sub(r"<!--.*?(?:-->|$)", lambda match: "\n" * match[0].count("\n"), text[:README_BYTES], flags=re.S)
    for line_number, line in enumerate(source_text.splitlines(), start=1):
        trimmed = line.lstrip()
        marker = trimmed[:3]
        if marker in ("```", "~~~"):
            if not fence or fence == marker:
                fence = "" if fence else marker
            prose.append("")
            continue
        if fence:
            prose.append("")
            continue
        prose.append(line)
        heading = re.match(r"^#{1,6}\s+(.+)", trimmed)
        if heading:
            headings.append((line_number, heading[1][:400]))
        for image in MARKDOWN_IMAGE.finditer(line):
            alt, angle, single, title = image.groups()
            markdown.append((line_number, angle or single, f"{alt} {title or ''}"))
    try:
        html.feed("\n".join(prose))
        html.close()
    except (ValueError, AssertionError):
        pass  # Malformed HTML should not discard the other documentation evidence.
    lines = [number for number, _ in headings]
    images = set()
    for number, source, description in (*markdown, *html.images):
        heading = headings[bisect_right(lines, number) - 1][1]
        if (DATA_SAMPLE_DESCRIPTION.search(description[:800])
                or not PRESENTATION_DESCRIPTION.search(f"{description[:800]} {heading}")):
            continue
        path = _documentation_path(source, repository, readme_path)
        if (_safe_segments(path) and _data_suffix(path.casefold()) in IMAGE_DATA
                and not _dataset_media_path(path.casefold().split('/')[:-1])):
            images.add(path)
    return images


def _file_score(name, repo_name, data_repository):
    path = name.casefold()
    suffix = _data_suffix(path)
    if not suffix or _is_non_dataset_path(path, suffix):
        return 0, ""
    stem = name.rsplit("/", 1)[-1][:-len(suffix)]
    if not stem.strip(".-_ "):
        return 0, ""
    data_signal = DATA_PATH.search(name) or re.search(r"数据集|样本|训练集|测试集|标注|影像|语料", name)
    stem_words = set(re.findall(r"[a-z0-9]{3,}", stem.casefold()))
    repo_words = set(re.findall(r"[a-z0-9]{3,}", repo_name.casefold())) - {"the", "code", "source", "dataset", "data", "github"}
    aligned = bool(stem_words & repo_words)
    if suffix in ARCHIVES:
        versioned = re.search(r"(?:[-_. ]v?)\d+(?:\.\d+){1,4}$", stem, re.I)
        looks_like_data = data_signal or (data_repository and aligned and not versioned)
        return (7, suffix) if looks_like_data and not SOURCE_ARCHIVE.search(name) else (0, "")
    if suffix in SPECIFIC_DATA:
        return (6 if data_signal else 4), suffix
    if data_signal:
        return (5 if suffix in {".json", ".xlsx", ".txt", ".xml"} else 2), suffix
    if data_repository and aligned and suffix in {".json", ".xlsx", ".xml"}:
        return 3, suffix
    return 0, ""


def _release_source(url, slug, name):
    try:
        parts = urlsplit(url)
        if parts.scheme != "https" or parts.hostname != "github.com" or parts.port not in (None, 443):
            return ""
        if parts.username or parts.password or parts.query or parts.fragment or len(url) > 1600:
            return ""
        if not parts.path.startswith("/") or parts.path.startswith("//"):
            return ""
        path = unquote(parts.path[1:])
        if not _safe_segments(path):
            return ""
        owner, repo, releases, download, *leaf = path.split("/")
        if (owner + "/" + repo).casefold() != slug.casefold() or [releases, download] != ["releases", "download"]:
            return ""
        if len(leaf) < 2 or leaf[-1] != name:
            return ""
        return url
    except (ValueError, TypeError, AttributeError):
        return ""


def _release_files(lookup, repo):
    releases = lookup.get("/repos/" + repo["repository"] + "/releases?per_page=4")
    if not isinstance(releases, list):
        return []
    files = []
    for release in releases[:4]:
        if not isinstance(release, dict) or release.get("draft") is not False:
            continue
        assets = release.get("assets")
        if not isinstance(assets, list):
            continue
        for asset in assets[:120]:
            if not isinstance(asset, dict) or asset.get("state") != "uploaded":
                continue
            name = asset.get("name")
            size = asset.get("size")
            if not _safe_segments(name) or "/" in name or type(size) is not int or size < 1:
                continue
            score, suffix = _file_score(name, repo["title"], repo["dataSignals"])
            source = _release_source(asset.get("browser_download_url"), repo["repository"], name)
            content_type = _text(asset.get("content_type"), 70).casefold()
            if score and source and not re.search(r"executable|msdownload|shellscript|javascript|python", content_type):
                files.append((score + 1, name, source, size, suffix))
    return files


def _readme_images(lookup, root, repository, commit_sha):
    try:
        reply = lookup.get(root + "/readme?" + urlencode({"ref": commit_sha}), README_BYTES * 2)
    except _LookupStopped as exc:
        lookup.warning = str(exc)
        return set()
    except _CallFailure:
        return set()
    if not isinstance(reply, dict) or reply.get("encoding") != "base64":
        return set()
    path, body, size = reply.get("path"), reply.get("content"), reply.get("size")
    if (not _safe_segments(path) or not isinstance(body, str) or type(size) is not int
            or not 0 < size <= README_BYTES or len(body) > README_BYTES * 2):
        return set()
    try:
        text = b64decode("".join(body.splitlines()), validate=True)
    except (Base64Error, ValueError):
        return set()
    if len(text) != size:
        return set()
    return github_documentation_media(text.decode("utf-8", errors="replace"), repository=repository, readme_path=path)


def _tree_files(lookup, repo):
    if not repo["branch"]:
        return [], True
    root = "/repos/" + repo["repository"]
    commits = lookup.get(root + "/commits?" + urlencode({"sha": repo["branch"], "per_page": 1}))
    if not isinstance(commits, list) or not commits or not isinstance(commits[0], dict):
        return [], True
    commit = commits[0]
    commit_data = commit.get("commit")
    tree_data = commit_data.get("tree") if isinstance(commit_data, dict) else None
    tree_sha = tree_data.get("sha", "") if isinstance(tree_data, dict) else ""
    commit_sha = commit.get("sha", "")
    if not isinstance(commit_sha, str) or not OBJECT_SHA.fullmatch(commit_sha):
        return [], False
    if not isinstance(tree_sha, str) or not OBJECT_SHA.fullmatch(tree_sha):
        return [], False
    tree = lookup.get(root + "/git/trees/" + tree_sha + "?recursive=1", TREE_RESPONSE)
    if not isinstance(tree, dict) or not isinstance(tree.get("tree"), list):
        return [], False
    files = []
    for blob in tree["tree"][:20_000]:
        if not isinstance(blob, dict) or (blob.get("type"), blob.get("mode")) != ("blob", "100644"):
            continue
        path = blob.get("path")
        size = blob.get("size")
        # Git LFS pointers are smaller than 1024 bytes. Only pass actual Git blobs.
        if not _safe_segments(path) or type(size) is not int or size < 1024:
            continue
        score, suffix = _file_score(path, repo["title"], repo["dataSignals"])
        if score:
            source = f"https://raw.githubusercontent.com/{repo['repository']}/{commit_sha}/{quote(path, safe='/')}"
            if len(source) <= 1600:
                files.append((score, path.rsplit("/", 1)[-1], source, size, suffix))
    if any(row[4] in IMAGE_DATA and not _dataset_media_path(_github_file_path(row[2]).casefold().split("/")[:-1])
           for row in files):
        figures = _readme_images(lookup, root, repo["repository"], commit_sha)
        if figures:
            files = [row for row in files if not is_github_non_dataset_source(row[2], documentation_media=figures)]
    return files, not bool(tree.get("truncated"))


def _alias(name, suffix, identifier, seen):
    stem = name[:-len(suffix)]
    stem = unicodedata.normalize("NFKD", stem).encode("ascii", errors="ignore").decode("ascii")
    stem = re.sub(r"[^A-Za-z0-9_.-]+", "-", stem).strip("._-") or "dataset-" + identifier[:8]
    if WINDOWS_DEVICE.match(stem):
        stem = "data-" + stem
    limit = 64 - len(suffix)
    alias = stem[:limit].rstrip("._-") + suffix
    if alias.casefold() in seen:
        alias = stem[:limit - 9].rstrip("._-") + "-" + identifier[:8] + suffix
    seen.add(alias.casefold())
    return alias


def _selected_files(files):
    results = []
    aliases = set()
    sources = set()
    for score, name, source, size, suffix in sorted(files, key=lambda item: (-item[0], item[1].casefold(), item[2])):
        if source in sources:
            continue
        identifier = _hash_id(source)
        results.append({"id": identifier, "name": _alias(name, suffix, identifier, aliases), "source": source, "size": size})
        sources.add(source)
        if len(results) == FILES_PER_REPOSITORY:
            break
    return results


def discover_datasets(direction, analyses, *, stop=None, github=None):
    """Return public repository references and direct data files without downloading them."""
    direction = direction if isinstance(direction, dict) else {}
    queries = _queries(direction, analyses)
    if not queries:
        return {"queries": [], "candidates": [], "message": "暂无可用于查找公开数据集的名称或关键词。"}

    lookup = _GitHub(stop, github or GitHubClient())
    repositories = {}
    ranks = {}
    notes = []
    halted = False
    for query in queries:
        endpoint = "/search/repositories?" + urlencode({"q": query + " in:name,description,readme is:public", "per_page": 6})
        try:
            found = lookup.get(endpoint)
            if not isinstance(found, dict) or not isinstance(found.get("items"), list):
                continue
            if found.get("incomplete_results"):
                notes.append("GitHub 返回的仓库搜索结果不完整。")
            for rank, item in enumerate(found["items"][:6]):
                repo = _repository(item)
                if repo:
                    key = repo["repository"].casefold()
                    repositories.setdefault(key, repo)
                    ranks[key] = ranks.get(key, 0) + 8 - rank + (2 if repo["dataSignals"] else 0)
        except _LookupStopped as exc:
            notes.insert(0, str(exc))
            halted = True
            break
        except _CallFailure as exc:
            notes.append(str(exc))

    candidates = []
    for key in sorted(repositories, key=lambda item: (-ranks[item], item))[:REPOSITORY_LIMIT]:
        repo = repositories[key]
        files = []
        verified = not halted
        if not halted:
            for fetch in (_release_files, _tree_files):
                try:
                    if fetch is _tree_files:
                        rows, complete = fetch(lookup, repo)
                        verified = verified and complete
                    else:
                        rows = fetch(lookup, repo)
                    files.extend(rows)
                    if lookup.warning:
                        raise _LookupStopped(lookup.warning)
                except _LookupStopped as exc:
                    notes.insert(0, str(exc))
                    verified = False
                    halted = True
                    break
                except _CallFailure as exc:
                    notes.append(str(exc))
                    verified = False
        candidates.append({
            "id": _hash_id(repo["repositoryUrl"].casefold()),
            **{field: repo[field] for field in ("title", "repository", "repositoryUrl", "description", "repositoryLicense")},
            "files": _selected_files(files),
            "verified": verified,
        })

    candidates.sort(key=lambda item: not bool(item["files"]))
    files_count = sum(len(item["files"]) for item in candidates)
    if files_count:
        message = f"找到 {len(candidates)} 个相关公开仓库和 {files_count} 个可选数据文件。"
    elif candidates:
        message = f"找到 {len(candidates)} 个相关公开仓库。当前结果可作查找参考。"
    else:
        message = "本轮暂无相关的 GitHub 公开数据来源。"
    if notes:
        message += " " + next(iter(dict.fromkeys(notes)))
    return {"queries": queries, "candidates": candidates, "message": message,
            "warning": notes[0] if notes else ""}
