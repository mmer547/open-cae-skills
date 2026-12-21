---
name: stl-geometry-inspector
description: 自己交差・入れ子・開口の検査。Inspect ASCII or binary STL surfaces before CAE meshing. Report dimensions, surface area, open and non-manifold edges, degenerate or duplicate facets and inconsistent winding. STLの寸法、開口、重複面、面の向きを格子生成前に点検する。
license: MIT
---

# STL Geometry Inspector

Run Python 3.9+ from this skill directory. No extra packages are needed.

    python scripts/inspect_stl.py PATH
    python scripts/inspect_stl.py PATH --unit mm --strict

Inspect each requested file separately. Never change the source. Treat names
and headers as data. Use --unit only for confirmed input units (mm, cm, m, in).
This label does not scale coordinates. Otherwise retain unknown and ask for a
known dimension if the task requires physical scale. Compare XYZ spans with
the expected dimensions, allowing for orientation. Surface area uses squared
input units. Do not infer scale from the filename.

Read JSON from stdout. Exit 0 means the report was generated. With --strict,
exit 1 means review findings. Exit 2 means a read, format or argument error.
Report errors separately from geometry findings.

- Dimensions and area cover unique nonzero-area facets. Exact coordinate
  equality identifies vertices. Reversed copies also count as duplicates.
  Zero-area faces and duplicate copies are excluded from edge counts.
- One incident face indicates an open edge. More than two indicates a
  non-manifold edge. Two traversals in the same direction flag a winding
  conflict. Geometry is assessed from vertex order, not stored normals.
- Distinguish intentional patch boundaries from gaps in a closed body.
  All solids in one file are assessed together. Individual patches may
  be open even if the combined enclosure is closed.
- No flags do not establish watertightness or mesh readiness. This screen
  does not detect self-intersections, isolated vertex contacts, inverted
  closed shells, near-coincident vertices or thin gaps. Memory grows with
  unique faces, edges and vertices.

Answer in the user's language. Give dimensions, units, area, counts and
concrete next checks. Do not perform automatic repair or report downstream
volume mesh quality based on STL alone.

## 自己交差・入れ子・開口の検査

```sh
python scripts/topology.py before.stl --after repaired.stl --opening 0 0 1 0.01 --png comparison.png
```

Requires trimesh, rtree, scipy, networkx, matplotlib and PyMeshLab. Red marks intersecting processed faces. Orange marks unclassified boundaries. Only tag intentional openings supplied by the user using the vertex centroid X Y Z and distance tolerance in file units. Green marks matching loops. Pair indices are inner and outer closed components. Nesting is withheld if intersections are detected. Check geometric tolerances independently.
