"""Read one OpenCourant Starter or Engine listing without invoking a solver."""

import argparse
import csv
import json
import math
import re
from pathlib import Path


def number(text):
    value = float(text.replace("D", "E").replace("d", "e"))
    if not math.isfinite(value):
        raise ValueError("non-finite number")
    return value


def cycle_data(line, result, lineno):
    fields = line.split()
    cycle = int(fields[0])
    time, step = map(number, fields[1:3])
    index = next(i for i, x in enumerate(fields) if x.endswith("%"))
    error = number(fields[index].removesuffix("%"))
    # Reject clipped or overflowing energy fields, including Fortran stars.
    energies = [number(field) for field in fields[index + 1 :]]
    if len(fields) < index + 5 or step <= 0 or time < result.get("last_time", 0):
        raise ValueError("invalid cycle values")
    if "last_cycle" in result:
        delta = cycle - result["last_cycle"]
        if delta <= 0 or (result.get("print_interval") == 1 and delta != 1):
            raise ValueError("invalid cycle sequence")
    if "first_time" not in result:
        result.update(first_time=time, first_cycle=cycle)
    result["samples"] = result.get("samples", 0) + 1
    if step < result.get("min_step", math.inf):
        result["min_step_line"] = lineno
    if abs(error) > result.get("max_abs_energy_error_percent", -1):
        result["max_error_line"] = lineno
    result.update(
        last_cycle=cycle,
        last_time=time,
        last_step=step,
        min_step=min(result.get("min_step", step), step),
        max_abs_energy_error_percent=max(
            result.get("max_abs_energy_error_percent", 0), abs(error)
        ),
    )
    row = {
        "line": lineno,
        "cycle": cycle,
        "time": time,
        "step": step,
        "error_percent": error,
    }
    row.update(
        zip(("internal", "kinetic_trans", "kinetic_rot", "external_work"), energies)
    )
    if len(energies) == 7:
        row.update(
            mass_error=energies[4], total_mass=energies[5], added_mass=energies[6]
        )
        result["max_abs_added_mass"] = max(
            result.get("max_abs_added_mass", 0), abs(energies[6])
        )
    return row


