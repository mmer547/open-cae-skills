# CAE Execution Manager · 第21弾

[N11–N20 計算復旧・資源監視・並列数変更・周期統計・境界層・非定常解析](OPERATIONS.md)

[スキル](skills/cae-execution-manager/SKILL.md) は実行を担当し、第20弾は結果の点検を担当します。リポジトリ全体を取得してルートから実行します。サンプルは小規模な機能試験です。

## 実行環境

Linux x86-64、Python 3.12、Bash、curl、dpkg-deb、micromamba、MPI、BLAS/LAPACK、対象バイナリの共有ライブラリが前提です。一般ユーザーで新規ディレクトリを使います。OS依存ライブラリとPython環境は別途準備します。配布元が版を削除した場合は [指定のハッシュ](benchmarks/packages.sha256) と一致するファイルをキャッシュに置きます。

```bash
python -m venv .venv
source .venv/bin/activate
python -m pip install -r benchmarks/requirements.txt
mkdir -p runs
m=skills/cae-execution-manager/scripts
python "$m/setup.py" runs/env --cache runs/cache
python "$m/setup.py" runs/env --cache runs/cache --install
python "$m/run.py" examples/batch.json runs/cavity
```

setup は既定で配布物一覧を表示します。--install で取得・SHA-256検査・展開を行い、環境設定を生成します。--profile で 1912、2412、ccx、elmer、su2 を個別指定できます。確認済みの導入経路はキャッシュからの展開です。run は既定でソルバー選択のみ表示し、--execute で計算します。入力や環境設定には実行可能な指示を含められるため、信頼できるものだけを使用してください。

## OpenCourant

Linux の実行管理機能から [OpenCourant の7ジョブ](examples/opencourant-batch.json)を扱えます。単独利用は [Windows と Linux の運用手順](skills/opencourant-assistant/references/operations.md)を参照してください。

```bash
m=skills/cae-execution-manager/scripts
python "$m/run.py" examples/opencourant-batch.json runs/rods
export OPENCOURANT_PATH=/path/to/OpenCourant
python "$m/supervise.py" examples/opencourant-batch.json runs/rods --execute --seconds 300
python "$m/run.py" examples/opencourant-batch.json runs/rods --execute --resume
python skills/opencourant-assistant/scripts/grid.py runs/rods/coarse runs/rods/medium runs/rods/fine --report runs/rods/grid.md
```

- 最初の `run.py` は計画表示のみです。`analysis` は `opencourant`、`model` は例題名です。`parameters` には `yield_stress` などの数値を SI 単位で指定します。`ranks` と `tolerance` はジョブ直下に置きます。ランク数と物性の範囲は単独実行と同じです。
- 配布物は別途展開し、`OPENCOURANT_PATH` に指定します。このプロファイルは `--prefix` の設定スクリプトを使用しません。MPI には OpenMPI、監視には psutil が必要です。監視しない場合は `supervise.py` の行を `python "$m/run.py" examples/opencourant-batch.json runs/rods --execute` に置き換えます。
- `runs/rods.resources` に時間、メモリ、ディスク空き容量と観測できた出力末尾、`runs/rods/events.jsonl` に処理段階を記録します。詳細な判定は `state.json` の `attempt` が示すディレクトリの `case/result.json`、`summary.md`、`summary.html` を確認します。例題の許容値超過は `review` として報告し、バッチの終了コードは1になります。
- `"halfway": true` の接触ジョブは前半を `half/` に保存してから後半を実行します。前半保存後の中断時に同じジョブ定義で `--execute --resume` を使うと、前半の記録、全領域、時刻歴、実行プログラムを照合し、新規の試行で後半を計算します。中間保存がない未完了ジョブは最初から再実行します。完了済みの結果とレポートはハッシュを照合して再利用します。変更が見つかった場合は元データを調べ、新しい実行先で計算し直してください。

## 計算と監視

```bash
(
  source runs/env/1912.sh
  python "$m/run.py" examples/batch.json runs/cavity --execute
  python "$m/run.py" examples/extend.json runs/cavity --execute --resume
)
(
  source runs/env/2412.sh
  python "$m/run.py" examples/external.json runs/external --execute
)
python benchmarks/airfoil.py runs/airfoil.su2
python "$m/run.py" examples/multi.json runs/multi --prefix runs/env --execute
```

