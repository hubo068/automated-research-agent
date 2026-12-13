"""Collect bounded metadata from prepared inputs through the existing SSH file channel."""

import codecs
import csv
import io
import json
import math
import posixpath
import re
import stat
import struct
import time
import zlib
from zipfile import BadZipFile, ZIP_DEFLATED, ZIP_STORED, ZipFile
from collections import Counter, deque
from itertools import chain

from remote_assets import is_within_remote_root


_MAX_BYTES = 96 * 1024
_MAX_RECORDS = 16
_MAX_FIELDS = 36
_MAX_ENTRIES = 160
_MAX_DEPTH = 3
_MAX_MEMBERS = 12
_MAX_METADATA_FILES = 5
_MAX_ZIP_DIRECTORY = 256 * 1024
_MAX_ZIP_READ = _MAX_ZIP_DIRECTORY + 2 * (65535 + 42) + _MAX_METADATA_FILES * (2 * _MAX_BYTES)
_ZIP_END = struct.Struct("<4s4H2LH")
_KEY = re.compile(r"[A-Za-z_][A-Za-z0-9_.-]{0,63}\Z")
_UNSAFE_PATH = re.compile(r"[\\\x00-\x1f\x7f-\x9f\ud800-\udfff]")
_DOC_HEADING = re.compile(r"^#{1,6}\s+(.+?)\s*#*\s*$")
_CONFIG_KEY = re.compile(r"^\s*(?:\[([A-Za-z_][A-Za-z0-9_.-]{0,63})\]|([A-Za-z_][A-Za-z0-9_.-]{0,63})\s*[:=])")
_CONFIG_FILENAME = re.compile(r"(?:^|[_.-])(?:config|metadata|manifest|dataset_info|schema)(?:[_.-]|$)")
_CONFIG_PATH = re.compile(r"[A-Za-z0-9_.-]+(?:/[A-Za-z0-9_.-]+)*\Z")
_CONFIG_NUMERIC = {"fps", "frame_rate", "sample_rate", "sampling_rate", "width", "height"}
_CONFIG_IDENTIFIERS = {"id_field", "label_field", "timestamp_field", "video_field", "text_field", "path_field",
                       "input_field", "option_field", "prediction_field"}
_CONFIG_PATHS = {"video_dir", "videos_dir", "frame_dir", "frames_dir", "data_dir", "media_dir", "annotation_file",
                 "annotations_file", "label_file", "labels_file", "test_file", "split_file", "dataset_path", "metadata_path"}
