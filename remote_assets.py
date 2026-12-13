"""Read-only SFTP directory discovery for research data and checkpoints."""

import heapq
import posixpath
import re
import stat
import time
import unicodedata
from itertools import zip_longest


_MAX_DEPTH = 8
_MAX_ENTRIES = 4000
_MAX_DIRECTORIES = 160
_MAX_MATCHES = 12
_MAX_INVENTORY = 16
_MAX_MARKER_LINKS = 96
_DATA_EXTENSIONS = {'.json', '.jsonl', '.parquet', '.arrow', '.csv', '.tsv', '.zip', '.tar', '.gz'}
_MODEL_METADATA = {'config.json', 'generation_config.json', 'tokenizer.json', 'tokenizer_config.json',
                   'preprocessor_config.json', 'processor_config.json', 'adapter_config.json',
                   'special_tokens_map.json', 'added_tokens.json', 'model_index.json', 'vocab.json'}
_HUB_COMPONENT_FILES = _MODEL_METADATA | {'vocab.txt', 'merges.txt', 'spiece.model', 'tokenizer.model',
                                         'sentencepiece.bpe.model', 'tekken.json', 'qwen.tiktoken'}
_LABEL_HINTS = ('annotation', 'groundtruth', 'question', 'metadata', 'label', 'benchmark')
_SPLIT_LABELS = {'train', 'val', 'validation', 'test', 'dev', 'datasetinfo'}
_DATA_TREES = {'annotations', 'annotation', 'data', 'dataset', 'datasets', 'labels', 'videos', 'images', 'frames'}
_ASSET_TREES = _DATA_TREES | {'benchmarks', 'models', 'checkpoints', 'weights', 'snapshots'}
_LARGE_TREES = {'videos', 'images', 'frames', 'blobs', 'refs'}
_CONTROL = re.compile(r'[\x00-\x1f\x7f]')
_WEIGHT_SHARD = re.compile(r'(.+)-(\d+)-of-(\d+)(\.[^.]+)\Z')
_HUB_REVISION = re.compile(rb'[a-fA-F0-9]{7,64}\Z')


def _normalized(name):
    return ''.join(char for char in unicodedata.normalize('NFKC', name).casefold() if char.isalnum())


def _target(raw):
    terms = tuple(dict.fromkeys(filter(None, map(_normalized, raw['terms']))))
    return {**raw, 'terms': terms, 'extension': raw.get('extension', '').casefold(),
            'aliases': {_normalized(name) for name in raw.get('aliases', ())}}


def _hits(name, ancestors, terms):
    direct = sum(term in name for term in terms)
    inherited = sum(term not in name and any(term in parent for parent in ancestors) for term in terms)
    return direct, inherited


def _is_weight(name):
    return name.endswith(('.safetensors', '.gguf', '.pt', '.pth', '.ckpt')) or (
        name.startswith('pytorch_model') and name.endswith('.bin'))


def _is_model_marker(name):
    return name in {'config.json', 'adapter_config.json'} or _is_weight(name) or name.endswith(
        ('.safetensors.index.json', 'pytorch_model.bin.index.json'))


def _complete_weights(markers):
    weights = []
    shards = {}
    for name, actual in markers.items():
        if not _is_weight(name):
            continue
        shard = _WEIGHT_SHARD.fullmatch(name)
        if shard is None:
            weights.append(actual)
            continue
        prefix, number, count, suffix = shard.groups()
        shards.setdefault((prefix, count, suffix), {})[int(number)] = actual
    for (prefix, count, suffix), parts in shards.items():
        if (prefix + suffix + '.index.json' in markers and len(parts) == int(count)
                and min(parts) == 1 and max(parts) == len(parts)):
            weights.extend(parts.values())
    return sorted(weights, key=lambda name: (name.casefold().startswith('adapter_'), name.casefold(), name))


def _is_label(name):
    stem, suffix = posixpath.splitext(name)
    normalized = _normalized(stem)
    return suffix in _DATA_EXTENSIONS and (normalized in _SPLIT_LABELS or any(hint in normalized for hint in _LABEL_HINTS))


def is_within_remote_root(root, canonical):
    return (canonical.startswith('/') and not canonical.startswith('//') and not _CONTROL.search(canonical)
            and posixpath.normpath(canonical) == canonical and posixpath.commonpath((root, canonical)) == root)


