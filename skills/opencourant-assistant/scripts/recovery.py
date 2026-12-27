"""Plan or run segmented OpenCourant examples. Repartitioning recomputes from t=0."""

import argparse
import csv
import json
import math
import os
import shutil
import subprocess
from itertools import zip_longest
from pathlib import Path

import checkpoint
import run
from inspect_out import inspect, number, reached

ERRORS = (OSError, ValueError, TypeError, KeyError, ArithmeticError, csv.Error)


def write_json(path, data):
    with path.open("x", encoding="utf-8") as stream:
        json.dump(data, stream, indent=2, allow_nan=False)
        stream.write("\n")


def load(path):
    data = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(data, dict):
        raise TypeError(f"expected an object in {path}")
    return data


def segment_deck(plan, index):
    total = plan["reference"]["end_s"]
    end = total * (index / plan["segments"])
    name = plan["case"]
    text = plan["engine_deck"].replace(f"/RUN/{name}/1", f"/RUN/{name}/{index}", 1)
    return text.replace(run.bar.reals(total), run.bar.reals(end), 1), end


def prepare(source, count):
    record = source / "plan.json"
    saved = record.exists()
    data = load(record if saved else source / "result.json")
    if saved:
        if not isinstance(data["programs"], dict) or not data["programs"]:
            raise ValueError("missing program hashes")
        if count is not None and count != data["segments"]:
            raise ValueError("cannot change the segment schedule on recovery")
        count = data["segments"]
    else:
        if "segment_count" in data:
            raise ValueError("missing recovery plan")
        if (
            data["status"] not in ("generated", "within_limits", "review")
            or "stop_s" in data
        ):
            raise ValueError("use a full run.py input or a recovery.py directory")
        if count is None:
            count = 4
    if type(count) is not int or not 2 <= count <= 8:
        raise ValueError("use 2 to 8 segments")
    name, options, ranks, tol = (
        data[k] for k in ("case", "inputs_si", "ranks", "tolerance")
    )
    if (
        type(ranks) is not int
        or not isinstance(options, dict)
        or type(options.get("cells", 1)) is not int
        or any(type(x) not in (int, float) for x in options.values())
        or type(tol) not in (int, float)
        or not math.isfinite(tol)
        or tol < 0
    ):
        raise ValueError("invalid run parameters")
    inputs, ref, starter, engine = run.prepare(name, options, ranks)
    if inputs != options or ref != data["reference"]:
        raise ValueError("changed benchmark inputs or reference")
    for i, deck in enumerate((starter, engine)):
        if (source / f"{name}_{i:04d}.rad").read_text("ascii") != deck:
            raise ValueError("changed original deck")
    plan = {
        "case": name,
        "ranks": ranks,
        "inputs_si": inputs,
        "reference": ref,
        "segments": count,
        "tolerance": tol,
        "engine_deck": engine,
        "programs": data["programs"] if saved else None,
    }
    if saved and plan != data:
        raise ValueError("inconsistent saved plan")
    return plan, starter


def parts(name, index, ranks):
    return [f"{name}_{index:04d}_{rank:04d}.rst" for rank in range(1, ranks + 1)]


def segment_record(folder, plan, index, previous):
    name = plan["case"]
    restarts = parts(name, index, plan["ranks"])
    if {p.name for p in folder.glob(f"{name}_{index:04d}_*.rst")} != set(restarts):
        raise ValueError(f"incomplete or unexpected domains in segment {index}")
    files = [
        f"{name}_{index:04d}.rad",
        f"{name}_{index:04d}.out",
        f"{name}T{index:02d}.csv",
        *restarts,
    ]
    if index == 1:
        files.extend((f"{name}_0000.rad", f"{name}_0000.out"))
    return {
        "previous": previous,
        "files": {f: checkpoint.digest(folder / f) for f in files},
    }


def samples(path):
    with path.open(encoding="utf-8-sig", newline="") as stream:
        yield from csv.reader(stream, strict=True)