別端末で `tail -f runs/cavity/events.jsonl` を使うと段階、時刻、初期残差、出力された最大Co、再試行を確認できます。ジョブは記載順に実行し、エラー時に停止します。判定が review の場合は次に進み、終了コード1を返します。例外時は failure.json とログを確認します。実行済みの一覧は batch.json、各ジョブの state.json の attempt が指す場所に metrics.json、summary.md、summary.html を保存します。OpenFOAMの速度図は指定した slice_z または中央高さに最も近いセル中心のXY投影です。

| 入力例 | 選択と範囲 |
| --- | --- |
| [batch](examples/batch.json) | length [m]、speed [m/s]、nu [m²/s]、cells は一辺の分割数、end [s]。非圧縮層流キャビティを icoFoam で解く。 |
| [external](examples/external.json) | 閉じた外向きSTL [m]、流れは +X、揚力 +Z、側面slip、物体noSlip。定常層流 simpleFoam、area [m²]、spacing・target [m]、end は反復数。blockMesh、snappyHexMesh、checkMesh の順で実行。cap は背景格子と生成後のセル数に適用し、生成中のメモリ消費は保証しない。 |
| 既存ケース | `{"jobs":[{"name":"demo","case":"relative/path"}]}`。パスはJSON基準。単一領域の 0、constant、system をコピーし controlDict の application から icoFoam、simpleFoam、pimpleFoam を選択。既存の時刻フォルダはコピーしない。基本辞書、非圧縮、非圧縮保存形式の U と p が必要。 |
| [multi](examples/multi.json) | analysis が tension なら CalculiX 一軸引張 [mm,N,MPa]、heat なら Elmer 定常熱伝導 [m,K,W/(m K)]、airfoil なら SU2 の指定格子・設定による単一変数の離散随伴と差分検査。--prefix はこの3種の環境を子プロセスで切り替える。監視は段階とログ、再開はジョブ単位。 |
| [plasticity](examples/plasticity.json) | CalculiXの弾塑性負荷・除荷を2ステップ連続で実行。tension の引数に yield_stress と hardening [MPa] を追加。硬化係数は応力と塑性ひずみの関係の傾き。 |
| [calculix](examples/calculix.json) | 引張の elements は軸方向の分割数。ccx_contact は2ブロックの摩擦なし接触、ccx_transient は固定自由棒の縦振動。単位はmm、N、MPa、t、s。 |

```bash
python skills/cae-execution-manager/scripts/run.py examples/plasticity.json runs/cycle --prefix runs/env --execute
python skills/cae-execution-manager/scripts/run.py examples/calculix.json runs/structural --prefix runs/env --execute
```

