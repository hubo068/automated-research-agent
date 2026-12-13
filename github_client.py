"""Workspace-scoped GitHub public repository reads, quota tracking and bounded memory cache."""

from collections import OrderedDict
from datetime import datetime
from http.client import HTTPException
import json
import re
from threading import Event, Lock
import time

import dataset_transfer as transfer
from dataset_transfer import DatasetTransferError, read_public_resource


API = "https://api.github.com"
API_VERSION = "2026-03-10"
BUCKETS = {"core": "普通 API", "search": "仓库搜索"}
_REPO = re.compile(r"/repos/[\w-]+/[\w.-]+(?:/(?:releases|readme|commits(?:/[\w.-]+)?|git/trees/[0-9a-fA-F]{40,64}))?", re.ASCII)
_CACHE_BYTES = 24 * 1024 * 1024
_CACHE_ENTRIES = 128
_CHECKS = {"/user", "/rate_limit"}


class GitHubError(DatasetTransferError):
    def __init__(self, message, status=0, *, halt=False):
        super().__init__(message)
        self.status = status
        self.halt = halt


def _number(value):
    text = str(value)
    return int(text) if re.fullmatch(r"[0-9]{1,10}", text) else None


def _ttl(endpoint):
    if endpoint in _CHECKS:
        return 0
    if endpoint.startswith("/search/"):
        return 60
    if re.search(r"/(?:git/trees/|commits/|readme\?ref=)[a-fA-F0-9]{40,64}(?:\?|$)", endpoint):
        return 3600
    return 300


def _address(endpoint):
    # Paths originate in the repository adapters. The general URL reader never
    # receives credentials, even for user-supplied links to api.github.com.
    path = endpoint.partition("?")[0]
    if (not (path in _CHECKS or path == "/search/repositories" or _REPO.fullmatch(path))
            or any(part in {".", ".."} for part in path.split("/"))
            or (path in _CHECKS and path != endpoint)):
        raise GitHubError("GitHub API 请求路径无效。")
    return transfer.validate_public_dataset_url(API + endpoint, allow_query=True)


class RepositoryAPI:
    """Keep trusted API paths distinct from arbitrary paper and raw file URLs."""

    def __init__(self, client, read, stop, deadline):
        self.client = client or GitHubClient()
        self.stop = stop
        self.deadline = deadline
        self.public_read = read if client is None and read is not read_public_resource else None

    def get(self, endpoint, max_bytes=2 * 1024 * 1024):
        deadline = min(self.deadline, time.monotonic() + 12)
        if self.public_read:
            return json.loads(self.public_read(_address(endpoint).geturl(), stop=self.stop, deadline=deadline,
                                               max_bytes=max_bytes, allow_query="?" in endpoint))
        return self.client.get(endpoint, stop=self.stop, deadline=deadline, max_bytes=max_bytes)


