"""Download public dataset files on the workbench and relay them over SFTP."""

from __future__ import annotations

from base64 import b64encode
from contextlib import contextmanager, nullcontext
from email.utils import parsedate_to_datetime
import hashlib
import http.client
import ipaddress
import json
import posixpath
from queue import Empty, Queue
import re
import socket
import ssl
import tempfile
from threading import BoundedSemaphore, Thread
import time
from urllib.parse import unquote, urljoin, urlsplit
from urllib.request import getproxies, proxy_bypass

from runner import _log


_REDIRECT_CODES = {301, 302, 303, 307, 308}
_RETRY_CODES = {408, 429, 500, 502, 503, 504}
_MAX_REDIRECTS = 3
_CHUNK_BYTES = 1024 * 1024
_DNS_SECONDS = 5
_IO_SECONDS = 15
_PROGRESS_SECONDS = 15
_RETRY_DELAY_SECONDS = 3
_MAX_RETRY_DELAY_SECONDS = 60
_STREAM_JSON_BYTES = 2 * 1024 * 1024
_DNS_SLOTS = BoundedSemaphore(4)
_TLS_CONTEXT = ssl.create_default_context()
_ALIAS = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,63}\Z")
_CONTROL = re.compile(r"[\x00-\x1f\x7f]")
_NETWORK_LABEL = re.compile(r"[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\Z")
_LOCAL_SUFFIXES = {".localhost", ".local", ".localdomain", ".internal", ".lan", ".home", ".test"}


class DatasetTransferError(RuntimeError):
    """A transfer error that can be shown without exposing URLs or credentials."""

    def __init__(self, message, *, retryable=False, retry_after_seconds=0):
        super().__init__(message)
        self.retryable = retryable
        self.retry_after_seconds = retry_after_seconds


class _TransferDeadline(TimeoutError):
    pass


def _is_public_ip(address):
    if isinstance(address, ipaddress.IPv6Address):
        if address.scope_id or address.sixtofour is not None or address.teredo is not None:
            return False
        address = address.ipv4_mapped or address
    return address.is_global and not (address.is_multicast or address.is_reserved)


def validate_public_dataset_url(address, *, redirect=False, allow_query=False):
    """Validate URL syntax and literal hosts before any DNS or connection."""
    limit = 16384 if redirect else 1600
    if (not isinstance(address, str) or not address or len(address) > limit
            or not address.isascii() or re.search(r"[\x00-\x20\x7f\\#]", address)
            or ("?" in address and not (redirect or allow_query))):
        raise ValueError("数据下载需要直接 HTTPS 地址，不能含账号口令、查询参数或片段。")
    try:
        url = urlsplit(address)
        port = 443 if url.port is None else url.port
    except ValueError:
        raise ValueError("数据下载地址格式无效。") from None
    if (url.scheme != "https" or not url.hostname or url.username is not None or url.password is not None
            or not 1 <= port <= 65535):
        raise ValueError("数据下载需要公网 HTTPS 地址，不能含账号或口令。")
    host = url.hostname.removesuffix(".")
    try:
        ip = ipaddress.ip_address(host)
    except ValueError:
        labels = host.split(".")
        if (len(host) > 253 or len(labels) < 2 or any(not _NETWORK_LABEL.fullmatch(label) for label in labels)
                or all(label.isdigit() for label in labels) or any(host.endswith(suffix) for suffix in _LOCAL_SUFFIXES)):
            raise ValueError("HTTPS 数据来源必须使用公开主机地址。") from None
    else:
        if not _is_public_ip(ip):
            raise ValueError("HTTPS 数据来源不能指向本机或私有网络。")
    return url


def can_relay_dataset(source):
    """Whether the configured source can be fetched on the workbench."""
    try:
        validate_public_dataset_url(source)
    except ValueError:
        return False
    return True


def _validate_dataset_type(content_type):
    media_type = (content_type or "").split(";", 1)[0].strip().lower()
    if media_type in {"text/html", "application/xhtml+xml"}:
        raise ValueError("数据来源返回了网页，请使用文件的直接下载地址。")
    if media_type == "application/problem+json":
        raise ValueError("数据来源返回了错误详情，未提供所需文件。")
    return media_type