def validate_segment(folder, plan, index, prior):
    name = plan["case"]
    text, end = segment_deck(plan, index)
    if (folder / f"{name}_{index:04d}.rad").read_text("ascii") != text:
        raise ValueError("segment scheduling mismatch")
    engine = inspect(folder / f"{name}_{index:04d}.out", "engine")
    if (
        engine["issues"]
        or not reached(engine, end)
        or engine["cycles"] != engine["last_cycle"] + 1
        or any(engine[k] != plan["ranks"] for k in ("domains", "processes"))
        or (engine.get("deleted_solids") and name != "failure")
    ):
        raise ValueError("inconsistent segment listing")
    start = prior["engine"]["last_time"] + prior["engine"]["last_step"] if prior else 0
    if abs(engine["first_time"] - start) > 0.0011 * start:
        raise ValueError("discontinuous Engine times")
    ref = plan["reference"]
    interval = ref["interval_s"] if "interval_s" in ref else ref["arrival_s"] / 200
    rows = samples(folder / f"{name}T{index:02d}.csv")
    header = next(rows, [])
    if (
        not header
        or header[0] != "time"
        or not {"INTERNAL ENERGY", "KINETIC ENERGY", "MASS"} <= set(header)
        or (prior and prior["header"] != header)
    ):
        raise ValueError("invalid or changed history channels")
    last = prior["last"] if prior else None
    count = 0
    max_gap = interval + 1.1 * engine["last_step"]
    for row in rows:
        if len(row) != len(header):
            raise ValueError("invalid history row")
        t = number(row[0])
        for field in row[1:]:
            number(field)
        if (last is None and t != 0) or (
            last is not None and not 0 < t - last <= max_gap
        ):
            raise ValueError("time history gap or overlap")
        last = t
        count += 1
    if not count or abs(last - end) > max_gap:
        raise ValueError("incomplete history segment")
    return {"engine": engine, "last": last, "header": header, "samples": count}


def scan(source, plan):
    valid = []
    if plan["programs"] is None:
        return valid, None
    previous = checkpoint.digest(source / "plan.json")
    for i in range(1, plan["segments"] + 1):
        folder = source / f"step-{i:02d}"
        if not folder.exists() and not any(
            (source / f"step-{j:02d}").exists()
            for j in range(i + 1, plan["segments"] + 1)
        ):
            break
        try:
            record = segment_record(folder, plan, i, previous)
            if record != load(folder / "checkpoint.json"):
                raise ValueError("file hash or checkpoint chain mismatch")
            metadata = validate_segment(folder, plan, i, valid[-1] if valid else None)
            previous = checkpoint.digest(folder / "checkpoint.json")
            valid.append({**metadata, "record": record, "digest": previous})
        except ERRORS as error:
            return valid, {"segment": i, "reason": str(error)}
    return valid, None


def copy_verified(src, dest, hashes):
    for name, digest in hashes.items():
        shutil.copyfile(src / name, dest / name)
        if checkpoint.digest(dest / name) != digest:
            raise ValueError(f"changed during recovery: {name}")


def compare_segments(old, new):
    count = 0
    for a, b in zip_longest(samples(old), samples(new)):
        if a is None or b is None or len(a) != len(b):
            raise ValueError("different history lengths or columns after repartition")
        if count == 0:
            if a != b:
                raise ValueError("different columns after repartition")
        elif any(
            not math.isclose(number(x), number(y), rel_tol=1e-5, abs_tol=1e-12)
            for x, y in zip(a, b)
        ):
            raise ValueError(f"repartitioned history mismatch at {a[0]} s")
        count += 1
    return count - 1


