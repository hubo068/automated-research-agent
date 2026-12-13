"""Fetch current journal instructions from public publisher pages."""

from datetime import datetime, timezone
import http.client
from html.parser import HTMLParser
import ipaddress
import json
from queue import Empty, Queue
import re
import socket
import ssl
from threading import BoundedSemaphore, Thread
from time import monotonic
import unicodedata
from urllib.parse import parse_qsl, quote, urlencode, urljoin, urlsplit, urlunsplit


PUBLISHER_DOMAINS = frozenset({
    "acm.org", "aip.org", "aps.org", "biomedcentral.com", "bmj.com",
    "cambridge.org", "cell.com", "computer.org", "degruyter.com", "elsevier.com",
    "frontiersin.org", "ieee.org", "iop.org", "iopscience.org", "jmir.org",
    "mdpi.com", "nature.com", "oup.com", "plos.org", "pnas.org", "rsc.org",
    "sagepub.com", "science.org", "sciencedirect.com", "signalprocessingsociety.org",
    "springer.com", "springernature.com", "tandfonline.com", "taylorandfrancis.com",
    "wiley.com", "wiley-vch.de",
})
LOOKUP_HOSTS = frozenset({"api.crossref.org", "doi.org"})
TEMPLATE_HOSTS = frozenset({"overleaf.com", "plos-published-prod.storage.googleapis.com"})
# Canonical journal routes and publisher-wide instructions linked from the journal.
JOURNALS = (
    ("PLOS ONE", ("公共科学图书馆综合期刊",), "https://journals.plos.org/plosone/s/submission-guidelines", True),
    ("Scientific Reports", ("Sci Rep", "科学报告"), "https://www.nature.com/srep/author-instructions/submission-guidelines", True),
    ("Nature Communications", ("Nat Commun", "自然通讯"), "https://www.nature.com/ncomms/submit/how-to-submit", True),
    ("International Journal of Computer Vision", ("IJCV",), "https://link.springer.com/journal/11263/submission-guidelines", True),
    ("IEEE Transactions on Image Processing", ("IEEE TIP", "T-IP", "TIP"), "https://signalprocessingsociety.org/publications-resources/information-authors", False),
    ("IEEE Transactions on Pattern Analysis and Machine Intelligence", ("TPAMI", "IEEE TPAMI"), "https://www.computer.org/tpami-author-information", True),
    ("Pattern Recognition", (), "https://www.sciencedirect.com/journal/pattern-recognition/publish/guide-for-authors", True),
    ("Pattern Recognition Letters", ("PRL",), "https://www.sciencedirect.com/journal/pattern-recognition-letters/publish/guide-for-authors", True),
    ("Medical Image Analysis", ("MedIA",), "https://www.sciencedirect.com/journal/medical-image-analysis/publish/guide-for-authors", True),
    ("Advanced Science", ("Adv Sci",), "https://advanced.onlinelibrary.wiley.com/hub/journal/21983844/author-guidelines", True),
    ("International Journal of Remote Sensing", ("IJRS",), "https://www.tandfonline.com/action/authorSubmission?show=instructions&journalCode=tres20", True),
)
GUIDE_WORDS = re.compile(
    r"submission guidelines|guide(?:lines)? for authors|instructions for authors|"
    r"author (?:information|guidelines|instructions)|information for authors|how to submit|"
    r"投稿指南|作者指南|投稿须知", re.I
)
GUIDE_ROUTES = re.compile(
    r"guide-for-authors|submission-guidelines|author-guidelines|author-information|"
    r"information-authors|author-instructions|instructions-for-authors|authorSubmission|how-to-submit",
    re.I,
)
TEMPLATE_WORDS = re.compile(
    r"template selector|(?:manuscript|article|journal|word|latex|submission|formatting) (?:file )?template|"
    r"(?:template|sample) (?:for|manuscript)|latex (?:author support|guidelines)|稿件模板", re.I
)
MANUSCRIPT_SECTIONS = ("Abstract", "Introduction", "Methods", "Results", "Discussion", "Conclusion", "References")
ARTICLE_ALIASES = {
    "research": ("research article", "research articles", "original research", "original article", "original articles", "original paper", "original papers", "research paper", "research papers", "regular paper", "regular papers", "研究论文", "原创研究", "article"),
    "review": ("review article", "review articles", "review paper", "review papers", "reviews", "综述", "review"),
    "registered": ("registered report", "registered reports", "注册报告"),
    "short": ("short communication", "short report", "brief report", "简报"),
    "protocol": ("study protocol", "protocol article", "研究方案"),
}
ARTICLE_HEADING = re.compile(
    r"^(?:original (?:research|articles?|papers?)|research (?:articles?|papers?)|regular papers?|"
    r"reviews?(?: (?:articles?|papers?))?|registered reports?|short (?:communications?|reports?)|"
    r"study protocols?|brief reports?|articles?|研究论文|综述|注册报告|简报|研究方案)$", re.I
)
BODY_BYTES = 1_800_000
REQUEST_TIMEOUT = 4.0
LOOKUP_TIMEOUT = 12.0
TLS_CONTEXT = ssl.create_default_context()
DNS_SLOTS = BoundedSemaphore(4)
REDIRECT_CODES = {301, 302, 303, 307, 308}