def _validate_dataset_prefix(prefix):
    start = prefix.lstrip()
    if start.startswith(b"\xef\xbb\xbf"):
        start = start[3:].lstrip()
    start = start.lower()
    if start.startswith((b"<!doctype html", b"<html", b"<head", b"<body")):
        raise ValueError("数据来源返回了网页，请使用文件的直接下载地址。")
    if start.startswith(b"version https://git-lfs.github.com/spec/v1"):
        raise ValueError("数据来源返回了 Git LFS 指针，请使用实际文件的下载地址。")


def _is_json(name, source, media_type):
    source_path = unquote(urlsplit(source).path).lower()
    return (name.lower().endswith(".json") or source_path.endswith(".json")
            or media_type == "application/json" or media_type.endswith("+json"))


def validate_downloaded_dataset(
        path_or_stream, *, name, source, content_type=None, expected_size=None, parse_json=True):
    """Validate a staged dataset path or seekable binary stream before publishing it."""
    media_type = _validate_dataset_type(content_type)

    context = nullcontext(path_or_stream) if hasattr(path_or_stream, "read") else open(path_or_stream, "rb")
    with context as handle:
        try:
            handle.seek(0, 2)
            size = handle.tell()
            if not size:
                raise ValueError("数据来源返回了空文件。")
            if expected_size is not None and size != expected_size:
                raise ValueError("文件大小与数据来源记录不一致。")
            handle.seek(0)
            _validate_dataset_prefix(handle.read(512))
            if parse_json and _is_json(name, source, media_type):
                handle.seek(0)
                try:
                    json.load(handle)
                except (ValueError, RecursionError):
                    raise ValueError("文件无法解析为 JSON，请核对数据来源。") from None
        finally:
            handle.seek(0)


def _io_timeout(stop, deadline):
    if stop.is_set():
        raise InterruptedError("已停止数据中转。")
    remaining = deadline - time.monotonic()
    if remaining <= 0:
        raise _TransferDeadline("数据中转已达到本轮时间上限。")
    return min(_IO_SECONDS, remaining)


def _public_addresses(host, port, stop, deadline):
    def dns_time_left():
        _io_timeout(stop, deadline)
        remaining = dns_deadline - time.monotonic()
        if remaining <= 0:
            raise DatasetTransferError("工作台解析数据来源的域名超时。", retryable=True)
        return min(0.25, remaining)

    dns_deadline = time.monotonic() + min(_DNS_SECONDS, _io_timeout(stop, deadline))
    while not _DNS_SLOTS.acquire(timeout=dns_time_left()):
        pass
    result = Queue(maxsize=1)

    def resolve():
        try:
            result.put(socket.getaddrinfo(host, port, type=socket.SOCK_STREAM))
        except OSError as error:
            result.put(error)
        finally:
            _DNS_SLOTS.release()

    try:
        Thread(target=resolve, daemon=True, name="dataset-dns").start()
    except RuntimeError:
        _DNS_SLOTS.release()
        raise DatasetTransferError("工作台暂时无法解析数据来源的域名。", retryable=True) from None
    while True:
        try:
            records = result.get(timeout=dns_time_left())
            break
        except Empty:
            pass
    if isinstance(records, OSError):
        raise DatasetTransferError("工作台无法解析数据来源的域名。", retryable=True)
    addresses = list(dict.fromkeys(ipaddress.ip_address(row[4][0]) for row in records))
    if not addresses or any(not _is_public_ip(address) for address in addresses):
        raise DatasetTransferError("数据来源没有解析为允许的公网地址。")
    return sorted(addresses, key=lambda address: address.version)


def _workbench_proxy(url):
    address = getproxies().get("https")
    if not address or proxy_bypass(url.netloc):
        return None
    try:
        proxy = urlsplit(address if "://" in address else "http://" + address)
        port = 80 if proxy.port is None else proxy.port
    except ValueError:
        raise DatasetTransferError("工作台的下载代理配置无效。") from None
    if (proxy.scheme != "http" or not proxy.hostname or not 1 <= port <= 65535
            or proxy.path not in ("", "/") or proxy.query or proxy.fragment):
        raise DatasetTransferError("工作台下载需要支持 CONNECT 的 HTTP 代理。")
    headers = {}
    if proxy.username is not None:
        account = unquote(proxy.username) + ":" + unquote(proxy.password or "")
        headers["Proxy-Authorization"] = "Basic " + b64encode(account.encode("utf-8")).decode("ascii")
    return proxy.hostname, port, headers


