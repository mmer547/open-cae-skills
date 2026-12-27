"""Preflight for the self-contained solid subset used by the examples."""

import math
import re
from collections import defaultdict

from inspect_out import number

# Namespace, minimum number of data lines (including title).
CARDS = {
    "/MAT/ELAST": ("material", 3),
    "/MAT/LAW2": ("material", 6),
    "/FAIL/JOHNSON": ("failure", 2),
    "/PROP/SOLID": ("property", 4),
    "/PART": ("part", 2),
    "/BRICK": ("block", 1),
    "/GRNOD/GENE": ("group", 2),
    "/GRNOD/NODE": ("group", 2),
    "/BCS": ("constraint", 2),
    "/INIVEL/TRA": ("velocity", 2),
    "/GRAV": ("gravity", 2),
    "/RWALL/PLANE": ("wall", 5),
    "/TH/NODE": ("history", 3),
    "/TH/RWALL": ("history", 3),
    "/TH/BRIC": ("history", 3),
    "/IMPVEL": ("imposed", 3),
    "/FUNCT": ("function", 3),
}


def cards(text):
    blocks = []
    for n, line in enumerate(text.splitlines(), 1):
        s = line.strip()
        if not s or s.startswith(("#", "$")):
            if s.upper().startswith(("#INCLUDE", "$INCLUDE")):
                raise ValueError(f"line {n}: includes are unsupported")
            continue
        if s.startswith("/"):
            blocks.append((n, s, []))
        elif not blocks:
            raise ValueError(f"line {n}: data outside a card")
        else:
            blocks[-1][2].append((n, line))
    return blocks


def corner_quality(points):
    # At each natural corner the three shape derivatives are edge vectors
    # up to scale. Convert the Radioss ordering to binary (x, y, z) corners.
    p = [points[i] for i in (0, 4, 1, 5, 3, 7, 2, 6)]
    quality = 1.0
    for i in range(8):
        edges = []
        for bit in (1, 2, 4):
            v = [x - y for x, y in zip(p[i | bit], p[i & ~bit])]
            length = math.hypot(*v)
            if not math.isfinite(length) or not length:
                raise ValueError("collapsed or invalid edge")
            edges.append([x / length for x in v])
        (a, b, c), (d, e, f), (g, h, j) = edges
        det = a * (e * j - f * h) - b * (d * j - f * g) + c * (d * h - e * g)
        quality = min(quality, det)
    return quality