各例の `case/history.csv` に各増分の数値と理論値が残ります。数値不一致は `review` として報告します。完了ジョブは再利用でき、求解中に中断したジョブはその開始時点からやり直します。弾塑性引張の負荷後の保存ファイルを使った除荷の検証は[単独スキルの手順](GUIDE.md#16-calculix-assistant)を使います。

### OpenFOAMの再開と異常処理

- ranks が2以上ならX方向に分割し、mpirun と reconstructPar を実行。1912で2並列を検証。付属の2412環境は直列用。checkpoint は書出し間隔で、最終ステップが必ず書き出されるように指定します。
- --resume は同じ出力先と入力を指定します。完了済みジョブは入力ハッシュ、版の環境変数、並列数と、最終保存時刻の全ランクの全ファイルを照合します。[延長例](examples/extend.json) の extend は新しい終了時刻または反復数です。後処理失敗時は保存済みの solved 状態から報告を再生成できます。
- 計算中の中断や発散後の再試行では、終了時刻より前の検証済みチェックポイントを選びます。必須ファイルと退避先は[復旧手順](OPERATIONS.md)を参照してください。ファイルの検査だけでは物理量の整合性は保証できません。
- [再試行例](examples/retry.json) では max_co を0.25に設定。非有限残差、浮動小数点例外の表示、初期残差の上限 residual_ceiling（既定1e6）や指定Coの超過を検出すると停止します。retries は既定0、最大4。非定常は deltaT、定常は対応する小数表記の p、U 緩和係数を半減します。境界条件や物性は変更しません。
- limits は各変数の直近 window 回の初期残差と global continuity error の絶対値を検査します。外部流れでは Cd の変動幅も指定できます。窓は線形求解の記録数で、物理時間とは異なります。未指定なら not_assessed。complete は実行完了を示し、工学的妥当性は別途検証します。

## 再現試験と検証範囲

```bash
bash benchmarks/execution.sh runs/env runs/integration
bash benchmarks/regression.sh runs/env runs/regression
(source runs/env/su2.sh && python benchmarks/sensitivity.py runs/sweep --execute)
python benchmarks/batch_comparison.py
```

- 1912 の Re=10 キャビティは直列、MPI 2並列で 0.1 s から 0.2 s へ延長。別のCo制限試験で時間刻みを 0.002 s から 0.001 s へ変更して完了。改変した保存圧力の再利用を拒否しました。
- 2412 の四面体は 10,482 セル。60反復では要確認、120反復で例示基準内。Cd=5.816578、Cl=0.5363538 は粗い格子での計算例です。実測値や格子独立解ではありません。
- [複数解析の例](examples/multi.json) で変位 0.00952381 mm、中央温度 325 K、SU2 の感度相対差約0.131%を確認。pimpleFoam、定常緩和による復旧、任意の既存ケース、実際の障害による強制終了は未検証です。

## N01–N10 の実装

表のスクリプトはリポジトリ直下から python skills/ を先頭に付けて実行します。N01・N03の実行例は上記にあります。追加ライブラリは [一覧](benchmarks/requirements.txt) と [検証ガイド](benchmarks/README.md) を参照してください。

| ID | 機能と確認方法 |
| --- | --- |
| N01 | sensitivity.py で格子2種、変形位置2点、差分幅2種。負の抗力4件と勾配不一致2件を隔離し、2件を採用。位置別PNGと summary.json を保存。 |
| N02 | open-cae-orchestrator の --resume で排他、破損した履歴末尾の退避、キャッシュの再計算。途中行の破損は停止。 |
| N03 | regression.sh で5構成の版と数値を確認。deltas.json に基準値・差分・許容差を記録。週次実行用の設定は月曜06:17 JST。ホスト上での実行は未確認。 |
| N04 | mesh-quality-inspector/scripts/partitions.py spec.json map.png --z 0 --alpha .4。配列の各要素は `{"region":"fluid","set":"badFaces","pieces":["part.vtp"]}`。ASCII faceSet / cellSet と原番号 faceID / cellID を持つ VTP / VTU が必要。z は境界箱で選別する投影。 |
| N05 | stl-geometry-repair/scripts/protect.py open.stl loops.json repaired.stl --tolerance .001。XYZ頂点列の配列を使用。輪郭頂点の双方向距離、面積差1%以内、法線内積絶対値0.999以上で照合し、小穴補修後も再検査。 |
| N06 | cfd-convergence-analyzer/scripts/period.py examples/periods.csv。等間隔補間後のスペクトルと自己相関の最初の非正値までを使用。欠測や標本不足の警告時は参考値。 |
| N07 | cfd-boundary-designer/scripts/patch_budget.py examples/patches.csv --target 1 --growth 1.2 --thickness .002 --base 500 --cap 1000 --actual 900。再生成後の面ごとの測定CSVと実セル数を入力。推奨厚さは面積重み付き平均、セル予算は概算。 |
| N08 | cae-optimization/scripts/batch.py observed.csv pool.csv --axes x --minimize f --limit g 0 --size 2。既知制約を満たす点でガウス過程の下側信頼限界を比較。合成問題で同一予算10点、5シード中3件でランダム探索よりIGDが小さい。 |
| N09 | freecad-parametric-designer/scripts/assembly.py examples/assembly.json parts.step --tol 1e-6。任意の一意な英数字名 name をSTEPのソリッド名に保持。重複体積が max(1e-7, tol³) mm³ を超えると干渉、それ以外は距離 [mm] と tol で接触と隙間を分類。 |
| N10 | cae-report-generator/scripts/run.py summary.md metrics.json --figure flow.png --bundle。相対画像付きMarkdownと画像内蔵HTMLを同時生成。 |
