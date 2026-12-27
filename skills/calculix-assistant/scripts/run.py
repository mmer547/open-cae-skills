"""Generate or solve a C3D8 elastic or elastoplastic tension benchmark."""

import argparse
import hashlib
import json
import re
import shutil
import subprocess
from pathlib import Path

from ccx_results import evaluate
from tension import Bar


def digest(path):
    with path.open("rb") as stream:
        h = hashlib.sha256()
        for chunk in iter(lambda: stream.read(1 << 20), b""):
            h.update(chunk)
        return h.hexdigest()


def checkpoint(folder, bar, solver):
    deck = folder / "test.inp"
    state = folder / "test.rout"
    if deck.read_bytes() != bar.deck((1,)).encode("ascii"):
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
    if saved != checkpoint(source, bar, solver):
        raise ValueError("restart file or solver differs from checked load step")
    out.mkdir()
    target = out / "test.rin"
    shutil.copyfile(source / "test.rout", target)
    if digest(target) != saved["restart_sha256"]:
        raise ValueError("restart copy mismatch")


def solve(out, solver):
    log = out / "solver.log"
    with log.open("xb") as stream:
        process = subprocess.run(
            [solver, "test"], cwd=out, stdout=stream, stderr=subprocess.STDOUT, timeout=120
        )
    text = log.read_text(encoding="utf8", errors="replace")
    if process.returncode or "*ERROR" in text or "Job finished" not in text:
        raise ValueError(f"CalculiX did not finish successfully, see {log}")
    version = re.search(r"CalculiX Version ([\d.]+)", text)
    return version.group(1) if version else "unknown"


def run(args, bar):
    if (args.stop_after_load or args.restart_from) and not bar.plastic:
        raise ValueError("restart options require the elastoplastic model")
    if args.restart_from and not args.execute:
        raise ValueError("--restart-from requires --execute and a trusted load directory")
    steps = (1, 2) if bar.plastic and not args.stop_after_load else (1,)
    if args.restart_from:
        steps = (2,)
    solver = None
    if args.execute:
        location = shutil.which(args.ccx)
        if not location:
            raise ValueError("cannot find CalculiX, specify --ccx PATH")
        solver = Path(location).resolve()

    out = args.out
    if args.restart_from:
        restore(args.restart_from, out, bar, solver)
    else:
        out.mkdir()
    (out / "test.inp").write_bytes(bar.deck(steps).encode("ascii"))
    peak = bar.reference(1.0)
    result = dict(
        executed=args.execute,
        status="generated",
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
        if args.stop_after_load and result["status"] == "within_limits":
            state = checkpoint(out, bar, solver)
            (out / "checkpoint.json").write_text(json.dumps(state), encoding="utf8")
    (out / "result.json").write_text(
        json.dumps(result, indent=2, allow_nan=False) + "\n", encoding="utf8"
    )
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
        )
        result = run(args, bar)
    except (OSError, ValueError, subprocess.TimeoutExpired) as exc:
        p.error(str(exc))
    print(json.dumps(result, allow_nan=False))
    return 1 if result["status"] == "review" else 0


if __name__ == "__main__":
    raise SystemExit(main())