class LookupFailure(Exception):
    """Public-facing lookup error with no request credentials or response body."""


def _domain(host, domains):
    return any(host == domain or host.endswith("." + domain) for domain in domains)


def _url(value, *, support=()):
    if not value or len(value) > 2000 or any(ch.isspace() or ord(ch) < 32 for ch in value) or "\\" in value:
        raise LookupFailure("请输入受支持的出版社 HTTPS 链接。")
    try:
        parts = urlsplit(value)
        host = (parts.hostname or "").lower()
        port = parts.port
    except ValueError as exc:
        raise LookupFailure("出版社链接的格式有误。") from exc
    if parts.scheme != "https" or port not in (None, 443) or parts.username or parts.password:
        raise LookupFailure("请使用无需登录的出版社公开 HTTPS 链接。")
    secret_query = {"token", "auth", "authorization", "key", "apikey", "api_key", "password", "signature", "credential", "x-amz-signature", "x-amz-credential"}
    if any(key.lower() in secret_query for key, _ in parse_qsl(parts.query)):
        raise LookupFailure("请移除出版社链接中的登录令牌或签名。")
    if not (_domain(host, PUBLISHER_DOMAINS) or _domain(host, support)):
        raise LookupFailure("该域名目前不在受支持的出版社名单中。")
    return parts


def _public_address(host, port, deadline):
    available = DNS_SLOTS.acquire(timeout=max(0.0, deadline - monotonic()))
    if not available:
        raise LookupFailure("核对出版社域名超时。")
    pending = Queue(maxsize=1)

    def resolve():
        try:
            result = socket.getaddrinfo(host, port, type=socket.SOCK_STREAM)
        except OSError as exc:
            result = exc
        finally:
            DNS_SLOTS.release()
        pending.put(result)

    Thread(target=resolve, daemon=True, name="journal-dns").start()
    try:
        records = pending.get(timeout=max(0.0, min(REQUEST_TIMEOUT, deadline - monotonic())))
    except Empty as exc:
        raise LookupFailure("核对出版社域名超时。") from exc
    if isinstance(records, OSError):
        raise LookupFailure("无法解析出版社官网域名。") from records
    addresses = [ipaddress.ip_address(record[4][0]) for record in records]
    if not addresses or any(not ip.is_global or ip.is_multicast or ip.is_reserved for ip in addresses):
        raise LookupFailure("该出版社地址未解析为公开网络地址。")
    return min(addresses, key=lambda address: address.version)


class _PinnedHTTPS(http.client.HTTPSConnection):
    def __init__(self, host, address, timeout):
        super().__init__(host, 443, timeout=timeout, context=TLS_CONTEXT)
        self.address = str(address)

    def connect(self):
        raw_socket = socket.create_connection((self.address, self.port), self.timeout)
        try:
            self.sock = self._context.wrap_socket(raw_socket, server_hostname=self.host)
        except Exception:
            raw_socket.close()
            raise