def check(name, starter, engine):
    blocks = cards(starter)
    if not blocks or blocks[0][1] != "/BEGIN" or blocks[-1][1:] != ("/END", []):
        raise ValueError("expected /BEGIN through /END")
    header = blocks[0][2]
    if (
        len(header) != 4
        or header[0][1].strip() != name
        or any(v.split() != ["kg", "m", "s"] for _, v in header[2:])
    ):
        raise ValueError(
            "expected matching /BEGIN name and kg m s input and output units"
        )
    if header[1][1].split() != ["2023", "0"]:
        raise ValueError("expected /BEGIN format 2023 0")
    controls = cards(engine)
    if [key for _, key, _ in controls[:3]] != [
        f"/RUN/{name}/1",
        "/PRINT/1",
        "/TFILE",
    ] or [len(rows) for _, _, rows in controls[:3]] != [1, 0, 1]:
        raise ValueError("expected matching /RUN/name/1, /PRINT/1 and /TFILE")
    end, interval = (number(controls[i][2][0][1]) for i in (0, 2))
    if not 0 < interval <= end:
        raise ValueError("invalid Engine end or output interval")
    if controls[3:]:
        output = controls[3:]
        if [key for _, key, _ in output] != [
            "/ANIM/DT",
            "/ANIM/VECT/DISP",
            "/ANIM/BRICK/TENS/STRESS",
            "/ANIM/BRICK/VONM",
            "/ANIM/BRICK/EPSP",
            "/ANIM/BRICK/OFF",
        ] or [len(rows) for _, _, rows in output] != [1, 0, 0, 0, 0, 0]:
            raise ValueError("unsupported Engine output cards")
        start, spacing = map(number, output[0][2][0][1].split())
        if not (0 <= start < end and 0 < spacing <= end - start):
            raise ValueError("invalid animation start or interval")
    ids = defaultdict(set)
    nodes = {}
    bricks = []
    refs = []
    ranges = []
    loads = []

    def define(kind, key, n):
        if key <= 0 or key in ids[kind]:
            raise ValueError(f"line {n}: invalid or duplicate {kind} {key}")
        ids[kind].add(key)

    for n, key, rows in blocks[1:-1]:
        if key == "/NODE" and rows:
            for line, s in rows:
                idx = int(s[:10])
                define("node", idx, line)
                nodes[idx] = tuple(number(s[i : i + 20]) for i in (10, 30, 50))
            continue
        code, _, suffix = key.rpartition("/")
        if code not in CARDS or not re.fullmatch(r"[1-9]\d*", suffix):
            raise ValueError(f"line {n}: unsupported card {key}")
        kind, minimum = CARDS[code]
        if len(rows) < minimum:
            raise ValueError(f"line {n}: incomplete {key}")
        for line, s in rows:
            if re.search(r"(?i)(?<![a-z])(?:nan|inf(?:inity)?)(?![a-z])|\*{3,}", s):
                raise ValueError(f"line {line}: nonfinite or clipped field")
        idx = int(suffix)
        if kind != "block":
            define(kind, idx, n)
        if kind == "material":
            rho = number(rows[1][1][:20])
            young = number(rows[2][1][:20])
            nu = number(rows[2][1][20:40])
            if rho <= 0 or young <= 0 or not -1 < nu < 0.5:
                raise ValueError(f"line {n}: invalid density, modulus or Poisson ratio")
        elif kind == "failure":
            refs.append((n, "material", idx))
            for i in range(0, 100, 20):
                number(rows[0][1][i : i + 20])
        elif kind == "function":
            last = -math.inf
            for line, s in rows[1:]:
                t = number(s[:20])
                number(s[20:40])
                if t <= last:
                    raise ValueError(f"line {line}: function abscissa must increase")
                last = t
        elif kind == "part":
            refs.extend(
                [
                    (n, "property", int(rows[1][1][:10])),
                    (n, "material", int(rows[1][1][10:20])),
                ]
            )
        elif kind == "block":
            refs.append((n, "part", idx))
            for line, s in rows:
                values = [int(s[i : i + 10]) for i in range(0, 90, 10)]
                define("solid", values[0], line)
                bricks.append((line, values[0], values[1:]))
        elif kind == "group":
            for line, s in rows[1:]:
                if code.endswith("GENE"):
                    lo, hi = map(int, s.split())
                    ranges.append((line, lo, hi))
                else:
                    refs.extend((line, "node", int(x)) for x in s.split())
        elif kind == "history":
            target = {"/TH/NODE": "node", "/TH/BRIC": "solid", "/TH/RWALL": "wall"}[
                code
            ]
            supported = {
                "node": {"DX", "DY", "DZ", "VX", "VY", "VZ"},
                "solid": {"SX", "SY", "SZ", "PLAS", "OFF"},
                "wall": {"FNX", "FNY", "FNZ"},
            }
            if not set(rows[1][1].split()) <= supported[target]:
                raise ValueError(f"line {rows[1][0]}: unsupported history channel")
            refs.extend((line, target, int(s[:10])) for line, s in rows[2:])
        elif kind in ("constraint", "velocity", "gravity", "wall", "imposed"):
            offset = {
                "constraint": 20,
                "velocity": 60,
                "gravity": 40,
                "wall": 20,
                "imposed": 40,
            }[kind]
            refs.append((n, "group", int(rows[1][1][offset : offset + 10])))
            s = rows[1][1]
            if kind in ("imposed", "gravity"):
                func = int(s[:10])
                if func or kind == "imposed":
                    refs.append((n, "function", func))
                if int(s[20:30]) or int(s[30:40]):
                    raise ValueError(f"line {n}: unsupported frame or sensor")
                if kind == "gravity":
                    number(s[60:80])
                    number(s[80:100])
            elif kind == "velocity":
                for i in (0, 20, 40):
                    number(s[i : i + 20])
                if int(s[70:80]):
                    raise ValueError(f"line {n}: unsupported velocity frame")
            elif kind == "constraint" and int(s[10:20]):
                raise ValueError(f"line {n}: unsupported constraint frame")
            loads.append(key)
    if not nodes or not bricks:
        raise ValueError("missing nodes or solids")
    for n, target, idx in refs:
        if idx not in ids[target]:
            raise ValueError(f"line {n}: missing {target} {idx}")
    for n, lo, hi in ranges:
        if (
            not 0 < lo <= hi
            or hi - lo >= len(nodes)
            or not all(i in nodes for i in range(lo, hi + 1))
        ):
            raise ValueError(f"line {n}: invalid node range")
    minimum = math.inf
    used = set()
    seen = set()
    for n, idx, conn in bricks:
        tag = f"line {n}: solid {idx}"
        face = frozenset(conn)
        if len(face) != 8 or face in seen:
            raise ValueError(f"{tag}: repeated nodes or duplicate solid")
        seen.add(face)
        if any(i not in nodes for i in conn):
            raise ValueError(f"{tag}: missing node {min(face - nodes.keys())}")
        used.update(face)
        q = corner_quality([nodes[i] for i in conn])
        if q <= 0:
            raise ValueError(f"{tag}: nonpositive corner Jacobian")
        if q < minimum:
            minimum, worst = q, idx
    if len(used) != len(nodes):
        raise ValueError(f"unconnected node {min(nodes.keys() - used)}")
    return {
        "nodes": len(nodes),
        "solids": len(bricks),
        "parts": len(ids["part"]),
        "materials": len(ids["material"]),
        "loads_and_constraints": loads,
        "min_scaled_corner_jacobian": minimum,
        "worst_solid": worst,
        "end_s": end,
        "interval_s": interval,
    }
