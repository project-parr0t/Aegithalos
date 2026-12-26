import tempfile
import unittest
from pathlib import Path

from aegithalos.capture import record
from aegithalos.workspace import init, register, write, digest, read


class CaptureTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.original = self.root / "source.json"
        self.port = self.root / "build.zip"
        self.port.write_bytes(b"test-port")
        file = self.root / "fixture"
        file.write_bytes(b"test-source")
        write(self.original, dict(title="timing", version="demo", engine="fixture",
                                  parts=[dict(file=file.name, sha256=digest(file))]))
        register(init(self.root, "no"), self.original, "manifest")

    def test_record_and_replay_have_distinct_receipts(self):
        ids = set()
        for side, build in [("original", self.original), ("pc", self.port), ("pc", self.port)]:
            with record(self.root, side, build, "tap", "7", "dev") as (observe, data):
                observe(0, "NONE", {"score": 0}, [], [])
                observe(1, "TAP", {"score": 1}, ["gain"], ["tap"])
                self.assertFalse(data)
            receipt = read(self.root / data["receipt"])
            self.assertEqual(receipt["traceSha256"], digest(self.root / data["file"]))
            self.assertEqual(receipt["buildSha256"], digest(build))
            self.assertNotIn(receipt["captureId"], ids)
            ids.add(receipt["captureId"])

    def test_missing_tick_produces_no_receipt(self):
        with self.assertRaises(ValueError):
            with record(self.root, "pc", self.port, "tap", "7", "dev") as (observe, data):
                observe(0, "NONE", {"score": 0}, [], [])
                observe(2, "TAP", {"score": 1}, ["gain"], ["tap"])
        self.assertFalse(data)
        self.assertEqual(list((self.root / "captures").glob("*.json")), [])
