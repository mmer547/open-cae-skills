# CAE Execution Manager 拡張 N11–N20

[基本手順](EXECUTION.md) の Linux x86-64、Python 3.12、runs/env を使います。既存の仮想環境には benchmarks/requirements.txt を再適用します。以下はリポジトリ直下で実行し、新規出力先を指定します。実行中に同じケースを編集しないでください。

## OpenFOAM の再開候補を数値で検査する

非圧縮流れのジョブに次の項目を追加すると、保存ファイルの検証に加えて数値の上限を検査します。未指定では従来の動作を維持します。次の値はキャビティ試験用です。実ケースでは流速、圧力基準、離散化と時間刻みに合わせて3項目すべてに正の有限値を指定してください。設定は入力ハッシュに含むため、変更時には新規出力先を使います。

```json
{"checkpoint_limits":{"speed":2.0,"pressure":5.0,"continuity":0.01}}
```

| 項目 | 比較する値 |
| --- | --- |
| speed | 初期時刻と保存時刻の全ランクの内部セルで最大の速度ベクトルの大きさ（m/s） |
| pressure | 同じ内部セルでの p の絶対値の最大値（非圧縮 icoFoam では圧力を密度で割った値、m²/s²） |
| continuity | 各ステップの全補正反復での sum local と global の絶対値の最大値。非保存ステップも検査し、累積値は除外 |

標準 ASCII の uniform と nonuniform List<vector>、List<scalar> を対象にします。境界と物理モデルの妥当性は判定しません。バイナリ、独自の場の書式、連続誤差ログの欠落では検査を完了できないため停止します。大きな格子では場の読み込みに追加のメモリと時間が必要です。

次ステップの開始時または正常終了時に判定します。events.jsonl に checkpoint_health または checkpoint_rejected と測定値を記録します。非有限値や上限超過があれば、その時刻を索引に登録せず再試行します。初回は検証済みの最新時刻、再発時は前回の再試行開始時刻より古い候補を使います。時刻0まで戻った場合は0から再試行します。再試行回数は retries に従います。初期場の異常、候補なし、回数超過の場合は停止します。

OpenFOAM v2606 の環境を読み込んだ WSL で、リポジトリ直下から次のコマンドで実計算を含む試験を実行できます。Python 3.12、VTK、NumPy、Matplotlib が必要です。

```bash
ulimit -c 0
CAE_HEALTH_2606=1 python3 -B -m unittest discover -s tests -p test_health.py -v
```

20×20 セル、Re=1000 の icoFoam で Δt=0.04 s、毎ステップ保存とした試験では、0.16 s の出力が3項目すべてで上限を超えました。0.12 s に戻り Δt=0.02 s で 0.6 s まで完了しました。速度上限を 0.46 m/s に変更した別試験では 0.12 s、0.08 s の順に戻り、再試行2回で停止しました。

### kOmegaSST の内部場と MPI の復旧

既存の case では以下のように3場の上限をまとめて追加します。値は試験用であり、物性・格子・壁面処理に応じて調整してください。生成ケースの sst が true の場合、または required_fields に3場をすべて含めた場合は、基本3項目の checkpoint_limits だけでも符号と有限性を検査します。checkpoint_limits 自体を省略すると数値検査は無効です。旧版の検査済み記録を流用しないよう、SST 数値検査を有効にしたジョブの入力ハッシュを更新しています。該当する既存ジョブは新規出力先から開始してください。

```json
{"checkpoint_limits":{"speed":2,"pressure":5,"continuity":0.01,"k":1,"omega":2000,"nut":0.01}}
```

全ランクで k（m²/s²）と nut（m²/s）は非負、omega（1/s）は正の有限値を要求します。events.jsonl の metrics は各場の最大値、sst_min は最小値、sst_rejected_roots は違反した場ごとのランク名です。一つでも違反するとその時刻を全ランクで除外します。

WSL の OpenFOAM v2606 と Open MPI 4.1.6 で次の試験を実行しました。出力先には未使用のパスを指定します。--execute を省略すると入力だけを作成します。

```bash
ulimit -c 0
python3 benchmarks/sst_mpi.py runs/sst-mpi --execute
```

