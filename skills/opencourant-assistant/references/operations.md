# OpenCourant の運用手順

コマンドはスキル直下から実行する。実計算には信頼できる入力と配布物を使い、展開先を `OPENCOURANT_PATH` または `--root` で指定する。既存データは上書きせず、新しい出力先を使う。

## 既存の入力を調べる

```sh
python scripts/case.py inputs/model_0000.rad --ranks 2
python scripts/case.py inputs/model_0000.rad --ranks 2 --out solved --execute
```

1行目は読み取り専用。隣の `model_0001.rad` と照合する。2行目は実行を依頼された場合の例。入力フォルダーの外に2ファイルを複製し、Starter、Engine、時刻歴変換まで実行する。出力先の `result.json` を読む。

[時系列出力](visualization.md)で生成する一式の `/ANIM` カードも点検できる。VTK 変換まで行うときは `visualize.py` または [対照付きの落下試験](drop.md) を使う。5例題や点検済みの既存入力を複数区間に分ける場合は [保存点の検査と復旧](recovery.md) を参照する。

- 対応範囲は例題と同形式の固定幅 ASCII、`/BEGIN` 2023 0、入出力とも kg・m・s、8節点 `/BRICK`、`/MAT/ELAST` または `/MAT/LAW2`、単独の `/RUN/name/1`、`/PRINT/1`、`/TFILE`。外部参照や未対応カードは中止する。未対応と入力ミスを分け、行番号と該当カードを示す。元のカードを削除して検査を通さない。
- `planned` では節点・要素数、材料・部品の参照、節点群、拘束・荷重、計算時間を確認する。各六面体の8隅で3辺の単位ベクトルの行列式を調べ、0以下の要素を拒否する。最小値と要素番号も返す。要素内部の全点、荷重の物理的妥当性やすべてのカードの文法は保証しない。
- `completed` は実行と出力点検まで。要素削除があれば `review` とする。削除対象、材料値、計測点、単位、エネルギー収支を個別に確認する。既存デッキに例題の許容差は適用しない。

## 計算中と終了後のログ

```sh
python scripts/inspect_out.py engine model_0001.out --live
python scripts/inspect_out.py engine model_0001.out --csv cycles.csv --max-error-percent 5 --min-step 1e-9 --max-added-mass 0
```

`--live` は実行中のログを一度読む。サイクル表があり、終了記録がまだないときは `partial`。この表示だけで実際にプロセスが生きているとは判断できない。終了後は必ず `--live` を外して読み直す。CSV の `line` は元の行番号で、印字された有効行を出力する。欠損があれば判定と元ログを優先する。

閾値は指定されたものだけを使う。上記の値は操作例。時間刻みと追加質量はモデル単位、エネルギー誤差は % 表示で、誤差と追加質量は絶対値を使う。超過時は `first_violations` で最初の時刻・サイクル・行番号を確認する。

| 手掛かり | 次に確かめること |
| --- | --- |
| Starter のエラーや警告 | 最初の指摘行の前後、対象 ID、単位と拘束の重複 |
| 時間刻みの急減や負体積 | `min_step_line` 周辺の支配要素、変形、接触開始との前後関係 |
| エネルギー誤差 | `max_error_line` の時刻、外力仕事の大きさ、削除・接触との関係。初期の仕事が小さければ全時刻の収支も併記する |
| 追加質量の増大 | 質量スケーリングの有無、全質量に対する割合、慣性への影響 |
| 正常終了がない | 終了コード、`engine.log`、ディスク・メモリ不足、最終出力時刻 |

## 5例題を前半と後半に分けて実行する

```sh
python scripts/run.py half --case contact --ranks 2 --checkpoint --execute
python scripts/resume.py half
python scripts/resume.py half continued --execute
```

- 1行目で予定終了時刻の半分まで進める。離散時間のため実際の再開位置は直後のサイクル境界になる。`checkpointed` は中間保存の成功を表す。生成だけの入力、書きかけの計算、任意の .rst からは再開できない。
- 2行目は起動せず、デッキ、前半の出力・時刻歴、全ランクの Engine 保存ファイルを確認する。実行時または配布先の指定時にはプログラムと MPI 起動ファイルの SHA-256 も照合する。記録自体が信頼できる保存元を使い、破損時は元の計算から作り直す。
- 3行目で同じモデル、条件、ランク数を引き継ぐ。保存元を残して別のディレクトリにコピーし、`_0002.rad` から後半を開始する。両区間の時刻、列、欠損・重複を確認して `history.csv` に結合し、全期間で理論照合する。再開後の `engine` は後半、`segments` は両方、`total_cycles` は合計を示す。後半だけ失敗した場合は原因を確認し、同じ前半から新しい出力先に再試行できる。

## 分割数の影響を調べる

```sh
python scripts/run.py coarse --cells 50 --execute
python scripts/run.py medium --cells 100 --execute
python scripts/run.py fine --cells 200 --execute
python scripts/grid.py coarse medium fine --report grid.md
```

比較だけなら最後の1行を使う。粗い順に等比で分割数を増やし、他の入力条件とランク数を揃える。対象は連続実行で `within_limits` の棒の3結果。実行管理機能で完了したジョブディレクトリも指定できる。入力と時刻歴から再計算した観測値を照合する。

弾性波は到達時間、接触は壁の力積、落下は衝突直前速度を比較する。分割比 r、粗・中・細の値 C、M、F について p = log((C−M)/(M−F))/log(r)、外挿補正 d = (F−M)/(rᵖ−1)、細分割の GCI は 125|d/F| %。停滞、振動、非正の次数では推定を保留し `review` とする。安定時間刻みや計測間隔も変わるので、空間と時間を合わせた感度として報告する。
