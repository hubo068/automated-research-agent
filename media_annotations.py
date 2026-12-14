"""Read complete media references from authorized annotations for local validation."""

import csv
import hashlib
import io
import json
import math
import posixpath
import re
import stat
from collections import deque

from dataset_inspection import _check, _file_format, _infer_format, _key_name, _preview
from remote_assets import is_within_remote_root


_FILE_LIMIT = 12 * 1024 * 1024
_TOTAL_BYTES = 32 * 1024 * 1024
_MAX_FILES = 40
_MAX_DIRECTORY_ENTRIES = 4000
_MAX_DIRECTORY_DEPTH = 4
_MAX_RECORD_DEPTH = 12
_MAX_RECORDS = 60000
_MAX_VIDEOS = 5000
_ANNOTATION_FORMATS = {"json", "jsonl", "csv", "tsv"}
_VIDEO_EXTENSIONS = {".avi", ".m4v", ".mkv", ".mov", ".mp4", ".mpeg", ".mpg", ".webm"}
_ID_FIELDS = ("video_id", "clip_id", "media_id")
_PATH_FIELDS = ("video_path", "video_file", "video_filename", "media_path", "clip_path", "video", "clip", "media",
                "file_name", "filename", "path")
_STRONG_PATH_FIELDS = set(_PATH_FIELDS) - {"path", "file_name", "filename"}
_RECORD_CONTAINERS = {"annotation", "annotations", "data", "dev", "entries", "eval", "evaluation", "examples",
                      "items", "questions", "records", "samples", "segments", "splits", "test", "test_info", "train",
                      "val", "validation"}
_METADATA_FIELDS = ("config", "metadata", "schema", "dataset_info")
_CONFIG_FILES = {"config.json", "dataset_config.json", "dataset-info.json", "dataset_info.json", "metadata.json",
                 "schema.json"}
_IGNORED_FILES = re.compile(r"(?:^|[._-])(?:pred(?:s|ictions?)?|results?|outputs?|scores?)(?:[._-]|$)")
_PATH_CHARACTERS = re.compile(r"[\\:\x00-\x1f\x7f-\x9f\ud800-\udfff?#%]")
_ELAPSED_CLOCK = re.compile(r"(?:(\d+):)?(\d{1,2}):([0-5]\d(?:\.\d+)?)\Z")
_FIELD_NAME = re.compile(r"[A-Za-z_][A-Za-z0-9_]{0,63}\Z")
_SECONDS_PER_UNIT = {
    "s": 1.0, "sec": 1.0, "secs": 1.0, "second": 1.0, "seconds": 1.0,
    "ms": 1e-3, "millisecond": 1e-3, "milliseconds": 1e-3,
    "us": 1e-6, "microsecond": 1e-6, "microseconds": 1e-6,
    "ns": 1e-9, "nanosecond": 1e-9, "nanoseconds": 1e-9,
    "frame": None, "frames": None, "frame_index": None,
}
_TIME_FIELDS = {"cutoff", "duration", "end", "end_time", "frame_index", "frame_time", "query_time", "query_timestamp",
                "realtime", "start", "start_time", "time", "timestamp", "timestamps"}
_START_FIELDS = {"start", "start_time"}
_END_FIELDS = {"end", "end_time"}
_VIDEO_START_ORIGINS = {"0", "clip_start", "elapsed", "media_start", "relative", "relative_to_video_start", "video",
                        "video_start", "zero"}


def _number(value):
    if type(value) not in (int, float, str):
        return None
    try:
        number = float(value)
    except (OverflowError, ValueError):
        return None
    return number if math.isfinite(number) and number >= 0 else None


def _relative_name(value):
    if type(value) is int:
        value = str(value)
    if not isinstance(value, str) or not value or len(value) > 500 or _PATH_CHARACTERS.search(value):
        return None
    if value.strip() != value or any(part in {"", ".", ".."} for part in value.split("/")):
        return None
    return value


def _video_name(value):
    path = _relative_name(value)
    return path if path and posixpath.splitext(path)[1].casefold() in _VIDEO_EXTENSIONS else None


def _field_mapping(metadata):
    result = {}
    for field in ("time_unit", "timestamp_unit", "time_origin", "timestamp_origin", "time_basis", "timestamp_basis",
                  "fps", "frame_rate", "time_field", "timestamp_field", "video_field"):
        value = metadata.get(field)
        if type(value) in (str, int, float) and value != "":
            result[field] = value
    return result


