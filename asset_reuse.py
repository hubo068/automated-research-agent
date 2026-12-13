"""Resolve and cache experiment inputs on the SSH target."""

from collections import defaultdict
import errno
import hashlib
import posixpath
import re
import stat
import threading
import time
from urllib.parse import unquote, urlsplit
from uuid import uuid4
from weakref import WeakValueDictionary

from dataset_transfer import DatasetTransferError, can_relay_dataset, stage_dataset_relay, validate_downloaded_dataset
from remote_assets import find_huggingface_models, is_within_remote_root, scan_remote_assets
from runner import _log


_CACHE_DIR = '.research-dataset-cache'
_SCAN_SECONDS = 20
_IO_SECONDS = 8
_VERIFY_BYTES = 2 * 1024 * 1024
_CONTROL = re.compile(r'[\x00-\x1f\x7f]')
_DOWNLOAD_LOCKS = WeakValueDictionary()
_DOWNLOAD_LOCKS_GUARD = threading.Lock()


class AssetReuseError(RuntimeError):
    """An input preparation error safe for the experiment log."""


def _ready(sftp, stop, deadline):
    if stop.is_set():
        raise InterruptedError('已停止准备实验资产。')
    remaining = deadline - time.monotonic()
    if remaining <= 0:
        raise TimeoutError('准备实验资产已达到本轮时间上限。')
    sftp.get_channel().settimeout(min(_IO_SECONDS, remaining))


def _absolute(path):
    return (isinstance(path, str) and len(path) > 1 and path.startswith('/') and not path.startswith('//')
            and posixpath.normpath(path) == path and '\\' not in path and not _CONTROL.search(path))


def _missing(error):
    return isinstance(error, FileNotFoundError) or getattr(error, 'errno', None) == errno.ENOENT


def _trusted_names(item):
    names = {item['name']}
    url = urlsplit(item['source'])
    basename = unquote(posixpath.basename(url.path))
    # A download endpoint or numeric object ID is not a useful filename match.
    if (posixpath.splitext(basename)[1] and not basename.startswith('.') and '/' not in basename
            and '\\' not in basename and not _CONTROL.search(basename)):
        names.add(basename)
    return names


def _check_explicit(sftp, item, stop, deadline):
    _ready(sftp, stop, deadline)
    try:
        mode = sftp.stat(item['source']).st_mode or 0
    except (InterruptedError, TimeoutError):
        raise
    except (OSError, EOFError) as error:
        message = '服务器上的路径不存在。' if _missing(error) else '无法读取服务器上的路径。'
        raise AssetReuseError(f"数据集 {item['name']} {message}请核对已配置的绝对路径。") from None
    if not (stat.S_ISREG(mode) or stat.S_ISDIR(mode)):
        raise AssetReuseError(f"数据集 {item['name']} 的路径须指向普通文件或目录。")


def _root_scope(sftp, root, stop, deadline):
    root = root.rstrip('/') if isinstance(root, str) else ''
    if len(root) > 1600 or not _absolute(root):
        return 'unknown', ''
    _ready(sftp, stop, deadline)
    try:
        sftp.lstat(root)
    except InterruptedError:
        raise
    except (OSError, EOFError) as error:
        return ('absent', '') if _missing(error) else ('unknown', '')
    try:
        canonical = sftp.normalize(root)
        if _absolute(canonical) and stat.S_ISDIR(sftp.lstat(canonical).st_mode or 0):
            return 'available', canonical
    except InterruptedError:
        raise
    except (OSError, EOFError):
        pass
    return 'unknown', ''


def prepare_shared_asset_root(sftp, root, stop, deadline, *, create=False):
    """Return the canonical asset directory, creating only a missing leaf on writes."""
    status, canonical = _root_scope(sftp, root, stop, deadline)
    if status == 'available':
        return canonical
    if not create:
        return None
    if status != 'absent':
        raise AssetReuseError('无法使用配置的实验资产目录，请核对服务器路径和访问权限。')

    parent, name = posixpath.split(root.rstrip('/'))
    _ready(sftp, stop, deadline)
    try:
        parent = sftp.normalize(parent)
        if ((parent != '/' and not _absolute(parent)) or sftp.normalize(parent) != parent
                or not stat.S_ISDIR(sftp.lstat(parent).st_mode or 0)):
            raise AssetReuseError('实验资产目录的上级目录须为已存在的服务器目录。')
    except (InterruptedError, TimeoutError):
        raise
    except (OSError, EOFError, ValueError):
        raise AssetReuseError('实验资产目录的上级目录不可用，请检查路径和权限。') from None

    canonical = posixpath.join(parent, name)
    try:
        _ready(sftp, stop, deadline)
        try:
            sftp.mkdir(canonical, mode=0o700)
        except (InterruptedError, TimeoutError):
            raise
        except OSError:
            pass  # A concurrent task may already have created this directory.
        if stat.S_ISDIR(sftp.lstat(canonical).st_mode or 0) and sftp.normalize(root.rstrip('/')) == canonical:
            return canonical
    except (InterruptedError, TimeoutError):
        raise
    except (OSError, EOFError, ValueError):
        pass
    raise AssetReuseError('无法创建实验资产目录，请检查上级目录的写权限和磁盘空间。')


