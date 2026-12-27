"""Mesh a single STEP solid or closed STL shell as conforming linear bricks."""

import argparse
import json
import math
from collections import defaultdict
from pathlib import Path

from deck import corner_quality


def determinant(a, b, c, d):
    x, y, z = (u - v for u, v in zip(b, a))
    p, q, r = (u - v for u, v in zip(c, a))
    s, t, u = (w - v for w, v in zip(d, a))
    return x * (q * u - r * t) + y * (r * s - p * u) + z * (p * t - q * s)


def subdivide(points, tetrahedra):
    nodes, bricks, lookup = [], [], {}
    volumes = []
    minimum = math.inf
    shortest = math.inf

    # Each edge or face has the same node regardless of adjacent tet orientation.
    def node(*ids):
        key = tuple(sorted(ids))
        if key not in lookup:
            xyz = [
                math.fsum(axis) / len(ids) for axis in zip(*(points[k] for k in ids))
            ]
            nodes.append(xyz)
            lookup[key] = len(nodes)
        return lookup[key]

    for tet in tetrahedra:
        if tuple(sorted(tet)) in lookup:
            raise ValueError("duplicate tetrahedron")
        det = determinant(*(points[k] for k in tet))
        if not math.isfinite(det) or det <= 0:
            raise ValueError("nonpositive or nonfinite tetrahedron")
        volumes.append(det / 6)
        a, b, c, d = tet
        # Even permutations preserve orientation at each parent vertex.
        for i, j, k, l in ((a, b, c, d), (b, a, d, c), (c, d, a, b), (d, c, b, a)):
            conn = [
                node(i),
                node(i, j),
                node(i, j, k),
                node(i, k),
                node(i, l),
                node(i, j, l),
                node(i, j, k, l),
                node(i, k, l),
            ]
            coords = [nodes[tag - 1] for tag in conn]
            q = corner_quality(coords)
            if q < minimum:
                minimum, worst = q, len(bricks) + 1
            for m in range(4):
                n = (m + 1) % 4
                shortest = min(
                    shortest,
                    math.dist(coords[m], coords[n]),
                    math.dist(coords[m + 4], coords[n + 4]),
                    math.dist(coords[m], coords[m + 4]),
                )
            bricks.append(conn)
    if not bricks or minimum <= 0:
        raise ValueError("empty mesh or inverted brick")
    return {
        "nodes_m": nodes,
        "bricks": bricks,
        "quality": {
            "min_scaled_corner_jacobian": minimum,
            "worst_solid": worst,
            "shortest_edge_m": shortest,
            "volume_m3": math.fsum(volumes),
            "brick_count": len(bricks),
            "node_count": len(nodes),
        },
    }


def points_m(mesh):
    tags, xyz, _ = mesh.getNodes()
    return {
        int(tag): tuple(float(v) * 1e-3 for v in xyz[i * 3 : i * 3 + 3])
        for i, tag in enumerate(tags)
    }


def shell_volume(points, triangles):
    """Check one consistently oriented closed shell before parametrizing it."""
    edges = {}
    adjacent = defaultdict(list)
    contributions = []
    origin = next(iter(points.values()), None)
    for index, (a, b, c) in enumerate(triangles):
        ab = [x - y for x, y in zip(points[b], points[a])]
        ac = [x - y for x, y in zip(points[c], points[a])]
        norm = math.hypot(*(ab[i - 1] * ac[i] - ab[i] * ac[i - 1] for i in range(3)))
        if not math.isfinite(norm) or norm == 0:
            raise ValueError("degenerate STL triangle")
        for x, y in ((a, b), (b, c), (c, a)):
            if (x, y) in edges:
                raise ValueError("inconsistent STL winding or nonmanifold edge")
            edges[x, y] = index
            if (y, x) in edges:
                neighbor = edges[y, x]
                adjacent[index].append(neighbor)
                adjacent[neighbor].append(index)
        contributions.append(determinant(origin, points[a], points[b], points[c]))
    if not contributions or any((b, a) not in edges for a, b in edges):
        raise ValueError("empty or open STL shell")
    found = set()
    stack = [0]
    while stack:
        face = stack.pop()
        if face not in found:
            found.add(face)
            stack.extend(adjacent[face])
    if len(found) != len(contributions):
        raise ValueError("expected one connected STL shell")
    return math.fsum(contributions) / 6


def import_stl(gmsh, source, unit):
    model = gmsh.model
    mesh = model.mesh
    gmsh.merge(str(source))
    if unit == "m":
        mesh.affineTransform([1000, 0, 0, 0, 0, 1000, 0, 0, 0, 0, 1000, 0])
    mesh.removeDuplicateNodes()
    ids = iter(map(int, mesh.getElementsByType(2)[1]))
    volume = shell_volume(points_m(mesh), zip(ids, ids, ids))
    if not math.isfinite(volume) or volume <= 0:
        raise ValueError("expected outward STL normals and positive volume")
    mesh.classifySurfaces(math.radians(40), True, True, math.pi)
    mesh.createGeometry()
    loop = model.geo.addSurfaceLoop([tag for _, tag in model.getEntities(2)])
    model.geo.addVolume([loop])
    model.geo.synchronize()
    return volume