class _PinnedDatasetConnection(http.client.HTTPSConnection):
    def __init__(self, host, port, address, timeout, proxy):
        super().__init__(host, port, timeout=timeout, context=_TLS_CONTEXT)
        self._endpoint = (str(address), port)
        if proxy:
            proxy_host, proxy_port, headers = proxy
            self._endpoint = (proxy_host, proxy_port)
            self.set_tunnel(str(address), port=port, headers=headers)

    def connect(self):
        # Pin the connection (and CONNECT when proxied) to the vetted IP while
        # authenticating the dataset host's original TLS name.
        self.sock = socket.create_connection(self._endpoint, timeout=self.timeout)
        try:
            if self._tunnel_host:
                self._tunnel()
            self.sock = self._context.wrap_socket(self.sock, server_hostname=self.host)
        except BaseException:
            self.close()
            raise


def _request_relay(url, stop, deadline, *, github_headers=None, range_start=0):
    if github_headers is not None and (url.scheme != "https" or url.netloc != "api.github.com"):
        raise DatasetTransferError("GitHub API 请求地址无效。")
    host = url.hostname.removesuffix(".")
    port = 443 if url.port is None else url.port
    addresses = _public_addresses(host, port, stop, deadline)
    proxy = _workbench_proxy(url)
    endpoint = (url.path or "/") + ("?" + url.query if url.query else "")
    headers = {"Host": url.netloc, "User-Agent": "ResearchWorkstation/1.0",
               "Accept-Encoding": "identity", "Connection": "close"}
    if range_start:
        if type(range_start) is not int or range_start < 0 or github_headers is not None:
            raise DatasetTransferError("下载续传位置无效。")
        headers["Range"] = f"bytes={range_start}-"
    if github_headers is not None:
        # Only the dedicated API client may supply these. Never attach them to
        # generic downloads, redirect hops or proxy CONNECT requests.
        headers.update(github_headers)
    connect_deadline = time.monotonic() + _io_timeout(stop, deadline)
    certificate_failure = False
    for address in addresses:
        timeout = min(8, connect_deadline - time.monotonic(), _io_timeout(stop, deadline))
        if timeout <= 0:
            break
        connection = _PinnedDatasetConnection(host, port, address, timeout, proxy)
        try:
            connection.request("GET", endpoint, headers=headers)
            return connection, connection.getresponse()
        except (OSError, http.client.HTTPException) as error:
            certificate_failure = certificate_failure or isinstance(error, ssl.SSLCertVerificationError)
            connection.close()
    if certificate_failure:
        raise DatasetTransferError("工作台无法验证数据来源的 HTTPS 证书。")
    raise DatasetTransferError("工作台无法连接数据来源，请检查工作台网络或代理。", retryable=True)


def _retry_after_seconds(value):
    value = (value or "").strip()
    if len(value) > 80 or not value.isascii():
        return 0
    if value.isdecimal():
        return int(value)
    try:
        until = parsedate_to_datetime(value)
        return max(0, until.timestamp() - time.time()) if until.tzinfo else 0
    except (ValueError, OverflowError, OSError):
        return 0


