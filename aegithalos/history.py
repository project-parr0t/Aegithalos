"""Source-bound case history. Prevent accidental reset, partial copies and stale publication."""
import hashlib
import json
import os
from pathlib import Path
import shutil
from uuid import uuid4

from .workspace import bundle, digest, domains, fresh, read, require, resume, text, write


def fingerprint(obj):
    return hashlib.sha256(json.dumps(obj, sort_keys=True, ensure_ascii=False).encode()).hexdigest()


def files_hash(folder):
    return fingerprint({p.relative_to(folder).as_posix(): digest(p)
                        for p in sorted(folder.rglob("*")) if p.is_file()})


def folders(root):
    result = sorted((root / "rounds").glob("round-*"))
    for index, item in enumerate(result, 1):
        require(item.name == f"round-{index:06d}" and item.is_dir() and not item.is_symlink(),
                f"Missing, replaced or reordered round {index}")
    return result


def initialize(case, inherited=()):
    history = dict(schema=1, root=str(case.root), source=case.identity(), policy=digest(case.root/"case.json"),
                   inherited=list(inherited), rounds=[files_hash(d) for d in folders(case.root)])
    write(case.root / "history.json", history)


def checked(case):
    root = case.root
    lock = read(root / "history.json")
    require(lock["schema"] == 1 and lock["source"] == case.identity()
            and lock["root"] == str(root) and lock["policy"] == digest(root/"case.json"),
            "Case moved or policy changed. Use continue-case with the original case.")
    chain = folders(root)
    require(len(chain) == len(lock["rounds"]), "History truncated or interrupted. Inspect original records.")
    for expected, folder in zip(lock["rounds"], chain):
        require(files_hash(folder) == expected, f"Changed evidence in {folder.name}")
    return lock, chain


def commit(case, lock, folder):
    require(read(case.root/"history.json") == lock, "Concurrent case modification")
    lock["rounds"].append(files_hash(folder))
    tmp = case.root / f".history-{uuid4().hex}.tmp"
    write(tmp, lock)
    os.replace(tmp, case.root/"history.json")


def _join(old, new):
    """Carry all obligations across legacy branches without transferring any pass."""
    for field in ("discovered", "requiredRuns", "pcCaptures", "pcFiles", "originalCaptures", "originalFiles"):
        new[field] = sorted(set(new.get(field, ())) | set(old.get(field, ())))
    for field in ("analysisHashes", "issues", "analysis", "scenarios", "directives", "journeys"):
        for key, value in old.get(field, {}).items():
            require(new.setdefault(field, {}).setdefault(key, value) == value,
                    f"Resolve conflicting {field} before migration: {key}")
    for domain, ids in old.get("inventory", {}).items():
        target = new.setdefault("inventory", {})
        target[domain] = sorted(set(ids) | set(target.get(domain, ())))
    for key, value in old.get("baseline", {}).items():
        fresh_unit = new.setdefault("baseline", {}).setdefault(key, value)
        require(fresh_unit[:2] == value[:2] and set(value[2]) <= set(fresh_unit[2]),
                f"Changed original mapping {key}")
        if isinstance(value[2], dict):
            require(isinstance(fresh_unit[2], dict) and value[2].items() <= fresh_unit[2].items(),
                    f"Changed original field type {key}")
    for row in old.get("correctionHistory", []):
        if row not in new.setdefault("correctionHistory", []):
            new["correctionHistory"].append(row)
    new.update(passed=False, verdict="BLOCKED")
    return new


def carry(case, target, prior=(), skill=None):
    """Explicit migration from older installations or a relocation. Never edit the source case."""
    source = case.identity()
    sources = [resume(x) for x in prior] + [case]
    require(not skill or case.enabled, "Cannot change the user's skill choice")
    require(len({c.root for c in sources}) == len(sources), "Repeated history")
    target = fresh(target.resolve())
    for src in sources:
        require(not target.is_relative_to(src.root), "Target must be outside source cases")
        require(src.enabled == case.enabled and src.identity() == source, "Different policy or source")
        if (src.root/"history.json").exists():
            checked(src)
        else:
            require(not read(src.root/"receipt.json").get("historyRequired"), "Missing case history")
    target.mkdir(parents=True)
    # Missing history.json keeps an interrupted migration unusable.
    for child in case.root.iterdir():
        if child.name in ("rounds", "history.json", "case.json", "receipt.json", "issues"):
            continue
        if child.is_dir():
            shutil.copytree(child, target/child.name)
        else:
            shutil.copy2(child, target/child.name)
    config = read(case.root/"case.json")
    if skill:
        config.update(skill=str(skill.resolve(strict=True)), pins=bundle(skill))
    write(target/"case.json", config)
    write(target/"receipt.json", dict(read(case.root/"receipt.json"), historyRequired=True))
    current = resume(target)
    if not (target/"contract.json").exists():
        write(target/"contract.json", dict(schema=1, directives={}, journeys={}))
    (target/"issues").mkdir()
    (target/"rounds").mkdir()
    ancestry, aggregate = [], {}
    number = 0
    for src in sources:
        before = {}
        for path in (src.root/"issues").glob("issue-*.json"):
            dest = target/"issues"/path.name
            if dest.exists():
                require(read(path) == read(dest), f"Conflicting feedback {path.name}")
            else:
                shutil.copyfile(path, dest)
        for folder in folders(src.root):
            number += 1
            row = read(folder/"summary.json")
            require(row["sourceSha256"] == source, "Foreign verification record")
            dest = target/"rounds"/f"round-{number:06d}"
            shutil.copytree(folder, dest)
            # Keep the historical summary byte-for-byte, including failed outcomes.
            before = previous(dest)
            ancestry.append(dict(origin=str(src.root), name=folder.name, digest=files_hash(folder)))
        if before:
            aggregate = _join(aggregate, before)
    if aggregate:
        inherited = target/"rounds"/f"round-{number:06d}"
        if (inherited/"carry.json").exists():
            aggregate = _join(read(inherited/"carry.json"), aggregate)
            os.replace(inherited/"carry.json", inherited/f"carry-{uuid4().hex}.json")
        write(inherited/"carry.json", aggregate)
    initialize(current, ancestry)
    print(f"Retained {number} rounds. Fresh comparisons required.")


def previous(folder):
    if (folder/"carry.json").exists():
        return read(folder/"carry.json")
    return read(folder/"summary.json")