class GitHubClient:
    """One credential scope per workspace. Serialize API traffic, never state reads."""

    def __init__(self, token=""):
        self._token = token
        self._lock = Lock()
        self._gate = Lock()
        self._retired = False
        self._cache = OrderedDict()
        self._size = self._hits = 0
        self._quota = {}
        self._pause = 0
        self._invalid = False
        self._login = ""
        self._checked = 0
        self._error = ""

    @property
    def configured(self):
        return bool(self._token)

    def retire(self):
        with self._lock:
            self._retired = True
            self._token = ""
            self._cache.clear()
            self._size = 0

    def _active(self):
        if self._retired:
            raise GitHubError("GitHub 凭据已更换，请重新查找。", halt=True)

    def _update(self, bucket, limit, remaining, reset):
        limit, remaining, reset = map(_number, (limit, remaining, reset))
        if remaining is None:
            return
        now = int(time.time())
        if not reset:
            reset = now + 60
        elif reset <= now:
            reset = now + 1
        self._quota[bucket] = {"limit": limit, "remaining": remaining, "reset": reset}

    def _blocked(self, bucket):
        now = time.time()
        mode = "已配置令牌" if self.configured else "匿名访问"
        if self._pause > now:
            until, reason = self._pause, "触发频率限制，已暂停 API 请求"
        else:
            row = self._quota.get(bucket, {})
            if row.get("remaining") != 0 or row["reset"] <= now:
                return ""
            until, reason = row["reset"], f"{BUCKETS[bucket]} 额度已用完"
        when = datetime.fromtimestamp(until).strftime("%m-%d %H:%M:%S")
        hint = "" if self.configured else " 也可在运行设置中配置 GitHub Token。"
        return f"GitHub（{mode}）{reason}，请于 {when} 后重试。{hint}"

    def snapshot(self):
        with self._lock:
            warnings = list(dict.fromkeys(filter(None, (self._blocked(bucket) for bucket in BUCKETS))))
            return {"configured": self.configured, "login": self._login, "checkedAt": self._checked,
                    "error": self._error, "warnings": warnings, "cacheHits": self._hits,
                    "quota": {k: v.copy() for k, v in self._quota.items() if v["reset"] > time.time()}}

    def usage(self):
        state = self.snapshot()
        details = ["令牌访问" if state["configured"] else "匿名访问"]
        for bucket, row in state["quota"].items():
            details.append(f"{BUCKETS[bucket]} 剩余 {row['remaining']}/{row['limit'] or '—'}")
        if state["cacheHits"]:
            details.append(f"工作台累计命中缓存 {state['cacheHits']} 次")
        return "，".join(details)

    def _observe(self, response, bucket, secondary):
        status = response.status
        header = response.getheader
        resource = header("X-RateLimit-Resource")
        if resource in BUCKETS:
            bucket = resource
        remaining = header("X-RateLimit-Remaining")
        self._update(bucket, header("X-RateLimit-Limit"), remaining, header("X-RateLimit-Reset"))
        if status == 200:
            self._invalid = False
            self._error = ""
            return
        if status == 401:
            self._invalid = True
            self._login = ""
            self._error = "GitHub 认证失败（HTTP 401），请在运行设置检查令牌是否有效或已过期。"
            raise GitHubError(self._error, status, halt=True)
        if status in (403, 429):
            delay = transfer._retry_after_seconds(header("Retry-After"))
            if remaining == "0" and delay:
                row = self._quota[bucket]
                row["reset"] = max(row["reset"], int(time.time() + min(delay, 86400)) + 1)
            elif remaining != "0" and (delay or secondary or status == 429):
                self._pause = time.time() + min(delay or 60, 86400)
            reason = self._blocked(bucket)
            if reason:
                raise GitHubError(f"{reason}（HTTP {status}）", status, halt=True)
            raise GitHubError("GitHub 拒绝访问（HTTP 403），请检查仓库可见性、令牌读取权限或组织策略。", status)
        if 300 <= status < 400:
            raise GitHubError("GitHub API 返回跳转，已停止请求。请核对仓库最新地址。", status)
        raise GitHubError(f"GitHub API 返回 HTTP {status}。", status)

    def _request(self, url, headers, stop, deadline, max_bytes):
        conn, response = transfer._request_relay(url, stop, deadline, github_headers=headers)
        try:
            secondary = False
            if response.status == 403 and response.getheader("X-RateLimit-Remaining") != "0":
                # Classify a secondary limit without exposing the upstream body.
                try:
                    body = transfer.read_bounded_response(response, stop, deadline, 16384).lower()
                    secondary = b"secondary rate limit" in body or b"abuse detection" in body
                except DatasetTransferError:
                    pass
            bucket = "search" if url.path.startswith("/search/") else "core"
            with self._lock:
                self._active()
                self._observe(response, bucket, secondary)
            if "json" not in (response.getheader("Content-Type") or "").lower():
                raise GitHubError("GitHub API 未返回 JSON 数据。")
            raw = transfer.read_bounded_response(response, stop, deadline, max_bytes)
            observed = None
            if _number(response.getheader("X-RateLimit-Remaining")) is not None:
                observed = response.getheader("X-RateLimit-Resource") or bucket
            return raw, observed
        finally:
            response.close()
            conn.close()

    def _cache_put(self, key, raw):
        ttl = _ttl(key)
        if not ttl or len(raw) > _CACHE_BYTES:
            return
        while self._size + len(raw) > _CACHE_BYTES or len(self._cache) >= _CACHE_ENTRIES:
            _, (_, old) = self._cache.popitem(last=False)
            self._size -= len(old)
        self._cache[key] = (time.monotonic() + ttl, raw)
        self._size += len(raw)

    def get(self, endpoint, *, stop, deadline, max_bytes=2 * 1024 * 1024):
        url = _address(endpoint)
        while not self._gate.acquire(timeout=min(0.15, transfer._io_timeout(stop, deadline))):
            pass
        try:
            with self._lock:
                self._active()
                if self._invalid and endpoint not in _CHECKS:
                    raise GitHubError(self._error, 401, halt=True)
                cached = self._cache.get(endpoint)
                if cached:
                    until, raw = cached
                    if until > time.monotonic():
                        if len(raw) > max_bytes:
                            raise GitHubError("GitHub 目录或结果超出本轮读取范围。")
                        self._hits += 1
                        self._cache.move_to_end(endpoint)
                        return json.loads(raw)
                    del self._cache[endpoint]
                    self._size -= len(raw)
                bucket = "search" if url.path.startswith("/search/") else "core"
                reason = self._blocked(bucket)
                if reason and (endpoint != "/rate_limit" or self._pause > time.time()):
                    raise GitHubError(reason, halt=True)
                headers = {"Accept": "application/vnd.github+json", "X-GitHub-Api-Version": API_VERSION}
                if self._token:
                    headers["Authorization"] = f"Bearer {self._token}"
            raw, observed = self._request(url, headers, stop, deadline, max_bytes)
            try:
                result = json.loads(raw)
            except (ValueError, RecursionError):
                raise GitHubError("GitHub API 返回的数据无法解析。") from None
            if not isinstance(result, (dict, list)):
                raise GitHubError("GitHub API 返回的数据格式无效。")
            with self._lock:
                self._active()
                if self._token and self._token.encode() in raw:
                    raise GitHubError("GitHub 返回内容包含敏感信息，已丢弃。")
                if endpoint == "/rate_limit":
                    self._overview(result, observed)
                if re.fullmatch(r"/repos/[^/]+/[^/]+", endpoint):
                    if not isinstance(result, dict) or result.get("private") is not False:
                        raise GitHubError("仅支持核验公开 GitHub 仓库。")
                self._cache_put(endpoint, raw)
            return result
        except InterruptedError:
            raise
        except (OSError, HTTPException):
            raise GitHubError("GitHub API 请求超时或连接中断，请检查网络和代理。") from None
        finally:
            self._gate.release()

    def _overview(self, info, observed):
        # A live response header takes precedence over the overview for that bucket.
        resources = info.get("resources") if isinstance(info, dict) else None
        for bucket in BUCKETS:
            if bucket == observed:
                continue
            row = resources.get(bucket) if isinstance(resources, dict) else None
            if not isinstance(row, dict) or any(_number(row.get(k)) is None for k in ("limit", "remaining", "reset")):
                raise GitHubError("GitHub 未返回有效的普通 API 和搜索额度。")
            self._update(bucket, row["limit"], row["remaining"], row["reset"])

    def check(self):
        """Manual probe. No token echo, no automatic background quota polling."""
        stop, deadline = Event(), time.monotonic() + 15
        try:
            self.get("/rate_limit", stop=stop, deadline=deadline, max_bytes=128_000)
            if self.configured:
                user = self.get("/user", stop=stop, deadline=deadline, max_bytes=128_000)
                name = user.get("login") if isinstance(user, dict) else None
                if not isinstance(name, str) or not re.fullmatch(r"[\w-]{1,100}", name, re.ASCII):
                    raise GitHubError("GitHub 未返回可核验的账号。")
                with self._lock:
                    self._active()
                    self._login = name
        except (DatasetTransferError, OSError) as exc:
            with self._lock:
                if isinstance(exc, GitHubError) and exc.halt and exc.status != 401:
                    self._error = ""
                else:
                    self._error = str(exc) if isinstance(exc, DatasetTransferError) else "GitHub 连接超时。"
        with self._lock:
            self._checked = int(time.time())
        return self.snapshot()
