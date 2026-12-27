"""Read one OpenCourant Starter or Engine listing without invoking a solver."""

import argparse
import json
import math
import re
from pathlib import Path


def number(text):
    value = float(text.replace("D", "E").replace("d", "e"))
    if not math.isfinite(value):
        raise ValueError("non-finite number")
    return value


def cycle_data(line, result):
    fields = line.split()
    cycle = int(fields[0])
    time, step = map(number, fields[1:3])
    index = next(i for i, x in enumerate(fields) if x.endswith("%"))
    error = number(fields[index].removesuffix("%"))
    # Reject clipped or overflowing energy fields, including Fortran stars.
    for field in fields[index + 1 :]:
        number(field)
    if len(fields) < index + 5 or step <= 0 or time < result.get("last_time", 0):
        raise ValueError("invalid cycle values")
    if "last_cycle" in result:
        delta = cycle - result["last_cycle"]
        if delta <= 0 or (result.get("print_interval") == 1 and delta != 1):
            raise ValueError("invalid cycle sequence")
    result.update(
        last_cycle=cycle,
        last_time=time,
        last_step=step,
        min_step=min(result.get("min_step", step), step),
        max_abs_energy_error_percent=max(
            result.get("max_abs_energy_error_percent", 0), abs(error)
        ),
    )


def inspect(path, stage):
    result = {"stage": stage, "file": path.name, "normal_termination": False}
    issues = []
    table = False
    with path.open(encoding="utf-8", errors="replace") as stream:
        for lineno, line in enumerate(stream, 1):
            line = line.strip().upper()
            if line == "NORMAL TERMINATION":
                result["normal_termination"] = True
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
            if not table or not line or not line[0].isdigit():
                table = False
                continue
            try:
                cycle_data(line, result)
            except (ValueError, StopIteration):
                result.setdefault("invalid_cycle_line", lineno)
    if "failure_line" in result or result.get("errors"):
        issues.append("solver error")
    if not result["normal_termination"]:
        issues.append("missing normal termination")
    if stage == "starter" and not {"errors", "warnings"} <= result.keys():
        issues.append("missing Starter counts")
    if stage == "engine":
        if not result.get("cycles") or "last_cycle" not in result:
            issues.append("missing Engine cycle summary or table")
        elif (
            result.get("print_interval") == 1
            and "target_time" in result
            and not reached(result, result["target_time"])
        ):
            issues.append("last printed cycle does not match final time")
        if "invalid_cycle_line" in result:
            issues.append("invalid cycle data")
    if result.get("warnings"):
        issues.append("inspect warnings")
    result.update(status="review" if issues else "completed", issues=issues)
    return result


def reached(engine, end):
    # /PRINT/1 prints the start of each cycle to four significant digits.
    return abs(engine["last_time"] - end) <= engine["last_step"] + 0.0005 * abs(end)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("stage", choices=["starter", "engine"])
    parser.add_argument("listing", type=Path, help="one plain-text .out file")
    args = parser.parse_args()
    try:
        result = inspect(args.listing, args.stage)
    except OSError as error:
        parser.error(str(error))
    print(json.dumps(result, allow_nan=False))
    return int(result["status"] != "completed")


if __name__ == "__main__":
    raise SystemExit(main())
