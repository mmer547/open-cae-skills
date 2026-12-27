# 複数の保存時刻からの復旧と並列数の変更

`recovery.py` は `run.py` の5例題と、[`case.py` で検査できるソリッドの入力](operations.md)を対象とします。棒の弾性波、接触、落下と複数要素の入力では単一ホストで MPI を使えます。塑性と破壊の1要素例題は1ランクです。`run.py --checkpoint` で半分まで計算済みの場合は [resume.py](operations.md) を使います。単独の保存ファイルからの復旧には対応しません。

## 保存と再開

スキル直下で実行します。実計算を依頼された場合は `OPENCOURANT_PATH` に配布物の展開先を設定するか、`--execute` と一緒に `--root` を指定します。次の例は弾性棒を2ランクで計算し、4区間のうち第3区間でいったん止めます。

```sh
python scripts/run.py input --case bar --ranks 2
python scripts/recovery.py input saved --segments 4 --until 3 --execute
python scripts/recovery.py saved
python scripts/recovery.py saved restored --threads 2 --execute
```

1. 入力は `run.py` の通常の生成先、または全期間を連続計算した例題のディレクトリです。最初の分割実行は時刻0から始まります。新しい出力先を保存元の外に指定します。
2. `--segments` は計算時間の等分数（2～8、既定4）、`--until` は今回計算する最後の区間番号（既定は最終区間）です。実際の保存は各目標時刻に達した計算サイクルの境界で行います。`checkpointed` は中間保存までの成功を示します。
3. 出力先と `--execute` を省いた3行目では保存状態と復旧計画を表示します。時刻0から連続して有効な区間数が `valid_segments`、次の実行で再利用する区間数が `reused_segments` です。`invalid` があれば最初の不整合の区間と理由を確認します。
4. 4行目は有効な区間を新しい出力先に複製し、残りを順に計算します。例えば第3区間の第2ランクの保存ファイルが壊れていれば、第2区間の終了時刻から第3、第4区間を計算し直します。第3区間より後に保存ファイルが残っていても再利用しません。

信頼できる保存元を指定してください。元のデッキと入力条件を照合し、`plan.json`、各 `step-XX/checkpoint.json` の順に SHA-256 のつながりと、対象のデッキ、出力一覧、CSV、ANIM、各領域の Engine 保存ファイルを確認します。各区間の `.out` の時刻と並列数、CSV の列と時刻の連続性も調べます。再開時にプログラムと MPI 起動ファイルのハッシュも照合します。中断時に最上位の `result.json` がなくても、保存記録が完成している区間まで復旧できます。

## 並列数の変更

**領域分割を維持する場合**は、上の4行目のように `--threads` で新たに計算する区間の OpenMP スレッド数を指定します。省略時は再利用する最後の区間の値、初回は1です。Engine の出力で領域数、領域あたりのスレッド数、両者の積（HMPP）を照合します。2ランクで領域あたり2スレッドなら合計4です。計算済みの区間の設定は変わりません。