_CONFIG_ENUMS = {
    **dict.fromkeys(("split", "test_split", "validation_split"),
                    {"train", "training", "val", "validation", "dev", "test", "evaluation"}),
    **dict.fromkeys(("time_unit", "timestamp_unit"),
                    {"s", "sec", "seconds", "ms", "milliseconds", "us", "microseconds", "ns", "nanoseconds", "frames"}),
    **dict.fromkeys(("format", "annotation_format", "data_format"),
                    {"json", "jsonl", "ndjson", "csv", "tsv", "parquet", "mp4", "coco", "yolo"}),
}
_FORMATS = {
    ".json": "json", ".jsonl": "jsonl", ".ndjson": "jsonl", ".csv": "csv", ".tsv": "tsv",
    ".md": "markdown", ".markdown": "markdown", ".yaml": "config", ".yml": "config",
    ".toml": "config", ".ini": "config", ".cfg": "config", ".zip": "zip", ".tar": "tar",
    ".tgz": "tar", ".tbz2": "tar", ".txz": "tar",
    **dict.fromkeys((".avi", ".m4v", ".mkv", ".mov", ".mp4", ".webm"), "video"),
    **dict.fromkeys((".bmp", ".gif", ".jpeg", ".jpg", ".png", ".tif", ".tiff", ".webp"), "image"),
}
_TEXT_FORMATS = {"json", "jsonl", "csv", "tsv", "markdown", "config"}
_FIELD_GROUPS = {
    "labels": {"answer", "answers", "correct_answer", "gt", "ground_truth", "label", "labels", "target", "targets"},
    "predictions": {"model_output", "model_outputs", "pred", "predicted_answer", "prediction", "predictions",
                    "response", "responses"},
    "media": {"clip", "clip_id", "file_name", "filename", "frame", "frames", "image", "image_id", "image_path",
              "media", "path", "video", "video_id", "video_path"},
    "timestamps": {"end", "end_time", "frame_index", "frame_time", "realtime", "start", "start_time", "time",
                   "timestamp", "timestamps"},
    "identifiers": {"example_id", "id", "item_id", "query_id", "question_id", "sample_id", "uid"},
}
_KNOWN_FIELDS = set().union(*_FIELD_GROUPS.values(), {
    "annotations", "category", "category_id", "classes", "config", "content", "data", "dataset", "description",
    "duration", "events", "examples", "height", "index", "input", "inputs", "metadata", "name", "options", "question",
    "records", "samples", "score", "split", "task", "test", "text", "train", "type", "validation", "value", "width",
})
_SECTION_LABELS = {
    "data": r"\bdata(?:set)?\b|数据",
    "preparation": r"\b(?:prepar\w*|download\w*|install\w*)\b|准备|下载|安装",
    "format": r"\b(?:format|schema|layout|structure)\b|格式|结构",
    "annotation": r"\b(?:annotation\w*|label\w*)\b|标注",
    "splits": r"\b(?:split\w*|train\w*|test)\b|划分|训练",
    "evaluation": r"\b(?:evaluation|scor\w*|metric\w*)\b|评估|评测",
    "inference": r"\binference\b|推理",
    "license": r"\blicen[cs]e\b|许可",
    "citation": r"\bcit(?:e|ation)\b|引用",
}


def _check(sftp, stop, deadline):
    if stop.is_set():
        raise InterruptedError("已停止核对实验数据。")
    remaining = deadline - time.monotonic()
    if remaining <= 0:
        raise TimeoutError("数据核对已达到时间上限。")
    sftp.get_channel().settimeout(min(3, remaining))


def _format_path(path):
    name = posixpath.basename(path).casefold()
    if name == "readme" or name.startswith("readme.") and name.endswith((".md", ".txt")):
        return "markdown"
    if re.search(r"\.tar(?:\.[a-z0-9]+)?(?:\.part[a-z]{2}|\.\d{3})?$", name):
        return "tar"
    return _FORMATS.get(posixpath.splitext(name)[1], "other")


def _size(receipt, attrs):
    value = getattr(attrs, "st_size", None)
    if type(value) is int and value >= 0:
        receipt["sizeBytes"] = value


def _check_file(sftp, root, path, stop, deadline):
    _check(sftp, stop, deadline)
    if not is_within_remote_root(root, path) or sftp.normalize(path) != path:
        raise OSError("数据文件不在已确认的范围内。")
    _check(sftp, stop, deadline)
    if not stat.S_ISREG(sftp.lstat(path).st_mode or 0):
        raise OSError("数据文件已经变化。")
    _check(sftp, stop, deadline)


def _preview(sftp, root, path, stop, deadline, limit):
    _check_file(sftp, root, path, stop, deadline)
    with sftp.open(path, "rb") as handle:
        data = bytearray()
        while len(data) <= limit:
            _check(sftp, stop, deadline)
            chunk = handle.read(min(32768, limit + 1 - len(data)))
            if not chunk:
                break
            data.extend(chunk)
    return bytes(data[:limit]), len(data) > limit


def _file_format(label, path):
    hint = _format_path(label)
    return _format_path(path) if hint == "other" else hint


def _infer_format(data):
    if data.startswith((b"PK\x03\x04", b"PK\x05\x06", b"PK\x07\x08")):
        return "zip"
    if data[257:262] == b"ustar":
        return "tar"
    if data[4:8] == b"ftyp":
        return "video"
    if data.startswith((b"\x89PNG\r\n\x1a\n", b"\xff\xd8\xff", b"GIF87a", b"GIF89a")):
        return "image"
    content = data.removeprefix(b"\xef\xbb\xbf").lstrip()
    if content.startswith(b"{"):
        first, newline, rest = content.partition(b"\n")
        if newline and rest.lstrip().startswith(b"{"):
            try:
                if isinstance(json.loads(first), dict):
                    return "jsonl"
            except (ValueError, RecursionError):
                pass
        return "json"
    if content.startswith(b"["):
        return "json"
    return "other"