def _hub_snapshot(sftp, namespace, ready):
    ready()
    ref = sftp.normalize(posixpath.join(namespace, 'refs', 'main'))
    if not is_within_remote_root(namespace, ref):
        return None
    attrs = sftp.lstat(ref)
    if not stat.S_ISREG(attrs.st_mode or 0) or not 0 < (attrs.st_size or 0) <= 128:
        return None
    with sftp.open(ref, 'rb') as handle:
        revision = handle.read(128).strip()
    if not _HUB_REVISION.fullmatch(revision):
        return None
    snapshot = posixpath.join(namespace, 'snapshots', revision.decode('ascii'))
    if sftp.normalize(snapshot) != snapshot:
        return None
    markers = {}
    for index, entry in enumerate(sftp.listdir_iter(snapshot, read_aheads=1)):
        ready()
        if index >= _MAX_ENTRIES:
            return None
        name = entry.filename
        if (not name or '/' in name or '\\' in name or _CONTROL.search(name)
                or not (_is_model_marker(name.casefold()) or name.casefold() in _HUB_COMPONENT_FILES)):
            continue
        attrs = entry
        if stat.S_ISLNK(entry.st_mode or 0):
            canonical = sftp.normalize(posixpath.join(snapshot, name))
            if not is_within_remote_root(namespace, canonical):
                continue
            try:
                attrs = sftp.lstat(canonical)
            except OSError:
                continue
        if stat.S_ISREG(attrs.st_mode or 0) and getattr(attrs, 'st_size', None) != 0:
            markers[name.casefold()] = name
    config = markers.get('config.json')
    weights = _complete_weights(markers)
    if config and weights:
        return {'path': snapshot, 'kind': 'model', 'signals': [config, *weights[:2]],
                'nameMatched': True, 'cachedRevision': 'main', 'cachedFiles': sorted(markers)}
    return None


def find_huggingface_models(sftp, repos, cache_roots, *, abort, deadline):
    """Read the local main revision of known Hub model IDs without walking unrelated files."""
    channel = sftp.get_channel()

    def ready():
        if abort.is_set():
            raise InterruptedError()
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            raise TimeoutError()
        channel.settimeout(min(2, remaining))

    roots = list(cache_roots)
    try:
        ready()
        roots.append(posixpath.join(sftp.normalize('.'), '.cache', 'huggingface', 'hub'))
    except InterruptedError:
        raise
    except (OSError, EOFError):
        pass
    candidates = []
    for root in dict.fromkeys(roots):
        if not isinstance(root, str) or not root.startswith('/') or root.startswith('//') or _CONTROL.search(root):
            continue
        try:
            ready()
            root = sftp.normalize(root)
            if not is_within_remote_root(root, root) or not stat.S_ISDIR(sftp.lstat(root).st_mode or 0):
                continue
        except InterruptedError:
            raise
        except (OSError, EOFError, ValueError):
            continue
        for repo in repos:
            namespace = posixpath.join(root, 'models--' + repo.replace('/', '--'))
            try:
                snapshot = _hub_snapshot(sftp, namespace, ready)
            except InterruptedError:
                raise
            except (OSError, EOFError, ValueError):
                continue
            if snapshot is not None:
                candidates.append(snapshot)
    return candidates


def _priority(path, depth, root, targets):
    relative = posixpath.relpath(path, root).split('/')
    name = _normalized(relative[-1])
    ancestors = tuple(map(_normalized, relative[:-1]))
    score = 0
    for target in targets:
        direct, inherited = _hits(name, ancestors, target['terms'])
        score = max(score, min(16, direct * 7 + inherited * 3))
    return depth * 4 - score - (4 if name in _ASSET_TREES else 0) + (9 if name in _LARGE_TREES else 0)


def _add_candidate(bucket, *, score, path, kind, signals, named, eligible=False):
    candidate = {'path': path, 'kind': kind, 'signals': signals[:4], 'nameMatched': named}
    ordering = (-score, len(path), path.casefold(), path)
    previous = bucket.get(path)
    if previous is None or ordering < previous[0]:
        bucket[path] = (ordering, candidate, eligible)
    if len(bucket) > _MAX_MATCHES:
        del bucket[max(bucket, key=lambda key: bucket[key][0])]


