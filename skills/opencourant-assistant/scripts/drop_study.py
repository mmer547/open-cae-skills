"""Compare paired impact histories on at least three meshes, coarse to fine."""

import argparse
import csv
import json
import math
import re
from itertools import product
from pathlib import Path

import drop_test
from history import history
from inspect_out import inspect, reached

NATURAL = (
    (-1, -1, -1),
    (1, -1, -1),
    (1, 1, -1),
    (-1, 1, -1),
    (-1, -1, 1),
    (1, -1, 1),
    (1, 1, 1),
    (-1, 1, 1),
)


def gradients():
    # Trilinear HEX8 shape functions at the 2 x 2 x 2 Gauss points.
    q = math.sqrt(1 / 3)
    for x, y, z in product((-q, q), repeat=3):
        yield list(
            zip(
                *[
                    (
                        a * (1 + b * y) * (1 + c * z) / 8,
                        b * (1 + a * x) * (1 + c * z) / 8,
                        c * (1 + a * x) * (1 + b * y) / 8,
                    )
                    for a, b, c in NATURAL
                ]
            )
        )


DERIVATIVES = list(gradients())


def volume(points):
    xyz = list(zip(*points))
    total = 0
    for deriv in DERIVATIVES:
        (a, b, c), (d, e, f), (g, h, i) = (
            [sum((x - axis[0]) * w for x, w in zip(axis, row)) for axis in xyz]
            for row in deriv
        )
        det = a * (e * i - f * h) - b * (d * i - f * g) + c * (d * h - e * g)
        if not math.isfinite(det) or det <= 0:
            raise ValueError("invalid volume at HEX8 integration point")
        total += det
    return total


def signature(origin):
    if "layers" in origin:
        return "frustum"
    if not re.fullmatch("[a-f0-9]{64}", origin.get("source_sha256", "")):
        raise ValueError("regenerate imported meshes with source hashes")
    assembly = origin.get("assembly", {})
    return (
        origin["source_sha256"],
        origin.get("stl_unit"),
        origin.get("source_part"),
        origin.get("solid_index"),
        assembly.get("mode"),
        [
            (p["id"], p["source_index"], p["solid_index"], p["source_sha256"])
            for p in assembly.get("parts", [])
        ],
    )


def read(folder, meshfile):
    data = json.loads((folder / "result.json").read_bytes())
    if data["case"] != "impact" or data["status"] != "within_limits":
        raise ValueError(f"{folder}: expected a paired drop within limits")
    mesh = (
        drop_test.imported(meshfile)
        if meshfile
        else drop_test.specimen(data["mesh"]["layers"])
    )
    xyz, bricks, ref_volume, origin = mesh
    inputs = data["inputs_si"]
    expected, starters, engine = drop_test.prepare(
        mesh, inputs, data["ranks"], data["frames_requested"]
    )
    if any(expected[k] != data[k] for k in ("mesh", "reference", "limits")):
        raise ValueError("changed mesh, reference or limits")
    volumes = [volume([xyz[i - 1] for i in b]) for b in bricks]
    if not math.isclose(sum(volumes), ref_volume, rel_tol=1e-8):
        raise ValueError("integrated and reported mesh volumes disagree")
    row = {"solids": len(bricks), "volume_m3": ref_volume}
    if meshfile:
        row["size_m"] = origin["size_m"]
    else:
        row["layers"] = origin["layers"]
    ref = data["reference"]
    for name in ("control", "failure"):
        sub = folder / name
        part = data["runs"][name]
        if (
            part["issues"]
            or part["stage"] != "completed"
            or (sub / "impact_0000.rad").read_text("ascii") != starters[name]
            or (sub / "impact_0001.rad").read_text("ascii") != engine
        ):
            raise ValueError(f"{sub}: changed decks or incomplete run")
        listing = inspect(sub / "impact_0001.out", "engine")
        if (
            listing["issues"]
            or not reached(listing, ref["end_s"])
            or {"threads": 1, **listing} != {"threads": 1, **part["engine"]}
            or listing["domains"] != data["ranks"]
            or listing.get("threads", 1) != 1
            or listing["processes"] != data["ranks"]
        ):
            raise ValueError(f"{sub}: inconsistent Engine listing")
        measured = drop_test.measure(sub, data, listing)
        # Runs from the initial drop_test release predate CSV fingerprints.
        if "history_sha256" not in part:
            del measured["history_sha256"]
        if any(measured[k] != part[k] for k in measured):
            raise ValueError(f"{sub}: history and result disagree")
        observed = measured["observed"]
        ids = observed["deleted_ids"]
        if name == "control" and ids:
            raise ValueError("control lost elements")
        row[name] = {
            "last_sample_s": observed["final_s"],
            "deleted_count": len(ids),
            "deleted_volume_fraction": math.fsum(volumes[i - 1] for i in ids)
            / ref_volume,
        }
    return data, row, signature(origin)