def execute(args, plan, starter, valid, result, tools, env):
    out = args.out
    name = plan["case"]
    (out / f"{name}_0000.rad").write_text(starter, encoding="ascii")
    (out / f"{name}_0001.rad").write_text(plan["engine_deck"], encoding="ascii")
    plan_file = out / "plan.json"
    if result["reused_segments"]:
        # Keep the exact bytes that anchor the chain, including line endings.
        shutil.copyfile(args.source / "plan.json", plan_file)
        if load(plan_file) != plan:
            raise ValueError("saved plan changed")
    else:
        write_json(plan_file, plan)
    previous = checkpoint.digest(plan_file)
    result["segments"] = []
    records = []
    for i in range(1, result["until"] + 1):
        result["segment"] = i
        folder = out / f"step-{i:02d}"
        source = args.source / folder.name
        folder.mkdir()
        if i <= result["reused_segments"]:
            item = valid[i - 1]
            copy_verified(
                source,
                folder,
                {**item["record"]["files"], "checkpoint.json": item["digest"]},
            )
        else:
            invoke = run.launcher(folder, result, tools, env)
            if i == 1:
                (folder / f"{name}_0000.rad").write_text(starter, encoding="ascii")
                run.start(folder, result, invoke)
            else:
                hashes = records[-1]["record"]["files"]
                copy_verified(
                    out / f"step-{i - 1:02d}",
                    folder,
                    {f: hashes[f] for f in parts(name, i - 1, plan["ranks"])},
                )
            deck, end = segment_deck(plan, i)
            (folder / f"{name}_{i:04d}.rad").write_text(deck, encoding="ascii")
            run.advance(folder, result, invoke, i, end)
            result["stage"] = "checkpoint"
            item = validate_segment(folder, plan, i, records[-1] if records else None)
            record = segment_record(folder, plan, i, previous)
            if i <= len(valid):
                th = f"{name}T{i:02d}.csv"
                if (
                    checkpoint.digest(source / th)
                    != valid[i - 1]["record"]["files"][th]
                ):
                    raise ValueError("source history changed during comparison")
                result["compared_samples"] += compare_segments(source / th, folder / th)
            write_json(folder / "checkpoint.json", record)
            item.update(
                record=record, digest=checkpoint.digest(folder / "checkpoint.json")
            )
        records.append(item)
        previous = item["digest"]
        result["segments"].append(item["engine"])
    result["stage"] = "join"
    path = out / "history.csv"
    with path.open("x", encoding="ascii", newline="") as stream:
        writer = csv.writer(stream)
        for i in range(1, len(records) + 1):
            rows = samples(out / f"step-{i:02d}" / f"{name}T{i:02d}.csv")
            if i > 1:
                next(rows)
            writer.writerows(rows)
    result["samples"] = sum(s["samples"] for s in records)
    result["total_cycles"] = sum(s["cycles"] for s in result["segments"])
    last = result["segments"][-1]
    result["engine"] = last
    if len(records) < plan["segments"]:
        result.update(status="checkpointed", stop_s=segment_deck(plan, len(records))[1])
        return
    events = [s for s in result["segments"] if s.get("deleted_solids")]
    if events:
        result["engine"] = dict(
            last,
            deleted_solids=sum(s["deleted_solids"] for s in events),
            first_deleted_solid=events[0]["first_deleted_solid"],
        )
    try:
        run.evaluate(path, result)
    finally:
        result["engine"] = last


def main():
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument(
        "source", type=Path, help="run.py input or a previous recovery.py run"
    )
    parser.add_argument(
        "out", type=Path, nargs="?", help="new directory outside source"
    )
    parser.add_argument(
        "--segments", type=int, help="2-8 equal time segments, default 4"
    )
    parser.add_argument("--until", type=int, help="stop after this segment")
    parser.add_argument(
        "--ranks", type=int, help="changed count starts over at time zero"
    )
    parser.add_argument("--execute", action="store_true")
    parser.add_argument("--root", default=os.environ.get("OPENCOURANT_PATH"))
    args = parser.parse_args()
    try:
        plan, starter = prepare(args.source, args.segments)
        valid, invalid = scan(args.source, plan)
        source_ranks = plan["ranks"]
        ranks = source_ranks if args.ranks is None else args.ranks
        if ranks != source_ranks:
            run.prepare(plan["case"], plan["inputs_si"], ranks)
        limit = args.until if args.until is not None else plan["segments"]
        if not 1 <= limit <= plan["segments"]:
            raise ValueError("invalid --until")
        reuse = min(len(valid), limit) if ranks == source_ranks else 0
        if reuse:
            mode = "resume" if reuse < limit else "reassemble"
        elif ranks != source_ranks:
            mode = "repartition_from_zero"
        else:
            mode = "recompute_from_zero" if plan["programs"] is not None else "start"
        result = {k: plan[k] for k in ("case", "inputs_si", "reference", "tolerance")}
        result.update(
            status="planned",
            mode=mode,
            source_ranks=source_ranks,
            ranks=ranks,
            valid_segments=len(valid),
            reused_segments=reuse,
            invalid=invalid,
            until=limit,
            segment_count=plan["segments"],
            compared_samples=0,
        )
        if not args.execute:
            print(json.dumps(result, allow_nan=False))
            return 0
        if (
            not args.out
            or args.out.exists()
            or args.source.resolve() in args.out.resolve().parents
        ):
            raise ValueError("supply a new output directory outside source")
        tools, env = run.installation(args.root, ranks)
        programs = checkpoint.binaries(tools)
        if reuse and programs != plan["programs"]:
            raise ValueError("changed solver binaries or MPI launcher")
        plan.update(programs=programs, ranks=ranks)
        args.out.mkdir(parents=True)
        try:
            execute(args, plan, starter, valid, result, tools, env)
        except (*ERRORS, subprocess.SubprocessError) as error:
            result.update(status="failed", error=str(error))
        return run.publish(args.out, result)
    except ERRORS as error:
        parser.error(str(error))


if __name__ == "__main__":
    raise SystemExit(main())
