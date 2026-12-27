"""Read three completed rod runs and estimate combined space/time sensitivity."""

import argparse
import csv
import json
import math
import re
from pathlib import Path

import run
from inspect_out import inspect, reached

QUANTITY = {
    "bar": "arrival_s",
    "contact": "wall_impulse_N_s",
    "drop": "impact_speed_m_s",
}


def read(folder):
    if (folder / "state.json").is_file():
        state = json.loads((folder / "state.json").read_text(encoding="utf-8"))
        if (
            state["solver"] != "opencourant"
            or state["status"] != "complete"
            or not re.fullmatch(r"attempt-[A-Za-z0-9_-]+", state["attempt"])
        ):
            raise ValueError("expected a completed OpenCourant batch job")
        folder = folder / state["attempt"] / "case"
    data = json.loads((folder / "result.json").read_text(encoding="utf-8"))
    case = data["case"]
    if case not in QUANTITY or data["status"] != "within_limits" or "stop_s" in data:
        raise ValueError("expected a verified continuous rod run")
    args, ref, starter, engine = run.prepare(case, data["inputs_si"], data["ranks"])
    if (
        args != data["inputs_si"]
        or ref != data["reference"]
        or (folder / f"{case}_0000.rad").read_text("ascii") != starter
        or (folder / f"{case}_0001.rad").read_text("ascii") != engine
    ):
        raise ValueError("input decks or reference changed")
    listing = inspect(folder / f"{case}_0001.out", "engine")
    if (
        listing["issues"]
        or listing.get("deleted_solids")
        or any(listing[k] != data["ranks"] for k in ("domains", "processes"))
        or not reached(listing, ref["end_s"])
    ):
        raise ValueError("inconsistent Engine listing")
    observed = data["observed"]
    data["engine"] = listing
    run.evaluate(folder / f"{case}T01.csv", data)
    if data["status"] != "within_limits" or observed != data["observed"]:
        raise ValueError("history and observations disagree")
    return data


def estimate(values, ratio):
    coarse, medium, fine = values
    a, b = coarse - medium, medium - fine
    if not a or not b:
        return {"status": "review", "reason": "stagnant values"}
    if a / b <= 0:
        return {"status": "review", "reason": "oscillatory differences"}
    if a / b <= 1 or not fine:
        return {"status": "review", "reason": "no positive order or zero denominator"}
    order = math.log(a / b) / math.log(ratio)
    correction = (fine - medium) / (a / b - 1)
    return {
        "status": "estimated",
        "order": order,
        "extrapolated": fine + correction,
        "gci_fine_percent": 125 * abs(correction / fine),
    }


def study(runs):
    case = runs[0]["case"]
    quantity = QUANTITY[case]

    def signature(item):
        return (
            item["case"],
            item["ranks"],
            {k: v for k, v in item["inputs_si"].items() if k != "cells"},
        )

    if any(signature(r) != signature(runs[0]) for r in runs):
        raise ValueError("keep case, material, geometry, loading and ranks fixed")
    counts = [r["inputs_si"]["cells"] for r in runs]
    c, m, f = counts
    if not c < m < f or c * f != m * m:
        raise ValueError("use three equally refined cell counts, coarse to fine")
    values = [r["observed"][quantity] for r in runs]
    return dict(
        case=case,
        quantity=quantity,
        cells=counts,
        values=values,
        ratio=m / c,
        reference=runs[0]["reference"][quantity],
        relative_errors=[r["relative_errors"][quantity] for r in runs],
        **estimate(values, m / c),
    )


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("directories", nargs=3, type=Path)
    parser.add_argument("--report", type=Path, help="new Markdown file")
    args = parser.parse_args()
    try:
        result = study([read(p) for p in args.directories])
        if args.report:
            label, unit = {
                "bar": ("縦波の到達時刻", "s"),
                "contact": ("壁の力積の大きさ", "N·s"),
                "drop": ("衝突直前の速度の大きさ", "m/s"),
            }[result["case"]]
            lines = [
                f"# OpenCourant の分割数と{label}",
                "",
                f"理論値 {result['reference']:.9g} {unit} に対する計算値の相対誤差を示します。",
                "",
                f"| 軸方向要素数 | 計算値 ({unit}) | 相対誤差 |",
                "| ---: | ---: | ---: |",
            ]
            for n, v, e in zip(
                result["cells"], result["values"], result["relative_errors"]
            ):
                lines.append(f"| {n} | {v:.9g} | {e:.4%} |")
            if result["status"] == "estimated":
                lines += [
                    "",
                    f"推定した収束次数は {result['order']:.5g}、外挿値は {result['extrapolated']:.9g} {unit}、最も細かい分割の GCI は {result['gci_fine_percent']:.5g}% です。",
                ]
            else:
                lines += [
                    "",
                    f"推定条件を満たさないため GCI を算出しません（{result['reason']}）。",
                ]
            lines += [
                "",
                "分割数を増やすと安定時間刻みや出力間隔も変わるため、空間と時間を合わせた感度として扱います。",
            ]
            with args.report.open("x", encoding="utf-8") as stream:
                stream.write("\n".join(lines) + "\n")
        print(json.dumps(result, allow_nan=False))
        return int(result["status"] == "review")
    except (
        OSError,
        ValueError,
        KeyError,
        ArithmeticError,
        TypeError,
        csv.Error,
    ) as exc:
        parser.error(str(exc))


if __name__ == "__main__":
    raise SystemExit(main())