def _value_type(value):
    return {bool: "boolean", int: "integer", float: "number", str: "string", list: "array",
            dict: "object", type(None): "null"}[type(value)]


def _key_name(key):
    return re.sub(r"(?<=[a-z0-9])(?=[A-Z])", "_", key).replace("-", "_").casefold()


def _features(names):
    keys = {_key_name(name) for name in names}
    return [group for group, members in _FIELD_GROUPS.items() if members & keys]


def _record_shape(records, root_type, *, count=None):
    objects = [record for record in records if isinstance(record, dict)]
    frequencies = Counter(key for item in objects for key in item if _KEY.fullmatch(key))
    fields = []
    emitted = set()
    for item in objects:
        for key in item:
            if key in emitted or not _KEY.fullmatch(key):
                continue
            # Keys can also be record IDs or answer strings. Emit familiar schema
            # keys or keys repeated across sampled records, never keys of nested maps.
            if _key_name(key) not in _KNOWN_FIELDS and frequencies[key] < 2:
                continue
            emitted.add(key)
            types = sorted({_value_type(row[key]) for row in objects if key in row})
            fields.append({"name": key, "types": types})
            if len(fields) >= _MAX_FIELDS:
                break
        if len(fields) >= _MAX_FIELDS:
            break
    result = {"rootType": root_type, "sampledRecords": len(records), "fields": fields,
              "features": _features(emitted)}
    if count is not None:
        result["recordCount"] = count
    return result


def _json_prefix(text):
    decoder = json.JSONDecoder()
    position, records = 1, []
    while len(records) < _MAX_RECORDS:
        while position < len(text) and text[position].isspace():
            position += 1
        if position >= len(text) or text[position] == "]":
            break
        try:
            record, position = decoder.raw_decode(text, position)
        except json.JSONDecodeError:
            break
        records.append(record)
        while position < len(text) and text[position].isspace():
            position += 1
        if position >= len(text) or text[position] != ",":
            break
        position += 1
    return records


def inspection_config_metadata(document):
    """Retain only schema, units, split and relative paths from a known JSON config."""
    if not isinstance(document, dict):
        return {}
    config = {}
    for name, value in document.items():
        if not isinstance(name, str) or len(name) > 64:
            continue
        key = _key_name(name)
        if (key in _CONFIG_NUMERIC and type(value) in {int, float}
                and 0 < value <= 10_000_000 and math.isfinite(value)):
            config[key] = value
        elif isinstance(value, str) and 0 < len(value) <= 160:
            if key in _CONFIG_ENUMS and value.casefold() in _CONFIG_ENUMS[key]:
                config[key] = value.casefold()
            elif key in _CONFIG_IDENTIFIERS and _KEY.fullmatch(value):
                config[key] = value
            elif (key in _CONFIG_PATHS and _CONFIG_PATH.fullmatch(value)
                  and all(not part.startswith(".") for part in value.split("/"))):
                config[key] = value
    return config


def _json_shape(text, partial, *, config_file=False):
    if partial:
        if text.startswith("["):
            return _record_shape(_json_prefix(text), "array")
        if text.startswith("{"):
            key = re.match(r'\{\s*"([A-Za-z_][A-Za-z0-9_.-]{0,63})"\s*:\s*', text)
            structure = _record_shape([], "object")
            if key and _key_name(key[1]) in _KNOWN_FIELDS:
                first = text[key.end():key.end() + 1]
                types = {"[": "array", "{": "object", '"': "string", "t": "boolean", "f": "boolean", "n": "null"}
                structure["fields"] = [{"name": key[1], "types": [types.get(first, "unknown")]}]
                structure["features"] = _features([key[1]])
            return structure
        raise ValueError("large JSON lacks a structured prefix")
    root = json.loads(text)
    if isinstance(root, list):
        return _record_shape(root[:_MAX_RECORDS], "array", count=len(root))
    if isinstance(root, dict):
        if config_file:
            structure = _record_shape([root], "object")
            if config := inspection_config_metadata(root):
                structure["config"] = config
            return structure
        matches = [(key, rows) for key, rows in root.items()
                   if _key_name(key) in _KNOWN_FIELDS and isinstance(rows, list) and rows and isinstance(rows[0], dict)]
        if matches:
            key, rows = matches[0]
            structure = _record_shape(rows[:_MAX_RECORDS], "object", count=len(rows))
            structure["recordArray"] = key
            return structure
    return _record_shape([root], _value_type(root))


