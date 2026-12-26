import hashlib
import json
import os
from pathlib import Path
from struct import pack_into
import subprocess
import tempfile
import unittest
from unittest.mock import Mock, patch

from aegithalos import ghidra_headless as ghidra


def tiny_elf():
    """A data-only fixture builder. Two x86-64 functions return 42 and 7."""
    image = bytearray(512)
    names = b"\0.text\0.symtab\0.strtab\0answer\0seven\0"
    # ELF64 shared object, one RX segment, no entry point or dependencies.
    pack_into("<16sHHIQQQIHHHHHH", image, 0, b"\x7fELF\x02\x01\x01",
              3, 62, 1, 0, 64, 256, 0, 64, 56, 1, 64, 4, 3)
    pack_into("<IIQQQQQQ", image, 64, 1, 5, 0, 0, 0, 140, 140, 4096)
    for i, (name, value) in enumerate([(b"answer", 42), (b"seven", 7)]):
        address = 128 + 6 * i
        pack_into("<BIB", image, address, 0xB8, value, 0xC3)  # mov eax, imm32 / ret
        pack_into("<IBBHQQ", image, 168 + 24 * i, names.index(name), 0x12, 0, 1, address, 6)
    image[216:216 + len(names)] = names
    section = "<IIQQQQIIQQ"
    pack_into(section, image, 320, names.index(b".text"), 1, 6, 128, 128, 12, 0, 0, 1, 0)
    pack_into(section, image, 384, names.index(b".symtab"), 2, 0, 0, 144, 72, 3, 1, 8, 24)
    pack_into(section, image, 448, names.index(b".strtab"), 3, 0, 0, 216, len(names), 0, 0, 1, 0)
    return bytes(image)


