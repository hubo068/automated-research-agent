"""Gather paper text and author-linked source for literature reproduction."""

from hashlib import sha1
from html.parser import HTMLParser
import json
from pathlib import Path, PurePosixPath
import re
import subprocess
import sys
from time import monotonic
from urllib.parse import quote, unquote, urlencode, urljoin, urlsplit, urlunsplit

from dataset_transfer import DatasetTransferError, read_public_resource, validate_public_dataset_url
from github_client import RepositoryAPI
from resource_discovery import SLUG, _github, _readme, _reference, reference_links


MAX_PDF_BYTES = 16 * 1024 * 1024
MAX_PDF_PAGES = 40
MAX_PAGE_CHARS = 10_000
MAX_DOCUMENT_CHARS = {"paper": 34_000, "supplement": 20_000}
MAX_CODE_BYTES = 60_000
ARXIV_ID = re.compile(r"(?:\d{4}\.\d{4,5}|[a-z][a-z0-9.-]+/\d{7})(?:v\d+)?", re.I)
SUPPLEMENT = re.compile(r"(?:\bsupp\b|supplement(?:al|ary)?|appendix|additional materials?)", re.I)
SECTION = re.compile(r"^\s*(?:(?:[A-Z]|\d+)(?:\.\d+)*\.?\s+)?(?:references|bibliography)\s*\.?\s*$", re.I | re.M)
APPENDIX = re.compile(r"^\s*(?:(?:[A-Z]|\d+)\.\s*)?(?:appendix|supplementary material)\b", re.I | re.M)
METHOD = re.compile(
    r"\b(?:method(?:ology)?|algorithm|implementation|model|framework|pipeline|architecture|objective|loss|"
    r"evaluat\w+|experimen\w+|hyperparamet\w+|ablation|threshold|appendix|supplement|training|"
    r"reproducibility|inference|table|prompt)\b|算法|实现|评测|超参数|阈值|提示词", re.I,
)
CODE_LABEL = re.compile(r"^(?:\[\s*)?(?:(?:source|official|implementation)\s+)?(?:code|github|code repository)(?:\s*\])?$", re.I)
PROJECT_LABEL = re.compile(r"\bproject\s+(?:page|site|website|homepage)\b", re.I)
CODE_CONTEXT = re.compile(
    r"(?:\b(?:we\s+(?:release|provide|publish|open.source)|our|this paper.s|the\s+official)\b[^.!?\n]{0,80}"
    r"\b(?:code|implementation|repository|project page)\b|"
    r"\b(?:code|implementation|repository|project page)\b[^.!?\n]{0,45}\b(?:available|released|published|provided)\b)",
    re.I,
)
PUBLICATION_HOSTS = {"aclanthology.org", "arxiv.org", "biorxiv.org", "medrxiv.org", "ncbi.nlm.nih.gov",
                     "neurips.cc", "openreview.net", "proceedings.mlr.press", "thecvf.com", "usenix.org"}
READ_ERRORS = (DatasetTransferError, OSError, ValueError, KeyError, TypeError, AttributeError)


def _clean(text):
    return "\n".join(re.sub(r"[ \t]+", " ", line).strip() for line in text.replace("\0", "").splitlines()).strip()


def _title_key(title):
    return "".join(char for char in title.casefold() if char.isalnum())


def _title_matches(expected, text):
    key, actual = _title_key(expected), _title_key(text)
    return bool(key) and (key == actual or (len(key) >= 20 and key in actual))


def _url(address, base=""):
    if not isinstance(address, str) or not address:
        return ""
    try:
        parts = urlsplit(urljoin(base, address.strip()))
        clean = urlunsplit(parts._replace(fragment=""))
        parsed = validate_public_dataset_url(clean, allow_query=True)
        return clean if parsed.port in (None, 443) else ""
    except ValueError:
        return ""


def _publication_host(url):
    host = urlsplit(url).hostname or ""
    return any(host == domain or host.endswith("." + domain) for domain in PUBLICATION_HOSTS)