def _cache_directory(sftp, base_dir, stop, deadline, *, create=False, owner=None, name=_CACHE_DIR,
                     require_private=False):
    if not _absolute(base_dir) and base_dir != '/':
        raise AssetReuseError('任务目录无效，无法安全使用数据缓存。')
    directory = posixpath.join(base_dir, name)
    _ready(sftp, stop, deadline)
    try:
        attrs = sftp.lstat(directory)
    except (InterruptedError, TimeoutError):
        raise
    except (OSError, EOFError) as error:
        if not _missing(error):
            raise AssetReuseError('无法检查任务数据缓存目录，请核对权限。') from None
        if not create:
            return None
        try:
            if sftp.normalize(base_dir) != base_dir or not stat.S_ISDIR(sftp.lstat(base_dir).st_mode or 0):
                raise AssetReuseError('任务目录的位置已变化，无法安全创建数据缓存。')
            try:
                sftp.mkdir(directory, mode=0o700)
            except (InterruptedError, TimeoutError):
                raise
            except OSError:
                pass  # Another attempt may have created the directory.
            attrs = sftp.lstat(directory)
        except (InterruptedError, TimeoutError):
            raise
        except (OSError, EOFError):
            raise AssetReuseError('无法创建任务数据缓存目录，请核对权限和磁盘空间。') from None
    try:
        mode = attrs.st_mode or 0
        if (stat.S_ISDIR(mode) and sftp.normalize(directory) == directory
                and (owner is None or getattr(attrs, 'st_uid', None) == owner)
                and (not (require_private or owner is not None) or not mode & 0o077)):
            return directory
    except (InterruptedError, TimeoutError):
        raise
    except (OSError, EOFError):
        pass
    raise AssetReuseError('任务数据缓存目录的位置已变化，无法安全使用缓存。')


def _cache_paths(directory, source):
    if directory is None:
        return ()
    path = posixpath.join(directory, hashlib.sha256(source.encode('utf-8')).hexdigest())
    return path, path + '.verified'


def _verify_file(sftp, path, size, item, stop, deadline):
    _ready(sftp, stop, deadline)
    with sftp.open(path, 'rb') as remote:
        validate_downloaded_dataset(remote, name=item['name'], source=item['source'], expected_size=size,
                                    parse_json=size <= _VERIFY_BYTES)


def _cache_hit(sftp, path, item, stop, deadline, *, verify=True):
    _ready(sftp, stop, deadline)
    try:
        attrs = sftp.lstat(path)
        if stat.S_ISREG(attrs.st_mode or 0) and (attrs.st_size or 0) > 0 and sftp.normalize(path) == path:
            if verify:
                _verify_file(sftp, path, attrs.st_size, item, stop, deadline)
            return path
    except (InterruptedError, TimeoutError):
        raise
    except (OSError, EOFError) as error:
        if _missing(error):
            return None
        raise AssetReuseError('无法读取任务数据缓存，请核对服务器权限。') from None
    except ValueError:
        pass
    raise AssetReuseError('任务数据缓存含有无效条目，请检查对应的服务器文件。')


