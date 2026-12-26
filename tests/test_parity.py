import json
import tempfile
import unittest
from decimal import Decimal, localcontext
from pathlib import Path

from aegithalos.parity import compare


ZERO = '{"tick":0,"input":"NONE","state":{"x":1},"events":[],"coverage":[]}\n'
ONE = ('{"tick":1,"input":"RIGHT","state":{"a/b~":[{"x":2},null],"on":true},'
       '"events":["이동","hit","hit"],"coverage":["move","hit"]}\n')
TWO = '{"tick":2,"input":"STOP","state":{"x":3},"events":[],"coverage":["hit","stop"]}\n'
TRACE = ZERO + ONE + TWO


class ParityTest(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        root = Path(temp.name)
        self.source = root / "source.jsonl"
        self.pc = root / "pc.jsonl"
        self.output = root / "reports" / "comparison.json"

    def check(self, source, pc, expected):
        for file, data in ((self.source, source), (self.pc, pc)):
            file.write_bytes(data.encode("utf-8") if isinstance(data, str) else data)
        result = compare(self.source, self.pc, self.output)
        report = json.loads(self.output.read_text(encoding="utf-8"), parse_float=Decimal)
        self.assertIs(result, expected, report)
        self.assertIs(report["matched"], result)
        self.assertIs(type(report["ticks"]), int)
        self.assertIsInstance(report["coverage"], list)
        self.assertIsInstance(report["differences"], list)
        self.assertEqual(bool(report["differences"]), not expected)
        for diff in report["differences"]:
            self.assertIs(type(diff["tick"]), int)
            self.assertIsInstance(diff["field"], str)
            self.assertTrue(diff["reason"])
        return report

    def test_equivalent_objects_crlf_unicode_and_optional_final_newline(self):
        pc = (
            '{"state":{"x":1}, "coverage":[], "tick":0, "events":[], "input":"NONE"}\r\n'
            '{"input":"RIGHT","tick":1,"events":["이동","hit","hit"],'
            '"state":{"on":true,"a/b~":[{"x":2},null]},"coverage":["move","hit"]}\r\n'
            '{"tick":2,"input":"STOP","state":{"x":3},"events":[],"coverage":["hit","stop"]}'
        )
        result = self.check(TRACE, pc, True)
        self.assertEqual(result["ticks"], 3)
        self.assertEqual(result["coverage"], ["move", "hit", "stop"])
        minimal = ZERO + ZERO.replace('"tick":0', '"tick":1').replace('"x":1', '"x":false')
        self.assertEqual(self.check(minimal, minimal, True)["coverage"], [])

    def test_all_differences_across_ticks_and_source_only_coverage(self):
        pc = (
            '{"tick":0,"input":"RIGHT","state":{"x":1},"events":[],"coverage":[]}\n'
            '{"tick":1,"input":"NONE","state":{"a/b~":[{"x":9}],"extra":null},'
            '"events":["hit","이동"],"coverage":["other","hit"]}\n'
            '{"tick":2,"input":"STOP","state":{"x":3},"events":["late"],"coverage":["hit","stop"]}\n'
        )
        result = self.check(TRACE, pc, False)
        self.assertEqual(result["coverage"], ["move", "hit", "stop"])
        self.assertEqual(result["ticks"], 3)
        diffs = {(d["tick"], d["field"]): d for d in result["differences"]}
        self.assertEqual(len(result["differences"]), 11)
        self.assertEqual(diffs[0, "/input"]["pc"], "RIGHT")
        self.assertEqual(diffs[1, "/input"]["pc"], "NONE")
        nested = diffs[1, "/state/a~1b~0/0/x"]
        self.assertEqual((nested["source"], nested["pc"]), (2, 9))
        self.assertIsNone(diffs[1, "/state/a~1b~0/1"]["source"])
        self.assertNotIn("pc", diffs[1, "/state/a~1b~0/1"])
        self.assertNotIn("pc", diffs[1, "/state/on"])
        self.assertIsNone(diffs[1, "/state/extra"]["pc"])
        self.assertEqual(diffs[1, "/events/0"]["pc"], "hit")
        self.assertEqual(diffs[1, "/events/1"]["pc"], "이동")
        self.assertNotIn("pc", diffs[1, "/events/2"])
        self.assertEqual(diffs[1, "/coverage/0"]["pc"], "other")
        self.assertEqual(diffs[2, "/events/0"]["pc"], "late")

    def test_isolated_middle_tick_reordering_and_type_changes(self):
        for before, after in (
            ('"이동","hit"', '"hit","이동"'), ('{"x":2},null', 'null,{"x":2}'),
            ('"move","hit"', '"hit","move"'), ("RIGHT", "right"),
            ("true", '"true"'), ("true", "1"), ("true", "1.0"),
            ('"x":2', '"x":2.0'), ('"x":2', '"x":false'),
        ):
            with self.subTest(after=after):
                self.check(TRACE, TRACE.replace(before, after), False)

    def test_exact_numbers_and_missing_subtrees_in_report(self):
        left = '[900719925474099312345,0.100000000000000000001,{"n":1e-70,"whole":1e0}]'
        right = '[900719925474099312346,0.100000000000000000002]'
        with localcontext() as context:
            context.capitals = 0
            result = self.check(TRACE.replace('"x":1', '"x":' + left),
                                TRACE.replace('"x":1', '"x":' + right), False)
        diffs = result["differences"]
        self.assertEqual([d["source"] for d in diffs], json.loads(left, parse_float=Decimal))
        self.assertEqual([d["pc"] for d in diffs[:2]], json.loads(right, parse_float=Decimal))
        self.assertIsInstance(diffs[2]["source"]["whole"], Decimal)
        self.check(TRACE.replace('"x":1', '"x":1.00'), TRACE.replace('"x":1', '"x":1e0'), True)

    def test_shorter_or_longer_after_two_valid_frames(self):
        short = self.check(TRACE, ZERO + ONE, False)
        self.assertEqual(short["ticks"], 3)
        self.assertEqual(short["coverage"], ["move", "hit", "stop"])
        self.assertEqual(short["differences"][0]["source"], json.loads(TWO))
        extra = self.check(ZERO + ONE, TRACE, False)
        self.assertEqual(extra["ticks"], 2)
        self.assertEqual(extra["coverage"], ["move", "hit"])
        self.assertEqual(extra["differences"][0]["pc"], json.loads(TWO))
        self.check(TRACE, TRACE[:-2], False)

    def test_identical_invalid_traces_never_match(self):
        for bad in (
            "", ZERO, "\n" + TRACE, TRACE + "\n", TRACE + " \t\r\n", ZERO + "\t\n" + ONE,
            "\ufeff" + TRACE, "header\n" + TRACE, "null\n" + ONE, "[]\n" + ONE,
            ZERO.rstrip() + " {}\n" + ONE, ZERO + ONE + "{", ZERO + TWO, ONE + ZERO,
            ZERO + ZERO, ZERO + ONE + ONE, ZERO.replace(":0,", ":false,") + ONE,
            *(ZERO + ONE.replace(":1,", f":{tick},") for tick in ("1.0", "true", '"1"', "-1")),
            *(TRACE.replace('"x":1', f'"x":{n}') for n in ("NaN", "Infinity", "-Infinity", "01")),
            TRACE.replace('"tick":1', '"tick":1,"tick":1'),
            TRACE.replace('"x":2', '"x":2,"x":2'),
            TRACE.replace('"input":', '"unknown":'), TRACE.replace('"input":', '"extra":1,"input":'),
            *(TRACE.replace('"RIGHT"', value) for value in ('""', '" "', '42', '"a\tb"')),
            *(TRACE.replace('{"x":1}', state) for state in ("{}", "[]", 'null', '{"n":[{},null]}')),
            TRACE.replace('"events":[]', '"events":null'), TRACE.replace('"events":[]', '"events":[1]'),
            TRACE.replace('"coverage":[]', '"coverage":"move"'), TRACE.replace(',"coverage":[]', ''),
            *(TRACE.replace('"move","hit"', value) for value in ('"move","move"', 'null', '""')),
        ):
            with self.subTest(trace=bad):
                self.check(bad, bad, False)

    def test_malformed_utf8_and_schema_errors_identify_side_and_line(self):
        bad = ZERO.encode() + b"\xff\n" + TWO.encode()
        result = self.check(TRACE, bad, False)
        self.assertEqual(result["ticks"], 3)
        self.assertTrue(result["differences"][0]["reason"].startswith("pc line 2:"))
        self.assertEqual(result["differences"][0]["tick"], 1)
        result = self.check(TRACE.replace('"tick":1', '"tick":true'), TRACE, False)
        self.assertEqual(result["ticks"], 2)
        self.assertTrue(result["differences"][0]["reason"].startswith("source line 2:"))
        self.assertEqual(result["differences"][0]["field"], "/tick")
        result = self.check(TRACE + "\n", TRACE, False)
        self.assertEqual(result["ticks"], 3)
        self.assertTrue(result["differences"][0]["reason"].startswith("source line 4:"))

    def test_same_file_and_output_aliases_including_hard_links(self):
        self.check(TRACE, TRACE, True)
        alias = self.source.with_name("alias")
        alias.hardlink_to(self.source)
        for path in (self.source, alias):
            self.assertIs(compare(self.source, path, self.output), False)
            self.assertIs(json.loads(self.output.read_bytes())["matched"], False)
        for path in (self.source, alias, self.pc):
            with self.assertRaises(OSError):
                compare(self.source, self.pc, path)
        with self.assertRaises(FileNotFoundError):
            compare(self.source, self.pc.with_name("missing"), self.output)
        self.assertEqual(self.source.read_bytes(), TRACE.encode())
        self.assertEqual(self.pc.read_bytes(), TRACE.encode())