def _fetch(url, deadline, *, json_expected=False, resolver=False):
    """Fetch a narrowly scoped public resource, verifying each redirect before connecting."""
    support = {"api.crossref.org"} if json_expected else {"doi.org"} if resolver else set()
    for _ in range(5):
        parts = _url(url, support=support)
        host = parts.hostname.lower()
        if json_expected and host != "api.crossref.org":
            raise LookupFailure("期刊元数据查询未返回到 Crossref。")
        time_left = deadline - monotonic()
        if time_left <= 0:
            raise LookupFailure("核对出版社官网超时。")
        address = _public_address(host, 443, deadline)
        time_left = min(REQUEST_TIMEOUT, deadline - monotonic())
        if time_left <= 0:
            raise LookupFailure("核对出版社官网超时。")
        connection = _PinnedHTTPS(host, address, time_left)
        try:
            path = quote(parts.path or "/", safe="/:@%+,-._~")
            query = quote(parts.query, safe="!$&'()*+,-./:;=?@_%~")
            endpoint = path + ("?" + query if query else "")
            accept = "application/json" if json_expected else "text/html,application/xhtml+xml"
            connection.request("GET", endpoint, headers={"Accept": accept, "User-Agent": "ResearchDesk/1.0 (journal guidelines lookup)"})
            response = connection.getresponse()
            if response.status in REDIRECT_CODES:
                target = response.getheader("Location")
                if not target:
                    raise LookupFailure("出版社页面返回了不完整的跳转。")
                url = urljoin(url, target)
                continue
            if response.status != 200:
                raise LookupFailure(f"官网返回 HTTP {response.status}。")
            content_type = response.getheader("Content-Type", "").lower()
            expected = ("json",) if json_expected else ("text/html", "application/xhtml+xml")
            if not any(kind in content_type for kind in expected):
                raise LookupFailure("页面未提供可读取的作者指南内容。")
            body = bytearray()
            while len(body) <= BODY_BYTES:
                time_left = deadline - monotonic()
                if time_left <= 0:
                    raise LookupFailure("核对出版社官网超时。")
                if connection.sock is not None:
                    connection.sock.settimeout(min(REQUEST_TIMEOUT, time_left))
                chunk = response.read1(min(65_536, BODY_BYTES + 1 - len(body)))
                if not chunk:
                    break
                body.extend(chunk)
            if len(body) > BODY_BYTES:
                raise LookupFailure("官网页面超出本次读取范围。")
            charset = re.search(r"charset\s*=\s*['\"]?([\w.-]+)", content_type)
            try:
                body_text = body.decode(charset.group(1) if charset else "utf-8", errors="replace")
            except LookupError:
                body_text = body.decode("utf-8", errors="replace")
            return urlunsplit(parts._replace(fragment="")), body_text
        finally:
            connection.close()
    raise LookupFailure("出版社页面跳转次数超出核对范围。")


def _clean(text):
    return " ".join(str(text or "").split())


def _normal(text):
    return _clean(re.sub(r"[\W_]+", " ", unicodedata.normalize("NFKC", text).casefold()))


class _Page(HTMLParser):
    BLOCKS = frozenset({"title", "p", "li", "dd", "tr", "h1", "h2", "h3", "h4", "h5", "h6"})
    SKIP = frozenset({"script", "style", "noscript", "svg", "template"})

    def __init__(self, content):
        super().__init__()
        self.title = ""
        self.headings = []
        self.heading_path = []
        self.blocks = []
        self.links = []
        self.dates = []
        self.captures = []
        self.skip_depth = 0
        self.feed(content)
        self.close()

    def handle_starttag(self, tag, attrs):
        if tag in self.SKIP:
            self.skip_depth += 1
        if self.skip_depth:
            return
        attr = dict(attrs)
        if tag in self.BLOCKS or tag == "a":
            self.captures.append((tag, attr, []))
        if tag == "meta":
            key = (attr.get("property") or attr.get("name") or attr.get("itemprop") or "").lower()
            if key in {"article:modified_time", "og:updated_time", "datemodified", "dcterms.modified"}:
                self.dates.append(attr.get("content") or "")

    def handle_endtag(self, tag):
        if tag in self.SKIP and self.skip_depth:
            self.skip_depth -= 1
            return
        if self.skip_depth:
            return
        for index in range(len(self.captures) - 1, -1, -1):
            if self.captures[index][0] != tag:
                continue
            _, attrs, data = self.captures.pop(index)
            value = _clean("".join(data))
            if tag == "a":
                href = attrs.get("href")
                if href:
                    label = value or _clean(attrs.get("aria-label"))
                    self.links.append((label, href))
            elif tag == "title":
                self.title = value
            elif value and tag.startswith("h"):
                level = int(tag[1])
                self.headings.append(value)
                self.heading_path = [item for item in self.heading_path if item[0] < level]
                self.heading_path.append((level, value))
            elif value and 12 <= len(value) <= 2200:
                self.blocks.append((tuple(label for _, label in self.heading_path), value))
            break

    def handle_data(self, data):
        if not self.skip_depth:
            for _, _, text in self.captures:
                text.append(data)


