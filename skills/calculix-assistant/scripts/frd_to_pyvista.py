"""Export CalculiX long-format ASCII FRD to PyVista UnstructuredGrid (.vtu)."""

import argparse
import json
from pathlib import Path
import tempfile

from ccx_results import number

# FRD solid type -> (number of nodes, VTK cell type)
SOLIDS = {
    1: (8, 12),   # C3D8
    2: (6, 13),   # C3D6
    3: (4, 10),   # C3D4
    4: (20, 25),  # C3D20 / C3D20R
    5: (15, 26),  # C3D15
    6: (10, 24),  # C3D10
}
KINDS = {0: "static", 1: "dynamic", 2: "frequency", 4: "buckling"}
VECTORS = {"DISP": "D", "VELO": "V", "FORC": "F"}
SCALARS = {"ERROR": "STR(%)", "PE": "PE", "NDTEMP": "T"}
STRESS = ["SXX", "SYY", "SZZ", "SXY", "SYZ", "SZX"]


def fixed(line, width, convert):
    if len(line) % width:
        raise ValueError("invalid fixed-width record")
    return [convert(line[i:i + width]) for i in range(0, len(line), width)]


def nodal(lines, size, components):
    rows = {}
    for line in lines:
        if line.strip() == "-3":
            if len(rows) != size:
                raise ValueError("incorrect node count")
            return rows
        if not line.startswith(" -1"):
            raise ValueError("expected a nodal record")
        node = int(line[3:13])
        values = fixed(line[13:].rstrip(), 12, number)
        if node <= 0 or node in rows or len(values) != components:
            raise ValueError("invalid node ID or component count")
        rows[node] = values
    raise ValueError("truncated nodal results")


def elements(lines, size, points):
    cells = {}
    for line in lines:
        if line.strip() == "-3":
            if not cells or len(cells) != size:
                raise ValueError("incorrect element count")
            return cells
        if not line.startswith(" -1"):
            raise ValueError("expected element header")
        elem, kind = int(line[3:13]), int(line[13:18])
        if kind not in SOLIDS:
            raise ValueError(f"unsupported FRD element type {kind}")
        count, vtk_type = SOLIDS[kind]
        ids = []
        # Each -2 record holds up to ten IDs, ten columns per ID.
        for start in range(0, count, 10):
            row = next(lines, "").rstrip()
            expected = min(10, count - start)
            if not row.startswith(" -2") or len(row) != 3 + 10 * expected:
                raise ValueError(f"invalid connectivity for element {elem}")
            ids.extend(fixed(row[3:], 10, int))
        if (elem in cells or elem <= 0 or len(set(ids)) != count
                or any(i not in points for i in ids)):
            raise ValueError(f"invalid element {elem}")
        # CalculiX frd.c writes vertical midsides before top midsides.
        # Restore the INP order used by VTK for quadratic bricks and wedges.
        if kind == 4:
            ids[12:] = ids[16:] + ids[12:16]
        elif kind == 5:
            ids[9:] = ids[12:] + ids[9:12]
        cells[elem] = (vtk_type, ids)
    raise ValueError("truncated elements")


def field(lines, points):
    header = next(lines, "").split()
    if len(header) != 4 or header[0] != "-4" or header[3] != "1":
        raise ValueError("expected nodal field")
    name, count = header[1], int(header[2])
    labels = []
    for _ in range(count):
        row = next(lines, "").split()
        if len(row) < 2 or row[0] != "-5":
            raise ValueError("missing component header")
        if row[1] != "ALL":
            labels.append(row[1])
    if name in VECTORS:
        if labels != [VECTORS[name] + str(i) for i in (1, 2, 3)]:
            raise ValueError(f"unexpected {name} components")
    elif name == "STRESS":
        if labels != STRESS:
            raise ValueError("unexpected stress order")
    elif name not in SCALARS or labels != [SCALARS[name]]:
        raise ValueError(f"unsupported FRD field {name}")
    rows = nodal(lines, len(points), len(labels))
    if rows.keys() != points.keys():
        raise ValueError(f"{name} node IDs do not match the mesh")
    return name, [rows[node] for node in points]


