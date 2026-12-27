"""Fit a uniaxial linear-hardening LAW2 and check a separate tensile test."""

import argparse
import csv
import hashlib
import io
import math
import os
import subprocess
from bisect import bisect_left
from pathlib import Path
from statistics import fmean

import run
from history import history
from inspect_out import number

STRESS = {"Pa": 1, "MPa": 1e6}
STRAIN = {"ratio": 1, "percent": 0.01}


def specimen(path, columns, args):
    raw = path.read_bytes()
    reader = csv.reader(io.StringIO(raw.decode("utf-8-sig")), strict=True)
    header = [s.strip() for s in next(reader, [])]
    if len(set(columns)) != 2 or any(header.count(k) != 1 for k in columns):
        raise ValueError(f"expected distinct, unique columns {columns} in {path}")
    i, j = map(header.index, columns)
    source = []
    padded = False
    for row in reader:
        if len(row) != len(header):
            raise ValueError(f"bad row width at line {reader.line_num}")
        if not row[i].strip() and not row[j].strip():
            padded = True
            continue
        if padded:
            raise ValueError("internal gap in specimen history")
        x = number(row[i]) * STRAIN[args.strain_unit]
        y = number(row[j]) * STRESS[args.stress_unit]
        if not math.isfinite(y):
            raise ValueError("stress outside numeric range")
        source.append((x, y))
    if not source:
        raise ValueError("empty specimen")
    peak = max(source, key=lambda p: p[1])
    if peak[0] < args.plastic[1] or source[0][0] > args.elastic[0]:
        raise ValueError(
            "windows must be covered before the first maximum nominal stress"
        )
    # Follow the loading branch in acquisition order. Duplicates and small
    # instrument jitter are skipped, never sorted together with unloading.
    curve = []
    for e, s in source:
        if curve and e <= curve[-1][0]:
            if curve[-1][0] >= args.elastic[0] and curve[-1][0] - e > 1e-5:
                raise ValueError("unloading in fit or check interval")
            continue
        true_stress = s * (1 + e)
        if not math.isfinite(true_stress):
            raise ValueError("true stress outside numeric range")
        curve.append((e, true_stress))
        if e >= args.plastic[1]:
            break
    for a, b in (args.elastic, (args.elastic[1], args.plastic[0]), args.plastic):
        points = [a] + [x for x, _ in curve if a < x < b] + [b]
        if max(y - x for x, y in zip(points, points[1:])) > (b - a) * 0.2:
            raise ValueError("too few distinct samples or a gap in strain coverage")
    return curve, {
        "file": path.name,
        "sha256": hashlib.sha256(raw).hexdigest(),
        "columns": columns,
        "samples": len(source),
        "retained_through_window": len(curve),
        "peak_nominal_stress_Pa": peak[1],
        "engineering_strain_at_peak": peak[0],
    }


def interpolate(curve, x):
    i = bisect_left(curve, (x,))
    if i == len(curve) or x < curve[0][0]:
        raise ValueError("comparison would require extrapolation")
    if x == curve[i][0]:
        return curve[i][1]
    a, b = curve[i - 1]
    c, d = curve[i]
    return b + (d - b) * (x - a) / (c - a)


def grid(lo, hi, points):
    # Midpoints avoid extrapolation past the last completed solver cycle.
    return [lo + (hi - lo) * (i + 0.5) / points for i in range(points)]


def line(points):
    xs, ys = zip(*points)
    x, y = fmean(xs), fmean(ys)
    slope = math.fsum((a - x) * (b - y) for a, b in points) / math.fsum(
        (a - x) ** 2 for a in xs
    )
    intercept = y - slope * x
    ss = math.fsum((a - y) ** 2 for a in ys)
    residual = math.fsum((b - slope * a - intercept) ** 2 for a, b in points)
    return slope, intercept, 1 - residual / ss if ss else None