def _metadata(record, inherited):
    fields = dict(inherited)
    for key in _METADATA_FIELDS:
        item = record.get(key)
        if isinstance(item, dict):
            fields.update(_field_mapping({_key_name(key): value for key, value in item.items()}))
    fields.update(_field_mapping(record))
    return fields


def _declared_field(metadata, *keys):
    for key in keys:
        value = metadata.get(key)
        if isinstance(value, str) and _FIELD_NAME.fullmatch(value):
            return _key_name(value)
    return None


def _identity(row, metadata):
    explicit_id = None
    paths = set()
    declared = _declared_field(metadata, "video_field")
    identifier_fields = {*_ID_FIELDS, "video", "clip", "media", declared}
    strong_fields = _STRONG_PATH_FIELDS | {declared}
    for key in dict.fromkeys((*_ID_FIELDS, *_PATH_FIELDS, declared)):
        value = row.get(key)
        if value is None or value == "":
            continue
        if isinstance(value, dict) and key in strong_fields:
            nested = {_key_name(field): item for field, item in value.items()}
            nested = {name: nested[field] for name, field in (("video_id", "id"), ("video_path", "path"),
                                                           ("video_file", "file_name")) if field in nested}
            child, invalid = _identity(nested, {})
            if invalid or child is None:
                return None, True
            nested_id, nested_path = child
            if nested_path is not None:
                paths.add(nested_path)
            if explicit_id is not None and explicit_id != nested_id and nested_id != nested_path:
                return None, True
            explicit_id = explicit_id or nested_id
            continue
        path = _video_name(value)
        if path:
            paths.add(path)
            if key in _ID_FIELDS:
                explicit_id = explicit_id or path
            continue
        if key in identifier_fields:
            identifier = _relative_name(value)
            if identifier and "/" not in identifier and (key in _ID_FIELDS or not posixpath.splitext(identifier)[1]):
                if explicit_id is not None and explicit_id != identifier:
                    return None, True
                explicit_id = identifier
            elif key in _ID_FIELDS or not isinstance(value, str) or not posixpath.splitext(value)[1]:
                return None, True
            elif not _relative_name(value):
                return None, True
        elif key in strong_fields:
            return None, True
    if len(paths) > 1:
        return None, True
    path = next(iter(paths), None)
    return ((explicit_id or path, path) if explicit_id or path else None), False


def _time_field(key, custom):
    if key in _TIME_FIELDS or key == custom:
        return key, None
    base, _, unit = key.rpartition("_")
    if (base in _TIME_FIELDS or base == custom) and unit in _SECONDS_PER_UNIT:
        return base, unit
    return None


def _seconds(value, unit, metadata):
    if isinstance(value, str) and (clock := _ELAPSED_CLOCK.fullmatch(value.strip())):
        hours, minutes, seconds = clock.groups()
        if hours and int(minutes) > 59:
            return None
        return _number(int(hours or 0) * 3600 + int(minutes) * 60 + float(seconds))
    number = _number(value)
    if number is None or not isinstance(unit, str) or unit not in _SECONDS_PER_UNIT:
        return None
    multiplier = _SECONDS_PER_UNIT[unit]
    if multiplier is None:
        fps = _number(metadata.get("fps", metadata.get("frame_rate")))
        if not fps or not number.is_integer():
            return None
        return _number(number / fps)
    return _number(number * multiplier)


def _times(row, metadata, trusted_units):
    custom = _declared_field(metadata, "timestamp_field", "time_field")
    result = []
    starts = []
    ends = []
    invalid = False
    for key, value in row.items():
        if trusted_units and key not in trusted_units:
            continue
        field = (key, None) if key in trusted_units else _time_field(key, custom)
        if not field or value is None or value == "":
            continue
        base, suffix = field
        configured = metadata.get("timestamp_unit", metadata.get("time_unit"))
        unit = suffix or trusted_units.get(key) or ("frames" if base == "frame_index" else configured)
        unit = unit.strip().casefold() if isinstance(unit, str) else None
        values = value if isinstance(value, list) else [value]
        seconds = [_seconds(item, unit, metadata) for item in values]
        if not seconds or any(item is None for item in seconds):
            invalid = True
            continue
        result.extend(seconds)
        if base in _START_FIELDS:
            starts.extend(seconds)
        if base in _END_FIELDS:
            ends.extend(seconds)
    for key in ("time_origin", "timestamp_origin", "time_basis", "timestamp_basis"):
        if key in metadata and str(metadata[key]).strip().casefold() not in _VIDEO_START_ORIGINS:
            invalid = True
    if starts and ends and (len(starts) != len(ends) or any(start > end for start, end in zip(starts, ends))):
        invalid = True
    return result, starts, invalid