def _discover(name, deadline):
    _, body = _fetch("https://api.crossref.org/journals?" + urlencode({"query": name, "rows": 8}), deadline, json_expected=True)
    items = json.loads(body).get("message", {}).get("items", [])
    matches = [item for item in items if _normal(item.get("title", "")) == _normal(name)]
    if len(matches) != 1:
        raise LookupFailure("Crossref 未找到唯一同名期刊，请补充出版社官网链接。")
    match = matches[0]
    issns = [issn for issn in match.get("ISSN", []) if re.fullmatch(r"\d{4}-\d{3}[\dX]", issn)]
    if not issns:
        raise LookupFailure("目录记录缺少 ISSN，请补充出版社官网链接。")
    title = match["title"]
    publisher = _clean(match.get("publisher", "")).casefold()
    if "elsevier" in publisher:
        slug = _normal(title).replace(" ", "-")
        return title, "https://www.sciencedirect.com/journal/" + slug + "/publish/guide-for-authors", False
    if "wiley" in publisher:
        electronic = next(
            (item["value"] for item in match.get("issn-type", []) if item.get("type") == "electronic" and item.get("value") in issns),
            issns[0],
        )
        return title, "https://onlinelibrary.wiley.com/page/journal/" + electronic.replace("-", "") + "/homepage/author-guidelines", False

    query = urlencode({"rows": 2, "select": "URL,resource,container-title"})
    endpoint = f"https://api.crossref.org/journals/{issns[0]}/works?{query}"
    _, body = _fetch(endpoint, deadline, json_expected=True)
    works = json.loads(body).get("message", {}).get("items", [])
    for work in works:
        if not any(_normal(value) == _normal(title) for value in work.get("container-title", [])):
            continue
        publisher_url = work.get("resource", {}).get("primary", {}).get("URL") or work.get("URL", "")
        try:
            landing = _url(publisher_url, support={"doi.org"})
        except LookupFailure:
            continue
        resolver = landing.hostname == "doi.org"
        return title, publisher_url, resolver
    raise LookupFailure("已定位期刊目录记录，请补充出版社官网链接以核对投稿指南。")


def _journal_identity(page, name):
    expected = _normal(name)
    marker = re.compile(r"^(?:learn about |author guidelines (?:for |of )?)| author guidelines$", re.I)
    for line in (page.title, *page.headings[:18]):
        for fragment in re.split(r"\||\s[-–—]\s", line):
            candidate = _normal(marker.sub("", fragment.strip()))
            if candidate and candidate == expected:
                return True
    return False


def _guidelines_present(page, url):
    markers = " ".join((page.title, *page.headings[:35]))
    if GUIDE_WORDS.search(markers):
        return len(page.blocks) >= 2
    section_count = sum(
        any(pattern in heading.casefold() for heading in page.headings)
        for pattern in ("manuscript preparation", "before you submit", "article types", "data availability")
    )
    contextual_guide_path = GUIDE_ROUTES.search(urlsplit(url).path) is not None
    return contextual_guide_path and section_count >= 2 and len(page.blocks) >= 3


def _guide_link(page, url, name):
    matching = []
    for label, href in page.links:
        if not (GUIDE_WORDS.search(label) or GUIDE_ROUTES.search(href)):
            continue
        candidate = urljoin(url, href)
        try:
            parts = _url(candidate)
        except LookupFailure:
            continue
        if parts.path == urlsplit(url).path and parts.query == urlsplit(url).query:
            continue
        priority = 2 * bool(GUIDE_WORDS.search(label)) + int(_normal(name).replace(" ", "-") in parts.path)
        matching.append((priority, candidate))
    return max(matching, default=(0, ""), key=lambda item: item[0])[1]


