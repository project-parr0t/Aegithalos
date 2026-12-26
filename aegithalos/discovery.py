"""Offline APK discovery. Only a bounded manifest is decompressed, never extracted."""

import hashlib
import json
import math
import os
import re
import stat
import struct
import zipfile
import zlib
from pathlib import Path
from urllib.parse import unquote, urlsplit
from xml.parsers import expat

_MAX_FILE = 2 << 30
_MAX_CENTRAL = 8 << 20
_MAX_MANIFEST = 4 << 20
_MAX_LINE = 64 << 10
_MAX_PATHS = 100_000
_END = struct.Struct("<4s4H2IH")  # PKWARE APPNOTE 4.3.16
_SUFFIXES = (".apk", ".apks", ".apkm", ".xapk", ".zip")


def _inventory(mode, source, query, output, rows, issues):
    """Stream matches to a fresh file. Do not leave a partial inventory on failure."""
    output.parent.mkdir(parents=True, exist_ok=True)
    stream = output.open("x", encoding="utf-8", errors="backslashreplace", newline="\n")
    try:
        with stream:
            stream.write('{"schemaVersion":1')
            for name, value in (("mode", mode), ("source", str(source)), ("query", query)):
                stream.write(f',"{name}":')
                json.dump(value, stream, ensure_ascii=False)
            stream.write(',"candidates":[')
            for i, row in enumerate(rows):
                if i:
                    stream.write(",")
                json.dump(row, stream, ensure_ascii=False)
            stream.write('],"issues":')
            json.dump(issues, stream, ensure_ascii=False)
            stream.write("}\n")
    except BaseException:
        output.unlink(missing_ok=True)
        raise


