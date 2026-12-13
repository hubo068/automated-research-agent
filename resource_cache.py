"""Reuse and stage the exact files in a resolved research resource."""

from collections import defaultdict
import hashlib
import json
import posixpath
import re
import stat
import threading
import time
from uuid import uuid4

from asset_reuse import (AssetReuseError, _cache_directory, _cache_paths, _missing, _ready, _root_scope,
                         _DOWNLOAD_LOCKS, _DOWNLOAD_LOCKS_GUARD, _SCAN_SECONDS, prepare_shared_asset_root)
from dataset_transfer import DatasetTransferError, validate_public_dataset_url
from remote_assets import is_within_remote_root, scan_remote_assets
from runner import _log


_RESOURCE_CACHE = '.research-resource-cache'
_FILE_CACHE = 'files'
_PROVIDERS = {'github', 'huggingface', 'https'}
_CODE_KINDS = {'baseline', 'code', 'scorer'}
_RESOURCE_FOLDERS = {'data': 'datasets', 'dataset': 'datasets', 'video': 'videos', 'model': 'models',
                     **dict.fromkeys(_CODE_KINDS, 'code')}
_SHA256 = re.compile(r'[a-fA-F0-9]{64}\Z')
_GIT_SHA = re.compile(r'[a-fA-F0-9]{40}\Z')
_HUB_REVISION = re.compile(r'(?:[a-fA-F0-9]{40}|[a-fA-F0-9]{64})\Z')
_REPOSITORY = re.compile(r'[A-Za-z0-9_][A-Za-z0-9_.-]{0,99}/[A-Za-z0-9_][A-Za-z0-9_.-]{0,99}\Z')
_INVALID_CHARS = re.compile(r'[\x00-\x1f\x7f\ud800-\udfff\\]')
_MAX_REMOTE_HASH = 8 * 1024 * 1024
_MAX_CODE_COPY = 2 * 1024 * 1024
_TOTAL_CODE_COPY = 32 * 1024 * 1024


def _relative(path):
    return (isinstance(path, str) and 0 < len(path) <= 480 and not _INVALID_CHARS.search(path)
            and all(part not in {'', '.', '..', '.git'} for part in path.split('/')))


def _validated_files(resource):
    if not isinstance(resource, dict) or not isinstance(resource.get('id'), str) or not isinstance(resource.get('kind'), str):
        raise AssetReuseError('资源清单格式不正确。')
    rows = resource.get('files')
    if (resource.get('provider') not in _PROVIDERS or not isinstance(rows, list) or not 1 <= len(rows) <= 500):
        raise AssetReuseError('资源清单需要包含 1 至 500 个已解析的文件及其来源。')
    prepared = []
    paths = set()
    for row in rows:
        if not isinstance(row, dict) or not _relative(row.get('path')) or row['path'] in paths:
            raise AssetReuseError('资源清单含有无效或重复的相对路径。')
        path, source = row['path'], row.get('source')
        try:
            validate_public_dataset_url(source)
        except ValueError:
            raise AssetReuseError('资源文件需要受支持的公开 HTTPS 下载地址。') from None
        item = {'path': path, 'source': source}
        size = row.get('size')
        if size is not None:
            if type(size) is not int or size < 0:
                raise AssetReuseError('资源清单含有无效的文件大小。')
            item['size'] = size
        for field, pattern in (('sha256', _SHA256), ('gitSha', _GIT_SHA)):
            value = row.get(field)
            if value is not None:
                if not isinstance(value, str) or not pattern.fullmatch(value):
                    raise AssetReuseError('资源清单含有无效的文件校验值。')
                item[field] = value.lower()
        paths.add(path)
        prepared.append(item)
    if any(parent in paths for path in paths for parent in _parent_paths(path)):
        raise AssetReuseError('资源清单将同一路径指定为文件和目录。')
    return prepared


def _parent_paths(path):
    parent = posixpath.dirname(path)
    while parent:
        yield parent
        parent = posixpath.dirname(parent)


def _key(value):
    return hashlib.sha256(value.encode('utf-8')).hexdigest()


