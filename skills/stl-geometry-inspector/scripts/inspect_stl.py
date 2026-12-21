"""Read-only STL screening using exact vertex coordinates."""
import argparse
import json
import math
import struct
from pathlib import Path

FACET = struct.Struct("<12fH")


def vector(tokens):
    if len(tokens) != 3:
        raise ValueError("expected three coordinates")
    xyz = tuple(map(float, tokens))
    if not all(map(math.isfinite, xyz)):
        raise ValueError("non-finite STL value")
    return xyz


def ascii_faces(stream):
    lines = (line.strip().split() for line in stream if line.strip())

    def take(*prefix):
        row = next(lines, [])
        if [word.lower() for word in row[:len(prefix)]] != list(prefix):
            raise ValueError("expected " + b" ".join(prefix).decode())
        return row[len(prefix):]

    inside = False
    for row in lines:
        keyword = row[0].lower()
        if keyword == b"solid" and not inside:
            inside = True
        elif keyword == b"endsolid" and inside:
            inside = False
        elif inside and keyword == b"facet" and len(row) > 1 and row[1].lower() == b"normal":
            vector(row[2:])
            take(b"outer", b"loop")
            points = [vector(take(b"vertex")) for _ in range(3)]
            take(b"endloop")
            take(b"endfacet")
            yield points
        else:
            raise ValueError("invalid ASCII structure or incorrect binary length")
    if inside:
        raise ValueError("missing endsolid")


def binary_faces(stream, count):
    for _ in range(count):
        values = FACET.unpack(stream.read(FACET.size))
        vector(values[:3])
        yield [vector(values[i:i+3]) for i in (3, 6, 9)]


def subtract(a, b):
    return tuple(x - y for x, y in zip(a, b))


def cross(a, b):
    x, y, z = a
    u, v, w = b
    return (y*w - z*v, z*u - x*w, x*v - y*u)


def inspect(path, unit="unknown"):
    vertices, faces, edges = {}, set(), {}
    duplicates = degenerate = 0
    area = 0.0
    with path.open("rb") as stream:
        header = stream.read(84)
        count = int.from_bytes(header[80:], "little")
        binary = len(header) == 84 and path.stat().st_size == 84 + count * FACET.size
        if not binary:
            stream.seek(0)
        triangles = binary_faces(stream, count) if binary else ascii_faces(stream)
        total = 0
        for total, points in enumerate(triangles, 1):
            a, b, c = points
            normal = cross(subtract(b, a), subtract(c, a))
            size = math.hypot(*normal)
            if not math.isfinite(size):
                raise ValueError("coordinate range too large")
            if size == 0:
                degenerate += 1
                continue
            ids = [vertices.setdefault(p, len(vertices)) for p in points]
            face = tuple(sorted(ids))
            if face in faces:
                duplicates += 1
                continue
            faces.add(face)
            area += size / 2
            for x, y in zip(ids, ids[1:] + ids[:1]):
                key = (min(x, y), max(x, y))
                n, balance = edges.get(key, (0, 0))
                edges[key] = (n + 1, balance + (1 if x < y else -1))
    if not total:
        raise ValueError("empty STL")
    low = [min(p[i] for p in vertices) for i in range(3)] if vertices else None
    high = [max(p[i] for p in vertices) for i in range(3)] if vertices else None
    issues = dict(
        degenerate_faces=degenerate,
        duplicate_faces=duplicates,
        boundary_edges=sum(n == 1 for n, _ in edges.values()),
        non_manifold_edges=sum(n > 2 for n, _ in edges.values()),
        winding_conflicts=sum(n == 2 and b != 0 for n, b in edges.values()),
    )
    return dict(format="binary" if binary else "ascii", unit=unit,
                triangles=total, unique_faces=len(faces), vertices=len(vertices),
                minimum=low, maximum=high, dimensions=subtract(high, low) if low else None,
                surface_area=area, issues=issues,
                status="review" if any(issues.values()) else "no_flagged_issues")


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("path", type=Path)
    cli.add_argument("--unit", choices=["mm", "cm", "m", "in", "unknown"], default="unknown")
    cli.add_argument("--strict", action="store_true", help="exit 1 for flagged geometry")
    args = cli.parse_args()
    try:
        result = inspect(args.path, args.unit)
        print(json.dumps(result, indent=2, allow_nan=False))
    except (OSError, ValueError, struct.error) as exc:
        cli.error(str(exc))
    if args.strict and result["status"] == "review":
        raise SystemExit(1)