def _inspect_target(bucket, target, root, directory, directories, files, linked_markers):
    relative = posixpath.relpath(directory, root)
    components = tuple(map(_normalized, relative.split('/'))) if directory != root else ()
    dir_name = components[-1] if components else _normalized(posixpath.basename(root))
    dir_hits, parent_hits = _hits(dir_name, components[:-1], target['terms'])
    kind = target['kind']
    if kind == 'model':
        markers = {name.casefold(): name for name in files + linked_markers if _is_model_marker(name.casefold())}
        config = markers.get('config.json') or markers.get('adapter_config.json')
        weights = _complete_weights(markers)
        indexes = [actual for name, actual in sorted(markers.items()) if name.endswith('.index.json')]
        if (config and (weights or indexes)) or dir_hits:
            signals = ([config] if config else []) + weights[:2] + indexes[:1]
            score = 14 * dir_hits + 8 * parent_hits + (45 if config and weights else 25 if config and indexes else 0)
            _add_candidate(bucket, score=score, path=directory, kind=kind,
                           signals=signals or [posixpath.basename(directory)], named=bool(dir_hits or parent_hits))
        for name in files:
            folded = name.casefold()
            if _is_weight(folded):
                direct, inherited = _hits(_normalized(name), components, target['terms'])
                if not direct and not folded.endswith('.gguf'):
                    continue
                _add_candidate(bucket, score=28 + 16 * direct + 8 * inherited,
                               path=posixpath.join(directory, name), kind=kind,
                               signals=[name], named=bool(direct or inherited))
        return

    labels = [name for name in files if _is_label(name.casefold())]
    label_names = set(labels)
    data_subdirs = [name for name in directories if _normalized(name) in _DATA_TREES]
    model_directory = any(_is_weight(name.casefold()) for name in files + linked_markers)
    if kind == 'dataset' and not model_directory and (dir_hits or (labels and data_subdirs)):
        _add_candidate(bucket, score=17 * dir_hits + 6 * parent_hits + 7 * bool(labels),
                       path=directory, kind=kind, signals=(labels[:2] + data_subdirs[:2]) or [posixpath.basename(directory)],
                       named=bool(dir_hits or parent_hits))

    for name in files:
        folded = name.casefold()
        suffix = posixpath.splitext(folded)[1]
        direct, inherited = _hits(_normalized(name), components, target['terms'])
        preferred_suffix = not target['extension'] or folded.endswith(target['extension'])
        alias = _normalized(name) in target['aliases']
        technical = folded in _MODEL_METADATA or _is_model_marker(folded) or folded.endswith('.safetensors.index.json')
        if kind == 'file':
            if not preferred_suffix or not direct:
                continue
            eligible = direct == len(target['terms']) and not technical
        else:
            label = name in label_names
            if technical or suffix not in _DATA_EXTENSIONS or not (alias or direct or inherited or label):
                continue
            eligible = alias or (preferred_suffix and (bool(direct) or bool(inherited and label)))
        score = 100 * alias + 22 * direct + 12 * inherited + 8 * preferred_suffix + 6 * (name in label_names)
        _add_candidate(bucket, score=score, path=posixpath.join(directory, name), kind=kind, signals=[name],
                       named=bool(alias or direct or inherited), eligible=eligible)


def _ranked(buckets, *, eligible=False):
    ordered = [sorted((row for row in bucket.values() if row[2] or not eligible), key=lambda row: row[0])
               for bucket in buckets]
    seen = set()
    for rows in zip_longest(*ordered):
        for row in rows:
            if row is None:
                continue
            candidate = row[1]
            key = (candidate['kind'], candidate['path']) if not eligible else candidate['path']
            if key in seen:
                continue
            seen.add(key)
            yield candidate
            if len(seen) >= _MAX_MATCHES:
                return