def _file_key(item):
    if item.get('sha256') and item.get('gitSha'):
        return _key('sha256:' + item['sha256'] + ':git-sha1:' + item['gitSha'])
    if item.get('sha256'):
        return _key('sha256:' + item['sha256'])
    if item.get('gitSha'):
        return _key('git-sha1:' + item['gitSha'])
    return _key('source:' + item['source'])


def _regular_file(sftp, path, item, stop, deadline, *, root=None):
    _ready(sftp, stop, deadline)
    try:
        if root is None:
            attrs = sftp.lstat(path)
            if not stat.S_ISREG(attrs.st_mode or 0) or sftp.normalize(path) != path:
                return None
            canonical = path
        else:
            canonical = sftp.normalize(path)
            if not is_within_remote_root(root, canonical):
                return None
            attrs = sftp.lstat(canonical)
    except (InterruptedError, TimeoutError):
        raise
    except (OSError, EOFError, ValueError):
        return None
    size = attrs.st_size
    expected = item.get('size')
    if (stat.S_ISREG(attrs.st_mode or 0) and type(size) is int
            and (size == expected if expected is not None else size > 0)):
        return canonical, size
    return None


def _exact_bytes(sftp, canonical, size, item, stop, deadline, verify_large=None):
    sha, git = item.get('sha256'), item.get('gitSha')
    if not (sha or git):
        return False
    if size > _MAX_REMOTE_HASH:
        return bool(verify_large and verify_large(canonical, dict(item, size=size), stop, deadline))
    sha_digest = hashlib.sha256() if sha else None
    git_digest = hashlib.sha1(f'blob {size}\0'.encode('ascii')) if git else None
    until = min(deadline, time.monotonic() + 3)
    try:
        _ready(sftp, stop, until)
        with sftp.open(canonical, 'rb') as handle:
            remaining = size
            while remaining:
                _ready(sftp, stop, until)
                chunk = handle.read(min(remaining, 256 * 1024))
                if not chunk:
                    return False
                remaining -= len(chunk)
                if sha_digest:
                    sha_digest.update(chunk)
                if git_digest:
                    git_digest.update(chunk)
            if handle.read(1):
                return False
    except InterruptedError:
        raise
    except (OSError, EOFError):
        return False
    return (not sha_digest or sha_digest.hexdigest() == sha) and (not git_digest or git_digest.hexdigest() == git)


def _hub_roots(sftp, configured, stop, deadline):
    roots = list(configured)
    try:
        _ready(sftp, stop, deadline)
        roots.append(posixpath.join(sftp.normalize('.'), '.cache', 'huggingface', 'hub'))
    except (InterruptedError, TimeoutError):
        raise
    except (OSError, EOFError):
        pass
    canonical = []
    for root in dict.fromkeys(roots):
        status, path = _root_scope(sftp, root, stop, deadline)
        if status == 'available' and path not in canonical:
            canonical.append(path)
    return canonical


def _cached_hub_file(sftp, hub_roots, resource, item, stop, deadline, verify_large):
    repo, revision = resource.get('repoId'), resource.get('revision')
    if (resource['provider'] != 'huggingface' or not isinstance(repo, str) or not _REPOSITORY.fullmatch(repo)
            or '--' in repo or not isinstance(revision, str) or not _HUB_REVISION.fullmatch(revision)):
        return None
    repo_kind = resource.get('repoKind') or ('model' if resource['kind'] == 'model' else 'dataset')
    if repo_kind not in {'model', 'dataset'}:
        return None
    repo_type = repo_kind + 's'
    for root in hub_roots:
        namespace = posixpath.join(root, repo_type + '--' + repo.replace('/', '--'))
        snapshot = posixpath.join(namespace, 'snapshots', revision.lower())
        path = posixpath.join(snapshot, item['path'])
        match = _regular_file(sftp, path, item, stop, deadline, root=namespace)
        if match is None:
            continue
        canonical, size = match
        sha = item.get('sha256')
        git = item.get('gitSha')
        if ((sha or git) and canonical == posixpath.join(namespace, 'blobs', sha or git)
                and not (sha and git)):
            return canonical
        if (sha or git) and _exact_bytes(sftp, canonical, size, item, stop, deadline, verify_large):
            return canonical
        if not (sha or git) and item.get('size') is not None and (
                canonical == path or posixpath.dirname(canonical) == posixpath.join(namespace, 'blobs')):
            return canonical
    return None


