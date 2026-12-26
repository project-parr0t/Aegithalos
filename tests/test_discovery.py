import hashlib
import io
import json
import struct
import tempfile
import unittest
import zipfile
from pathlib import Path

from aegithalos.discovery import catalog, scan


def archive(*entries, compression=zipfile.ZIP_DEFLATED):
    content = io.BytesIO()
    with zipfile.ZipFile(content, "w", compression=compression) as z:
        for name, data in entries:
            z.writestr(name, data)
    return content.getvalue()


_MANIFEST = "AndroidManifest.xml"
_TEXT = b'<?xml version="1.0"?><manifest package="dev.example"/>'
# A minimal Android binary XML document: one UTF-8 string and two element nodes.
_BINARY = bytes.fromhex("""
    03000800 70000000
    01001c00 2c000000 01000000 00000000 00010000 20000000 00000000 00000000
    08086d61 6e696665 73740000
    02011000 24000000 01000000 ffffffff ffffffff 00000000 14001400 00000000 00000000
    03011000 18000000 01000000 ffffffff ffffffff 00000000
""")


class DiscoveryTest(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        self.files = self.root / "input"
        self.files.mkdir()
        self.index = self.root / "index.jsonl"
        self.output = self.root / "reports" / "inventory.json"

    def read(self, output=None):
        return json.loads((output or self.output).read_text(encoding="utf-8"))

    def test_recursive_extensionless_duplicates_and_queries(self):
        content = archive((_MANIFEST, _TEXT), ("assets/backup.apk", b"unused"))
        (self.files / "z").mkdir()
        copy = self.files / "z" / "게임.APK"
        copy.write_bytes(content)
        (self.files / "a").write_bytes(content)
        (self.files / "ignored.txt").write_text("AndroidManifest.xml", encoding="utf-8")
        digest = hashlib.sha256(content).hexdigest()

        scan(self.files, "", self.output)
        report = self.read()
        self.assertEqual(report["source"], str(self.files.resolve()))
        self.assertEqual(report["mode"], "scan")
        self.assertEqual(report["issues"], [])
        base = {"size": len(content), "sha256": digest, "status": "APK"}
        expected = [{"path": "a", **base}, {"path": "z/게임.APK", **base, "duplicateOf": "a"}]
        self.assertEqual(report["candidates"], expected)

        for i, (query, matches) in enumerate([("게임.apk", expected[1:]), (digest.upper(), expected), ("missing", [])]):
            output = self.files / f"filtered-{i}.json"
            scan(self.files, query, output)
            self.assertEqual(self.read(output)["candidates"], matches)
        self.assertEqual(copy.read_bytes(), content)

    def test_damaged_missing_and_split_inputs_keep_provenance(self):
        valid = archive((_MANIFEST, _TEXT), compression=zipfile.ZIP_STORED)
        inputs = {
            "plain.apk": (b"abc", "INVALID_ZIP"),
            "bad-crc.apk": (valid.replace(b"dev.example", b"abc.example"), "INVALID_ZIP"),
            "short": (b"PK\x03", "TRUNCATED_ZIP"),
            "cut.apk": (valid[:-5], "TRUNCATED_ZIP"),
            "nested.zip": (archive(("x/" + _MANIFEST, _TEXT)), "MISSING_MANIFEST"),
            "empty.apk": (archive((_MANIFEST, b"")), "INVALID_MANIFEST"),
            "other.xml": (archive((_MANIFEST, b"<unrelated/>")), "INVALID_MANIFEST"),
            "broken": (archive((_MANIFEST, b"<manifest>")), "INVALID_MANIFEST"),
            "dtd.apk": (archive((_MANIFEST, b'<!DOCTYPE manifest SYSTEM "urn:external"><manifest/>')),
                        "INVALID_MANIFEST"),
            "set.apks": (archive(("base.apk", valid), ("config/ko.APK", valid)), "SPLIT_CONTAINER"),
        }
        for path, (content, _) in inputs.items():
            (self.files / path).write_bytes(content)
        scan(self.files, "", self.output)
        report = self.read()
        self.assertEqual(report["issues"], [{"path": p, "code": inputs[p][1]} for p in sorted(inputs)])
        rows = {row["path"]: row for row in report["candidates"]}
        self.assertEqual(rows.keys(), inputs.keys())
        self.assertEqual(rows["set.apks"]["nestedApks"], 2)
        for path, (data, status) in inputs.items():
            self.assertEqual(rows[path]["status"], status, path)
            self.assertEqual(rows[path]["sha256"], hashlib.sha256(data).hexdigest(), path)

    def test_binary_manifest_root_and_chunk_boundaries(self):
        utf16 = bytearray(_BINARY[:40] + b"\x08\0" + "manifest\0".encode("utf-16le") + _BINARY[52:])
        utf16[4], utf16[12], utf16[25] = 120, 52, 0
        for name, xml in [("utf8", _BINARY), ("utf16", utf16),
                          ("wrong", _BINARY.replace(b"manifest", b"resource")),
                          ("cut", _BINARY[:-1]), ("size", _BINARY[:12] + bytes(4) + _BINARY[16:])]:
            (self.files / name).write_bytes(archive((_MANIFEST, xml)))
        scan(self.files, "", self.output)
        self.assertEqual({r["path"]: r["status"] for r in self.read()["candidates"]}, {
            "utf8": "APK", "utf16": "APK", "wrong": "INVALID_MANIFEST",
            "cut": "INVALID_MANIFEST", "size": "INVALID_MANIFEST",
        })

    def test_limits_duplicates_and_unsupported_compression(self):
        (self.files / "huge.apk").write_bytes(archive((_MANIFEST, bytes((4 << 20) + 1))))
        (self.files / "directory").write_bytes(struct.pack("<4s4H2IH", b"PK\x05\x06", 0, 0, 0, 0,
                                                         (8 << 20) + 1, 0, 0))
        with self.assertWarns(UserWarning):
            duplicate = archive((_MANIFEST, _TEXT), (_MANIFEST, _TEXT))
        (self.files / "duplicate").write_bytes(duplicate)
        (self.files / "compressed").write_bytes(archive((_MANIFEST, _TEXT), compression=zipfile.ZIP_BZIP2))
        scan(self.files, "", self.output)
        self.assertEqual({r["path"]: r["status"] for r in self.read()["candidates"]}, {
            "huge.apk": "MANIFEST_LIMIT", "directory": "DIRECTORY_LIMIT",
            "duplicate": "DUPLICATE_MANIFEST", "compressed": "UNSUPPORTED_ZIP",
        })

    def test_out_of_range_manifest_offset_is_local_to_one_file(self):
        info = zipfile.ZipInfo(_MANIFEST)
        # The central directory points past the file via the ZIP64 offset field.
        info.extra = struct.pack("<HHQ", 1, 8, (1 << 64) - 1)
        damaged = bytearray(archive((info, _TEXT)))
        struct.pack_into("<I", damaged, damaged.index(b"PK\x01\x02") + 42, 0xffffffff)
        (self.files / "bad.apk").write_bytes(damaged)
        (self.files / "next.apk").write_bytes(archive((_MANIFEST, _TEXT)))
        scan(self.files, "", self.output)
        report = self.read()
        self.assertEqual(report["issues"], [{"path": "bad.apk", "code": "INVALID_ZIP"}])
        self.assertEqual([row["status"] for row in report["candidates"]], ["INVALID_ZIP", "APK"])

    def test_archive_jsonl_and_identifier_fallback(self):
        title = ' 한국어 🎮 «Édition» / "A+B" [v.2]\n日本語 '
        url = "https://archive.org/details/"
        items = [{"title": title, "url": url + "game"},
                 {"title": "  ", "url": url + "other-id/?x=1"},
                 {"identifier": "fallback", "url": "https://example.invalid/item"}]
        lines = "\r\n".join(json.dumps(i, ensure_ascii=False) for i in items)
        self.index.write_bytes(b"\xef\xbb\xbf" + lines.encode("utf-8"))
        catalog(self.index, "", self.output)
        report = self.read()
        self.assertEqual(report["schemaVersion"], 1)
        self.assertEqual(report["source"], str(self.index.resolve()))
        self.assertEqual(report["mode"], "catalog")
        self.assertEqual(report["issues"], [])
        self.assertEqual(report["candidates"], [
            {"line": 1, "title": title, "url": url + "game"},
            {"line": 2, "title": "other-id", "url": url + "other-id/?x=1"},
            {"line": 3, "title": "fallback", "url": "https://example.invalid/item"},
        ])

    def test_optional_metadata_and_filtering(self):
        item = {"title": "Lost Tïtle", "url": "https://example.invalid/item-abc", "package": "dev.Sample",
                "version": 120, "sha256": "AB" * 32}
        self.index.write_text('{"title":"other","url":"https://example.invalid/2"}\n' +
                              json.dumps(item), encoding="utf-8")
        expected = [{"line": 2, **item, "sha256": "ab" * 32}]
        for i, query in enumerate(("TÏTLE", "ITEM-ABC", "DEV.sample", "120", "AB" * 32, "not found")):
            with self.subTest(query=query):
                out = self.root / f"{i}.json"
                catalog(self.index, query, out)
                self.assertEqual(self.read(out)["query"], query)
                self.assertEqual(self.read(out)["candidates"], [] if query == "not found" else expected)

    def test_reject_invalid_lines_and_resume_at_exact_byte_boundary(self):
        good = b'{"title":"ok","url":"https://archive.org/details/ok"}'
        boundary = good.ljust(64 * 1024)
        self.index.write_bytes(b"\n" + b"\n".join([
            b"{bad", b"\xff", b'{"url":"x","url":"y"}', good + b"{}",
            b'{"title":"x","url":"file:///tmp/item"}', b"[]",
            b'{"title":"x","url":"https://example.invalid:bad/item"}',
            b'{"title":"x","url":"https://example.invalid","sha256":"abc"}',
            b'{"title":"","url":"https://example.invalid"}', boundary + b" " * 100000,
            boundary + b"\r", good,
        ]))
        catalog(self.index, "", self.output)
        report = self.read()
        self.assertEqual([r["line"] for r in report["candidates"]], [12, 13])
        expected = ["INVALID_JSON"] * 4 + ["INVALID_METADATA"] * 5 + ["LINE_LIMIT"]
        self.assertEqual(report["issues"], [{"line": i, "code": c} for i, c in enumerate(expected, 2)])

    def test_never_overwrite_input_or_existing_report(self):
        self.index.write_bytes(b"original")
        apk = self.files / "original.apk"
        apk.write_bytes(b"original")
        for function, source, existing in [(scan, self.files, apk), (catalog, self.index, self.index),
                                           (scan, self.files, self.index)]:
            with self.assertRaises(FileExistsError):
                function(source, "", existing)
            self.assertEqual(existing.read_bytes(), b"original")
        with self.assertRaises(NotADirectoryError):
            scan(self.index, "", self.output)
        self.assertFalse(self.output.exists())
