"""Find original video files that satisfy a checked annotation manifest."""

import hashlib
import json
import math
import os
from pathlib import Path, PurePosixPath
import shlex
import shutil
import signal
import stat
import struct
import subprocess
import sys
import time


MEDIA_PROBE_RESULT = 'RESEARCH_MEDIA_RESULT '
MEDIA_PROBE_CUTOFF = 'RESEARCH_MEDIA_CUTOFF '
_DEMUXERS = {
    '.mp4': 'mov', '.m4v': 'mov', '.mov': 'mov', '.3gp': 'mov',
    '.mkv': 'matroska', '.webm': 'matroska', '.avi': 'avi', '.wmv': 'asf',
    '.mpeg': 'mpeg', '.mpg': 'mpeg', '.ts': 'mpegts', '.mts': 'mpegts',
    '.m2ts': 'mpegts', '.flv': 'flv', '.ogv': 'ogg',
}
_TIME_UNITS = {'s', 'sec', 'second', 'seconds', 'ms', 'millisecond', 'milliseconds',
               'us', 'microseconds', 'ns', 'nanoseconds', 'frame', 'frames', 'timecode', 'seconds_elapsed'}
_MAX_REFERENCES = 5_000
_MAX_ENTRIES = 100_000
_MAX_DEPTH = 16
_MAX_CANDIDATES = 32
_MAX_TIMING_RUNS = 250_000
_MAX_REQUEST_BYTES = 16 * 1024 * 1024
_EPSILON = 0.001
_TIME_POLICIES = {'strict', 'clip-at-video-end'}


def _result(status, detail, total, matched=0, **fields):
    return {'status': status, 'detail': detail, 'total': total, 'matched': matched, 'matchedPaths': 0,
            'unreadableVideos': 0, 'timeMismatchVideos': 0, 'clampedVideos': 0, 'cutoffLimits': {}, **fields}


def _under(path, directory):
    try:
        return os.path.commonpath((path, directory)) == directory
    except ValueError:
        return False


def _duration(value):
    try:
        result = float(value)
    except (ValueError, TypeError, OverflowError):
        return None
    return result if math.isfinite(result) else None


def _safe_text(value):
    return (isinstance(value, str) and 0 < len(value) <= 4096
            and all(ord(char) >= 32 and ord(char) != 127 for char in value))


def _validated_references(rows):
    if not isinstance(rows, list) or not 0 < len(rows) <= _MAX_REFERENCES:
        raise ValueError('没有完整的标注视频清单，或清单超过核验上限。')
    validated = []
    seen_ids = set()
    for row in rows:
        if not isinstance(row, dict) or not _safe_text(row.get('id')):
            raise ValueError('标注清单包含无效的视频 ID。')
        identity = row['id']
        path = row.get('path')
        if path is not None:
            if (not _safe_text(path) or '\\' in path or any(part in {'', '.', '..'} for part in path.split('/'))
                    or PurePosixPath(path).suffix.lower() not in _DEMUXERS):
                raise ValueError(f'标注给出的视频路径无效或格式无法核验（{identity[:100]}）。')
            parts = tuple(path.split('/'))
        else:
            if '/' in identity or '\\' in identity or identity in {'.', '..'}:
                raise ValueError(f'标注给出的视频 ID 无法匹配文件名（{identity[:100]}）。')
            parts = None
        if identity in seen_ids:
            raise ValueError(f'标注中的视频引用未按视频合并（{identity[:100]}）。')
        seen_ids.add(identity)
        start_raw = row.get('start_seconds')
        end_raw = row.get('max_seconds')
        unit = row.get('time_unit')
        start = 0.0 if start_raw is None else _duration(start_raw)
        end = _duration(end_raw)
        if (not isinstance(unit, str) or unit.lower() not in _TIME_UNITS
                or isinstance(start_raw, bool) or isinstance(end_raw, bool)
                or start is None or end is None or not 0 <= start <= end):
            raise ValueError(f'标注缺少可核验的时间基准或时间范围（{identity[:100]}）。')
        validated.append((identity, parts, start, end))
    return validated