def _asset_search(sftp, root, manifests, emit, stop, deadline):
    names = {posixpath.basename(item['path']) for _, items in manifests for item in items
             if item.get('sha256') or item.get('gitSha')}
    terms = [posixpath.basename(resource['repoId']) for resource, _ in manifests
             if isinstance(resource.get('repoId'), str) and _REPOSITORY.fullmatch(resource['repoId'])]
    indexed = None

    def candidates(name):
        nonlocal indexed
        if not root or name not in names:
            return ()
        if indexed is None:
            indexed = defaultdict(list)

            def observed(directory, files):
                for basename in names.intersection(files):
                    indexed[basename].append(posixpath.join(directory, basename))

            _log(emit, f'正在查找实验服务器资产目录中的同名资源文件（{root}）。')
            targets = [{'kind': 'file', 'terms': terms}] if terms else []
            result = scan_remote_assets(sftp, root, targets, abort=stop,
                                        deadline=min(deadline, time.monotonic() + _SCAN_SECONDS), evidence={},
                                        on_directory=observed, exact_names=names, validate_paths=False)
            if result['status'] != 'complete':
                _log(emit, result['message'], 'warning')
        return indexed.get(name, ())

    return candidates


def _cached_asset_file(sftp, asset_root, resource, item, stop, deadline, verify_large, candidates):
    if not asset_root or not (item.get('sha256') or item.get('gitSha')):
        return None
    repo = resource.get('repoId')
    basename = posixpath.basename(item['path'])
    relatives = [item['path'], basename]
    folder = _RESOURCE_FOLDERS.get(resource['kind'])
    if folder:
        relatives.append(posixpath.join(folder, item['path']))
    name = posixpath.basename(repo) if isinstance(repo, str) and _REPOSITORY.fullmatch(repo) else ''
    if name:
        relatives.extend(posixpath.join(prefix, item['path']) for prefix in (repo, name))
        if folder:
            relatives.extend(posixpath.join(folder, prefix, item['path']) for prefix in (repo, name))
    direct = dict.fromkeys(posixpath.join(asset_root, relative) for relative in relatives)
    checked = set()

    def verified(path):
        match = _regular_file(sftp, path, item, stop, deadline, root=asset_root)
        if match is None or match[0] in checked:
            return None
        checked.add(match[0])
        if _exact_bytes(sftp, *match, item, stop, deadline, verify_large):
            return match[0]
        return None

    for path in direct:
        if match := verified(path):
            return match
    expected_path = '/' + item['path']

    def rank(path):
        directories = posixpath.dirname(posixpath.relpath(path, asset_root)).casefold().split('/')
        return (not path.endswith(expected_path), bool(name and name.casefold() not in directories), len(path), path)

    for path in sorted(set(candidates(basename)).difference(direct), key=rank):
        if match := verified(path):
            return match
    return None


def _previous_file(sftp, previous, item, stop, deadline, verify_large):
    resources, datasets = previous
    key = _file_key(item)
    paths = [path for root in resources for path in (posixpath.join(root, key), posixpath.join(root, key + '.verified'))]
    paths.extend(path for cache in datasets for path in _cache_paths(cache, item['source']))
    for path in paths:
        match = _regular_file(sftp, path, item, stop, deadline)
        if match and (not (item.get('sha256') or item.get('gitSha'))
                      or _exact_bytes(sftp, *match, item, stop, deadline, verify_large)):
            return path
    return None


