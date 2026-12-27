"""Cross-check source discovery, independent of worker verdicts."""
import json
from .workspace import digest, require, text, read, _object
from .ghidra_headless import _check_output


def reconcile(cycle, baseline):
    expected = {item["id"]: (item["domain"], item["source"]) for item in baseline["units"]}
    require(len(expected) == len(baseline["units"]), "Repeated baseline ID")
    path = cycle.root / "source-index.jsonl"
    require(path.is_file() and path.resolve().is_relative_to(cycle.root), "Missing source-index.jsonl")
    with path.open(encoding="utf8") as stream:
        header = json.loads(next(stream, "{}"), object_pairs_hook=_object)
        require(header.get("sourceSha256") == cycle.source, "Index is for another source")
        owner = text(header, "enumerator").strip().casefold()
        require(owner not in {str(baseline.get(k,"")).strip().casefold() for k in ("reviewer","enumerator")},
                "Second enumeration must be independent")
        seen, extra = set(), []
        for n, line in enumerate(stream, 2):
            row = json.loads(line, object_pairs_hook=_object)
            code = text(row, "id")
            lane, loc = text(row, "domain"), text(row, "source")
            require(lane in cycle.lanes and code not in seen, f"Invalid or duplicate index row {n}")
            seen.add(code)
            cycle.discovered.add(code)
            if expected.pop(code, None) != (lane, loc):
                extra.append(code)
        require(seen and not extra and not expected,
                f"Independent census mismatch: extra or changed={len(extra)} {extra[:2]}, "
                f"missing={len(expected)} {list(expected)[:2]}")
    cycle.artifacts["source-index.jsonl"] = digest(path)


def check_analysis(job):
    """A status file alone cannot substitute for decompiler output."""
    out = job/"output"
    if job.name.startswith("ghidra-"):
        _check_output(out)
    elif job.name.startswith("jadx-"):
        index = read(out/"index.json")
        require(index["exit"] == 0 and index["sources"], "JADX did not complete")
        paths = set()
        for item in index["sources"]:
            file = (out/text(item,"file")).resolve(strict=True)
            require(file.is_relative_to((out/"sources").resolve()) and file not in paths
                    and item["unresolved"] is False and digest(file) == item["sha256"],
                    "Missing or changed JADX body")
            paths.add(file)
        require(paths == {f.resolve() for f in (out/"sources").rglob("*.java")}, "Incomplete JADX inventory")
    else:
        raise ValueError(f"Unknown successful analysis tool {job.name}")
