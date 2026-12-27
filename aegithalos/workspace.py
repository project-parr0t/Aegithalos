"""Case identity, explicit skill choice, source custody and worker assignments."""
import hashlib
import json
import os
import shutil
from dataclasses import dataclass
from pathlib import Path

REFERENCES = ("SKILL.md", "references/anti_bypass_rubric.md", "references/directive_ledger_template.md")
STATIC = {"provenance", "isolation"}
LANES = {
    "provenance": "판본·지역·분할 파일·해시·원본 출처 검증",
    "isolation": "모든 배제·의심 동작과 대체 결정, PC 의존성·네트워크·배포물 검사",
    "scripts": "전체 호출 그래프, 이벤트 연결, 조건 분기, 명령 인자, 대기·중단·복귀와 순서",
    "input": "패드·키·터치 변환, 동시 입력, 좌표, 이동·충돌·진입 조건",
    "rules": "게임 규칙, 승패, 판정 시간, 스킬·효과·타게팅·피해와 난수 소비 순서",
    "actors": "객체 식별자, 생명주기, AI, 경로·방향·중복 생성·제거",
    "economy": "아이템·장비·보상·성장·해금과 진행 상태",
    "render": "카메라, 좌표 원점·앵커, 모션·레이어·투명도·그림자와 프레임 대조",
    "ui": "모든 화면·해상도, 메뉴, 대화·레이아웃, 입력 영역·전환·오버레이",
    "lifecycle": "실행부터 저장·로드·이전 상태·재진입·일시정지·실패 경로",
    "timing": "틱, 스케줄러, 사운드 큐, 프레임 간격, 지연과 성능",
}


def require(ok, message):
    if not ok:
        raise ValueError(message)


def digest(path):
    require(path.is_file(), f"Expected file: {path}")
    h = hashlib.sha256()
    with path.open("rb") as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b""):
            h.update(block)
    return h.hexdigest()


def _object(fields):
    result = dict(fields)
    require(len(result) == len(fields), "Duplicate JSON key")
    return result


def read(path):
    data = json.loads(path.read_text(encoding="utf-8-sig"), object_pairs_hook=_object,
                      parse_constant=lambda v: require(False, f"Invalid number {v}"))
    require(type(data) is dict, f"Expected JSON object in {path}")
    return data


def text(obj, key):
    value = obj.get(key) if type(obj) is dict else None
    require(isinstance(value, str) and value.strip(), f"Missing text field {key}")
    return value


def fresh(path):
    require(not os.path.lexists(path), f"Output already exists: {path}")
    return path


def write(path, data):
    with path.open("x", encoding="utf-8", newline="\n") as stream:
        json.dump(data, stream, ensure_ascii=False, indent=2, allow_nan=False)
        stream.write("\n")


def bundle(skill):
    main = Path(skill)
    require(main.name == "SKILL.md" and "name: epistemic-execution-audit" in
            main.read_text(encoding="utf-8-sig").splitlines(), "Unrecognized audit skill")
    pins = {}
    for name in REFERENCES:
        file = main.parent / name
        require(file.stat().st_size > 0, f"Empty skill file: {name}")
        pins[name] = digest(file)
    for name in ("enforce_trustworthy_worker.py", "evidence_gate.py"):
        hook = main.parents[2]/"hooks"/name if len(main.parents) > 2 else None
        if hook and hook.is_file():
            pins["hook" if name.startswith("enforce") else "gate"] = digest(hook)
    return pins


def init(root, choice=None, skill=None):
    config = fresh(root / "case.json")
    if choice is None:
        choice = input("이 복구 작업에 trustworthy-worker-agent를 사용하시겠습니까? [yes/no] ")
    choice = choice.strip().lower()
    require(choice in ("yes", "no", "y", "n", "사용", "미사용"), "Choose yes or no explicitly")
    enabled = choice in ("yes", "y", "사용")
    if enabled:
        skill = skill or os.environ.get("TRUSTWORTHY_SKILL")
        require(skill, "Specify epistemic-execution-audit/SKILL.md or set TRUSTWORTHY_SKILL")
    else:
        require(not skill, "Unexpected skill path with no")
    path = str(Path(skill).resolve(strict=True)) if enabled else ""
    pins = bundle(path) if enabled else {}
    root.mkdir(parents=True, exist_ok=True)
    write(config, dict(schema=1, trustworthy=enabled, skill=path, pins=pins))
    return resume(root)


@dataclass(frozen=True)
class Case:
    root: Path
    enabled: bool
    skill: str

    @property
    def instruction(self):
        if self.enabled:
            return (f"trustworthy-worker-agent=YES. {self.skill} 및 두 참조 문서를 먼저 읽고 "
                    "전 단계와 모든 하위 작업에 적용한다. 누락 시 중단하고 근거를 제출한다.")
        return "trustworthy-worker-agent=NO. 모든 하위 작업에 이 선택을 유지한다."

    def context(self):
        print(self.instruction)
        if self.enabled:
            for name in REFERENCES:
                print((Path(self.skill).parent / name).read_text(encoding="utf-8-sig"))

    def identity(self, source=None):
        receipt = read(self.root / "receipt.json")
        audit = self.root / "audit.json"
        require(digest(audit) == text(receipt, "auditSha256"), "Audit changed")
        key = text(read(audit), "sha256")
        require(key == text(receipt, "sourceSha256"), "Source receipt mismatch")
        if source is not None:
            require(key == digest(source), "Different source artifact")
            if receipt.get("mode") == "manifest":
                check_parts(source)
        return key


