"""Paired free drops of a deformable solid, with and without element failure."""

import argparse
import csv
import hashlib
import json
import math
import os
import re
import subprocess
from pathlib import Path

import bar
import checkpoint
import coupon
import deck
import run
import visualize
from bar import ints, reals
from history import history
from volume_mesh import interfaces

DEFAULTS = {
    "height": 0.1,
    "gravity": 9.80665,
    "young": 1e7,
    "poisson": 0.25,
    "density": 1000.0,
    "yield_stress": 8e4,
    "hardening": 1e6,
    "failure_strain": 0.07,
}
# Screening limits for this demonstration, not material or product specifications.
LIMITS = {
    "mass": 0.001,
    "contact_time": 0.02,
    "speed": 0.02,
    "kinetic": 0.02,
    "momentum": 0.02,
    "energy": 0.05,
    "added_mass": 1e-6,
}


def specimen(layers):
    """A square frustum, 10 mm at the base and 24 mm at the top."""
    if not 5 <= layers <= 100:
        raise ValueError("use 5 to 100 axial layers")
    nodes, bricks = [], []
    for i in range(layers + 1):
        w = 0.005 + 0.007 * i / layers
        nodes.extend((x, y, 0.06 * i / layers) for y in (-w, 0, w) for x in (-w, 0, w))
        if i < layers:
            for off in (1, 2, 4, 5):
                bricks.append([9 * i + off + j for j in (0, 1, 4, 3, 9, 10, 13, 12)])
    volume = 0.06 * (0.01**2 + 0.01 * 0.024 + 0.024**2) / 3
    return nodes, bricks, volume, {"layers": layers}


def imported(path):
    raw = path.read_bytes()
    data = json.loads(raw)
    xyz, bricks = data["nodes_m"], data["bricks"]
    q = data["quality"]
    volume = q["volume_m3"]
    if (
        not isinstance(xyz, list)
        or not isinstance(bricks, list)
        or not xyz
        or not bricks
        or len(bricks) != q["brick_count"]
        or len(xyz) != q["node_count"]
        or not math.isfinite(volume)
        or volume <= 0
        or any(
            len(v) != 3
            or not all(type(x) in (int, float) and math.isfinite(x) for x in v)
            for v in xyz
        )
        or any(
            len(b) != 8 or not all(type(i) is int and 1 <= i <= len(xyz) for i in b)
            for b in bricks
        )
    ):
        raise ValueError("invalid SI coordinates, HEX8 connectivity, counts or volume")
    origin = {"mesh_sha256": hashlib.sha256(raw).hexdigest(), "source": path.name}
    for field in ("source_sha256", "source_part", "solid_index", "stl_unit", "size_m"):
        if field in data:
            origin[field] = data[field]
    if "assembly" in data:
        assembly = data["assembly"]
        if assembly["mode"] != "bonded":
            raise ValueError("run independent parts separately with part-*/mesh.json")
        parts = assembly["parts"]
        if not isinstance(parts, list) or len(parts) < 2:
            raise ValueError("expected multiple parts")
        if interfaces(bricks, parts, "bonded") != assembly["interfaces"]:
            raise ValueError("inconsistent bonded interfaces")
        volumes = []
        for part in parts:
            quality = part["quality"]
            size = part["last_solid"] - part["first_solid"] + 1
            if quality["brick_count"] != size or not quality["volume_m3"] > 0:
                raise ValueError("invalid part count or volume")
            volumes.append(quality["volume_m3"])
        if not math.isclose(volume, math.fsum(volumes), rel_tol=1e-10):
            raise ValueError("inconsistent assembly volume")
        origin["assembly"] = assembly
    else:
        # Unlabelled detached bodies would pass through each other in this deck.
        interfaces(
            bricks, [{"id": 1, "first_solid": 1, "last_solid": len(bricks)}], "bonded"
        )
    return xyz, bricks, volume, origin


