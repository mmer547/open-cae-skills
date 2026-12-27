"""Read the generated OpenCourant histories, independent of object ordering."""

import csv
import math

from inspect_out import number


def history(path, ref, engine, globals_, groups):
    """Match global fields by name and consecutive object channels by object label.

    th_to_csv numbers the channels and can reorder elements. For these decks
    the order within each object is fixed by the solver, not by the TH card.
    """
    with path.open(encoding="utf-8-sig", newline="") as stream:
        reader = csv.reader(stream, strict=True)
        header = [" ".join(field.split()) for field in next(reader, [])]
        columns = []
        for name in ("time", *globals_):
            if header.count(name) != 1:
                raise ValueError(f"expected a single {name} column")
            columns.append(header.index(name))
        for label, count in groups:
            ids = [i for i, key in enumerate(header) if key.startswith(label + " var ")]
            if len(ids) != count or any(header[i] != f"{label} var {i}" for i in ids):
                raise ValueError(f"expected {count} channels for {label}")
            columns.extend(ids)
        # After impact the time step may shrink substantially. When available,
        # use the steps on either side of a gap and allow for CSV rounding.
        step_index = (
            1 + globals_.index("TIME STEP") if "TIME STEP" in globals_ else None
        )
        last = None
        previous_step = step = engine["last_step"]
        rounding = 0.0
        for row in reader:
            if len(row) != len(header):
                raise ValueError(f"invalid history row {reader.line_num}")
            data = tuple(number(row[i]) for i in columns)
            t = data[0]
            if (last is None and t != 0) or (last is not None and t <= last):
                raise ValueError("expected increasing time from zero")
            if step_index is not None:
                step = data[step_index]
                rounding = 2e-6 * t
                if step <= 0:
                    raise ValueError("nonpositive history time step")
            limit = ref["interval_s"] + 1.1 * max(step, previous_step) + rounding
            if last is not None and t - last > limit:
                raise ValueError(f"missing history samples near row {reader.line_num}")
            previous_step = step
            last = t
            yield data
        if last is None or abs(last - ref["end_s"]) > (
            ref["interval_s"] + 1.001 * step + rounding
        ):
            raise ValueError("incomplete time history")


def relative_errors(observed, ref):
    errors = {
        key: abs(value / ref[key] - 1) for key, value in observed.items() if key in ref
    }
    if not all(math.isfinite(x) for x in (*observed.values(), *errors.values())):
        raise ValueError("non-finite measurement or error")
    return errors