def _candidate_files(root, scope, basenames, stems, deadline):
    pending = [(root, ())]
    matches = []
    seen = 0
    partial = False
    while pending:
        directory, parents = pending.pop()
        try:
            # A directory entry might have changed since it was queued.
            if os.path.realpath(directory) != directory:
                partial = True
                continue
            with os.scandir(directory) as entries:
                for entry in entries:
                    seen += 1
                    if seen > _MAX_ENTRIES or time.monotonic() >= deadline:
                        return matches, True, partial
                    name = entry.name
                    if name.startswith('.') and name != '.research-resource-cache':
                        continue
                    parts = parents + (name,)
                    if parents[-1:] == ('.research-resource-cache',) and not name.startswith('view-'):
                        continue
                    try:
                        if entry.is_dir(follow_symlinks=False):
                            if len(parts) < _MAX_DEPTH:
                                pending.append((entry.path, parts))
                            else:
                                partial = True
                        elif name in basenames or PurePosixPath(name).stem in stems:
                            if PurePosixPath(name).suffix.lower() not in _DEMUXERS:
                                continue
                            canonical = os.path.realpath(entry.path)
                            if _under(canonical, scope) and stat.S_ISREG(os.stat(canonical).st_mode):
                                matches.append((parts, canonical))
                    except FileNotFoundError:
                        continue
                    except OSError:
                        partial = True
        except FileNotFoundError:
            continue
        except OSError:
            partial = True
    return matches, False, partial


def _matching_layouts(files, references, exact_root, deadline):
    by_path = {parts: canonical for parts, canonical in files}
    by_name = {}
    by_stem = {}
    by_parent_stem = {}
    for path in by_path:
        by_name.setdefault(path[-1], []).append(path)
        stem = PurePosixPath(path[-1]).stem
        by_stem.setdefault(stem, []).append(path)
        by_parent_stem.setdefault((path[:-1], stem), []).append(path)

    required_paths = [parts for _, parts, _, _ in references if parts is not None]
    if exact_root:
        roots = {()}
    elif required_paths:
        official_paths = {parts: [path for path in by_name.get(parts[-1], ()) if path[-len(parts):] == parts]
                          for parts in set(required_paths)}
        first = min((parts for parts in official_paths if official_paths[parts]),
                    key=lambda parts: len(official_paths[parts]), default=None)
        roots = {path[:-len(first)] for path in official_paths[first]} if first else set()
    else:
        # ID-only collections have no path contract. Bind a directory whose direct
        # children match every ID so unrelated collections cannot be combined.
        first_id = min(by_stem, key=lambda key: len(by_stem[key]), default=None)
        roots = {path[:-1] for path in by_stem[first_id]} if first_id else set()

    if len(roots) > _MAX_ENTRIES // len(references):
        return [], 0, False, True

    layouts = []
    best = 0
    ambiguous = False
    for root in sorted(roots):
        if time.monotonic() >= deadline:
            return [], best, False, True
        paths = []
        matches = 0
        collisions = 0
        for identity, parts, start, end in references:
            if parts is not None:
                relative = root + parts
                path = by_path.get(relative)
            else:
                candidates = ([entry for entry in by_stem.get(identity, ()) if entry[:len(root)] == root]
                              if required_paths else by_parent_stem.get((root, identity), ()))
                collisions += len(candidates) > 1
                relative = candidates[0] if len(candidates) == 1 else None
                path = by_path.get(relative)
            if path:
                matches += 1
                reference = '/'.join(parts) if parts is not None else identity
                paths.append((reference, relative[-1], path, start, end))
        best = max(best, matches)
        if matches == len(references):
            layouts.append((root, paths))
            if len(layouts) > _MAX_CANDIDATES:
                return [], best, True, False
        elif collisions and matches + collisions == len(references):
            ambiguous = True
    return layouts, best, ambiguous, False


