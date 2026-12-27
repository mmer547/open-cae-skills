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
| 22 | [OpenCourant](#opencourant) elastic wave arrival, tip displacement, initial energy and energy drift | Fixed-free elastic bar, double precision, single domain |

## OpenCourant

第22弾は入力生成、Starter・Engine の実行、時刻歴の変換、理論照合の順に検証しました。[公式配布版 latest-20261011](https://github.com/OpenCourant/OpenCourant/releases/tag/latest-20261011) の Windows x86-64 と Linux x86-64（WSL）で倍精度、1領域、1スレッドを使用しました。[実行例](GUIDE.md#22-opencourant-assistant)の既定条件で両環境とも Starter のエラー・警告が0件、Engine は176サイクルで正常終了しました。

長さ1 m、断面10 mm角、E = 200 GPa、ρ = 8000 kg/m³、ポアソン比0、初速 −1 m/s。横方向を拘束して一次元の縦波を再現します。波速は √(E/ρ) = 5000 m/s、到達時刻は 200 µs です。自由端速度の最初の符号反転を線形補間し、到達時刻の推定値としました。

| 環境 | 軸方向要素数 | 到達時刻 (µs) | 到達時刻の相対誤差 | エネルギー最大変動 | 既定の2%判定 |
| --- | ---: | ---: | ---: | ---: | --- |
| Windows | 20 | 205.451 | 2.726% | 0.026% | review |
| Windows | 50 | 202.684 | 1.342% | 0.052% | within_limits |
| Windows・Linux | 100 | 200.830 | 0.415% | 0.138% | within_limits |
| Windows | 200 | 200.307 | 0.154% | 0.054% | within_limits |

100要素で時刻100 µs の自由端変位は −0.100 mm、初期運動エネルギーは 0.398 J で、両方とも出力精度内で理論値に一致しました。固定端の集中質量は半要素分で初速0です。最大変動は内部・運動エネルギーの合計を初期運動エネルギーで正規化した値の1からの最大偏差です。Engine の丸められた ERROR 列とは別に CSV から計算します。

この試験は小ひずみの線形弾性棒に限定されます。許容値は例題用です。要素数を増やしてもエネルギー変動は単調には減少しません。接触、塑性、破壊、MPI は検証していません。

テストはリポジトリ直下で実行します。`OPENCOURANT_TEST_ROOT` に上記の展開先を設定すると実計算も含みます。未設定時はソルバーを起動せず、合成データで異常終了、早期停止、時刻歴の欠損、許容値超過などを確認します。

```sh
python -B -m unittest discover -s tests -p test_opencourant.py -v
```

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
