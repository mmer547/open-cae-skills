"""Generate native solid animation frames and a time-aware ParaView collection."""

import argparse
import csv
import json
import math
import os
import re
import subprocess
from pathlib import Path

import run
from bar import reals
from inspect_out import inspect, number


def cards(interval_s, start_s=0):
    if not math.isfinite(interval_s) or interval_s <= 0:
        raise ValueError("animation interval must be finite and positive")
    if not math.isfinite(start_s) or start_s < 0:
        raise ValueError("animation start must be finite and nonnegative")
    return f"""/ANIM/DT
{reals(start_s, interval_s)}
/ANIM/VECT/DISP
/ANIM/BRICK/TENS/STRESS
/ANIM/BRICK/VONM
/ANIM/BRICK/EPSP
/ANIM/BRICK/OFF
"""


def read_frame(path):
    """Validate the converter's ASCII legacy grid. Wall quads are not solids."""
    lines = iter(path.read_text(encoding="ascii").splitlines())
    if not next(lines, "").startswith("# vtk DataFile Version"):
        raise ValueError("invalid converter output")

    def take(label):
        line = next((s for s in lines if s.strip()), "")
        fields = line.split()
        if not fields or fields[0] != label or (len(fields) < 2 and label != "ASCII"):
            raise ValueError(f"expected {label} in {path.name}")
        return fields

    def values(count, width=1, parse=number):
        for _ in range(count):
            row = next(lines, "").split()
            if len(row) != width:
                raise ValueError(f"truncated or malformed array in {path.name}")
            yield tuple(map(parse, row))

    next(lines, None)
    take("ASCII")
    if take("DATASET")[1:] != ["UNSTRUCTURED_GRID"]:
        raise ValueError("expected an unstructured grid")
    take("FIELD")
    take("TIME")
    t = number(next(lines, ""))
    take("CYCLE")
    int(next(lines, ""))
    points = int(take("POINTS")[1])
    for _ in values(points, 3):
        pass
    cells, total = map(int, take("CELLS")[1:])
    if points < 8 or cells < 1:
        raise ValueError("empty animation mesh")
    widths = []
    for _ in range(cells):
        row = list(map(int, next(lines, "").split()))
        if (
            not row
            or row[0] not in (4, 8)
            or len(row) != row[0] + 1
            or not all(0 <= i < points for i in row[1:])
        ):
            raise ValueError("invalid animation connectivity")
        widths.append(row[0])
    if total != sum(widths) + cells or int(take("CELL_TYPES")[1]) != cells:
        raise ValueError("inconsistent cell count")
    kinds = [k for (k,) in values(cells, parse=int)]
    if any((w, k) not in ((4, 9), (8, 12)) for w, k in zip(widths, kinds)):
        raise ValueError("unsupported animation element")
    if int(take("POINT_DATA")[1]) != points:
        raise ValueError("inconsistent point count")
    if take("SCALARS")[1] != "NODE_ID":
        raise ValueError("missing node identifiers")
    take("LOOKUP_TABLE")
    for _ in values(points, parse=int):
        pass
    if take("VECTORS")[1] != "Displacement":
        raise ValueError("missing displacement vectors")
    displacement = max(math.hypot(*v) for v in values(points, 3))
    if int(take("CELL_DATA")[1]) != cells:
        raise ValueError("inconsistent cell array length")
    arrays = {}
    # The native converter can change the order of scalar arrays.
    required = {
        "ELEMENT_ID",
        "PART_ID",
        "EROSION_STATUS",
        "3DELEM_Element_status",
        "3DELEM_Plastic_Strain",
        "3DELEM_Von_Mises",
    }
    for _ in required:
        name = take("SCALARS")[1]
        if name not in required or name in arrays:
            raise ValueError(f"unexpected or duplicate scalar {name}")
        take("LOOKUP_TABLE")
        arrays[name] = [x for (x,) in values(cells)]
    if take("TENSORS")[1] != "3DELEM_Stress":
        raise ValueError("missing brick stress tensor")
    for _ in values(cells * 3, 3):
        pass
    solid_ids = set()
    deleted = set()
    strain = stress = 0
    for i, kind in enumerate(kinds):
        if kind != 12:
            continue
        element = arrays["ELEMENT_ID"][i]
        active = arrays["3DELEM_Element_status"][i]
        if (
            not element.is_integer()
            or element <= 0
            or element in solid_ids
            or not 0 <= active <= 1
        ):
            raise ValueError("invalid solid ID or activation state")
        solid_ids.add(int(element))
        if active == 0:
            deleted.add(int(element))
        if arrays["3DELEM_Plastic_Strain"][i] < 0 or arrays["3DELEM_Von_Mises"][i] < 0:
            raise ValueError("negative equivalent stress or plastic strain")
        strain = max(strain, arrays["3DELEM_Plastic_Strain"][i])
        stress = max(stress, arrays["3DELEM_Von_Mises"][i])
    if not solid_ids or t < 0:
        raise ValueError("missing solids or invalid animation time")
    metrics = {
        "peak_displacement_m": displacement,
        "peak_plastic_strain": strain,
        "peak_von_mises_Pa": stress,
    }
    return t, solid_ids, deleted, metrics


