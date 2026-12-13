"""Materialize verified TAR and ZIP resources on the experiment server."""

from base64 import urlsafe_b64decode, urlsafe_b64encode
import bz2
from contextlib import contextmanager, ExitStack
import errno
import gzip
import hashlib
import io
import json
import lzma
import math
import os
from pathlib import Path
import shlex
import shutil
import signal
import stat
import sys
import tarfile
import tempfile
import time
import zipfile
import zlib


_BLOCK = 512
_CHUNK = 1024 * 1024
_MAX_ENTRIES = 250_000
_MAX_BYTES = 2 * 1024 ** 4
_MAX_HEADER_BYTES = 64 * 1024
_MAX_ZIP_DIRECTORY_BYTES = 64 * 1024 * 1024
_END = bytes(_BLOCK)
_COMPLETE = '.research-archive-complete.json'
_RESULT = 'RESEARCH_ARCHIVE_RESULT '


class ArchiveError(RuntimeError):
    """An archive failure safe to show in the experiment log."""


def _checkpoint(deadline):
    if deadline is not None and time.monotonic() >= deadline:
        raise TimeoutError('资源解包已达到时间上限。')


def _absolute(value):
    path = Path(value)
    if not path.is_absolute() or len(str(path)) > 4096 or '..' in path.parts:
        raise ArchiveError('归档源和解包目录需要规范的绝对路径。')
    return path


def _snapshot(info):
    if not stat.S_ISREG(info.st_mode) or info.st_size <= 0:
        raise ArchiveError('归档分卷须为非空的普通文件。')
    return [info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns]


class _Parts(io.RawIOBase):
    def __init__(self, parts, deadline):
        super().__init__()
        self.parts = iter(parts)
        self.deadline = deadline
        self.handle = None
        self.fact = None

    def readable(self):
        return True

    def readinto(self, output):
        _checkpoint(self.deadline)
        view = memoryview(output)
        written = 0
        while written < len(view):
            if self.handle is None:
                next_part = next(self.parts, None)
                if next_part is None:
                    break
                path, self.fact = next_part
                self.handle = path.open('rb', buffering=0)
                self._check_part()
            count = self.handle.readinto(view[written:])
            if count:
                written += count
            else:
                self._check_part()
                self.handle.close()
                self.handle = None
        return written

    def _check_part(self):
        if _snapshot(os.fstat(self.handle.fileno())) != self.fact:
            raise ArchiveError('归档分卷在解包期间发生了变化。')

    def close(self):
        if self.handle is not None:
            self.handle.close()
        super().close()


@contextmanager
def _archive_input(parts, deadline):
    with ExitStack() as stack:
        raw = stack.enter_context(io.BufferedReader(_Parts(parts, deadline)))
        signature = raw.peek(8)
        if signature.startswith(b'\x1f\x8b'):
            yield stack.enter_context(gzip.GzipFile(fileobj=raw, mode='rb'))
        elif signature.startswith(b'BZh'):
            yield stack.enter_context(bz2.BZ2File(raw, 'rb'))
        elif signature.startswith(b'\xfd7zXZ\0'):
            yield stack.enter_context(lzma.LZMAFile(raw, 'rb'))
        else:
            yield raw


def _padded_size(size):
    return (size + _BLOCK - 1) // _BLOCK * _BLOCK


def _exact_read(handle, count):
    data = handle.read(count)
    if len(data) != count:
        raise ArchiveError('归档数据不完整。')
    return data


def _extended_metadata(data):
    result = {}
    offset = 0
    while offset < len(data):
        space = data.find(b' ', offset)
        length = data[offset:space] if space != -1 else b''
        if not length.isdigit() or len(length) > 6:
            raise ArchiveError('TAR 扩展标头格式无效。')
        end = offset + int(length)
        if not space + 3 < end <= len(data) or data[end - 1] != 10:
            raise ArchiveError('TAR 扩展标头格式无效。')
        key, separator, value = data[space + 1:end - 1].partition(b'=')
        if not key or not separator or key.startswith(b'GNU.sparse') or key == b'SCHILY.realsize':
            raise ArchiveError('TAR 中含有不支持的扩展条目。')
        if key in {b'path', b'size'}:
            result[key] = value.decode('utf-8')
        offset = end
    return result