@contextmanager
def _open_relay(source, stop, deadline, *, allow_query=False, range_start=0):
    try:
        url = validate_public_dataset_url(source, allow_query=allow_query)
    except ValueError as error:
        raise DatasetTransferError(str(error)) from None
    for hop in range(_MAX_REDIRECTS + 1):
        try:
            connection, response = _request_relay(url, stop, deadline, **({"range_start": range_start} if range_start else {}))
        except DatasetTransferError as error:
            raise DatasetTransferError(f"访问 {url.hostname} 时失败。{error}", retryable=error.retryable,
                                       retry_after_seconds=error.retry_after_seconds) from None
        try:
            status = response.status
            if status == 200 or range_start and status == 206:
                yield response
                return
            if status not in _REDIRECT_CODES:
                github_limit = (status in {403, 429} and url.hostname == "api.github.com"
                                and response.getheader("X-RateLimit-Remaining") == "0")
                detail = {
                    401: "来源要求登录或授权。",
                    403: "来源拒绝下载。",
                    404: "数据文件不存在。",
                    429: "来源限制访问频率。",
                }.get(status, "来源未返回完整文件。")
                if github_limit:
                    detail = "GitHub 公开 API 的请求额度已用完。"
                raise DatasetTransferError(f"工作台访问 {url.hostname} 失败（HTTP {status}）。{detail}",
                                           retryable=status in _RETRY_CODES or github_limit,
                                           retry_after_seconds=_retry_after_seconds(response.getheader("Retry-After")))
            location = response.getheader("Location")
        finally:
            response.close()
            connection.close()
        if hop >= _MAX_REDIRECTS or not location:
            break
        try:
            url = validate_public_dataset_url(urljoin(url.geturl(), location), redirect=True)
        except ValueError:
            raise DatasetTransferError("数据文件跳转到不受支持的公网 HTTPS 地址。") from None
    raise DatasetTransferError("数据文件的下载跳转过多或缺少有效地址。")


def _response_size(response):
    length = response.headers.get("Content-Length")
    if length is None:
        return None
    if not length.isascii() or not length.isdecimal() or len(length) > 20:
        raise DatasetTransferError("数据来源返回了无效的文件长度。")
    return int(length)


def _response_chunks(response, stop, deadline, *, chunk_size=_CHUNK_BYTES):
    read = getattr(response, "read1", response.read)
    while True:
        timeout = _io_timeout(stop, deadline)
        sock = getattr(getattr(getattr(response, "fp", None), "raw", None), "_sock", None)
        try:
            if sock is not None:
                sock.settimeout(timeout)
            chunk = read(chunk_size)
        except (OSError, http.client.HTTPException):
            _io_timeout(stop, deadline)
            raise DatasetTransferError("数据文件下载过程中断。", retryable=True) from None
        if not chunk:
            break
        yield chunk


def read_bounded_response(response, stop, deadline, max_bytes):
    size = _response_size(response)
    if size is not None and size > max_bytes:
        raise DatasetTransferError("数据来源元数据超过大小上限。")
    body = bytearray()
    for chunk in _response_chunks(response, stop, deadline, chunk_size=min(_CHUNK_BYTES, max_bytes + 1)):
        if len(body) + len(chunk) > max_bytes:
            raise DatasetTransferError("数据来源元数据超过大小上限。")
        body.extend(chunk)
    if size is not None and size != len(body):
        raise DatasetTransferError("数据来源元数据不完整。", retryable=True)
    _io_timeout(stop, deadline)
    return bytes(body)


def read_public_resource(url, *, stop, deadline, max_bytes=2 * 1024 * 1024, allow_query=False):
    """Read bounded public metadata using the same pinned HTTPS transport as downloads."""
    if type(max_bytes) is not int or max_bytes < 1:
        raise ValueError("元数据大小限制须为正整数。")
    with _open_relay(url, stop, deadline, allow_query=allow_query) as response:
        return read_bounded_response(response, stop, deadline, max_bytes)


