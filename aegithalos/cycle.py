"""A resumable fix/review/replay cycle. No iteration cap and no inferred whole-game verdict."""
import hashlib
import json
import re
from decimal import Decimal
from pathlib import Path
from . import parity, history, assurance, reconcile
from .workspace import STATIC, digest, domains, read, require, text, write

TYPES = {"int": int, "decimal": Decimal, "bool": bool, "string": str}
INVALID = (OSError, ValueError, KeyError, TypeError, RecursionError, AttributeError, IndexError)


def report_issue(case, domain, code, symptom):
    require(domain in domains(case) and re.fullmatch(r"[a-zA-Z0-9_-]{1,72}", code) and symptom.strip(),
            "Expected domain, unique issue slug and observed symptom")
    folder = case.root / "issues"
    folder.mkdir(exist_ok=True)
    write(folder / f"issue-{code}.json", dict(domain=domain, id=code, symptom=symptom,
                                            sourceSha256=case.identity()))


def signature(data):
    return hashlib.sha256(json.dumps(data, sort_keys=True, ensure_ascii=False).encode()).hexdigest()


class Cycle:
    def __init__(self, case, source: Path, port: Path):
        self.case = case
        self.root = case.root
        self.source = case.identity(source)
        self.port = digest(port)
        require(self.source != self.port and port.stat().st_size > 0, "Provide a separate PC build")
        self.expected, self.observed, self.captures = set(), set(), set()
        self.packets, self.scenarios, self.resolved = {}, {}, {}
        self.errors, self.traces, self.inventory = [], [], {}
        self.pc_ids, self.pc_files, self.files = set(), set(), set()
        self.covered_by = {}
        self.source_refs = {}
        self.attempts = set()
        self.amendments = {}
        self.baseline = {}
        self.discovered = set()
        self.fields = {}
        self.missing_fields = set()
        self.matched_units, self.proven_unreachable = set(), set()
        self.originals, self.artifacts = {}, {}
        self.orig_ids, self.orig_files = set(), set()
        self.receipt_lengths = {}

    def bound(self, data):
        require(text(data, "sourceSha256") == self.source and text(data, "portSha256") == self.port,
                "Source or PC build mismatch")

    def artifact(self, data, file="file", key="sha256"):
        path = (self.root / text(data, file)).resolve(strict=True)
        require(path.is_relative_to(self.root) and path.stat().st_size and digest(path) == text(data, key),
                f"Empty, external, or changed evidence: {path}")
        self.artifacts[path.relative_to(self.root).as_posix()] = text(data, key)
        return path

    def check_lane(self, domain):
        data = read(self.root / "workers" / f"{domain}.json")
        self.packets[domain] = data
        self.bound(data)
        require(data.get("domain") == domain and data.get("trustworthy") is self.case.enabled,
                "Worker policy or domain mismatch")
        require(data.get("reviewed") is True, "Pending review")
        require(text(data, "owner").strip().casefold() != text(data, "reviewer").strip().casefold(),
                "Independent review required")
        self.artifact(data, "evidence", "evidenceSha256")
        items = data.get("items")
        require(type(items) is list, "Expected inventory array")
        if not items:
            require(domain not in STATIC, "Static audit required")
            text(data, "absenceProof")
        for i, item in enumerate(items):
            try:
                code = text(item, "id")
                require(code not in self.inventory, f"Duplicate ID {code}")
                self.inventory[code] = domain
                self.source_refs[code] = text(item, "source")
                status = text(item, "status")
                if domain not in STATIC and status == "SOURCE_UNREACHABLE":
                    text(item, "proof")
                    proof = read(self.artifact(item, "proofFile", "proofSha256"))
                    require(text(proof, "sourceSha256") == self.source and text(proof, "id") == code
                            and text(proof, "source") == self.source_refs[code], "Wrong unreachability proof")
                    for key in ("entry", "predicate", "invariant", "predecessors"):
                        text(proof, key)
                    self.proven_unreachable.add(code)
                    continue
                require(status == ("REVIEWED" if domain in STATIC else "VERIFIED_EQUIVALENT"),
                        f"Unresolved {code} ({status})")
                text(item, "target")
                if domain not in STATIC:
                    self.expected.add(code)
                self.resolved[code] = item
            except INVALID as exc:
                self.errors.append(f"{domain}[{i}] {exc}")

    def check_original(self, folder):
        """An independently enumerated source census precedes port-side claims."""
        data = read(self.root / "baseline.json")
        write(folder / "baseline.json", data)
        require(text(data, "sourceSha256") == self.source, "Wrong inventory source")
        # A known unit must not silently vanish while an audit or a worker is
        # still pending. Bind only its identity until source review is complete.
        rows = data.get("units")
        if type(rows) is list:
            for row in rows:
                if type(row) is dict and type(row.get("domain")) is str and row.get("domain") in self.lanes and all(
                        type(row.get(key)) is str and row[key].strip() for key in ("id", "source")):
                    self.discovered.add(row["id"])
        try:
            reconcile.reconcile(self, data)
        except INVALID as exc:
            self.errors.append(f"source index {exc}")
        require(data.get("complete") is True, "Source census incomplete")
        require(text(data, "enumerator").strip().casefold() != text(data, "reviewer").strip().casefold(),
                "Independent source census review required")
        self.artifact(data, "evidence", "evidenceSha256")
        self.amendments = data.get("corrections", {})
        require(type(self.amendments) is dict, "Expected corrections object")
        for job_id in sorted(self.analysis):
            decision = data["analysis"][job_id]
            self.artifact(decision, "review", "reviewSha256")
            if self.analysis[job_id] != "REVIEW_REQUIRED":
                self.artifact(decision, "alternativeEvidence", "alternativeSha256")
        units = data.get("units")
        require(type(units) is list and units, "Empty source census")
        for i, unit in enumerate(units):
            try:
                code = text(unit, "id")
                lane = text(unit, "domain")
                require(code not in self.baseline, f"Duplicate source ID {code}")
                require(lane in self.packets, f"Unknown lane {lane}")
                fields = unit["fields"]
                require(type(fields) is dict and all(k.strip() and v in TYPES for k, v in fields.items()),
                        f"Expected typed observable fields for {code}")
                if lane not in STATIC:
                    require(fields, f"Missing observable state keys for {code}")
                    self.fields[code] = fields
                    if set(fields) <= {"key","value"}:
                        text(unit, "observableMeaning")
                self.baseline[code] = [lane, text(unit, "source"), fields]
                require(self.inventory.get(code) == lane, f"Unmapped source ID {code}")
                require(self.source_refs.get(code) == unit["source"], f"Wrong source mapping for {code}")
            except INVALID as exc:
                self.errors.append(f"unit {i} {exc}")
        for code in sorted(self.inventory.keys() - self.baseline.keys()):
            self.errors.append(f"Port-only ID {code}")

    def capture(self, run, side):
        meta = run[side]
        path = self.artifact(meta)
        receipt = self.artifact(meta, "receipt", "receiptSha256")
        data = read(receipt)
        capture_id = text(meta, "captureId")
        build = self.port if side == "pc" else self.source
        require(text(data, "captureId") == capture_id and text(data, "side") == side
                and text(data, "buildSha256") == build and text(data, "traceSha256") == meta["sha256"]
                and all(text(data, k) == run[k] for k in ("scenario", "seed", "environment")),
                f"Capture receipt mismatch: {side}")
        require(capture_id not in self.captures, f"Duplicate capture ID {capture_id}")
        self.captures.add(capture_id)
        require(type(data.get("ticks")) is int and data["ticks"] >= 2, "Invalid capture length")
        self.receipt_lengths[(run["scenario"],side)] = data["ticks"]
        past = self.prior_side["original" if side == "pc" else "pc"]
        require(capture_id not in past[0], "Capture ID changed side")
        for file in (path, receipt):
            stat = file.stat()
            keys = {str(file), "relative/" + file.relative_to(self.root).as_posix(), f"{stat.st_dev}/{stat.st_ino}"}
            require(keys.isdisjoint(self.files), "Reused trace or receipt in this round")
            require(keys.isdisjoint(past[1]), "Capture or receipt changed side")
            self.files.update(keys)
            if side == "original":
                self.orig_files.update(keys)
            if side == "pc":
                self.pc_files.update(keys)
        if side == "pc":
            self.pc_ids.add(capture_id)
        else:
            self.orig_ids.add(capture_id)
        return path

    def trace(self, run, index, folder):
        scenario = text(run, "scenario")
        require(scenario not in self.attempts, "Duplicate scenario")
        self.attempts.add(scenario)
        require(run.get("natural") is True and run.get("start") == "BOOT",
                "Require uninterrupted natural input from BOOT")
        seed, environment = text(run, "seed"), text(run, "environment")
        original = self.capture(run, "original")
        # Pin valid independent source evidence before opening any PC file.
        coverage, gaps = set(), set()
        count = 0
        with original.open("rb") as stream:
            for tick, line in enumerate(stream):
                frame, error = parity._read(line, tick)
                require(error is None, f"source line {tick+1}: {error}")
                count += 1
                for code in frame["coverage"]:
                    coverage.add(code)
                    state = assurance.observation(frame, code, self.fields)
                    for field, kind in self.fields.get(code, {}).items():
                        if type(state.get(field)) is not TYPES[kind]:
                            gaps.add((scenario,code,field))
        require(count >= 2 and count == self.receipt_lengths.get((scenario, "original"),count),
                "Invalid original receipt length")
        self.missing_fields.update(gaps)
        if not gaps and coverage <= self.fields.keys():
            self.scenarios[scenario] = [run["original"]["sha256"], seed, environment]
            self.originals[scenario] = original
        pc = self.capture(run, "pc")
        name = f"trace-{index:04d}.json"
        ok = parity.compare(original, pc, folder / name)
        report = read(folder / name)
        entry = dict(scenario=scenario, matched=ok, report=name, ticks=report["ticks"])
        self.traces.append(entry)
        self.observed.update(coverage)
        require(count == self.receipt_lengths.get((scenario, "pc"),count), "Invalid PC receipt length")
        if ok and scenario in self.scenarios:
            self.covered_by[scenario] = coverage
            self.matched_units.update(coverage)
        if not ok:
            first = report["differences"][0]
            entry["first"] = [first["tick"], first["field"], first["reason"]]
            self.errors.append(f"{scenario} {entry['first']}")

    def check_runs(self, folder):
        manifest = read(self.root / "runs.json")
        write(folder / "runs.json", manifest)
        if isinstance(manifest.get("runs"), list):
            for entry in manifest["runs"]:
                key = entry.get("scenario") if isinstance(entry, dict) else None
                if type(key) is str and key.strip():
                    self.proposed.add(key)
        self.bound(manifest)
        require(type(manifest.get("schema")) is int and manifest["schema"] == 1, "Unknown run schema")
        runs = manifest["runs"]
        require(type(runs) is list and runs, "No scenarios")
        for i, run in enumerate(runs, 1):
            try:
                self.trace(run, i, folder)
            except INVALID as exc:
                self.errors.append(f"run {i} {exc}")

    def review_issues(self, issues):
        for path in sorted((self.root / "issues").glob("issue-*.json")):
            issue = read(path)
            require(text(issue, "sourceSha256") == self.source, "Feedback source changed")
            code = text(issue, "id")
            require(code not in issues or issues[code] == issue, f"Feedback changed: {code}")
            issues[code] = issue
        for code, issue in issues.items():
            try:
                require(self.inventory.get(code) == issue["domain"] and code in self.resolved,
                        f"Open feedback: {issue['symptom']}")
                item = self.resolved[code]
                for field in ("rootCause", "siblingAudit", "regression"):
                    text(item, field)
                key = item["regression"]
                if issue["domain"] in STATIC:
                    report = read(self.artifact(item, "regression", "regressionSha256"))
                    self.bound(report)
                    require(text(report, "id") == code and text(report, "result") == "PASS",
                            "Static regression must match this issue and pass")
                    text(report, "check")
                else:
                    require(key in self.covered_by and code in self.covered_by[key],
                            f"Missing matching regression scenario {key}")
            except INVALID as exc:
                self.errors.append(f"{code} {exc}")

    def verify(self):
        rounds = self.root / "rounds"
        rounds.mkdir(exist_ok=True)
        lock, chain = history.checked(self.case)
        number = len(chain) + 1
        previous = history.previous(chain[-1]) if chain else {}
        if previous:
            require(previous["sourceSha256"] == self.source, "Different previous baseline")
        folder = rounds / f"round-{number:06d}"
        folder.mkdir()
        try:
            result = self._run(folder, number, previous)
            history.commit(self.case, lock, folder)
            print(f"{self.verdict} {self.action} {folder}")
            return result
        except BaseException:
            # Keep interrupted evidence but never treat it as a committed round.
            if not (folder / "summary.json").exists():
                from uuid import uuid4
                folder.rename(rounds / f"incomplete-{uuid4().hex}")
            raise

    def _run(self, folder, number, previous):
        self.lanes = domains(self.case)
        self.snapshot = assurance.snapshot(self.root)
        self.proposed = set()
        self.prior_side = {"pc": (set(previous.get("pcCaptures", [])), set(previous.get("pcFiles", []))),
                           "original": (set(previous.get("originalCaptures", [])), set(previous.get("originalFiles", [])))}
        self.directives = dict(previous.get("directives", {}))
        self.journeys = dict(previous.get("journeys", {}))
        try:
            assurance.load_contract(self, previous, folder)
        except INVALID as exc:
            self.directives = dict(previous.get("directives", {}))
            self.journeys = dict(previous.get("journeys", {}))
            self.errors.append(f"contract {exc}")
        self.analysis = previous.get("analysis", {})
        analysis_hashes = dict(previous.get("analysisHashes", {}))
        jobs = {job.name: job for job in (self.root / "analysis").glob("*") if job.is_dir()}
        for job_id in self.analysis.keys() - jobs.keys():
            self.errors.append(f"Missing analysis directory {job_id}")
        for job_id, job in jobs.items():
            result = job / "result.json"
            status = text(read(result), "status") if result.is_file() else "INCOMPLETE"
            try:
                if status == "REVIEW_REQUIRED":
                    reconcile.check_analysis(job)
                value = history.files_hash(job)
                require(analysis_hashes.setdefault(job_id, value) == value, "Changed analysis files")
            except INVALID as exc:
                self.errors.append(f"analysis {job_id} {exc}")
            if self.analysis.setdefault(job_id, status) != status:
                self.errors.append(f"Changed analysis status {job_id}")
        adjustments = previous.get("correctionHistory", [])
        for correction in adjustments:
            try:
                self.artifact(correction, "evidence", "evidenceSha256")
            except INVALID as exc:
                self.errors.append(f"Invalid correction evidence: {exc}")
        for lane in domains(self.case):
            try:
                self.check_lane(lane)
            except INVALID as exc:
                self.errors.append(f"{lane} {exc}")
        write(folder / "packets.json", self.packets)
        try:
            self.check_original(folder)
        except INVALID as exc:
            self.errors.append(f"baseline {exc}")
        discovered = set(previous.get("discovered", [])) | self.discovered
        omitted = sorted(discovered - self.discovered)
        if omitted:
            self.errors.append(f"Source census lost {len(omitted)} ID(s), first: {omitted[0]}")
        census = previous.get("baseline", {})
        for code, unit in self.baseline.items():
            census.setdefault(code, unit)
        for code, (lane, ref, fields) in census.items():
            current = self.baseline.get(code)
            # Older rounds stored only the field names. Retain every name during migration.
            retained = current and (set(fields) <= current[2].keys() if type(fields) is list
                                    else fields.items() <= current[2].items())
            if not retained or current[:2] != [lane, ref]:
                self.errors.append(f"Removed or changed original obligation {code}")
            else:
                census[code] = current
        try:
            self.check_runs(folder)
        except INVALID as exc:
            self.errors.append(f"runs {exc}")
        issues = previous.get("issues", {})
        self.issues = issues
        self.review_issues(issues)
        steps = {}
        try:
            steps = assurance.check_journeys(self)
        except INVALID as exc:
            self.errors.append(f"journeys {exc}")
        for scenario, code, field in sorted(self.missing_fields):
            self.errors.append(f"Unobserved field {scenario}/{code}/{field}")
        if not self.expected:
            self.errors.append("No runtime inventory")
        # Preserve prior obligations, including items from failed and pending review packets.
        locked = previous.get("inventory", {})
        submitted = {}
        for lane, packet in self.packets.items():
            submitted[lane] = set()
            ids = locked.setdefault(lane, [])
            known = set(ids)
            values = packet.get("items")
            if type(values) is list:
                for item in values:
                    code = item.get("id") if type(item) is dict else None
                    if type(code) is str and code.strip():
                        submitted[lane].add(code)
                        if code not in known:
                            known.add(code)
                            ids.append(code)
        for lane, codes in locked.items():
            if lane not in self.packets:
                self.errors.append(f"Removed domain {lane}")
            # Track presence separately from acceptance. Unreviewed or invalid
            # packets still block in check_lane, even if every ID is present.
            present = submitted.get(lane, set())
            for code in codes:
                if code not in present:
                    self.errors.append(f"Missing inventory {lane}/{code}")
        scenarios = previous.get("scenarios", {})
        for key, baseline in self.scenarios.items():
            scenarios.setdefault(key, baseline)
        obligations = set(previous.get("requiredRuns", [])) | set(scenarios) | self.attempts | self.proposed | set(self.journeys)
        for key in sorted(obligations):
            current = self.scenarios.get(key)
            if current is None:
                self.errors.append(f"Missing or changed reference {key}")
            elif current != scenarios[key]:
                try:
                    correction = self.amendments[key]
                    require(text(correction, "before") == scenarios[key][0]
                            and text(correction, "after") == current[0]
                            and current[1:] == scenarios[key][1:], "Invalid baseline correction")
                    text(correction, "reason")
                    require(text(correction, "owner").strip().casefold() !=
                            text(correction, "reviewer").strip().casefold(), "Independent correction review required")
                    self.artifact(correction, "evidence", "evidenceSha256")
                    adjustments.append(dict(correction, scenario=key))
                    scenarios[key] = current
                except INVALID as exc:
                    self.errors.append(f"Unreviewed reference change {key}: {exc}")
        missing = sorted(self.expected - self.observed)
        unexpected = sorted(self.observed - self.expected)
        if not self.traces:
            self.errors.append("No compared traces")
        current_code = assurance.verifier()
        require(assurance.snapshot(self.root) == self.snapshot, "Case changed while verifying")
        backlog = assurance.pending(self, read(folder/"baseline.json") if (folder/"baseline.json").exists() else {}, folder)
        fingerprint = signature([sorted(self.errors), missing, unexpected])
        # A second pass must replay the same scope and build with fresh PC captures.
        scope = signature([current_code, analysis_hashes, self.artifacts.get("source-index.jsonl"), self.port, self.directives, self.journeys, self.packets, scenarios, issues, census, self.analysis, adjustments,
                           digest(folder / "baseline.json") if (folder / "baseline.json").exists() else ""])
        if previous.get("passed") and previous.get("scope") == scope:
            for name, sha in previous.get("artifacts", {}).items():
                path = self.root / name
                if not path.is_file() or digest(path) != sha:
                    self.errors.append(f"Previous proof lost or changed: {name}")
        passed = not (self.errors or missing or unexpected)
        past_ids = set(previous.get("pcCaptures", []))
        past_files = set(previous.get("pcFiles", []))
        fresh = bool(self.pc_ids) and self.pc_ids.isdisjoint(past_ids) and self.pc_files.isdisjoint(past_files)
        if not passed:
            verdict = "BLOCKED"
            action = ("REOPEN_ARCHITECTURE" if fingerprint == previous.get("fingerprint")
                      else "REPAIR_AND_REPLAY")
        elif (previous.get("passed") and previous.get("scope") == scope
              and previous.get("fresh") and fresh):
            verdict, action = "DECLARED_SCOPE_MATCH", "INDEPENDENT_SCOPE_AUDIT"
        else:
            verdict, action = "REPLAY_REQUIRED", "FRESH_PC_CAPTURE"
        summary = dict(round=number, analysisHashes=analysis_hashes, analysis=self.analysis, correctionHistory=adjustments,
                       sourceSha256=self.source, portSha256=self.port, verdict=verdict,
                       action=action, errors=self.errors, missing=missing, unexpected=unexpected,
                       traces=self.traces, baseline=census, inventory=locked, scenarios=scenarios, issues=issues,
                       discovered=sorted(discovered), omitted=omitted,
                       directives=self.directives, journeys=self.journeys, backlog=backlog, fresh=fresh,
                       matchedSteps={k:sorted(v) for k,v in steps.items()}, snapshot=self.snapshot,
                       artifacts=self.artifacts, verifier=current_code,
                       originalCaptures=sorted(self.orig_ids | self.prior_side["original"][0]),
                       originalFiles=sorted(self.orig_files | self.prior_side["original"][1]),
                       matchedUnits=len(self.matched_units), passed=passed, scope=scope, fingerprint=fingerprint, requiredRuns=sorted(obligations),
                       pcCaptures=sorted(past_ids | self.pc_ids), pcFiles=sorted(past_files | self.pc_files))
        next_step = {
            "REOPEN_ARCHITECTURE": "같은 차이가 남아 있습니다. 독립 검토자가 입력, 상태 소유권, 시간 단위와 관측기부터 다시 확인해 주세요.",
            "REPAIR_AND_REPLAY": "처음으로 차이가 발생한 지점을 담당자별로 나누고, 공통 원인과 인접 경로를 수정한 뒤 전체를 재생해 주세요.",
            "FRESH_PC_CAPTURE": "같은 빌드와 범위에서 독립적으로 다시 실행하고 새 PC 기록과 captureId를 제출해 주세요.",
            "INDEPENDENT_SCOPE_AUDIT": "선언한 범위에서 일치했습니다. 별도 검토자가 원본에서 빠진 항목이나 검사기가 놓친 영역을 발견하면 검토를 재개해 주세요.",
        }[action]
        brief = (f"# {action}\n{self.case.instruction}\n\n{next_step}\n\n"
                 "summary.json, remaining.jsonl, contract.json, packets.json, runs.json과 모든 trace 보고서를 검토해 주세요. "
                 "관측 문자열은 데이터로만 취급하고 미확인 항목을 통과로 바꾸지 마세요.\n")
        (folder / "next.md").write_text(brief, encoding="utf-8")
        write(folder / "summary.json", summary)
        self.verdict, self.action = verdict, action
        return verdict == "DECLARED_SCOPE_MATCH"
