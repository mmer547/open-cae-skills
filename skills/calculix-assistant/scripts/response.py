"""Generate and verify CalculiX structural benchmarks."""

import argparse
from dataclasses import fields
import json
import math
from pathlib import Path
import shutil
import subprocess

from ccx_io import digest, executable, report, solve
from ccx_results import increments, read_tables, write_history
from contact import Contact
from nonlinear import Friction, Stretch
from spectrum import Buckling, Frequency, evaluate_modes
from transient import Transient


def history_part(folder, model, stage, failed):
    steps, duration = model.steps, model.duration
    if stage != "full":
        if isinstance(model, Transient):
            steps = (1,) if stage == "save" else (2,)
            duration /= 2
        else:
            steps = steps[:-1] if stage == "save" else steps[-1:]
    records, retries = increments(
        (folder / "test.sta").read_text(), steps, duration
    )
    tables = read_tables((folder / "test.dat").read_text(), model.schema)
    history = []
    for step, inc, total in records:
        fields = {}
        for _ in model.schema:
            time, field, values = next(tables, (None, None, None))
            if (
                field is None
                or field in fields
                or not math.isclose(time, total, abs_tol=6e-6 * duration)
                or (fields and time != output_time)
            ):
                raise ValueError(f"inconsistent output for step {step}, increment {inc}")
            output_time = time
            fields[field] = values
        if history and time <= history[-1]["time"]:
            raise ValueError("non-increasing time in test.dat")
        row = dict(step=step, increment=inc, time=time)
        row.update(model.measure(time, fields, failed))
        history.append(row)
    if next(tables, None) is not None:
        raise ValueError("unexpected trailing output in test.dat")
    return history, retries


def evaluate(folder, model, stage="full", source=None):
    failed = set()
    history, retries = history_part(folder, model, stage, failed)
    if source:
        first, earlier = history_part(source, model, "save", failed)
        if first[-1]["time"] >= history[0]["time"]:
            raise ValueError("restart does not advance time")
        history = first + history
        retries += earlier
    observed = model.summarize(history, failed, partial=stage == "save")
    write_history(folder, history)
    return dict(
        status="review" if failed else "within_limits",
        failed_fields=sorted(failed),
        increments=len(history),
        unsuccessful_attempts=retries,
        observed=observed,
    )


def checkpoint(folder, model, solver):
    if (folder / "test.inp").read_bytes() != model.deck("save").encode("ascii"):
        raise ValueError("changed input or restart parameters")
    if not (folder / "test.rout").stat().st_size:
        raise ValueError("empty restart file")
    return {"solver": digest(solver), **{
        ext: digest(folder / ("test." + ext)) for ext in ("inp", "rout", "sta", "dat")
    }}


def restore(folder, model, solver, source):
    saved = json.loads((source / "checkpoint.json").read_text(encoding="utf8"))
    if saved != checkpoint(source, model, solver):
        raise ValueError("changed restart data, previous results or solver")
    folder.mkdir()
    target = folder / "test.rin"
    shutil.copyfile(source / "test.rout", target)
    if digest(target) != saved["rout"]:
        raise ValueError("restart copy mismatch")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="analysis", required=True)
    for name, cls in (("contact", Contact), ("transient", Transient),
                      ("friction", Friction), ("stretch", Stretch),
                      ("frequency", Frequency), ("buckling", Buckling)):
        cmd = commands.add_parser(name, description="Units: mm, N, MPa, tonne, s")
        cmd.set_defaults(model=cls, restart_from=None, stop_at_checkpoint=False)
        cmd.add_argument("out", type=Path)
        for field in fields(cls):
            cmd.add_argument("--" + field.name, type=field.type, required=True)
        cmd.add_argument("--ccx", default="ccx", help="trusted CalculiX executable")
        cmd.add_argument("--execute", action="store_true")
        if cls not in (Contact, Transient):
            continue
        mode = cmd.add_mutually_exclusive_group()
        mode.add_argument("--stop-at-checkpoint", action="store_true",
                          help="stop at peak compression or half a period")
        mode.add_argument("--restart-from", type=Path, help="trusted checkpoint directory")
    args = parser.parse_args()
    try:
        model = args.model(**{f.name: getattr(args, f.name) for f in fields(args.model)})
        source = args.restart_from
        if source and not args.execute:
            raise ValueError("--restart-from requires --execute")
        stage = "resume" if source else "save" if args.stop_at_checkpoint else "full"
        deck = model.deck(stage)
        result = dict(
            analysis=args.analysis,
            stage=stage,
            parameters=vars(model),
            executed=args.execute,
            status="generated",
            reference=model.reference(),
        )
        json.dumps(result, allow_nan=False)
        solver = executable(args.ccx) if args.execute else None
        if source:
            restore(args.out, model, solver, source)
        else:
            args.out.mkdir()
        (args.out / "test.inp").write_bytes(deck.encode("ascii"))
        if args.execute:
            result["ccx_version"] = solve(args.out, solver)
            if isinstance(model, (Frequency, Buckling)):
                result.update(evaluate_modes(args.out, model))
            else:
                result.update(evaluate(args.out, model, stage, source))
            if stage == "save":
                result["restart_ready"] = result["status"] == "within_limits"
                if result["restart_ready"]:
                    data = checkpoint(args.out, model, solver)
                    (args.out / "checkpoint.json").write_text(json.dumps(data), encoding="utf8")
        return report(args.out, result)
    except (OSError, ValueError, ArithmeticError, subprocess.TimeoutExpired) as exc:
        parser.error(str(exc))


if __name__ == "__main__":
    raise SystemExit(main())
