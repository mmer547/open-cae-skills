"""Integrity checks for one planned Engine restart, independent of the solver."""

import csv
import hashlib
import json
import math

from bar import reals
from history import history
from inspect_out import number


def half(engine, end):
    return engine.replace(reals(end), reals(end / 2), 1)


def digest(path):
    if not path.is_file() or not path.stat().st_size:
        raise ValueError(f"missing or empty file: {path.name}")
    h = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def fingerprint(folder, result):
    case = result["case"]
    names = [f"{case}_{i:04d}.{suffix}" for i in (0, 1) for suffix in ("rad", "out")]
    names.append(f"{case}T01.csv")
    restarts = {f"{case}_0001_{rank:04d}.rst" for rank in range(1, result["ranks"] + 1)}
    if {p.name for p in folder.glob(f"{case}_0001_*.rst")} != restarts:
        raise ValueError("incomplete or unexpected Engine restart domains")
    return {name: digest(folder / name) for name in names + sorted(restarts)}


def binaries(tools):
    return {key: digest(path) for key, path in tools.items()}


def check_samples(folder, result):
    case = result["case"]
    ref = dict(result["reference"], end_s=result["stop_s"])
    if case == "bar":
        ref["interval_s"] = ref["arrival_s"] / 200
        groups = [(f"Free end {4 * (result['inputs_si']['cells'] + 1)} tip", 2)]
    elif case in ("drop", "contact"):
        groups = [("Wall 1 Ground", 1), ("Nose 1 nose", 2)]
    else:
        groups = [("Grip 5 grip", 1), ("Gauge 1 coupon", 3)]
        if case == "failure":
            groups.append(("Gauge 2 control", 3))
    fields = (
        "INTERNAL ENERGY",
        "KINETIC ENERGY",
        "MASS",
        "X-MOMENTUM",
        "PLASTIC WORK",
        "EXTERNAL WORK",
    )
    for _ in history(folder / f"{case}T01.csv", ref, result["engine"], fields, groups):
        pass


def save(out, result, tools):
    check_samples(out, result)
    result.update(
        status="checkpointed", files=fingerprint(out, result), programs=binaries(tools)
    )
    # No checkpoint is usable until result.json has been written in full.


def verify(source, prepare):
    data = json.loads((source / "result.json").read_text(encoding="utf-8"))
    if data["status"] != "checkpointed":
        raise ValueError("expected a completed --checkpoint run")
    case, ranks, tol = data["case"], data["ranks"], data["tolerance"]
    inputs = data["inputs_si"]
    if (
        not isinstance(inputs, dict)
        or type(ranks) is not int
        or not math.isfinite(tol)
        or tol < 0
        or type(inputs.get("cells", 1)) is not int
    ):
        raise ValueError("invalid checkpoint parameters")
    actual, ref, starter, engine = prepare(case, inputs, ranks)
    if (
        actual != inputs
        or ref != data["reference"]
        or data["stop_s"] != ref["end_s"] / 2
        or data["engine"]["domains"] != ranks
        or data["engine"]["processes"] != ranks
    ):
        raise ValueError("changed checkpoint model, time or partitioning")
    if (
        fingerprint(source, data) != data["files"]
        or (source / f"{case}_0000.rad").read_text("ascii") != starter
        or (source / f"{case}_0001.rad").read_text("ascii")
        != half(engine, ref["end_s"])
    ):
        raise ValueError("changed checkpoint file or input deck")
    check_samples(source, data)
    return data, engine.replace(f"/RUN/{case}/1", f"/RUN/{case}/2", 1)


def join_history(first, second, target, ref, before, after):
    """Require the same channels and a resolved, strictly increasing seam."""
    interval = ref["interval_s"] if "interval_s" in ref else ref["arrival_s"] / 200
    start = before["last_time"] + before["last_step"]
    if abs(after["first_time"] - start) > 0.0011 * start:
        raise ValueError("Engine did not continue from checkpoint time")
    with target.open("x", encoding="ascii", newline="") as out:
        writer = csv.writer(out)
        previous = None
        for i, (path, engine) in enumerate(((first, before), (second, after))):
            with path.open(encoding="utf-8-sig", newline="") as stream:
                rows = csv.reader(stream, strict=True)
                names = next(rows, [])
                if i == 0:
                    header = names
                    if not header or header[0].strip() != "time":
                        raise ValueError("missing time column")
                    writer.writerow(header)
                elif names != header:
                    raise ValueError("changed history channels")
                count = 0
                for row in rows:
                    if len(row) != len(names):
                        raise ValueError("invalid history width")
                    t = number(row[0])
                    if previous is None:
                        if t != 0:
                            raise ValueError("missing initial sample")
                    elif (
                        not 0
                        < t - previous
                        <= interval + 1.1 * max(before["last_step"], after["last_step"])
                    ):
                        raise ValueError("time history gap or overlap")
                    if i and not count and abs(t - start) > interval + 0.0006 * start:
                        raise ValueError("wrong restart time")
                    writer.writerow(row)
                    previous = t
                    count += 1
                if (
                    not count
                    or abs(previous - engine["target_time"])
                    > interval + 1.1 * engine["last_step"]
                ):
                    raise ValueError("incomplete history segment")