def fit(curve, args):
    elastic = [(math.log1p(e), interpolate(curve, e)) for e in grid(*args.elastic, 50)]
    young, offset, r2 = line(elastic)
    if young <= 0 or r2 is None or r2 < 0.98:
        raise ValueError("check elastic interval, units or measurement noise")
    plastic = []
    for e in grid(*args.plastic, 50):
        stress = interpolate(curve, e)
        plastic.append((math.log1p(e) - stress / young, stress))
    if min(p for p, _ in plastic) <= 0:
        raise ValueError("plastic fit window contains elastic points")
    hardening, yield_stress, quality = line(plastic)
    if (
        not math.log1p(args.elastic[1])
        < yield_stress / young
        < math.log1p(args.plastic[0])
    ):
        raise ValueError("fitted yield must lie between the requested windows")
    return {
        "young": young,
        "yield_stress": yield_stress,
        "hardening": hardening,
        "density": args.density,
        "strain": args.plastic[1],
    }, {"elastic_intercept_Pa": offset, "elastic_r2": r2, "plastic_r2": quality}


def score(predicted, actual):
    residuals = [x - y for x, y in zip(predicted, actual)]
    rms = math.hypot(*residuals) / math.sqrt(len(residuals))
    peak = max(actual)
    if peak <= 0:
        raise ValueError("nonpositive validation stress")
    return {
        "rmse_Pa": rms,
        "peak_Pa": peak,
        "nrmse": rms / peak,
        "max_abs_error_Pa": max(map(abs, residuals)),
        "bias_Pa": fmean(residuals),
    }


def solver_curve(folder, result):
    inputs = result["inputs_si"]
    case = result["case"]
    # In a failure run the second, intact specimen is the stress reference.
    gauge = "Gauge 2 control" if case == "failure" else "Gauge 1 coupon"
    rows = history(
        folder / f"{case}T01.csv",
        result["reference"],
        result["engine"],
        [],
        [("Grip 5 grip", 1), (gauge, 3)],
    )
    curve = []
    for _, dx, off, sx, _ in rows:
        e = dx / inputs["side"]
        if off != 1 or (curve and e <= curve[-1][0]):
            raise ValueError("invalid solver coupon response")
        curve.append((e, sx))
    return curve


def compare(folder, result, train, test, grid_x):
    p = result["inputs_si"]
    holdout = [interpolate(test, x) for x in grid_x]
    fitted = [interpolate(train, x) for x in grid_x]
    theoretical = []
    for x in grid_x:
        strain = math.log1p(x)
        plastic = max(
            0, (p["young"] * strain - p["yield_stress"]) / (p["young"] + p["hardening"])
        )
        theoretical.append(p["young"] * (strain - plastic))
    metrics = result["stress_errors"] = {
        "analytical_vs_fit": score(theoretical, fitted),
        "analytical_vs_check": score(theoretical, holdout),
    }
    columns = {
        "engineering_strain": grid_x,
        "fit_true_Pa": fitted,
        "check_true_Pa": holdout,
        "analytical_Pa": theoretical,
    }
    if "observed" in result:
        solved = solver_curve(folder, result)
        prediction = [interpolate(solved, x) for x in grid_x]
        columns["solver_Pa"] = prediction
        metrics["solver_vs_check"] = score(prediction, holdout)
        metrics["solver_vs_analytical"] = score(prediction, theoretical)
    with (folder / "comparison.csv").open("x", newline="", encoding="ascii") as stream:
        writer = csv.writer(stream)
        writer.writerow(columns)
        writer.writerows(zip(*columns.values()))
    issues = result["issues"]
    if "fracture" in result:
        f = result["fracture"]
        predicted = result.get("observed", {}).get("failure_strain", f["fit"])
        f.update(predicted=predicted, relative_error=abs(predicted / f["check"] - 1))
        if f["relative_error"] > result["limit"]:
            issues.append("fracture_onset")
    for key, m in metrics.items():
        if m["nrmse"] > result["limit"]:
            issues.append(key)
    if abs(result["fit"]["elastic_intercept_Pa"]) > 0.05 * p["yield_stress"]:
        issues.append("elastic_intercept")
    if issues:
        result["status"] = "review"