def _publish_download(sftp, destination, item, emit, stop, deadline, stage_dataset):
    directory = posixpath.dirname(destination)
    staging = posixpath.join(directory, '.incoming-' + uuid4().hex)
    expected = posixpath.join(staging, item['name'])
    created = False
    try:
        _ready(sftp, stop, deadline)
        sftp.mkdir(staging, mode=0o700)
        created = True
        published = stage_dataset(item, sftp, staging, emit, stop, deadline)
        _ready(sftp, stop, deadline)
        if published != expected or sftp.normalize(expected) != expected:
            raise AssetReuseError('数据文件暂存位置异常，无法安全存入缓存。')
        attrs = sftp.lstat(expected)
        if not stat.S_ISREG(attrs.st_mode or 0) or not (attrs.st_size or 0) > 0:
            raise AssetReuseError('数据文件暂存时为空或不可用。')
        try:
            sftp.rename(expected, destination)
        except (InterruptedError, TimeoutError):
            raise
        except (OSError, EOFError):
            concurrent = _cache_hit(sftp, destination, item, stop, deadline)
            if concurrent is None:
                raise AssetReuseError('无法提交任务数据缓存，请核对服务器权限和磁盘空间。') from None
            return concurrent
        saved = _cache_hit(sftp, destination, item, stop, deadline, verify=False)
        if saved is None:
            raise AssetReuseError('任务数据缓存提交后无法读取。')
        return saved
    except DatasetTransferError as error:
        raise AssetReuseError(f"数据集 {item['name']} 准备失败。{error}") from None
    except (InterruptedError, TimeoutError):
        raise
    except (OSError, EOFError):
        raise AssetReuseError('无法写入任务数据缓存，请核对服务器权限和磁盘空间。') from None
    finally:
        if created:
            try:
                sftp.get_channel().settimeout(1)
                for path in (expected, posixpath.join(staging, '.' + item['name'] + '.partial')):
                    try:
                        sftp.remove(path)
                    except (OSError, EOFError):
                        pass
                sftp.rmdir(staging)
            except (OSError, EOFError):
                pass


def _stage_into_cache(sftp, path, item, emit, stop, deadline, stage_dataset, cache_scope):
    key = (cache_scope, path)
    with _DOWNLOAD_LOCKS_GUARD:
        lock = _DOWNLOAD_LOCKS.setdefault(key, threading.Lock())
    announced = False
    while not lock.acquire(timeout=0.3):
        _ready(sftp, stop, deadline)
        if not announced:
            _log(emit, f"正在等待其他运行准备数据集 {item['name']}。")
            announced = True
    try:
        existing = _cache_hit(sftp, path, item, stop, deadline)
        if existing is not None:
            _log(emit, f"数据集 {item['name']} 复用实验服务器已完成的下载缓存。")
            return existing
        _log(emit, f"未找到可复用的数据集 {item['name']}，平台开始下载。")
        return _publish_download(sftp, path, item, emit, stop, deadline, stage_dataset)
    finally:
        lock.release()


def _exact_asset(sftp, root, path, item, stop, deadline):
    _ready(sftp, stop, deadline)
    try:
        canonical = sftp.normalize(path)
        if is_within_remote_root(root, canonical):
            attrs = sftp.lstat(canonical)
            if stat.S_ISREG(attrs.st_mode or 0) and (attrs.st_size or 0) > 0:
                _verify_file(sftp, canonical, attrs.st_size, item, stop, deadline)
                return canonical
    except (InterruptedError, TimeoutError):
        raise
    except (OSError, EOFError, ValueError):
        pass
    return None