def _stream_timing(probe, handle, name, timeout):
    suffix = PurePosixPath(name).suffix.lower()
    input_path = os.fspath(handle.name)
    inherited = {}
    if os.name == 'posix' and os.path.isdir('/proc/self/fd'):
        input_path = f'/proc/self/fd/{handle.fileno()}'
        inherited['pass_fds'] = (handle.fileno(),)
    process = subprocess.run(
        [probe, '-v', 'error', '-protocol_whitelist', 'file', '-f', _DEMUXERS[suffix],
         '-select_streams', 'v:0', '-show_entries',
         'stream=codec_type,width,height,start_time,duration,time_base:stream_disposition=attached_pic:format=start_time,duration',
         '-of', 'json', input_path],
        stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
        timeout=timeout, check=False, **inherited,
    )
    if process.returncode:
        return None
    try:
        data = json.loads(process.stdout)
        stream = data['streams'][0]
        clock = stream['time_base'].split('/')
        valid_clock = len(clock) == 2 and int(clock[0]) > 0 and int(clock[1]) > 0
        if (not valid_clock or stream['codec_type'] != 'video' or stream['width'] <= 0 or stream['height'] <= 0
                or stream.get('disposition', {}).get('attached_pic')):
            return None
        start = _duration(stream.get('start_time'))
        duration = _duration(stream.get('duration'))
        origin = _duration(data.get('format', {}).get('start_time'))
        if start is None or duration is None or duration <= 0:
            return None
        relative_start = start - (origin if origin is not None else start)
        return relative_start, relative_start + duration
    except (KeyError, IndexError, TypeError, AttributeError, ValueError):
        return None


def _mp4_boxes(handle, start, end):
    """Read ISO BMFF children by their declared extents, skipping file payloads."""
    for _ in range(256):
        if start == end:
            return
        if end - start < 8:
            raise ValueError('broken media box')
        handle.seek(start)
        size, kind = struct.unpack('>I4s', handle.read(8))
        width = 8
        if size == 1:
            size, = struct.unpack('>Q', handle.read(8))
            width = 16
        elif size == 0:
            size = end - start
        if not width <= size <= end - start:
            raise ValueError('broken media box extent')
        yield kind, (start + width, start + size)
        start += size
    if start != end:
        raise ValueError('media box limit exceeded')


def _mp4_head(handle, extent, limit):
    start, end = extent
    handle.seek(start)
    return handle.read(min(end - start, limit))


def _mp4_clock(handle, extent):
    head = _mp4_head(handle, extent, 32)
    if head[:1] == b'\x00':
        scale, ticks = struct.unpack_from('>II', head, 12)
        unknown = 0xffffffff
    elif head[:1] == b'\x01':
        scale, ticks = struct.unpack_from('>IQ', head, 20)
        unknown = 0xffffffffffffffff
    else:
        raise ValueError('unknown media clock format')
    if not scale or not 0 < ticks < unknown:
        raise ValueError('unknown media time base')
    return scale, ticks / scale


def _mp4_timing_runs(handle, extent, *, composition=False):
    head = _mp4_head(handle, extent, 8)
    version, count = head[0], struct.unpack_from('>I', head, 4)[0]
    if version not in ({0, 1} if composition else {0}) or not 0 < count <= _MAX_TIMING_RUNS:
        raise ValueError('unsupported media timing table')
    start, end = extent
    if end - start < 8 + count * 8:
        raise ValueError('incomplete media timing table')
    raw = handle.read(count * 8)
    return struct.iter_unpack('>Ii' if version == 1 else '>II', raw)


def _mp4_sample_window(handle, tables, samples, media_scale):
    decode_runs = iter(_mp4_timing_runs(handle, tables[b'stts']))
    offset_runs = (iter(_mp4_timing_runs(handle, tables[b'ctts'], composition=True))
                   if b'ctts' in tables else iter([(samples, 0)]))
    d_count, step = next(decode_runs, (0, 0))
    p_count, offset = next(offset_runs, (0, 0))
    first = None
    last = sample_index = decoded = 0
    while d_count and p_count and step:
        covered = min(d_count, p_count)
        first_pts = decoded + offset
        first = first_pts if first is None else min(first, first_pts)
        decoded += step * covered
        last = max(last, decoded + offset)
        sample_index += covered
        if sample_index > samples:
            break
        d_count -= covered
        p_count -= covered
        if not d_count:
            d_count, step = next(decode_runs, (0, 0))
        if not p_count:
            p_count, offset = next(offset_runs, (0, 0))
    if sample_index != samples or d_count or p_count or first is None or last <= first:
        raise ValueError('inconsistent media sample timing')
    return first / media_scale, last / media_scale


