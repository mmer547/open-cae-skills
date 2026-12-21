# 検証範囲 / Verification matrix

[N11–N20 計算復旧・資源監視・並列数変更・周期統計・境界層・非定常解析](OPERATIONS.md)

[拡張版の検証記録と版固定の実計算手順](benchmarks/README.md) を参照してください。Python拡張テストは33件合格。以下は初版からの対象範囲です。

初版の検証対象はツールの動作と合成データです。実機の実測値との比較は行っていません。条件・許容値は解析ごとに設定してください。

| # | 確認した内容 / Checked | 限界 / Limits |
| --- | --- | --- |
| 1–2 | File layout, residual CSV, ASCII/binary STL, defective inputs | No full dictionary or intersection check |
| 3–5 | checkMesh excerpts, steady window, known second-order sequence and rejected inputs | Unequal ratios and periodic block means covered by extensions |
| 6 | Closed a missing triangular face, reread STL | No guarantee for arbitrary holes |
| 7, 15 | FreeCAD STEP round trip, box and plate meshing in Gmsh | Volume and element counts only. No solver quality certification |
| 8, 10–11 | snappyHexMesh dictionary, lid-driven cavity generation, plan and log diagnosis | 1912 and 2412 cavity tested. No snappyHexMesh execution |
| 9 | ParaView 5.13.2 slice, contour and streamlines saved as VTP | PNG rendering not tested |
| 12–14 | Wall distance, inlet k, seeded design repeatability, constrained Pareto front | Re-evaluate proposals with actual solvers |
| 16 | C3D8 deck, analytical stress and elongation | ccx 2.20 displacement checked |
| 17 | Four triangular elements, analytical heat flux and midpoint temperature | Elmer 26.2 midpoint checked |
| 18 | Marker validation, two configurations, bounded step on synthetic derivatives | SU2 8.3.0 direct, adjoint, projection, deformation and trial tested |
| 19–20 | Five inspection stages, CSV, manifest, report and review exit code | Read-only inspection chain. No solver scheduling |
| 21 | [Execution and regression records](EXECUTION.md) | Serial/MPI restart, Co retry, snappyHexMesh, thermal, structural and adjoint examples |

## Reproduction

Run from the repository root. The basic suite skips three external tests. The
full run on Linux used Python 3.12, trimesh 5.2.5, NetworkX 3.7, SciPy, gmsh
5.0.0, FreeCAD and pvpython. Use the interpreter and FreeCAD library location
appropriate for your installation. Example for a Debian-style FreeCAD layout:

```sh
python -B -m unittest discover -s tests -v
python -m pip install -r skills/stl-geometry-repair/requirements.txt -r skills/gmsh-mesh-generator/requirements.txt
CAE_EXTERNAL=1 FREECAD_LIB=/usr/lib/freecad/lib FREECAD_PYTHON=/usr/bin/python3 python -B -m unittest discover -s tests -v
```

Original suite: 23 tests passed, zero skipped. The plate volume was 15607.3009183 mm³
for 80 × 40 × 5 mm with a 10 mm bore. The example Gmsh run produced 1228
volume elements for the plate. Counts may vary by mesher version.
The heat and stress references come from Fourier conduction and uniaxial
elasticity. The ring mesh only exercises the SU2 input format.

## Technical references

- [NASA spatial grid convergence](https://www.grc.nasa.gov/www/wind/valid/tutorial/spatconv.html)
- [OpenFOAM snappyHexMesh](https://doc.openfoam.com/2606/tools/pre-processing/mesh/generation/snappyhexmesh/)
- [Elmer Models Manual](https://rsync.nic.funet.fi/pub/files/index/Science/physics/elmer/doc/ElmerModelsManual.pdf)
- [SU2 documentation](https://su2code.github.io/)
