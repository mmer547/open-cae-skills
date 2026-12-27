"""Check and resume OpenCourant segments with a fixed domain decomposition."""

import argparse
import csv
import hashlib
import json
import math
import os
import re
import shutil
import subprocess
from itertools import zip_longest
from pathlib import Path

import case
import checkpoint
import deck
import run
import visualize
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
    text = plan["engine_deck"]
    # Only change /RUN, even when an unrelated comment or /ANIM has the same time.
    line, _, rows = deck.cards(text)[0]
    lines = text.splitlines()
    lines[line - 1] = f"/RUN/{name}/{index}"
    if index != plan["segments"]:
        lines[rows[0][0] - 1] = run.bar.reals(end)
    return "\n".join(lines) + "\n", end


def standalone_plan(source, count, data):
    if source.is_dir():
        starters = list(source.glob("*_0000.rad"))
        if len(starters) != 1:
            raise ValueError("supply one NAME_0000.rad and its matching NAME_0001.rad")
        source = starters[0]
    ranks = data.get("ranks", 1)
    if type(ranks) is not int:
        raise ValueError("invalid rank count")
    checked, files = case.check(source, ranks)
    name, mesh = checked["case"], checked["mesh"]
    starter, engine = (
        files[f"{name}_{i:04d}.rad"].decode("ascii").replace("\r\n", "\n")
        for i in (0, 1)
    )
    plan = {
        "case": name,
        "ranks": ranks,
        "standalone": True,
        "mesh": mesh,
        "starter_sha256": hashlib.sha256(starter.encode("ascii")).hexdigest(),
        "reference": {k: mesh[k] for k in ("end_s", "interval_s")},
        "segments": count,
        "engine_deck": engine,
        "programs": data.get("programs"),
    }
    return plan, starter


def prepare(source, count):
    record = source / "plan.json"
    saved = record.exists()
    summary = source / "result.json"
    data = load(record) if saved else load(summary) if summary.is_file() else {}
    if saved:
        if not isinstance(data["programs"], dict) or not data["programs"]:
            raise ValueError("missing program hashes")
        if count is not None and count != data["segments"]:
            raise ValueError("cannot change the segment schedule on recovery")
        count = data["segments"]
    else:
        if "segment_count" in data or (
            not data and any(source.glob("step-*/checkpoint.json"))
        ):
            raise ValueError("missing recovery plan")
        if "inputs_si" in data and (
            data["status"] not in ("generated", "within_limits", "review")
            or "stop_s" in data
        ):
            raise ValueError("use a full run.py input or a recovery.py directory")
        if count is None:
            count = 4
    if type(count) is not int or not 2 <= count <= 8:
        raise ValueError("use 2 to 8 segments")
    if data.get("standalone") or (not saved and "inputs_si" not in data):
        plan, starter = standalone_plan(
            source, count, data if saved or "mesh" in data else {}
        )
        if saved and plan != data:
            raise ValueError("inconsistent standalone decks or saved plan")
        return plan, starter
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
    for i, text in enumerate((starter, engine)):
        if (source / f"{name}_{i:04d}.rad").read_text("ascii") != text:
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


def animation_files(folder, name):
    return sorted(
        p.name
        for p in folder.glob(f"{name}A*")
        if re.fullmatch(re.escape(name) + r"A\d+", p.name)
    )


def deleted_ids(path, engine):
    if not engine.get("deleted_solids"):
        return []
    with path.open(encoding="utf-8", errors="replace") as stream:
        ids = [
            int(m[1])
            for line in stream
            if (
                m := re.fullmatch(
                    r"DELETE SOLID ELEMENT NUMBER\s+(\d+)", line.strip().upper()
                )
            )
        ]
    if len(ids) != engine["deleted_solids"] or len(set(ids)) != len(ids):
        raise ValueError("inconsistent deleted solid IDs")
    return sorted(ids)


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
        *animation_files(folder, name),
    ]
    if index == 1:
        files.extend((f"{name}_0000.rad", f"{name}_0000.out"))
    return {
        "previous": previous,
        "files": {f: checkpoint.digest(folder / f) for f in files},
    }


def samples(path):
    with path.open(encoding="utf-8-sig", newline="") as stream:
        rows = csv.reader(stream, strict=True)
        header = next(rows, [])
        # The Windows converter can append one empty, unbound field to a
        # single-sample file. Never discard a named channel or a value.
        if header and header[-1] == f"(null) var {len(header) - 1}":
            row = next(rows, [])
            if len(row) != len(header) or row[-1] or next(rows, None) is not None:
                raise ValueError("unexpected unbound history field")
            yield header[:-1]
            yield row[:-1]
        elif header:
            yield header
            yield from rows


