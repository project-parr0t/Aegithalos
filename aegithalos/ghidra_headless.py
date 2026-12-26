"""Static native decompilation. Only the isolated worker imports PyGhidra."""
from contextlib import ExitStack, suppress
import json
import os
from pathlib import Path
import signal
import subprocess
import sys
import tempfile


_TIMEOUT = 1800
_MAX_BYTES = 512 * 1024 * 1024
_MAX_FUNCTIONS = 100_000


def decompile(install: Path, binary: Path, output: Path) -> None:
    """Write functions.c and inventory.json in a new directory or raise on gaps."""
    install = install.resolve(strict=True)
    binary = binary.resolve(strict=True)
    for file in ("Ghidra/application.properties", "support/launch.properties",
                 "Ghidra/Features/PyGhidra/lib/PyGhidra.jar"):
        if not (install / file).is_file():
            raise ValueError(f"Invalid Ghidra installation, missing {file}")
    if not binary.is_file() or not 0 < binary.stat().st_size <= _MAX_BYTES:
        raise ValueError("Expected a nonempty native file up to 512 MiB")
    output.mkdir(parents=True)
    command = [sys.executable, "-I", "-B", "-X", "utf8", str(Path(__file__).resolve()),
               str(install), str(binary), str(output.resolve())]
    with tempfile.TemporaryDirectory(prefix="ghidra-") as scratch:
        with subprocess.Popen(command, cwd=scratch, stdin=subprocess.DEVNULL,
                              stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                              start_new_session=os.name != "nt") as worker:
            try:
                status = worker.wait(timeout=_TIMEOUT)
            except subprocess.TimeoutExpired as exc:
                _stop(worker)
                raise ValueError(f"Ghidra exceeded {_TIMEOUT} seconds") from exc
            except KeyboardInterrupt:
                _stop(worker)
                raise
        if status:
            error = Path(scratch) / "error.txt"
            detail = error.read_text(encoding="utf-8") if error.is_file() else "worker terminated"
            raise ValueError(f"Ghidra exited with {status}: {detail}")
    _check_output(output)


