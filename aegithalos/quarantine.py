"""Read-only APK inventory and explicit, digest-bound export of inert media."""

import hashlib
import json
import os
import re
import stat
import struct
import tempfile
import unicodedata
import zlib
from dataclasses import dataclass
from pathlib import Path
from typing import BinaryIO

from .media import BLOCK, MAX_MEDIA, Media, inflate

_MAX_ENTRIES = 32768
_MAX_ENTRY = 512 << 20
_MAX_TOTAL = 4 << 30
_MAX_MANIFEST = 8 << 20
_END = struct.Struct("<4s4H2IH")
_CENTRAL = struct.Struct("<4s6H3I5H2I")
_LOCAL = struct.Struct("<4s5H3I2H")
_DEVICE = re.compile(r"(?:con|prn|aux|nul|conin\$|conout\$|com[0-9]|lpt[0-9])", re.I)


@dataclass(frozen=True)
class _Entry:
    path: str
    offset: int
    flags: int
    method: int
    crc: int
    packed: int
    size: int


def _check_path(name: str, seen: set, prefixes: dict) -> None:
    parts = name.removesuffix("/").split("/")
    if name in seen or len(parts) > 24:
        raise ValueError("Duplicate or excessively deep ZIP path")
    seen.add(name)
    # Key each component by parent ID, keeping repeated long prefixes out of memory.
    parent = -1
    for i, part in enumerate(parts):
        norm = unicodedata.normalize("NFKC", part)
        if (not norm or norm.endswith((" ", ".")) or _DEVICE.fullmatch(norm.split(".")[0].rstrip())
                or any(c in '<>:"/\\|?*~' or unicodedata.category(c).startswith("C") for c in norm)):
            raise ValueError("Unsafe ZIP path")
        folder = i < len(parts) - 1 or name.endswith("/")
        key = parent, norm.casefold()
        parent, original, is_dir = prefixes.setdefault(key, (len(prefixes), part, folder))
        if (original, is_dir) != (part, folder):
            raise ValueError("Conflicting ZIP paths")
        if len(prefixes) > 131072:
            raise ValueError("Too many distinct ZIP path components")


def _index(stream: BinaryIO):
    """Bound the ZIP32 directory before parsing any variable-length fields."""
    length = stream.seek(0, os.SEEK_END)
    if not _END.size <= length < 1 << 32:
        raise ValueError("Expected a classic ZIP archive")
    stream.seek(max(0, length - 65535 - _END.size))
    tail = stream.read(65535 + _END.size)
    pos = tail.rfind(b"PK\x05\x06")
    if pos < 0 or pos + _END.size > len(tail):
        raise ValueError("Missing ZIP end record")
    _, disk, start, local, count, size, offset, comment = _END.unpack_from(tail, pos)
    if (disk or start or local != count or not 0 < count <= _MAX_ENTRIES or size > 16 << 20
            or offset + size + _END.size + comment != length):
        raise ValueError("Unsupported or oversized ZIP directory")
    stream.seek(offset)
    directory = stream.read(size + _END.size + comment)
    if directory[size:] != tail[pos:]:
        raise ValueError("Inconsistent ZIP end record")
    entries, seen, prefixes = [], set(), {}
    cursor = total = 0
    for _ in range(count):
        if cursor + _CENTRAL.size > size:
            raise ValueError("Truncated ZIP directory")
        (sig, _, _, flags, method, _, _, crc, packed, actual, names, extra,
         note, disk, _, attrs, loc) = _CENTRAL.unpack_from(directory, cursor)
        cursor += _CENTRAL.size
        if (sig != b"PK\x01\x02" or disk or flags & ~0x80E or method not in (0, 8)
                or not 0 < names <= 512 or cursor + names + extra + note > size):
            raise ValueError("Unsupported ZIP entry")
        name = directory[cursor:cursor + names].decode("utf-8")
        cursor += names + extra + note
        _check_path(name, seen, prefixes)
        folder = name.endswith("/")
        kind = stat.S_IFMT(attrs >> 16)
        if (kind not in (0, stat.S_IFDIR if folder else stat.S_IFREG)
                or attrs & 0x400 or (attrs & 0x10 and not folder) or (folder and actual)):
            raise ValueError("Links, devices and ambiguous ZIP entries are forbidden")
        total += actual
        if (actual > _MAX_ENTRY or total > _MAX_TOTAL or actual > max(1 << 20, packed * 200)
                or (method == 0 and actual != packed) or loc + 30 + names + packed > offset):
            raise ValueError("Invalid size or APK expansion limit exceeded")
        entries.append(_Entry(name, loc, flags, method, crc, packed, actual))
    if cursor != size:
        raise ValueError("Extra ZIP directory data")
    stream.seek(0)
    return sorted(entries, key=lambda e: e.offset), offset, directory


