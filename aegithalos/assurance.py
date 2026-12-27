"""Require obligations, authentic journeys and independent release evidence."""
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
from uuid import uuid4

from decimal import Decimal
from . import history
from .workspace import STATIC, digest, domains, fresh, read, require, text, write


def load_contract(cycle, previous, folder):
    contract = read(cycle.root/"contract.json")
    write(folder/"contract.json", contract)
    require(contract.get("schema") == 1, "Unsupported directive ledger")
    lanes = domains(cycle.case)
    for section in ("directives", "journeys"):
        entries = contract[section]
        require(type(entries) is dict and entries, f"Empty {section}")
        lock = previous.get(section, {}).copy()
        for key, old in lock.items():
            require(entries.get(key) == old, f"Lost or changed {section}/{key}")
        for key, item in entries.items():
            require(key.strip() and isinstance(item, dict), f"Invalid {section}/{key}")
        setattr(cycle, section, entries)
    planned = set()
    for key, entry in cycle.directives.items():
        text(entry, "instruction")
        for field, known in (("domains", lanes), ("journeys", cycle.journeys)):
            values = entry[field]
            require(type(values) is list and values and set(values) <= known.keys(),
                    f"Unmapped {key}/{field}")
        planned.update(entry["journeys"])
    require(planned == cycle.journeys.keys(), "Journey without directive")
    for name, journey in cycle.journeys.items():
        require(text(journey, "initial").upper() == "BOOT", "Only BOOT may be the initial boundary")
        if "initialState" in journey:
            require(type(journey["initialState"]) is dict and journey["initialState"], "Empty initialState")
        steps = journey["steps"]
        require(type(steps) is list and steps, f"No input/output steps for {name}")
        for step in steps:
            text(step, "input")
            text(step, "unit")
            if "state" in step:
                require(type(step["state"]) is dict and step["state"], "Invalid step state")
            if "event" in step:
                text(step, "event")
            else:
                require(type(step.get("state")) is dict and step["state"], f"No observed outcome in {name}")


def observation(frame, code, fields):
    # A shared flat state cannot serve as evidence for two widgets with the same fields.
    values = frame["state"]
    if "observations" in values:
        portraits = values["observations"]
        require(type(portraits) is dict and type(portraits.get(code)) is dict,
                f"Missing per-unit observation for {code}")
        return portraits[code]
    if len(frame["coverage"]) > 1:
        used = set()
        for other in frame["coverage"]:
            names = fields.get(other, {})
            require(used.isdisjoint(names), "Ambiguous shared state; use state.observations by ID")
            used.update(names)
    return values


def state_matches(expected, actual):
    for key, value in expected.items():
        if type(value) is float:
            value = Decimal(str(value))
        if key not in actual or type(value) is not type(actual[key]) or value != actual[key]:
            return False
    return True


def check_journeys(cycle):
    matched = {}
    for name, job in cycle.journeys.items():
        if name not in cycle.covered_by:
            cycle.errors.append(f"Missing matched journey {name}")
            continue
        steps = job["steps"]
        pos = 0
        units = set()
        with cycle.originals[name].open(encoding="utf-8") as stream:
            for line in stream:
                frame = json.loads(line, parse_float=Decimal)
                if frame["tick"] == 0:
                    require(state_matches(job.get("initialState", {}), frame["state"]), f"{name}: wrong initialState")
                step = steps[pos]
                code = step["unit"]
                if frame["input"] != step["input"] or code not in frame["coverage"]:
                    continue
                if "event" in step and step["event"] not in frame["events"]:
                    continue
                state = observation(frame, code, cycle.fields)
                if not state_matches(step.get("state", {}), state):
                    continue
                units.add(code)
                pos += 1
                if pos == len(steps):
                    break
        if pos != len(steps):
            cycle.errors.append(f"{name}: missing ordered step {pos + 1}")
        else:
            matched[name] = units
    for key, entry in cycle.directives.items():
        covered = set().union(*(cycle.covered_by.get(n, set()) for n in entry["journeys"] if n in matched))
        lanes = {cycle.inventory.get(code) for code in covered}
        for lane in set(entry["domains"]) - STATIC - lanes:
            cycle.errors.append(f"{key}: no matched observations in {lane}")
    return matched


def pending(cycle, data, folder):
    """Expose missing work even if the census and every reviewer are still pending."""
    items = {lane: {it["id"]: it for it in (pkt["items"] if type(pkt.get("items")) is list else [])
                    if type(it) is dict and type(it.get("id")) is str} for lane, pkt in cycle.packets.items()}
    tasks = {}
    for lane in domains(cycle.case):
        tasks[lane] = dict(submitted=len(items.get(lane, {})), absent=0, pending=0,
                           reviewed=cycle.packets.get(lane, {}).get("reviewed") is True)
    rows = data.get("units", [])
    seen = set()
    with (folder/"remaining.jsonl").open("x", encoding="utf8") as out:
        for unit in rows if type(rows) is list else ():
            if not isinstance(unit, dict):
                continue
            code, lane = unit.get("id"), unit.get("domain")
            if not isinstance(code, str) or not code or not isinstance(lane, str) or lane not in tasks:
                continue
            seen.add(code)
            item = items.get(lane, {}).get(code)
            if not item:
                state = "NOT_ASSIGNED"
                tasks[lane]["absent"] += 1
            elif code in cycle.proven_unreachable and code in cycle.baseline:
                continue
            elif code not in cycle.resolved or code not in cycle.baseline:
                state = "REVIEW_REQUIRED"
            elif lane not in STATIC and code not in cycle.matched_units:
                state = "REPLAY_REQUIRED"
            else:
                continue
            tasks[lane]["pending"] += 1
            out.write(json.dumps([lane, code, state], ensure_ascii=False) + "\n")
    return dict(domains=tasks, feedbackOutsideCensus=sorted(cycle.issues.keys() - seen),
                missingWorkers=sorted(domains(cycle.case).keys() - cycle.packets.keys()))