def _mp4_edit_window(handle, track, movie_scale, media_scale, sample_window):
    first, last = sample_window
    if b'edts' not in track:
        return max(0.0, first), last
    edits = dict(_mp4_boxes(handle, *track[b'edts']))[b'elst']
    raw = _mp4_head(handle, edits, 32 * 12 + 8)
    record = {0: '>Iihh', 1: '>Qqhh'}[raw[0]]
    count, = struct.unpack_from('>I', raw, 4)
    if not 0 < count <= 12:
        raise ValueError('unsupported media edit timeline')
    cursor = 0.0
    start = end = None
    for index in range(count):
        ticks, media_start, rate, fraction = struct.unpack_from(record, raw, 8 + index * struct.calcsize(record))
        duration = ticks / movie_scale
        if media_start == -1 and start is None:
            cursor += duration
        elif media_start >= 0 and start is None and rate == 1 and fraction == 0 and duration > 0:
            first_pts = media_start / media_scale
            start = cursor + max(0.0, first - first_pts)
            end = cursor + min(duration, last - first_pts)
        else:
            raise ValueError('unsupported discontinuous media edit timeline')
    return (start, end) if start is not None and end > start else None


def _mp4_timing(handle):
    """Read ordinary, nonfragmented MP4 video timing when ffprobe is unavailable."""
    try:
        boxes = list(_mp4_boxes(handle, 0, os.fstat(handle.fileno()).st_size))
        movies = [extent for kind, extent in boxes if kind == b'moov']
        payloads = [extent for kind, extent in boxes if kind == b'mdat' and extent[0] < extent[1]]
        if len(movies) != 1 or not payloads or any(kind == b'moof' for kind, _ in boxes):
            return None
        movie = list(_mp4_boxes(handle, *movies[0]))
        movie_scale, movie_duration = _mp4_clock(handle, dict(movie)[b'mvhd'])
        for kind, extent in movie:
            if kind != b'trak':
                continue
            track = dict(_mp4_boxes(handle, *extent))
            media = dict(_mp4_boxes(handle, *track[b'mdia']))
            if _mp4_head(handle, media[b'hdlr'], 12)[8:12] != b'vide':
                continue
            tables = dict(_mp4_boxes(handle, *dict(_mp4_boxes(handle, *media[b'minf']))[b'stbl']))
            descriptions = tables[b'stsd']
            description_count, = struct.unpack_from('>I', _mp4_head(handle, descriptions, 8), 4)
            description_entries = list(_mp4_boxes(handle, descriptions[0] + 8, descriptions[1]))
            if not description_count or description_count != len(description_entries):
                return None
            _, first_description = description_entries[0]
            width, height = struct.unpack_from('>HH', _mp4_head(handle, first_description, 28), 24)
            sizes = tables[b'stsz']
            fixed_size, samples = struct.unpack_from('>II', _mp4_head(handle, sizes, 12), 4)
            offsets, unit = (tables[b'co64'], '>Q') if b'co64' in tables else (tables[b'stco'], '>I')
            chunks, = struct.unpack_from('>I', _mp4_head(handle, offsets, 8), 4)
            if (not width or not height or not samples or not chunks
                    or (not fixed_size and sizes[1] - sizes[0] < 12 + samples * 4)):
                return None
            offset_bytes = struct.calcsize(unit)
            first_chunk = offsets[0] + 8
            last_chunk = first_chunk + (chunks - 1) * offset_bytes
            if last_chunk + offset_bytes > offsets[1]:
                return None
            for index in (first_chunk, last_chunk):
                stored, = struct.unpack(unit, _mp4_head(handle, (index, index + offset_bytes), offset_bytes))
                if not any(lo <= stored < hi for lo, hi in payloads):
                    return None
            media_scale, _ = _mp4_clock(handle, media[b'mdhd'])
            samples_window = _mp4_sample_window(handle, tables, samples, media_scale)
            window = _mp4_edit_window(handle, track, movie_scale, media_scale, samples_window)
            if window and window[0] < movie_duration:
                return window[0], min(window[1], movie_duration)
    except (KeyError, ValueError, IndexError, struct.error):
        return None
    return None