def _paths(root, issues):
    pending = [(root, 0)]
    files = []
    visited = 0
    while pending:
        folder, depth = pending.pop()
        try:
            with os.scandir(folder) as entries:
                for entry in entries:
                    visited += 1
                    if visited > _MAX_PATHS:
                        raise ValueError("탐색 경로 한도 초과")
                    path = Path(entry.path)
                    try:
                        info = entry.stat(follow_symlinks=False)
                    except OSError:
                        issues.append({"path": path.relative_to(root).as_posix(), "code": "READ_ERROR"})
                        continue
                    if getattr(info, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT:
                        continue
                    if stat.S_ISREG(info.st_mode):
                        files.append(path)
                    elif stat.S_ISDIR(info.st_mode):
                        if depth + 1 < 64:
                            pending.append((path, depth + 1))
                        else:
                            issues.append({"path": path.relative_to(root).as_posix(), "code": "DEPTH_LIMIT"})
        except OSError:
            if folder == root:
                raise
            issues.append({"path": folder.relative_to(root).as_posix(), "code": "READ_ERROR"})
    issues.sort(key=lambda item: item["path"])
    return sorted(files, key=Path.as_posix)


def scan(directory: Path, query: str, output: Path) -> None:
    """Find ZIP/APK candidates by relative path or whole-file SHA-256."""
    root = directory.resolve(strict=True)
    issues = []
    files = _paths(root, issues)
    needle = query.casefold()

    def matches():
        first = {}
        for file in files:
            path = file.relative_to(root).as_posix()
            row = {"path": path}
            try:
                status = _inspect(file, row)
            except OSError:
                status = "READ_ERROR"
            if status is None:
                continue
            digest = row.get("sha256", "")
            if digest and (original := first.setdefault(digest, path)) != path:
                row["duplicateOf"] = original
            if status != "APK":
                issues.append({"path": path, "code": status})
            if needle in path.casefold() or needle in digest:
                yield {**row, "status": status}

    _inventory("scan", root, query, output, matches(), issues)


def _inspect(path, row):
    with path.open("rb") as stream:
        start = stream.read(4)
        magic = start in (b"PK\x03\x04", b"PK\x05\x06", b"PK\x07\x08")
        partial = len(start) < 4 and start.startswith(b"PK")
        if not (magic or partial or path.name.casefold().endswith(_SUFFIXES)):
            return None
        info = os.fstat(stream.fileno())
        row["size"] = size = info.st_size
        if size > _MAX_FILE:
            return "FILE_LIMIT"
        stream.seek(0)
        digest = hashlib.sha256()
        left = size
        while left:
            block = stream.read(min(left, 128 << 10))
            if not block:
                return "SOURCE_CHANGED"
            digest.update(block)
            left -= len(block)
        if partial:
            status = "TRUNCATED_ZIP"
        elif start == b"PK\x07\x08":
            status = "SPLIT_CONTAINER"
        elif magic:
            try:
                status = _zip_status(stream, size, row)
            except (zipfile.BadZipFile, EOFError, UnicodeError, struct.error, zlib.error):
                status = "INVALID_ZIP"
            except NotImplementedError:
                status = "UNSUPPORTED_ZIP"
        else:
            status = "INVALID_ZIP"
        after = os.fstat(stream.fileno())
        if after.st_size != size or after.st_mtime_ns != info.st_mtime_ns:
            return "SOURCE_CHANGED"
        row["sha256"] = digest.hexdigest()
        return status


def _zip_status(stream, size, row):
    # ZipFile reads the entire central directory on open. Check it first.
    length = min(size, _END.size + 65535 + 20)
    stream.seek(size - length)
    tail = stream.read(length)
    pos = tail.rfind(b"PK\x05\x06")
    if pos < 0 or pos + _END.size > len(tail):
        return "TRUNCATED_ZIP"
    _, disk, first_disk, here, total, central, offset, comment = _END.unpack_from(tail, pos)
    end = pos + _END.size + comment
    if end != length:
        return "TRUNCATED_ZIP" if end > length else "INVALID_ZIP"
    if disk or first_disk or here != total:
        return "SPLIT_CONTAINER"
    if pos >= 20 and tail[pos - 20:pos - 16] == b"PK\x06\x07":
        return "ZIP64_UNSUPPORTED"
    if central > _MAX_CENTRAL:
        return "DIRECTORY_LIMIT"
    if offset + central != size - length + pos:
        return "INVALID_ZIP"

    with zipfile.ZipFile(stream) as archive:
        entries = archive.infolist()
        if len(entries) != total:
            return "INVALID_ZIP"
        manifests = [z for z in entries if z.orig_filename == "AndroidManifest.xml"]
        if not manifests:
            nested = sum(z.orig_filename.casefold().endswith(".apk") for z in entries)
            if not nested:
                return "MISSING_MANIFEST"
            row["nestedApks"] = nested
            return "SPLIT_CONTAINER"
        if len(manifests) != 1:
            return "DUPLICATE_MANIFEST"
        entry = manifests[0]
        if max(entry.file_size, entry.compress_size) > _MAX_MANIFEST:
            return "MANIFEST_LIMIT"
        # A ZIP64 extra field can override the local header offset even in a small ZIP.
        if not 0 <= entry.header_offset < offset or entry.header_offset + entry.compress_size > offset:
            return "INVALID_ZIP"
        if entry.flag_bits & 1 or entry.compress_type not in (zipfile.ZIP_STORED, zipfile.ZIP_DEFLATED):
            return "UNSUPPORTED_ZIP"
        with archive.open(entry) as member:
            data = member.read(_MAX_MANIFEST + 1)
        if len(data) != entry.file_size or zlib.crc32(data) != entry.CRC:
            return "INVALID_ZIP"
        return "APK" if _manifest(data) else "INVALID_MANIFEST"


def _manifest(data):
    if data.startswith(b"\x03\x00"):
        return _binary_manifest(data)

    def reject_doctype(*_):
        raise ValueError("DTD")

    parser = expat.ParserCreate()
    parser.StartDoctypeDeclHandler = reject_doctype
    root = None

    def element(name, _attrs):
        nonlocal root
        if root is None:
            root = name

    parser.StartElementHandler = element
    try:
        parser.Parse(data, True)
    except (expat.ExpatError, ValueError, LookupError):
        return False
    return root == "manifest"


def _binary_manifest(data):
    """Check Android ResXMLTree chunk bounds and resolve the root name from its string pool."""
    if len(data) < 8 or struct.unpack_from("<HHI", data) != (3, 8, len(data)):
        return False
    pool = None
    root = None
    depth = 0
    pos = 8
    while pos < len(data):
        if pos + 8 > len(data):
            return False
        kind, header, size = struct.unpack_from("<HHI", data, pos)
        if not 8 <= header <= size <= len(data) - pos:
            return False
        if kind == 1:
            if pool is not None or header < 28:
                return False
            pool = memoryview(data)[pos:pos + size]
        elif kind in (0x102, 0x103):
            if header < 16 or size - header < (20 if kind == 0x102 else 8):
                return False
            name, = struct.unpack_from("<I", data, pos + header + 4)
            if kind == 0x102:
                if depth == 0:
                    if root is not None or pool is None or not _manifest_name(pool, name):
                        return False
                    root = name
                depth += 1
            else:
                depth -= 1
                if depth < 0 or (depth == 0 and root != name):
                    return False
        pos += size
    return root is not None and depth == 0


def _manifest_name(pool, index):
    header, = struct.unpack_from("<H", pool, 2)
    count, _, flags, start = struct.unpack_from("<4I", pool, 8)
    if index >= count or not header + 4 * count <= start <= len(pool):
        return False
    offset, = struct.unpack_from("<I", pool, header + index * 4)
    if flags & 0x100:
        expected = b"\x08\x08manifest\0"
    else:
        expected = b"\x08\0" + "manifest\0".encode("utf-16le")
    return pool[start + offset:start + offset + len(expected)] == expected


def _unique_fields(pairs):
    result = dict(pairs)
    if len(result) != len(pairs):
        raise ValueError("중복 JSON 키")
    return result


def _invalid_number(value):
    raise ValueError(value)


def _metadata(item):
    if not isinstance(item, dict) or not isinstance(item.get("url"), str):
        return None
    url = item["url"]
    if any(c.isspace() or ord(c) < 32 for c in url):
        return None
    try:
        parts = urlsplit(url)
        if parts.scheme not in ("http", "https") or not parts.hostname:
            return None
        if parts.username is not None or parts.port == 0:
            return None
    except ValueError:
        return None

    title = item.get("title")
    if not isinstance(title, str) or not title.strip():
        title = item.get("identifier")
        if not isinstance(title, str) or not title.strip():
            if parts.hostname != "archive.org" or not parts.path.startswith("/details/"):
                return None
            title = unquote(parts.path.split("/")[2])
            if not title.strip():
                return None

    row = {"title": title, "url": url}
    for key in ("package", "version", "sha256"):
        value = item.get(key)
        if value is None:
            continue
        if key == "version" and type(value) in (int, float):
            if isinstance(value, float) and not math.isfinite(value):
                return None
        elif not isinstance(value, str):
            return None
        if key == "sha256":
            if not re.fullmatch("[0-9a-fA-F]{64}", value):
                return None
            value = value.lower()
        row[key] = value
    return row


def _catalog_rows(stream, needle, issues):
    for number, line in enumerate(iter(lambda: stream.readline(_MAX_LINE + 2), b""), 1):
        if len(line.removesuffix(b"\n").removesuffix(b"\r")) > _MAX_LINE:
            while line and not line.endswith(b"\n"):
                line = stream.readline(_MAX_LINE)
            problem = "LINE_LIMIT"
        else:
            if number == 1:
                line = line.removeprefix(b"\xef\xbb\xbf")
            if not line.strip():
                continue
            try:
                item = json.loads(line.decode("utf-8"), object_pairs_hook=_unique_fields,
                                  parse_constant=_invalid_number)
            except (ValueError, RecursionError):
                problem = "INVALID_JSON"
            else:
                row = _metadata(item)
                if row is not None:
                    if any(needle in str(v).casefold() for v in row.values()):
                        yield {"line": number, **row}
                    continue
                problem = "INVALID_METADATA"
        if len(issues) >= _MAX_PATHS:
            raise ValueError("색인 오류 한도 초과")
        issues.append({"line": number, "code": problem})


def catalog(index: Path, query: str, output: Path) -> None:
    """Search a local UTF-8 JSONL index. URLs and claimed hashes are metadata only."""
    source = index.resolve(strict=True)
    if not source.is_file():
        raise ValueError(f"일반 파일이 필요합니다: {source}")
    issues = []
    with source.open("rb") as stream:
        rows = _catalog_rows(stream, query.casefold(), issues)
        _inventory("catalog", source, query, output, rows, issues)