def _member_name(name, is_dir):
    start = 0
    while name.startswith('./', start):
        start += 2
    name = name[start:]
    if is_dir and name in {'', '.'}:
        return ()
    parts = name.rstrip('/').split('/') if is_dir else name.split('/')
    if (len(name) > 2048 or len(parts) > 64 or parts[0] == _COMPLETE
            or any(part in {'', '.', '..'} or len(part.encode('utf-8')) > 255 for part in parts)
            or any(ord(c) < 32 or ord(c) == 127 or c in '\\:' for c in name)):
        raise ArchiveError('归档成员路径无效或已越界。')
    return tuple(parts)


class _ArchiveOutput:
    def __init__(self, root, deadline, emit):
        self.root = root
        self.deadline = deadline
        self.emit = emit
        self.size = 0
        self.files = 0
        self.declared = set()
        self.next_progress = time.monotonic() + 15

    def add(self, name, is_dir, size, handle):
        parts = _member_name(name, is_dir)
        if parts in self.declared:
            raise ArchiveError('归档含有重复的成员路径。')
        self.declared.add(parts)
        path = self.root.joinpath(*parts)
        if is_dir:
            if size:
                raise ArchiveError('归档目录条目含有文件内容。')
            path.mkdir(parents=True, exist_ok=True, mode=0o700)
            return
        if not 0 <= size <= _MAX_BYTES - self.size:
            raise ArchiveError('归档解包结果超过大小上限。')
        if size > shutil.disk_usage(self.root).free:
            raise ArchiveError('实验服务器剩余磁盘空间不足以解包资源。')
        path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
        with path.open('xb') as output:
            remaining = size
            while remaining:
                _checkpoint(self.deadline)
                data = _exact_read(handle, min(remaining, _CHUNK))
                output.write(data)
                remaining -= len(data)
                self.size += len(data)
                if self.emit and time.monotonic() >= self.next_progress:
                    self.emit(f'实验服务器已解包 {self.files:,} 个文件，写入 {self.size:,} 字节。')
                    self.next_progress = time.monotonic() + 15
        self.files += 1

    def finish(self):
        if not self.files:
            raise ArchiveError('归档未提供普通文件。')
        if self.emit:
            self.emit(f'已解包 {self.files:,} 个文件（{self.size:,} 字节）。')


def _unpack(handle, output, deadline):
    metadata = {}
    trailing = 0
    for _ in range(_MAX_ENTRIES):
        _checkpoint(deadline)
        header = _exact_read(handle, _BLOCK)
        if header == _END:
            if metadata or _exact_read(handle, _BLOCK) != _END:
                raise ArchiveError('TAR 归档结尾无效。')
            for chunk in iter(lambda: handle.read(_CHUNK), b''):
                _checkpoint(deadline)
                trailing += len(chunk)
                if trailing > 16 * _CHUNK or any(chunk):
                    raise ArchiveError('TAR 归档尾部含有额外数据。')
            return
        member = tarfile.TarInfo.frombuf(header, 'utf-8', 'strict')
        if not 0 <= member.size <= _MAX_BYTES:
            raise ArchiveError('TAR 成员超过大小上限。')
        if member.type in {tarfile.GNUTYPE_LONGNAME, tarfile.XHDTYPE, tarfile.XGLTYPE}:
            if not 0 < member.size <= _MAX_HEADER_BYTES:
                raise ArchiveError('TAR 扩展标头超过大小上限。')
            data = _exact_read(handle, _padded_size(member.size))[:member.size]
            if member.type == tarfile.GNUTYPE_LONGNAME:
                metadata[b'path'] = data.split(b'\0', 1)[0].decode('utf-8')
            else:
                extended = _extended_metadata(data)
                if member.type == tarfile.XGLTYPE and extended:
                    raise ArchiveError('TAR 全局标头不能替换成员路径或大小。')
                metadata.update(extended)
            continue
        if member.type not in {tarfile.DIRTYPE, tarfile.REGTYPE, tarfile.AREGTYPE}:
            raise ArchiveError('归档只允许普通文件和目录。')
        name = metadata.get(b'path', member.name)
        override = metadata.get(b'size')
        metadata = {}
        if override is not None and (not override.isascii() or not override.isdecimal() or len(override) > 20):
            raise ArchiveError('TAR 扩展文件大小无效。')
        size = int(override) if override is not None else member.size
        output.add(name, member.type == tarfile.DIRTYPE, size, handle)
        _exact_read(handle, _padded_size(size) - size)
    raise ArchiveError('TAR 成员数量超过上限。')


