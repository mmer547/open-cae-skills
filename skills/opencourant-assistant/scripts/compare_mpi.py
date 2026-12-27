"""Compare an OpenCourant rod run and a local MPI run without starting a solver."""

import argparse
import csv
import json
import math
from itertools import zip_longest
from pathlib import Path

from history import history


def read_result(folder):
    result = json.loads((folder / "result.json").read_text(encoding="utf-8"))
    if not isinstance(result, dict) or result.get("status") != "within_limits":
        raise ValueError(f"expected a verified run in {folder}")
    engine = result["engine"]
    ranks = result["ranks"]
    if (
        type(ranks) is not int
        or ranks < 1
        or engine["domains"] != ranks
        or engine["processes"] != ranks
        or engine["status"] != "completed"
    ):
        raise ValueError("inconsistent Engine process counts or status")
    values = result["observed"]
    if (
        not isinstance(values, dict)
        or not values
        or not all(math.isfinite(x) for x in values.values())
    ):
        raise ValueError("missing or invalid observations")
    return result


def compare(serial, parallel):
    a, b = read_result(serial), read_result(parallel)
    case = a["case"]
    if a["ranks"] != 1 or b["ranks"] <= 1:
        raise ValueError("provide a serial run followed by an MPI run")
    if case not in ("bar", "contact", "drop") or any(
        a[k] != b[k] for k in ("case", "inputs_si", "reference")
    ):
        raise ValueError("expected the same rod case and input parameters")
    for step in ("0000", "0001"):
        name = f"{case}_{step}.rad"
        if (serial / name).read_text("ascii") != (parallel / name).read_text("ascii"):
            raise ValueError(f"input decks differ: {name}")
    if a["observed"].keys() != b["observed"].keys():
        raise ValueError("observation fields differ")
    issues = []
    if a["engine"]["cycles"] != b["engine"]["cycles"]:
        issues.append("cycles")
    for key, value in a["observed"].items():
        if not math.isclose(value, b["observed"][key], rel_tol=1e-5, abs_tol=1e-12):
            issues.append(f"observed.{key}")

    ref = dict(a["reference"])
    labels = ["time_s", "internal_J", "kinetic_J", "momentum_x_kg_m_s"]
    if case == "bar":
        ref["interval_s"] = ref["arrival_s"] / 200
        groups = [(f"Free end {4 * (a['inputs_si']['cells'] + 1)} tip", 2)]
    else:
        groups = [("Wall 1 Ground", 1), ("Nose 1 nose", 2)]
        labels.append("wall_impulse_N_s")
    labels.extend(("dx_m", "vx_m_s"))

    def samples(folder, result):
        return history(
            folder / f"{case}T01.csv",
            ref,
            result["engine"],
            ("INTERNAL ENERGY", "KINETIC ENERGY", "X-MOMENTUM"),
            groups,
        )

    maxima = dict.fromkeys(labels, 0.0)
    first = {}
    count = 0
    for left, right in zip_longest(samples(serial, a), samples(parallel, b)):
        if left is None or right is None:
            raise ValueError("different history lengths")
        count += 1
        for name, x, y in zip(labels, left, right):
            maxima[name] = max(maxima[name], abs(x - y))
            if not math.isclose(x, y, rel_tol=1e-5, abs_tol=1e-12):
                first.setdefault(name, left[0])
    issues.extend(f"history.{key}" for key in first)
    return {
        "status": "review" if issues else "matched",
        "case": case,
        "mpi_ranks": b["ranks"],
        "samples": count,
        "max_abs_difference": maxima,
        "first_mismatch_s": first,
        "issues": issues,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("serial", type=Path)
    parser.add_argument("parallel", type=Path)
    args = parser.parse_args()
    try:
        result = compare(args.serial, args.parallel)
        print(json.dumps(result, allow_nan=False))
    except (
        OSError,
        csv.Error,
        ValueError,
        KeyError,
        TypeError,
        OverflowError,
    ) as error:
        parser.error(str(error))
    return int(bool(result["issues"]))


if __name__ == "__main__":
    raise SystemExit(main())