def _column_type(text):
    if not text:
        return "null"
    if re.fullmatch(r"[+-]?\d+", text):
        return "integer"
    if re.fullmatch(r"[+-]?(?:\d+(?:\.\d*)?|\.\d+)(?:[eE][+-]?\d+)?", text):
        return "number"
    if text.casefold() in {"true", "false"}:
        return "boolean"
    return "string"


def _table_shape(text, delimiter, partial):
    rows = csv.reader(io.StringIO(text, newline=""), delimiter=delimiter, strict=True)
    header = next(rows, [])
    if not header:
        return {"rootType": "table", "sampledRecords": 0, "columnCount": 0, "fields": [], "features": []}
    # A table might have no header. Retain only recognized column names, using
    # positional labels for everything else so first-row values cannot leak.
    starts_with_header = all(_KEY.fullmatch(cell.strip()) for cell in header) and any(
        _key_name(cell.strip()) in _KNOWN_FIELDS for cell in header
    )
    types = [set() for _ in header[:_MAX_FIELDS]]
    if not starts_with_header:
        rows = chain((header,), rows)
    count = sampled = 0
    try:
        for row in rows:
            if not row:
                continue
            count += 1
            if sampled >= _MAX_RECORDS:
                continue
            sampled += 1
            for seen, value in zip(types, row):
                seen.add(_column_type(value.strip()))
    except csv.Error:
        if not partial:
            raise
    fields = []
    for index, (candidate, seen) in enumerate(zip(header, types), 1):
        candidate = candidate.strip()
        name = candidate if starts_with_header and _key_name(candidate) in _KNOWN_FIELDS else f"column_{index}"
        fields.append({"name": name, "types": sorted(seen)})
    result = {"rootType": "table", "sampledRecords": sampled, "columnCount": len(header), "fields": fields,
              "features": _features([field["name"] for field in fields])}
    if not partial:
        result["recordCount"] = count
    return result


def _text_shape(data, format_name, partial, *, config_file=False):
    text = codecs.getincrementaldecoder("utf-8-sig")().decode(data, final=not partial)
    if format_name == "json":
        return _json_shape(text.lstrip(), partial, config_file=config_file)
    if partial:
        text = text.rpartition("\n")[0]
    if not text.strip() and not partial and format_name in {"jsonl", "csv", "tsv"}:
        raise ValueError("empty annotation or table")
    if format_name == "jsonl":
        lines = [line for line in text.splitlines() if line.strip()]
        records = [json.loads(line) for line in lines[:_MAX_RECORDS]]
        return _record_shape(records, "records", count=len(lines) if not partial else None)
    if format_name in {"csv", "tsv"}:
        return _table_shape(text, "," if format_name == "csv" else "\t", partial)
    if format_name == "markdown":
        headings = [match[1] for line in text.splitlines() if (match := _DOC_HEADING.match(line))]
        sections = [label for label, pattern in _SECTION_LABELS.items()
                    if any(re.search(pattern, heading, re.I) for heading in headings)]
        return {"headingCount": len(headings), "sections": sections}
    keys = list(dict.fromkeys(match[1] or match[2] for line in text.splitlines()
                              if (match := _CONFIG_KEY.match(line))))
    return {"rootType": "config", "fields": [{"name": key, "types": []} for key in keys[:_MAX_FIELDS]]}


