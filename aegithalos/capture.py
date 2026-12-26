"""Write observations from an independently running game adapter."""
from contextlib import contextmanager
import json
from pathlib import Path
from uuid import uuid4

from .parity import _problem
from .workspace import digest, require, resume, write


@contextmanager
def record(root: Path, side: str, build: Path, scenario: str, seed: str, environment: str):
    """Yield an observe callback and a receipt reference, populated only on normal completion."""
    case = resume(root)
    require(side in ("original", "pc"), "Unknown side")
    require(all(isinstance(x, str) and x.strip() for x in (scenario, seed, environment)),
            "Specify scenario, seed and environment")
    key = digest(build)
    if side == "original":
        case.identity(build)
    else:
        require(key != case.identity(), "Cannot record a source artifact as the PC port")
    folder = case.root / "captures"
    folder.mkdir(exist_ok=True)
    uid = side + "-" + uuid4().hex
    trace = folder / (uid + ".jsonl")
    receipt = folder / (uid + ".json")
    reference = {}
    tick = 0
    with trace.open("x", encoding="utf-8", newline="\n") as stream:
        def observe(actual_tick, user_input, state, events, coverage):
            nonlocal tick
            frame = dict(tick=actual_tick, input=user_input, state=state, events=events, coverage=coverage)
            problem = _problem(frame, tick)
            require(problem is None, f"Invalid observation at {tick}: {problem}")
            stream.write(json.dumps(frame, ensure_ascii=False, allow_nan=False) + "\n")
            tick += 1
        yield observe, reference
    require(tick >= 2, "Incomplete capture")
    require(key == digest(build), "Build changed during capture")
    trace_hash = digest(trace)
    write(receipt, dict(side=side, captureId=uid, scenario=scenario, seed=seed, environment=environment,
                        buildSha256=key, traceSha256=trace_hash, ticks=tick))
    reference.update(captureId=uid, file=trace.relative_to(case.root).as_posix(), sha256=trace_hash,
                     receipt=receipt.relative_to(case.root).as_posix(), receiptSha256=digest(receipt))
