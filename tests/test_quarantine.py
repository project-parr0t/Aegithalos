"""Public API tests with synthetic archives. No Android runtime or media codecs."""

import hashlib
import io
import json
import stat
import struct
import tempfile
import unittest
import wave
import zipfile
import zlib
from pathlib import Path

from aegithalos.quarantine import audit, export


def sha(data):
    return hashlib.sha256(data).hexdigest()


def chunk(tag, data):
    return struct.pack(">I", len(data)) + tag + data + struct.pack(">I", zlib.crc32(tag + data))


def png(row=b"\0\x11\x22\x33", *, width=1, extra=b"", suffix=b""):
    header = struct.pack(">IIBBBBB", width, 1, 8, 2, 0, 0, 0)
    compressed = zlib.compress(row) + suffix
    return (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", header) + extra
            + chunk(b"IDAT", compressed[:2]) + chunk(b"IDAT", compressed[2:]) + chunk(b"IEND", b""))


def wav(samples=b"\x01\x02" * 8):
    out = io.BytesIO()
    with wave.open(out, "wb") as w:
        w.setparams((1, 2, 44100, 0, "NONE", ""))
        w.writeframes(samples)
    return out.getvalue()


def binary_manifest(utf8):
    # ResXMLTree with typed name attributes and a genuine ResStringPool.
    strings = ["manifest", "uses-permission", "name", "android.permission.READ_SMS",
               "application", "service", "sample." + "A" * 140]
    offsets, body = b"", b""
    for text in strings:
        offsets += struct.pack("<I", len(body))
        n = len(text)
        if utf8:
            length = bytes([n]) if n < 128 else bytes([0x80, n])
            body += length * 2 + text.encode() + b"\0"
        else:
            body += struct.pack("<H", n) + text.encode("utf-16le") + b"\0\0"
    body += b"\0" * (-len(body) % 4)
    start = 28 + len(offsets)
    pool = struct.pack("<HH6I", 1, 28, start + len(body), len(strings), 0,
                       256 if utf8 else 0, start, 0) + offsets + body
    null = 0xffffffff

    def node(tag, children=b"", attr=None):
        attribute = b"" if attr is None else struct.pack("<IIIHBBI", null, 2, attr, 8, 0, 3, attr)
        opening = struct.pack("<HH5I6H", 0x102, 16, 36 + len(attribute), 1, null, null,
                              tag, 20, 20, int(bool(attribute)), 0, 0, 0)
        closing = struct.pack("<HH5I", 0x103, 16, 24, 1, null, null, tag)
        return opening + attribute + children + closing

    xml = pool + node(0, node(1, attr=3) + node(4, node(5, attr=6)))
    return struct.pack("<HHI", 3, 8, 8 + len(xml)) + xml