def main():
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument("train", type=Path)
    parser.add_argument("check", type=Path)
    parser.add_argument("out", type=Path)
    for role in ("fit", "check"):
        parser.add_argument(
            f"--{role}-columns",
            nargs=2,
            default=["strain", "stress"],
            metavar=("STRAIN", "STRESS"),
        )
    parser.add_argument("--strain-unit", required=True, choices=STRAIN)
    parser.add_argument("--stress-unit", required=True, choices=STRESS)
    for window in ("elastic", "plastic"):
        parser.add_argument(
            "--" + window,
            type=float,
            nargs=2,
            required=True,
            metavar=("FROM", "TO"),
            help="engineering strain ratios, before necking",
        )
    parser.add_argument("--density", type=float, required=True, help="kg/m^3")
    parser.add_argument(
        "--onset-plastic",
        nargs=2,
        type=float,
        metavar=("FIT", "CHECK"),
        help="optional local equivalent plastic strains at damage onset (ratios)",
    )
    parser.add_argument(
        "--limit",
        type=float,
        required=True,
        help="normalized RMS stress error and relative onset error",
    )
    parser.add_argument("--execute", action="store_true")
    parser.add_argument("--root", default=os.environ.get("OPENCOURANT_PATH"))
    args = parser.parse_args()
    try:
        a, b = args.elastic
        c, d = args.plastic
        if not (0 <= a < b < c < d <= 0.05 and 0 < args.limit < 1):
            raise ValueError(
                "use ordered strain ratios <=0.05 and a limit between 0 and 1"
            )
        train, source = specimen(args.train, args.fit_columns, args)
        check, validation = specimen(args.check, args.check_columns, args)
        points = grid(a, d, 100)
        if (
            source["sha256"] == validation["sha256"]
            and args.fit_columns[1] == args.check_columns[1]
        ) or all(interpolate(train, x) == interpolate(check, x) for x in points):
            raise ValueError("provide a separate validation specimen")
        params, stats = fit(train, args)
        case = "plastic"
        if args.onset_plastic:
            if not all(math.isfinite(v) and v > 0 for v in args.onset_plastic):
                raise ValueError("use positive local plastic strains at onset")
            params["failure_strain"] = args.onset_plastic[0]
            case = "failure"
        inputs, ref, starter, engine = run.prepare(case, params, 1)
        result = {
            "status": "generated",
            "case": case,
            "ranks": 1,
            "inputs_si": inputs,
            "reference": ref,
            "tolerance": 0.02,
            "fit": stats,
            "training": source,
            "validation": validation,
            "strain_unit": args.strain_unit,
            "stress_unit": args.stress_unit,
            "elastic": args.elastic,
            "plastic": args.plastic,
            "limit": args.limit,
            "issues": [],
            "material_args": [
                v
                for key, val in params.items()
                if key != "strain"
                for v in ("--" + key.replace("_", "-"), str(val))
            ],
        }
        if args.onset_plastic:
            result["fracture"] = {
                "fit": args.onset_plastic[0],
                "check": args.onset_plastic[1],
            }
        if args.execute:
            tools, env = run.installation(args.root)
        args.out.mkdir(parents=True)
        (args.out / f"{case}_0000.rad").write_text(starter, encoding="ascii")
        (args.out / f"{case}_0001.rad").write_text(engine, encoding="ascii")
        try:
            if args.execute:
                run.solve(args.out, result, tools, env)
            result["stage"] = "independent_comparison"
            compare(args.out, result, train, check, points)
        except (
            OSError,
            ValueError,
            ArithmeticError,
            subprocess.SubprocessError,
            csv.Error,
        ) as exc:
            result.update(status="failed", error=str(exc))
        return run.publish(args.out, result)
    except (ValueError, OSError, ArithmeticError, csv.Error) as exc:
        parser.error(str(exc))


if __name__ == "__main__":
    raise SystemExit(main())
