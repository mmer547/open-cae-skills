"""Read and validate the .sta and .dat layouts of the generated C3D8 decks."""

import csv
import math
import re

HEADER = re.compile(r"(.+?) \((.*?)\)\s*for set (\S+) and time\s+(\S+)")
ABS_TOL = {"u_mm": 1e-10, "sxx_MPa": 1e-6, "peeq": 1e-12}
REL_TOL = 1e-5


def number(token):
    value = float(token.replace("D", "E"))
    if not math.isfinite(value):
        raise ValueError("non-finite solver output")
    return value


def increments(text, steps, duration=1.0):
    """One record per accepted increment. Failed attempts carry a U suffix."""
    records = []
    retries = 0
    expected_step = steps[0]
    inc = 1
    for line in text.splitlines():
        row = line.split()
        if not row or line.startswith("SUMMARY") or row[0] == "STEP":
            continue
        if (
            len(row) != 7
            or expected_step not in steps
            or (int(row[0]), int(row[1])) != (expected_step, inc)
            or not re.fullmatch(r"[1-9]\d*U?", row[2])
            or not row[3].isdigit()
        ):
            raise ValueError("unexpected step or increment in test.sta")
        if row[2].endswith("U"):
            retries += 1
            continue
        printed, local, size = map(number, row[4:])
        # On step 2 the total is printed with only five decimal places in
        # .sta. Step-local time retains one more, as does the .dat header.
        if math.isclose(local, duration, rel_tol=5.1e-6):
            local = duration
        total = (expected_step - 1) * duration + local
        prior = records[-1][2] if records else (steps[0] - 1) * duration
        if (
            not 0 < local <= duration
            or size <= 0
            or not math.isclose(printed, total, abs_tol=5.1e-6 * duration)
            or total <= prior
            or not math.isclose(total - prior, size, abs_tol=1.1e-5 * duration)
        ):
            raise ValueError("invalid time in test.sta")
        records.append((expected_step, inc, total))
        inc += 1
        if local == duration:
            expected_step += 1
            inc = 1
    if expected_step != steps[-1] + 1:
        raise ValueError("incomplete test.sta")
    return records, retries


def tables(text, elements=1):
    points = [(e, i) for e in range(1, elements + 1) for i in range(1, 9)]
    return read_tables(text, {
        "displacements": ("u_mm", "RIGHT", "vx,vy,vz", (2, 3, 6, 7), 0),
        "stresses": ("sxx_MPa", "ALLVOL", "elem,integ.pnt.,sxx,syy,szz,sxy,sxz,syz", points, 0),
        "equivalent plastic strain": ("peeq", "ALLVOL", "elem,integ.pnt.,pe", points, 0),
    })


def read_tables(text, schema):
    """Order by requested node IDs or (element, integration point) pairs."""
    lines = iter(text.splitlines())
    for line in lines:
        match = HEADER.fullmatch(line.strip())
        if not match:
            continue
        label, header, region, time = match.groups()
        if label not in schema:
            raise ValueError(f"unexpected table {label}")
        field, expected, columns, ids, component = schema[label]
        if region != expected or header.replace(" ", "") != columns:
            raise ValueError(f"unexpected set or columns for {label}")
        # Nodal tables omit the leading node ID in the header.
        nodal = not columns.startswith("elem,")
        count = len(columns.split(",")) + nodal
        values = {}
        for line in lines:
            row = line.split()
            if not row:
                if values:
                    break
                continue
            if len(row) != count:
                raise ValueError(f"invalid {label} row")
            key = int(row[0]) if nodal else (int(row[0]), int(row[1]))
            if key in values:
                raise ValueError(f"duplicate {label} row")
            components = list(map(number, row[1:] if nodal else row[2:]))
            values[key] = components if component is None else components[component]
        if set(values) != set(ids):
            raise ValueError(f"incomplete {label} table")
        yield number(time), field, [values[i] for i in ids]


def write_history(folder, history):
    with (folder / "history.csv").open("x", newline="", encoding="utf8") as f:
        writer = csv.DictWriter(f, fieldnames=list(history[0]))
        writer.writeheader()
        writer.writerows(history)


def evaluate(folder, bar, steps):
    records, retries = increments((folder / "test.sta").read_text(), steps)
    blocks = tables((folder / "test.dat").read_text(), bar.elements)
    history = []
    ends = {}
    failed = set()
    for step, inc, total in records:
        observed = {}
        row = dict(step=step, increment=inc)
        for _ in range(3 if bar.plastic else 2):
            time, field, values = next(blocks, (None, None, None))
            if (
                field is None
                or (not bar.plastic and field == "peeq")
                or field in observed
                or not math.isclose(time, total, abs_tol=1e-6)
                or time != row.get("time", time)
                or (history and time <= history[-1]["time"])
            ):
                raise ValueError(f"inconsistent test.dat at time {total}")
            row["time"] = time
            ref = bar.reference(time)
            observed[field] = values
            row[field] = sum(values) / len(values)
            row["reference_" + field] = ref[field]
            error = max(abs(v - ref[field]) for v in values)
            row["max_error_" + field] = error
            if error > max(ABS_TOL[field], REL_TOL * abs(ref[field])):
                failed.add(field)
        history.append(row)
        if total == step and row["time"] == step:
            ends["load" if step == 1 else "unload"] = observed
    if next(blocks, None) is not None or len(ends) != len(steps):
        raise ValueError("unexpected or missing end of test.dat")
    write_history(folder, history)
    return dict(
        status="review" if failed else "within_limits",
        failed_fields=sorted(failed),
        increments=len(history),
        unsuccessful_attempts=retries,
        observed=ends,
    )