def _templates(page, url):
    seen = set()
    found = []
    for label, href in page.links:
        path_text = urlsplit(href)._replace(query="", fragment="").geturl()
        template_name = TEMPLATE_WORDS.search(label) or "template" in path_text.lower()
        latex_path = bool(re.search(r"/(?:latex|latex-author-support)/?$", path_text, re.I))
        if not (template_name or latex_path):
            continue
        if not re.search(r"template|latex|manuscript|author.support|\.docx?$|\.zip$|\.tex$|\.dotx?$", label + " " + path_text, re.I):
            continue
        candidate = urljoin(url, href)
        try:
            parts = _url(candidate, support=TEMPLATE_HOSTS)
        except LookupFailure:
            continue
        canonical = urlunsplit(parts._replace(fragment=""))
        if canonical in seen or canonical == url:
            continue
        seen.add(canonical)
        found.append({"url": canonical, "title": (label or parts.path.rsplit("/", 1)[-1] or "排版模板")[:130]})
        if len(found) == 8:
            break
    return found


def _article_labels(article_type):
    if not article_type:
        return ()
    normalized = _normal(article_type)
    return next((labels for labels in ARTICLE_ALIASES.values() if normalized in labels), (normalized,))


def _type_match(value, labels):
    words = _normal(value)
    return any(re.search(rf"(?<!\w){re.escape(label)}(?!\w)", words) for label in labels if label not in {"article", "review"}) or (
        words in {"article", "review"} and words in labels
    )


def _filter_blocks(page, article_type):
    labels = _article_labels(article_type)
    matched = bool(labels) and any(_type_match(heading, labels) for heading in page.headings)
    shared = []
    scoped = []
    named_types = tuple(label for items in ARTICLE_ALIASES.values() for label in items if label not in {"article", "review"})
    for path, text in page.blocks:
        type_scopes = [heading for heading in path if ARTICLE_HEADING.match(heading)]
        has_type = bool(labels) and _type_match(text, labels)
        enriched = f"{path[-1]}: {text}" if path else text
        if type_scopes:
            if labels and any(_type_match(heading, labels) for heading in type_scopes):
                scoped.append(enriched)
            continue
        if has_type:
            if re.search(r"\b(?:types?|formats?|accepts?|publishes?|submissions?|manuscripts?|words?|abstract|includes?)\b", text, re.I):
                matched = True
            scoped.append(enriched)
        elif not _type_match(text, named_types):
            shared.append(enriched)
    status = ("matched" if matched else "not_found") if labels else "unspecified"
    return status, scoped + shared, scoped