def _copy_relay(item, write, emit, stop, deadline, *, streaming=False, hashes=()):
    name, source = item["name"], item["source"]
    label = item.get("path", name) if streaming else name
    required = item.get("size") if streaming else None
    count = 0
    next_progress = time.monotonic() + _PROGRESS_SECONDS
    prefix = bytearray()
    partial_sample = None
    try:
        with _open_relay(source, stop, deadline) as response:
            media_type = _validate_dataset_type(response.headers.get("Content-Type"))
            advertised = _response_size(response)
            if required is not None and advertised is not None and required != advertised:
                raise DatasetTransferError("来源返回的文件长度与固定版本的记录不一致。")
            expected = required if required is not None else advertised
            if (streaming and (expected is None or expected <= _STREAM_JSON_BYTES)
                    and _is_json(name, source, media_type)):
                partial_sample = bytearray()
            for chunk in _response_chunks(response, stop, deadline):
                count += len(chunk)
                if expected is not None and count > expected:
                    raise DatasetTransferError("数据文件超过预期长度。")
                if len(prefix) < 512:
                    prefix.extend(chunk[:512 - len(prefix)])
                    _validate_dataset_prefix(prefix)
                if partial_sample is not None:
                    if count <= _STREAM_JSON_BYTES:
                        partial_sample.extend(chunk)
                    else:
                        partial_sample = None
                for _, digest, _ in hashes:
                    digest.update(chunk)
                write(chunk)
                if time.monotonic() >= next_progress:
                    total = f" / {expected:,}" if expected is not None else ""
                    action = "已中转" if streaming else "已下载"
                    _log(emit, f"工作台{action}数据集 {label} 的 {count:,}{total} 字节。")
                    next_progress = time.monotonic() + _PROGRESS_SECONDS
    except ValueError as error:
        raise DatasetTransferError(str(error)) from None
    if expected is not None and count != expected:
        raise DatasetTransferError("下载的文件长度不完整。", retryable=True)
    if not count:
        raise DatasetTransferError("数据来源返回了空文件。")
    for algorithm, digest, expected_hash in hashes:
        if digest.hexdigest() != expected_hash:
            raise DatasetTransferError(f"数据文件的 {algorithm} 校验值与固定版本的记录不一致。")
    if partial_sample is not None:
        try:
            json.loads(partial_sample)
        except (ValueError, RecursionError):
            raise DatasetTransferError("文件无法解析为 JSON，请核对数据来源。") from None
    _io_timeout(stop, deadline)
    return count, media_type


def _download_relay(item, output, emit, stop, deadline):
    count, content_type = _copy_relay(item, output.write, emit, stop, deadline)
    _io_timeout(stop, deadline)
    try:
        validate_downloaded_dataset(
            output, name=item["name"], source=item["source"], content_type=content_type, expected_size=item.get("size"))
    except ValueError as error:
        raise DatasetTransferError(str(error)) from None
    _io_timeout(stop, deadline)
    return count


def _publish_remote_dataset(sftp, destination, write_content, stop, deadline):
    part = posixpath.join(posixpath.dirname(destination), "." + posixpath.basename(destination) + ".partial")
    channel = sftp.get_channel()
    created = False
    try:
        channel.settimeout(_io_timeout(stop, deadline))
        with sftp.open(part, "wbx") as remote:
            created = True
            remote.set_pipelined(True)

            def write(chunk):
                channel.settimeout(_io_timeout(stop, deadline))
                remote.write(chunk)

            size = write_content(write)
        channel.settimeout(_io_timeout(stop, deadline))
        if sftp.stat(part).st_size != size:
            raise DatasetTransferError("实验服务器收到的数据长度不一致。")
        channel.settimeout(_io_timeout(stop, deadline))
        sftp.rename(part, destination)
        created = False
        return size
    except (InterruptedError, _TransferDeadline):
        raise
    except (OSError, EOFError):
        _io_timeout(stop, deadline)
        raise DatasetTransferError("无法上传数据到实验服务器，请检查 SSH 连接、目录权限和磁盘空间。") from None
    finally:
        if created:
            try:
                channel.settimeout(1)
                sftp.remove(part)
            except (OSError, EOFError):
                pass


def _upload_dataset(sftp, source, size, destination, emit, stop, deadline):
    def copy(write):
        sent = 0
        next_progress = time.monotonic() + _PROGRESS_SECONDS
        for chunk in iter(lambda: source.read(_CHUNK_BYTES), b""):
            write(chunk)
            sent += len(chunk)
            if time.monotonic() >= next_progress:
                _log(emit, f"已向实验服务器上传数据集 {posixpath.basename(destination)} 的 {sent:,} / {size:,} 字节。")
                next_progress = time.monotonic() + _PROGRESS_SECONDS
        return size

    _publish_remote_dataset(sftp, destination, copy, stop, deadline)


