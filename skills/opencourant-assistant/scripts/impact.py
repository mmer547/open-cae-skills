"""Axial impact against a sliding rigid plane, with or without gravity."""

import math

from bar import elastic_bar, engine_deck, ints, reals
from history import history, relative_errors


def prepare(case, inputs):
    length, side, young, density, cells = (
        inputs[k] for k in ("length", "side", "young", "density", "cells")
    )
    if not 50 <= cells <= 500 or not 0.1 <= length / cells / side <= 10:
        raise ValueError("use 50-500 cells and cell length / side in [0.1, 10]")
    wave = math.sqrt(young / density)
    transit = length / wave
    if case == "drop":
        g, gap = inputs["gravity"], inputs["height"]
        speed = math.sqrt(2 * g * gap)
        contact = speed / g
        load = f"""/GRAV/1
Gravity towards wall
{ints(0)}{"X":>10}{ints(0, 0, 2)}          {reals(1, -g)}"""
    else:
        speed = inputs["speed"]
        contact = transit
        gap = speed * contact
        load = f"""/INIVEL/TRA/1
Approach
{reals(-speed, 0, 0)}{ints(2, 0)}"""
    end = contact + 2.6 * transit
    interval = 0.5 * min(length / cells, side) / wave
    if not 1e-6 <= speed / wave <= 0.01 or contact < 5 * interval:
        raise ValueError(
            "use a resolved approach with 1e-6 <= impact speed / wave speed <= 0.01"
        )
    if end / interval > 150000:
        raise ValueError("too many time steps for this example, reduce height or cells")
    mass = density * side * side * length
    ref = {
        "contact_s": contact,
        "impact_speed_m_s": speed,
        "approach_m": gap,
        "impact_kinetic_J": 0.5 * mass * speed * speed,
        "mass_kg": mass,
        "transit_s": transit,
        "end_s": end,
        "interval_s": interval,
    }
    if case == "contact":
        ref["wall_impulse_N_s"] = 2 * mass * speed
    last = 4 * (cells + 1)
    starter = elastic_bar(case, length, side, young, density, cells)
    # The contact face belongs to the wall alone. A second kinematic
    # condition on those nodes would cause Starter warning 312.
    starter += f"""/GRNOD/GENE/1
Impact face
{ints(1, 4)}
/GRNOD/GENE/2
All
{ints(1, last)}
/GRNOD/GENE/3
Behind impact face
{ints(5, last)}
/BCS/1
Lateral restraint
   011 000{ints(0, 3)}
{load}
/RWALL/PLANE/1
Ground
{ints(0, 0, 1, 0)}
{reals(0)}                    {reals(0)}
{reals(-gap, 0, 0)}
{reals(1 - gap, 0, 0)}
/TH/NODE/1
Nose
        DX        VX
{ints(1, 0)}nose
/TH/RWALL/2
Wall
       FNX
{ints(1)}
/END
"""
    return ref, starter, engine_deck(case, end, interval)


def measure(path, ref, inputs, engine):
    stream = history(
        path,
        ref,
        engine,
        ("MASS", "X-MOMENTUM", "KINETIC ENERGY"),
        [("Wall 1 Ground", 1), ("Nose 1 nose", 2)],
    )
    onset = previous = None
    min_x = 0
    for t, mass, momentum, kinetic, wall, dx, vx in stream:
        if previous is None:
            initial_momentum = momentum
            if wall != 0 or dx != 0 or mass <= 0:
                raise ValueError("unexpected initial state for impact")
        if onset is None and wall < 0:
            onset = t
            approach = -dx
            speed, energy = previous
        min_x = min(min_x, dx)
        previous = (-vx, kinetic)
    if (
        onset is None
        or speed <= 0
        or energy <= 0
        or wall >= 0
        or momentum <= 0
        or dx <= min_x
    ):
        raise ValueError("expected approach, wall contact and rebound")
    # In the tested T01 conversion the wall signal is accumulated impulse.
    # Check its sign and units independently against the system momentum.
    impulse = -wall
    gravity = inputs.get("gravity", 0)
    required = momentum - initial_momentum + mass * gravity * t
    observed = {
        "contact_s": onset,
        "impact_speed_m_s": speed,
        "approach_m": approach,
        "impact_kinetic_J": energy,
        "wall_impulse_N_s": impulse,
        "momentum_balance_impulse_N_s": required,
        "mass_kg": mass,
        "rebound_momentum_kg_m_s": momentum,
        "penetration_m": max(0, -min_x - ref["approach_m"]),
    }
    errors = relative_errors(observed, ref)
    errors["momentum_balance"] = abs(impulse - required) / impulse
    errors["penetration"] = observed["penetration_m"] / ref["approach_m"]
    return observed, errors