def _requirements(blocks, scoped_blocks=None):
    requirements = []
    limits = {}
    joined = "\n".join(blocks)
    numeric_text = joined if scoped_blocks is None else "\n".join(scoped_blocks)
    abstract = re.compile(
        r"\babstract\b[^.;\n]{0,100}?(?:maximum(?: of)?|limit(?:ed)?(?: to)?(?: of)?|up to|"
        r"no more than|not exceed|not exceeding|no longer than|fewer than)\s*(\d{2,4})\s*words?\b|"
        r"\babstract\b[^.;\n]{0,65}?\b(\d{2,4})\s*words?\s*(?:maximum|max\b|limit\b)",
        re.I,
    )
    values = {int(value) for match in abstract.findall(numeric_text) for value in match if value}
    if len(values) == 1:
        limits["abstractMaxWords"] = values.pop()
        requirements.append(f"摘要字数上限 {limits['abstractMaxWords']} 词。")
    elif values:
        requirements.append("该页列出多个摘要字数限制，请核对不同稿件类型的适用范围。")

    figure_lines = [
        line for line in blocks if re.search(r"\b(?:figures?|images?|graphics?|artwork)\b", line, re.I)
    ]
    figure_dpi = {
        int(value)
        for line in figure_lines
        for value in re.findall(r"\b(?:at least|minimum(?: of)?|not less than)\s*(\d{2,4})\s*dpi\b", line, re.I)
    }
    if len(figure_dpi) == 1:
        limits["figureDpi"] = figure_dpi.pop()
        requirements.append(f"官网对适用图件给出的最低分辨率为 {limits['figureDpi']} DPI。")
    figure_format_sets = {
        tuple(sorted(set(re.findall(r"\b(?:TIFF?|EPS|PNG|JPEG|JPG|PDF|SVG)\b", line.upper()))))
        for line in figure_lines
        if re.search(r"\b(?:file formats?|files? (?:are accepted|accepted)|accepted (?:file )?formats?)\b", line, re.I)
    } - {()}
    if len(figure_format_sets) == 1:
        limits["figureFormats"] = list(figure_format_sets.pop())
        requirements.append("官网列出的适用图件格式包括 " + "、".join(limits["figureFormats"]) + "。")
    requires_double = re.search(
        r"\b(?:must be|should be|use|please use|requires?)\s+double[- ]spac(?:ed|ing)\b", numeric_text, re.I
    )
    conflicting_spacing = re.search(r"\b(?:single[- ]spac(?:ed|ing)|1(?:\.5)?[- ]line spacing)\b", numeric_text, re.I)
    if requires_double and not conflicting_spacing:
        limits["doubleSpacing"] = True
    template_policy = [line for line in blocks if re.search(r"\btemplate\b", line, re.I)]
    mandatory = [
        line for line in template_policy
        if re.search(r"\b(?:must (?:use|prepare|format|submit)|required to use)\b[^.;]{0,120}\btemplate\b", line, re.I)
        and not re.search(r"\b(?:if|for revised manuscripts|for LaTeX|where applicable)\b", line, re.I)
    ]
    optional = any(re.search(r"\b(?:optional|not required|encourage[ds]?|recommend(?:ed)?)\b", line, re.I) for line in template_policy)
    if mandatory and not optional:
        limits["templateRequired"] = True
        requirements.append("官网要求为适用稿件使用所提供的模板。")
    if re.search(r"\b(?:must be (?:written|submitted) in English|only accepts? manuscripts (?:written )?in English)\b", joined, re.I):
        limits["manuscriptLanguage"] = "en"
        requirements.append("官网要求英文稿件。")
    anonymous_review = re.compile(
        r"\bdouble[- –](?:blind|anonymous|anonymi[sz]ed)\b[^.;\n]{0,55}\b(?:review|submission)\b"
        r"|\b(?:anonymous|anonymi[sz]ed|blinded) (?:main )?manuscript\b",
        re.I,
    )
    title_only = re.compile(
        r"\b(?:authors?|author (?:details|information|names)).{0,95}\b(?:only on|on a separate)\b.{0,25}\btitle page\b"
        r"|\bseparate title page\b.{0,115}\b(?:author names?|author details|author information|all authors)\b",
        re.I,
    )
    discretionary = re.compile(r"\b(?:optional|may opt|not required|does not require|do not need|not necessary|rather than|instead of)\b", re.I)
    if any(anonymous_review.search(line) and not discretionary.search(line) for line in blocks):
        limits["anonymizedManuscript"] = True
        requirements.append("官网说明采用匿名主稿或双盲评审，请将作者资料与主稿分开。")
    elif any(title_only.search(line) and not discretionary.search(line) for line in blocks):
        limits["authorTitlePageOnly"] = True
        requirements.append("官网要求作者资料放入单独的标题页。")
    patterns = (
        (r"\b(?:data availability statement|data availability section)\b", "作者指南说明了数据可得性声明的准备要求。"),
        (r"\b(?:competing interests statement|conflict of interest statement|declaration of competing interest)\b", "作者指南列有利益冲突或竞合利益声明。"),
        (r"\b(?:cover letter)\b", "官网包含投稿附信的说明。"),
        (r"\b(?:single[- ]column|single column)\b", "官网提及单栏排版，请以具体稿件类型和投稿阶段的要求为准。"),
        (r"\b(?:double[- ]spaced|double spacing)\b", "官网提及双倍行距，请以具体稿件类型和投稿阶段的要求为准。"),
        (r"\b(?:title page)\b", "官网包含标题页和作者信息的准备说明。"),
        (r"\b(?:Microsoft Word|\.docx|Word format)\b", "官网含有 Microsoft Word 文件格式相关说明。"),
        (r"\bLaTeX\b", "官网含有 LaTeX 稿件提交或排版说明。"),
        (r"\b(?:figure legends?|figure captions?)\b", "官网包含图注和图片准备说明。"),
        (r"\b(?:ethics approval|ethical approval|informed consent)\b", "官网说明了适用研究的伦理批件或知情同意要求。"),
    )
    requirements.extend(description for pattern, description in patterns if re.search(pattern, joined, re.I))
    present = [section for section in MANUSCRIPT_SECTIONS if re.search(rf"\b{section}\b", joined, re.I)]
    if len(present) >= 5:
        requirements.append("官网稿件说明提到的章节包括 " + "、".join(present) + "。")
    return requirements[:10], limits


