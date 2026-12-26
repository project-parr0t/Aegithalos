"""Static, digest-bound analysis. Never launch a source artifact."""
import os
from pathlib import Path
import re
import shutil
import subprocess
import tempfile
from uuid import uuid4
from zipfile import ZipFile

from .workspace import digest, fresh, read, require, write


def jadx(launcher, artifact, output):
    executable = launcher.resolve(strict=True)
    require(executable.name.lower() in {"jadx", "jadx.bat", "jadx.exe"}, "Use the trusted jadx CLI launcher")
    output.mkdir()
    command = [str(executable), "--no-res", "-d", str(output.resolve()), str(artifact.resolve())]
    if os.name == "nt" and executable.suffix.lower() == ".bat":
        require(not any(re.search(r'[&|<>^%!"()\r\n]', arg) for arg in command),
                "Move JADX and the case to simple paths for Windows batch launch")
    with (output / "jadx.log").open("xb") as log:
        status = subprocess.run(command, stdout=log, stderr=subprocess.STDOUT, timeout=1800)
    files = sorted((output / "sources").rglob("*.java"))
    rows = []
    for path in files:
        data = path.read_bytes()
        rows.append(dict(file=path.relative_to(output).as_posix(), sha256=digest(path),
                         unresolved=b"JADX ERROR:" in data or b"Method not decompiled:" in data))
    write(output / "index.json", dict(exit=status.returncode, sources=rows))
    require(not status.returncode and rows and not any(row["unresolved"] for row in rows),
            "JADX incomplete. See jadx.log and index.json")


def decompile(case, tool, source, install, member=None):
    key = case.identity()
    audit = read(case.root / "audit.json")
    current = digest(source)
    allowed = {p["sha256"] for p in audit["parts"]} if "parts" in audit else {key}
    require(current in allowed, "Input is not a registered source or component")
    suffix = Path(member or source).suffix.lower()
    if tool == "jadx":
        require(suffix in {".apk", ".dex", ".class", ".jar"}, "Expected APK, DEX, JAR or CLASS")
    else:
        require(suffix in {".so", ".dll", ".elf", ".exe", ".dylib"}, "Expected a native binary")
    expected = current
    if member:
        rows = [e for e in audit.get("entries", []) if e["path"] == member]
        require(len(rows) == 1 and suffix in {".so", ".dex"}, "Use a single audited DEX or SO member")
        expected = rows[0]["sha256"]
    task = case.root / "analysis" / f"{tool}-{uuid4().hex[:12]}"
    task.mkdir(parents=True)
    write(task / "request.json", dict(tool=tool, sourceSha256=key, artifactSha256=expected, member=member))
    print(task)
    try:
        with tempfile.TemporaryDirectory(dir=task) as tmp:
            # A fixed local filename also keeps untrusted member names out of the launcher.
            staged = Path(tmp) / ("subject" + suffix)
            if member:
                with ZipFile(source) as z, z.open(member) as data, staged.open("xb") as target:
                    shutil.copyfileobj(data, target)
            else:
                shutil.copyfile(source, staged)
            require(digest(staged) == expected, "Analysis input changed")
            output = fresh(task / "output")
            if tool == "jadx":
                jadx(install, staged, output)
            else:
                from .ghidra_headless import decompile as ghidra
                ghidra(install, staged, output)
    except Exception as exc:
        write(task / "result.json", dict(status="INCOMPLETE", reason=str(exc)))
        raise ValueError(f"Analysis incomplete in {task}: {exc}") from exc
    write(task / "result.json", dict(status="REVIEW_REQUIRED"))