def inspect(path, stage, *, writer=None, live=False, limits=None):
    result = {"stage": stage, "file": path.name, "normal_termination": False}
    issues = []
    alerts = {}
    table = False
    with path.open(encoding="utf-8", errors="replace") as stream:
        for lineno, line in enumerate(stream, 1):
            line = line.strip().upper()
            if line == "NORMAL TERMINATION":
                if result["normal_termination"]:
                    issues.append("multiple runs in listing")
                result["normal_termination"] = True
            for marker in (
                "NEGATIVE VOLUME",
                "TIME STEP TOO SMALL",
                "SEGMENTATION FAULT",
                "FLOATING POINT EXCEPTION",
            ):
                if marker in line and not re.search(r"\b(NO|0)\s+" + marker, line):
                    result.setdefault("events", {}).setdefault(marker, lineno)
            if re.search(
                r"\b(ABNORMAL TERMINATION|ERROR TERMINATION|FATAL ERROR|ERROR ID)\b",
                line,
            ):
                result.setdefault("failure_line", lineno)
            count = re.fullmatch(r"(\d+)\s+(ERROR|WARNING)\(S\)", line)
            if count:
                field = count[2].lower() + "s"
                result[field] = max(result.get(field, 0), int(count[1]))
            if stage != "engine":
                continue
            processes = re.fullmatch(
                r"NUMBER OF (SPMD DOMAINS|HMPP PROCESSES)\s+(\d+)", line
            )
            if processes:
                key = "domains" if processes[1] == "SPMD DOMAINS" else "processes"
                result[key] = int(processes[2])
            threads = re.fullmatch(r"NUMBER OF THREADS PER DOMAIN\s+(\d+)", line)
            if threads:
                result["threads"] = int(threads[1])
            deleted = re.fullmatch(r"DELETE SOLID ELEMENT NUMBER\s+(\d+)", line)
            if deleted:
                result["deleted_solids"] = result.get("deleted_solids", 0) + 1
                result.setdefault("first_deleted_solid", int(deleted[1]))
                result.setdefault("deletion_line", lineno)
                continue
            if line.startswith("FINAL TIME "):
                try:
                    result["target_time"] = number(line.split()[-1])
                except ValueError:
                    issues.append("invalid final time")
            if (
                line.startswith("PRINTOUT CYCLE FREQUENCY ")
                and line.split()[-1].isdigit()
            ):
                result["print_interval"] = int(line.split()[-1])
            cycles = re.fullmatch(r"TOTAL NUMBER OF CYCLES\s*:\s*(\d+)", line)
            if cycles:
                result["cycles"] = int(cycles[1])
            if re.match(r"CYCLE\s+TIME\s+TIME-STEP\b", line):
                table = "ERROR" in line and "I-ENERGY" in line
                continue
            if re.fullmatch(r"ANIMATION FILE:\s+\S+\s+WRITTEN", line):
                result["animation_frames"] = result.get("animation_frames", 0) + 1
                continue
            # The last cycle can follow a restart notice without a new header.
            if table and (
                not line.strip("-")
                or re.fullmatch(r"RESTART FILES:\s+\S+ WRITTEN", line)
            ):
                continue
            if not table or not line or not line[0].isdigit():
                table = False
                continue
            try:
                row = cycle_data(line, result, lineno)
                if writer is not None:
                    writer.writerow(row)
                for key, limit in (limits or {}).items():
                    if key not in row:
                        alerts.setdefault(
                            key, {"line": lineno, "reason": "missing column"}
                        )
                    elif row[key] < limit if key == "step" else abs(row[key]) > limit:
                        alerts.setdefault(
                            key,
                            {
                                "line": lineno,
                                "cycle": row["cycle"],
                                "time": row["time"],
                                "value": row[key],
                                "limit": limit,
                            },
                        )
            except (ValueError, StopIteration):
                result.setdefault("invalid_cycle_line", lineno)
    if "failure_line" in result or result.get("errors"):
        issues.append("solver error")
    pending = live and not result["normal_termination"] and "cycles" not in result
    if result.get("events"):
        issues.append("inspect numerical or runtime events")
    if alerts:
        result["first_violations"] = alerts
        issues.append("cycle limits require review")
    if not result["normal_termination"] and not pending:
        issues.append("missing normal termination")
    if stage == "starter" and not {"errors", "warnings"} <= result.keys():
        issues.append("missing Starter counts")
    if stage == "engine":
        if "last_cycle" not in result or (not pending and not result.get("cycles")):
            issues.append("missing Engine cycle summary or table")
        elif (
            result.get("print_interval") == 1
            and not pending
            and result.get("samples") != result["cycles"]
        ):
            issues.append("printed cycle count differs from summary")
        elif (
            result.get("print_interval") == 1
            and not pending
            and "target_time" in result
            and not reached(result, result["target_time"])
        ):
            issues.append("last printed cycle does not match final time")
        if "invalid_cycle_line" in result:
            issues.append("invalid cycle data")
    if result.get("warnings"):
        issues.append("inspect warnings")
    result.update(
        status="review" if issues else ("partial" if pending else "completed"),
        issues=issues,
    )
    return result


def reached(engine, end):
    # /PRINT/1 prints the start of each cycle to four significant digits.
    return abs(engine["last_time"] - end) <= engine["last_step"] + 0.0005 * abs(end)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("stage", choices=["starter", "engine"])
    parser.add_argument("listing", type=Path, help="one plain-text .out file")
    parser.add_argument("--csv", type=Path, help="new Engine cycle CSV")
    parser.add_argument(
        "--live", action="store_true", help="allow an unfinished Engine snapshot"
    )
    parser.add_argument("--min-step", type=float)
    parser.add_argument("--max-error-percent", type=float)
    parser.add_argument(
        "--max-added-mass", type=float, help="absolute mass in model units"
    )
    args = parser.parse_args()
    limits = {
        k: v
        for k, v in (
            ("step", args.min_step),
            ("error_percent", args.max_error_percent),
            ("added_mass", args.max_added_mass),
        )
        if v is not None
    }
    if (limits or args.csv or args.live) and args.stage != "engine":
        parser.error("cycle options require an Engine listing")
    if any(not math.isfinite(x) or x < 0 for x in limits.values()):
        parser.error("use finite nonnegative limits")
    try:
        if args.csv:
            if not args.listing.is_file():
                parser.error("missing listing")
            with args.csv.open("x", newline="", encoding="utf-8") as stream:
                writer = csv.DictWriter(
                    stream,
                    fieldnames=[
                        "line",
                        "cycle",
                        "time",
                        "step",
                        "error_percent",
                        "internal",
                        "kinetic_trans",
                        "kinetic_rot",
                        "external_work",
                        "mass_error",
                        "total_mass",
                        "added_mass",
                    ],
                )
                writer.writeheader()
                result = inspect(
                    args.listing,
                    args.stage,
                    writer=writer,
                    live=args.live,
                    limits=limits,
                )
        else:
            result = inspect(args.listing, args.stage, live=args.live, limits=limits)
    except OSError as error:
        parser.error(str(error))
    print(json.dumps(result, allow_nan=False))
    return int(result["status"] == "review")


if __name__ == "__main__":
    raise SystemExit(main())
