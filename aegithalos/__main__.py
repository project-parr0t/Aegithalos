"""Run from the distribution root with python -m aegithalos."""
import argparse
import os
import subprocess
import sys
from pathlib import Path

from . import archive, discovery, parity
from . import workspace as ws
from .cycle import Cycle, report_issue


def parser():
    cli = argparse.ArgumentParser(prog="python -m aegithalos", description="APK 탐색 및 게임 복구")
    commands = cli.add_subparsers(required=True, dest="cmd")

    def add(name, help_text, *paths):
        command = commands.add_parser(name, help=help_text)
        command.add_argument("case", type=Path)
        for path in paths:
            command.add_argument(path, type=Path)
        return command

    init = add("init", "첫 선택을 저장")
    init.add_argument("choice", nargs="?", choices=["yes", "no"])
    init.add_argument("skill", nargs="?")
    add("context", "이 작업과 하위 작업에 적용할 지침")
    for cmd, help_text in [("find", "로컬 APK 후보 검색"), ("catalog", "외부 메타데이터 목록 검색")]:
        add(cmd, help_text, "source", "output").add_argument("query", nargs="?", default="")
    online = add("archive", "Internet Archive 메타데이터 검색")
    online.add_argument("query")
    online.add_argument("page", type=int)
    online.add_argument("output", type=Path)
    add("audit", "APK 정적 검사", "source")
    add("register", "분할 파일 또는 다른 형식의 원본 명세 등록", "source")
    add("export", "명시적으로 승인한 자료만 분리", "source", "approvals")
    analysis = add("decompile", "JADX 또는 Ghidra 헤드리스 정적 분석")
    analysis.add_argument("tool", choices=["jadx", "ghidra"])
    analysis.add_argument("source", type=Path)
    analysis.add_argument("install", type=Path)
    analysis.add_argument("--member")
    add("plan", "병렬 작업 지시서와 증거 양식 생성")
    domain = add("domain", "게임별 추가 분야 등록")
    domain.add_argument("name")
    domain.add_argument("task")
    issue = add("issue", "사용자 보고를 회귀 검증 항목으로 등록")
    for key in ("domain", "id", "symptom"):
        issue.add_argument(key)
    add("new-port", "독립적인 Java 게임 구현 프로젝트 생성", "destination")
    add("play", "빌드된 예제 게임에서 입력 재생", "inputs", "output").add_argument("--show", action="store_true")
    add("compare", "두 독립 추적 파일 대조", "original", "pc", "output")
    add("verify", "전체 검증 한 회차와 다음 작업 생성", "source", "port")
    carry = add("continue-case", "이전 회차와 원본 의무를 유지해 작업을 이전합니다", "destination")
    carry.add_argument("--prior", type=Path, action="append", default=[])
    carry.add_argument("--skill", type=Path)
    gate = add("release", "독립 승인과 최신 증거를 확인하고 검증한 파일만 내보냅니다", "source", "port", "destination")
    gate.add_argument("--trust-hook", type=Path)
    return cli


def play(inputs, output, show):
    library = Path(__file__).resolve().parents[1] / "desktop/build/install/game-port/lib"
    ws.require(library.is_dir(), "Build the game first with desktop/gradlew -p desktop installDist")
    java = Path(os.environ["JAVA_HOME"]) / "bin/java" if os.environ.get("JAVA_HOME") else "java"
    flags = ["-XstartOnFirstThread"] if sys.platform == "darwin" else []
    subprocess.run([str(java), *flags, "-cp", str(library / "*"), "dev.aegithalos.desktop.Desktop",
                    str(inputs), str(ws.fresh(output)), *(["show"] if show else [])], check=True)


def main(args=None):
    a = parser().parse_args(args)
    if a.cmd == "init":
        print(ws.init(a.case, a.choice, a.skill).instruction)
        return 0
    case = ws.resume(a.case)
    if a.cmd != "context":
        print(case.instruction, file=sys.stderr)
    match a.cmd:
        case "context":
            case.context()
        case "find" | "catalog":
            search = discovery.scan if a.cmd == "find" else discovery.catalog
            search(a.source, a.query, ws.fresh(a.output))
        case "archive":
            archive.search(a.query, a.page, ws.fresh(a.output))
        case "audit" | "register":
            ws.register(case, a.source, "apk" if a.cmd == "audit" else "manifest")
        case "export":
            ws.export(case, a.source, a.approvals)
        case "decompile":
            from .analyze import decompile
            decompile(case, a.tool, a.source, a.install, a.member)
        case "plan":
            ws.plan(case)
        case "domain":
            ws.extend(case, a.name, a.task)
        case "issue":
            report_issue(case, a.domain, a.id, a.symptom)
        case "new-port":
            ws.new_port(a.destination)
        case "play":
            play(a.inputs, a.output, a.show)
        case "compare":
            ok = parity.compare(a.original, a.pc, ws.fresh(a.output))
            print("TRACE_MATCH" if ok else "TRACE_MISMATCH")
            return 0 if ok else 1
        case "continue-case":
            from .history import carry
            carry(case, a.destination, a.prior, a.skill)
        case "release":
            from .assurance import release
            release(case, a.source, a.port, a.destination, a.trust_hook)
        case "verify":
            return 0 if Cycle(case, a.source, a.port).verify() else 1
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except (OSError, ValueError, KeyError, TypeError, EOFError, subprocess.SubprocessError) as error:
        print(f"ERROR {error}", file=sys.stderr)
        sys.exit(2)
