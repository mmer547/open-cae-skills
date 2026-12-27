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
| 16 | [C3D8 elastic and plastic load histories](#calculix) | Restart mismatch detected on Linux ccx 2.20 |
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

## CalculiX

[実行手順](GUIDE.md#16-calculix-assistant)・[一括実行の入力](examples/plasticity.json)・[テスト](tests/test_calculix.py)

100 × 10 × 10 mmの単一C3D8要素、E = 200,000 MPa、ν = 0.3、初期降伏応力250 MPa、線形等方硬化係数10,000 MPa。幾何学的非線形を無効化し、30,000 Nまで引っ張ってから除荷しました。静解析の理論値は最大応力300 MPa、最大変位0.65 mm、残留変位0.50 mm、除荷後の相当塑性ひずみ（PEEQ）0.005です。

| 環境 | 実行 | 残留変位 [mm] | 除荷後のPEEQ | 判定 |
| --- | --- | ---: | ---: | --- |
| Windows、PrePoMax同梱 ccx 2.22 | 連続 | 0.50 | 0.005 | within_limits |
| 同上 | 負荷後の保存データから再開 | 0.50 | 0.005 | within_limits |
| WSL Ubuntu 24.04、Debian版 ccx 2.20 | 連続 | 0.50 | 0.005 | within_limits |
| 同上 | 負荷後の保存データから再開 | 0.20 | 0.002 | review |

Windowsでは連続計算の20増分と、分割した負荷・除荷各10増分の履歴が一致しました。Linux版2.20の再開では、ソルバーが正常終了を表示しても除荷の変位とPEEQが理論値を外れ、スクリプトは終了コード1を返しました。この構成では連続計算を使用してください。両環境で版とビルドが異なり、原因は未特定です。

各収束増分で右端4節点の軸変位、全8積分点の軸応力とPEEQを検査します。各点の許容誤差は理論値の絶対値の10⁻⁵倍と絶対許容値（変位10⁻¹⁰ mm、応力10⁻⁶ MPa、PEEQ 10⁻¹²）の大きい方です。時間軸は静解析の荷重パラメータです。実験、接触、多要素の精度、増分途中の復旧は未検証です。

通常のテストには模擬データでの不一致、欠落、非有限値、保存データの変更を含みます。`CAE_CCX` に信頼できる実行ファイルを指定すると `python -B -m unittest discover -s tests -p test_calculix.py -v` で連続計算と再開の一致も要求します。上記の2.20環境ではこの追加試験は不合格になります。週次の `benchmarks/solvers.py ccx` は弾性例と弾塑性の連続計算を対象にします。

## Technical references

- [CalculiX 2.22 manual](https://www.dhondt.de/ccx_2.22.pdf) · *PLASTIC, *RESTART, *STEP

- [NASA spatial grid convergence](https://www.grc.nasa.gov/www/wind/valid/tutorial/spatconv.html)
- [OpenFOAM snappyHexMesh](https://doc.openfoam.com/2606/tools/pre-processing/mesh/generation/snappyhexmesh/)
- [Elmer Models Manual](https://rsync.nic.funet.fi/pub/files/index/Science/physics/elmer/doc/ElmerModelsManual.pdf)
- [SU2 documentation](https://su2code.github.io/)