def _blocks(read, size):
    while size:
        block = read(min(size, BLOCK))
        size -= len(block)
        yield block


def _contents(read, entry: _Entry):
    """Consume the local record, checking both ZIP metadata and actual output."""
    sig, _, flags, method, _, _, crc, packed, size, n, extra = _LOCAL.unpack(read(_LOCAL.size))
    expected = entry.crc, entry.packed, entry.size
    if (sig != b"PK\x03\x04" or (flags, method) != (entry.flags, entry.method)
            or read(n) != entry.path.encode() or (not flags & 8 and (crc, packed, size) != expected)):
        raise ValueError("Conflicting ZIP headers")
    read(extra)
    data = _blocks(read, entry.packed)
    if method == 8:
        data = inflate(data, entry.size, raw=True)
    checksum = 0
    for block in data:
        checksum = zlib.crc32(block, checksum)
        yield block
    if checksum != entry.crc:
        raise ValueError("ZIP CRC mismatch")
    if flags & 8:
        head = read(4)
        descriptor = read(12) if head == b"PK\x07\x08" else head + read(8)
        if struct.unpack("<III", descriptor) != expected:
            raise ValueError("ZIP data descriptor mismatch")


def _axml_strings(data: bytearray) -> bytearray:
    """Read Android ResStringPool_header and its variable-length UTF-8/16 strings."""
    kind, pos, end = struct.unpack_from("<HHI", data)
    if kind != 3 or not 8 <= pos <= end or end != len(data):
        raise ValueError("Invalid binary manifest")
    kind, header, size, count, styles, flags, start, style_start = struct.unpack_from("<HH6I", data, pos)
    limit = style_start if styles else size
    if (kind != 1 or header < 28 or count > 65536 or pos + size > end
            or not header + 4 * (count + styles) <= start <= limit <= size):
        raise ValueError("Invalid AXML string pool")
    utf8 = bool(flags & 0x100)
    unit = 1 if utf8 else 2
    pool = memoryview(data)[pos:pos + limit]

    def length(at):
        field = "<B" if utf8 else "<H"
        value, = struct.unpack_from(field, pool, at)
        high = 1 << (unit * 8 - 1)
        at += unit
        if value & high:
            value = ((value - high) << (unit * 8)) | struct.unpack_from(field, pool, at)[0]
            at += unit
        return value, at

    result = bytearray()
    for i in range(count):
        relative, = struct.unpack_from("<I", pool, header + i * 4)
        chars, at = length(start + relative)
        if utf8:
            n, at = length(at)
        else:
            n = 2 * chars
        stop = at + n
        if (stop + unit > limit or any(pool[stop:stop + unit])
                or len(result) + n > 2 * _MAX_MANIFEST):
            raise ValueError("Invalid AXML string")
        text = bytes(pool[at:stop]).decode("utf-8" if utf8 else "utf-16-le")
        if utf8 and len(text.encode("utf-16-le")) != 2 * chars:
            raise ValueError("AXML length mismatch")
        result.extend(text.encode() + b"\n")
    return result


_INDICATORS = {
    "permission": (b"uses-permission", b"android.permission."),
    "service": (b"service",),
    "component": (b"receiver", b"provider", b"boot_completed", b"accessibilityservice"),
    "tracking": (b"analytics", b"firebase", b"appsflyer", b"doubleclick", b"admob",
                 b"advertisingid", b"facebook.sdk", b"adjust.sdk", b"tracking", b"flurry",
                 b"gms.ads", b"mixpanel", b"crashlytics", b"unityads", b"appmeasurement"),
    "dynamic-loading": (b"dexclassloader", b"pathclassloader", b"loaddex", b"loadclass",
                        b"loadlibrary", b"class.forname", b"dalvik.system", b"dlopen"),
    "execution": (b"runtime.exec", b"processbuilder", b"addjavascriptinterface", b"<script",
                  b"javascript:", b"<?php", b"#!/bin/", b"powershell"),
    "network": (b"http://", b"https://", b"java.net.", b"okhttp", b"webview"),
    "identifier": (b"getdeviceid", b"getsubscriberid", b"android_id"),
}
_PERMISSION = re.compile(rb"android\.permission\.[a-z0-9_.]{1,120}", re.I)
_MAGIC = {b"dex\n": "code:dex", b"\x7fELF": "code:elf", b"PK\x03\x04": "archive:zip",
          b"\xca\xfe\xba\xbe": "code:class"}