def _paper_urls(url):
    """Return publication landing and direct PDF URLs for recognized identifiers."""
    parts = urlsplit(url)
    path = unquote(parts.path)
    host = parts.hostname or ""
    if host in {"arxiv.org", "www.arxiv.org", "export.arxiv.org"}:
        match = re.fullmatch(r"/(?:abs|html|pdf)/(.+?)(?:\.pdf)?/?", path)
        if match and ARXIV_ID.fullmatch(match[1]):
            return f"https://arxiv.org/abs/{match[1]}", f"https://arxiv.org/pdf/{match[1]}"
    if host == "openaccess.thecvf.com":
        if re.search(r"/papers/.+_paper\.pdf$", path):
            landing = parts.path.replace("/papers/", "/html/", 1).removesuffix(".pdf") + ".html"
            return urlunsplit(parts._replace(path=landing)), url
        if re.search(r"/html/.+_paper\.html$", path):
            pdf = parts.path.replace("/html/", "/papers/", 1).removesuffix(".html") + ".pdf"
            return url, urlunsplit(parts._replace(path=pdf))
    return ("", url) if path.lower().endswith(".pdf") else (url, "")


class _PublicationHTML(HTMLParser):
    def __init__(self, text):
        super().__init__()
        self.meta = {}
        self.authors = set()
        self.anchors = []
        self.text = []
        self.title = []
        self.anchor = None
        self.hidden = ""
        self.in_title = False
        self.feed(text)
        self.close()

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        if tag in {"script", "style"}:
            self.hidden = tag
        if tag == "meta":
            key = (attrs.get("name") or attrs.get("property") or "").lower()
            value = attrs.get("content") or ""
            self.meta.setdefault(key, value)
            if key in {"citation_author", "dc.creator"} and value:
                self.authors.add(_title_key(value))
        if tag == "link" and (attrs.get("rel") or "").lower() == "canonical":
            self.meta.setdefault("canonical", attrs.get("href") or "")
        if tag == "title":
            self.in_title = True
        if tag == "a":
            self.anchor = (attrs.get("href") or "", [], len(self.text))
            for label in (attrs.get("title"), attrs.get("aria-label")):
                if label:
                    self.anchor[1].append(label)
        if tag == "img" and self.anchor and attrs.get("alt"):
            self.anchor[1].append(attrs["alt"])
        if tag in {"p", "li", "br", "div", "section", "h1", "h2", "h3", "h4", "tr"}:
            self.text.append("\n")

    def handle_endtag(self, tag):
        if tag == self.hidden:
            self.hidden = ""
        if tag == "title":
            self.in_title = False
        if tag == "a" and self.anchor:
            self.anchors.append((*self.anchor, len(self.text)))
            self.anchor = None

    def handle_data(self, data):
        if self.hidden:
            return
        self.text.append(data)
        if self.in_title:
            self.title.append(data)
        if self.anchor:
            self.anchor[1].append(data)

    def get_title(self):
        return (self.meta.get("citation_title") or self.meta.get("dc.title")
                or self.meta.get("og:title") or " ".join(self.title))

    def links(self, source):
        for href, label, start, end in self.anchors[:400]:
            url = _url(href, source)
            if url:
                context = " ".join(self.text[max(0, start - 3): end + 3])[:420]
                yield url, " ".join(" ".join(label).split()), context


def _pdf_worker():
    try:
        from pypdf import PdfReader
    except ImportError:
        return 3
    try:
        from io import BytesIO

        data = sys.stdin.buffer.read(MAX_PDF_BYTES + 1)
        if len(data) > MAX_PDF_BYTES:
            return 2
        reader = PdfReader(BytesIO(data))
        if reader.is_encrypted:
            return 2
        pages = []
        for index, page in enumerate(reader.pages[:MAX_PDF_PAGES], 1):
            content = page.extract_text()
            pages.append({"page": index, "text": _clean((content or "")[:MAX_PAGE_CHARS])})
        raw = {"pages": pages, "pageCount": len(reader.pages)}
        sys.stdout.buffer.write(json.dumps(raw, ensure_ascii=False).encode("utf-8"))
        return 0
    except Exception:
        return 2


