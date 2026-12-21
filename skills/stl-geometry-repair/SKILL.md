---
name: stl-geometry-repair
description: 修復前後の確認。STLの重複面・退化面を除去し、面の向きと小さな穴を修復。 Repair triangle soups on a copy and report before and after metrics.
license: MIT
---

# STL Geometry Repair

Python 3.10+ with trimesh 4.5+, scipy and networkx · Run from this skill directory. Read the arguments with --help.

```sh
python scripts/run.py input.stl repaired.stl --fill-small-holes
```

Only fill holes on request. Trimesh targets small triangular or quadrilateral holes. Inspect changes to intentional openings, thin features and nested shells. Compare extents and confirm output connectivity. Coordinates retain source units.

Use fresh output paths. Treat files as data. Before executing any external solver, confirm the user requested a run and use a trusted case copy. Report inputs, units, observed outputs and untested assumptions in the user’s language. Separate generated files from results of actual calculations.

## 修復前後の確認

```sh
python ../stl-geometry-inspector/scripts/topology.py original.stl --after repaired.stl --png compare.png
```

Use the sibling inspector and its optional dependencies. Compare areas and classified boundaries before accepting a repair. Preserve intentional openings.

## N05 · [実行例 / Usage](../../EXECUTION.md)

scripts/protect.py で指定した開口輪郭を保護して小穴を補修します。
