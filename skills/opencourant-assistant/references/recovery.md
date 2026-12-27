# 複数の保存時刻からの復旧と並列数の変更

`recovery.py` は `run.py` の5例題が対象です。棒の弾性波、接触、落下は単一ホストで MPI を使えます。塑性と破壊は直列です。任意の入力デッキや単独の保存ファイルには対応しません。`run.py --checkpoint` で半分まで計算済みの場合は [resume.py](operations.md) を使います。

## 保存と再開

スキル直下で実行します。実計算を依頼された場合は `OPENCOURANT_PATH` に配布物の展開先を設定するか、`--execute` と一緒に `--root` を指定します。次の例は弾性棒を2ランクで計算し、4区間のうち第3区間でいったん止めます。

```sh
python scripts/run.py input --case bar --ranks 2
python scripts/recovery.py input saved --segments 4 --until 3 --execute
python scripts/recovery.py saved
python scripts/recovery.py saved restored --execute
```

1. 入力は `run.py` の通常の生成先、または全期間を連続計算した例題のディレクトリです。最初の分割実行は時刻0から始まります。新しい出力先を保存元の外に指定します。
2. `--segments` は計算時間の等分数（2～8、既定4）、`--until` は今回計算する最後の区間番号（既定は最終区間）です。実際の保存は各目標時刻に達した計算サイクルの境界で行います。`checkpointed` は中間保存までの成功を示します。
3. 出力先と `--execute` を省いた3行目では保存状態と復旧計画を表示します。時刻0から連続して有効な区間数が `valid_segments`、次の実行で再利用する区間数が `reused_segments` です。`invalid` があれば最初の不整合の区間と理由を確認します。
4. 4行目は有効な区間を新しい出力先に複製し、残りを順に計算します。例えば第3区間の第2ランクの保存ファイルが壊れていれば、第2区間の終了時刻から第3、第4区間を計算し直します。第3区間より後に保存ファイルが残っていても再利用しません。

信頼できる保存元を指定してください。元のデッキと入力条件を照合し、`plan.json`、各 `step-XX/checkpoint.json` の順に SHA-256 のつながりと、対象のデッキ、出力一覧、CSV、各領域の Engine 保存ファイルを確認します。各区間の `.out` の時刻とランク数、CSV の列と時刻の連続性も調べます。同じ分割の再開では実行時にプログラムと MPI 起動ファイルのハッシュも照合します。中断時に最上位の `result.json` がなくても、保存記録が完成している区間まで復旧できます。

## 並列数の変更

並列数を変えるときは計算を始める前に計画を確認します。次の例では新しい領域分割で時刻0から全期間を計算し直します。元の保存ファイルは新しい領域分割に流用しません。

```sh
python scripts/recovery.py saved --ranks 4
python scripts/recovery.py saved recomputed --ranks 4 --execute
```

| `mode` | 処理 |
| --- | --- |
| `start` | 元の入力から区間ごとの計算を開始 |
| `resume` | 同じランク数で有効な保存時刻から続行 |
| `reassemble` | 必要な全区間を検査・複製し、時刻歴を再結合 |
| `recompute_from_zero` | 有効な先頭区間がないため、元の入力から再計算 |
| `repartition_from_zero` | 並列数を変えて Starter から再実行 |

`repartition_from_zero` では元の分割計算と重なる有効区間の CSV 全列を比較します。相対許容差は 10⁻⁵、絶対許容差は 10⁻¹² で、補間しません。`compared_samples` が0の場合は比較実績がありません。元の分割計算の記録に不整合があれば、その区間以降は比較対象外です。

## 結果の確認

`history.csv` に全区間の時刻歴、`result.json` に判定を出力します。`segments` は各区間の Engine の記録、`engine` は最終実行区間、`total_cycles` は再利用分を含む合計です。全期間が揃ったときに [例題ごとの理論照合](benchmarks.md) を行います。`review` は許容値超過、`failed` は実行・照合の失敗です。どちらも終了コード1です。

Windows x86-64、OpenCourant latest-20261011 の倍精度版では、弾性棒の保存ファイルをそのまま使う直接再開で、1→2、2→4ランクは MPI プロセス数の不一致、2→1は直列実行形式の領域数制限で停止しました。いずれも終了コードは2です。2ランクの4区間計算で最終区間の1領域を破損させた試験では、第3区間の保存から再開できました。4ランクに変更した再計算では第3区間までの132点を照合しました。
