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
| 22 | [OpenCourant](#opencourant) wave propagation, contact, drop, plasticity, failure, MPI, recovery and VTK | Rods, coupons and a single meshed solid. Local MPI on rods and paired drop tests |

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
python -B -m unittest discover -s tests -p 'test_opencourant*.py' -v
```

実計算、MPI 比較、Gmsh 5.0.0 を有効にした OpenCourant のテストは Linux（WSL）で50件すべて合格しました。Windows では49件が合格し、Linux 専用の一括実行の中断試験1件をスキップしました。WSL のリポジトリ全体では107件中91件が合格し、他のスキルで外部ツール・追加ライブラリを使う16件はスキップしました。Gmsh のない環境では STEP と STL の実ファイル試験を省きます。

### OpenCourant operations

このリポジトリの [OpenFOAM 入力点検](skills/openfoam-case-inspector/SKILL.md)、[ソルバー実行](skills/openfoam-solver-assistant/SKILL.md)、[実行管理](OPERATIONS.md)、[格子収束の評価](skills/cfd-verification/SKILL.md)を比較対象にしました。判定基準は、利用者が同じ作業を実行し、根拠となるファイルから結果を確認できることです。流体と構造の物理モデルの種類は比較に含めていません。

| 作業 | 変更前 | 今回の実装と確認結果 | 適用上の制限 |
| --- | --- | --- | --- |
| 入力点検と実行 | 生成した例題の実行 | 既存の2デッキを点検し、別の場所で実行。参照切れと反転した要素を検出 | 例題と同形式の単独の六面体モデル。外部参照、シェル、一般の組立品は対象外 |
| 異常診断 | 終了、時刻、誤差の最大値 | 計算途中の一覧、サイクルごとの CSV、指定範囲を外れた最初の行を確認 | 印字された時刻だけを判定。閾値は個別に設定 |
| 並列実行と再開 | 棒の直列・MPI 比較 | 5例題で2～8区間の保存点を検査し、破損前まで戻って再開 | 保存状態の再利用は同一ランク数。変更時は元入力から再計算。単一ホストで例題のうち棒の3例が MPI 対応 |
| 一括実行と報告 | 単独実行と手動の報告書生成 | WSL で7ジョブを監視し、各ジョブの Markdown と HTML を生成。再利用も確認 | Linux の実行管理機能を使用。失敗時に物性や境界条件を変更しない |
| 分割数と計算結果の関係 | 手作業で比較 | 到達時刻の誤差、収束次数、外挿値、格子収束指数（GCI）を計算 | 棒の軸方向に等比で細分化する3条件。出力間隔や時間刻みの影響を含む |

形状からの格子作成、時系列表示、複数保存点からの復旧、並列数の変更に対応しました。OpenFOAM と共通の作業を行える範囲は、形状では単一部品、復旧では現象別の5例題です。対照付き落下と任意の既存デッキは複数保存点からの復旧の対象外です。

**再開結果の比較**　[運用手順](skills/opencourant-assistant/references/operations.md)のとおり、Windows で各例題の終了予定時刻の半分を指定して保存し、別ディレクトリで後半を計算しました。連続計算と同じランク数で、結合した CSV の全列と観測値が一致しました。弾性波176点、塑性と破壊は各681点を直列、接触421点、落下5579点を2ランクで比較しました。WSL の自動試験では、前半保存直後に処理を中断させ、次の試行で Starter を起動せず後半を完了しました。任意の時刻に強制停止した計算からの復旧は未検証です。

**分割数の比較**　[7件の一括実行](EXECUTION.md#opencourant)のうち、弾性棒の軸方向要素数だけを50、100、200に変更しました。到達時刻の理論値 200 µs に対する相対誤差は順に1.342%、0.415%、0.154%です。推定次数は1.826、外挿値は200.102 µs、最も細かい分割の GCI は0.128%でした。既存の不等格子用スクリプトに同じ計算値を細かい順で渡しても、上記の桁で一致しました。これは計算方法の照合です。実験値との比較や、時間刻みを独立に変えた試験は実施していません。

```sh
python skills/cfd-verification/scripts/run.py --h 0.005 0.01 0.02 --values 0.00020030738320035038 0.00020083019300558437 0.0002026835833282744
```

### OpenCourant integrated drop

Windows x86-64 の同じ配布版で[対照付き落下](skills/opencourant-assistant/references/drop.md)を計算しました。質量18.32 gの正四角錐台を100 mmの高さから静止状態で解放し、重力加速度9.80665 m/s²、床は剛体としました。接触の理論時刻は142.809 ms、衝突速度は1.400475 m/s、運動エネルギーは17.9658 mJです。80要素の計算では両条件とも初めて床の力積を検出した時刻が142.795 ms、直前の速さが1.400006 m/s、運動エネルギーが17.9566 mJでした。

| 80要素の計算 | 最終標本の時刻 (ms) | 上向き力積 (N·s) | 塑性仕事 (mJ) | 削除通知 | エネルギー収支の最大誤差 |
| --- | ---: | ---: | ---: | ---: | ---: |
| 破壊則なし | 146.4072 | 0.03561838 | 14.8373 | 0 | 0.309% |
| 破壊則あり、D1 = 0.07 | 146.4002 | 0.01089383 | 9.2494 | 4 | 0.296% |

直列と MPI 2ランクで上記の結果が一致しました。破壊ありで削除された要素は最下層の1～4です。運動量から求めた力積との差を衝突直前の理論運動量で割ると、両条件とも0.056%以下でした。破壊ありでは最終標本でも鉛直方向の全運動量が負です。表は観測期間中の結果で、衝突の全過程や破壊エネルギーの評価はできません。

**分割依存性**　断面を2 × 2のまま `--layers` を10、20、30に変えると、破壊ありの削除数は4、4、8、最終の力積は順に0.01272、0.01089、0.01619 N·sでした。破壊則なしは0.03572、0.03562、0.03589 N·sでした。破壊ありの力積は収束を確認できず、材料値は仮定で実測値との比較も行っていません。

**形状と質量**　[メッシュ生成](skills/opencourant-assistant/references/mesh.md)では穴あき板の STEP で最小の正規化ヤコビアンが0.03246から0.07676へ改善しました。1224要素で CAD 体積との差は0.911%です。STL では目標寸法4 mm、1316要素で入力三角形が囲む体積との差は1.787%でした。両形状と10 mm角の立方体を `--approach .0005 --post-time .0015 --frames 20 --failure-strain .02` で計算しました。最初の99.5 mmは自由落下の式を使い、最後の0.5 mmから計算しました。各モデルで六面体の体積に密度を掛けた質量と出力質量が0.1%以内で一致しました。

**可視化**　[時系列変換](skills/opencourant-assistant/references/visualization.md)後に VTK 9.7.3 で23組453フレームを読み直し、時刻、配列、要素数、変位・相当塑性ひずみ・ミーゼス応力の最大値、最終非活性数を照合しました。80要素の直列計算では最寄りの CSV 標本と比べて計測点の軸応力差は最大0.5 Pa、塑性ひずみ差は6 × 10⁻⁸以下でした。ParaView の画面操作は未検証です。

穴あき板 STL は削除通知と最終画像での完全非活性化がともに488要素でした。穴あき板 STEP では510対507、立方体 STL では330対329で、差を `review` として検出しました。立方体 STEP の別条件（`--approach .0002 --failure-strain .005 --frames 12`）では46対42で、1要素が非活性化の途中、3要素が最終画像の後に削除されました。

**保存点と並列数変更**　[複数区間での実行](skills/opencourant-assistant/references/recovery.md)では、5例題とも4区間を結合した CSV 全列が連続計算と一致しました。弾性棒の2ランク計算で第4区間の1領域を破損させると第3区間までを再利用して完了しました。1→2、2→4、2→1ランクの直接再開はソルバーが拒否しました。2→4ランクの再分割では時刻0から計算し直し、元の有効な3区間132標本を照合しました。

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