pimpleFoam、kOmegaSST、20×20 セル、2並列。意図的に大きな Δt=0.05 s を使用し、0.15 s と再試行後の 0.20 s で両ランクの omega が上限を超えました。0.10 s、0.05 s の順に戻り、Δt=0.0125 s で 0.30 s まで完了しました。これは復旧動作の確認用で、乱流モデルの精度検証には使えません。発散の時刻や形態は環境に依存します。

## N11・N12・N14　停止と復旧

```bash
m=skills/cae-execution-manager/scripts
(
 source runs/env/1912.sh
 python "$m/supervise.py" examples/retry.json runs/test --seconds 0.7 --rss-mib 4096 --min-free-mib 1024 --execute
)
# 資源上限で停止した場合
(
 source runs/env/1912.sh
 python "$m/supervise.py" examples/retry.json runs/test --recover --execute
)
```

- 監視対象はローカル子プロセス群です。約0.1秒ごとに経過秒、RSS合計、出力先の空き容量と実行名を runs/test.resources に追記。指定した上限・下限に達すると停止して75を返します。共有ページは重複し得ます。瞬間的な超過は防げません。停止時刻は装置に依存します。
- 同一マシンで runs/test.pause を作成すると一時停止し、削除すると続行します。停止中も経過時間に算入され、上限は再開時に判定します。
- run.py の --recover は --resume を含みます。格子生成前、blockMesh 完了後、snappyHexMesh 完了後のコピーから最後に成功した段階を復元します。コピーを保持するディスク容量が必要です。checkMesh は再検査します。失敗面の対応付けには下記の N18 を使います。
- OpenFOAM は各時刻の全ファイルをランク別に SHA-256 で記録します。次のステップまたは正常終了で書き込み済みと判断します。既定の U、p に加えて SST 例では k、omega、nut を要求します。他のケースは `"required_fields":["alpha.water","polyMesh/points"]` のように非ゼロ時刻ごとに必要な相対パスを明示します。毎回出力しない場は指定できません。移動格子や混相流については保存検査の機能であり、対応ソルバーの追加は別途必要です。
- 時刻0では U、p が空でないことを確認します。非ゼロ時刻では全必須ファイルに OpenFOAM の標準末尾コメントが必要です。独自形式のファイルを required_fields に指定する場合はこの制約に注意してください。
- --recover、中断後の再開、発散後の再試行では、全ランクの全ファイルが checkpoints.json と一致する最新時刻を選びます。後続時刻は rollback-* に退避します。未記録の出力は再開に使用せず、検証できる時刻がなければ停止します。
- 完了済みまたは求解済みの計算で通常の --resume を使うと、保存した最終時刻のファイル追加・欠損・改変、後続時刻の出力、索引の欠損を検出した場合に停止します。古い時刻への切り戻しには --recover を使います。
- 実測試験では icoFoam を時間制限で停止し再開。圧力を破損させた別試験では 0.10 s から 0.08 s に戻して再計算。2412 では snappyHexMesh 中の停止後に blockMesh を再利用して完了しました。

## N13　コンテナと配布元の検査

```bash
docker build -f containers/Dockerfile -t cae-test .
docker run --rm cae-test
python "$m/setup.py" runs/env --cache runs/cache --probe
```

[ビルド定義](containers/Dockerfile) は Python の版、Debian のスナップショット日、[Pythonライブラリ](containers/python.lock)、ソルバー配布物のハッシュを指定します。インストールしたOSパッケージは /opt/cae/packages.lock に保存。ベースイメージのタグは可変です。--probe は配布元へのHEAD失敗で停止します。週次CIにコンテナビルド、回帰試験、SST試験を追加しました。ローカルでDockerが利用できず、ビルドと外部配布元の到達性は未確認です。

## N15　並列数変更とSlurm

```bash
(
 source runs/env/1912.sh
 python "$m/run.py" examples/batch.json runs/pair --execute
 python "$m/cluster.py" split runs/pair/parallel/case runs/three --ranks 3 --end 0.2 --execute
 (cd runs/three && mpirun -np 3 icoFoam -parallel && reconstructPar -latestTime)
 python "$m/run.py" examples/extend.json runs/pair --execute --resume
 python "$m/cluster.py" compare runs/pair/serial/case/0.2/U runs/three/0.2/U --tol 1e-5
 python "$m/cluster.py" submit examples/batch.json runs/queue --ranks 2
 python "$m/cluster.py" cancel 12345
)
```