def resume(root):
    cfg = read(root / "case.json")
    enabled, path = cfg.get("trustworthy"), cfg.get("skill")
    require(type(cfg.get("schema")) is int and cfg["schema"] == 1 and type(enabled) is bool
            and type(path) is str and enabled == bool(path), "Unsupported or inconsistent case schema")
    pins = bundle(path) if enabled else {}
    if enabled and "hook" not in cfg.get("pins", {}) and not (root/"history.json").exists():
        pins = {k:pins[k] for k in REFERENCES}  # migration from old three-file bundles
    require(cfg.get("pins") == pins, "Skill changed. Restore the pinned copy and migrate with continue-case.")
    return Case(root.resolve(), enabled, path)


def check_parts(index):
    manifest = read(index)
    for key in ("title", "version", "engine"):
        text(manifest, key)
    parts = manifest.get("parts")
    require(type(parts) is list and parts, "No source components")
    seen = set()
    for part in parts:
        path = (index.resolve().parent / text(part, "file")).resolve(strict=True)
        require(path not in seen and path.stat().st_size and digest(path) == text(part, "sha256"),
                f"Duplicate, empty or changed part: {path}")
        seen.add(path)
    return parts


def register(case, source, mode):
    from . import quarantine
    audit = fresh(case.root / "audit.json")
    receipt = fresh(case.root / "receipt.json")
    key = digest(source)
    if mode == "manifest":
        parts = check_parts(source)
        write(audit, dict(sha256=key, mode="IDENTITY_ONLY", decision="EXCLUDE_ALL", parts=parts))
    else:
        quarantine.audit(source, audit)
    require(text(read(audit), "sha256") == key == digest(source), "Source changed")
    write(receipt, dict(mode=mode, sourceSha256=key, auditSha256=digest(audit), historyRequired=True))
    from .history import initialize
    initialize(case)
    print(key)


def export(case, apk, approvals):
    from . import quarantine
    case.identity(apk)
    require(read(case.root / "receipt.json")["mode"] == "apk", "Identity-only mode cannot export")
    quarantine.export(apk, approvals, fresh(case.root / "approved"))


def domains(case):
    lanes = dict(LANES)
    for path in sorted((case.root / "domains").glob("extra-*.txt")):
        lanes[path.stem] = path.read_text(encoding="utf-8")
    return lanes


def packet(case, lane, task):
    source = case.identity()
    folder = case.root / "workers"
    brief = f"""# {lane}
{case.instruction}

원본 SHA-256 {source}

{task}

원본과 포트의 직접 호출부부터 하위 구현까지 확인한다. 변경 파일의 소유권은 {lane}.json 및 담당 증거로 제한한다.
누락, 불일치, 미도달과 재현 입력을 포함한다. 독립 검토자가 실제 증거를 확인할 때까지 reviewed는 false다.
원문 지시와 contract.json의 입력, 결과, 소비자, 부작용을 연결하여 검사한다. 정적 열거와 실제 비교를 구분한다.\n재개 시 모든 회차의 회귀 목록과 최신 next.md를 읽고 최초 분기점 및 같은 원인을 공유하는 기능을 점검한다.
"""
    fresh(folder / f"{lane}.md").write_text(brief, encoding="utf-8")
    write(folder / f"{lane}.json", dict(domain=lane, sourceSha256=source, portSha256="",
          owner="", reviewer="", trustworthy=case.enabled, reviewed=False,
          evidence="", evidenceSha256="", absenceProof="",
          items=[dict(id="", source="", target="", status="UNINSPECTED")]))


def plan(case):
    key = case.identity()
    runs = fresh(case.root / "runs.json")
    baseline = fresh(case.root / "baseline.json")
    (case.root / "workers").mkdir()
    write(case.root/"contract.json", dict(schema=1, directives={}, journeys={}))
    write(baseline, dict(sourceSha256=key, enumerator="", reviewer="", complete=False,
                         evidence="", evidenceSha256="", analysis={},
                         units=[dict(id="", domain="", source="", fields={})]))
    for name, task in domains(case).items():
        packet(case, name, task)
    side = dict(file="", sha256="", captureId="", receipt="", receiptSha256="")
    write(runs, dict(schema=1, sourceSha256=key, portSha256="", runs=[
        dict(scenario="", start="", natural=False, seed="", environment="", original=side, pc=side)]))
    print(f"Prepared {len(domains(case))} worker packets")


def extend(case, name, task):
    import re
    require(re.fullmatch("[a-z0-9-]{1,45}", name) and task.strip(), "Expected a slug and task")
    require((case.root / "workers").is_dir(), "Run plan first")
    lane = "extra-" + name
    folder = case.root / "domains"
    folder.mkdir(exist_ok=True)
    fresh(folder / f"{lane}.txt").write_text(task, encoding="utf-8")
    packet(case, lane, task)


def new_port(destination):
    template = Path(__file__).resolve().parents[1] / "desktop"
    require(not destination.resolve().is_relative_to(template), "Use a separate destination")
    shutil.copytree(template, fresh(destination),
                    ignore=shutil.ignore_patterns(".gradle", "build", "out", ".idea", "*.log"))
    wrapper = destination / "gradlew"
    wrapper.chmod(wrapper.stat().st_mode | 0o111)
