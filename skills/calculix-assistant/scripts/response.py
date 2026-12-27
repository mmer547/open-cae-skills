"""Generate and verify a contact cycle or a transient axial response."""

import argparse
import json
import math
from pathlib import Path
import subprocess

from ccx_io import executable, report, solve
from ccx_results import increments, read_tables, write_history
from contact import Contact
from transient import Transient


def evaluate(folder, model):
    duration = model.duration
    records, retries = increments(
        (folder / "test.sta").read_text(), model.steps, duration
    )
    tables = read_tables((folder / "test.dat").read_text(), model.schema)
    history, failed = [], set()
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
    observed = model.summarize(history, failed)
    write_history(folder, history)
    return dict(
        status="review" if failed else "within_limits",
        failed_fields=sorted(failed),
        increments=len(history),
        unsuccessful_attempts=retries,
        observed=observed,
    )


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="analysis", required=True)
    for name, cls in (("contact", Contact), ("transient", Transient)):
        cmd = commands.add_parser(name, description="Units: mm, N, MPa, tonne, s")
        cmd.set_defaults(model=cls)
        cmd.add_argument("out", type=Path)
        for field, kind in cls.__annotations__.items():
            cmd.add_argument("--" + field, type=kind, required=True)
        cmd.add_argument("--ccx", default="ccx", help="trusted CalculiX executable")
        cmd.add_argument("--execute", action="store_true")
    args = parser.parse_args()
    try:
        model = args.model(**{k: getattr(args, k) for k in args.model.__annotations__})
        result = dict(
            analysis=args.analysis,
            parameters=vars(model),
            executed=args.execute,
            status="generated",
            reference=model.reference(),
        )
        json.dumps(result, allow_nan=False)
        solver = executable(args.ccx) if args.execute else None
        args.out.mkdir()
        (args.out / "test.inp").write_bytes(model.deck().encode("ascii"))
        if args.execute:
            result["ccx_version"] = solve(args.out, solver)
            result.update(evaluate(args.out, model))
        return report(args.out, result)
    except (OSError, ValueError, ArithmeticError, subprocess.TimeoutExpired) as exc:
        parser.error(str(exc))


if __name__ == "__main__":
    raise SystemExit(main())