split は再構築済みケースを新規コピーし最新時刻を再分割します。固定格子・同じセル順の非一様ASCII速度場で比較します。最大成分差は時刻0.1 s の2並列で 5.396e-7 m/s、0.2 s の3並列で 4.225e-7 m/s。Slurm は単一ノード、実行環境引き継ぎ、ジョブ内の最大並列数以上の割当を想定します。submit と cancel は --execute で実際に送信します。実機未検証です。

## N16　周期平均の停止判定

`python skills/cfd-convergence-analyzer/scripts/cycles.py trace.csv --period 20 --min-cycles 8 --half-width 0.01`

time,value の同時刻の最終値を採用し、周期端を線形補間、完全な周期のみ台形積分します。最大間隔は周期の1/8以下。周期平均を独立標本と仮定した95% Student t 区間の半幅が閾値以内かつ前後半の平均差が閾値の2倍以内なら stop が真になります。周期間の相関が強い場合は過信できません。判定のみで計算を強制停止しません。

## N17・N19　非定常SSTと層の再生成

```bash
bash benchmarks/transient.sh runs/env runs/transient
(
 source runs/env/2412.sh
 python "$m/layers.py" examples/transient.json runs/layers --target 5 --rounds 2 --execute
)
```

[四面体の例](examples/transient.json) は流速1 m/s、代表長1 m、動粘度1e-4 m²/s、Re=10000、乱れ強さ5%、混合長0.07 m。dt [s] を指定すると pimpleFoam を選び、end はステップ数、extend は終了時刻 [s]。sst が真なら k-ω SST を使用します。0.01 s の計算値 Cd=2.873153、Cl=0.9914971 を別実行で再現し、回帰許容差を相対0.1%としました。これは短時間の数値回帰であり、実測との比較や統計的定常性の確認はしていません。

layers.py は生成した単一 body パッチの yPlus、nSurfaceLayers、VTP面積から faces.csv と history.jsonl を出力。層厚さの倍率を0.5〜2に制限し、欠落率超過時はセル予算に余裕があれば表面格子を細分化します。各回で実セル上限を検査します。上記例では10,581→19,543セル、面積平均y⁺ 11.65→10.10、層欠落面積率69.71%→66.41%。目標5と欠落上限10%を満たさず、2回で要確認として非ゼロ終了しました。

## N18　元の面番号と任意断面

```bash
s=skills/mesh-quality-inspector/scripts/section.py
python "$s" body.vtp marked.vtp --boundary constant/polyMesh/boundary --patch body --bad badFaces
python "$s" internal.vtu cut.vtp --origin .3 .3 .3 --normal 1 2 3
```

面順を保つ単一パッチVTPとASCII boundary が必要です。分割後は同一ランクの --address faceProcAddressing を追加し、符号付き1始まり番号を原番号に戻します。--bad は同じランクのASCII faceSetです。対応する原番号をJSONとVTPに記録します。内部面は対象外です。断面はセル場を点に補間して切断します。IDは補間しません。

## N20　ソルバー別の監視と再開

```bash
python benchmarks/airfoil.py runs/airfoil.su2
python benchmarks/resumption.py runs/env runs/resume-check --execute
```

supervise.py は CalculiX の sta、Elmer のログ、SU2 の履歴など、利用可能な最終行を記録します。短い計算はサンプリング間に終了することがあります。上記の一時停止機能でプロセスを保持できます。終了後の --recover は完了ジョブを再利用し、求解済みの場合は出力ハッシュ確認後に後処理を再開します。SU2 は完了済みの基準・随伴、正負の摂動、試行の各段階を再利用します。CalculiX と Elmer の単一静的解析で求解中にプロセスを終了した場合、該当求解を最初から実行します。反復途中のネイティブ再起動には対応しません。

実行試験では一時停止後に続行し、約20秒で SU2 の正側摂動計算を停止しました。再実行後の3ジョブの metrics.json は無中断時と同じ値でした。構造と熱は停止時点で完了済みでした。