def _stop(worker):
    # The JVM also starts Ghidra's native decompiler process.
    with suppress(OSError, subprocess.TimeoutExpired):
        if os.name == "nt":
            taskkill = Path(os.environ["SystemRoot"]) / "System32" / "taskkill.exe"
            subprocess.run([taskkill, "/T", "/F", "/PID", str(worker.pid)], timeout=10,
                           stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        else:
            os.killpg(worker.pid, signal.SIGKILL)
    worker.kill()


def _check_output(output):
    inventory = json.loads((output / "inventory.json").read_text(encoding="utf-8"))
    rows = inventory.get("functions") if isinstance(inventory, dict) else None
    if not isinstance(rows, list) or not rows:
        raise ValueError("Ghidra found no non-external functions")
    offset = 0
    for row in rows:
        if not isinstance(row, dict) or row.get("error", True) is not None:
            raise ValueError("Incomplete Ghidra decompilation, see inventory.json")
        size = row.get("size")
        if row.get("offset") != offset or type(size) is not int or size <= 0:
            raise ValueError("Invalid Ghidra function range")
        offset += size
    if (output / "functions.c").stat().st_size != offset:
        raise ValueError("Ghidra C output and inventory disagree")


def _function(decompiler, function, monitor):
    result = decompiler.decompileFunction(function, 30, monitor)
    if result is None:
        raise ValueError("No decompiler result")
    if result.isTimedOut():
        raise ValueError("Function timed out")
    message = (result.getErrorMessage() or "").strip()[:1024]
    if not result.decompileCompleted():
        raise ValueError(message or "Decompilation failed")
    body = result.getDecompiledFunction()
    code = body.getC() if body is not None else None
    if not code or not code.strip():
        raise ValueError(message or "No C output")
    # Ghidra can report completion even when it had to truncate control flow.
    # Inspect operator tokens so real symbol names and string literals are safe.
    if "halt_" in code:
        from ghidra.app.decompiler import ClangOpToken

        for token in result.getCCodeMarkup().tokenIterator(True):
            if isinstance(token, ClangOpToken) and token.getText() in (
                    "halt_baddata", "halt_unimplemented", "halt_missing"):
                raise ValueError(f"Truncated control flow ({token.getText()})")
    return (code.strip().replace("\r\n", "\n") + "\n\n").encode("utf-8"), message


def _export(program, decompiler, monitor, output):
    rows, imports = [], []
    memory = program.getMemory()
    with (output / "functions.c").open("xb") as stream:
        for function in program.getFunctionManager().getFunctions(True):
            if len(rows) + len(imports) >= _MAX_FUNCTIONS:
                raise ValueError("Ghidra function limit exceeded")
            row = dict(name=str(function.getName()), address=str(function.getEntryPoint()),
                       offset=None, size=0, error=None)
            # The ELF loader can allocate synthetic addresses for unresolved imports.
            # Real executable thunks still have bytes and must be decompiled.
            block = memory.getBlock(function.getEntryPoint())
            if block is not None and block.isExternalBlock() and not block.isInitialized():
                imports.append(dict(name=row["name"], address=row["address"], block=str(block.getName())))
                continue
            rows.append(row)
            try:
                code, warning = _function(decompiler, function, monitor)
            except Exception as exc:  # JPype exceptions vary by language and failure.
                row["error"] = str(exc)[:1024] or type(exc).__name__
                continue
            if stream.tell() + len(code) > _MAX_BYTES:
                raise ValueError("Ghidra C output limit exceeded")
            row.update(offset=stream.tell(), size=len(code))
            if warning:
                row["warning"] = warning
            stream.write(code)
    return dict(sha256=program.getExecutableSHA256(), language=str(program.getLanguageID()),
                functions=rows, externalReferences=imports)


def _worker(install, binary, output):
    import pyghidra

    scratch = Path.cwd()
    launcher = pyghidra.HeadlessPyGhidraLauncher(install_dir=install)
    launcher.add_vmargs("-Xmx2g", "-Djava.awt.headless=true", f"-Duser.home={scratch}",
                        f"-Djava.io.tmpdir={scratch}", f"-Dapplication.tempdir={scratch}",
                        f"-Dapplication.cachedir={scratch}", f"-Dapplication.settingsdir={scratch}")
    launcher.start()

    from ghidra.app.decompiler import DecompInterface
    from ghidra.app.util.opinion import ElfLoader, MachoLoader, PeLoader
    from java.lang import Object
    from java.util import ArrayList

    loaders = ArrayList()
    for kind in (ElfLoader, MachoLoader, PeLoader):
        loaders.add(kind.class_)
    loader = pyghidra.program_loader().source(str(binary)).loaders(loaders)
    with ExitStack() as cleanup:
        loaded = cleanup.enter_context(loader.load())
        consumer = Object()
        program = loaded.getPrimaryDomainObject(consumer)
        cleanup.callback(program.release, consumer)
        analysis_log = pyghidra.analyze(program)
        decompiler = DecompInterface()
        cleanup.callback(decompiler.dispose)
        if not decompiler.openProgram(program):
            raise ValueError(decompiler.getLastMessage() or "Could not open decompiler")
        inventory = _export(program, decompiler, pyghidra.task_monitor(), output)
        if analysis_log:
            inventory["analysisLog"] = analysis_log[:16384]
    with (output / "inventory.json").open("x", encoding="utf-8", newline="\n") as stream:
        json.dump(inventory, stream, ensure_ascii=False, indent=2)
        stream.write("\n")


if __name__ == "__main__":
    try:
        _worker(*map(Path, sys.argv[1:]))
    except Exception as error:
        with Path("error.txt").open("x", encoding="utf-8") as log:
            log.write(f"{type(error).__name__}: {str(error)[:2048]}")
        sys.exit(1)
