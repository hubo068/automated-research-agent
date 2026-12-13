"""Stage a pinned model file through the workstation into the shared, locked SFTP cache."""
from contextlib import contextmanager
import os
import posixpath
import re
import stat
import shutil
import tempfile
from pathlib import Path
import time
from urllib.parse import urljoin, urlsplit

from asset_reuse import _missing, _ready
from dataset_transfer import (DatasetTransferError, _open_relay, _response_chunks, _retry_after_seconds,
                              validate_public_dataset_url)
import model_hub
from model_hub import ModelFailure
from resource_cache import _file_key, _exact_bytes, _regular_file
from runner import _log


def mirror_url(value):
    if not value:
        return ""
    url = validate_public_dataset_url(value)
    if url.path not in ("", "/") or url.port not in (None, 443) or url.hostname == "huggingface.co":
        raise ValueError("备用来源只能填写可信的公网 HTTPS 主机名。")
    return "https://" + url.netloc


def retry(error, attempt, emit, stop, deadline):
    if error.code not in {"HF_NETWORK", "HF_RATE_LIMITED"} or attempt >= 3:
        raise error
    delay = max(2 ** attempt, error.retry_after)
    if delay > 120 or time.monotonic() + delay >= deadline:
        raise error
    _log(emit, f"[MODEL] {error.code} · {delay} 秒后重试（第 {attempt + 1} 次）。", "warning")
    if stop.wait(delay):
        raise InterruptedError


def partial(sftp, folder, item):
    path = posixpath.join(folder, ".model-" + _file_key(item) + ".partial")
    try:
        info = sftp.lstat(path)
    except OSError as exc:
        if _missing(exc):
            return path, 0
        raise
    if (not stat.S_ISREG(info.st_mode) or sftp.normalize(path) != path
            or not 0 <= info.st_size <= item["size"]):
        raise ModelFailure("MODEL_PARTIAL_INVALID", "断点文件大小或路径异常，请检查共享资产缓存。")
    return path, info.st_size


def _range(status, header, offset, size):
    if status == 206:
        if not offset or header("Content-Range") != f"bytes {offset}-{size - 1}/{size}":
            raise ModelFailure("MODEL_RANGE_INVALID", "来源返回的续传范围与文件清单不匹配。")
    else:
        offset = 0
    length = header("Content-Length")
    if length and length != str(size - offset):
        raise ModelFailure("MODEL_CHECKSUM_FAILED")
    return offset


@contextmanager
def _stream(url, offset, size, stop, deadline, *, official=False):
    if not official:
        with _open_relay(url, stop, deadline, range_start=offset) as response:
            start = _range(response.status, response.getheader, offset, size)
            yield start, _response_chunks(response, stop, deadline)
        return

    # Keep partial *large* shards directly on the server, including when the
    # workstation proxy requires a hostname instead of a pinned IP address.
    from huggingface_hub import get_session
    from httpx import HTTPError
    headers = {"Accept-Encoding": "identity"}
    if offset:
        headers["Range"] = f"bytes={offset}-"
    if os.environ.get("RESEARCH_HF_TOKEN"):
        headers["Authorization"] = "Bearer " + os.environ["RESEARCH_HF_TOKEN"]
    try:
        for _ in range(6):
            if stop.is_set():
                raise InterruptedError
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                raise TimeoutError
            with get_session().stream("GET", url, headers=headers, timeout=min(25, remaining),
                                      follow_redirects=False) as response:
                status = response.status_code
                if status in (301, 302, 303, 307, 308) and response.headers.get("Location"):
                    url = urljoin(url, response.headers["Location"])
                    next_url = validate_public_dataset_url(url, redirect=True)
                    if next_url.port not in (None, 443) or not (next_url.hostname == "huggingface.co" or
                            next_url.hostname.endswith((".huggingface.co", ".hf.co"))):
                        raise ModelFailure("HF_NETWORK", "官方文件跳转到未核实的下载主机。")
                    headers.pop("Authorization", None)
                    continue
                if status not in (200, 206):
                    raise DatasetTransferError(f"HTTP {status}", retry_after_seconds=_retry_after_seconds(
                        response.headers.get("Retry-After")))
                start = _range(status, response.headers.get, offset, size)
                yield start, response.iter_raw(chunk_size=256 * 1024)
                return
    except HTTPError:
        raise ModelFailure("HF_NETWORK") from None
    raise ModelFailure("HF_NETWORK")


