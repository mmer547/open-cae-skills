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
| 16 | [CalculiX input checks, structural benchmarks and FRD export](#calculix) | Contact and transient restart on 2.20 and 2.22, plastic restart on 2.22 |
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

Gmsh 5.0.0 を有効にし、Windows では `OPENCOURANT_TEST_PVPYTHON` に ParaView 6.1.1 の `pvpython.exe` を指定しました。実計算と MPI を含む OpenCourant のテストは Windows と Linux（WSL）で各71件中70件が合格しました。Windows は Linux 専用の一括実行の中断、WSL は ParaView の試験を各1件スキップし、それぞれもう一方の環境で合格しました。WSL のリポジトリ全体では178件中152件が合格し、外部ツールや追加の環境を使う26件をスキップしました。Gmsh のない環境では STEP と STL の実ファイル試験を省きます。

### OpenCourant operations

このリポジトリの [OpenFOAM 入力点検](skills/openfoam-case-inspector/SKILL.md)、[ソルバー実行](skills/openfoam-solver-assistant/SKILL.md)、[実行管理](OPERATIONS.md)、[格子収束の評価](skills/cfd-verification/SKILL.md)を比較対象にしました。判定基準は、利用者が同じ作業を実行し、根拠となるファイルから結果を確認できることです。流体と構造の物理モデルの種類は比較に含めていません。

| 作業 | 変更前 | 今回の実装と確認結果 | 適用上の制限 |
| --- | --- | --- | --- |
| 入力点検と実行 | 生成した例題の実行 | 既存の2デッキを点検し、別の場所で実行。参照切れと反転した要素を検出 | 例題と同形式の単独の六面体モデル。外部参照、シェル、一般の組立品は対象外 |
| 異常診断 | 終了、時刻、誤差の最大値 | 計算途中の一覧、サイクルごとの CSV、指定範囲を外れた最初の行を確認 | 印字された時刻だけを判定。閾値は個別に設定 |
| 並列実行と再開 | 棒の直列・MPI 比較 | 5例題と対応する既存入力で2～8区間の保存点を検査。保存後のスレッド数変更、別の分割で計算済みの区間の再利用 | 単一ホスト。同じ保存状態からの再開は同一ランク数。変更先の保存点がなければ時刻0から再計算 |
| 一括実行と報告 | 単独実行と手動の報告書生成 | WSL で7ジョブを監視し、各ジョブの Markdown と HTML を生成。再利用も確認 | Linux の実行管理機能を使用。失敗時に物性や境界条件を変更しない |
| 分割数と計算結果の関係 | 手作業で比較 | 到達時刻の誤差、収束次数、外挿値、格子収束指数（GCI）を計算 | 棒の軸方向に等比で細分化する3条件。出力間隔や時間刻みの影響を含む |

形状からの格子作成は単一部品と複数ソリッドの STEP、単一閉曲面の STL に対応します。対照付き落下は条件ごとに復旧できます。既存入力の適用範囲は[点検手順](skills/opencourant-assistant/references/operations.md)に示します。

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

**可視化**　[時系列変換](skills/opencourant-assistant/references/visualization.md)後に VTK 9.7.3 で23組453フレームを読み直し、時刻、配列、要素数、変位・相当塑性ひずみ・ミーゼス応力の最大値、最終非活性数を照合しました。80要素の直列計算では最寄りの CSV 標本と比べて計測点の軸応力差は最大0.5 Pa、塑性ひずみ差は6 × 10⁻⁸以下でした。

穴あき板 STL は削除通知と最終画像での完全非活性化がともに488要素でした。穴あき板 STEP では510対507、立方体 STL では330対329で、差を `review` として検出しました。立方体 STEP の別条件（`--approach .0002 --failure-strain .005 --frames 12`）では46対42で、1要素が非活性化の途中、3要素が最終画像の後に削除されました。

**保存点と並列数変更**　[複数区間での実行](skills/opencourant-assistant/references/recovery.md)では、5例題とも4区間を結合した CSV 全列が連続計算と一致しました。弾性棒の2ランク計算で第4区間の1領域を破損させると第3区間までを再利用して完了しました。1→2、2→4、2→1ランクの直接再開はソルバーが拒否しました。2→4ランクの再分割では時刻0から計算し直し、元の有効な3区間132標本を照合しました。

### OpenCourant の再開・組立品・可視化・材料同定

**復旧と並列数**　Windows で弾性棒を2ランクのまま第3区間から各2スレッドに変更しました。Engine の並列数は区間順に2、2、4、4で、連続計算と176点一致しました。1ランクから2ランクへの変更では、別途計算済みの2ランクの第4区間に破損を検出し、第3区間まで再利用して176点を照合しました。[保存点の選択と実行方法](skills/opencourant-assistant/references/recovery.md)に比較条件を示します。

**組立品と落下**　[10 mm角の立方体2個を接合した STEP](skills/opencourant-assistant/references/mesh.md)から192要素を生成し、質量2.000 g、共有面12枚、共有節点17個を確認しました。部品は同じ材料で、界面の滑りや剥離はモデル化していません。4区間の復旧では連続計算と対照255点、破壊あり252点が一致し、削除要素は順に0個、38個でした。既定の正四角錐台でも対照6511点、破壊あり6504点が一致しました。

**ParaView**　Windows の ParaView 6.1.1 で正四角錐台の各24時刻を読み、時刻、要素番号、非活性要素、変位・塑性ひずみ・ミーゼス応力の最大値を照合しました。保存した表示状態を画面で開き、破壊ありの先頭、11番目、最後の画像を確認しました。区間末の出力を含む復旧結果は27時刻でした。2部品の復旧結果は8時刻で、最終の有効要素は154個でした。

**材料**　[公開引張試験による同定と照合](skills/opencourant-assistant/references/calibration.md)では6061-T6の1本目から弾塑性定数を求めました。2本目に対する計算の真応力の二乗平均平方根誤差は13.49 MPaで、比較区間の最大真応力の3.50%でした。局所の破壊開始は公表値から求められず、破壊開始の照合機能は仮定値で動作を確認しました。

**落下の分割依存性**　材料は[落下例題の仮定値](skills/opencourant-assistant/references/drop.md)です。力積と塑性仕事は各形状で共通の時刻に補間し、削除体積率は計算終了までに削除された要素の初期体積から求めました。表は細かい3条件での最大値と最小値の差を絶対値の最大で割った割合です。

| 形状・条件 | 共通時刻（計算開始から） | 力積の幅 | 塑性仕事の幅 | 削除体積率の幅 |
| --- | ---: | ---: | ---: | ---: |
| 正四角錐台、対照 | 146.3884 ms | 1.04% | 0.59% | 0% |
| 正四角錐台、破壊あり | 146.3884 ms | 21.54% | 5.98% | 0% |
| 接合2部品、対照 | 1.554382 ms | 0.35% | 3.80% | 0% |
| 接合2部品、破壊あり | 1.554382 ms | 13.32% | 5.70% | 36.13% |

正四角錐台は静止から10、20、40、80層で計算しました。最後の3条件は削除体積率がいずれも約1.755%でした。接合2部品は落下距離の残り0.5 mmから計算し、D1 = 0.025、目標寸法10、6、3.3 mmで192、768、2700要素を使いました。両形状とも破壊ありで比較用の5%を超え、収束は確認できません。製品への適用には材料の速度依存性、破壊開始、衝撃応答の実測と別途の照合が必要です。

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

[実行手順](GUIDE.md#16-calculix-assistant)・[一括実行の入力](examples/calculix.json)・[引張と再開のテスト](tests/test_calculix.py)・[応答のテスト](tests/test_calculix_response.py)

### 既存入力と異常終了の診断

[読み取り専用の点検](skills/calculix-assistant/scripts/inspect_inp.py)では、主ファイルから参照するメッシュを別ファイルに分けた接触例で、第2ステップの上面集合を `TOP` から `TOPP` に変えた入力と、Windows版2.22の実行ログを使用しました。点検結果は主入力33行目の未定義集合と境界条件の読込エラーを示し、最後の成功位置は第1ステップの第10増分、累積荷重パラメータ1.0でした。[テスト](tests/test_calculix_inspect.py)では、入力の無変更、参照先の行番号、範囲外や循環する読み込みの拒否、再試行後の正常終了、未完了や特異行列の診断を確認します。点検だけでモデルの成立や結果の正しさは保証できません。

### 2部品の接合と集合別の集計

[入力ファイル](examples/calculix-assembly.inp)と[照合テスト](tests/test_calculix_dat.py)を使いました。長さ100 mm、幅10 mm、厚さ10 mmの2本の角棒を並べ、接合面の節点を共有させました。各部品は長さ方向にC3D8を2要素、全体で18節点・4要素です。ヤング率は部品Aで200,000 MPa、部品Bで70,000 MPa、ポアソン比はいずれも0としました。全節点で横変位を拘束し、一端の軸変位を0、他端の軸変位を第1ステップで0.05 mm、第2ステップで0.10 mmに指定しました。

各棒のひずみは伸びを長さで割った値です。横応力が0になる条件なので、各棒のミーゼス応力は軸応力の絶対値と一致します。両棒の軸応力にそれぞれの断面積100 mm²を掛けて足すと、変位を与えた端の反力が求まります。Windows版2.22、WSLの2.20と2.22で計算し、以下の表示桁で理論値と一致しました。

| 伸び（mm） | 部品Aの最大ミーゼス応力（MPa） | 部品Bの最大ミーゼス応力（MPa） | 固定端の軸反力（N） | 変位を与えた端の軸反力（N） |
| ---: | ---: | ---: | ---: | ---: |
| 0.05 | 100 | 35 | −13,500 | 13,500 |
| 0.10 | 200 | 70 | −27,000 | 27,000 |

各部品16積分点、各端面6節点を集計しました。荷重指定がないので両端の RF を反力として扱えます。節点ごとの合計を `TOTALS=YES` の出力とFRDの節点力でも照合しました。既存モデルでは [*NODE PRINTのRFの定義](https://web.mit.edu/calculix_v2.7/CalculiX/ccx_2.7/doc/ccx/node226.html)に従い、外力を与えた節点や多点拘束のある場合に注意してください。

Windows版2.22のFRDをVTUに変換すると、伸び0.10 mmで接合面の節点軸応力は134.995 MPaでした。材料が異なる部品の値が共有節点で平均化されます。部品ごとの評価には `*EL PRINT` で出力した積分点の応力を使います。これは一様ひずみを与えた計算例です。実測値との比較や接合部の局所応力の検証は行っていません。

### 1要素と8要素の弾塑性引張

100 × 10 × 10 mmの棒、E = 200,000 MPa、ν = 0.3、初期降伏応力250 MPa、線形等方硬化係数10,000 MPa。微小変形で30,000 Nまで引っ張ってから除荷しました。最大応力300 MPa、最大変位0.65 mm、残留変位0.50 mm、除荷後の相当塑性ひずみ（PEEQ）0.005が理論値です。

| 環境 | 連続計算の残留変位 | 再開後の残留変位 | 再開後のPEEQ | 現行スキルの扱い |
| --- | ---: | ---: | ---: | --- |
| Windows、PrePoMax同梱 2.22 | 0.50 mm | 0.50 mm | 0.005 | 再開可 |
| WSL Ubuntu 24.04、公式ソース 2.22 | 0.50 mm | 0.50 mm | 0.005 | 再開可 |
| 同WSL、Debian版 2.20 | 0.50 mm | 0.20 mm | 0.002 | 内部状態欠落を検出して再開を拒否 |

再開前の検査を追加する前に、1要素と8要素で上表の差を再現しました。8要素は36節点・64積分点です。各収束増分で右端4節点の軸変位、全積分点の軸応力とPEEQを個別に比較します。許容誤差は理論値の絶対値の10⁻⁵倍と絶対許容値（変位10⁻¹⁰ mm、応力10⁻⁶ MPa、PEEQ 10⁻¹²）の大きい方です。初速や慣性は与えず、静解析の時間軸は荷重パラメータです。

### 2.20の保存データに塑性ひずみが残らない原因

負荷終了時は両版ともPEEQが0.005です。再開直後の最初の増分（全体の荷重パラメータ1.1、軸応力270 MPa）で、2.20の変位は連続時の0.635 mmから0.335 mmに、PEEQは0.005から0.002に変わりました。軸応力は一致していました。0.002はその応力まで新たに単調負荷したときの塑性ひずみ (270−250)/10,000 に相当します。

[公式2.20のソース](https://www.dhondt.de/ccx_2.20.src.tar.bz2)の `calinput.f:233` で接触方式の変数 `mortar` は −2 に初期化され、この非接触例の保存ファイルでも −2 でした。`restartwrite.f:456–462` と `restartread.f:442–448` は0または1のときだけ内部状態 `xstate` を処理します。このため13変数 × 8積分点 × 8バイトのレコードが1要素の保存データから欠落しました。[公式2.22](https://www.dhondt.de/ccx_2.22.src.tar.bz2)では1以外を処理する分岐があります。

**対照試験**　同一WSL、同一コンパイラ設定・ライブラリ・1要素入力で、2.20の保存・読込・読み飛ばし（`restartwrite.f`、`restartread.f`、`skip.f`）の `xstate` 分岐だけを `mortar.eq.0` から `mortar.ne.1` に替えました。元のビルドでは10,101バイト、変更したビルドでは10,941バイトでした。差の840バイトは内部状態832バイトと前後の4バイトずつのレコード長に一致します。再開後の残留変位は0.20 mmから0.50 mmに戻りました。変更版は切り分け専用です。利用時は公式2.22で負荷から再計算します。

[再開前検査](skills/calculix-assistant/scripts/restart_state.py)は、生成した非接触モデルの保存形式で、全積分点の有限性・PEEQ・塑性ひずみ成分を検査します。欠落や非対応形式は `--stop-after-load` 時に `review`、`restart_ready=false` とし、再開用の `checkpoint.json` を発行しません。旧版で作った保存データも再検査します。レコード長4バイト、リトルエンディアンの倍精度形式に限定しています。保存データの修復、異なる版・実行ファイル間の引き継ぎには対応しません。

### 2.22での弾塑性再開時のFRD出力

**再現条件**　WSL Ubuntu 24.04、[公式ソース2.22](https://www.dhondt.de/ccx_2.22.src.tar.bz2)、GNU Fortran 13.3.0、`-O0`、1スレッドを使用しました。[ビルド手順](benchmarks/README.md#calculix-220--222)と上記の8要素モデルで、材料方向の定義を含まない従来の負荷保存データを読み込みました。除荷時の `*EL PRINT` によるDAT出力を維持し、FRDは出力追加なし、変位のみ、応力のみ、変位と応力の4通りを比較しました。前の2通りは完走し、後の2通りは最初の増分で `SIGSEGV` になりました。要素ひずみ E、相当塑性ひずみ PEEQ の節点出力でも停止しました。

**停止箇所**　調査用ビルドで `nonlingeo.c:3646 → results.c:458 → resultsprint.f:275 → extrapolate.f:426–427` の順に呼び出されたことを確認しました。材料方向数が0の再開時には `ccx_2.22.c:391–395` で要素ごとの材料方向配列 `ielorien` を確保しません。節点応力に換算する直前に記録した局所座標のフラグ `iorienloc` と配列のアドレスはいずれも0でした。複合条件の左辺が偽でも、今回のビルドでは右辺の `ielorien(1,i)` を読み、未確保の配列を参照しました。[GNU Fortranの論理式の評価](https://gcc.gnu.org/onlinedocs/gcc-13.1.0/gfortran/Evaluation-of-logical-expressions.html)は最適化条件にも依存します。

**切り分け**　同一の保存データに対して、調査用の別ビルドで `extrapolate.f` の該当判定だけを分け、局所出力時に限って材料方向を参照すると、応力を全10増分で出力できました。元の `extrapolate.f` だけを `-O2` で再コンパイルした対照でも完走しました。Windows版2.22では元の停止を再現していません。すべてのLinuxバイナリで発生するとは限りません。

**入力側の対処**　使用するソルバーは変更せず、[引張例の生成処理](skills/calculix-assistant/scripts/tension.py)で新規の弾塑性負荷保存時に全体座標と一致する `*ORIENTATION,NAME=GLOBALXYZ` を定義し、`*SOLID SECTION` で指定します。材料は等方性です。DATの応力成分は `*EL PRINT,GLOBAL=YES` で全体座標に統一しています。

**確認結果**　[弾塑性引張の再開手順](GUIDE.md#16-calculix-assistant)で `--elements` を1と8に設定し、各条件で出力先を変えて計算しました。Windows版とWSLの2.22で、負荷10増分と再開後の除荷10増分の全節点（8節点・36節点）の応力6成分を、同じ環境の連続計算と照合しました。FRDの出力桁で成分ごとの差は0 MPa、節点軸応力と理論値の最大差は0.012 MPaでした。[8要素の回帰テスト](tests/test_calculix.py)での許容差はそれぞれ10⁻⁶ MPa、0.02 MPaです。

従来の保存データは、旧形式の生成入力と照合した上で、除荷のFRDを変位のみに限定します。Windows・WSLの2.22で既存データから再開し、DATの残留変位0.50 mmとPEEQ 0.005を確認しました。既存の任意の組立入力に一律に材料軸を追加する処理はありません。2.20の内部状態欠落に対する検査も引き続き行います。

### 接触と過渡応答

Windows版2.22、WSLの2.20と2.22で以下の標準例を実行し、表示桁で同じ結果を得ました。

| 試験 | 照合項目 | 理論値・許容値 | 計算結果 |
| --- | --- | ---: | ---: |
| 摩擦なし接触 | 最大反力 | 25,454.545 N | 25,454.544 N |
| 同上 | 最大食い込み | 0.002545455 mm | 0.002545460 mm |
| 同上 | 除荷後の隙間 | 0.022 mm | 0.022 mm |
| 縦振動 | 先端の変位振幅 | 0.01273240 mm | 0.01272728 mm（標本最大値） |
| 同上 | 振幅で正規化した最大変位誤差 | 1%以下 | 0.0707% |
| 同上 | 振幅で正規化した最大速度誤差 | 1%以下 | 0.0541% |

**接触**　10 mm角の2立方体に線形ペナルティ面接触を設定しました。各1要素、ν = 0、横変位拘束、E = 200,000 MPa。間隔0.022 mmの半分まで接近する初期化ステップを設け、合計0.05 mm押し込んで戻します。初期化中に接触させると最大反力だけが合っていても途中の反力が外れたため、全増分の照合を行います。剛性K = 100,000 MPa/mm、断面積A、高さh、隙間g、押込量dで反力は A max(0,d−g)/(2h/E+1/K)。全30増分のうち13増分で接触し、上下反力の和の最大絶対値は2×10⁻¹² N未満でした。反力・釣り合いには最大理論反力の10⁻⁵倍、移動量・4組の対向節点の隙間には最大押込量の10⁻⁵倍を使用します。

**過渡応答**　長さ100 mm、幅10 mm、ν = 0、E = 200,000 MPa、密度8×10⁻⁹ t/mm³の固定自由棒に、先端で1,000 mm/sとなる1次モードの正弦分布初速を与えます。波速5×10⁶ mm/s、理論周期80 µs。16要素・時間刻み1 µsで、陰解法による先端4節点の変位と速度を理論正弦波・余弦波と全80時刻で比較しました。Windowsで要素数だけを4にした場合は最大変位誤差3.69%、時間分割だけを20にした場合は4.84%で、両方とも `review` になりました。標準例の合格は格子・時間刻みの独立性や実験との一致を保証しません。

**ステップ境界からの再開**　摩擦なし接触は最大押込みまでの20増分を保存し、除荷10増分を再開しました。過渡は40 µsで保存し、残り40 µsを計算しました。Windows版2.22、WSLの2.20・2.22で、各版の連続計算と再開計算の履歴CSVを全30増分・80増分で比較しました。時刻と数値列は相対許容値2×10⁻⁶または絶対許容値10⁻⁸以内、接触の開閉判定は一致しました。過渡では半周期の境界で増分番号が振り直されます。前半の材料条件、rout、dat、sta をそれぞれ変更すると、再開前に拒否されました。この試験で接触・過渡の保存データに対して行う検査は、前半結果とファイルの同一性の確認です。内部変数の直接検査は弾塑性引張に限定しています。

### 摩擦・大変形・固有振動・座屈

[標準入力](GUIDE.md#16-calculix-assistant)をWindows版2.22とWSLの2.20・2.22で実行し、各例の許容値を満たしました。次の値はWindows版2.22の出力です。

| 試験 | 比較対象 | 理論値 | 計算結果 |
| --- | --- | ---: | ---: |
| 摩擦接触 | 滑り時の接線力 / 法線力 | 0.2 | 0.1999979 |
| 有限伸長 | 20%伸長時の端面反力 | 5,280,000 N | 5,280,000 N |
| 縦振動 | 1〜3次の固有振動数（Hz） | 12,500 / 37,500 / 62,500 | 12,505.02 / 37,635.68 / 63,129.24 |
| 片持ち柱 | 弱軸・強軸の座屈荷重（N） | 1,973.921 / 2,842.446 | 1,975.020 / 2,843.717 |

摩擦例は上側全節点に横移動0.01 mmを与え、上下の釣り合いと滑り限界を確認しました。有限伸長は8要素、ν=0、幾何学的非線形を有効にした検証用弾性モデルです。固有振動と座屈は16要素で理論値からの最大相対誤差がそれぞれ1.007%、0.056%でした。縦振動を8要素にすると2%の判定基準を超え `review` になります。線形座屈荷重は初期不整や座屈後の挙動を含みません。

### FRDとPyVista

Windows、Python 3.12、PyVista 0.49.3、VTK 9.7.3で、接触30、過渡80、摩擦30、有限伸長10、固有振動3、座屈3（基準状態を含む）の計156フレームをVTUに変換し、各例の最終フレームを読み戻しました。有限伸長の出力は36節点・8要素、節点2の軸変位20 mm、節点応力から計算した相当応力は約52,798 MPaでした。[変換テスト](tests/test_calculix_frd.py)は節点の順序変更、連番でないID、負数の固定幅データ、破損・未対応形式を含みます。

[再現方法とLinuxのビルド条件](benchmarks/README.md#calculix-220--222)も参照してください。

同じWindows環境で [C3D6、C3D10、C3D15、C3D20、C3D20Rの混在例](tests/test_calculix_frd.py)も計算しました。5要素・71節点に軸ひずみ0.001を与え、ヤング率200,000 MPa、ポアソン比0の条件で変位とミーゼス応力を照合しました。二次要素の39辺で中間節点が両端の中点にあり、変位の絶対誤差は10⁻⁸ mm未満、節点相当応力と理論値200 MPaの相対誤差は0.1%未満でした。FRDで同じ要素種別を使うC3D20とC3D20Rの積分方式はINPで確認してください。

## Technical references

- [CalculiX 2.22 manual](https://www.dhondt.de/ccx_2.22.pdf) · *PLASTIC, *RESTART, *STEP
- CalculiX keyword references · [*FRICTION](https://web.mit.edu/calculix_v2.7/CalculiX/ccx_2.7/doc/ccx/node207.html), [*BUCKLE](https://web.mit.edu/calculix_v2.7/CalculiX/ccx_2.7/doc/ccx/node167.html), [*RESTART](https://web.mit.edu/calculix_v2.7/CalculiX/ccx_2.7/doc/ccx/node235.html)

- [NASA spatial grid convergence](https://www.grc.nasa.gov/www/wind/valid/tutorial/spatconv.html)
- [OpenFOAM snappyHexMesh](https://doc.openfoam.com/2606/tools/pre-processing/mesh/generation/snappyhexmesh/)
- [Elmer Models Manual](https://rsync.nic.funet.fi/pub/files/index/Science/physics/elmer/doc/ElmerModelsManual.pdf)
- [SU2 documentation](https://su2code.github.io/)