class GhidraTest(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        self.source = self.root / "tiny fixture.so"
        self.source.write_bytes(tiny_elf())
        self.output = self.root / "decompiled"

    def install_layout(self):
        # Only for exercising preflight and subprocess failures without a JVM.
        for file in ("Ghidra/application.properties", "support/launch.properties",
                     "Ghidra/Features/PyGhidra/lib/PyGhidra.jar"):
            target = self.root / file
            target.parent.mkdir(parents=True)
            target.touch()

    @patch("aegithalos.ghidra_headless.subprocess.Popen")
    def test_preflight_never_reuses_output(self, create):
        with self.assertRaises(ValueError):
            ghidra.decompile(self.root, self.source, self.output)
        self.install_layout()
        empty = self.root / "empty"
        empty.touch()
        with self.assertRaises(ValueError):
            ghidra.decompile(self.root, empty, self.output)
        self.assertFalse(self.output.exists())
        self.output.mkdir()
        sentinel = self.output / "functions.c"
        sentinel.write_bytes(b"previous run")
        with self.assertRaises(FileExistsError):
            ghidra.decompile(self.root, self.source, self.output)
        self.assertEqual(sentinel.read_bytes(), b"previous run")
        create.assert_not_called()

    @patch("aegithalos.ghidra_headless.subprocess.Popen")
    def test_worker_failure_and_missing_inventory(self, create):
        self.install_layout()
        worker = create.return_value.__enter__.return_value
        worker.wait.return_value = 12
        with self.assertRaisesRegex(ValueError, "exited with 12"):
            ghidra.decompile(self.root, self.source, self.output)
        worker.wait.return_value = 0
        with self.assertRaises(FileNotFoundError):
            ghidra.decompile(self.root, self.source, self.root / "missing")
        worker.wait.side_effect = subprocess.TimeoutExpired("worker", 1)
        with patch.object(ghidra, "_stop") as stop, self.assertRaisesRegex(ValueError, "exceeded"):
            ghidra.decompile(self.root, self.source, self.root / "timeout")
        stop.assert_called_once_with(worker)

    def test_uninitialized_external_references_are_not_executable_functions(self):
        program, decompiler = Mock(), Mock()
        items = [Mock() for _ in range(3)]
        program.getFunctionManager.return_value.getFunctions.return_value = items
        blocks = []
        for index, (external, initialized) in enumerate([(True, False), (True, True), (False, False)]):
            items[index].getName.return_value = "same_name"
            items[index].getEntryPoint.return_value = index
            block = Mock()
            block.isExternalBlock.return_value = external
            block.isInitialized.return_value = initialized
            blocks.append(block)
        program.getMemory.return_value.getBlock.side_effect = blocks
        decompiler.decompileFunction.return_value = None
        self.output.mkdir()
        result = ghidra._export(program, decompiler, None, self.output)
        self.assertEqual([r["address"] for r in result["externalReferences"]], ["0"])
        self.assertEqual([r["address"] for r in result["functions"]], ["1", "2"])
        self.assertTrue(all(r["error"] for r in result["functions"]))
        self.assertEqual(decompiler.decompileFunction.call_count, 2)

    def test_per_function_errors_preserve_later_success(self):
        program, decompiler = Mock(), Mock()
        timeout, empty, success = Mock(), Mock(), Mock()
        timeout.isTimedOut.return_value = True
        for result, code in ((empty, " "), (success, "int ok(void) { return 7; }")):
            result.isTimedOut.return_value = False
            result.decompileCompleted.return_value = True
            result.getErrorMessage.return_value = ""
            result.getDecompiledFunction.return_value.getC.return_value = code
        results = [None, timeout, RuntimeError("unavailable"), empty, success]
        functions = [Mock() for _ in results]
        program.getFunctionManager.return_value.getFunctions.return_value = functions
        decompiler.decompileFunction.side_effect = results
        self.output.mkdir()
        rows = ghidra._export(program, decompiler, None, self.output)["functions"]
        self.assertEqual([row["error"] for row in rows], [
            "No decompiler result", "Function timed out", "unavailable", "No C output", None,
        ])
        self.assertEqual(rows[-1]["offset"], 0)
        self.assertIn(b"return 7;", (self.output / "functions.c").read_bytes())

    def test_empty_partial_and_truncated_are_not_success(self):
        self.output.mkdir()
        (self.output / "functions.c").write_bytes(b"abc")
        good = dict(offset=0, size=3, error=None)
        for rows in ([], [good, {"error": "failed"}], [dict(good, size=4)], [dict(good, offset=1)]):
            with self.subTest(rows=rows):
                data = json.dumps({"functions": rows})
                (self.output / "inventory.json").write_text(data, encoding="utf-8")
                with self.assertRaises(ValueError):
                    ghidra._check_output(self.output)

    @unittest.skipUnless(os.getenv("AEGITHALOS_GHIDRA_INSTALL"), "Requires a local Ghidra install")
    def test_real_headless(self):
        install = Path(os.environ["AEGITHALOS_GHIDRA_INSTALL"])
        self.assertIsNone(ghidra.decompile(install, self.source, self.output))
        self.assertEqual(self.source.read_bytes(), tiny_elf())
        data = json.loads((self.output / "inventory.json").read_text(encoding="utf-8"))
        self.assertEqual(data["sha256"], hashlib.sha256(tiny_elf()).hexdigest())
        self.assertEqual([row["name"] for row in data["functions"]], ["answer", "seven"])
        source = (self.output / "functions.c").read_bytes()
        for row, value in zip(data["functions"], [r"(?:42|0x2a)", r"(?:7|0x7)"]):
            self.assertIsNone(row["error"])
            start = row["offset"]
            code = source[start:start + row["size"]].decode("utf-8")
            self.assertIn(row["name"], code)
            self.assertRegex(code, rf"return\s+{value};")

    @unittest.skipUnless(os.getenv("AEGITHALOS_GHIDRA_INSTALL"), "Requires a local Ghidra install")
    def test_real_partial_control_flow(self):
        install = Path(os.environ["AEGITHALOS_GHIDRA_INSTALL"])
        # Six NOPs fall off the mapped segment. Ghidra still returns a C body.
        data = bytearray(tiny_elf())
        data[134:140] = b"\x90" * 6
        self.source.write_bytes(data)
        with self.assertRaisesRegex(ValueError, "Incomplete"):
            ghidra.decompile(install, self.source, self.output)
        report = json.loads((self.output / "inventory.json").read_text(encoding="utf-8"))
        first, second = report["functions"]
        self.assertIsNone(first["error"])
        self.assertIn("halt_baddata", second["error"])
        self.assertIsNone(second["offset"])
        self.assertEqual(second["size"], 0)
        code = (self.output / "functions.c").read_text(encoding="utf-8")
        self.assertIn("answer", code)
        self.assertNotIn("seven", code)
