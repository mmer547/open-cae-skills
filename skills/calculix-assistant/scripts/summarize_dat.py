"""Summarize CalculiX integration-point stresses and nodal forces in model units."""

import argparse
import csv
import json
import math
from pathlib import Path
import re

from ccx_results import HEADER, number

COLUMNS = {
    "stresses": "elem,integ.pnt.,sxx,syy,szz,sxy,sxz,syz",
    "forces": "fx,fy,fz",
    "total force": "fx,fy,fz",
}
FIELDS = ("step", "increment", "time", "field", "set", "count", "max_mises",
          "element", "integration_point", "fx", "fy", "fz", "source")


def mises(xx, yy, zz, xy, xz, yz):
    return math.sqrt(((xx-yy)**2 + (yy-zz)**2 + (zz-xx)**2) / 2
                     + 3 * (xy**2 + xz**2 + yz**2))


def data_rows(lines, header):
    found = False
    for idx, line in lines:
        row = line.split()
        if not row:
            if found:
                break
            continue
        found = True
        yield idx, row
    if not found:
        raise ValueError(f"line {header}: empty result table")


def read_table(lines, header, label):
    seen = set()
    peak, location = -1., None
    forces = []
    for idx, row in data_rows(lines, header):
        try:
            if label == "total force":
                if len(row) != 3 or forces:
                    raise ValueError("expected one total force vector")
                forces.append(tuple(map(number, row)))
                continue
            if label == "stresses":
                # Local components can have a trailing orientation name.
                # A tensor invariant does not require a change of basis.
                if len(row) == 9 and re.match(r"[a-zA-Z_]", row[-1]):
                    row.pop()
                if len(row) != 8:
                    raise ValueError("expected element, point and six stress components")
                key = (int(row[0]), int(row[1]))
                value = mises(*map(number, row[2:]))
                if not math.isfinite(value):
                    raise ValueError("stress invariant outside numeric range")
                if value > peak:
                    peak, location = value, key
            else:
                if len(row) != 4:
                    raise ValueError("expected node and three force components")
                key = (int(row[0]),)
                forces.append(tuple(map(number, row[1:])))
            if min(key) < 1 or key in seen:
                raise ValueError(f"invalid or duplicate ID {key}")
            seen.add(key)
        except ValueError as exc:
            raise ValueError(f"line {idx}: {exc}") from exc
    if label == "stresses":
        return dict(count=len(seen), max_mises=peak, element=location[0],
                    integration_point=location[1], source="integration_points"), seen
    sums = [math.fsum(col) for col in zip(*forces)]
    scales = [math.fsum(map(abs, col)) for col in zip(*forces)]
    return dict(count=len(seen) or None, fx=sums[0], fy=sums[1], fz=sums[2],
                source="nodes" if seen else "total", scales=scales), seen


def combine_forces(first, other, idx):
    if {first["source"], other["source"]} != {"nodes", "total"}:
        raise ValueError(f"line {idx}: duplicate force table")
    nodes, total = (first, other) if first["source"] == "nodes" else (other, first)
    # DAT rounds each component before printing. Scale by unsigned contributions
    # so cancellation of opposing forces does not imply zero tolerance.
    for name, scale in zip(("fx", "fy", "fz"), nodes["scales"]):
        if abs(nodes[name] - total[name]) > 1.2e-6 * scale:
            raise ValueError(f"line {idx}: {name} sum disagrees with solver total")
    return dict(nodes, source="nodes_checked_against_total")


def summarize(stream, elsets=(), nsets=()):
    requested = {("S", name.upper()) for name in elsets} | {("RF", name.upper()) for name in nsets}
    lines = enumerate(stream, 1)
    step = inc = None
    records, members, found = {}, {}, set()
    for idx, line in lines:
        compact = "".join(line.split())
        if re.fullmatch(r"STEP\d+", compact):
            step, inc = int(compact[4:]), None
            continue
        if re.fullmatch(r"INCREMENT\d+", compact):
            inc = int(compact[9:])
            continue
        match = HEADER.fullmatch(line.strip())
        if not match:
            if re.match(r"\s*(stresses|forces|total force)\s*\(", line):
                raise ValueError(f"line {idx}: unsupported table header")
            continue
        label, columns, region, raw_time = match.groups()
        if label not in COLUMNS:
            continue
        field = "S" if label == "stresses" else "RF"
        group = field, region.upper()
        if requested and group not in requested:
            continue
        if columns.replace(" ", "") != COLUMNS[label]:
            raise ValueError(f"line {idx}: unsupported {label} columns")
        time = number(raw_time)
        key = step, inc, time, group
        result, ids = read_table(lines, idx, label)
        if ids and members.setdefault(group, ids) != ids:
            raise ValueError(f"line {idx}: changed or incomplete {region} {field} membership")
        found.add(group)
        entry = dict(step=step, increment=inc, time=time, field=field, set=region, **result)
        if key in records:
            if field == "S":
                raise ValueError(f"line {idx}: duplicate stress table")
            entry = combine_forces(records[key], entry, idx)
        records[key] = entry
    if requested - found:
        raise ValueError(f"missing requested output: {sorted(requested - found)}")
    if not records:
        raise ValueError("no S or RF tables found. Request *EL PRINT or *NODE PRINT")
    for item in records.values():
        item.pop("scales", None)
    return list(records.values())


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("dat", type=Path)
    parser.add_argument("--elset", action="append", default=[], help="stress set, repeatable")
    parser.add_argument("--nset", action="append", default=[], help="force set, repeatable")
    parser.add_argument("--csv", type=Path, help="optional new CSV file")
    args = parser.parse_args()
    try:
        with args.dat.open(encoding="utf-8-sig") as stream:
            rows = summarize(stream, args.elset, args.nset)
        output = json.dumps(dict(units="model", records=rows), allow_nan=False, indent=2)
        if args.csv:
            with args.csv.open("x", encoding="utf8", newline="") as stream:
                writer = csv.DictWriter(stream, fieldnames=FIELDS)
                writer.writeheader()
                writer.writerows(rows)
        print(output)
    except (OSError, ValueError, ArithmeticError) as exc:
        parser.error(str(exc))


if __name__ == "__main__":
    main()