def _extract_pdf(data, deadline):
    if b"%PDF-" not in data[:1024]:
        raise ValueError("未收到 PDF 文件")
    timeout = min(25, deadline - monotonic())
    if timeout <= 0:
        raise ValueError("已用完材料读取时间")
    source = Path(__file__).resolve().parent
    bootstrap = "import runpy,sys; sys.path.insert(0,sys.argv.pop(1)); runpy.run_module('baseline_materials',run_name='__main__')"
    try:
        result = subprocess.run(
            [sys.executable, "-B", "-X", "utf8", "-c", bootstrap, str(source), "--extract-pdf"],
            input=data, capture_output=True, timeout=timeout, check=False,
        )
    except (OSError, subprocess.TimeoutExpired):
        raise ValueError("PDF 文本提取失败或超时") from None
    if result.returncode == 3:
        raise ValueError("环境缺少 PDF 文本提取所需的 pypdf")
    if result.returncode:
        raise ValueError("PDF 文本无法读取，请提供有文本层的 PDF")
    return json.loads(result.stdout)


def _paper_text(text):
    match = SECTION.search(text)
    return text[:match.start()] if match else text


def _select_pages(kind, pages):
    """Keep page locations and prefer pages with actionable methods or evaluation details."""
    budget = MAX_DOCUMENT_CHARS[kind]
    pages = [page for page in pages if page["text"]]
    if sum(len(page["text"]) for page in pages) <= budget:
        return pages
    if kind == "paper":
        body = []
        in_references = False
        for page in pages:
            text = page["text"]
            references = SECTION.search(text)
            if in_references or references:
                appendix = APPENDIX.search(text, references.end() if references else 0)
                text = (text[:references.start()] if references else "") + (text[appendix.start():] if appendix else "")
                in_references = appendix is None
            if text.strip():
                body.append({"page": page["page"], "text": text.strip()})
        if body:
            pages = body
    ranked = sorted(pages, key=lambda page: (-len(METHOD.findall(page["text"])), page["page"]))
    if pages[0]["page"] == 1:
        ranked.remove(pages[0])
        ranked.insert(0, pages[0])
    kept = []
    for page in ranked:
        content = page["text"]
        if len(content) > budget:
            if budget < 400:
                break
            start = re.search(METHOD, content[budget:]) if page["page"] != 1 else None
            if start:
                offset = max(0, budget + start.start() - 220)
                content = content[offset:offset + budget]
            else:
                content = content[:budget]
        kept.append({"page": page["page"], "text": content})
        budget -= len(content)
    return sorted(kept, key=lambda page: page["page"])


def _github_file(file, fetch, limit):
    data = fetch(file["source"], max_bytes=limit)
    git_sha = sha1(b"blob " + str(len(data)).encode("ascii") + b"\0" + data).hexdigest()
    if len(data) != file["size"] or git_sha != file["gitSha"] or b"\0" in data:
        raise ValueError("仓库文件与固定提交不符")
    if data.startswith(b"version https://git-lfs.github.com/spec/v1"):
        raise ValueError("仓库仅提供 LFS 指针")
    return data.decode("utf-8-sig")


def _source_files(files):
    suffixes = {".py", ".r", ".jl", ".cpp", ".cc", ".c", ".cu", ".java", ".rs", ".m", ".ipynb"}
    candidates = []
    for path, file in files.items():
        parts = PurePosixPath(path.lower()).parts
        name = parts[-1]
        if (PurePosixPath(name).suffix not in suffixes or not 0 < file["size"] <= 32_000
                or name in {"__init__.py", "setup.py", "conftest.py"}
                or name.startswith("test_") or set(parts[:-1]) & {"tests", "vendor", "third_party", "third-party", "docs"}):
            continue
        rank = 0 if METHOD.search(name.replace("_", " ")) else 1
        candidates.append((rank, len(parts), path, file))
    return [file for _, _, _, file in sorted(candidates)]


def _linked_sources(page, source, add_candidate, author_profiles, project_pages):
    source_links = []
    for target, label, context in page.links(source):
        target_path = unquote(urlsplit(target).path)
        if SUPPLEMENT.search(label) or (target_path.lower().endswith(".pdf") and SUPPLEMENT.search(target_path)):
            source_links.append(("supplement", target))
        elif re.fullmatch(r"\[?\s*(?:pdf|download pdf|full text pdf|paper)\s*\]?", label, re.I) and (
                target_path.lower().endswith(".pdf") or "/pdf/" in target_path):
            source_links.append(("paper", target))
        repo = _reference(target)
        if repo and repo[0] == "github" and (CODE_LABEL.fullmatch(label) or CODE_CONTEXT.search(context)
                                                or PROJECT_LABEL.search(label)):
            bare_github = _title_key(label) == "github" and not CODE_CONTEXT.search(context)
            add_candidate(target, f"论文或项目页面直接链接实现（{source}）", require_identity=bare_github)
        elif PROJECT_LABEL.search(label) and not repo:
            project_pages.append(target)
        elif (urlsplit(target).hostname == "github.com" and _title_key(label) in page.authors
              and SLUG.fullmatch(target_path.strip("/"))):
            author_profiles.add(target_path.strip("/"))
    for key in ("citation_pdf_url", "dc.identifier.pdf"):
        target = _url(page.meta.get(key), source)
        if target:
            source_links.append(("paper", target))
    return source_links