def convert(folder, case, root):
    """Convert one completed Engine run and publish the index only after validation."""
    folder = Path(folder)
    if not re.fullmatch(r"[A-Za-z0-9_-]+", case):
        raise ValueError("invalid animation case name")
    listing = inspect(folder / f"{case}_0001.out", "engine")
    count = listing.get("animation_frames", 0)
    if listing["issues"] or count < 2:
        raise ValueError("require a completed Engine run and at least two snapshots")
    return convert_frames(folder, case, root, [(folder, listing)])


def convert_frames(folder, case, root, segments):
    """Convert chronologically, keeping each segment's local numbering separate."""
    # Engine can either continue or restart ANIM numbering after a restart.
    notice = re.compile(rf"ANIMATION FILE:\s+({re.escape(case)}A[0-9]+)\s+WRITTEN")
    sources = []
    for directory, listing in segments:
        with (directory / listing["file"]).open(
            encoding="utf-8", errors="replace"
        ) as log:
            names = [m[1] for line in log if (m := notice.fullmatch(line.strip()))]
        if len(names) != listing.get("animation_frames", 0) or len(set(names)) != len(
            names
        ):
            raise ValueError("duplicate or unexpected animation name")
        sources.extend((directory / name, listing) for name in names)
    count = len(sources)
    if count < 2:
        raise ValueError("require at least two snapshots")
    if any(not p.is_file() or not p.stat().st_size for p, _ in sources):
        raise ValueError("missing or empty animation frame")
    tools, env = run.installation(root)
    th = tools["th_to_csv"]
    converter = th.with_name(th.name.replace("th_to_csv", "anim_to_vtk"))
    if not converter.is_file() or not os.access(converter, os.X_OK):
        raise ValueError(f"missing converter: {converter}")
    target = folder / "vtk"
    target.mkdir()
    files = []
    peaks = {}
    ids = None
    inactive = set()
    with (target / "converter.log").open("xb") as log:
        for n, (src, listing) in enumerate(sources, 1):
            path = target / f"{case}A{n:03d}.vtk"
            with path.open("xb") as stream:
                subprocess.run(
                    [converter, src.name],
                    cwd=src.parent,
                    env=env,
                    stdin=subprocess.DEVNULL,
                    stdout=stream,
                    stderr=log,
                    check=True,
                    timeout=120,
                )
            t, solids, deleted, metrics = read_frame(path)
            # An output scheduled at the target can land on the next cycle.
            if (
                "target_time" in listing
                and t > listing["target_time"] * 1.00001 + listing["last_step"]
            ):
                raise ValueError("animation beyond Engine target time")
            if files and t <= files[-1]["time"]:
                raise ValueError("animation times must increase")
            if (ids is not None and ids != solids) or not inactive <= deleted:
                raise ValueError("changed solids or reactivated element")
            inactive = deleted
            ids = solids
            for key, value in metrics.items():
                peaks[key] = max(peaks.get(key, 0), value)
            files.append({"name": path.name, "time": t})
    index = target / f"{case}.vtk.series"
    with index.open("x", encoding="utf-8") as stream:
        json.dump(
            {"file-series-version": "1.0", "files": files},
            stream,
            indent=2,
            allow_nan=False,
        )
    return {
        "collection": index.relative_to(folder).as_posix(),
        "frames": count,
        "first_time_s": files[0]["time"],
        "final_time_s": files[-1]["time"],
        "solids": len(ids),
        "deactivated_count": len(inactive),
        "deactivated_ids": sorted(inactive),
        **peaks,
    }