def prepare(mesh, params, ranks, frames):
    xyz, bricks, volume, origin = mesh
    p = params
    if not 1 <= ranks <= len(bricks) or not (frames == 0 or 2 <= frames <= 200):
        raise ValueError("use 1 to solid count ranks and 0 or 2 to 200 frames")
    if not all(
        math.isfinite(v) and (v > 0 or k in ("poisson", "hardening") and v == 0)
        for k, v in p.items()
    ):
        raise ValueError(
            "use finite positive parameters (Poisson ratio and hardening may be zero)"
        )
    if (
        p["poisson"] >= 0.5
        or p["yield_stress"] >= p["young"]
        or p["approach"] > p["height"]
    ):
        raise ValueError(
            "use Poisson ratio below 0.5, yield below E and approach <= height"
        )
    g, h, gap = p["gravity"], p["height"], p["approach"]
    speed = math.sqrt(2 * g * h)
    initial = math.sqrt(2 * g * (h - gap))
    # Rationalized to avoid cancellation for a short, near-impact approach.
    contact = 2 * gap / (initial + speed)
    low = min(range(len(xyz)), key=lambda i: xyz[i][2])
    bottom = xyz[low][2]
    depth = max(z for _, _, z in xyz) - bottom
    transit = depth / math.sqrt(p["young"] / p["density"])
    window = p.get("post_time", 6 * transit)
    end = contact + window
    interval = transit / 80
    if not all(
        math.isfinite(x) and x > 0
        for x in (interval, contact, end, volume * p["density"], speed)
    ):
        raise ValueError("invalid height, volume or flight duration")
    if end / interval > 250000:
        raise ValueError(
            "reduce approach or increase specimen depth to limit output size"
        )
    tip = low + 1
    gauge = next((i for i, b in enumerate(bricks, 1) if tip in b), None)
    if not gauge:
        raise ValueError("lowest node is unconnected")
    ref = {
        "contact_s": contact,
        "time_offset_s": initial / g,
        "impact_speed_m_s": speed,
        "initial_speed_m_s": initial,
        "mass_kg": volume * p["density"],
        "impact_kinetic_J": volume * p["density"] * g * h,
        "end_s": end,
        "interval_s": interval,
        "tip": tip,
        "gauge": gauge,
    }
    # Full quadrature matters for the mass of distorted tetrahedron-derived bricks.
    parts = (
        origin["assembly"]["parts"]
        if "assembly" in origin
        else [{"id": 1, "first_solid": 1, "last_solid": len(bricks)}]
    )
    body = bar.solid(18)
    for part in parts:
        pid = part["id"]
        title = f"Specimen {pid}" if len(parts) > 1 else "Specimen"
        body += f"/PART/{pid}\n{title}\n{ints(1, 1)}\n"
    body += "/NODE\n"
    body += "".join(
        ints(i) + reals(x, y, z - bottom + gap) + "\n"
        for i, (x, y, z) in enumerate(xyz, 1)
    )
    for part in parts:
        body += f"/BRICK/{part['id']}\n" + "".join(
            ints(i, *bricks[i - 1]) + "\n"
            for i in range(part["first_solid"], part["last_solid"] + 1)
        )
    body += f"""/GRNOD/GENE/1
All nodes
{ints(1, len(xyz))}
"""
    if initial:
        body += f"""/INIVEL/TRA/1
Downward launch after analytical free fall
{reals(0, 0, -initial)}{ints(1, 0)}
"""
    body += f"""/GRAV/1
Gravity
{ints(0)}{"Z":>10}{ints(0, 0, 1)}          {reals(1, -g)}
/RWALL/PLANE/1
Floor
{ints(0, 0, 1, 0)}
{reals(0)}                    {reals(0)}
{reals(0, 0, 0)}
{reals(0, 0, 1)}
/TH/NODE/1
Bottom
        DZ        VZ
{ints(tip, 0)}tip
/TH/RWALL/2
Wall
       FNZ
{ints(1)}
/TH/BRIC/3
Gauge
        SZ      PLAS       OFF
{ints(gauge)}          solid
/END
"""
    start = bar.header("impact") + coupon.material(1, p)
    failure = f"""/FAIL/JOHNSON/1
{reals(p["failure_strain"], 0, 0, 0, 0)}
{reals(1)}{ints(0, 1)}
"""
    decks = {"control": start + body, "failure": start + failure + body}
    engine = bar.engine_deck("impact", end, interval)
    if frames:
        first = max(0, contact - transit / 2)
        engine += visualize.cards((end - first) / frames, first)
    info = deck.check("impact", decks["failure"], engine)
    result = {
        "case": "impact",
        "status": "generated",
        "ranks": ranks,
        "inputs_si": p,
        "reference": ref,
        "mesh": {**origin, **info, "volume_m3": volume},
        "limits": LIMITS,
        "frames_requested": frames,
        "runs": {},
    }
    return result, decks, engine