def _search_candidates(title, author_profiles, api, warnings):
    if len(_title_key(title)) < 6:
        return []
    terms = [(f'user:{name} "{title[:160]}" in:name,description,readme', name) for name in sorted(author_profiles)[:3]]
    if not terms:
        terms.append((f'"{title[:160]}" in:name,description,readme', ""))
    results = []
    for term, author in terms:
        endpoint = "/search/repositories?" + urlencode({"q": term + " is:public", "per_page": 5})
        try:
            records = api.get(endpoint, max_bytes=300_000).get("items", [])
        except READ_ERRORS as error:
            warnings.append(f"GitHub 公开仓库搜索未完成。{_read_issue(error, '未收到可核验的仓库列表。')}")
            continue
        for row in records[:5]:
            if not isinstance(row, dict) or row.get("private"):
                continue
            source = _url(row.get("html_url"))
            repo = _reference(source)
            if repo and repo[0] == "github" and author and repo[2].split("/", 1)[0].casefold() == author.casefold():
                results.append((source, f"论文页面列出的作者 GitHub 账号 @{author}", True))
            elif repo and repo[0] == "github" and _title_matches(title, row.get("description") or ""):
                warnings.append(f"GitHub 搜索找到题名相符的仓库 {repo[2]}，作者发布关系待核实。")
    return results


def _publication_candidates(title, fetch):
    if len(_title_key(title)) < 20:
        return []
    endpoint = "https://api.crossref.org/works?" + urlencode({"query.title": title[:200], "rows": 3})
    records = json.loads(fetch(endpoint, max_bytes=500_000))["message"]["items"]
    for row in records[:3]:
        if not any(_title_key(title) == _title_key(actual) for actual in row.get("title", [])[:3]):
            continue
        landing = row.get("resource", {}).get("primary", {}).get("URL") or row.get("URL")
        text_links = [link.get("URL") for link in row.get("link", []) if link.get("content-type") == "application/pdf"]
        return [_url(landing), *(_url(link) for link in text_links[:2])]
    return []


def _read_issue(error, fallback):
    if isinstance(error, TimeoutError):
        return "读取超时，可稍后重试或上传文件。"
    if isinstance(error, (DatasetTransferError, ValueError)):
        return str(error)
    return fallback


def _verify_repositories(candidates, title, fetch, warnings, api):
    repositories, code = [], []
    seen = set()
    for url, provenance, require_identity in candidates[:5]:
        repo = _reference(url)
        if not repo or repo[0] != "github" or repo[2].casefold() in seen:
            continue
        provider, _, name, _, _ = repo
        seen.add(name.casefold())
        try:
            revision, files, source = _github(repo, api)
            descriptor = _readme(files)
            readme = _github_file(descriptor, fetch, 96_000) if descriptor and descriptor["size"] <= 96_000 else ""
            readme_identity = SECTION.split(readme[:3000], maxsplit=1)[0]
            readme_identity = re.split(r"(?im)^#+\s*(?:bibliography|references|citations?|related work)\s*$", readme_identity)[0]
            if require_identity and not _title_matches(title, readme_identity):
                continue
            repo_code = []
            remaining = MAX_CODE_BYTES
            for file in _source_files(files)[:8]:
                if file["size"] > remaining:
                    continue
                content = _github_file(file, fetch, 32_000)
                if not content.strip():
                    continue
                repo_code.append({"path": file["path"], "content": content, "source": file["source"],
                                  "revision": revision, "repoId": name})
                remaining -= file["size"]
                if remaining < 1000:
                    break
            if not repo_code:
                warnings.append(f"{name} 的固定版本没有可读取的实现源码。")
                continue
            repositories.append({"source": source, "repoId": name, "revision": revision, "provider": provider,
                                 "status": "verified", "provenance": provenance})
            if readme:
                code.append({"path": descriptor["path"], "content": readme[:12_000], "source": descriptor["source"],
                             "revision": revision, "repoId": name})
            code.extend(repo_code)
            break
        except READ_ERRORS as error:
            detail = (str(error) if isinstance(error, DatasetTransferError) else
                      "提交、目录或文件内容校验未通过。")
            warnings.append(f"未能核实 GitHub 仓库 {name}。{detail}")
    return repositories, code


