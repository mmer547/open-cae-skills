"""Fixed-free elastic bar in SI units. One brick across the square section."""

import csv
import math

from inspect_out import number


def reference(length, side, young, density, speed, cells):
    values = (length, side, young, density, speed)
    if not all(math.isfinite(x) and x > 0 for x in values):
        raise ValueError(
            "length, side, young, density and speed must be finite and positive"
        )
    if not 20 <= cells <= 2000:
        raise ValueError("use 20 to 2000 axial cells for this benchmark")
    if not 0.1 <= length / cells / side <= 10:
        raise ValueError("choose side or cells so that 0.1 <= cell length / side <= 10")
    c = math.sqrt(young / density)
    if not math.isfinite(c) or c == 0 or speed / c > 0.001:
        raise ValueError(
            "use a finite wave speed and a small strain (speed / c <= 0.001)"
        )
    arrival = length / c
    # The fixed plane has half a cell of lumped mass and no initial velocity.
    moving_mass = density * side * side * length * (1 - 0.5 / cells)
    ref = {
        "wave_speed_m_s": c,
        "arrival_s": arrival,
        "end_s": 1.5 * arrival,
        "free_ux_halfway_m": -speed * arrival / 2,
        "initial_kinetic_J": 0.5 * moving_mass * speed * speed,
    }
    if not all(math.isfinite(x) and x != 0 for x in ref.values()):
        raise ValueError("reference values outside numeric range")
    return ref


def ints(*values):
    return "".join(f"{x:10d}" for x in values)


def reals(*values):
    return "".join(f"{x:20.11E}" for x in values)


def header(name):
    units = f"{'kg':>20}{'m':>20}{'s':>20}"
    return f"#RADIOSS STARTER\n/BEGIN\n{name}\n{ints(2023, 0)}\n{units}\n{units}\n"


def solid(formulation=24):
    return f"""/PROP/SOLID/1
Hexahedra
{ints(formulation, 0, 0, 0, 0, 0, 0, 0)}{reals(0)}
{reals(0, 0, 0, 0, 0)}
{reals(0, 0, 0, 0, 0)}
"""


def engine_deck(name, end, interval):
    return f"/RUN/{name}/1\n{reals(end)}\n/PRINT/1\n/TFILE\n{reals(interval)}\n"


def elastic_bar(name, length, side, young, density, cells):
    """Write fixed-width fields. Each cross section is ordered around +x."""
    nodes = []
    bricks = []
    corners = ((0, 0), (side, 0), (side, side), (0, side))
    for i in range(cells + 1):
        first = 4 * i + 1
        for j, (y, z) in enumerate(corners):
            nodes.append(ints(first + j) + reals(length * (i / cells), y, z))
        if i < cells:
            bricks.append(ints(i + 1, *range(first, first + 8)))
    node_rows = "\n".join(nodes)
    brick_rows = "\n".join(bricks)
    return (
        header(name)
        + f"""/MAT/ELAST/1
Linear elastic, zero Poisson ratio
{reals(density)}
{reals(young, 0)}
{solid()}/PART/1
Bar
{ints(1, 1)}
/NODE
{node_rows}
/BRICK/1
{brick_rows}
"""
    )


def decks(length, side, young, density, speed, cells, arrival):
    last = 4 * (cells + 1)
    starter = elastic_bar("bar", length, side, young, density, cells)
    starter += f"""/GRNOD/GENE/1
Fixed end
{ints(1, 4)}
/GRNOD/GENE/2
Moving section
{ints(5, last)}
/BCS/1
Fixed end
   111 000{ints(0, 1)}
/BCS/2
Axial motion only
   011 000{ints(0, 2)}
/INIVEL/TRA/1
Motion towards the fixed end
{reals(-speed, 0, 0)}{ints(2, 0)}
/TH/NODE/1
Free end
        DX        VX
{ints(last, 0)}tip
/END
"""
    return starter, engine_deck("bar", 1.5 * arrival, arrival / 200)


def measure(path, ref, cells, last_step):
    """Interpolate DX at half transit and the first negative-to-positive VX crossing."""
    half = ref["arrival_s"] / 2
    previous = None
    arrival = ux = None
    drift = 0.0
    with path.open(encoding="utf-8-sig", newline="") as stream:
        reader = csv.reader(stream, strict=True)
        header = [" ".join(name.split()) for name in next(reader, [])]
        # This converter labels node channels by number. /TH/NODE specifies DX then VX.
        prefix = f"Free end {4 * (cells + 1)} tip "
        if len(header) < 5 or not all(name.startswith(prefix) for name in header[-2:]):
            raise ValueError("expected the generated tip DX and VX channels")
        columns = [
            header.index(key) for key in ("time", "INTERNAL ENERGY", "KINETIC ENERGY")
        ]
        for row in reader:
            if len(row) != len(header):
                raise ValueError(f"invalid history row {reader.line_num}")
            t, internal, kinetic, dx, vx = (number(row[i]) for i in columns + [-2, -1])
            if previous is None:
                if t != 0 or kinetic <= 0 or vx >= 0 or dx != 0:
                    raise ValueError("unexpected initial state")
                initial = kinetic
            else:
                t0, x0, v0 = previous
                if t <= t0:
                    raise ValueError("time must increase strictly")
                if t0 <= half <= t:
                    ux = x0 + (dx - x0) * (half - t0) / (t - t0)
                if arrival is None and v0 < 0 <= vx:
                    arrival = t0 - v0 * (t - t0) / (vx - v0)
            drift = max(drift, abs((internal + kinetic) / initial - 1))
            previous = (t, dx, vx)
    # The last /TFILE sample can precede the target by an interval plus one cycle.
    if (
        arrival is None
        or ux is None
        or previous is None
        or abs(previous[0] - ref["end_s"]) > ref["arrival_s"] / 200 + last_step * 1.001
    ):
        raise ValueError("incomplete history or missing velocity reversal")
    observed = {
        "arrival_s": arrival,
        "free_ux_halfway_m": ux,
        "initial_kinetic_J": initial,
    }
    errors = {key: abs(value / ref[key] - 1) for key, value in observed.items()}
    errors["energy_drift"] = drift
    if not all(math.isfinite(x) for x in errors.values()):
        raise ValueError("non-finite comparison")
    return observed, errors
