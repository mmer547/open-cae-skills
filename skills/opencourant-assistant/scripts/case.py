"""Preflight or run a trusted standalone pair of solid decks in a fresh folder."""

import argparse
import csv
import json
import os
import re
import subprocess
from pathlib import Path

import deck
import run
from history import history


def check(starter, ranks):
    match = re.fullmatch(r"([a-zA-Z0-9_-]+)_0000\.rad", starter.name)
    if not match:
        raise ValueError("expected NAME_0000.rad")
    name = match[1]
    paths = [starter, starter.with_name(f"{name}_0001.rad")]
    files = {p.name: p.read_bytes() for p in paths}
    info = deck.check(name, *(v.decode("ascii") for v in files.values()))
    if not 1 <= ranks <= info["solids"]:
        raise ValueError("ranks must be between one and the solid count")
    return {
        "status": "planned",
        "case": name,
        "ranks": ranks,
        "mesh": info,
        "plan": ["starter", "engine", "th_to_csv"],
    }, files


def main():
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument("starter", type=Path)
    parser.add_argument("--ranks", type=int, default=1)
    parser.add_argument("--out", type=Path)
    parser.add_argument("--execute", action="store_true")
    parser.add_argument("--root", default=os.environ.get("OPENCOURANT_PATH"))
    args = parser.parse_args()
    try:
        result, files = check(args.starter, args.ranks)
        if not args.execute:
            print(json.dumps(result, allow_nan=False))
            return 0
        if not args.out:
            raise ValueError("--execute requires --out NEW_DIRECTORY")
        if args.starter.resolve().parent in args.out.resolve().parents:
            raise ValueError("keep output outside the input folder")
        tools, env = run.installation(args.root, args.ranks)
        args.out.mkdir(parents=True)
        for name, content in files.items():
            (args.out / name).write_bytes(content)
        invoke = run.launcher(args.out, result, tools, env)
        try:
            run.start(args.out, result, invoke)
            info = result["mesh"]
            path = run.advance(args.out, result, invoke, 1, info["end_s"])
            result["stage"] = "history"
            rows = history(
                path,
                info,
                result["engine"],
                ("INTERNAL ENERGY", "KINETIC ENERGY", "MASS", "TIME STEP"),
                [],
            )
            result["samples"] = sum(1 for _ in rows)
            result["status"] = (
                "review" if result["engine"].get("deleted_solids") else "completed"
            )
        except (OSError, ValueError, csv.Error, subprocess.SubprocessError) as exc:
            result.update(status="failed", error=str(exc))
        return run.publish(args.out, result)
    except (OSError, ValueError, ArithmeticError) as exc:
        parser.error(str(exc))


if __name__ == "__main__":
    raise SystemExit(main())