def extract(mesh, max_bricks):
    types, _, blocks = mesh.getElements(3)
    if list(types) != [4] or len(blocks[0]) > max_bricks:
        raise ValueError("expected TET4 only within the requested brick budget")
    ids = iter(map(int, blocks[0]))
    return subdivide(points_m(mesh), zip(ids, ids, ids, ids))


def build(gmsh, args):
    model = gmsh.model
    model.add("solid")
    gmsh.option.setNumber("General.Terminal", 0)
    gmsh.option.setNumber("General.NumThreads", 1)
    gmsh.option.setNumber("Mesh.Optimize", 0)
    for opt in ("Min", "Max"):
        gmsh.option.setNumber("Mesh.MeshSize" + opt, args.size_m * 1000)
    if args.source.suffix.lower() == ".stl":
        reference = import_stl(gmsh, args.source, args.stl_unit)
    else:
        gmsh.option.setString("Geometry.OCCTargetUnit", "MM")
        model.occ.importShapes(str(args.source), format="step")
        model.occ.synchronize()
        entities = model.getEntities(3)
        if len(entities) != 1:
            raise ValueError("expected exactly one STEP solid")
        reference = model.occ.getMass(*entities[0]) * 1e-9
    if (
        not math.isfinite(reference)
        or reference <= 0
        or 4 * reference / args.size_m**3 > args.max_bricks
    ):
        raise ValueError("invalid volume or requested size exceeds brick budget")
    model.mesh.generate(3)
    # Slivers can collapse before optimization, so inspect both candidates.
    best = None
    attempts = {}
    for stage in ("initial", "optimized"):
        if stage == "optimized":
            model.mesh.optimize("", niter=3)
        try:
            candidate = extract(model.mesh, args.max_bricks)
        except ValueError as exc:
            attempts[stage] = {"rejected": str(exc)}
            continue
        quality = candidate["quality"]
        attempts[stage] = quality
        discrepancy = abs(quality["volume_m3"] / reference - 1)
        if discrepancy > args.max_volume_error:
            attempts[stage]["rejected"] = (
                f"relative volume error {discrepancy:.6g} above {args.max_volume_error}"
            )
            continue
        if (
            best is None
            or quality["min_scaled_corner_jacobian"]
            > best["quality"]["min_scaled_corner_jacobian"]
        ):
            best = candidate
            best.update(selected=stage, relative_volume_error=discrepancy)
    if best is None:
        raise ValueError(f"no usable mesh: {attempts}")
    best.update(
        gmsh_version=gmsh.__version__,
        size_m=args.size_m,
        stl_unit=args.stl_unit,
        min_quality=args.min_quality,
        max_volume_error=args.max_volume_error,
        max_bricks=args.max_bricks,
        source=args.source.name,
        reference_volume_m3=reference,
        **attempts,
    )
    return best


def main():
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument("source", type=Path)
    parser.add_argument("out", type=Path)
    parser.add_argument("--size-m", type=float, required=True)
    parser.add_argument("--min-quality", type=float, default=0.05)
    parser.add_argument("--max-bricks", type=int, default=200000)
    parser.add_argument("--max-volume-error", type=float, default=0.02)
    parser.add_argument("--stl-unit", choices=("m", "mm"))
    args = parser.parse_args()
    if (
        not args.source.is_file()
        or args.source.suffix.lower() not in {".step", ".stp", ".stl"}
        or (args.source.suffix.lower() == ".stl") != (args.stl_unit is not None)
    ):
        parser.error("supply a STEP or STL file and specify --stl-unit only for STL")
    if not (
        math.isfinite(args.size_m)
        and args.size_m > 0
        and 0 < args.min_quality <= 1
        and 0 <= args.max_volume_error < 1
        and args.max_bricks >= 4
    ):
        parser.error("invalid element size, quality limit or brick budget")
    if args.out.exists() or args.out.is_symlink():
        parser.error("use a new output directory")
    try:
        import gmsh

        gmsh.initialize([], readConfigFiles=False)
        try:
            result = build(gmsh, args)
        finally:
            gmsh.finalize()
        q = result["quality"]["min_scaled_corner_jacobian"]
        if q < args.min_quality:
            raise ValueError(
                f"minimum scaled corner Jacobian {q:.6g} below {args.min_quality}"
            )
        args.out.mkdir(parents=True)
        with (args.out / "mesh.json").open("x", encoding="utf-8") as stream:
            json.dump(result, stream, allow_nan=False)
        print(
            json.dumps(
                {k: v for k, v in result.items() if k not in ("nodes_m", "bricks")},
                allow_nan=False,
            )
        )
    except ImportError:
        parser.error("install the Gmsh Python package and its runtime libraries")
    except Exception as error:
        # The Gmsh Python binding raises plain Exception for native errors.
        if type(error) is not Exception and not isinstance(
            error, (ValueError, OSError, ArithmeticError)
        ):
            raise
        parser.error(str(error))


if __name__ == "__main__":
    main()
