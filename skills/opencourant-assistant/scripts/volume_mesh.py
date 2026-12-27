"""Mesh STEP solids or one closed STL shell as conforming linear bricks."""

import argparse
import hashlib
import json
import math
from collections import defaultdict
from itertools import combinations
from pathlib import Path

from deck import corner_quality


def determinant(a, b, c, d):
    x, y, z = (u - v for u, v in zip(b, a))
    p, q, r = (u - v for u, v in zip(c, a))
    s, t, u = (w - v for w, v in zip(d, a))
    return x * (q * u - r * t) + y * (r * s - p * u) + z * (p * t - q * s)


def subdivide(points, tetrahedra, pool=None):
    # A shared pool makes all vertex, edge and face nodes conform across parts.
    nodes, lookup = pool if pool is not None else ([], {})
    bricks = []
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
            "node_count": len({i for b in bricks for i in b}) if pool else len(nodes),
        },
    }


def points_m(mesh):
    tags, xyz, _ = mesh.getNodes()
    return {
        int(tag): tuple(float(v) * 1e-3 for v in xyz[i * 3 : i * 3 + 3])
        for i, tag in enumerate(tags)
    }


def connected_count(neighbors, start):
    found = set()
    stack = [start]
    while stack:
        item = stack.pop()
        if item not in found:
            found.add(item)
            stack.extend(neighbors[item])
    return len(found)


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
    if connected_count(adjacent, 0) != len(contributions):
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


def step_parts(model, args):
    volumes, parts = [], []
    for index, source in enumerate([args.source, *args.add_step], 1):
        entities = model.occ.importShapes(str(source), format="step")
        if not entities or any(dim != 3 for dim, _ in entities):
            raise ValueError("each STEP must supply at least one solid")
        model.occ.synchronize()
        for solid_index, entity in enumerate(entities, 1):
            volume = model.occ.getMass(*entity) * 1e-9
            if not math.isfinite(volume) or volume <= 0:
                raise ValueError("invalid STEP volume")
            volumes.append(entity)
            parts.append(
                {
                    "id": len(parts) + 1,
                    "source": source.name,
                    "source_index": index,
                    "solid_index": solid_index,
                    "cad_name": model.getEntityName(*entity),
                    "reference_volume_m3": volume,
                }
            )
    if len(volumes) == 1:
        if args.assembly:
            raise ValueError("assembly mode requires multiple solids")
        return volumes, parts
    if not args.assembly:
        raise ValueError("multiple solids require --assembly bonded or independent")
    # Fragment coincident boundaries together. A real overlap either splits
    # a solid or gives two originals ownership of the same resulting region.
    children, mapping = model.occ.fragment(volumes[:1], volumes[1:])
    model.occ.synchronize()
    if (
        len(mapping) != len(volumes)
        or any(len(m) != 1 for m in mapping)
        or len({m[0] for m in mapping}) != len(volumes)
        or set(children) != {m[0] for m in mapping}
    ):
        raise ValueError("overlapping or ambiguous STEP solids")
    volumes = [m[0] for m in mapping]
    for tag, part in zip(volumes, parts):
        if tag[0] != 3 or not math.isclose(
            model.occ.getMass(*tag) * 1e-9, part["reference_volume_m3"], rel_tol=1e-8
        ):
            raise ValueError("fragmentation changed original solid volume")
    return volumes, parts


SIDES = (
    (0, 3, 2, 1),
    (4, 5, 6, 7),
    (0, 1, 5, 4),
    (1, 2, 6, 5),
    (2, 3, 7, 6),
    (3, 0, 4, 7),
)


def interfaces(bricks, parts, mode):
    """Check face connectivity, including legacy inputs without part labels."""
    parent = list(range(len(bricks)))

    def root(i):
        while parent[i] != i:
            parent[i] = parent[parent[i]]
            i = parent[i]
        return i

    owners = {}
    members = defaultdict(set)
    joined_nodes = defaultdict(set)
    pairs = defaultdict(int)
    cursor = 0
    for pid, part in enumerate(parts, 1):
        end = part["last_solid"]
        if (
            type(part["id"]) is not int
            or part["id"] != pid
            or type(part["first_solid"]) is not int
            or part["first_solid"] != cursor + 1
            or type(end) is not int
            or not cursor < end <= len(bricks)
        ):
            raise ValueError("invalid part ID or element range")
        for i in range(cursor, end):
            b = bricks[i]
            if len(parts) > 1:
                for node in b:
                    members[node].add(pid)
            for side in SIDES:
                face = tuple(sorted(b[j] for j in side))
                if face not in owners:
                    owners[face] = (i, pid)
                    continue
                if owners[face] is None:
                    raise ValueError("nonmanifold brick face")
                other, peer = owners[face]
                owners[face] = None
                if peer == pid:
                    parent[root(i)] = root(other)
                else:
                    pairs[peer, pid] += 1
                    joined_nodes[peer, pid].update(face)
        if any(root(i) != root(cursor) for i in range(cursor + 1, end)):
            raise ValueError("disconnected solids must be separate, labelled parts")
        cursor = end
    if cursor != len(bricks):
        raise ValueError("missing part or uncovered elements")
    for node, pids in members.items():
        for pair in combinations(sorted(pids), 2):
            if node not in joined_nodes[pair]:
                raise ValueError("parts touching only along an edge or vertex")
    if mode == "independent":
        if pairs:
            raise ValueError("independent parts must be separated")
    else:
        neighbors = defaultdict(list)
        for a, b in pairs:
            neighbors[a].append(b)
            neighbors[b].append(a)
        if connected_count(neighbors, 1) != len(parts):
            raise ValueError("bonded parts require shared faces")
    return [
        {
            "parts": list(pair),
            "shared_nodes": len(joined_nodes[pair]),
            "shared_faces": n,
        }
        for pair, n in sorted(pairs.items())
    ]