def _open_media(path, scope):
    if os.path.realpath(path) != path or not _under(path, scope):
        raise OSError('media location changed')
    options = os.O_RDONLY | getattr(os, 'O_NONBLOCK', 0) | getattr(os, 'O_NOFOLLOW', 0) | getattr(os, 'O_BINARY', 0)
    descriptor = os.open(path, options)
    try:
        info = os.fstat(descriptor)
        if not stat.S_ISREG(info.st_mode) or not info.st_size:
            raise OSError('media is not a nonempty regular file')
        mounted = f'/proc/self/fd/{descriptor}'
        if os.path.isdir('/proc/self/fd') and os.path.realpath(mounted) != path:
            raise OSError('media location changed during verification')
        return open(path, 'rb', opener=lambda _name, _flags: descriptor)
    except BaseException:
        os.close(descriptor)
        raise


def _probe_video(probe, path, name, scope, deadline):
    try:
        with _open_media(path, scope) as handle:
            if probe:
                timing = _stream_timing(probe, handle, name, min(8.0, max(0.01, deadline - time.monotonic())))
                if timing is not None:
                    return timing
            if _DEMUXERS[PurePosixPath(name).suffix.lower()] == 'mov':
                return _mp4_timing(handle)
    except TimeoutError:
        raise
    except (OSError, subprocess.SubprocessError):
        return None
    return None


def _ffprobe_executable():
    probe = shutil.which('ffprobe')
    if probe or os.name != 'posix' or not sys.executable:
        return probe
    alongside_python = Path(sys.executable).with_name('ffprobe')
    if alongside_python.is_file() and os.access(alongside_python, os.X_OK):
        return str(alongside_python)
    return None


def _check_layout(layout, probe, boundary, deadline, time_policy, checked, latest_starts=None):
    counts = {'matchedPaths': len(layout), 'matched': 0, 'timeMismatchVideos': 0, 'unreadableVideos': 0,
              'timePolicy': time_policy, 'clampedVideos': 0, 'cutoffLimits': {}}
    for reference, name, path, start, end in layout:
        if time.monotonic() >= deadline:
            return counts, True
        cache_key = (path, PurePosixPath(name).suffix.lower())
        if cache_key not in checked:
            checked[cache_key] = _probe_video(probe, path, name, boundary, deadline)
        timing = checked[cache_key]
        if timing is None or not timing[0] < timing[1]:
            counts['unreadableVideos'] += 1
            counts.setdefault('firstUnreadableVideo', reference[:140])
            continue
        lower, upper = timing
        latest = (latest_starts or {}).get(reference, start)
        uncovered_start = lower > start + _EPSILON or (time_policy == 'clip-at-video-end' and upper <= latest)
        uncovered_end = upper + _EPSILON < end
        if uncovered_start or (uncovered_end and time_policy == 'strict'):
            counts['timeMismatchVideos'] += 1
            if uncovered_start or upper <= latest:
                counts['uncoveredStarts'] = counts.get('uncoveredStarts', 0) + 1
            if counts['timeMismatchVideos'] <= 5:
                sample = f'{reference[:100]}（标注 {start:g}–{end:g} 秒，视频 {lower:g}–{upper:g} 秒）'
                counts.setdefault('timeMismatchExamples', []).append(sample)
            continue
        if uncovered_end:
            limits = counts['cutoffLimits']
            limits[reference] = upper
            counts['clampedVideos'] = len(limits)
            counts.setdefault('firstClampedVideo', f'{reference[:140]}（标注截止 {end:g} 秒，可读至 {upper:g} 秒）')
        counts['matched'] += 1
    return counts, False