class _References:
    def __init__(self):
        self.videos = {}
        self.records = 0
        self.video_rows = 0
        self.notes = set()

    def add(self, identity, seconds, starts, invalid):
        self.video_rows += 1
        identifier, path = identity
        row = self.videos.get(identifier)
        if row is None:
            if len(self.videos) >= _MAX_VIDEOS:
                self.notes.add("视频引用数量超出核对上限。")
                return
            row = {"id": identifier, "path": path, "max_seconds": None, "start_seconds": None, "time_unit": None}
            self.videos[identifier] = row
        elif row["path"] and path and row["path"] != path:
            self.notes.add("同一视频 ID 对应多个不同文件。")
        elif path:
            row["path"] = path
        if invalid or not seconds:
            self.notes.add("部分视频引用缺少可确认的时间单位、起点或范围。")
        if seconds:
            row["time_unit"] = "seconds"
            current = row["max_seconds"]
            row["max_seconds"] = max(seconds) if current is None else max(current, *seconds)
        if starts:
            current = row["start_seconds"]
            row["start_seconds"] = min(starts) if current is None else min(current, *starts)
            latest = max(current or 0, row.get("latest_start_seconds", 0), *starts)
            if latest > row["start_seconds"]:
                row["latest_start_seconds"] = latest

    def scan(self, document, metadata, trusted_units, checkpoint):
        pending = deque([(document, metadata, None, 0, True)])
        while pending:
            item, properties, inherited_id, depth, split_map = pending.popleft()
            if self.records % 128 == 0:
                checkpoint()
            self.records += 1
            if self.records > _MAX_RECORDS:
                self.notes.add("标注记录数量超出核对上限。")
                return
            if depth > _MAX_RECORD_DEPTH:
                self.notes.add("标注结构层级超出核对上限。")
                continue
            if isinstance(item, list):
                space = max(0, _MAX_RECORDS - self.records - len(pending))
                if len(item) > space:
                    self.notes.add("标注记录数量超出核对上限。")
                pending.extend((row, properties, inherited_id, depth + 1, False) for row in item[:space]
                               if isinstance(row, dict))
                continue
            if not isinstance(item, dict):
                continue
            row = {_key_name(key): value for key, value in item.items() if isinstance(key, str)}
            properties = _metadata(row, properties)
            identity, invalid = _identity(row, properties)
            identity = identity or inherited_id
            if invalid:
                self.notes.add("部分标注的视频 ID 或相对路径无效。")
            children = [(key, value) for key, value in row.items()
                        if key in _RECORD_CONTAINERS and isinstance(value, (dict, list))]
            if (split_map == "splits" or (split_map and not children)) and not identity:
                children = [(key, value) for key, value in row.items() if key not in _METADATA_FIELDS
                            and isinstance(value, (dict, list))]
            if identity:
                seconds, starts, invalid_time = _times(row, properties, trusted_units)
                if seconds or invalid_time or not children:
                    self.add(identity, seconds, starts, invalid_time)
            elif not children and (set(row) & (set(_ID_FIELDS) | _STRONG_PATH_FIELDS) or
                                   any(_time_field(key, _declared_field(properties, "timestamp_field", "time_field"))
                                       and value not in (None, "") for key, value in row.items())):
                self.notes.add("部分标注没有可核对的视频 ID 或相对路径。")
            pending.extend((value, properties, identity, depth + 1, key if key == "splits" else identity is None)
                           for key, value in children)


def _json_records(content, fmt):
    if fmt == "json":
        yield json.loads(content)
    elif fmt == "jsonl":
        for line in io.StringIO(content):
            if line.strip():
                yield json.loads(line)
    else:
        yield from csv.DictReader(io.StringIO(content, newline=""), delimiter="\t" if fmt == "tsv" else ",", strict=True)