def _updated(page):
    for candidate in page.dates:
        try:
            return datetime.fromisoformat(candidate.replace("Z", "+00:00")).isoformat()
        except ValueError:
            continue
    for _, block in page.blocks:
        match = re.fullmatch(r"(?:last (?:updated|modified)|updated on|last revised)\s*[:：]?\s*(.{4,45})", block, re.I)
        if match:
            return match.group(1)
    return ""


def lookup_journal(name, official_url="", article_type=""):
    """Return a source-grounded lookup, with explicit review when coverage is uncertain."""
    name = _clean(name)[:180]
    official_url = str(official_url or "").strip()
    article_type = _clean(article_type)[:120]
    result = {
        "name": name, "officialUrl": "", "articleType": article_type, "title": "",
        "status": "needs_review", "sourceUrl": "", "templateUrls": [], "templates": [],
        "checkedAt": datetime.now(timezone.utc).isoformat(timespec="seconds"), "publisherUpdatedAt": "",
        "requirements": [], "limits": {}, "articleTypeStatus": "not_found" if article_type else "unspecified",
        "scope": "unknown", "message": "",
    }
    if not name:
        return {**result, "status": "error", "message": "请输入期刊名称。"}

    deadline = monotonic() + LOOKUP_TIMEOUT
    known = next((record for record in JOURNALS if _normal(name) in {_normal(value) for value in record[1] + (record[0],)}), None)
    publisher_scope = False
    route_identity = False
    resolver = False
    try:
        if official_url:
            url = urlunsplit(_url(official_url)._replace(fragment=""))
            title = known[0] if known else name
            if known and url == known[2]:
                route_identity = known[3]
                publisher_scope = not known[3]
        elif known:
            title, _, url, route_identity = known
            publisher_scope = not route_identity
        else:
            title, url, resolver = _discover(name, deadline)
        result["officialUrl"] = url
        final_url, content = _fetch(url, deadline, resolver=resolver)
        page = _Page(content)
        if not _guidelines_present(page, final_url):
            follow = _guide_link(page, final_url, title)
            if follow:
                final_url, content = _fetch(follow, deadline)
                page = _Page(content)
        result["officialUrl"] = final_url
        result["sourceUrl"] = final_url
        result["title"] = page.title or title

        if not _guidelines_present(page, final_url):
            result["message"] = "官网页面已读取，尚未识别出完整的作者指南。请提供投稿指南页面链接。"
            return result
        route_matches = route_identity and urlsplit(final_url).hostname == urlsplit(url).hostname and (
            urlsplit(final_url).path.rstrip("/") == urlsplit(url).path.rstrip("/")
        )
        journal_scope = route_matches or _journal_identity(page, title)
        if not (journal_scope or publisher_scope):
            result["message"] = "作者指南已经打开，尚需人工确认页面对应的期刊。"
            return result

        article_status, blocks, scoped = _filter_blocks(page, article_type)
        requirements, limits = _requirements(blocks, scoped if article_type else None)
        templates = _templates(page, final_url)
        result.update(
            articleTypeStatus=article_status,
            requirements=requirements,
            limits=limits,
            templates=templates,
            templateUrls=[entry["url"] for entry in templates],
            publisherUpdatedAt=_updated(page),
            scope="journal" if journal_scope else "publisher",
        )
        if not journal_scope:
            result["message"] = "已读取出版社通用作者指南，请确认该期刊及稿件类型适用的补充要求。"
        elif article_status == "not_found":
            result["message"] = "已读取该期刊的作者指南，所选稿件类型仍需人工核对。"
        else:
            result["status"] = "verified"
            result["message"] = (
                "已实时核对期刊作者指南，模板链接来自该官网页面。"
                if templates else "已实时核对期刊作者指南，该页面未识别出模板链接。"
            )
        return result
    except LookupFailure as exc:
        result["message"] = f"{exc} 可使用官方链接人工复核。"
    except (OSError, http.client.HTTPException, ValueError, TypeError, KeyError, AttributeError):
        result["message"] = "本次未能读取出版社官网，可在网络恢复后重新核对。"
    return result