def _timing_review_key(inventory, root, layout, checked, deadline):
    """Scope a duration decision to the observed inputs. This is not a media integrity check."""
    if not isinstance(inventory, str) or len(inventory) != 64:
        return ''
    observed = []
    try:
        for ref, name, path, start, end in layout:
            if time.monotonic() >= deadline:
                return ''
            meta = os.stat(path, follow_symlinks=False)
            if not stat.S_ISREG(meta.st_mode):
                return ''
            observed.append((ref, path, start, end, meta.st_dev, meta.st_ino, meta.st_size, meta.st_mtime_ns,
                             checked[(path, PurePosixPath(name).suffix.lower())]))
    except OSError:
        return ''
    return hashlib.sha256(json.dumps([inventory, root, sorted(observed)]).encode()).hexdigest()


def validate_media(asset_root, references, *, exact_root=False, scope=None, timeout=120.0, time_policy='strict',
                   inventory_digest='', approved_key=''):
    """Verify every referenced video under one root and reject competing layouts."""
    total = len(references) if isinstance(references, list) else 0
    try:
        rows = _validated_references(references)
        latest_starts = {}
        for row, (_, _, start, end) in zip(references, rows):
            latest = _duration(row.get('latest_start_seconds', start))
            if latest is None or not start <= latest <= end:
                raise ValueError('标注中存在无效的视频起始时间。')
            identity = row.get('path') or row['id']
            latest_starts[identity] = max(latest_starts.get(identity, 0), latest)
        budget = float(timeout)
        if not math.isfinite(budget) or budget <= 0 or type(exact_root) is not bool:
            raise ValueError('视频核验需要有效的搜索预算和目录模式。')
        if not isinstance(time_policy, str) or time_policy not in _TIME_POLICIES:
            raise ValueError('视频时间核验策略无法识别。')
        if not _safe_text(asset_root) or not os.path.isabs(asset_root):
            raise ValueError('没有可核验的服务器资产目录。')
        requested = os.path.abspath(asset_root)
        root = os.path.realpath(requested)
        if scope is not None and (not _safe_text(scope) or not os.path.isabs(scope)):
            raise ValueError('没有可核验的服务器资产范围。')
        boundary = os.path.realpath(scope) if scope is not None else root
        if not _under(root, boundary):
            raise ValueError('视频目录不在允许核验的共享资产范围内。')
    except (ValueError, TypeError, OSError) as error:
        return _result('incomplete', str(error), total)

    deadline = time.monotonic() + budget
    shape = 'directory'
    partial = False
    if exact_root and os.path.isfile(root):
        name = os.path.basename(requested)
        identity, parts, start, end = rows[0]
        actual = Path(requested).parts
        matches = actual[-len(parts):] == parts if parts else PurePosixPath(name).stem == identity
        if total != 1 or not matches or PurePosixPath(name).suffix.lower() not in _DEMUXERS:
            return _result('missing', '所选文件路径与标注中的原始视频引用不一致。', total, timePolicy=time_policy)
        reference = '/'.join(parts) if parts is not None else identity
        layouts = [((), [(reference, name, root, start, end)])]
        shape = 'file'
    else:
        basenames = {parts[-1] for _, parts, _, _ in rows if parts is not None}
        stems = {identity for identity, parts, _, _ in rows if parts is None}
        files, limited, partial = _candidate_files(root, boundary, basenames, stems, deadline)
        layouts, best, ambiguous, layout_limited = _matching_layouts(files, rows, exact_root, deadline)
        path_check = {'matchedPaths': best, 'timePolicy': time_policy}
        if limited or layout_limited:
            return _result('incomplete', '共享资产目录的搜索达到上限。', total, **path_check)
        if ambiguous:
            return _result('ambiguous', '找到多个可能的视频文件或目录，无法唯一绑定。', total, **path_check)
        if not layouts:
            if partial:
                return _result('incomplete', '部分共享资产目录无法读取或超出搜索深度，未能找到完整的视频。', total, **path_check)
            return _result('missing', '共享资产目录中没有能匹配全部标注视频的目录。', total, **path_check)

    probe = _ffprobe_executable()
    verified = {}
    checked = {}
    best_info = None
    for prefix, layout in layouts:
        info, timed_out = _check_layout(layout, probe, boundary, deadline, time_policy, checked, latest_starts)
        # A strict probe must first account for every file, including all clip starts.
        # Reuse its open/seek results only after matching the researcher's exact decision.
        if (not timed_out and not partial and len(layouts) == 1 and time_policy == 'strict'
                and info['timeMismatchVideos'] and not info['unreadableVideos'] and not info.get('uncoveredStarts')):
            key = _timing_review_key(inventory_digest, root, layout, checked, deadline)
            if key:
                if approved_key == key:
                    info, timed_out = _check_layout(layout, probe, boundary, deadline, 'clip-at-video-end',
                                                    checked, latest_starts)
                info['timingReviewKey'] = key
        if best_info is None or info['matched'] > best_info['matched']:
            best_info = info
        if timed_out:
            return _result('incomplete', '视频时长核验达到时间上限。', total, **best_info)
        if info['matched'] == total:
            # Managed resource views can point to the same original video files.
            # Reuse either view when the exact mappings resolve to identical files.
            key = tuple(path for _, _, path, _, _ in layout)
            path = requested if shape == 'file' else os.path.join(root, *prefix)
            verified.setdefault(key, (path, info))
    if len(verified) > 1:
        return _result('ambiguous', '有多个不同的视频目录通过核验，无法唯一绑定。', total, total,
                       matchedPaths=total, timePolicy=time_policy)
    if verified:
        path, info = next(iter(verified.values()))
        detail = f'已核对 {total} 项视频引用。'
        if info['clampedVideos']:
            detail += f'其中 {info["clampedVideos"]} 个视频的可用截止时间按视频末尾确定，例如 {info["firstClampedVideo"]}。'
        else:
            detail += '视频时间范围覆盖所需标注。'
        return _result('verified', detail, total, path=path, shape=shape, **info)
    explanations = []
    if best_info['timeMismatchVideos']:
        examples = '、'.join(best_info['timeMismatchExamples'])
        explanations.append(f'{best_info["timeMismatchVideos"]} 项视频时间范围与标注不符，例如 {examples}。')
    if best_info['unreadableVideos']:
        explanations.append(f'{best_info["unreadableVideos"]} 项视频无法读取时间信息，例如 {best_info["firstUnreadableVideo"]}。')
        if not probe:
            explanations.append('实验服务器上未找到 ffprobe，已使用 MP4 元数据检查。')
    return _result('mismatch' if best_info['timeMismatchVideos'] else 'incomplete', ''.join(explanations), total, **best_info)