class QuarantineTest(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name).resolve()
        self.apk = self.root / "sample.apk"
        self.report = self.root / "audit.json"
        self.approvals = self.root / "approve.json"
        self.output = self.root / "selected"

    def pack(self, items, method=zipfile.ZIP_DEFLATED):
        with zipfile.ZipFile(self.apk, "w", compression=method) as archive:
            archive.comment = b"evidence"
            for name, data in items:
                archive.writestr(name, data)

    def scan(self):
        audit(self.apk, self.report)
        doc = json.loads(self.report.read_text(encoding="utf-8"))
        self.assertEqual(sha(self.apk.read_bytes()), doc["sha256"])
        return {row["path"]: row for row in doc["entries"]}

    def approve(self, *items):
        doc = {"sha256": sha(self.apk.read_bytes()),
               "entries": [{"path": path, "sha256": sha(data)} for path, data in items]}
        self.approvals.write_text(json.dumps(doc), encoding="utf-8")
        return doc

    def rejected(self):
        with self.assertRaises((ValueError, OSError)):
            export(self.apk, self.approvals, self.output)
        self.assertFalse(self.output.exists())
        self.assertFalse(list(self.root.glob(".quarantine-*")))

    def test_audit_then_export_only_approved_original_bytes(self):
        items = [("assets/한글.png", png()), ("res/raw/click.wav", wav()),
                 ("assets/unused.png", png()), ("lib/x86/a.so", b"\x7fELF"),
                 ("AndroidManifest.xml", b'<uses-permission name="android.permission.INTERNET"/><service/>'),
                 ("assets/rules.js", b"function test() {}")]
        self.pack(items)
        source = self.apk.read_bytes()
        rows = self.scan()
        self.assertEqual(set(dict(items)), set(rows))
        for i, (name, data) in enumerate(items):
            self.assertEqual(sha(data), rows[name]["sha256"])
            self.assertEqual(len(data), rows[name]["bytes"])
            self.assertEqual("REVIEW" if i < 3 else "EXCLUDE", rows[name]["decision"])
        markers = rows["AndroidManifest.xml"]["markers"]
        self.assertIn("permission:android.permission.INTERNET", markers)
        self.assertIn("service:service", markers)
        self.approve(*items[:2])
        export(self.apk, self.approvals, self.output)
        saved = {p.relative_to(self.output).as_posix(): p.read_bytes()
                 for p in self.output.rglob("*") if p.is_file()}
        self.assertEqual(dict(items[:2]), saved)
        with self.assertRaises(FileExistsError):
            export(self.apk, self.approvals, self.output)
        with self.assertRaises(FileExistsError):
            audit(self.apk, self.apk)
        self.assertEqual(source, self.apk.read_bytes())

    def test_multiblock_png_and_utf16_text(self):
        # Scanline boundaries fall inside, and across, 64 KiB decompression blocks.
        header = struct.pack(">IIBBBBB", 1024, 24, 16, 6, 0, 0, 0)
        rows = b"".join(bytes([i % 5]) + b"\x01\x02" * 4096 for i in range(24))
        image = (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", header)
                 + chunk(b"IDAT", zlib.compress(rows)) + chunk(b"IEND", b""))
        item = ("res/drawable/rgba.png", image)
        text = (" " * 40000 + "android.permission.CAMERA").encode("utf-16")
        self.pack([("res/", b""), item, ("assets/info", text)])
        rows = self.scan()
        self.assertIn("permission:android.permission.CAMERA", rows["assets/info"]["markers"])
        self.assertEqual("REVIEW", rows[item[0]]["decision"])
        self.approve(item)
        export(self.apk, self.approvals, self.output)
        self.assertEqual(image, (self.output / item[0]).read_bytes())

    def test_binary_xml_and_dex_markers_across_block_boundary(self):
        dex = (b"dex\n035\0".ljust(65530, b"\0") + b"DexClassLoader\0"
               b"Lcom/google/firebase/analytics/FirebaseAnalytics;\0")
        for utf8 in (False, True):
            with self.subTest(utf8=utf8):
                self.pack([("AndroidManifest.xml", binary_manifest(utf8)),
                           ("classes2.dex", dex)], zipfile.ZIP_STORED)
                rows = self.scan()
                markers = rows["AndroidManifest.xml"]["markers"]
                self.assertIn("manifest:axml", markers)
                self.assertIn("permission:android.permission.READ_SMS", markers)
                self.assertIn("service:service", markers)
                self.assertIn("tracking:firebase", rows["classes2.dex"]["markers"])
                self.assertIn("dynamic-loading:dexclassloader", rows["classes2.dex"]["markers"])
                self.report.unlink()
        self.pack([("AndroidManifest.xml", b"\x03\0\x08\0\x10")])
        self.assertIn("manifest:malformed-axml", self.scan()["AndroidManifest.xml"]["markers"])

    def test_exclusions_survive_explicit_approval(self):
        invalid = [("assets/x.dex", png()), ("META-INF/image.png", png()),
                   ("assets/b.bin", wav()), ("assets/c.png", b"dex\n035\0"),
                   ("assets/d.png", png() + b"tail"), ("assets/e.png", png()[:-1] + b"\0"),
                   ("assets/f.png", png(b"\x05abc")), ("assets/g.png", png(width=8193)),
                   ("assets/h.png", png(extra=chunk(b"tEXt", b"x\0extra"))),
                   ("assets/i.png", png(suffix=zlib.compress(b"x"))),
                   ("assets/j.png", png(b"\0" * 200000)), ("assets/k.png", png(b"\0ab")),
                   ("assets/l.wav", wav() + b"xxxx"), ("assets/m.wav", wav(b"<script>")),
                   ("assets/n.wav", wav().replace(b"data", b"JUNK")),
                   ("assets/o.wav", wav()[:20] + b"\x03\0" + wav()[22:])]
        self.pack(invalid)
        rows = self.scan()
        for item in invalid:
            with self.subTest(path=item[0]):
                self.assertEqual("EXCLUDE", rows[item[0]]["decision"])
                self.approve(item)
                self.rejected()

    def test_approval_validation_and_late_rollback(self):
        first, last = ("assets/ok.png", png()), ("assets/click.wav", wav())
        self.pack([first, last])
        doc = self.approve(first)
        valid = json.dumps(doc)
        bad = [{"sha256": doc["sha256"], "entries": []}, dict(doc, allow=True),
               dict(doc, entries=[dict(doc["entries"][0], path=None)]),
               dict(doc, entries=[dict(doc["entries"][0], sha256=True)]), None]
        audit(self.apk, self.report)
        for text in [json.dumps(d) for d in bad] + [
            self.report.read_text(encoding="utf-8"), valid + " {}", "0", "NaN",
            valid.replace('"path":', '"path":"other","path":'),
            valid.replace('"entries":', '"entries":[],"entries":'),
        ]:
            with self.subTest(document=text[:60]):
                self.approvals.write_text(text, encoding="utf-8")
                self.rejected()
        for second in (first, ("assets/missing.png", png()), (last[0], b"other")):
            self.approve(first, second)
            self.rejected()
        self.approve(first)
        self.pack([first, ("assets/extra", b"change only unapproved data")])
        self.rejected()

    def test_traversal_aliases_and_links(self):
        def link():
            entry = zipfile.ZipInfo("assets/link.png")
            entry.create_system = 3
            entry.external_attr = (stat.S_IFLNK | 0o777) << 16
            return entry

        for i, names in enumerate((["../escaped.png"], ["assets/../../escaped.png"], ["/abs"],
                      ["C:/x"], ["assets/trick.png:stream"],
                      ["assets/AUX.png"], ["assets/a./x.png"], ["assets//x.png"],
                      ["assets/hi.png", "assets/HI.png"], ["assets/a", "assets/a/x"],
                      ["assets/é.png", "assets/e\u0301.png"], [link()])):
            with self.subTest(names=names):
                self.pack([(name, png()) for name in names])
                report = self.root / f"audit-{i}.json"
                with self.assertRaises(ValueError):
                    audit(self.apk, report)
                self.assertFalse(report.exists())
        self.assertFalse((self.root / "escaped.png").exists())

    def test_raw_zip_names_are_not_silently_normalized(self):
        # Windows ZipInfo normalizes separators and truncates at NUL on write.
        self.pack([("assets/x.png", png()), ("assets/y.png", png())])
        original = self.apk.read_bytes()
        self.assertEqual(2, original.count(b"assets/x.png"))
        for name in (b"assets\\x.png", b"assets\0x.png", b"assets/y.png"):
            with self.subTest(name=name):
                self.apk.write_bytes(original.replace(b"assets/x.png", name))
                self.approve(("assets/y.png", png()))
                self.rejected()
                with self.assertRaises(ValueError):
                    audit(self.apk, self.report)

    def test_existing_destination_and_parent_link(self):
        item = ("assets/a.wav", wav())
        self.pack([item])
        self.approve(item)
        self.output.mkdir()
        sentinel = self.output / "keep"
        sentinel.write_bytes(b"keep")
        with self.assertRaises(FileExistsError):
            export(self.apk, self.approvals, self.output)
        self.assertEqual(b"keep", sentinel.read_bytes())
        alias = self.root / "alias"
        try:
            alias.symlink_to(self.output, target_is_directory=True)
        except OSError as exc:
            if getattr(exc, "winerror", 0) != 1314:
                raise
            # A Windows directory junction does not require symlink privilege.
            import _winapi
            _winapi.CreateJunction(str(self.output), str(alias))
        with self.assertRaises(ValueError):
            export(self.apk, self.approvals, alias / "new")
        self.assertFalse((self.output / "new").exists())

    def test_zip_bombs_and_forged_sizes_or_crc(self):
        self.pack([("assets/bomb", b"\0" * (2 << 20))])
        with self.assertRaisesRegex(ValueError, "expansion"):
            audit(self.apk, self.report)
        item = ("assets/ok.png", png())
        self.pack([item, ("assets/last", b"last " * 100)])
        original = self.apk.read_bytes()
        local, central = original.rindex(b"PK\x03\x04"), original.rindex(b"PK\x01\x02")
        for loc, cen, value in [(22, 24, 1), (14, 16, 12345)]:
            damaged = bytearray(original)
            struct.pack_into("<I", damaged, local + loc, value)
            struct.pack_into("<I", damaged, central + cen, value)
            self.apk.write_bytes(damaged)
            self.approve(item)
            self.rejected()
            with self.assertRaises(ValueError):
                audit(self.apk, self.report)
            self.assertFalse(self.report.exists())

    def test_streaming_zip_data_descriptor_and_signing_block(self):
        class NonSeekable(io.BytesIO):
            def seek(self, *args):
                raise io.UnsupportedOperation()

        stream = NonSeekable()
        item = ("assets/pic.png", png())
        with zipfile.ZipFile(stream, "w", zipfile.ZIP_DEFLATED) as z:
            z.writestr(*item)
        apk = bytearray(stream.getvalue())
        self.assertIn(b"PK\x07\x08", apk)
        offset = apk.index(b"PK\x01\x02")
        block = struct.pack("<QQ16s", 24, 24, b"APK Sig Block 42")
        apk[offset:offset] = block
        struct.pack_into("<I", apk, apk.index(b"PK\x05\x06") + 16, offset + len(block))
        self.apk.write_bytes(apk)
        self.assertEqual("PNG", self.scan()[item[0]]["reason"])
        self.approve(item)
        export(self.apk, self.approvals, self.output)
        self.assertEqual(item[1], (self.output / item[0]).read_bytes())
        self.report.unlink()
        apk[offset] ^= 1
        self.apk.write_bytes(apk)
        with self.assertRaisesRegex(ValueError, "signing block"):
            audit(self.apk, self.report)
        self.assertFalse(self.report.exists())
