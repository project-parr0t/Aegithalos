"""Compare two recorded traces without executing either producer."""

import json
from decimal import Decimal, InvalidOperation
from itertools import zip_longest
from pathlib import Path

_FIELDS = ("tick", "input", "state", "events", "coverage")
_MISSING = object()  # Missing fields and frames are distinct from JSON null.
_INVALID = object()


def _unique(pairs):
    obj = {}
    for key, value in pairs:
        if key in obj:
            raise ValueError(f"duplicate key {key!r}")
        obj[key] = value
    return obj


def _reject_constant(token):
    raise ValueError(f"non-finite number {token}")


def _pointer(key):
    return "/" + key.replace("~", "~0").replace("/", "~1")


def _observable(value):
    if isinstance(value, dict):
        value = value.values()
    elif not isinstance(value, list):
        return value is not None
    return any(_observable(child) for child in value)


def _problem(frame, tick):
    if not isinstance(frame, dict):
        return "", "expected a frame object"
    for key in _FIELDS:
        if key not in frame:
            return _pointer(key), "missing field"
    for key in frame:
        if key not in _FIELDS:
            return _pointer(key), "unexpected field"
    if type(frame["tick"]) is not int or frame["tick"] != tick:
        return "/tick", f"expected integer tick {tick}"
    if not isinstance(frame["input"], str) or not frame["input"].strip():
        return "/input", "expected a nonempty string"
    if not isinstance(frame["state"], dict) or not _observable(frame["state"]):
        return "/state", "expected an object with observable outputs"
    events = frame["events"]
    if not isinstance(events, list) or not all(isinstance(e, str) for e in events):
        return "/events", "expected an array of strings"
    ids = frame["coverage"]
    if not isinstance(ids, list) or not all(isinstance(i, str) and i.strip() for i in ids):
        return "/coverage", "expected an array of nonempty inventory ids"
    if len(ids) != len(set(ids)):
        return "/coverage", "duplicate inventory id"
    return None


def _read(line, tick):
    if line is None:
        return _MISSING, None
    try:
        frame = json.loads(line.decode("utf-8"), strict=True, object_pairs_hook=_unique,
                           parse_float=Decimal, parse_constant=_reject_constant)
        return frame, _problem(frame, tick)
    except (ValueError, InvalidOperation, RecursionError) as exc:
        return _INVALID, ("", str(exc))


def _changes(left, right, field=""):
    if isinstance(left, dict) and isinstance(right, dict):
        for key in left | right:
            yield from _changes(left.get(key, _MISSING), right.get(key, _MISSING),
                                field + _pointer(key))
    elif isinstance(left, list) and isinstance(right, list):
        for i, (a, b) in enumerate(zip_longest(left, right, fillvalue=_MISSING)):
            yield from _changes(a, b, f"{field}/{i}")
    elif left is _MISSING:
        yield field, "extra in pc", left, right
    elif right is _MISSING:
        yield field, "missing from pc", left, right
    elif type(left) is not type(right) or left != right:
        yield field, "different value", left, right


def _encode(value):
    """Write Decimal as a JSON number even inside a missing subtree."""
    if isinstance(value, Decimal):
        text = str(value)
        return text if "." in text or "e" in text.lower() else text + ".0"
    if isinstance(value, list):
        return "[" + ",".join(map(_encode, value)) + "]"
    if isinstance(value, dict):
        return "{" + ",".join(json.dumps(k) + ":" + _encode(v) for k, v in value.items()) + "}"
    return json.dumps(value, allow_nan=False)


def compare(source: Path, pc: Path, output: Path) -> bool:
    """Write a JSON report and return whether the two recorded traces match."""
    same_file = source.samefile(pc)
    output.parent.mkdir(parents=True, exist_ok=True)
    if output.exists() and (output.samefile(source) or output.samefile(pc)):
        raise OSError(f"Report would overwrite an input: {output}")

    matched = True
    ticks = 0
    coverage = {}
    with (source.open("rb") as original, pc.open("rb") as port,
          output.open("w", encoding="utf-8", newline="\n") as report):
        report.write('{"differences":[')

        def record(tick, field, reason, left=_MISSING, right=_MISSING):
            nonlocal matched
            entry = {"tick": tick, "field": field, "reason": reason}
            if left is not _MISSING:
                entry["source"] = left
            if right is not _MISSING:
                entry["pc"] = right
            report.write(("" if matched else ",\n") + _encode(entry))
            matched = False

        if same_file:
            record(0, "", "source and pc are the same file")
        else:
            for tick, (a, b) in enumerate(zip_longest(original, port)):
                left, left_error = _read(a, tick)
                right, right_error = _read(b, tick)
                # The cycle review uses the side prefix to identify an invalid original.
                for side, error in (("source", left_error), ("pc", right_error)):
                    if error:
                        field, reason = error
                        record(tick, field, f"{side} line {tick + 1}: {reason}")
                if not left_error and left is not _MISSING:
                    ticks += 1
                    coverage.update(dict.fromkeys(left["coverage"]))
                if left is _INVALID or right is _INVALID:
                    continue
                try:
                    for change in _changes(left, right):
                        record(tick, *change)
                except RecursionError:
                    record(tick, "", "nesting too deep to compare")
            if ticks < 2:
                record(ticks, "", "at least two valid source frames required")

        report.write(f'],"matched":{json.dumps(matched)},"ticks":{ticks},"coverage":')
        json.dump(list(coverage), report)
        report.write("}\n")
    return matched
