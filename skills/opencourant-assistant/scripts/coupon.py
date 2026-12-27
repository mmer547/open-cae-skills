"""Displacement-controlled single-brick tension, optionally paired with a control."""

import math

from bar import engine_deck, header, ints, reals, solid
from history import history, relative_errors


def material(index, inputs):
    return f"""/MAT/LAW2/{index}
Rate independent linear hardening
{reals(inputs["density"])}
{reals(inputs["young"], inputs["poisson"])}{ints(0, 0)}
{reals(inputs["yield_stress"], inputs["hardening"], 1, 0, 0)}
{reals(0, 0)}{ints(0, 0)}{reals(0, 0)}
{reals(0, 0, 0, 0)}
"""


def mesh(count, side):
    # Separated identical cubes. Each has rollers on its local y=0, z=0 planes.
    cards = [solid()]
    for j in range(1, count + 1):
        cards.append(f"/PART/{j}\nTest {j}\n{ints(1, j)}\n")
    cards.append("/NODE\n")
    node = 0
    for k in range(count):
        for x in (0, side):
            for y, z in ((0, 0), (side, 0), (side, side), (0, side)):
                node += 1
                cards.append(ints(node) + reals(x, y + 2 * k * side, z) + "\n")
    for k in range(count):
        cards.append(
            f"/BRICK/{k + 1}\n" + ints(k + 1, *range(8 * k + 1, 8 * k + 9)) + "\n"
        )
    planes = [(1, 2, 3, 4), (1, 4, 5, 8), (1, 2, 5, 6), (5, 6, 7, 8)]
    for j, ids in enumerate(planes, 1):
        nodes = ints(*(n + 8 * k for k in range(count) for n in ids))
        cards.append(f"/GRNOD/NODE/{j}\nPlane {j}\n{nodes}\n")
    for j, fixed in enumerate(("100", "010", "001"), 1):
        cards.append(f"/BCS/{j}\nSupport {j}\n   {fixed} 000{ints(0, j)}\n")
    return "".join(cards)


def prepare(case, inputs):
    young, yield_stress, hardening, strain, side = (
        inputs[k] for k in ("young", "yield_stress", "hardening", "strain", "side")
    )
    if not (
        0.005 <= strain <= 0.05
        and 0.0005 <= yield_stress / young <= 0.005
        and 0 <= hardening / young <= 0.05
    ):
        raise ValueError(
            "use 0.005-0.05 strain, 0.0005-0.005 yield/E and 0-0.05 hardening/E"
        )
    plastic = (math.log1p(strain) - yield_stress / young) / (1 + hardening / young)
    if plastic < 0.003:
        raise ValueError("increase applied strain to resolve plastic deformation")
    # Scale load duration with transit time to keep inertial effects small.
    end = 500 * side / math.sqrt(young / inputs["density"])
    velocity = side * strain / end
    ref = {
        "end_s": end,
        "interval_s": end / 1000,
        "extension_m": side * strain,
        "plastic_strain": plastic,
        "axial_stress_Pa": yield_stress + hardening * plastic,
    }
    starter = header(case) + material(1, inputs)
    control = ""
    if case == "failure":
        limit = inputs["failure_strain"]
        if not 0.002 <= limit <= plastic * 0.85:
            raise ValueError(
                "use failure strain between 0.002 and 85% of predicted plastic strain"
            )
        true_strain = limit + (yield_stress + hardening * limit) / young
        ref.update(
            failure_strain=limit, failure_s=end * math.expm1(true_strain) / strain
        )
        starter += f"""/FAIL/JOHNSON/1
{reals(limit, 0, 0, 0, 0)}
{reals(1)}{ints(0, 1)}
"""
        starter += material(2, inputs)
        control = ints(2) + "          control\n"
    starter += mesh(2 if control else 1, side)
    starter += f"""/FUNCT/1
Pull speed
{reals(0, velocity)}
{reals(2 * end, velocity)}
/IMPVEL/1
Pull
{ints(1)}{"X":>10}{ints(0, 0, 4)}
{reals(1, 1, 0, 2 * end)}
/TH/BRIC/1
Gauge
        SX      PLAS       OFF
{ints(1)}          coupon
{control}/TH/NODE/2
Grip
        DX
{ints(5, 0)}grip
/END
"""
    return ref, starter, engine_deck(case, end, ref["interval_s"])


def measure(path, ref, inputs, engine):
    failure = "failure_strain" in inputs
    groups = [("Grip 5 grip", 1), ("Gauge 1 coupon", 3)]
    if failure:
        groups.append(("Gauge 2 control", 3))
    rows = history(
        path,
        ref,
        engine,
        ("PLASTIC WORK", "INTERNAL ENERGY", "KINETIC ENERGY", "EXTERNAL WORK"),
        groups,
    )
    onset = deactivated = stress_zero = None
    last_active = 1
    previous = peak_residual = 0
    for t, work, internal, kinetic, external, extension, *channels in rows:
        # Native output order is OFF, SX, PLAS. The control stays active.
        active, sx, strain = channels[:3]
        intact, stress, plastic = channels[-3:]
        if intact != 1 or plastic < previous or not 0 <= active <= last_active:
            raise ValueError("unexpected deletion or invalid plastic history")
        last_active = active
        previous = plastic
        peak_residual = max(peak_residual, abs(internal + kinetic - external))
        if t == 0 and (active != 1 or strain != 0 or extension != 0):
            raise ValueError("unexpected initial state for tension")
        if onset is None and active < 1:
            onset = (t, strain)
        if active == 0:
            if deactivated is None:
                deactivated = t
            if sx == 0 and stress_zero is None:
                stress_zero = t
    if work <= 0 or external <= 0 or plastic <= 0 or stress <= 0:
        raise ValueError("missing tensile response or plastic work")
    observed = {
        "extension_m": extension,
        "axial_stress_Pa": stress,
        "plastic_strain": plastic,
        "total_plastic_work_J": work,
    }
    if failure:
        if (
            onset is None
            or active != 0
            or sx != 0
            or engine.get("deleted_solids") != 1
            or engine.get("first_deleted_solid") != 1
        ):
            raise ValueError(
                "missing coupon deletion, zero stress or matching Engine event"
            )
        observed.update(
            failure_s=onset[0],
            failure_strain=onset[1],
            deactivated_s=deactivated,
            stress_zero_s=stress_zero,
            failed_stress_Pa=sx,
        )
    errors = relative_errors(observed, ref)
    # The first increment has nearly zero input work. Normalize the largest
    # absolute imbalance across the full run by the final external work.
    errors["work_balance"] = peak_residual / external
    return observed, errors