def scan_remote_assets(sftp, root, targets, *, abort, deadline, evidence, on_directory=None, exact_names=(),
                       validate_paths=True):
    """Explore one authorized directory without opening file contents or following directory links."""
    targets = [_target(target) for target in targets]
    exact_names = set(exact_names)
    wants_models = any(target['kind'] == 'model' for target in targets)
    buckets = [{} for _ in targets]
    queue = [(0, 0, root)]
    inventory = []
    entries = directories_seen = links_checked = 0
    incomplete = False
    evidence.update(root=root, status='partial', paths=[], candidates=[], inventory=[], message='已读取部分目录结构。')
    channel = sftp.get_channel()

    def time_left():
        if abort.is_set():
            raise InterruptedError()
        return deadline - time.monotonic() - 0.15

    def remember(path, kind, depth):
        if depth == 0 or kind == 'link':
            rank = (depth, {'directory': 0, 'link': 1, 'file': 2}[kind], path.casefold(), path)
            inventory.append((rank, {'path': path, 'kind': kind}))
            inventory.sort(key=lambda row: row[0])
            del inventory[_MAX_INVENTORY:]
            evidence['inventory'] = [row[1] for row in inventory]

    try:
        channel.settimeout(max(0.1, min(4, time_left())))
        mode = sftp.lstat(root).st_mode or 0
        if stat.S_ISREG(mode):
            evidence.update(status='failed', message='指定路径是文件。请选择该文件所在目录或资源的已解包目录。')
            return evidence
        if not stat.S_ISDIR(mode) or sftp.normalize(root) != root:
            if stat.S_ISLNK(mode):
                remember(root, 'link', 0)
            evidence.update(status='failed', message='搜索目录须为真实目录，平台未展开指向其他位置的链接。')
            return evidence
    except InterruptedError:
        raise
    except (OSError, UnicodeError):
        evidence.update(status='failed', message='指定目录不可读取，请检查路径和 SSH 用户的访问权限。')
        return evidence

    while queue and directories_seen < _MAX_DIRECTORIES and entries < _MAX_ENTRIES:
        remaining = time_left()
        if remaining <= 1.5:
            break
        _, depth, directory = heapq.heappop(queue)
        directories_seen += 1
        channel.settimeout(min(4, remaining - 1.25))
        child_dirs, files, linked_markers, linked_matches = [], [], [], []
        try:
            if depth and sftp.normalize(directory) != directory:
                incomplete = True
                continue
            for entry in sftp.listdir_iter(directory, read_aheads=1):
                if entries >= _MAX_ENTRIES or time_left() <= 1.5:
                    incomplete = True
                    break
                entries += 1
                name = entry.filename
                if not name or name.startswith('.') or '/' in name or '\\' in name or _CONTROL.search(name):
                    continue
                path = posixpath.join(directory, name)
                if len(path) > 1600:
                    incomplete = True
                    continue
                mode = entry.st_mode or 0
                if stat.S_ISDIR(mode):
                    remember(path, 'directory', depth)
                    child_dirs.append(name)
                    if depth < _MAX_DEPTH:
                        heapq.heappush(queue, (_priority(path, depth + 1, root, targets), depth + 1, path))
                    else:
                        incomplete = True
                elif stat.S_ISREG(mode):
                    remember(path, 'file', depth)
                    if getattr(entry, 'st_size', None) != 0:
                        files.append(name)
                elif stat.S_ISLNK(mode):
                    remember(path, 'link', depth)
                    model_marker = wants_models and _is_model_marker(name.casefold())
                    exact_match = name in exact_names
                    if (exact_match or model_marker) and links_checked < _MAX_MARKER_LINKS:
                        links_checked += 1
                        try:
                            canonical = sftp.normalize(path)
                            if is_within_remote_root(root, canonical):
                                target = sftp.lstat(canonical)
                                if stat.S_ISREG(target.st_mode or 0) and getattr(target, 'st_size', None) != 0:
                                    if model_marker:
                                        linked_markers.append(name)
                                    if exact_match:
                                        linked_matches.append(name)
                                    continue
                        except InterruptedError:
                            raise
                        except (OSError, UnicodeError, ValueError):
                            pass
                    incomplete = True
                elif not mode:
                    incomplete = True
        except InterruptedError:
            raise
        except (OSError, UnicodeError):
            incomplete = True
        if on_directory is not None:
            on_directory(directory, files + linked_matches)
        for bucket, target in zip(buckets, targets):
            _inspect_target(bucket, target, root, directory, child_dirs, files, linked_markers)
        evidence['candidates'] = list(_ranked(buckets))

    for candidate in _ranked(buckets, eligible=True) if validate_paths else ():
        remaining = time_left()
        if remaining <= 0:
            incomplete = True
            break
        channel.settimeout(max(0.1, min(2, remaining)))
        path = candidate['path']
        try:
            if sftp.normalize(path) == path and stat.S_ISREG(sftp.lstat(path).st_mode or 0):
                evidence['paths'].append(path)
                continue
        except InterruptedError:
            raise
        except (OSError, UnicodeError):
            pass
        incomplete = True
    if incomplete or queue or time_left() <= 0:
        evidence.update(status='partial', message='已整理可见候选。部分目录因限额、权限或链接而未展开。')
    else:
        evidence.update(status='complete', message='已检查指定目录，整理了实际观察到的文件和目录。')
    return evidence