def prepare_experiment_inputs(sftp, root, datasets, project_dir, model_targets, *, emit, stop, deadline,
                              stage_dataset=None, cache_scope=None, model_cache_roots=()):
    """Reuse existing data and keep new downloads in the shared asset directory."""
    prepared = [dict(item) for item in datasets]
    pending = []
    owner = None
    remote_sources = []
    unusable_paths = set()
    for item in prepared:
        if item['source'].startswith('/'):
            _check_explicit(sftp, item, stop, deadline)
            _log(emit, f"数据集 {item['name']} 使用已配置的服务器路径。")
        elif stage_dataset is not None or can_relay_dataset(item['source']):
            remote_sources.append(item)
    status, canonical = _root_scope(sftp, root, stop, deadline) if remote_sources or model_targets else ('unneeded', '')
    if remote_sources:
        name_sources = defaultdict(set)
        for item in remote_sources:
            for name in _trusted_names(item):
                name_sources[name].add(item['source'])
        _ready(sftp, stop, deadline)
        owner = getattr(sftp.lstat(project_dir), 'st_uid', None)
        caches = []
        for directory in dict.fromkeys(filter(None, (canonical, posixpath.dirname(project_dir), project_dir))):
            try:
                cache = _cache_directory(sftp, directory, stop, deadline, owner=owner, require_private=True)
            except AssetReuseError as error:
                _log(emit, f'暂时无法读取数据缓存。{error}', 'warning')
                continue
            if cache is not None:
                caches.append(cache)
        for item in remote_sources:
            cached = None
            for path in (path for cache in caches for path in _cache_paths(cache, item['source'])):
                try:
                    cached = _cache_hit(sftp, path, item, stop, deadline)
                except AssetReuseError as error:
                    _log(emit, f"未能使用数据集 {item['name']} 的既有缓存。{error}", 'warning')
                    unusable_paths.add(path)
                if cached is not None:
                    break
            if cached is None:
                names = {name for name in _trusted_names(item) if len(name_sources[name]) == 1}
                pending.append((item, names))
            else:
                item['source'] = cached
                _log(emit, f"数据集 {item['name']} 复用实验服务器已完成的下载缓存。")
    if not pending and not model_targets:
        return prepared, []

    repos = [repo for target in model_targets for repo in target.get('repoIds', ())]
    model_candidates = find_huggingface_models(sftp, repos, model_cache_roots, abort=stop,
                                               deadline=min(deadline, time.monotonic() + 5)) if repos else []
    aliases = sorted({name for _, names in pending for name in names})
    if not (aliases or model_targets):
        status = 'unneeded'
    matches = [{name: [] for name in names} for _, names in pending]
    if status == 'available':
        _log(emit, f'正在检查实验服务器资产目录 {canonical}。')

        def observed(directory, files):
            names = set(files)
            for group in matches:
                for name in group.keys() & names:
                    if len(group[name]) < 2:
                        group[name].append(posixpath.join(directory, name))

        evidence = {}
        targets = list(model_targets)
        if aliases:
            terms = [posixpath.splitext(name)[0] for name in aliases[:6]]
            targets.append({'kind': 'dataset', 'terms': terms, 'extension': '', 'aliases': aliases})

        result = scan_remote_assets(sftp, canonical, targets, abort=stop,
                                    deadline=min(deadline, time.monotonic() + _SCAN_SECONDS), evidence=evidence,
                                    on_directory=observed, exact_names=aliases, validate_paths=False)
        status = result['status']
        model_candidates.extend(candidate for candidate in result['candidates'] if candidate['kind'] == 'model')
        if status != 'complete':
            _log(emit, '资产目录尚未完整检查。' + result['message'], 'warning')
    elif status == 'absent':
        _log(emit, '已确认配置的资产目录不存在。')
    elif status != 'unneeded':
        _log(emit, '未能读取资产目录，平台继续检查已配置的数据来源。', 'warning')

    matched_assets = []
    path_sources = defaultdict(set)
    for (item, _), group in zip(pending, matches):
        observed_paths = {path for paths_for_name in group.values() for path in paths_for_name}
        paths = {resolved for path in sorted(observed_paths)
                 if (resolved := _exact_asset(sftp, canonical, path, item, stop, deadline)) is not None}
        matched_assets.append((item, observed_paths, paths))
        for path in paths:
            path_sources[path].add(item['source'])

    downloads = []
    for item, observed_paths, verified_paths in matched_assets:
        paths = {path for path in verified_paths if len(path_sources[path]) == 1}
        name = item['name']
        if len(paths) > 1:
            raise AssetReuseError(f'数据集 {name} 有多个同名匹配，请明确填写要使用的服务器绝对路径。')
        if paths:
            item['source'] = next(iter(paths))
            if status == 'partial':
                _log(emit, f'数据集 {name} 复用已核实的同名文件。资产目录仍有未检查的部分。', 'warning')
            else:
                _log(emit, f'数据集 {name} 复用服务器资产目录中的同名文件。')
        else:
            if verified_paths:
                _log(emit, f'数据集 {name} 的同名文件也匹配其他数据来源，平台按配置的地址获取。', 'warning')
            elif observed_paths:
                _log(emit, f'服务器上发现数据集 {name} 的同名文件，未通过文件校验。', 'warning')
            downloads.append(item)

    if downloads:
        asset_directory = prepare_shared_asset_root(sftp, root, stop, deadline, create=True)
        try:
            shared_cache = _cache_directory(sftp, asset_directory, stop, deadline, create=True, owner=owner,
                                            require_private=True)
        except AssetReuseError as error:
            raise AssetReuseError(f'无法在实验资产目录保存新数据集。{error}') from None
        for item in downloads:
            source = item['source']
            cache_path = next((path for path in _cache_paths(shared_cache, source) if path not in unusable_paths), None)
            if cache_path is None:
                raise AssetReuseError(f"数据集 {item['name']} 的缓存位置均不可用，请检查实验资产目录。")
            item['source'] = _stage_into_cache(sftp, cache_path, item, emit, stop, deadline,
                                               stage_dataset or stage_dataset_relay, cache_scope)
    return prepared, model_candidates