def stage_model_file(item, sftp, staging, emit, stop, deadline, *, repo, pin, verify_large, report, mirror=""):
    """A partial is never visible as a cache hit. Publish only after checking the bytes on the server."""
    folder = posixpath.dirname(staging)
    destination = posixpath.join(staging, item["name"])
    name, size = item["path"], item["size"]
    if (not re.fullmatch(r"[a-zA-Z0-9_][a-zA-Z0-9_.-]*", name)
            or not re.fullmatch(r"[a-zA-Z0-9_][a-zA-Z0-9_.-]*/[a-zA-Z0-9_][a-zA-Z0-9_.-]*", repo)
            or not re.fullmatch(r"[0-9a-f]{40}", pin)
            or item["source"] != f"{model_hub.ENDPOINT}/{repo}/resolve/{pin}/{name}"):
        raise ModelFailure("HF_MANIFEST_INVALID")
    alternate = mirror_url(mirror) if mirror and item.get("sha256") else ""
    sdk = model_hub.available()

    def log(message):
        _log(emit, f"[MODEL] {name} · {message}")

    def save(path, offset, chunks):
        _ready(sftp, stop, deadline)
        mode = "ab" if offset else "wbx"
        if not offset:
            try:
                old = sftp.lstat(path)
            except OSError as exc:
                if not _missing(exc):
                    raise
            else:
                if not stat.S_ISREG(old.st_mode) or sftp.normalize(path) != path:
                    raise ModelFailure("MODEL_CHECKSUM_FAILED")
                mode = "wb"
        with sftp.open(path, mode) as dest:
            if hasattr(dest, "set_pipelined"):
                dest.set_pipelined(True)
            for chunk in chunks:
                _ready(sftp, stop, deadline)
                if offset + len(chunk) > size:
                    raise ModelFailure("MODEL_CHECKSUM_FAILED")
                dest.write(chunk)
                offset += len(chunk)
                report("传至服务器", offset)
        if offset != size:
            raise ModelFailure("HF_NETWORK")

    def verify(path):
        match = _regular_file(sftp, path, item, stop, deadline)
        if not match or not _exact_bytes(sftp, *match, item, stop, deadline, verify_large):
            if match:
                sftp.remove(path)
            raise ModelFailure("MODEL_CHECKSUM_FAILED")
        _ready(sftp, stop, deadline)
        sftp.rename(path, destination)
        log("服务器文件校验通过。")
        return destination

    for attempt in range(4):
        path, offset = partial(sftp, folder, item)
        if offset:
            log(f"检测到断点 {offset:,} / {size:,} 字节。")
        try:
            if offset == size:
                return verify(path)
            if sdk and not offset and size <= 8 * 1024 * 1024 and not attempt:
                log("通过 Hugging Face 官方客户端获取固定版本。")
                with tempfile.TemporaryDirectory(prefix="research-hf-") as folder:
                    if shutil.disk_usage(folder).free >= size:
                        result = model_hub.call(repo, pin, stop, deadline, name=name, folder=folder)
                        local = Path(folder) / name
                        if not result.get("ok") or local.is_symlink() or not local.is_file() or local.stat().st_size != size:
                            raise ModelFailure("MODEL_CHECKSUM_FAILED")
                        with local.open("rb") as f:
                            save(path, offset, iter(lambda: f.read(256 * 1024), b""))
                        return verify(path)
                    log("工作台临时目录空间不足，改为流式中转。")
            log("从 Hugging Face 逐块中转。")
            with _stream(item["source"], offset, size, stop, deadline, official=sdk) as (start, chunks):
                if start != offset:
                    log("来源不支持续传，从文件起点重新获取。")
                save(path, start, chunks)
            return verify(path)
        except DatasetTransferError as exc:
            error = model_hub.transfer_failure(exc)
        except ModelFailure as exc:
            error = exc
        if error.code == "MODEL_CHECKSUM_FAILED" and not attempt:
            log("校验失败，重新获取当前文件。")
            continue
        if alternate and attempt >= 1 and error.code == "HF_NETWORK":
            log(f"官方来源网络异常，改用已配置的 {urlsplit(alternate).hostname}，仍按官方 SHA256 核验。")
            path, offset = partial(sftp, folder, item)
            try:
                url = alternate + urlsplit(item["source"]).path
                with _stream(url, offset, size, stop, deadline) as (start, chunks):
                    save(path, start, chunks)
                return verify(path)
            except DatasetTransferError as exc:
                error = model_hub.transfer_failure(exc)
        retry(error, attempt, emit, stop, deadline)