def _annotate_text(receipt, data, partial, path):
    label = posixpath.basename(receipt.get("path", receipt.get("name", ""))).casefold()
    config_file = any(candidate.endswith(".json") and _CONFIG_FILENAME.search(candidate)
                      for candidate in (label, posixpath.basename(path).casefold()))
    format_name = receipt["format"]
    try:
        receipt["structure"] = _text_shape(data, format_name, partial, config_file=config_file)
    except (UnicodeDecodeError, RecursionError):
        receipt.update(status="partial", message="文件可读取，但无法安全解析其文本结构。")
    except (ValueError, csv.Error):
        if not partial and format_name in {"json", "jsonl", "csv", "tsv"}:
            receipt.update(status="invalid", message="文件内容与其标注或表格格式不符。")
        else:
            receipt.update(status="partial", message="文件可读取，但无法从抽样内容核对其结构。")
    else:
        if partial:
            receipt.update(status="partial", message="结构基于文件开头的有限样本。")


class _ZipLimit(ValueError):
    pass


class _ZipReader:
    def __init__(self, handle, check):
        self.handle = handle
        self.check = check
        self.remaining = _MAX_ZIP_READ

    def tell(self):
        return self.handle.tell()

    def seek(self, offset, whence=0):
        self.check()
        self.handle.seek(offset, whence)
        return self.handle.tell()

    def seekable(self):
        return True

    def read(self, amount=-1):
        if amount < 0:
            before = self.tell()
            amount = self.seek(0, 2) - before
            self.seek(before)
        if amount > self.remaining:
            raise _ZipLimit()
        result = bytearray()
        while len(result) < amount:
            self.check()
            chunk = self.handle.read(min(32768, amount - len(result)))
            if not chunk:
                break
            result.extend(chunk)
        self.remaining -= len(result)
        return bytes(result)


def _zip_entry_count(reader, size):
    if type(size) is not int or size < _ZIP_END.size:
        raise BadZipFile()
    tail_size = min(size, 65535 + _ZIP_END.size + 20)
    reader.seek(size - tail_size)
    tail = reader.read(tail_size)
    position = tail.rfind(b"PK\x05\x06")
    if position < 0 or position + _ZIP_END.size > len(tail):
        raise BadZipFile()
    _, disk, start_disk, disk_count, count, directory_size, offset, comment = _ZIP_END.unpack_from(tail, position)
    end = size - tail_size + position
    zip64 = position >= 20 and tail[position - 20:position - 16] == b"PK\x06\x07"
    if disk or start_disk or count != disk_count or zip64:
        raise _ZipLimit()
    if count > _MAX_ENTRIES or directory_size > _MAX_ZIP_DIRECTORY:
        raise _ZipLimit()
    if position + _ZIP_END.size + comment != len(tail) or offset + directory_size != end:
        raise BadZipFile()
    return count