def sample(path, t, ref, listing, gravity):
    """Linearly interpolate the cumulative wall impulse and reported plastic work."""
    previous = None
    selected = None
    impulse_scale = ref["mass_kg"] * ref["impact_speed_m_s"]
    for r in history(
        path,
        ref,
        listing,
        ("PLASTIC WORK", "TIME STEP", "Z-MOMENTUM"),
        [("Wall 1 Floor", 1)],
    ):
        if previous is None:
            initial_p = r[3]
        if (
            r[1] < 0
            or r[4] > 0
            or (
                previous
                and (
                    r[1] < previous[1] - 2e-6 * ref["impact_kinetic_J"]
                    or r[4] > previous[4] + 2e-6 * impulse_scale
                )
            )
        ):
            raise ValueError("reversed cumulative plastic work or wall impulse")
        if selected is None and r[0] >= t and previous is not None:
            factor = (t - previous[0]) / (r[0] - previous[0])
            work, pz, wall = (
                previous[i] + factor * (r[i] - previous[i]) for i in (1, 3, 4)
            )
            balance = pz - initial_p + ref["mass_kg"] * gravity * t
            error = abs(wall + balance) / impulse_scale
            if error > drop_test.LIMITS["momentum"]:
                raise ValueError("inconsistent impulse at common time")
            selected = {
                "wall_impulse_N_s": -wall,
                "plastic_work_J": work,
                "momentum_error": error,
            }
        previous = r
    if selected is None:
        raise ValueError("no common history sample")
    return selected


def spread(values):
    # No division by an individual near-zero result. Exact zero throughout is stable.
    scale = max(map(abs, values))
    return (max(values) - min(values)) / scale if scale else 0.0


def compare(rows, tolerance):
    checks = {}
    for case in ("control", "failure"):
        for key in ("wall_impulse_N_s", "plastic_work_J", "deleted_volume_fraction"):
            values = [r[case][key] for r in rows]
            checks[f"{case}.{key}"] = spread(values[-3:])
    exceeded = [k for k, v in checks.items() if v > tolerance]
    return {
        "status": "review" if exceeded else "within_spread",
        "tolerance": tolerance,
        "spread_last_three": checks,
        "exceeded": exceeded,
    }


def study(folders, meshes, tolerance):
    if (
        len(folders) < 3
        or (meshes and len(meshes) != len(folders))
        or not 0 < tolerance < 1
    ):
        raise ValueError(
            "use at least three runs, one mesh per imported run and a tolerance in (0,1)"
        )
    runs = [read(f, m) for f, m in zip(folders, meshes or [None] * len(folders))]
    first, _, origin = runs[0]
    rows = [r[1] for r in runs]
    for data, _, model in runs:
        if (
            model != origin
            or data["inputs_si"] != first["inputs_si"]
            or data["ranks"] != first["ranks"]
        ):
            raise ValueError("keep geometry, material, drop and ranks fixed")
        if not math.isclose(
            data["reference"]["end_s"], first["reference"]["end_s"], rel_tol=1e-8
        ):
            raise ValueError("use the same post-impact duration")
    if any(
        a["solids"] >= b["solids"] or (meshes and a["size_m"] <= b["size_m"])
        for a, b in zip(rows, rows[1:])
    ):
        raise ValueError("order distinct meshes from coarse to fine")
    t = min(
        row[name]["last_sample_s"] for row in rows for name in ("control", "failure")
    )
    if t <= first["reference"]["contact_s"]:
        raise ValueError("no common post-impact samples")
    for folder, (data, row, _) in zip(folders, runs):
        for name in ("control", "failure"):
            row[name].update(
                sample(
                    folder / name / "impactT01.csv",
                    t,
                    data["reference"],
                    data["runs"][name]["engine"],
                    data["inputs_si"]["gravity"],
                )
            )
    return {
        "common_time_s": t,
        "deletion_basis": "all_engine_notifications_through_end",
        "all_histories_fingerprinted": all(
            "history_sha256" in d["runs"][k]
            for d, _, _ in runs
            for k in ("control", "failure")
        ),
        "from_release_s": t + first["reference"]["time_offset_s"],
        "inputs_si": first["inputs_si"],
        "ranks": first["ranks"],
        "rows": rows,
        **compare(rows, tolerance),
    }


def main():
    p = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    p.add_argument("folders", type=Path, nargs="+")
    p.add_argument("--meshes", type=Path, nargs="+")
    p.add_argument("--tolerance", type=float, default=0.05)
    p.add_argument("--out", type=Path, help="new JSON report")
    args = p.parse_args()
    try:
        result = study(args.folders, args.meshes, args.tolerance)
        payload = json.dumps(result, allow_nan=False, indent=2)
        if args.out:
            with args.out.open("x", encoding="utf-8") as f:
                f.write(payload + "\n")
        print(payload)
        return int(result["status"] == "review")
    except (
        ArithmeticError,
        OSError,
        ValueError,
        TypeError,
        KeyError,
        IndexError,
        csv.Error,
    ) as exc:
        p.error(str(exc))


if __name__ == "__main__":
    raise SystemExit(main())