def _unpack_zip(path, facts, output, deadline):
    with path.open('rb') as handle:
        if _snapshot(os.fstat(handle.fileno())) != facts:
            raise ArchiveError('ZIP 归档在解包前发生了变化。')
        # Read only the ZIP end record before ZipFile allocates the central-directory table.
        end = zipfile._EndRecData(handle)
        if (not end or end[zipfile._ECD_DISK_NUMBER] or end[zipfile._ECD_DISK_START]
                or not 0 <= end[zipfile._ECD_ENTRIES_TOTAL] <= _MAX_ENTRIES
                or not 0 <= end[zipfile._ECD_SIZE] <= _MAX_ZIP_DIRECTORY_BYTES):
            raise ArchiveError('ZIP 目录记录不完整或超过安全上限。')
        with zipfile.ZipFile(handle) as source:
            members = source.infolist()
            if len(members) != end[zipfile._ECD_ENTRIES_TOTAL]:
                raise ArchiveError('ZIP 目录记录的成员数量不一致。')
            for member in members:
                _checkpoint(deadline)
                directory = member.is_dir()
                entry_type = stat.S_IFMT(member.external_attr >> 16)
                if entry_type not in {0, stat.S_IFDIR if directory else stat.S_IFREG} or member.flag_bits & 1:
                    raise ArchiveError('ZIP 只允许普通文件和目录，且不支持加密。')
                with source.open(member) as contents:
                    output.add(member.orig_filename, directory, member.file_size, contents)
                    if contents.read(1):
                        raise ArchiveError('ZIP 成员数据超过记录的长度。')
        if _snapshot(os.fstat(handle.fileno())) != facts:
            raise ArchiveError('ZIP 归档在解包期间发生了变化。')


@contextmanager
def _archive_lock(destination, deadline):
    if os.name != 'posix':
        yield
        return
    import fcntl

    lock_name = '.archive-lock-' + hashlib.sha256(os.fsencode(destination.name)).hexdigest()
    descriptor = os.open(destination.parent / lock_name, os.O_CREAT | os.O_RDONLY | os.O_NOFOLLOW, 0o600)
    try:
        info = os.fstat(descriptor)
        if (not stat.S_ISREG(info.st_mode) or info.st_uid != os.geteuid() or info.st_mode & 0o077):
            raise ArchiveError('资源解包缓存锁无效。')
        while True:
            _checkpoint(deadline)
            try:
                fcntl.flock(descriptor, fcntl.LOCK_EX | fcntl.LOCK_NB)
                break
            except BlockingIOError:
                time.sleep(0.2)
        yield
    finally:
        os.close(descriptor)


def _archive_cache_hit(destination, identity):
    if not os.path.lexists(destination):
        return False
    marker = destination / _COMPLETE
    if not destination.is_symlink() and destination.is_dir() and not marker.is_symlink() and marker.is_file():
        try:
            with marker.open('rb') as file:
                if json.loads(file.read(_CHUNK)) == identity:
                    return True
        except (ValueError, RecursionError):
            pass
    raise ArchiveError('资源解包的缓存目录已被其他内容占用。')


def _expand_archive(archive_format, paths, destination, deadline, emit):
    if archive_format not in {'tar', 'zip'}:
        raise ArchiveError('平台只支持 TAR 和 ZIP 归档解包。')
    if not isinstance(paths, (list, tuple)) or not 1 <= len(paths) <= 500:
        raise ArchiveError('归档清单须包含 1 至 500 个按顺序排列的文件。')
    if archive_format == 'zip' and len(paths) != 1:
        raise ArchiveError('ZIP 资源需要一个完整的归档文件。')
    destination = _absolute(destination)
    if destination.parent.resolve(strict=True) != destination.parent or not destination.name:
        raise ArchiveError('资源解包缓存需要已存在的真实父目录。')
    parts = []
    for path in paths:
        _checkpoint(deadline)
        canonical = _absolute(path).resolve(strict=True)
        parts.append((canonical, _snapshot(canonical.stat())))
    manifest = json.dumps([[str(path), facts] for path, facts in parts], ensure_ascii=True, separators=(',', ':'))
    identity = {'version': 1, 'format': archive_format, 'sha256': hashlib.sha256(manifest.encode('ascii')).hexdigest()}
    with _archive_lock(destination, deadline):
        if _archive_cache_hit(destination, identity):
            return destination, True
        staging = Path(tempfile.mkdtemp(prefix='.archive-', dir=destination.parent))
        try:
            output = _ArchiveOutput(staging, deadline, emit)
            if archive_format == 'tar':
                with _archive_input(parts, deadline) as handle:
                    _unpack(handle, output, deadline)
            else:
                _unpack_zip(*parts[0], output, deadline)
            output.finish()
            with (staging / _COMPLETE).open('x', encoding='utf-8') as file:
                json.dump(identity, file, ensure_ascii=True, separators=(',', ':'))
            _checkpoint(deadline)
            if _archive_cache_hit(destination, identity):
                return destination, True
            staging.rename(destination)
            return destination, False
        finally:
            if staging.is_dir():
                shutil.rmtree(staging, ignore_errors=True)


