"""Check a trusted halfway checkpoint and optionally continue in a new directory."""

import argparse
import csv
import json
import os
import shutil
import subprocess
from pathlib import Path

import checkpoint
import run
from inspect_out import inspect, reached


def resume(source, out, saved, deck, tools, env, result):
    case = saved["case"]
    result["stage"] = "restore"
    for name, expected in saved["files"].items():
        if name.endswith((".rst", ".csv")):
            shutil.copyfile(source / name, out / name)
            if checkpoint.digest(out / name) != expected:
                raise ValueError(f"changed while copying: {name}")
    (out / f"{case}_0002.rad").write_text(deck, encoding="ascii")
    invoke = run.launcher(out, result, tools, env)
    second = run.advance(out, result, invoke, 2, saved["reference"]["end_s"])
    before, after = saved["engine"], result["engine"]
    result["stage"] = "join"
    path = out / "history.csv"
    checkpoint.join_history(
        out / f"{case}T01.csv", second, path, result["reference"], before, after
    )
    result["segments"] = [before, after]
    # Keep line numbers and cycle numbers local to their own listings.
    result["total_cycles"] = before["cycles"] + after["cycles"]
    merged = dict(after)
    if before.get("deleted_solids"):
        merged.update(
            deleted_solids=before["deleted_solids"] + after.get("deleted_solids", 0),
            first_deleted_solid=before["first_deleted_solid"],
        )
    result["engine"] = merged
    try:
        run.evaluate(path, result)
    finally:
        result["engine"] = after


def main():
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument("source", type=Path)
    parser.add_argument("out", type=Path, nargs="?")
    parser.add_argument("--execute", action="store_true")
    parser.add_argument("--root", default=os.environ.get("OPENCOURANT_PATH"))
    args = parser.parse_args()
    try:
        data, deck = checkpoint.verify(args.source, run.prepare)
        before = inspect(args.source / f"{data['case']}_0001.out", "engine")
        # New diagnostic fields need not invalidate an intact, older restart.
        if (
            before["issues"]
            or not reached(before, data["stop_s"])
            or any(
                before.get(k) != data["engine"].get(k)
                for k in (
                    "domains",
                    "processes",
                    "cycles",
                    "target_time",
                    "last_time",
                    "last_step",
                    "deleted_solids",
                )
            )
        ):
            raise ValueError("checkpoint and Engine listing disagree")
        data["engine"] = before
        result = {
            k: data[k]
            for k in ("case", "ranks", "inputs_si", "reference", "tolerance", "stop_s")
        }
        result.update(status="ready", resumed_from=str(args.source.resolve()))
        if args.execute and not args.out:
            raise ValueError("supply a new output directory")
        if args.execute or args.root:
            tools, env = run.installation(args.root, data["ranks"])
            if checkpoint.binaries(tools) != data["programs"]:
                raise ValueError("solver binaries or MPI launcher changed")
        if not args.execute:
            print(json.dumps(result, allow_nan=False))
            return 0
        if args.source.resolve() in args.out.resolve().parents:
            raise ValueError("keep output outside the checkpoint")
        args.out.mkdir(parents=True)
        try:
            resume(args.source, args.out, data, deck, tools, env, result)
        except (OSError, ValueError, csv.Error, subprocess.SubprocessError) as exc:
            result.update(status="failed", error=str(exc))
        return run.publish(args.out, result)
    except (
        OSError,
        ValueError,
        KeyError,
        TypeError,
        ArithmeticError,
        csv.Error,
    ) as exc:
        parser.error(str(exc))


if __name__ == "__main__":
    raise SystemExit(main())
