"""Optional Windows current-user storage for ResearchDesk connection secrets."""

from contextlib import suppress
import ctypes
from ctypes import wintypes
from functools import lru_cache
import json
import os
from pathlib import Path
import re
from tempfile import NamedTemporaryFile


_MAGIC = b"ResearchDeskCredentials\x00\x01"
_ENTROPY = b"ResearchDesk:connection-credentials:v1"
_SECRET_FIELDS = ("apiKey", "remotePassword", "githubToken")
_MAX_DATA_BYTES = 640 * 1024
_MAX_CLEAR_BYTES = 512 * 1024
_MAX_SECRET_LENGTH = 4096
_MAX_SERVICE_KEYS = 16
_SERVICE_ID = re.compile(r"[0-9a-f]{32}")
CredentialValues = dict[str, str | dict[str, str]]
_UI_FORBIDDEN = 0x1
_BYTE_POINTER = ctypes.POINTER(ctypes.c_ubyte)


class CredentialStoreError(RuntimeError):
    """Credential operation failed. The message is safe to display or log."""


class _DataBlob(ctypes.Structure):
    _fields_ = [("cbData", wintypes.DWORD), ("pbData", _BYTE_POINTER)]


def _blob(data):
    buffer = (ctypes.c_ubyte * len(data)).from_buffer_copy(data)
    return _DataBlob(len(data), ctypes.cast(buffer, _BYTE_POINTER)), buffer


@lru_cache(maxsize=1)
def _dpapi():
    try:
        crypt32 = ctypes.WinDLL("crypt32.dll", use_last_error=True)
        kernel32 = ctypes.WinDLL("kernel32.dll", use_last_error=True)
        blob_pointer = ctypes.POINTER(_DataBlob)
        tail = [blob_pointer, ctypes.c_void_p, ctypes.c_void_p, wintypes.DWORD, blob_pointer]
        protect = crypt32.CryptProtectData
        protect.argtypes = [blob_pointer, wintypes.LPCWSTR, *tail]
        protect.restype = wintypes.BOOL
        unprotect = crypt32.CryptUnprotectData
        unprotect.argtypes = [blob_pointer, ctypes.POINTER(wintypes.LPWSTR), *tail]
        unprotect.restype = wintypes.BOOL
        free = kernel32.LocalFree
        free.argtypes = [ctypes.c_void_p]
        free.restype = ctypes.c_void_p
        return protect, unprotect, free
    except (OSError, AttributeError):
        raise CredentialStoreError("无法调用 Windows 当前用户的凭据保护。") from None


def _crypt(data, *, encrypt):
    protect, unprotect, free = _dpapi()
    callback = protect if encrypt else unprotect
    error = "无法加密连接凭据。" if encrypt else "无法用当前 Windows 用户读取已保存的连接凭据。"
    source, source_buffer = _blob(data)
    entropy, entropy_buffer = _blob(_ENTROPY)
    result = _DataBlob()
    try:
        if not callback(
            ctypes.byref(source), None, ctypes.byref(entropy), None, None, _UI_FORBIDDEN, ctypes.byref(result)
        ):
            raise CredentialStoreError(error)
        maximum = _MAX_DATA_BYTES - len(_MAGIC) if encrypt else _MAX_CLEAR_BYTES
        if not result.pbData or not 0 < result.cbData <= maximum:
            raise CredentialStoreError(error)
        return ctypes.string_at(result.pbData, result.cbData)
    finally:
        ctypes.memset(source_buffer, 0, len(data))
        ctypes.memset(entropy_buffer, 0, len(_ENTROPY))
        if result.pbData:
            if not encrypt and result.cbData:
                ctypes.memset(result.pbData, 0, result.cbData)
            free(ctypes.cast(result.pbData, ctypes.c_void_p))


def _fields(values):
    if not isinstance(values, dict):
        raise CredentialStoreError("连接凭据格式无效。")
    result = {}
    for field in _SECRET_FIELDS:
        if field in values:
            value = values[field]
            if not isinstance(value, str) or len(value) > _MAX_SECRET_LENGTH:
                raise CredentialStoreError("连接凭据格式或长度无效。")
            if value:
                result[field] = value
    if "aiServiceKeys" in values:
        keys = values["aiServiceKeys"]
        if not isinstance(keys, dict) or len(keys) > _MAX_SERVICE_KEYS:
            raise CredentialStoreError("AI 服务凭据的格式或数量无效。")
        if any(
            not isinstance(service_id, str) or not _SERVICE_ID.fullmatch(service_id)
            or not isinstance(value, str) or len(value) > _MAX_SECRET_LENGTH
            for service_id, value in keys.items()
        ):
            raise CredentialStoreError("AI 服务凭据的标识、格式或长度无效。")
        result["aiServiceKeys"] = dict(keys)
    return result


def _require_windows():
    if os.name != "nt":
        raise CredentialStoreError("记住连接凭据仅支持 Windows。")


class CredentialStore:
    """Protect credentials for the current Windows logon account."""

    def __init__(self, path):
        _require_windows()
        self.path = Path(path)

    @staticmethod
    def decode(protected: bytes) -> CredentialValues:
        _require_windows()
        if (
            not isinstance(protected, bytes) or not protected.startswith(_MAGIC)
            or not len(_MAGIC) < len(protected) <= _MAX_DATA_BYTES
        ):
            raise CredentialStoreError("本地加密凭据文件损坏或格式不受支持。")
        clear = _crypt(protected[len(_MAGIC):], encrypt=False)
        try:
            return _fields(json.loads(clear.decode("utf-8")))
        except (ValueError, RecursionError):
            raise CredentialStoreError("本地加密凭据文件格式无效。") from None

    @staticmethod
    def encode(values: CredentialValues) -> bytes:
        _require_windows()
        selected = _fields(values)
        try:
            clear = json.dumps(selected, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
        except (ValueError, RecursionError):
            raise CredentialStoreError("连接凭据格式无效。") from None
        if len(clear) > _MAX_CLEAR_BYTES:
            raise CredentialStoreError("连接凭据超出可保存大小。")
        return _MAGIC + _crypt(clear, encrypt=True)

    def load(self) -> CredentialValues:
        try:
            with self.path.open("rb") as source:
                protected = source.read(_MAX_DATA_BYTES + 1)
        except FileNotFoundError:
            return {}
        except OSError:
            raise CredentialStoreError("无法读取本地加密凭据文件。") from None
        return self.decode(protected)

    def save(self, values: CredentialValues) -> None:
        protected = self.encode(values)
        temporary = None
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            with NamedTemporaryFile(
                mode="wb", dir=self.path.parent, prefix=".research-credentials-", suffix=".tmp", delete=False
            ) as target:
                temporary = Path(target.name)
                target.write(protected)
                target.flush()
                os.fsync(target.fileno())
            os.replace(temporary, self.path)
            temporary = None
        except OSError:
            raise CredentialStoreError("无法保存本地加密凭据文件。") from None
        finally:
            if temporary is not None:
                with suppress(OSError):
                    temporary.unlink(missing_ok=True)