def _scan(block: bytes | bytearray, markers: set[str]):
    # ASCII identifiers are also contiguous in DEX modified UTF-8 strings.
    for signature, marker in _MAGIC.items():
        if signature in block:
            markers.add(marker)
    text = block.lower().replace(b"/", b".")
    for group, words in _INDICATORS.items():
        for word in words:
            if word.replace(b"/", b".") in text:
                markers.add(f"{group}:{word.decode()}")
    if b"android.permission." in text:
        for match in _PERMISSION.finditer(block):
            if len(markers) >= 128:
                markers.add("permission:list-truncated")
                break
            markers.add("permission:" + match[0].decode())


def _inspect(entry: _Entry, chunks, media: Media):
    name = entry.path.lower()
    manifest = name == "androidmanifest.xml"
    candidate = (entry.path.startswith(("assets/", "res/"))
                 and name.endswith((".png", ".wav")) and entry.size <= MAX_MEDIA)
    capture = candidate or (manifest and entry.size <= _MAX_MANIFEST)
    markers = set()
    if name.endswith((".dex", ".so", ".js", ".lua", ".jar", ".class", ".apk", ".wasm")):
        markers.add("code:" + name.rsplit(".", 1)[1])
    digest, payload, tail = hashlib.sha256(), bytearray(), b""
    wide = False
    for block in chunks:
        digest.update(block)
        if capture:
            payload.extend(block)
        window = tail + block
        _scan(window, markers)
        if not tail:
            wide = window.startswith((b"\xff\xfe", b"\xfe\xff", b"<\0", b"\0<"))
        if wide:
            _scan(window.replace(b"\0", b""), markers)
        tail = window[-320:]
    if manifest:
        markers.add("manifest")
        if not capture:
            markers.add("manifest:too-large-for-axml")
        elif payload.startswith(b"\x03\x00"):
            try:
                _scan(_axml_strings(payload), markers)
                markers.add("manifest:axml")
            except (ValueError, struct.error):
                markers.add("manifest:malformed-axml")
    fmt = media.validate(name, payload) if candidate and not markers else None
    reason = fmt or ("markers" if markers else "unsupported-or-invalid")
    row = {"path": entry.path, "sha256": digest.hexdigest(), "bytes": entry.size,
           "decision": "REVIEW" if fmt else "EXCLUDE", "reason": reason, "markers": sorted(markers)}
    return row, payload


def _signing_block(stream, read, gap):
    # Accept zero alignment padding and a framed APK v2+ block. No signature verification.
    if not 32 <= gap <= 64 << 20:
        raise ValueError("Unexpected data before ZIP directory")
    start = stream.tell()
    stream.seek(start + gap - 24)
    footer = stream.read(24)
    stream.seek(start)
    if len(footer) != 24:
        raise ValueError("Truncated APK signing block")
    size, magic = struct.unpack("<Q16s", footer)
    if magic != b"APK Sig Block 42" or not 24 <= size <= gap - 8:
        raise ValueError("Invalid APK signing block footer")
    for padding in _blocks(read, gap - size - 8):
        if any(padding):
            raise ValueError("Unexpected data before APK signing block")
    if read(8) != footer[:8]:
        raise ValueError("Inconsistent APK signing block sizes")
    for _ in _blocks(read, size - 24):
        pass
    if read(24) != footer:
        raise ValueError("APK signing block changed")