def _annotation_files(sftp, datasets, checkpoint, notes):
    files = {}
    entries = 0
    for dataset in datasets:
        label = dataset.get("name", "")
        source = dataset.get("source", "")
        if not isinstance(source, str) or not source.startswith("/"):
            continue
        try:
            checkpoint()
            source = sftp.normalize(source)
            checkpoint()
            mode = sftp.lstat(source).st_mode or 0
            if stat.S_ISREG(mode):
                fmt = _file_format(label, source)
                if fmt in _ANNOTATION_FORMATS or fmt == "other":
                    files.setdefault(source, (None, label, fmt))
                continue
            if not stat.S_ISDIR(mode):
                continue
            pending = deque([(source, 0)])
            while pending:
                directory, depth = pending.popleft()
                checkpoint()
                if sftp.normalize(directory) != directory or not is_within_remote_root(source, directory):
                    continue
                for entry in sftp.listdir_iter(directory, read_aheads=1):
                    checkpoint()
                    entries += 1
                    if entries > _MAX_DIRECTORY_ENTRIES:
                        notes.add("标注目录条目数量超出核对上限。")
                        return files
                    filename = _relative_name(entry.filename)
                    if not filename or "/" in filename or filename.startswith("."):
                        continue
                    path = posixpath.join(directory, filename)
                    if stat.S_ISDIR(entry.st_mode or 0):
                        if depth >= _MAX_DIRECTORY_DEPTH:
                            notes.add("标注目录层级超出核对上限。")
                        else:
                            pending.append((path, depth + 1))
                        continue
                    fmt = _file_format(filename, path)
                    if stat.S_ISREG(entry.st_mode or 0) and fmt in _ANNOTATION_FORMATS:
                        files.setdefault(path, (source, filename, fmt))
        except (InterruptedError, TimeoutError):
            raise
        except OSError:
            notes.add("部分已准备的标注无法读取。")
    return files


def extract_media_requirements(sftp, datasets, *, stop, deadline, trusted_units=None):
    """Return a private ID/time inventory. Unknown or partial evidence cannot validate media."""
    references = _References()
    trusted_units = trusted_units or {}
    trusted_sources = set()
    trusted_inventory = True
    parsed_sources = set()
    inputs = []

    def checkpoint():
        _check(sftp, stop, deadline)

    files = _annotation_files(sftp, datasets, checkpoint, references.notes)
    metadata = {}
    active = [(path, data) for path, data in files.items()
              if not _IGNORED_FILES.search(posixpath.basename(data[1] or path).casefold())]
    active.sort(key=lambda candidate: (posixpath.basename(candidate[0]).casefold() not in _CONFIG_FILES, candidate[0]))
    if len(active) > _MAX_FILES:
        references.notes.add("标注文件数量超出核对上限。")
    remaining = _TOTAL_BYTES
    for path, (root, label, fmt) in active[:_MAX_FILES]:
        try:
            data, truncated = _preview(sftp, root or posixpath.dirname(path), path, stop, deadline,
                                       min(_FILE_LIMIT, remaining))
            remaining -= len(data)
            if truncated:
                references.notes.add("标注文件超出完整读取上限。")
                if not remaining:
                    break
                continue
            if fmt == "other":
                fmt = _infer_format(data)
            if fmt not in _ANNOTATION_FORMATS:
                continue
            documents = _json_records(data.decode("utf-8-sig"), fmt)
            digest = hashlib.sha256(data).hexdigest()
            inputs.append((path, label, digest))
            source = trusted_units.get(label, {})
            units = {}
            trusted_file = False
            if isinstance(source, dict) and isinstance(source.get("units"), dict):
                if digest == source.get("sha256"):
                    trusted_file = True
                    units = source["units"]
                    trusted_sources.add(label)
            previous_video_rows = references.video_rows
            for document in documents:
                if root and posixpath.basename(path).casefold() in _CONFIG_FILES and isinstance(document, dict):
                    properties = _metadata({_key_name(key): value for key, value in document.items()}, {})
                    scope = (root, posixpath.dirname(path))
                    for key, value in properties.items():
                        if key in metadata.setdefault(scope, {}) and metadata[scope][key] != value:
                            references.notes.add("同一标注目录声明了不一致的时间或媒体字段。")
                        metadata[scope][key] = value
                inherited = {}
                for (dataset_root, directory), properties in sorted(metadata.items()):
                    if dataset_root == root and is_within_remote_root(directory, path):
                        inherited.update(properties)
                references.scan(document, inherited, units, checkpoint)
            if references.video_rows != previous_video_rows:
                if root is None:
                    parsed_sources.add(label)
                if not trusted_file:
                    trusted_inventory = False
        except (InterruptedError, TimeoutError):
            raise
        except (OSError, ValueError, RecursionError, csv.Error):
            references.notes.add("部分标注无法完整解析。")
    if not references.videos:
        references.notes.add("已准备的标注中没有可核对的视频 ID 和时间引用。")
    complete = bool(references.videos) and not references.notes
    return {
        "references": list(references.videos.values()),
        "complete": complete,
        "notes": sorted(references.notes),
        "trusted_sources": sorted(trusted_sources),
        "trusted_inventory": complete and trusted_inventory,
        "parsed_sources": sorted(parsed_sources) if complete else [],
        "inventory_digest": hashlib.sha256(json.dumps(sorted(inputs)).encode()).hexdigest() if complete else "",
    }