def _zip_summary(archive, count, receipt):
    contents = archive.infolist()
    if len(contents) != count:
        raise BadZipFile()
    files, directories, seen, candidates, extensions = [], set(), set(), [], Counter()
    media_files = 0
    for info in contents:
        original = info.orig_filename
        relative = original[:-1] if info.is_dir() else original
        parts = relative.split("/")
        mode = stat.S_IFMT(info.external_attr >> 16) if info.create_system == 3 else 0
        if (len(relative) > 360 or _UNSAFE_PATH.search(relative) or any(
                not part or part in {".", ".."} or ":" in part or len(part) > 128 for part in parts)
                or mode not in {0, stat.S_IFREG, stat.S_IFDIR}
                or (mode == stat.S_IFDIR and not info.is_dir()) or relative in seen):
            raise BadZipFile()
        seen.add(relative)
        directories.update("/".join(parts[:i]) for i in range(1, len(parts)))
        if info.is_dir():
            directories.add(relative)
            continue
        files.append(relative)
        if any(part.startswith(".") for part in parts):
            continue
        format_name = _format_path(relative)
        if format_name in {"image", "video"}:
            media_files += 1
        suffix = posixpath.splitext(relative)[1].lower()
        if re.fullmatch(r"\.[a-z0-9]{1,12}", suffix):
            extensions[suffix] += 1
        if format_name in _TEXT_FORMATS:
            member = {"path": relative, "kind": "file", "format": format_name, "sizeBytes": info.file_size,
                      "status": "complete"}
            candidates.append((len(parts), format_name != "markdown", relative, info, member))
    if directories.intersection(files):
        raise BadZipFile()
    receipt["structure"] = {"observedFiles": len(files), "observedDirectories": len(directories),
                            "mediaFiles": media_files, "extensions": [key for key, _ in extensions.most_common(16)]}
    members = receipt["members"] = []
    for index, (_, _, relative, info, member) in enumerate(sorted(candidates)[:_MAX_MEMBERS]):
        members.append(member)
        if (index >= _MAX_METADATA_FILES or info.compress_type not in {ZIP_STORED, ZIP_DEFLATED} or info.flag_bits & 1):
            member.update(status="partial", message="仅核对了归档成员的文件名和大小。")
            continue
        try:
            with archive.open(info, "r") as source:
                data = source.read(_MAX_BYTES + 1)
            _annotate_text(member, data[:_MAX_BYTES], len(data) > _MAX_BYTES, relative)
        except (BadZipFile, _ZipLimit, zlib.error):
            member.update(status="partial", message="无法安全抽样读取归档成员。")
    return len(candidates) > len(members) or any(member["status"] != "complete" for member in members)


def _inspect_zip(sftp, root, path, receipt, stop, deadline):
    _check_file(sftp, root, path, stop, deadline)
    try:
        with sftp.open(path, "rb") as source:
            reader = _ZipReader(source, lambda: _check(sftp, stop, deadline))
            count = _zip_entry_count(reader, receipt.get("sizeBytes"))
            with ZipFile(reader, "r") as archive:
                partial = _zip_summary(archive, count, receipt)
    except _ZipLimit:
        receipt.update(status="partial", message="归档超出安全读取上限或采用扩展归档格式。")
    except (BadZipFile, UnicodeDecodeError, struct.error):
        receipt.update(status="invalid", message="ZIP 格式不完整，或包含无法安全识别的成员路径。")
    else:
        if partial:
            receipt.update(status="partial", message="已核对 ZIP 目录与可安全抽样的元数据。")


def _read_file(sftp, root, path, receipt, stop, deadline):
    format_name = receipt["format"]
    if format_name == "other":
        data, _ = _preview(sftp, root, path, stop, deadline, 768)
        format_name = receipt["format"] = _infer_format(data)
    if format_name == "zip":
        _inspect_zip(sftp, root, path, receipt, stop, deadline)
        return
    if format_name == "tar":
        receipt.update(status="partial", message="已识别 TAR 归档。内容需在安全展开后核对。")
        return
    if format_name == "other":
        receipt.update(status="partial", message="已核对文件存在，暂无可安全读取的结构格式。")
    if format_name in _TEXT_FORMATS:
        data, partial = _preview(sftp, root, path, stop, deadline, _MAX_BYTES)
        _annotate_text(receipt, data, partial, path)