def validate_segment(folder, plan, index, prior):
    name = plan["case"]
    text, end = segment_deck(plan, index)
    if (folder / f"{name}_{index:04d}.rad").read_text("ascii") != text:
        raise ValueError("segment scheduling mismatch")
    listing = folder / f"{name}_{index:04d}.out"
    engine = inspect(listing, "engine")
    if (
        engine["issues"]
        or not reached(engine, end)
        or engine["cycles"] != engine["last_cycle"] + 1
        or engine["domains"] != plan["ranks"]
        or engine["threads"] < 1
        or engine["processes"] != plan["ranks"] * engine["threads"]
        or (
            engine.get("deleted_solids")
            and name != "failure"
            and not plan.get("standalone")
        )
        or len(animation_files(folder, name)) != engine.get("animation_frames", 0)
    ):
        raise ValueError("inconsistent segment listing")
    start = prior["engine"]["last_time"] + prior["engine"]["last_step"] if prior else 0
    if abs(engine["first_time"] - start) > 0.0011 * start:
        raise ValueError("discontinuous Engine times")
    ref = plan["reference"]
    interval = ref["interval_s"] if "interval_s" in ref else ref["arrival_s"] / 200
    rows = samples(folder / f"{name}T{index:02d}.csv")
    header = next(rows, [])
    required = ["time", "INTERNAL ENERGY", "KINETIC ENERGY", "MASS"]
    if plan.get("standalone"):
        required.append("TIME STEP")
    if (
        not header
        or header[0] != "time"
        or any(header.count(k) != 1 for k in required)
        or (prior and prior["header"] != header)
    ):
        raise ValueError("invalid or changed history channels")
    last = prior["last"] if prior else None
    step_index = header.index("TIME STEP") if "TIME STEP" in header else None
    step = prior["history_step"] if prior else engine["last_step"]
    count = 0
    for row in rows:
        if len(row) != len(header):
            raise ValueError("invalid history row")
        values = list(map(number, row))
        t = values[0]
        # Use both neighboring steps. Impact can reduce the stable step sharply.
        previous = step
        step = values[step_index] if step_index is not None else engine["last_step"]
        if step <= 0:
            raise ValueError("nonpositive history time step")
        max_gap = interval + 1.1 * max(step, previous) + 2e-6 * t
        if (last is None and t != 0) or (
            last is not None and not 0 < t - last <= max_gap
        ):
            raise ValueError("time history gap or overlap")
        last = t
        count += 1
    if not count or abs(last - end) > interval + 1.1 * step + 2e-6 * end:
        raise ValueError("incomplete history segment")
    return {
        "engine": engine,
        "last": last,
        "history_step": step,
        "header": header,
        "samples": count,
        "deleted_ids": deleted_ids(listing, engine),
    }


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
            raise ValueError("different history lengths or columns")
        if count == 0:
            if a != b:
                raise ValueError("different history columns")
        elif any(
            not math.isclose(number(x), number(y), rel_tol=1e-5, abs_tol=1e-12)
            for x, y in zip(a, b)
        ):
            raise ValueError(f"history mismatch at {a[0]} s")
        count += 1
    return count - 1


def target_plan(source, path, ranks):
    target, _ = prepare(path, source["segments"])
    if target["programs"] is None or target["ranks"] != ranks:
        raise ValueError("expected saved segments with the requested MPI rank count")
    if target != dict(source, ranks=ranks, programs=target["programs"]):
        raise ValueError("target prefix inputs differ")
    # A serial-to-MPI transition uses different Engine executables.
    same = ["starter", "th_to_csv"]
    if source["ranks"] > 1 and ranks > 1:
        same += ["engine", "mpi"]
    if any(source["programs"][k] != target["programs"][k] for k in same):
        raise ValueError("target prefix programs differ")
    return target


def compare_original(folder, source, name, i, original, item):
    th = f"{name}T{i:02d}.csv"
    if checkpoint.digest(source / th) != original["record"]["files"][th]:
        raise ValueError("source history changed during comparison")
    if original["deleted_ids"] != item["deleted_ids"]:
        raise ValueError(f"deleted solid IDs differ in segment {i}")
    return compare_segments(source / th, folder / th)