def _cache_layout(sftp, project_dir, asset_root, stop, deadline, emit):
    _ready(sftp, stop, deadline)
    project = sftp.lstat(project_dir)
    owner = getattr(project, 'st_uid', None)
    base = posixpath.dirname(project_dir)
    assets = None

    def resource_cache(directory, *, create=False):
        cache = _cache_directory(sftp, directory, stop, deadline, create=create, owner=owner,
                                 require_private=True, name=_RESOURCE_CACHE)
        files = (_cache_directory(sftp, cache, stop, deadline, create=create, owner=owner,
                                  require_private=True, name=_FILE_CACHE) if cache else None)
        return cache, files

    if asset_root is not None:
        assets = prepare_shared_asset_root(sftp, asset_root, stop, deadline, create=True)
        cache, files = resource_cache(assets, create=True)
    else:
        cache, files = None, None
        if owner is not None:
            try:
                cache, files = resource_cache(base, create=True)
            except AssetReuseError:
                _log(emit, '共享资源缓存不可用，使用本任务的专用缓存。', 'warning')
        if cache is None:
            cache, files = resource_cache(project_dir, create=True)

    old_resources, old_datasets = [], []
    for directory in dict.fromkeys(filter(None, (assets, base, project_dir))):
        if directory != posixpath.dirname(cache):
            try:
                _, old_files = resource_cache(directory)
                if old_files:
                    old_resources.append(old_files)
            except AssetReuseError:
                pass
        try:
            old_cache = _cache_directory(sftp, directory, stop, deadline, owner=owner, require_private=True)
            if old_cache:
                old_datasets.append(old_cache)
        except AssetReuseError:
            pass
    return assets, cache, files, (old_resources, old_datasets)


def _remove_staging(sftp, staging, file_paths, directory_paths):
    # Remove only paths created in our private staging directory.
    try:
        sftp.get_channel().settimeout(1)
        if sftp.normalize(staging) != staging:
            return
    except (OSError, EOFError):
        return
    for path in file_paths:
        try:
            sftp.remove(path)
        except (OSError, EOFError):
            pass
    for path in sorted(directory_paths, key=lambda value: (-value.count('/'), value)):
        try:
            sftp.rmdir(path)
        except (OSError, EOFError):
            pass


def _download_file(sftp, key_path, item, stage_file, emit, stop, deadline):
    directory = posixpath.dirname(key_path)
    staging = posixpath.join(directory, '.incoming-' + uuid4().hex)
    suffix = posixpath.splitext(item['path'])[1]
    name = 'resource' + (suffix if re.fullmatch(r'\.[A-Za-z0-9]{1,12}', suffix) else '')
    path = posixpath.join(staging, name)
    _ready(sftp, stop, deadline)
    sftp.mkdir(staging, mode=0o700)
    try:
        empty = item.get('size') == 0
        if empty:
            if ((item.get('sha256') and item['sha256'] != hashlib.sha256(b'').hexdigest())
                    or (item.get('gitSha') and item['gitSha'] != hashlib.sha1(b'blob 0\0').hexdigest())):
                raise AssetReuseError('空资源文件与清单中的校验值不一致。')
            with sftp.open(path, 'wbx'):
                pass
        else:
            published = stage_file(dict(item, name=name, resourceFile=True), sftp, staging, emit, stop, deadline)
            if published != path:
                raise AssetReuseError('资源文件暂存位置异常。')
        if _regular_file(sftp, path, item, stop, deadline) is None:
            raise AssetReuseError('下载后的资源文件缺失或大小不匹配。')
        try:
            sftp.rename(path, key_path)
        except (InterruptedError, TimeoutError):
            raise
        except (OSError, EOFError):
            if _regular_file(sftp, key_path, item, stop, deadline) is None:
                raise AssetReuseError('无法发布已校验的资源文件。') from None
            return True
        return empty
    finally:
        _remove_staging(sftp, staging, (path, posixpath.join(staging, '.' + name + '.partial')), (staging,))


def _resolve_file(sftp, files_root, legacy, hub, assets, resource, item, stage_file, emit, stop, deadline, scope,
                  verify_large, asset_candidates, *, inspect_only=False):
    primary = posixpath.join(files_root, _file_key(item))
    with _DOWNLOAD_LOCKS_GUARD:
        lock = _DOWNLOAD_LOCKS.setdefault((scope, primary), threading.Lock())
    while not lock.acquire(timeout=0.25):
        _ready(sftp, stop, deadline)
    try:
        free = None
        for path in (primary, primary + '.verified'):
            match = _regular_file(sftp, path, item, stop, deadline)
            if match is not None:
                if ((match[1] > _MAX_REMOTE_HASH and (not verify_large or resource.get('repoKind') != 'model'))
                        or not (item.get('sha256') or item.get('gitSha'))
                        or _exact_bytes(sftp, *match, item, stop, deadline, verify_large)):
                    return path, True
                continue
            try:
                sftp.lstat(path)
            except (InterruptedError, TimeoutError):
                raise
            except (OSError, EOFError) as error:
                if _missing(error) and free is None:
                    free = path
        path = (_cached_hub_file(sftp, hub, resource, item, stop, deadline, verify_large)
                or _previous_file(sftp, legacy, item, stop, deadline, verify_large)
                or _cached_asset_file(sftp, assets, resource, item, stop, deadline, verify_large, asset_candidates))
        if path:
            return path, True
        if free is None:
            raise AssetReuseError('资源缓存位置被无效文件占用。')
        if inspect_only:
            return None, False
        return free, _download_file(sftp, free, item, stage_file, emit, stop, deadline)
    finally:
        lock.release()


