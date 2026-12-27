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
| 22 | [OpenCourant](#opencourant) wave propagation, contact, drop, plasticity, failure and MPI | Elastic rods and single-brick coupons, local MPI on rods only |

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

この試験は小ひずみの線形弾性棒に限定されます。許容値は例題用です。要素数を増やしてもエネルギー変動は単調には減少しません。

### 追加例題の検証

接触と自由落下は力積と運動量収支、塑性と破壊は単軸近似と対照試験片、MPI は同一入力の直列結果を照合先としました。以下は [既定条件](skills/opencourant-assistant/references/benchmarks.md) での Windows 版の実計算です。相対誤差は丸める前の値から求めています。

| 例題 | 照合量 | 基準 | 計算結果 | 相対誤差 |
| --- | --- | ---: | ---: | ---: |
| 接触 | 接触開始 | 1.000 ms | 0.993187 ms | 0.681% |
| 接触 | 壁の力積の大きさ | 0.200 N·s | 0.197914 N·s | 1.043% |
| 高さ10 mmからの落下 | 初接触 | 45.1601 ms | 45.1558 ms | 0.010% |
| 同上 | 衝突直前速度 | 0.442869 m/s | 0.442701 m/s | 0.038% |
| 同上 | 衝突直前運動エネルギー | 9.80665 mJ | 9.80106 mJ | 0.057% |
| 弾塑性引張 | 最終軸応力 | 268.460 MPa | 268.436 MPa | 0.009% |
| 同上 | 最終相当塑性ひずみ | 0.0184603 | 0.0184377 | 0.122% |
| 延性破壊 | 非活性化開始時刻 | 561.057 µs | 562.507 µs | 0.258% |
| 同上 | 開始時の相当塑性ひずみ | 0.010000 | 0.010029 | 0.287% |

接触と落下では先端が反発し、記録された先端節点の最大貫入量は0 m でした。落下では壁の力積 0.0895964 N·s と重力を含めた運動量収支が相対差 3×10⁻⁸ 以内で一致しました。接触面に横拘束を重ねず、Starter の警告が0件であることも確認しました。

引張では公称ひずみ2%まで載荷しました。塑性例の塑性仕事は4.782 J。破壊例では Engine が要素1のみの削除を記録し、最終 OFF と軸応力はともに0でした。要素2の対照片は有効なまま、塑性例と同じ最終軸応力に達しました。両例とも入力仕事が小さい最初の増分で Engine の ERROR は8.0%です。全履歴のエネルギー収支の最大絶対差を最終外力仕事で割ると、塑性例は0.003%、破壊例は0.089%でした。

要素1の OFF が最初に低下した標本は 562.507 µs（OFF = 0.8）、0になった標本は 578.449 µs、軸応力も0になった標本は 579.898 µs です。ソリッドでは [LAW2 の限界塑性ひずみだけでは要素を削除しない](https://help.altair.com/hwsolvers/rad/topics/solvers/rad/faq_rad_material_failure_r.htm)ため、[独立した破壊則 /FAIL/JOHNSON](https://2022.help.altair.com/2022/hwsolvers/rad/topics/solvers/rad/fail_johnson_starter_r.htm) の固体要素削除を有効にしました。

追加で、完全塑性（硬化係数0）、限界塑性ひずみ0.012、初速0.5 m/s・200分割の接触、高さ100 mmの落下でも各例題の照合を実施しました。検証範囲は摩擦なしの平面、独立した材料試験と単一ホストです。製品の破損予測、複数物体間の一般接触、き裂経路、並列性能を評価する試験ではありません。

### MPI と再現手順

棒の3例は1領域の SMP と2ランクの MPI を比較します。Starter の全分割ファイル、Engine の領域数とプロセス数、両実行の正常終了とサイクル数の一致を確認します。[比較スクリプト](skills/opencourant-assistant/scripts/compare_mpi.py)で `observed` の各値と、全標本の時刻・内部エネルギー・運動エネルギー・軸方向運動量・変位・速度、接触と落下では壁の力積も照合します。相対許容差は 10⁻⁵、絶対許容差は 10⁻¹²、各プロセスは1スレッドです。

Windows の同梱 Intel MPI と WSL の OpenMPI 4.1.4 で、3例とも直列との比較に合格しました。Windows では弾性波176標本、接触421標本、落下5579標本で比較対象の全列の最大絶対差が CSV 出力精度で0でした。落下例では4ランクでも同じ結果を確認しました。[公式の実行手順](https://github.com/OpenCourant/OpenCourant/blob/main/INSTALL.md)も参照してください。

テストはリポジトリ直下で実行します。`OPENCOURANT_TEST_ROOT` に上記の展開先を設定すると実計算も含みます。さらに `OPENCOURANT_TEST_MPI=1` を設定すると直列・MPI 比較も有効になります。未設定時はソルバーを起動せず、合成データで異常終了、時刻歴の欠損、未反発、削除要素の取り違え、分割の欠落、ランク数の不一致などを確認します。

```sh
python -B -m unittest discover -s tests -p test_opencourant.py -v
```

実計算と MPI 比較を両方有効にして、Windows と WSL で OpenCourant のテスト各21件がすべて合格しました。WSL のリポジトリ全体では78件中62件が合格し、他のスキルで外部ツール・追加ライブラリを使う16件はスキップしました。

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