def collect_baseline_materials(paper, analysis, *, paper_dir=None, stop, deadline, read=read_public_resource,
                               include_repositories=True, github=None):
    """Collect verified material from only the selected paper and its attributed links."""
    from guided_research import _attachment_path, _decode_text

    documents, warnings = [], []
    seen_documents = set()
    repositories, project_pages = [], []
    author_profiles = set()
    title = analysis.get("title") or paper.get("title") or ""
    title = title if not title.startswith("https://") else ""

    def fetch(source, max_bytes=2 * 1024 * 1024, *, seconds=12):
        if stop.is_set() or monotonic() >= deadline:
            raise ValueError("材料查找时间已用完")
        return read(source, stop=stop, deadline=min(deadline, monotonic() + seconds), max_bytes=max_bytes,
                    allow_query="?" in source)

    def fetch_document(source, seconds, retry_seconds):
        try:
            return fetch(source, max_bytes=MAX_PDF_BYTES, seconds=seconds)
        except TimeoutError:
            if deadline - monotonic() < 15:
                raise
        except DatasetTransferError as error:
            if not error.retryable or error.retry_after_seconds > 0 or deadline - monotonic() < 15:
                raise
        return fetch(source, max_bytes=MAX_PDF_BYTES, seconds=retry_seconds)

    def add_candidate(source, provenance, *, require_identity=False):
        repositories.append((source, provenance, require_identity))

    def add_document(kind, source, raw):
        if source in seen_documents:
            return
        pages = raw["pages"]
        selected = _select_pages(kind, pages)
        if not selected or sum(len(page["text"]) for page in selected) < 25:
            raise ValueError("未提取到可读文本")
        seen_documents.add(source)
        documents.append({"kind": kind, "source": source, "pages": selected})
        if raw["pageCount"] > MAX_PDF_PAGES or sum(len(page["text"]) for page in pages) > MAX_DOCUMENT_CHARS[kind]:
            warnings.append(f"材料较长，已提取可用页并优先保留方法与评测内容。{source}")
        for page in pages:
            text = _paper_text(page["text"])
            for target in reference_links(text):
                index = text.find(target)
                if index >= 0 and CODE_CONTEXT.search(text[max(0, index - 190):index].replace("\n", " ")):
                    add_candidate(target, f"论文作者在第 {page['page']} 页声明提供实现（{source}）")
            if SECTION.search(page["text"]):
                break

    if paper_dir is not None and paper.get("filename"):
        try:
            attachment = _attachment_path(paper, paper_dir)
            if attachment.stat().st_size > MAX_PDF_BYTES:
                raise ValueError("附件超过材料读取大小限制")
            contents = attachment.read_bytes()
            raw = (_extract_pdf(contents, deadline) if attachment.suffix == ".pdf" else
                   {"pages": [{"page": 1, "text": _clean(_decode_text(contents))}], "pageCount": 1})
            add_document("paper", paper["filename"], raw)
        except READ_ERRORS as error:
            message = str(error) if isinstance(error, ValueError) else "请重新添加附件。"
            warnings.append(f"无法读取论文附件。{message}")

    links = []
    primary_sources = []
    for source in [_url(paper.get("url")), _url(analysis.get("source"))]:
        if source and urlsplit(source).hostname not in {"api.crossref.org"}:
            primary_sources.append(source)
    if not primary_sources and title and not stop.is_set():
        try:
            primary_sources = _publication_candidates(title, fetch)
        except READ_ERRORS:
            warnings.append("未能按论文题名核实公开发表地址。")
    visited_landing = set()
    for source in list(dict.fromkeys(filter(None, primary_sources))):
        landing, pdf = _paper_urls(source)
        if pdf:
            links.append(("paper", pdf))
        if not landing or landing in visited_landing:
            continue
        visited_landing.add(landing)
        try:
            data = fetch_document(landing, 12, 8)
            if b"%PDF-" in data[:1024]:
                add_document("paper", landing, _extract_pdf(data, deadline))
                continue
            page = _PublicationHTML(data.decode("utf-8-sig", errors="replace"))
            actual_title = page.get_title()
            short_article_title = (len(_title_key(title)) < 20 and page.meta.get("citation_title")
                                   and _title_key(actual_title).startswith(_title_key(title)))
            if not (_title_matches(title, actual_title)
                    or (_publication_host(landing) and actual_title and (not title or short_article_title))):
                warnings.append(f"无法将公开页面的标题与所选论文对应。{landing}")
                continue
            if not title or (len(_title_key(title)) < len(_title_key(actual_title)) and page.meta.get("citation_title")):
                title = actual_title
            canonical = _url(page.meta.get("canonical") or page.meta.get("og:url"), landing) or landing
            resolved = _linked_sources(page, canonical, add_candidate, author_profiles, project_pages)
            links.extend(resolved)
            # HTML versions can contain real paper text when PDF is absent or inaccessible.
            body = _clean("".join(page.text))
            if len(body) > 2500 and len(METHOD.findall(body)) >= 8 and not resolved and not pdf:
                add_document("paper", landing, {"pages": [{"page": 1, "text": body}], "pageCount": 1})
        except READ_ERRORS as error:
            detail = _read_issue(error, "请检查论文地址。")
            warnings.append(f"无法读取公开论文页面。{landing} {detail}")

    for kind, source in list(dict.fromkeys(links))[:6]:
        if source in seen_documents:
            continue
        try:
            data = fetch_document(source, 40, 25)
            if b"%PDF-" in data[:1024]:
                raw = _extract_pdf(data, deadline)
            elif kind == "supplement":
                page = _PublicationHTML(data.decode("utf-8-sig", errors="replace"))
                body = _clean("".join(page.text))
                if len(METHOD.findall(body)) < 3:
                    raise ValueError("补充材料页面未提取到方法或评测文本")
                raw = {"pages": [{"page": 1, "text": body}], "pageCount": 1}
            else:
                raise ValueError("来源未返回可读 PDF")
            add_document(kind, source, raw)
        except READ_ERRORS as error:
            label = "补充材料" if kind == "supplement" else "论文正文"
            detail = _read_issue(error, "请检查文件地址。")
            warnings.append(f"无法读取{label}。{source} {detail}")

    for source in list(dict.fromkeys(project_pages))[:2] if include_repositories else []:
        try:
            page = _PublicationHTML(fetch(source).decode("utf-8-sig", errors="replace"))
            if _title_matches(title, page.get_title()) or _title_matches(title, "".join(page.text)[:6000]):
                _linked_sources(page, source, add_candidate, author_profiles, [])
        except READ_ERRORS:
            warnings.append(f"无法核实论文声明的项目页面。{source}")

    api = RepositoryAPI(github, read, stop, deadline)
    verified, code = (_verify_repositories(repositories, title, fetch, warnings, api)
                      if include_repositories else ([], []))
    if include_repositories and not verified and title and not stop.is_set() and monotonic() < deadline:
        try:
            candidates = _search_candidates(title, author_profiles, api, warnings)
            verified, code = _verify_repositories(candidates, title, fetch, warnings, api)
        except READ_ERRORS as error:
            detail = str(error) if isinstance(error, DatasetTransferError) else "未收到可核验的仓库列表。"
            warnings.append(f"GitHub 公开仓库搜索未完成。{detail}")
    if include_repositories and not verified:
        warnings.append("未核实作者发布的实现源码。")
    if not any(document["kind"] == "paper" for document in documents):
        warnings.append("未读取到论文正文，可补充有文本层的 PDF。")
    if primary_sources and not any(kind == "supplement" for kind, _ in links):
        warnings.append("未发现论文单独发布的补充材料链接。")
    documents.sort(key=lambda document: document["kind"] != "paper")
    return {"documents": documents, "repositories": verified, "code": code, "warnings": list(dict.fromkeys(warnings))}


if __name__ == "__main__" and sys.argv[1:] == ["--extract-pdf"]:
    raise SystemExit(_pdf_worker())