def _view_is_ready(sftp, root, tree, files, copies, stop, deadline):
    _ready(sftp, stop, deadline)
    try:
        for relative, names in tree.items():
            _ready(sftp, stop, deadline)
            directory = posixpath.join(root, relative) if relative else root
            if sftp.normalize(directory) != directory or not stat.S_ISDIR(sftp.lstat(directory).st_mode or 0):
                return False
            entries = set()
            for entry in sftp.listdir_iter(directory, read_aheads=1):
                entries.add(entry.filename)
                if entry.filename not in names:
                    return False
            if entries != names:
                return False
        for relative, target in files.items():
            _ready(sftp, stop, deadline)
            path = posixpath.join(root, relative)
            if relative in copies:
                item = copies[relative]
                match = _regular_file(sftp, path, item, stop, deadline)
                if match is None or not _exact_bytes(sftp, *match, item, stop, deadline):
                    return False
            elif not stat.S_ISLNK(sftp.lstat(path).st_mode or 0) or sftp.normalize(path) != target:
                return False
        return True
    except (InterruptedError, TimeoutError):
        raise
    except (OSError, EOFError):
        return False


def _copy_code_file(sftp, target, path, item, stop, deadline):
    _ready(sftp, stop, deadline)
    with sftp.open(target, 'rb') as source, sftp.open(path, 'wbx') as output:
        remaining = item['size']
        while remaining:
            _ready(sftp, stop, deadline)
            data = source.read(min(remaining, 256 * 1024))
            if not data:
                raise AssetReuseError('已验证的源代码文件大小发生变化。')
            output.write(data)
            remaining -= len(data)
        if source.read(1):
            raise AssetReuseError('已验证的源代码文件大小发生变化。')
    match = _regular_file(sftp, path, item, stop, deadline)
    if match is None or not _exact_bytes(sftp, *match, item, stop, deadline):
        raise AssetReuseError('资源目录的源代码文件校验失败。')


def _publish_view(sftp, cache, resource, targets, items, stop, deadline):
    tree = {'': set()}
    for relative in targets:
        tree.setdefault(posixpath.dirname(relative), set()).add(posixpath.basename(relative))
        for path in _parent_paths(relative):
            tree.setdefault(posixpath.dirname(path), set()).add(posixpath.basename(path))
    copies = {}
    remaining_copy = _TOTAL_CODE_COPY if resource['kind'] in _CODE_KINDS else 0
    for item in items if remaining_copy else ():
        size = item.get('size')
        if (size is not None and size <= min(_MAX_CODE_COPY, remaining_copy)
                and (item.get('sha256') or item.get('gitSha'))):
            copies[item['path']] = item
            remaining_copy -= size
    identity = json.dumps([resource['provider'], resource.get('repoId'), resource.get('revision'),
                           sorted(targets.items()), sorted(copies)],
                          ensure_ascii=False, separators=(',', ':'))
    primary = posixpath.join(cache, 'view-' + _key(identity))
    root = None
    for candidate in (primary, primary + '.verified'):
        if _view_is_ready(sftp, candidate, tree, targets, copies, stop, deadline):
            return candidate
        try:
            sftp.lstat(candidate)
        except (InterruptedError, TimeoutError):
            raise
        except (OSError, EOFError) as error:
            if _missing(error) and root is None:
                root = candidate
    if root is None:
        raise AssetReuseError('资源目录的缓存位置已被占用。')
    staging = posixpath.join(cache, '.view-' + uuid4().hex)
    _ready(sftp, stop, deadline)
    sftp.mkdir(staging, mode=0o700)
    directories = [staging]
    created_files = []
    try:
        for relative in sorted(filter(None, tree), key=lambda path: (path.count('/'), path)):
            _ready(sftp, stop, deadline)
            directory = posixpath.join(staging, relative)
            sftp.mkdir(directory, mode=0o700)
            directories.append(directory)
        for relative, target in targets.items():
            _ready(sftp, stop, deadline)
            path = posixpath.join(staging, relative)
            created_files.append(path)
            if relative in copies:
                _copy_code_file(sftp, target, path, copies[relative], stop, deadline)
            else:
                sftp.symlink(target, path)
                if sftp.normalize(path) != target:
                    raise AssetReuseError('资源目录的文件链接校验失败。')
        try:
            sftp.rename(staging, root)
        except (InterruptedError, TimeoutError):
            raise
        except (OSError, EOFError):
            if not _view_is_ready(sftp, root, tree, targets, copies, stop, deadline):
                raise AssetReuseError('无法安全发布资源目录。') from None
        return root
    finally:
        _remove_staging(sftp, staging, created_files, directories)