def _walk(apk: Path, visit) -> str:
    """Hash the same sequential bytes we inspect, including signing block and ZIP directory."""
    source = _checked(apk)
    with source.open("rb") as stream:
        entries, offset, directory = _index(stream)
        digest, media = hashlib.sha256(), Media()

        def read(n):
            data = stream.read(n)
            if len(data) != n:
                raise ValueError("Truncated ZIP data")
            digest.update(data)
            return data

        marker_budget = 8 << 20
        for entry in entries:
            if stream.tell() != entry.offset:
                raise ValueError("Overlapping or unlisted local records")
            row, payload = _inspect(entry, _contents(read, entry), media)
            marker_budget -= sum(map(len, row["markers"]))
            if marker_budget < 0:
                raise ValueError("Excessive marker data")
            visit(row, payload)
            del payload
        gap = offset - stream.tell()
        if gap:
            _signing_block(stream, read, gap)
        if read(len(directory)) != directory or stream.read(1):
            raise ValueError("ZIP directory changed")
        return digest.hexdigest()


def _checked(path: Path, *, new=False) -> Path:
    path = Path(path).absolute()
    for parent in reversed(path.parents):
        info = parent.lstat()
        if not stat.S_ISDIR(info.st_mode) or getattr(info, "st_file_attributes", 0) & 0x400:
            raise ValueError("Link or non-directory in path")
    if new:
        if os.path.lexists(path):
            raise FileExistsError(path)
    else:
        info = path.lstat()
        if not stat.S_ISREG(info.st_mode) or getattr(info, "st_file_attributes", 0) & 0x400:
            raise ValueError("Expected a regular file, not a link")
    return path


def _unique(pairs):
    result = dict(pairs)
    if len(result) != len(pairs):
        raise ValueError("Duplicate approval key")
    return result


def _approvals(path: Path) -> tuple[str, dict[str, str]]:
    def reject_number(_):
        raise ValueError("Unexpected number in approval document")

    limit = 2 << 20
    with _checked(path).open("rb") as source:
        raw = source.read(limit + 1)
    if len(raw) > limit:
        raise ValueError("Approval document too large")
    try:
        doc = json.loads(raw.decode("utf-8-sig"), object_pairs_hook=_unique, parse_int=reject_number,
                         parse_float=reject_number, parse_constant=reject_number)
    except RecursionError as exc:
        raise ValueError("Approval document nested too deeply") from exc

    def valid_hash(value):
        return isinstance(value, str) and re.fullmatch("[0-9a-f]{64}", value)

    if (not isinstance(doc, dict) or set(doc) != {"sha256", "entries"} or not valid_hash(doc["sha256"])
            or not isinstance(doc["entries"], list) or not 0 < len(doc["entries"]) <= _MAX_ENTRIES):
        raise ValueError("Invalid approval document")
    pending = {}
    for item in doc["entries"]:
        if (not isinstance(item, dict) or set(item) != {"path", "sha256"} or not valid_hash(item["sha256"])
                or not isinstance(item["path"], str) or not item["path"] or item["path"] in pending):
            raise ValueError("Invalid or duplicate approval")
        pending[item["path"]] = item["sha256"]
    return doc["sha256"], pending


def audit(apk: Path, output: Path) -> None:
    """Write a new UTF-8 JSON report. A report cannot serve as approvals."""
    target = _checked(output, new=True)
    rows = []
    digest = _walk(apk, lambda row, _: rows.append(row))
    with tempfile.TemporaryDirectory(dir=target.parent, prefix=".quarantine-") as work:
        stage = Path(work) / "report"
        with stage.open("x", encoding="utf-8") as writer:
            json.dump({"sha256": digest, "entries": rows}, writer, ensure_ascii=False, indent=2)
            writer.write("\n")
        stage.rename(_checked(target, new=True))


def export(apk: Path, approvals: Path, destination: Path) -> None:
    """Publish only fully approved and revalidated original media to a fresh directory."""
    target = _checked(destination, new=True)
    expected, pending = _approvals(approvals)
    with tempfile.TemporaryDirectory(dir=target.parent, prefix=".quarantine-") as work:
        stage = Path(work) / "media"
        stage.mkdir()

        def select(row, payload):
            name = row["path"]
            if name not in pending:
                return
            if row["decision"] != "REVIEW" or pending.pop(name) != row["sha256"]:
                raise ValueError(f"Excluded entry or SHA-256 mismatch: {name}")
            path = stage / name
            path.parent.mkdir(parents=True, exist_ok=True)
            with path.open("xb") as writer:
                writer.write(payload)

        if _walk(apk, select) != expected:
            raise ValueError("APK SHA-256 mismatch")
        if pending:
            raise ValueError("Approved entry missing from APK")
        stage.rename(_checked(target, new=True))
