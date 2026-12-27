---
name: opencourant-assistant
description: OpenCourant（OpenRadioss 系）の STEP 組立品・STL の六面体メッシュ作成、入力点検、弾性波・接触・落下衝撃・塑性変形・延性破壊の解析、引張試験からの材料同定、分割依存性評価、MPI・スレッド並列、保存点からの復旧、異常診断、ParaView 表示に使う。 Mesh solids, calibrate plasticity, verify impacts, recover runs and inspect VTK fields.
license: MIT
---

# OpenCourant Assistant

Python 3.9+ を使う。形状からのメッシュ生成には Gmsh の Python パッケージ、ParaView での読込検証と描画には付属の pvpython が必要。以下はこのスキルのディレクトリからの例。ユーザーの作業ディレクトリから呼ぶ場合はスクリプトへの絶対パスを使う。結果は依頼言語で説明する。

## 解析の選択

- 接触・塑性・破壊を同時に扱う落下試験には [対照計算の手順](references/drop.md) を読む。`python scripts/drop_test.py pair` で破壊則の有無だけを変えた2組の入力を生成する。材料は例示用。削除要素の数と位置、計算時間、分割依存性を示す。
- STEP または STL を使う場合は [体積メッシュの生成と品質検査](references/mesh.md) に従う。複数部品の STEP は接合面の共有と独立部品の区別、単位、体積誤差、最小品質を確認する。接合部には相対運動がない。
- 試験データがある場合は [材料の同定と独立試験による照合](references/calibration.md) を読む。引張の公称破断伸びを局所破壊ひずみに転用しない。分割を変えた落下比較は [drop_study.py](references/drop.md) で確認する。
- 変形・応力・塑性ひずみ・要素の状態を調べる場合は [ParaView 用の時系列出力](references/visualization.md) を読む。最終保存時刻と Engine 終了時刻、削除通知と完全非活性化を区別する。
- 複数区間の保存、破損からの復旧、並列数変更には [保存点の選択と再計算](references/recovery.md) を読む。下記5例題、対照付き落下の各デッキ、事前点検に対応した既存入力が対象。MPI ランク数を保ったスレッド変更、変更先のランク数で計算済みの区間の再利用、時刻0からの再分割を区別する。

現象別に検証する場合は `run.py` で以下の例題を選ぶ。

| 目的 | `--case` | 主な照合対象 |
| --- | --- | --- |
| 固定端からの縦波 | `bar`（既定） | 到達、変位、エネルギー |
| 初速を与えた棒と剛体平面の接触 | `contact` | 初接触、力積、反発 |
| 静止状態からの重力落下 | `drop` | 落下時間、衝突直前の速度・運動エネルギー、運動量収支 |
| 単軸引張と線形等方硬化 | `plastic` | 真応力、相当塑性ひずみ、仕事収支 |
| 引張による延性破壊 | `failure` | 損傷開始、要素削除、対照試験片の応答 |

接触・落下・塑性・破壊の条件、MPI の実行と比較には [各モデルの設定と判定方法](references/benchmarks.md) を読む。棒の3例で直列と MPI の結果が揃っていれば `python scripts/compare_mpi.py serial parallel` で時刻歴を照合できる。各モードは独立した小規模試験。製品の破壊予測やき裂進展の評価には使わない。

## 既存の解析を調べる

入力の事前点検、計算途中の監視、再開、分割数の比較には [運用手順](references/operations.md) を読む。既存入力は `python scripts/case.py path/model_0000.rad` で対応する Engine デッキと照合する。既存入力の実行結果と例題の理論照合を区別する。

平文の .out を段階ごとに読み取る。ユーザーの入力デッキやログを変更せず、調査だけの場合はソルバーを起動しない。

```sh
python scripts/inspect_out.py starter model_0000.out
python scripts/inspect_out.py engine model_0001.out
```

- Starter は正常終了とエラー・警告の集計、Engine は正常終了とサイクル表、総サイクル数を確認する。終了コード 1 の `review` は `issues` と該当行を調べる。エラーが出たら最初の原因を確認する。
- Engine の時刻・刻みはモデルの時間単位。単位を入力から確認する。`max_abs_energy_error_percent` は印字された ERROR 列の絶対値の最大値。出力間隔が粗い場合は途中の変動を見落としうる。目標時刻との自動照合は最終時刻と印字間隔 1 が読める場合だけ行う。
- `deleted_solids` はソリッド要素の削除通知数。`first_deleted_solid` と `deletion_line` で最初の対象を確認する。意図した破壊かは材料と破壊則から判断する。
- `completed` はログ上の終了を示す。物理的な妥当性には、例えば接触、アワーグラス、質量増加や外力仕事の別途確認が必要。複数ランの連結ログや異なる表形式には未対応。

## 弾性棒の例題を作る

```sh
python scripts/run.py bar-input --length 1 --side .01 --young 2e11 --density 8000 --speed 1 --cells 100
```

新規ディレクトリに `bar_0000.rad`（Starter）、`bar_0001.rad`（Engine）と `result.json` を作る。`generated` では理論値だけを報告する。例題の条件は SI 単位で長さと正方形断面の一辺が m、ヤング率が Pa、密度が kg/m³、初速の大きさが m/s。上の値は既定値。

固定端 x=0 に向かって負の初速度を与える。断面に六面体1個、ポアソン比0、横変位を拘束した線形弾性体。軸方向分割数 N は20～2000、要素の長さと幅の比は0.1～10、初速 v と波速 c の比は0.001以下に限定する。これは小ひずみの動作確認用。一般の衝突、塑性、接触や破壊の予測には適用しない。

## 実計算と比較

実計算の依頼がある場合だけ、[公式配布物](https://opencourant.org/downloads/)の信頼できる展開先を `--root` または `OPENCOURANT_PATH` で指定する。直下に `exec` と `hm_cfg_files` が必要。計画のみなら `python scripts/run.py --plan --case drop` で入力条件と理論値を表示できる。

```sh
python scripts/run.py bar-run --execute --root "/path/to/OpenCourant" --tolerance 0.02
```

新規に生成した例題を倍精度、既定1領域、各1スレッドで Starter → Engine → th_to_csv の順に処理する。各段階の上限は120秒。`failed` なら `stage`、各段階の .log と .out を確認する。失敗した段階以降の結果を推定しない。各ケースのファイル名は `bar` の部分をケース名に置き換える。

### bar の比較

- 波速 c = √(E/ρ)、到達時刻 T = L/c。自由端の速度 VX が最初に負から正に変わる時刻を線形補間し、T と比較する。T/2 での変位 DX は −vT/2 と比較する。
- 初期運動エネルギーは ρAL(1−1/(2N))v²/2。固定端の半要素分の集中質量は動かない。エネルギー変動は全出力時刻での |(内部＋運動エネルギー)/初期運動エネルギー−1| の最大値。
- `barT01.csv` の計測値と理論値を区別し、`relative_errors` は比率として読む。4項目が指定許容値以内なら `within_limits`、超えた場合は `review` と `exceeded` を報告する。既定の2%はこの例題用。分割数を変えるときは他の入力を揃え、別の出力先で比較する。

終了コードは 0 が生成または確認成功、1 が要確認または実行失敗、2 が引数・環境・入力ファイルのエラー。