def frames(lines):
    """Yield one mesh and its arrays per increment or eigenmode, in file order."""
    points = cells = current = position = None
    arrays = {}
    for line in lines:
        record = line.strip()
        if record.startswith("2C") or record.startswith("3C"):
            if line[73:75].strip() != "1":
                raise ValueError("expected long-format ASCII mesh")
            count = int(line[24:36])
            if record.startswith("2C") and points is None and count > 0:
                points = nodal(lines, count, 3)
            elif record.startswith("3C") and points and cells is None:
                cells = elements(lines, count, points)
            else:
                raise ValueError("unexpected or repeated mesh")
        elif record.startswith("1PSTEP"):
            if position:
                raise ValueError("missing dataset after 1PSTEP")
            _, _, inc, step = record.split()
            position = (int(step), int(inc))
        elif record.startswith("100C"):
            if not cells or not position or line[73:75].strip() != "1":
                raise ValueError("expected mesh and long-format ASCII results")
            if int(line[24:36]) != len(points):
                raise ValueError("partial nodal results are not supported")
            kind = KINDS.get(int(line[56:58]))
            if not kind:
                raise ValueError("unsupported analysis type")
            step, inc = position
            position = None
            meta = dict(step=step, increment=inc, analysis=kind,
                        dataset=int(line[58:63]), value=number(line[12:24]))
            if current and current != meta:
                yield points, cells, current, arrays
                arrays = {}
            current = meta
            name, values = field(lines, points)
            if name in arrays:
                raise ValueError(f"duplicate FRD field {name}")
            arrays[name] = values
        elif record == "9999":
            if position:
                raise ValueError("missing dataset before FRD terminator")
            if not current:
                raise ValueError("no results in FRD, request *NODE FILE or *EL FILE")
            if any(rest.strip() for rest in lines):
                raise ValueError("trailing data after FRD terminator")
            yield points, cells, current, arrays
            return
        elif record and not record.startswith(("1C", "1U", "1P")):
            raise ValueError(f"unknown FRD record {record[:16]}")
    raise ValueError("missing FRD terminator")


def grid_for(points, cells, meta, arrays):
    import numpy as np
    import pyvista as pv

    index = {node: i for i, node in enumerate(points)}
    connectivity, types = [], []
    for kind, ids in cells.values():
        connectivity.extend([len(ids)] + [index[node] for node in ids])
        types.append(kind)
    grid = pv.UnstructuredGrid(np.array(connectivity), np.array(types, dtype=np.uint8),
                               np.asarray(list(points.values()), dtype=float))
    grid.point_data["node_id"] = np.array(list(points), dtype=np.int64)
    grid.cell_data["element_id"] = np.array(list(cells), dtype=np.int64)
    for key, value in meta.items():
        grid.field_data[key] = [value]
    for name, values in arrays.items():
        data = np.array(values)
        if name == "STRESS":
            for label, component in zip(STRESS, data.T):
                grid.point_data[label] = component
            xx, yy, zz, xy, yz, zx = data.T
            with np.errstate(over="raise", invalid="raise"):
                grid.point_data["von_Mises"] = np.sqrt(
                    ((xx-yy)**2 + (yy-zz)**2 + (zz-xx)**2) / 2 + 3*(xy**2 + yz**2 + zx**2)
                )
        else:
            grid.point_data[name] = data.ravel() if data.shape[1] == 1 else data
    if "DISP" in arrays:
        grid.set_active_vectors("DISP")
    return grid


def export(path, out, selected=None):
    if selected is not None and selected < 1:
        raise ValueError("frame numbering starts at 1")
    if out.exists():
        raise FileExistsError(f"output already exists: {out}")
    # A damaged later frame must not leave a plausible but incomplete series.
    with tempfile.TemporaryDirectory(dir=out.parent) as scratch:
        staged = Path(scratch)
        result = write_frames(path, staged, selected)
        out.mkdir()
        for item in staged.iterdir():
            item.rename(out / item.name)
    return result


def write_frames(path, out, selected):
    written = []
    with path.open(encoding="ascii") as stream:
        for i, (points, cells, meta, arrays) in enumerate(frames(stream), 1):
            if selected is not None and selected != i:
                continue
            grid = grid_for(points, cells, meta, arrays)
            name = f"frame_{i:05d}.vtu"
            grid.save(out / name)
            written.append(dict(file=name, frame=i, fields=list(grid.point_data.keys()), **meta))
    if not written:
        raise ValueError("frame outside file")
    result = dict(nodes=len(points), elements=len(cells), frames=written)
    (out / "frames.json").write_text(json.dumps(result, indent=2, allow_nan=False), encoding="utf8")
    return result


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("frd", type=Path)
    parser.add_argument("out", type=Path, help="new directory")
    parser.add_argument("--frame", type=int, help="one-based frame, default all")
    args = parser.parse_args()
    try:
        result = export(args.frd, args.out, args.frame)
        print(json.dumps(dict(nodes=result["nodes"], elements=result["elements"],
                              frames=len(result["frames"]))))
    except ImportError as exc:
        parser.error(f"install pyvista in the current Python environment ({exc})")
    except (OSError, ValueError, ArithmeticError, RuntimeError) as exc:
        parser.error(str(exc))