def media_probe_source():
    return Path(__file__).read_text(encoding='utf-8')


def media_probe_command(python, script_path, request_path):
    return 'exec ' + shlex.join([python, '-I', '-B', '-u', '-X', 'utf8', script_path, request_path])


def _interrupt(signum, frame):
    raise TimeoutError('视频核验达到时间上限或 SSH 会话已关闭。')


def _main():
    try:
        with open(sys.argv[1], 'rb') as handle:
            raw = handle.read(_MAX_REQUEST_BYTES + 1)
        if len(raw) > _MAX_REQUEST_BYTES:
            raise ValueError('request too large')
        request = json.loads(raw)
        timeout = float(request['timeout'])
        if not math.isfinite(timeout) or timeout <= 0:
            raise ValueError('invalid time budget')
        if hasattr(signal, 'setitimer'):
            for name in (signal.SIGALRM, signal.SIGHUP, signal.SIGTERM, signal.SIGINT):
                signal.signal(name, _interrupt)
            signal.setitimer(signal.ITIMER_REAL, timeout + 1)
        result = validate_media(request['root'], request['references'], exact_root=request.get('exact_root', False),
                                scope=request.get('scope'), timeout=timeout, time_policy=request.get('time_policy', 'strict'),
                                inventory_digest=request.get('inventory_digest', ''), approved_key=request.get('approved_key', ''))
    except TimeoutError as error:
        result = _result('incomplete', str(error), 0)
    except (IndexError, KeyError, OSError, TypeError, ValueError):
        result = _result('incomplete', '无法读取视频核验请求。', 0)
    for reference, end in result.pop('cutoffLimits').items():
        print(MEDIA_PROBE_CUTOFF + json.dumps([reference, end], ensure_ascii=True))
    print(MEDIA_PROBE_RESULT + json.dumps(result, ensure_ascii=True), flush=True)
    return 0


if __name__ == '__main__':
    sys.exit(_main())