def extract(mesh, args, entities, parts):
    points = points_m(mesh)
    pool = ([], {})
    bricks, details = [], []
    for (_, tag), part in zip(entities, parts):
        types, _, blocks = mesh.getElements(3, tag)
        if list(types) != [4] or len(bricks) + len(blocks[0]) > args.max_bricks:
            raise ValueError("expected TET4 only within the requested brick budget")
        ids = iter(map(int, blocks[0]))
        sub = subdivide(points, zip(ids, ids, ids, ids), pool)
        if len(parts) == 1:
            return sub
        q = sub["quality"]
        error = abs(q["volume_m3"] / part["reference_volume_m3"] - 1)
        if error > args.max_volume_error:
            raise ValueError(f"part {part['id']} exceeds volume tolerance")
        q["worst_solid"] += len(bricks)
        first = len(bricks) + 1
        bricks.extend(sub["bricks"])
        details.append(
            {
                **part,
                "quality": q,
                "relative_volume_error": error,
                "first_solid": first,
                "last_solid": len(bricks),
            }
        )
    links = interfaces(bricks, details, args.assembly)
    metrics = [part["quality"] for part in details]
    worst = min(metrics, key=lambda q: q["min_scaled_corner_jacobian"])
    quality = {
        **worst,
        "volume_m3": math.fsum(q["volume_m3"] for q in metrics),
        "shortest_edge_m": min(q["shortest_edge_m"] for q in metrics),
        "node_count": len(pool[0]),
        "brick_count": len(bricks),
    }
    return {
        "nodes_m": pool[0],
        "bricks": bricks,
        "quality": quality,
        "assembly": {"mode": args.assembly, "parts": details, "interfaces": links},
    }


def source_digest(path):
    h = hashlib.sha256()
    with path.open("rb") as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b""):
            h.update(block)
    return h.digest()


def build(gmsh, args):
    sources = [args.source, *args.add_step]
    digests = [source_digest(source) for source in sources]
    model = gmsh.model
    model.add("solid")
    gmsh.option.setNumber("General.Terminal", 0)
    gmsh.option.setNumber("General.NumThreads", 1)
    gmsh.option.setNumber("Mesh.Optimize", 0)
    for opt in ("Min", "Max"):
        gmsh.option.setNumber("Mesh.MeshSize" + opt, args.size_m * 1000)
    if args.source.suffix.lower() == ".stl":
        reference = import_stl(gmsh, args.source, args.stl_unit)
        entities, parts = model.getEntities(3), [{"reference_volume_m3": reference}]
    else:
        gmsh.option.setString("Geometry.OCCTargetUnit", "MM")
        entities, parts = step_parts(model, args)
        for part in parts:
            part["source_sha256"] = digests[part["source_index"] - 1].hex()
        reference = math.fsum(part["reference_volume_m3"] for part in parts)
    if any(source_digest(p) != digest for p, digest in zip(sources, digests)):
        raise ValueError("source changed during import")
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
            candidate = extract(model.mesh, args, entities, parts)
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
        source_sha256=digests[0].hex()
        if len(digests) == 1
        else hashlib.sha256(b"".join(digests)).hexdigest(),
        reference_volume_m3=reference,
        **attempts,
    )
    return best


def save_mesh(out, mesh):
    out.mkdir(parents=True)
    with (out / "mesh.json").open("x", encoding="utf-8") as stream:
        json.dump(mesh, stream, allow_nan=False)


def save_independent(out, mesh):
    for part in mesh["assembly"]["parts"]:
        start = part["first_solid"] - 1
        elements = mesh["bricks"][start : part["last_solid"]]
        old = sorted({n for b in elements for n in b})
        local = {n: i for i, n in enumerate(old, 1)}
        q = part["quality"]
        save_mesh(
            out / f"part-{part['id']}",
            {
                "source": part["source"],
                "source_part": part["id"],
                "source_sha256": part["source_sha256"],
                "solid_index": part["solid_index"],
                "size_m": mesh["size_m"],
                "gmsh_version": mesh["gmsh_version"],
                "stl_unit": None,
                "nodes_m": [mesh["nodes_m"][i - 1] for i in old],
                "bricks": [[local[n] for n in b] for b in elements],
                "quality": {**q, "worst_solid": q["worst_solid"] - start},
                "reference_volume_m3": part["reference_volume_m3"],
                "relative_volume_error": part["relative_volume_error"],
            },
        )


def main():
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument("source", type=Path)
    parser.add_argument("out", type=Path)
    parser.add_argument("--size-m", type=float, required=True)
    parser.add_argument("--min-quality", type=float, default=0.05)
    parser.add_argument("--max-bricks", type=int, default=200000)
    parser.add_argument("--max-volume-error", type=float, default=0.02)
    parser.add_argument("--stl-unit", choices=("m", "mm"))
    parser.add_argument("--add-step", type=Path, action="append", default=[])
    parser.add_argument("--assembly", choices=("bonded", "independent"))
    args = parser.parse_args()
    if (
        not args.source.is_file()
        or args.source.suffix.lower() not in {".step", ".stp", ".stl"}
        or (args.source.suffix.lower() == ".stl") != (args.stl_unit is not None)
    ):
        parser.error("supply a STEP or STL file and specify --stl-unit only for STL")
    if (args.stl_unit and (args.assembly or args.add_step)) or any(
        not p.is_file() or p.suffix.lower() not in (".step", ".stp")
        for p in args.add_step
    ):
        parser.error("assembly mode accepts STEP inputs only")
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
        save_mesh(args.out, result)
        if args.assembly == "independent":
            save_independent(args.out, result)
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