**MPI ランク数を変える場合**は、変更先の分割で作成済みの保存データがあるかを確認します。[Engine の起動処理](https://github.com/OpenCourant/OpenCourant/blob/b86362f3e70a24fd6bc0d7b0cfdfaf8dd810d592/engine/source/mpi/init/inipar.F#L203-L235)は領域数の整合を確認するため、2ランクの保存ファイルを4ランクで直接再開することはできません。

```sh
python scripts/recovery.py saved four --ranks 4 --until 2 --execute
python scripts/recovery.py saved --ranks 4 --target-prefix four
python scripts/recovery.py saved continued --ranks 4 --target-prefix four --execute
```

1行目は入力から4ランクに再分割し、時刻0から第2区間まで再計算します。既にこの保存データがあれば2行目から進めます。変更先の計算を初めから最後まで行う場合は1行目で `--until 2` を省きます。

2行目で元の計算と変更先の入力、保存時刻の設定、有効区間を確認します。3行目は変更先の有効区間を複製し、同じ4ランクで残りを進めます。実行時は両方の計算に用いた実行ファイルと現在の環境を照合します。変更先の保存データに破損があれば `target_invalid` に最初の破損区間を記録します。どちらかの先頭区間が無効な場合や、条件が合わない場合は停止します。

| `mode` | 処理 |
| --- | --- |
| `start` | 元の入力から区間ごとの計算を開始 |
| `resume` | 同じランク数で有効な保存時刻から続行 |
| `reassemble` | 必要な全区間を検査・複製し、時刻歴を再結合 |
| `recompute_from_zero` | 有効な先頭区間がないため、元の入力から再計算 |
| `repartition_from_zero` | MPI ランク数を変えて Starter から再実行 |
| `target_resume` | 変更先で計算済みの先頭区間を再利用し、残りを計算 |
| `target_reassemble` | 変更先で必要な全区間が揃っているため、検査・複製して再結合 |

ランク数の変更時は、再利用分も含めて元の分割計算と重なる有効区間の CSV 全列と削除要素番号を比較します。相対許容差は 10⁻⁵、絶対許容差は 10⁻¹² で、補間しません。`compared_samples` が0の場合は比較実績がありません。元の分割計算の記録に不整合があれば、その区間以降は比較対象外です。

## ソリッドの入力と連続計算の照合

同じ場所に `NAME_0000.rad` と `NAME_0001.rad` を用意し、前者のパスまたは組が一つだけのディレクトリを指定します。[剛体床への落下試験](drop.md)では対照と破壊ありを別々に扱います。次は連続計算を行い、同じ入力の4区間計算と照合する例です。

```sh
python scripts/drop_test.py pair --execute
python scripts/recovery.py pair/control split-control --continuous pair/control --execute
python scripts/recovery.py pair/failure/impact_0000.rad stopped --until 3 --execute
python scripts/recovery.py stopped split-failure --continuous pair/failure --vtk --execute
```

- `--continuous` には同じ入力の連続計算が正常終了した場所を指定します。全区間が揃った段階で CSV の列、時刻、各値と削除要素番号を照合します。許容差はランク変更時と同じです。比較点数は `continuous.compared_samples`、全区間の削除要素番号は `deleted_ids` で確認します。
- `/TFILE` の間隔が計算の時間刻みより長い場合、再開時に出力時刻が変わることがあります。例えば終了時刻 0.3 ms、出力間隔 0.2 ms の弾性棒で、連続計算は2点、4区間計算は各区間の先頭1点ずつでした。この場合は照合に失敗します。1点だけの CSV で変換器が末尾に付加する未使用の空列 `(null) var N` は除外します。
- `/ANIM` の設定は維持します。各区間の `step-XX` に保存した ANIM の合計が `animation_frames` です。区間終了時の出力が増える場合や同名のファイルがあるため、各区間のファイルを同じ場所に集めないでください。
- `--vtk` はソリッドの入力を直接指定した計算で、最終区間まで実行するときに使えます。[変換に必要な出力](visualization.md)を含む画像が2枚以上必要です。区間ごとの Engine の出力順に読み、時刻の重複や逆行、ファイルの欠落、要素番号の変化を検査して、新しい連番と `vtk/NAME.vtk.series` を作成します。全区間が保存済みなら再計算せずに変換できます。最終画像までに完全に非活性にならなかった削除要素は `visualization.not_yet_inactive_ids` に記録します。

## 結果の確認

`history.csv` に全区間の時刻歴、`result.json` に判定を出力します。`segments` は各区間の Engine の記録、`engine` は最終実行区間、`total_cycles` は再利用分を含む合計です。`run.py` の例題では全期間が揃ったときに [理論照合](benchmarks.md) を行います。ソリッドの入力を直接指定した場合は `case.py` と同じく、要素削除があれば `review`、なければ `completed` です。想定どおりの削除かどうかはモデルに応じて判断します。例題の許容値超過も `review` です。`failed` は実行・照合の失敗です。`review` と `failed` の終了コードは1です。

Windows x86-64、OpenCourant latest-20261011 倍精度版での計算結果を示します。

| 条件 | 確認結果 |
| --- | --- |
| 弾性棒の保存ファイルをランク数だけ変えて直接再開 | 1→2、2→4は MPI プロセス数の不一致、2→1は直列実行形式の領域数制限で停止。終了コードはいずれも2 |
| 弾性棒、2ランクのまま第3区間から1→2スレッド | 全4区間で HMPP は順に2、2、4、4。連続計算と176点一致 |
| 弾性棒、1ランクから2ランクで別途計算した保存データを利用。第4区間の1領域が破損 | 2ランクの第3区間まで再利用。元の分割計算、連続計算と各176点一致 |
| 既定の落下試験、4区間。破壊ありは最終区間の ANIM が破損 | 対照は連続計算と6511点一致。破壊ありは第3区間から再開し6504点と削除要素番号1～4が一致。両モデルとも ANIM は連続計算24枚、分割計算27枚 |
