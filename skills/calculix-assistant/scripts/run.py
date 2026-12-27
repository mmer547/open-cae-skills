"""Generate or solve an axially meshed C3D8 elastic or plastic tension benchmark."""

import argparse
import json
import shutil
import subprocess
from pathlib import Path

from ccx_io import digest, executable, report, solve
from ccx_results import evaluate
from restart_state import check_state
from tension import Bar


def checkpoint(folder, bar, solver, *, legacy=False):
    deck = folder / "test.inp"
    state = folder / "test.rout"
    if deck.read_bytes() != bar.deck((1,), legacy=legacy).encode("ascii"):
        raise ValueError("changed load input or parameters")
    if not state.stat().st_size:
        raise ValueError("empty restart file")
    return {
        "input_sha256": digest(deck),
        "restart_sha256": digest(state),
        "solver_sha256": digest(solver),
    }


def restore(source, out, bar, solver):
    saved = json.loads((source / "checkpoint.json").read_text(encoding="utf8"))
    # Select the compatibility path only for the exact old generated deck.
    legacy = (source / "test.inp").read_bytes() == bar.deck((1,), legacy=True).encode("ascii")
    if saved != checkpoint(source, bar, solver, legacy=legacy):
        raise ValueError("restart file or solver differs from checked load step")
    check_state(source / "test.rout", bar)
    out.mkdir()
    target = out / "test.rin"
    shutil.copyfile(source / "test.rout", target)
    if digest(target) != saved["restart_sha256"]:
        raise ValueError("restart copy mismatch")
    return legacy


def run(args, bar):
    if (args.stop_after_load or args.restart_from) and not bar.plastic:
        raise ValueError("restart options require the elastoplastic model")
    if args.restart_from and not args.execute:
        raise ValueError("--restart-from requires --execute and a trusted load directory")
    steps = (1, 2) if bar.plastic and not args.stop_after_load else (1,)
    if args.restart_from:
        steps = (2,)
    solver = executable(args.ccx) if args.execute else None

    out = args.out
    legacy = False
    if args.restart_from:
        legacy = restore(args.restart_from, out, bar, solver)
    else:
        out.mkdir()
    (out / "test.inp").write_bytes(bar.deck(steps, legacy=legacy).encode("ascii"))
    peak = bar.reference(1.0)
    result = dict(
        executed=args.execute,
        elements=bar.elements,
        status="generated",
        stress_output="dat" if legacy else "dat+frd",
        steps=steps,
        reference_stress_MPa=peak["sxx_MPa"],
        reference_u_mm=peak["u_mm"],
    )
    if bar.plastic:
        result.update(
            reference_peeq=peak["peeq"],
            reference_residual_u_mm=bar.reference(2.0)["u_mm"],
        )
    if args.execute:
        result["ccx_version"] = solve(out, solver)
        result.update(evaluate(out, bar, steps))
        if 1 in steps:
            # Keep the original elastic CLI fields for existing batch consumers.
            u = result["observed"]["load"]["u_mm"]
            result.update(
                u_mm=u, max_relative_error=max(abs(v / peak["u_mm"] - 1) for v in u)
            )
        if args.stop_after_load:
            result["restart_ready"] = False
            if result["status"] == "within_limits":
                try:
                    points = check_state(out / "test.rout", bar)
                except ValueError as exc:
                    result["status"] = "review"
                    result["failed_fields"].append("restart_state")
                    result["restart_error"] = str(exc)
                else:
                    state = checkpoint(out, bar, solver)
                    (out / "checkpoint.json").write_text(json.dumps(state), encoding="utf8")
                    result.update(restart_ready=True, checked_state_points=points)
    return result


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("out", type=Path, help="new output directory")
    p.add_argument("--execute", action="store_true", help="run the generated input")
    p.add_argument("--ccx", default="ccx", help="trusted CalculiX executable")
    for key in ("length", "width", "height", "force", "young", "poisson"):
        p.add_argument("--" + key, type=float, required=True)
    p.add_argument("--yield-stress", type=float, help="initial yield stress [MPa]")
    p.add_argument("--hardening", type=float, help="d(stress)/d(plastic strain) [MPa]")
    p.add_argument("--elements", type=int, default=1, help="axial C3D8 subdivisions (1–100)")
    mode = p.add_mutually_exclusive_group()
    mode.add_argument("--stop-after-load", action="store_true", help="save step 1 only")
    mode.add_argument("--restart-from", type=Path, help="resume unloading from step 1")
    args = p.parse_args()
    try:
        bar = Bar(
            args.length,
            args.width,
            args.height,
            args.force,
            args.young,
            args.poisson,
            args.yield_stress,
            args.hardening,
            args.elements,
        )
        return report(args.out, run(args, bar))
    except (OSError, ValueError, subprocess.TimeoutExpired) as exc:
        p.error(str(exc))


if __name__ == "__main__":
    raise SystemExit(main())