def snapshot(root):
    files = {name: digest(root/name) for name in ("case.json", "receipt.json", "audit.json",
             "source-index.jsonl", "baseline.json", "contract.json", "runs.json") if (root/name).is_file()}
    for name in ("workers", "domains", "issues", "analysis"):
        for file in sorted((root/name).rglob("*")):
            if file.is_file():
                files[file.relative_to(root).as_posix()] = digest(file)
    return history.fingerprint(files)


def _twa(case, row, port, hook):
    path = case.root/"trustworthy-evidence.json"
    record = read(path)
    require(record["directives"] == {k:v["instruction"] for k,v in row["directives"].items()},
            "Trustworthy directive mismatch")
    require(set(row["journeys"]) <= record["cases"].keys(), "Missing trustworthy case")
    for key, entry in row["directives"].items():
        for scenario in entry["journeys"]:
            require(key in record["cases"][scenario], f"Missing directive mapping {key}/{scenario}")
    revision = record["rounds"][-1]["revision"]
    require(revision["sha256"] == row["portSha256"] == digest(port), "Wrong trustworthy build")
    # Never execute a script named by the case. Only an explicitly supplied, pinned installation.
    require(hook is not None and hook.resolve() == Path(case.skill).parents[2]/"hooks/enforce_trustworthy_worker.py",
            "Specify the installed --trust-hook explicitly")
    require(digest(hook) == read(case.root/"case.json")["pins"].get("hook"),
            "Missing or changed trusted audit hook")
    require(digest(hook.parent/"evidence_gate.py") == read(case.root/"case.json")["pins"].get("gate"),
            "Missing trusted evidence verifier")
    proc = subprocess.run([sys.executable, "-B", str(hook.resolve()), "check-evidence", str(path)],
                          timeout=120, capture_output=True, encoding="utf-8")
    require(proc.returncode == 0 and json.loads(proc.stdout)["status"] == "PASS",
            "trustworthy-worker-agent did not approve the evidence")


def release(case, source, port, destination, hook=None):
    """Only this command publishes a build. Diagnostic runs never copy an artifact."""
    lock, rounds = history.checked(case)
    require(len(rounds) >= 2, "Two fresh matched rounds required")
    row = read(rounds[-1]/"summary.json")
    prev = read(rounds[-2]/"summary.json")
    require(row["verdict"] == "DECLARED_SCOPE_MATCH" and row["passed"] and row.get("fresh")
            and prev["passed"] and prev.get("fresh") and prev["scope"] == row["scope"]
            and row["portSha256"] == prev["portSha256"] == digest(port)
            and row["sourceSha256"] == case.identity(source) and row.get("directives")
            and row.get("journeys") and row.get("matchedSteps") and row["traces"],
            "Publication blocked: unresolved scope, stale build or missing paired replays")
    require(snapshot(case.root) == row["snapshot"], "Case changed after verification")
    require(row["verifier"] == verifier() == prev["verifier"], "Verification code changed")
    for summary in (prev, row):
        for name, value in summary["artifacts"].items():
            file = (case.root/name).resolve(strict=True)
            require(file.is_relative_to(case.root) and digest(file) == value, f"Evidence changed: {name}")
    audit = read(case.root/"approval.json")
    require(audit["sourceSha256"] == row["sourceSha256"] and audit["portSha256"] == row["portSha256"]
            and audit["summarySha256"] == digest(rounds[-1]/"summary.json")
            and audit.get("approved") is True, "Independent release approval required")
    owners = {v[k].strip().casefold() for v in read(rounds[-1]/"packets.json").values()
              for k in ("owner", "reviewer")}
    base = read(case.root/"baseline.json")
    owners.update(text(base,k).strip().casefold() for k in ("enumerator", "reviewer"))
    require(text(audit,"reviewer").strip().casefold() not in owners, "Release reviewer must be independent")
    require(set(audit["directives"]) == row["directives"].keys(), "Release review missed directives")
    proof = (case.root/text(audit,"evidence")).resolve(strict=True)
    require(proof.is_relative_to(case.root) and proof.stat().st_size and digest(proof)==audit["evidenceSha256"]
            and digest(proof) not in row["artifacts"].values(), "Missing independent review evidence")
    for check in ("sourceScope", "captureIndependence", "observerCompleteness", "negativeControls"):
        require(audit.get(check) is True, f"Missing release review: {check}")
    if case.enabled:
        _twa(case, row, port, hook)
    require(fresh(destination).parent.is_dir(), "Destination folder missing")
    tmp = destination.with_name("." + uuid4().hex + ".tmp")
    try:
        with port.open("rb") as src, tmp.open("xb") as out:
            shutil.copyfileobj(src, out)
        require(digest(tmp) == row["portSha256"] and history.checked(case)[0] == lock
                and snapshot(case.root) == row["snapshot"], "Changed during release")
        os.link(tmp, destination)  # atomic, never replace a user file
    finally:
        tmp.unlink(missing_ok=True)
    print("PUBLISHED", row["portSha256"], destination)


def verifier():
    return history.fingerprint({f.name:digest(f) for f in Path(__file__).parent.glob("*.py")})
