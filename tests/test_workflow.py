"""End-to-end command paths with generated artifacts. Not a real game certification."""
import json
import os
import subprocess
import sys
import tempfile
import unittest
import zipfile
from pathlib import Path

from aegithalos.workspace import REFERENCES, digest, read
from tests.test_quarantine import png


def save(path, data):
    path.write_text(json.dumps(data), encoding="utf-8")


class Workflow(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()
        self.case = self.root / "case"
        self.apk = self.root / "origin.apk"
        self.port = self.root / "port.zip"
        self.port.write_bytes(b"synthetic-test-build")
        with zipfile.ZipFile(self.apk, "w", zipfile.ZIP_DEFLATED) as z:
            z.writestr("AndroidManifest.xml", '<manifest package="demo.sample"/>')
            z.writestr("classes.dex", b"dex\n035\0DexClassLoader analytics")
            z.writestr("assets/dot.png", png())

    def cli(self, cmd, *args, rc=0, answer=""):
        env = dict(os.environ, PYTHONUTF8="1")
        result = subprocess.run([sys.executable, "-m", "aegithalos", cmd, self.case, *args],
                                env=env, text=True, input=answer, encoding="utf-8",
                                capture_output=True, timeout=25)
        self.assertEqual(result.returncode, rc, result.stdout + result.stderr)
        return result.stdout + result.stderr

    def test_choice_propagation_and_changed_bundle(self):
        self.cli("init", rc=2)
        self.assertFalse(self.case.exists())
        skill = self.root / "audit"
        for file in REFERENCES:
            (skill / file).parent.mkdir(parents=True, exist_ok=True)
            (skill / file).write_text("name: epistemic-execution-audit\n", encoding="utf-8")
        self.cli("init", "yes", skill / "SKILL.md")
        self.cli("init", "no", rc=2)
        self.assertIn("epistemic-execution-audit", self.cli("context"))
        self.cli("audit", self.apk)
        self.cli("plan")
        for task in (self.case / "workers").glob("*.md"):
            self.assertIn("trustworthy-worker-agent=YES", task.read_text(encoding="utf-8"))
        (skill / REFERENCES[1]).write_text("changed", encoding="utf-8")
        self.cli("find", self.root, self.case / "out.json", rc=2)
        self.assertFalse((self.case / "out.json").exists())

    def test_scan_approve_export_no_code_and_schema(self):
        self.cli("init", answer="no\n")
        inventory = self.case / "inventory.json"
        self.cli("find", self.root, inventory)
        self.assertEqual(read(inventory)["candidates"][0]["sha256"], digest(self.apk))
        self.cli("audit", self.apk)
        report = read(self.case / "audit.json")
        approvals = self.case / "approve.json"
        for path, rc in [("classes.dex", 2), ("assets/dot.png", 0)]:
            entry = next(e for e in report["entries"] if e["path"] == path)
            save(approvals, dict(sha256=digest(self.apk), entries=[dict(path=path, sha256=entry["sha256"])]))
            self.cli("export", self.apk, approvals, rc=rc)
        self.assertEqual((self.case / "approved/assets/dot.png").read_bytes(), png())
        self.assertFalse((self.case / "approved/classes.dex").exists())
        self.cli("new-port", self.root / "game")
        self.assertTrue((self.root / "game/gradlew").is_file())
        save(self.case / "case.json", {"schema": 0})
        self.cli("context", rc=2)

    def test_split_change_rejected(self):
        index = self.root / "parts.json"
        save(index, dict(title="puzzle", version="A", engine="custom",
                         parts=[dict(file=self.apk.name, sha256=digest(self.apk))]))
        self.cli("init", "no")
        self.cli("register", index)
        self.cli("export", index, index, rc=2)
        self.apk.write_bytes(b"changed")
        self.cli("verify", index, self.port, rc=2)

    def prepare(self):
        self.cli("init", "no")
        self.cli("audit", self.apk)
        self.cli("plan")
        self.cli("domain", "rhythm", "Timing at the hit boundary")
        self.evidence = self.case / "review.txt"
        self.evidence.write_text("Synthetic command test only.", encoding="utf-8")
        base = dict(evidence=self.evidence.name, evidenceSha256=digest(self.evidence), reviewer="independent")
        units = []
        for file in (self.case / "workers").glob("*.json"):
            data = read(file)
            lane = data["domain"]
            data.update(base, reviewed=True, owner="worker", portSha256=digest(self.port),
                        items=[], absenceProof="No such behavior in this artificial fixture")
            if lane in {"provenance", "isolation", "extra-rhythm"}:
                runtime = lane == "extra-rhythm"
                code = "hit" if runtime else lane
                data["items"] = [dict(id=code, source="spec/" + code, target="port/" + code,
                                      status="VERIFIED_EQUIVALENT" if runtime else "REVIEWED")]
                units.append(dict(id=code, domain=lane, source="spec/" + code, fields={"score":"int"} if runtime else {}))
            save(file, data)
        save(self.case / "baseline.json", dict(base, sourceSha256=digest(self.apk), enumerator="source",
                                             complete=True, analysis={}, units=units))
        self.frames = ('{"tick":0,"input":"START","state":{"score":0},"events":[],"coverage":[]}\n'
                       '{"tick":1,"input":"TAP","state":{"score":1},"events":["hit"],"coverage":["hit"]}\n')
        self.runs = []
        for i in range(2):
            sides = []
            for side in ("original", "pc"):
                file = self.case / f"{side}-{i}.jsonl"
                file.write_text(self.frames, encoding="utf-8")
                sides.append(dict(captureId=file.name, sha256=digest(file), file=file.name))
            self.runs.append(dict(scenario=str(i), natural=True, start="BOOT", seed="0",
                                   environment="test", original=sides[0], pc=sides[1]))

    def verify(self, rc=1):
        for run in self.runs:
            for side in ("original", "pc"):
                data = run[side]
                receipt = self.case / (data["file"] + ".receipt")
                save(receipt, dict(side=side, captureId=data["captureId"], scenario=run["scenario"],
                                   buildSha256=digest(self.port if side == "pc" else self.apk),
                                   seed=run["seed"], environment=run["environment"], traceSha256=data["sha256"]))
                data.update(receipt=receipt.name, receiptSha256=digest(receipt))
        save(self.case / "runs.json", dict(schema=1, sourceSha256=digest(self.apk), portSha256=digest(self.port),
                                           runs=self.runs))
        self.cli("verify", self.apk, self.port, rc=rc)
        return read(sorted((self.case / "rounds").glob("round-*/summary.json"))[-1])

    def test_pending_packet_is_present_but_never_accepted(self):
        self.prepare()
        path = self.case / "workers" / "extra-rhythm.json"
        packet = read(path)
        save(path, dict(packet, reviewed=False))
        result = self.verify()
        self.assertEqual(result["verdict"], "BLOCKED")
        self.assertIn("extra-rhythm Pending review", result["errors"])
        self.assertNotIn("Missing inventory extra-rhythm/hit", result["errors"])
        self.assertEqual(result["inventory"]["extra-rhythm"], ["hit"])
        save(path, dict(packet, reviewed=False, items=[]))
        self.assertIn("Missing inventory extra-rhythm/hit", self.verify()["errors"])

    def test_unfinished_source_census_keeps_ids_without_certifying_them(self):
        self.prepare()
        path = self.case / "baseline.json"
        data = read(path)
        draft = dict(id="unseen", domain="input", source="table/7", fields={})
        save(path, dict(data, complete=False, units=data["units"] + [draft]))
        first = self.verify()
        self.assertEqual(first["verdict"], "BLOCKED")
        self.assertIn("unseen", first["discovered"])
        self.assertNotIn("unseen", first["baseline"])
        save(path, data)
        self.assertEqual(self.verify()["omitted"], ["unseen"])
        self.assertEqual(self.verify()["verdict"], "BLOCKED")
        draft.update(fields={"button":"bool"})
        save(path, dict(data, complete=False, units=data["units"] + [draft]))
        self.assertEqual(self.verify()["omitted"], [])

    def test_replay_all_persist_failure_reopen_and_fix(self):
        self.prepare()
        for run in self.runs:
            pc = self.case / run["pc"]["file"]
            pc.write_text(self.frames.replace('"score":1', '"score":9'), encoding="utf-8")
            run["pc"]["sha256"] = digest(pc)
        bad = self.verify()
        self.assertEqual([r["first"][1] for r in bad["traces"]], ["/state/score"] * 2)
        self.assertEqual(self.verify()["action"], "REOPEN_ARCHITECTURE")
        for run in self.runs:
            pc = self.case / run["pc"]["file"]
            pc.write_text(self.frames, encoding="utf-8")
            run["pc"]["sha256"] = digest(pc)
        self.assertEqual(self.verify()["verdict"], "REPLAY_REQUIRED")
        self.assertEqual(self.verify()["verdict"], "REPLAY_REQUIRED")
        for run in self.runs:
            run["pc"]["captureId"] += "-fresh"
        self.assertEqual(self.verify()["verdict"], "REPLAY_REQUIRED")
        for run in self.runs:
            run["pc"]["captureId"] += "-actual"
            run["pc"]["file"] += "-actual"
            (self.case / run["pc"]["file"]).write_text(self.frames, encoding="utf-8")
        self.assertEqual(self.verify(0)["verdict"], "DECLARED_SCOPE_MATCH")
        self.cli("issue", "extra-rhythm", "hit", "Tap missed on resume")
        self.assertIn("rootCause", str(self.verify()["errors"]))
        self.runs.pop()
        self.assertIn("Missing or changed reference", str(self.verify()["errors"]))

    def test_omissions_and_forced_input_block(self):
        self.prepare()
        self.runs[0]["natural"] = False
        self.assertIn("natural input", str(self.verify()["errors"]))
        self.runs[0]["natural"] = True
        path = self.case / "baseline.json"
        baseline = read(path)
        hit = next(u for u in baseline["units"] if u["id"] == "hit")
        hit["fields"]["latency"] = "decimal"
        save(path, baseline)
        self.assertIn("Unobserved field", str(self.verify()["errors"]))
        baseline["units"].remove(hit)
        save(path, baseline)
        self.assertIn("Removed or changed original obligation", str(self.verify()["errors"]))
        self.evidence.write_text("stale", encoding="utf-8")
        self.assertIn("changed evidence", str(self.verify()["errors"]))

    def test_incomplete_original_can_be_recaptured(self):
        self.prepare()
        for side in ("original", "pc"):
            data = self.runs[0][side]
            file = self.case / data["file"]
            file.write_text(self.frames.replace('"score":1', '"score":{"total":null},"running":true'), encoding="utf-8")
            data["sha256"] = digest(file)
        bad = self.verify()
        self.assertIn("Unobserved field", str(bad["errors"]))
        self.assertNotIn("0", bad["scenarios"])
        for side in ("original", "pc"):
            data = self.runs[0][side]
            file = self.case / data["file"]
            file.write_text(self.frames, encoding="utf-8")
            data["sha256"] = digest(file)
        self.assertEqual(self.verify()["verdict"], "REPLAY_REQUIRED")

    def test_issue_must_reach_observed_scenario(self):
        self.prepare()
        self.cli("issue", "extra-rhythm", "hit", "Boundary")
        path = self.case / "workers/extra-rhythm.json"
        data = read(path)
        item = data["items"][0]
        item.update(rootCause="Input edge", siblingAudit="Long press", regression="absent-scenario")
        save(path, data)
        self.assertIn("Missing matching regression", str(self.verify()["errors"]))
        item["regression"] = "0"
        save(path, data)
        self.assertEqual(self.verify()["verdict"], "REPLAY_REQUIRED")

    def test_unreachable_requires_same_source_and_failed_analysis_needs_real_evidence(self):
        self.prepare()
        path = self.case / "workers/extra-rhythm.json"
        data = read(path)
        data["items"].append(dict(id="end", status="SOURCE_UNREACHABLE", source="debug", proof="constant"))
        save(path, data)
        path = self.case / "baseline.json"
        baseline = read(path)
        baseline["units"].append(dict(id="end", domain="extra-rhythm", source="final", fields={"won":"bool"}))
        save(path, baseline)
        self.assertIn("Wrong source mapping", str(self.verify()["errors"]))
        job = self.case / "analysis/failed"
        job.mkdir(parents=True)
        save(job / "result.json", {"status":"INCOMPLETE"})
        baseline["analysis"]["failed"] = dict(review=self.evidence.name, reviewSha256=digest(self.evidence),
                                               alternativeEvidence="missing.txt", alternativeSha256="bad")
        save(path, baseline)
        self.assertIn("missing.txt", str(self.verify()["errors"]))
        job.rename(self.case / "removed-analysis")
        self.assertIn("Missing analysis directory", str(self.verify()["errors"]))

    def test_correcting_locked_baseline_requires_review(self):
        self.prepare()
        self.verify()
        before = self.runs[0]["original"]["sha256"]
        for side in ("original", "pc"):
            data = self.runs[0][side]
            file = self.case / data["file"]
            file.write_text(self.frames.replace("START", "BEGIN"), encoding="utf-8")
            data["sha256"] = digest(file)
        self.assertIn("Unreviewed reference change", str(self.verify()["errors"]))
        path = self.case / "baseline.json"
        baseline = read(path)
        corrected = self.case / "correction.txt"
        corrected.write_text("Approved", encoding="utf-8")
        baseline["corrections"] = {"0":dict(before=before, after=data["sha256"], owner="original",
                                            reviewer="independent", reason="Corrected capture label",
                                            evidence=corrected.name, evidenceSha256=digest(corrected))}
        save(path, baseline)
        self.assertEqual(self.verify()["verdict"], "REPLAY_REQUIRED")
        corrected.write_text("Changed", encoding="utf-8")
        self.assertIn("Invalid correction evidence", str(self.verify()["errors"]))

    def test_static_issue_needs_its_own_regression_report(self):
        self.prepare()
        self.cli("issue", "isolation", "isolation", "Unexpected dependency")
        path = self.case / "workers/isolation.json"
        lane = read(path)
        item = lane["items"][0]
        item.update(rootCause="Packaging", siblingAudit="Other targets", regression="0")
        save(path, lane)
        self.assertEqual(self.verify()["verdict"], "BLOCKED")
        report = self.case / "static.json"
        save(report, dict(id="isolation", result="PASS", check="Package inspection",
                          portSha256=digest(self.port), sourceSha256=digest(self.apk)))
        item.update(regression=report.name, regressionSha256=digest(report))
        save(path, lane)
        self.assertEqual(self.verify()["verdict"], "REPLAY_REQUIRED")

    def test_legacy_field_names_are_preserved_on_resume(self):
        self.prepare()
        previous = self.verify()
        previous["baseline"]["hit"][2] = ["score"]
        save(self.case / "rounds/round-000001/summary.json", previous)
        migrated = self.verify()
        self.assertEqual(migrated["baseline"]["hit"][2], {"score":"int"})
        self.assertEqual(migrated["verdict"], "REPLAY_REQUIRED")
