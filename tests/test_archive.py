import io
import json
import tempfile
import unittest
from http.client import HTTPResponse
from pathlib import Path
from unittest.mock import Mock, patch
from urllib.parse import parse_qsl, urlsplit

from aegithalos.archive import search
from aegithalos.discovery import catalog


def page(*docs):
    return json.dumps({"response": {"docs": docs}}, ensure_ascii=False).encode()


class ArchiveSearchTest(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.index = Path(folder.name) / "private-output.jsonl"
        transport = patch("aegithalos.archive.HTTPSConnection")
        self.connect = transport.start()
        self.addCleanup(transport.stop)
        self.conn = self.connect.return_value

    def reply(self, body, status=200, content_type="application/json", headers=""):
        # Let the standard HTTP parser handle the wire format without going online.
        head = f"HTTP/1.1 {status} Test\r\nContent-Type: {content_type}\r\n{headers}\r\n"
        sock = Mock()
        sock.makefile.return_value = io.BytesIO(head.encode() + body)
        response = HTTPResponse(sock)
        response.begin()
        self.addCleanup(response.close)
        self.conn.getresponse.return_value = response

    def test_fixed_endpoint_and_quoted_phrase(self):
        self.reply(page())
        search('별 "2" \\ &page=9#x', 3, self.index)
        self.connect.assert_called_once_with("archive.org", timeout=8)
        self.conn.request.assert_called_once()
        args, kwargs = self.conn.request.call_args
        self.assertEqual(args[0], "GET")
        self.assertEqual(len(args), 2)
        self.assertEqual(kwargs, {"headers": {"Accept": "application/json"}})
        url = urlsplit(args[1])
        self.assertEqual((url.scheme, url.netloc, url.path, url.fragment), ("", "", "/advancedsearch.php", ""))
        phrase = r'별 \"2\" \\ &page=9#x'
        self.assertEqual(parse_qsl(url.query), [
            ("q", f'mediatype:software AND (title:"{phrase}" OR subject:"{phrase}")'),
            ("fl[]", "identifier"), ("fl[]", "title"), ("sort[]", "identifier asc"),
            ("rows", "25"), ("page", "3"), ("output", "json"),
        ])
        self.assertEqual(self.index.read_bytes(), b"")

    def test_metadata_only_and_identifier_fallback(self):
        title = '테스트 🌙 "둘" / 日本語\r\nA\\B\t& <태그>'
        self.reply(page(
            {"identifier": "Ab_1.0-x", "title": title, "url": "https://example.invalid/", "version": "1"},
            {"identifier": "missing"}, {"identifier": "blank", "title": " \t"},
            {"identifier": "null", "title": None},
        ), content_type="application/json; charset=utf-8")
        search("테스트", 1, self.index)
        lines = self.index.read_bytes().split(b"\n")
        self.assertEqual(lines.pop(), b"")
        expected = [
            {"title": text, "url": "https://archive.org/details/" + identifier}
            for text, identifier in [
                (title, "Ab_1.0-x"), ("missing", "missing"), ("blank", "blank"), ("null", "null")
            ]
        ]
        self.assertEqual([json.loads(line.decode()) for line in lines], expected)
        report = self.index.with_suffix(".json")
        catalog(self.index, "", report)
        result = json.loads(report.read_bytes())
        self.assertEqual(result["issues"], [])
        self.assertEqual(result["candidates"], [dict(row, line=i) for i, row in enumerate(expected, 1)])
        self.conn.request.assert_called_once()

    def test_rejects_invalid_arguments_and_existing_file_before_network(self):
        for query, number in [("", 1), ("   ", 1), ("\nX", 1), ("a" * 201, 1), ("x", 0), ("x", True)]:
            with self.subTest(query=query, number=number), self.assertRaises(ValueError):
                search(query, number, self.index)
        self.index.write_bytes(b"keep")
        with self.assertRaises(FileExistsError):
            search("test", 1, self.index)
        self.assertEqual(self.index.read_bytes(), b"keep")
        self.connect.assert_not_called()

    def test_redirect_and_http_errors_are_terminal(self):
        for status in (302, 429):
            self.reply(page(), status=status, headers="Location: https://example.invalid/\r\n")
            with self.subTest(status=status), self.assertRaisesRegex(OSError, str(status)):
                search("test", 1, self.index)
        self.assertEqual(self.conn.request.call_count, 2)
        self.assertEqual(self.conn.close.call_count, 2)
        self.assertFalse(self.index.exists())

    def test_no_partial_catalog_on_invalid_response(self):
        good = {"identifier": "valid"}
        cases = [
            b"", b"\xff", b'{"response":', b'{"error":"failed","response":{"docs":[]}}',
            b'{"response":{"docs":[],"docs":[]}}', b'{"response":{"docs":{}}}', page() + b"{}",
            page(good, {}), page(good, {"identifier": "../bad"}), page({"identifier": "x?q=1"}),
            page({"identifier": "x" * 101}), page(*([good] * 26)), page({"identifier": "ok", "title": "한" * 22000}),
        ]
        for i, body in enumerate(cases):
            self.reply(body)
            with self.subTest(case=i), self.assertRaises(ValueError):
                search("test", 1, self.index)
            self.assertFalse(self.index.exists())

    def test_rejects_search_errors_even_with_a_docs_array(self):
        for body in (
            b'{"responseHeader":{"status":1},"response":{"docs":[]}}',
            b'{"response":{"numFound":NaN,"docs":[]}}',
        ):
            with self.subTest(body=body):
                self.reply(body)
                index = self.index.with_name(f"case-{len(body)}.jsonl")
                with self.assertRaises(ValueError):
                    search("test", 1, index)
                self.assertFalse(index.exists())

    def test_response_limit_includes_chunked_bodies(self):
        full = page().ljust(256 * 1024)
        self.reply(full)
        search("test", 1, self.index)
        self.assertEqual(self.index.read_bytes(), b"")
        oversized = full + b" "
        wire = b"%x\r\n" % len(oversized) + oversized + b"\r\n0\r\n\r\n"
        self.reply(wire, headers="Transfer-Encoding: chunked\r\n")
        other = self.index.with_name("oversized.jsonl")
        with self.assertRaisesRegex(ValueError, "256 KiB"):
            search("test", 1, other)
        self.assertFalse(other.exists())

    def test_truncation_wrong_media_type_and_deadline(self):
        self.reply(page(), headers="Content-Length: 999\r\n")
        with self.assertRaises(OSError):
            search("test", 1, self.index)
        self.reply(page(), content_type="text/html")
        with self.assertRaises(ValueError):
            search("test", 1, self.index)
        self.reply(page())
        with patch("aegithalos.archive.monotonic", side_effect=[0, 21]), self.assertRaises(TimeoutError):
            search("test", 1, self.index)
        self.assertFalse(self.index.exists())