def _checked_expand_archive(archive_format, paths, destination, deadline, emit):
    try:
        return _expand_archive(archive_format, paths, destination, deadline, emit)
    except OSError as error:
        if isinstance(error, TimeoutError):
            raise
        if error.errno in {errno.ENOSPC, getattr(errno, 'EDQUOT', None)}:
            raise ArchiveError('实验服务器的磁盘空间或文件配额不足，无法解包资源。') from None
        raise ArchiveError('无法读取归档文件或保存解包结果。') from None
    except (ValueError, EOFError, NotImplementedError, tarfile.TarError, zipfile.BadZipFile, lzma.LZMAError, zlib.error):
        raise ArchiveError('无法读取完整的归档。') from None


def expand_tar(paths, destination, *, deadline=None, emit=None):
    """Extract ordered TAR pieces atomically, returning the populated directory."""
    return _checked_expand_archive('tar', paths, destination, deadline, emit)[0]


def archive_command(interpreter, format, paths, destination, deadline):
    """Build the platform-owned SSH command for materializing a verified archive."""
    if format not in {'tar', 'zip'}:
        raise ArchiveError('平台只支持 TAR 和 ZIP 归档解包。')
    remaining = deadline - time.monotonic()
    _checkpoint(deadline)
    config = json.dumps({'format': format, 'files': paths, 'destination': destination, 'timeoutSeconds': remaining},
                        ensure_ascii=True, separators=(',', ':'))
    # Compress the repeated cache prefix so a long list of parts fits Linux's argument limit.
    encoded = urlsafe_b64encode(zlib.compress(config.encode('ascii'))).decode('ascii')
    if len(encoded) > 100_000:
        raise ArchiveError('资源分卷路径清单超过远程启动上限。')
    script = Path(__file__).read_text(encoding='utf-8')
    return 'exec ' + shlex.join([interpreter, '-I', '-B', '-u', '-X', 'utf8', '-c', script, encoded])


def _interrupt(signum, frame):
    raise TimeoutError('资源解包因达到时间上限或 SSH 会话结束而停止。')


def _main():
    try:
        config = json.loads(zlib.decompress(urlsafe_b64decode(sys.argv[1])))
        seconds = float(config['timeoutSeconds'])
        if not math.isfinite(seconds) or seconds <= 0:
            raise ArchiveError('资源解包需要有效的时间预算。')
        if hasattr(signal, 'setitimer'):
            for name in (signal.SIGALRM, signal.SIGHUP, signal.SIGTERM, signal.SIGINT):
                signal.signal(name, _interrupt)
            signal.setitimer(signal.ITIMER_REAL, seconds)
        deadline = time.monotonic() + seconds
        destination, reused = _checked_expand_archive(config['format'], config['files'], config['destination'],
                                                      deadline, lambda message: print(message, flush=True))
        print(_RESULT + json.dumps({'path': str(destination), 'reused': reused}, ensure_ascii=True), flush=True)
        return 0
    except TimeoutError as error:
        print(error, file=sys.stderr, flush=True)
        return 124
    except ArchiveError as error:
        print(error, file=sys.stderr, flush=True)
    except (IndexError, ValueError, KeyError, TypeError, zlib.error):
        print('无法读取完整的归档配置。', file=sys.stderr, flush=True)
    return 1


if __name__ == '__main__':
    sys.exit(_main())