def continuous_run(directory, plan, starter):
    name = plan["case"]
    for i, text in enumerate((starter, plan["engine_deck"])):
        if (directory / f"{name}_{i:04d}.rad").read_text("ascii") != text:
            raise ValueError("continuous run inputs differ")
    listing = directory / f"{name}_0001.out"
    engine = inspect(listing, "engine")
    if engine["issues"] or not reached(engine, plan["reference"]["end_s"]):
        raise ValueError("incomplete continuous run")
    csv_path = directory / f"{name}T01.csv"
    return {
        "history": str(csv_path),
        "sha256": checkpoint.digest(csv_path),
        "deleted_ids": deleted_ids(listing, engine),
    }


def execute(args, plan, starter, valid, selected, result, tools, env):
    out = args.out
    saved = args.target_prefix or args.source
    name = plan["case"]
    (out / f"{name}_0000.rad").write_text(starter, encoding="ascii")
    (out / f"{name}_0001.rad").write_text(plan["engine_deck"], encoding="ascii")
    plan_file = out / "plan.json"
    if result["reused_segments"]:
        # Keep the exact bytes that anchor the chain, including line endings.
        shutil.copyfile(saved / "plan.json", plan_file)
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
        folder.mkdir()
        if i <= result["reused_segments"]:
            item = selected[i - 1]
            copy_verified(
                saved / folder.name,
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
            text, end = segment_deck(plan, i)
            (folder / f"{name}_{i:04d}.rad").write_text(text, encoding="ascii")
            run.advance(folder, result, invoke, i, end)
            result["stage"] = "checkpoint"
            item = validate_segment(folder, plan, i, records[-1] if records else None)
            record = segment_record(folder, plan, i, previous)
            if i <= len(valid):
                result["compared_samples"] += compare_original(
                    folder, args.source / folder.name, name, i, valid[i - 1], item
                )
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
    result["animation_frames"] = sum(
        s.get("animation_frames", 0) for s in result["segments"]
    )
    ids = sorted(n for item in records for n in item["deleted_ids"])
    if len(set(ids)) != len(ids):
        raise ValueError("repeated deletion across segments")
    result["deleted_ids"] = ids
    last = result["segments"][-1]
    result["engine"] = last
    if len(records) < plan["segments"]:
        result.update(status="checkpointed", stop_s=segment_deck(plan, len(records))[1])
        return
    if args.continuous:
        result["stage"] = "continuous_comparison"
        ref = result["continuous"]
        history = Path(ref["history"])
        if checkpoint.digest(history) != ref["sha256"] or ids != ref["deleted_ids"]:
            raise ValueError("continuous history changed or deleted solid IDs differ")
        ref["compared_samples"] = compare_segments(history, path)
    if plan.get("standalone"):
        if args.vtk:
            result["stage"] = "visualization"
            segments = [
                (out / f"step-{i:02d}", listing)
                for i, listing in enumerate(result["segments"], 1)
            ]
            view = visualize.convert_frames(out, name, args.root, segments)
            result["visualization"] = view
            if view["solids"] != plan["mesh"]["solids"] or not set(
                view["deactivated_ids"]
            ) <= set(ids):
                raise ValueError("inconsistent animation solids or deletion IDs")
            view["not_yet_inactive_ids"] = sorted(
                set(ids) - set(view["deactivated_ids"])
            )
        result.update(status="review" if ids else "completed")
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
        "source",
        type=Path,
        help="run.py input, NAME_0000.rad, deck directory or a recovery.py run",
    )
    parser.add_argument(
        "out", type=Path, nargs="?", help="new directory outside source"
    )
    parser.add_argument(
        "--segments", type=int, help="2-8 equal time segments, default 4"
    )
    parser.add_argument("--until", type=int, help="stop after this segment")
    parser.add_argument(
        "--vtk",
        action="store_true",
        help="convert a full set of saved /ANIM frames to a single ParaView series",
    )
    parser.add_argument(
        "--ranks",
        type=int,
        help="MPI ranks (start over unless --target-prefix is supplied)",
    )
    parser.add_argument(
        "--threads", type=int, help="OpenMP threads per domain for new segments"
    )
    parser.add_argument(
        "--target-prefix",
        type=Path,
        help="reuse matching checkpoints already computed at --ranks",
    )
    parser.add_argument(
        "--continuous",
        type=Path,
        help="compare against a complete continuous run directory",
    )
    parser.add_argument("--execute", action="store_true")
    parser.add_argument("--root", default=os.environ.get("OPENCOURANT_PATH"))
    args = parser.parse_args()
    try:
        plan, starter = prepare(args.source, args.segments)
        valid, invalid = scan(args.source, plan)
        source_ranks = plan["ranks"]
        ranks = source_ranks if args.ranks is None else args.ranks
        if plan.get("standalone"):
            if not 1 <= ranks <= plan["mesh"]["solids"]:
                raise ValueError("ranks must be between one and the solid count")
            if plan["programs"] is None:
                source_ranks = ranks
        elif ranks != source_ranks:
            run.prepare(plan["case"], plan["inputs_si"], ranks)
        limit = args.until if args.until is not None else plan["segments"]
        if not 1 <= limit <= plan["segments"]:
            raise ValueError("invalid --until")
        if args.vtk and (
            limit != plan["segments"]
            or not plan.get("standalone")
            or "/ANIM/DT" not in [k for _, k, _ in deck.cards(plan["engine_deck"])]
        ):
            raise ValueError(
                "--vtk requires a complete standalone run with animation output"
            )
        selected = valid if ranks == source_ranks else []
        source_programs = plan["programs"]
        if args.target_prefix:
            if not valid or ranks == source_ranks:
                raise ValueError(
                    "--target-prefix requires source checkpoints and a different --ranks"
                )
            plan = target_plan(plan, args.target_prefix, ranks)
            selected, target_invalid = scan(args.target_prefix, plan)
            if not selected:
                raise ValueError("no valid target checkpoints")
        reuse = min(len(selected), limit)
        if reuse:
            mode = "resume" if reuse < limit else "reassemble"
            if args.target_prefix:
                mode = "target_" + mode
        elif ranks != source_ranks:
            mode = "repartition_from_zero"
        else:
            mode = "recompute_from_zero" if plan["programs"] is not None else "start"
        prior_threads = selected[reuse - 1]["engine"]["threads"] if reuse else None
        threads = args.threads if args.threads is not None else (prior_threads or 1)
        if threads < 1 or (reuse == limit and threads != prior_threads):
            raise ValueError(
                "use positive --threads and change it only for new segments"
            )
        keys = (
            ("case", "standalone", "mesh")
            if plan.get("standalone")
            else ("case", "inputs_si", "reference", "tolerance")
        )
        result = {k: plan[k] for k in keys}
        result.update(
            status="planned",
            mode=mode,
            source_ranks=source_ranks,
            ranks=ranks,
            prior_threads=prior_threads,
            threads=threads,
            valid_segments=len(valid),
            reused_segments=reuse,
            invalid=invalid,
            until=limit,
            segment_count=plan["segments"],
            compared_samples=0,
        )
        if args.target_prefix:
            result.update(
                target_prefix=str(args.target_prefix),
                target_valid_segments=len(selected),
                target_invalid=target_invalid,
            )
            for i in range(1, min(reuse, len(valid)) + 1):
                step = f"step-{i:02d}"
                result["compared_samples"] += compare_original(
                    args.target_prefix / step,
                    args.source / step,
                    plan["case"],
                    i,
                    valid[i - 1],
                    selected[i - 1],
                )
        if args.continuous:
            if limit != plan["segments"]:
                raise ValueError("--continuous requires all segments")
            result["continuous"] = continuous_run(args.continuous, plan, starter)
        if not args.execute:
            print(json.dumps(result, allow_nan=False))
            return 0
        inputs = [
            args.source.parent if args.source.is_file() else args.source,
            args.target_prefix,
            args.continuous,
        ]
        if (
            not args.out
            or args.out.exists()
            or any(p and p.resolve() in args.out.resolve().parents for p in inputs)
        ):
            raise ValueError("supply a new output directory outside source")
        tools, env = run.installation(args.root, ranks)
        env.update(OMP_NUM_THREADS=str(threads), OMP_DYNAMIC="FALSE")
        programs = checkpoint.binaries(tools)
        if reuse and programs != plan["programs"]:
            raise ValueError("changed solver binaries or MPI launcher")
        if args.target_prefix:
            source_tools, _ = run.installation(args.root, source_ranks)
            if checkpoint.binaries(source_tools) != source_programs:
                raise ValueError("changed source solver binaries or MPI launcher")
        plan.update(programs=programs, ranks=ranks)
        args.out.mkdir(parents=True)
        try:
            execute(args, plan, starter, valid, selected, result, tools, env)
        except (*ERRORS, subprocess.SubprocessError) as error:
            result.update(status="failed", error=str(error))
        return run.publish(args.out, result)
    except ERRORS as error:
        parser.error(str(error))


if __name__ == "__main__":
    raise SystemExit(main())