def _inspect_directory(sftp, root, receipt, stop, deadline):
    queue = deque([(root, 0)])
    candidates = []
    counts, extensions = Counter(), Counter()
    entries, partial = 0, False
    while queue and entries < _MAX_ENTRIES:
        directory, depth = queue.popleft()
        try:
            _check(sftp, stop, deadline)
            if sftp.normalize(directory) != directory:
                partial = True
                continue
            _check(sftp, stop, deadline)
            for item in sftp.listdir_iter(directory, read_aheads=1):
                _check(sftp, stop, deadline)
                if entries >= _MAX_ENTRIES:
                    partial = True
                    break
                entries += 1
                name = item.filename
                if (not isinstance(name, str) or not name or name.startswith(".") or "/" in name
                        or len(name) > 128 or _UNSAFE_PATH.search(name)):
                    continue
                path = posixpath.join(directory, name)
                mode = item.st_mode or 0
                if stat.S_ISDIR(mode):
                    counts["directory"] += 1
                    if depth + 1 < _MAX_DEPTH:
                        queue.append((path, depth + 1))
                    else:
                        partial = True
                    continue
                if stat.S_ISLNK(mode):
                    # Do not follow any nested directory symlinks or out-of-root links.
                    if _format_path(name) not in _TEXT_FORMATS:
                        partial = True
                        continue
                    try:
                        _check(sftp, stop, deadline)
                        target = sftp.normalize(path)
                        if not is_within_remote_root(root, target):
                            partial = True
                            continue
                        _check(sftp, stop, deadline)
                        attrs = sftp.lstat(target)
                    except InterruptedError:
                        raise
                    except (OSError, EOFError):
                        partial = True
                        continue
                else:
                    target, attrs = path, item
                if not stat.S_ISREG(attrs.st_mode or 0):
                    partial = True
                    continue
                counts["file"] += 1
                format_name = _format_path(name)
                if format_name in {"image", "video"}:
                    counts["media"] += 1
                suffix = posixpath.splitext(name)[1].lower()
                if re.fullmatch(r"\.[a-z0-9]{1,12}", suffix):
                    extensions[suffix] += 1
                if format_name in _TEXT_FORMATS | {"zip", "tar"}:
                    member = {"path": posixpath.relpath(path, root), "kind": "file", "format": format_name,
                              "status": "complete"}
                    _size(member, attrs)
                    candidates.append((depth, format_name != "markdown", member["path"], target, member))
        except InterruptedError:
            raise
        except (OSError, EOFError):
            partial = True
    members = []
    for index, (_, _, _, target, member) in enumerate(sorted(candidates)[:_MAX_MEMBERS]):
        if index < _MAX_METADATA_FILES:
            try:
                _read_file(sftp, root, target, member, stop, deadline)
            except InterruptedError:
                raise
            except (OSError, EOFError):
                member.update(status="unreadable", message="无法读取此元数据文件。")
        else:
            member.update(status="partial", message="仅核对了文件名和大小。")
        partial |= member["status"] != "complete"
        members.append(member)
    receipt["structure"] = {"observedFiles": counts["file"], "observedDirectories": counts["directory"],
                            "mediaFiles": counts["media"], "extensions": [key for key, _ in extensions.most_common(16)]}
    receipt["members"] = members
    if partial or queue or len(candidates) > len(members):
        receipt.update(status="partial", message="已核对可读取的目录结构与部分元数据。")


def inspect_prepared_datasets(sftp, datasets, *, stop, deadline):
    """Return JSON-serializable receipts without recording sample values or executing input code."""
    results = []
    for row in datasets:
        name, source = row["name"], row["source"]
        receipt = {"name": name, "source": source, "kind": "unknown", "status": "complete"}
        try:
            _check(sftp, stop, deadline)
            if (not isinstance(source, str) or not source.startswith("/") or source.startswith("//")
                    or ".." in source.split("/") or _UNSAFE_PATH.search(source)):
                raise OSError("数据检查只接受准备完成的服务器路径。")
            root = sftp.normalize(source)
            if not isinstance(root, str) or root == "/" or not is_within_remote_root(root, root):
                raise OSError("数据路径无法安全解析。")
            _check(sftp, stop, deadline)
            attrs = sftp.lstat(root)
            mode = attrs.st_mode or 0
            if stat.S_ISREG(mode):
                receipt.update(kind="file", format=_file_format(name, root))
                _size(receipt, attrs)
                _read_file(sftp, root, root, receipt, stop, deadline)
            elif stat.S_ISDIR(mode):
                receipt["kind"] = "directory"
                _inspect_directory(sftp, root, receipt, stop, deadline)
            else:
                raise OSError("数据路径不是普通文件或目录。")
        except InterruptedError:
            raise
        except TimeoutError:
            receipt.update(status="partial", message="数据核对已达到时间上限。")
        except (OSError, EOFError):
            receipt.update(status="unreadable", message="无法核对已准备的数据路径。")
        results.append(receipt)
    return results