def stage_resolved_resources(sftp, resources, project_dir, *, stage_file, emit, stop, deadline, asset_root=None,
                             model_cache_roots=(), cache_scope=None, verify_large=None, file_progress=None,
                             preflight=None):
    """Stage resolved resources, reusing validated remote files before requesting downloads."""
    manifests = [(resource, _validated_files(resource)) for resource in resources]
    if not manifests:
        return []
    assets, cache, files_root, legacy = _cache_layout(sftp, project_dir, asset_root, stop, deadline, emit)
    _log(emit, f"本轮实验服务器的资源缓存目录为 {files_root}。")
    asset_candidates = _asset_search(sftp, assets, manifests, emit, stop, deadline)
    hub = _hub_roots(sftp, model_cache_roots, stop, deadline) if any(
        resource['provider'] == 'huggingface' for resource, _ in manifests) else ()
    result = []
    for resource, files in manifests:
        targets = {}
        reused_paths = set()
        if preflight:
            # Verify cache hits before budgeting space. A second task may finish a
            # miss during this pass, so resolve misses again under the file lock.
            for item in files:
                path, _ = _resolve_file(sftp, files_root, legacy, hub, assets, resource, item, stage_file,
                                        emit, stop, deadline, cache_scope, verify_large, asset_candidates,
                                        inspect_only=True)
                if path:
                    targets[item['path']] = path
                    reused_paths.add(item['path'])
            preflight(files_root, [item for item in files if item['path'] not in targets])
            if file_progress:
                file_progress(len(targets))
        for item in files:
            if item['path'] in targets:
                continue
            try:
                path, reused = _resolve_file(sftp, files_root, legacy, hub, assets, resource, item, stage_file,
                                             emit, stop, deadline, cache_scope, verify_large, asset_candidates)
            except (InterruptedError, TimeoutError):
                raise
            except DatasetTransferError as error:
                raise AssetReuseError(f"资源文件 {item['path']} 准备失败。{error}") from None
            except (OSError, EOFError):
                raise AssetReuseError(f"无法将资源文件 {item['path']} 保存到实验服务器。") from None
            targets[item['path']] = path
            if file_progress:
                file_progress(len(targets))
            if reused:
                reused_paths.add(item['path'])
            if resource.get('archive'):
                action = '复用服务器上的文件' if reused else '已保存到服务器'
                _log(emit, f"归档文件 {item['path']} {action}，路径为 {path}。")
        root = _publish_view(sftp, cache, resource, targets, files, stop, deadline)
        downloaded = len(files) - len(reused_paths)
        label = resource.get('label') or resource['id']
        prepared = "的归档文件已就绪" if resource.get('archive') else "已就绪"
        _log(emit, f"资源「{label}」{prepared}，复用 {len(reused_paths)} 个文件，下载 {downloaded} 个文件。")
        result.append({'id': resource['id'], 'kind': resource['kind'], 'path': root,
                       **{key: resource[key] for key in ('source', 'revision', 'archive') if resource.get(key)},
                       'files': [{'path': relative, 'serverPath': posixpath.join(root, relative),
                                  'reused': relative in reused_paths} for relative in targets],
                       'reusedFiles': len(reused_paths), 'downloadedFiles': downloaded})
    return result