def measure(folder, result, engine):
    ref = result["reference"]
    p = result["inputs_si"]
    m = ref["mass_kg"]
    scale = ref["impact_kinetic_J"]
    fields = (
        "MASS",
        "Z-MOMENTUM",
        "KINETIC ENERGY",
        "INTERNAL ENERGY",
        "EXTERNAL WORK",
        "PLASTIC WORK",
        "ADDED MASS",
        "TIME STEP",
    )
    groups = [
        ("Wall 1 Floor", 1),
        (f"Bottom {ref['tip']} tip", 2),
        (f"Gauge {ref['gauge']} solid", 3),
    ]
    rows = history(folder / "impactT01.csv", ref, engine, fields, groups)
    prev = hit = onset = None
    last_off = 1
    peak_strain = peak_stress = energy_error = mass_error = peak_added = 0
    for row in rows:
        (
            t,
            mass,
            pz,
            kinetic,
            internal,
            work,
            plastic,
            added,
            dt,
            wall,
            dz,
            vz,
            off,
            sz,
            strain,
        ) = row
        if dt <= 0 or mass <= 0 or not 0 <= off <= last_off:
            raise ValueError("invalid time step, mass or activation state")
        if prev is None:
            if (
                wall
                or dz
                or off != 1
                or not math.isclose(
                    vz, -ref["initial_speed_m_s"], rel_tol=1e-5, abs_tol=1e-10
                )
            ):
                raise ValueError("unexpected initial state")
            initial_p = pz
            initial_e = kinetic + internal
        if hit is None and wall < 0:
            hit = t
            before_speed = -prev[11]
            before_ke = prev[3]
            resolution = max(dt, prev[8]) + ref["interval_s"]
        if off < 1 and onset is None:
            onset = t
        last_off = off
        peak_strain = max(peak_strain, strain)
        peak_stress = max(peak_stress, abs(sz))
        mass_error = max(mass_error, abs(mass / m - 1))
        peak_added = max(peak_added, abs(added))
        energy_error = max(
            energy_error, abs(internal + kinetic - initial_e - work) / scale
        )
        prev = row
    if hit is None or wall >= 0 or before_speed <= 0 or before_ke <= 0:
        raise ValueError("no resolved approach and wall impulse")
    impulse = -wall
    balance = pz - initial_p + mass * p["gravity"] * t
    ids = [
        int(i)
        for i in re.findall(
            r"(?im)^\s*DELETE SOLID ELEMENT NUMBER\s+(\d+)\s*$",
            (folder / "impact_0001.out").read_text(errors="replace"),
        )
    ]
    if (
        len(ids) != engine.get("deleted_solids", 0)
        or len(ids) != len(set(ids))
        or any(i < 1 or i > result["mesh"]["solids"] for i in ids)
        or (onset is not None and (onset < hit or ref["gauge"] not in ids))
    ):
        raise ValueError("inconsistent deletion record or gauge status")
    observed = {
        "contact_s": hit,
        "contact_from_release_s": hit + ref["time_offset_s"],
        "precontact_speed_m_s": before_speed,
        "precontact_kinetic_J": before_ke,
        "mass_kg": mass,
        "wall_impulse_N_s": impulse,
        "momentum_impulse_N_s": balance,
        "plastic_work_J": plastic,
        "peak_gauge_plastic_strain": peak_strain,
        "peak_abs_gauge_sz_Pa": peak_stress,
        "gauge_damage_s": onset,
        "deleted_ids": sorted(ids),
        "final_gauge_status": off,
        "final_s": t,
    }
    errors = {
        "mass": mass_error,
        "contact_time": abs(hit - ref["contact_s"]) / ref["contact_s"],
        "speed": abs(before_speed / ref["impact_speed_m_s"] - 1),
        "kinetic": abs(before_ke / scale - 1),
        "momentum": abs(impulse - balance) / (m * ref["impact_speed_m_s"]),
        "energy": energy_error,
        "added_mass": peak_added / m,
    }
    # The first nonzero reaction is only located to one output step.
    issues = [
        key
        for key, value in errors.items()
        if value > LIMITS[key]
        and not (key == "contact_time" and abs(hit - ref["contact_s"]) <= resolution)
    ]
    observed["contact_resolution_s"] = resolution
    if ref["gauge"] in ids and off != 0:
        issues.append("gauge not fully inactive at last history sample")
    if resolution > ref["contact_s"] / 5:
        issues.append("underresolved approach")
    return {
        "observed": observed,
        "errors": errors,
        "issues": issues,
        "history_sha256": checkpoint.digest(folder / "impactT01.csv"),
    }