def _resource_file_hashes(item):
    size = item.get("size")
    sha256, git_sha = item.get("sha256"), item.get("gitSha")
    if size is not None and (type(size) is not int or size <= 0):
        raise DatasetTransferError("解析后资源的文件大小无效。")
    if sha256 not in (None, "") and (not isinstance(sha256, str) or not re.fullmatch(r"[0-9a-fA-F]{64}", sha256)):
        raise DatasetTransferError("解析后资源的 SHA-256 校验值无效。")
    if (git_sha not in (None, "")
            and (not isinstance(git_sha, str) or not re.fullmatch(r"[0-9a-fA-F]{40}", git_sha) or size is None)):
        raise DatasetTransferError("解析后资源的 Git 校验值或文件大小无效。")
    hashes = []
    if sha256:
        hashes.append(("SHA-256", hashlib.sha256(), sha256.lower()))
    if git_sha:
        header = f"blob {size}\0".encode("ascii")
        hashes.append(("Git SHA-1", hashlib.sha1(header, usedforsecurity=False), git_sha.lower()))
    return hashes


def _wait_to_retry(error, label, emit, stop, deadline):
    if not error.retryable:
        return False
    delay = max(_RETRY_DELAY_SECONDS, error.retry_after_seconds)
    _io_timeout(stop, deadline)
    if delay > _MAX_RETRY_DELAY_SECONDS or delay + 2 >= deadline - time.monotonic():
        if error.retry_after_seconds:
            _log(emit, f"文件 {label} 的来源要求等待约 {error.retry_after_seconds:g} 秒后再试。", "warning")
        return False
    _log(emit, f"文件 {label} 传输暂时失败。{error} 工作台将在 {delay:g} 秒后重试一次。", "warning")
    if stop.wait(delay):
        raise InterruptedError("已停止数据中转。")
    _io_timeout(stop, deadline)
    return True


def _stream_resolved_dataset(item, sftp, destination, emit, stop, deadline):
    label = item.get("path", item["name"])

    def transfer():
        hashes = _resource_file_hashes(item)

        def copy(write):
            count, _ = _copy_relay(item, write, emit, stop, deadline, streaming=True, hashes=hashes)
            return count

        return _publish_remote_dataset(sftp, destination, copy, stop, deadline)

    _log(emit, f"工作台正在将资源文件 {label} 中转到实验服务器，暂存目录为 {posixpath.dirname(destination)}。")
    try:
        size = transfer()
    except DatasetTransferError as error:
        if not _wait_to_retry(error, label, emit, stop, deadline):
            raise
        size = transfer()
    _log(emit, f"资源文件 {label} 已上传到实验服务器并通过校验（{size:,} 字节）。")
    return destination


def stage_dataset_relay(item, sftp, directory, emit, stop, deadline):
    """Download a public dataset on the workbench, then publish it in a private SFTP directory."""
    name = item["name"]
    if (not isinstance(name, str) or not _ALIAS.fullmatch(name)
            or not isinstance(directory, str) or not directory.startswith("/") or directory.startswith("//")
            or directory == "/" or posixpath.normpath(directory) != directory or "\\" in directory
            or _CONTROL.search(directory)):
        raise DatasetTransferError("数据中转需要有效的数据别名和远程目录。")
    _io_timeout(stop, deadline)
    destination = posixpath.join(directory, name)
    if item.get("resourceFile") is True:
        return _stream_resolved_dataset(item, sftp, destination, emit, stop, deadline)
    try:
        with tempfile.TemporaryFile() as local:
            _log(emit, f"工作台正在下载数据集 {name}。")
            try:
                size = _download_relay(item, local, emit, stop, deadline)
            except DatasetTransferError as error:
                if not _wait_to_retry(error, name, emit, stop, deadline):
                    raise
                local.seek(0)
                local.truncate()
                size = _download_relay(item, local, emit, stop, deadline)
            local.seek(0)
            _log(emit, f"已下载并校验数据集 {name}（{size:,} 字节），正在通过 SSH 上传。")
            _upload_dataset(sftp, local, size, destination, emit, stop, deadline)
    except (InterruptedError, _TransferDeadline):
        raise
    except OSError:
        raise DatasetTransferError("无法在工作台暂存数据文件，请检查本机磁盘空间和写权限。") from None
    _log(emit, f"数据集 {name} 已上传到实验服务器。")
    return destination