def prepare(source, frames, start_s):
    old = json.loads((source / "result.json").read_text(encoding="utf-8"))
    case, ranks, tol = old["case"], old["ranks"], old["tolerance"]
    if (
        old["status"] not in ("generated", "within_limits", "review")
        or "stop_s" in old
        or not isinstance(old["inputs_si"], dict)
        or type(ranks) is not int
        or not math.isfinite(tol)
        or tol < 0
    ):
        raise ValueError("expected a continuous benchmark from run.py")
    args, ref, starter, engine = run.prepare(case, old["inputs_si"], ranks)
    if (
        old["inputs_si"] != args
        or old["reference"] != ref
        or (source / f"{case}_0000.rad").read_text("ascii") != starter
        or (source / f"{case}_0001.rad").read_text("ascii") != engine
    ):
        raise ValueError("source does not match generated benchmark")
    if not 2 <= frames <= 999:
        raise ValueError("use 2 to 999 frames")
    interval = (ref["end_s"] - start_s) / frames
    result = {
        "case": case,
        "ranks": ranks,
        "status": "generated",
        "inputs_si": args,
        "reference": ref,
        "tolerance": tol,
        "animation_start_s": start_s,
        "animation_interval_s": interval,
    }
    return result, starter, engine + cards(interval, start_s)


def main():
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument("source", type=Path, help="unaltered run.py benchmark")
    parser.add_argument("out", type=Path, help="new output directory")
    parser.add_argument(
        "--frames", type=int, default=24, help="target number of snapshots"
    )
    parser.add_argument(
        "--start-s", type=float, default=0, help="first requested output time [s]"
    )
    parser.add_argument(
        "--execute", action="store_true", help="rerun and convert native frames"
    )
    parser.add_argument("--root", default=os.environ.get("OPENCOURANT_PATH"))
    args = parser.parse_args()
    try:
        if args.source.resolve() in args.out.resolve().parents:
            raise ValueError("keep output outside the source folder")
        result, starter, engine = prepare(args.source, args.frames, args.start_s)
        case = result["case"]
        if args.execute:
            tools, env = run.installation(args.root, result["ranks"])
        args.out.mkdir(parents=True)
        (args.out / f"{case}_0000.rad").write_text(starter, encoding="ascii")
        (args.out / f"{case}_0001.rad").write_text(engine, encoding="ascii")
        if args.execute:
            try:
                run.solve(args.out, result, tools, env)
                result["stage"] = "animation"
                info = convert(args.out, case, args.root)
                result["visualization"] = info
                if info["deactivated_count"] != result["engine"].get(
                    "deleted_solids", 0
                ):
                    result["status"] = "review"
                    result["exceeded"].append("animation_deletion_count")
            except (OSError, ValueError, csv.Error, subprocess.SubprocessError) as exc:
                result.update(status="failed", error=str(exc))
        return run.publish(args.out, result)
    except (OSError, ValueError, ArithmeticError, KeyError, TypeError) as exc:
        parser.error(str(exc))


if __name__ == "__main__":
    raise SystemExit(main())