def solve(out, result, tools, env, root):
    for name in ("control", "failure"):
        folder = out / name
        result["stage"] = name
        part = {"case": "impact", "ranks": result["ranks"]}
        result["runs"][name] = part
        invoke = run.launcher(folder, part, tools, env)
        run.start(folder, part, invoke)
        run.advance(folder, part, invoke, 1, result["reference"]["end_s"])
        part["stage"] = "measurement"
        part.update(measure(folder, result, part["engine"]))
        deleted = part["observed"]["deleted_ids"]
        if name == "control" and deleted:
            raise ValueError("control unexpectedly lost elements")
        if result["frames_requested"]:
            part["stage"] = "visualization"
            view = part["visualization"] = visualize.convert(folder, "impact", root)
            pending = sorted(set(deleted) - set(view["deactivated_ids"]))
            unexpected = sorted(set(view["deactivated_ids"]) - set(deleted))
            view.update(
                not_yet_inactive_ids=pending, unreported_inactive_ids=unexpected
            )
            if view["solids"] != result["mesh"]["solids"] or pending or unexpected:
                part["issues"].append("check final frame against Engine deletions")
        part["stage"] = "completed"
    result["stage"] = "comparison"
    a, b = result["runs"].values()
    control, damaged = a["observed"], b["observed"]
    for key in ("mass_kg", "contact_s", "precontact_speed_m_s", "precontact_kinetic_J"):
        if not math.isclose(control[key], damaged[key], rel_tol=1e-5, abs_tol=1e-12):
            b["issues"].append("different pre-impact " + key)
    if (
        damaged["deleted_ids"]
        and min(control["plastic_work_J"], damaged["plastic_work_J"]) <= 0
    ):
        b["issues"].append("deletion without positive plastic work")
    result["response"] = (
        "element_deletion"
        if damaged["deleted_ids"]
        else "plastic_without_deletion"
        if damaged["plastic_work_J"] > 0
        else "elastic"
    )
    result["status"] = "review" if a["issues"] or b["issues"] else "within_limits"


def main():
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument("out", type=Path)
    model = parser.add_mutually_exclusive_group()
    model.add_argument("--mesh", type=Path, help="volume_mesh.py mesh.json (SI)")
    model.add_argument("--layers", type=int, default=20)
    for key, v in DEFAULTS.items():
        parser.add_argument(
            "--" + key.replace("_", "-"), type=float, default=v, help=f"SI, default {v}"
        )
    parser.add_argument(
        "--approach",
        type=float,
        help="simulate last distance [m] after analytic free fall",
    )
    parser.add_argument(
        "--post-time",
        type=float,
        help="duration [s] after predicted impact (default six transit times)",
    )
    parser.add_argument(
        "--frames",
        type=int,
        default=24,
        help="target snapshot count, 0 disables conversion",
    )
    parser.add_argument("--ranks", type=int, default=1)
    parser.add_argument("--execute", action="store_true")
    parser.add_argument("--root", default=os.environ.get("OPENCOURANT_PATH"))
    args = parser.parse_args()
    try:
        params = {k: vars(args)[k] for k in DEFAULTS}
        params["approach"] = args.height if args.approach is None else args.approach
        if args.post_time is not None:
            params["post_time"] = args.post_time
        mesh = imported(args.mesh) if args.mesh else specimen(args.layers)
        result, decks, engine = prepare(mesh, params, args.ranks, args.frames)
        if args.execute:
            tools, env = run.installation(args.root, args.ranks)
        args.out.mkdir(parents=True)
        for name, starter in decks.items():
            folder = args.out / name
            folder.mkdir()
            (folder / "impact_0000.rad").write_text(starter, encoding="ascii")
            (folder / "impact_0001.rad").write_text(engine, encoding="ascii")
        if args.execute:
            try:
                solve(args.out, result, tools, env, args.root)
            except (OSError, ValueError, subprocess.SubprocessError, csv.Error) as exc:
                result.update(status="failed", error=str(exc))
        return run.publish(args.out, result)
    except (ValueError, OSError, TypeError, KeyError, ArithmeticError) as exc:
        parser.error(str(exc))


if __name__ == "__main__":
    raise SystemExit(main())
