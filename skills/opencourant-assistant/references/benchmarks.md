# OpenCourant の追加例題

以下は入力生成の例。実計算を依頼されたら、新しい出力先で `--execute --root "/path/to/OpenCourant"` を付ける。各入力は SI 単位。ひずみと許容値は比率で入力し、2%なら 0.02 を使う。`result.json` の `inputs_si`、`reference`、`observed`、`relative_errors` を順に確認する。既定許容値は各項目2%。`review` なら `exceeded` を明示する。

## 接触と重力落下

```sh
python scripts/run.py hit --case contact --speed 1 --cells 100
python scripts/run.py fall --case drop --height 0.01 --gravity 9.80665
```

棒の既定値は長さ1 m、断面一辺0.01 m、E = 1 GPa、ρ = 1000 kg/m³、ポアソン比0。軸は X、衝突方向は −X。`/RWALL/PLANE` は固定・摩擦なし。先端4節点を壁に割り当て、残りの節点に横変位の拘束を設定する。

- `contact` は初速 v を与え、重力なしで距離 vL/c を進ませる。波速 c = √(E/ρ)。衝突までの時間 L/c と理想弾性反発時の力積 2mv を基準にする。m は棒全体の質量。
- `drop` は静止状態から高さ h を `/GRAV` で落下させる。重力は接触後も継続する。初接触までの時間 √(2h/g)、直前の速度 √(2gh)、運動エネルギー mgh を基準にする。
- 公式版 latest-20261011 の `th_to_csv` では `FNX` の出力は累積値。最初の負値を接触開始、その直前の標本を衝突直前とする。最終値の符号を反転した力積 J と、運動量変化 Δpₓ ＋ mgt を比較する。重力なしでは g = 0。生の値を瞬間荷重や最大荷重として扱わない。接触・反発の有無と先端節点の最大貫入量も確認する。
- 分割数は50～500、軸方向要素長と断面一辺の比は0.1～10。衝突速度と波速の比は10⁻⁶～0.01。初接触が刻み幅に近い設定や、出力間隔で15万区間を超える長時間計算は例題の範囲外。

## 塑性と破壊

```sh
python scripts/run.py tension --case plastic --strain .02 --yield-stress 250e6 --hardening 1e9
python scripts/run.py rupture --case failure --strain .02 --failure-strain .01
```

一辺0.01 m の六面体1個を横収縮可能な状態で一定速度で引っ張る。E = 200 GPa、ρ = 7800 kg/m³、ポアソン比0.3が既定。`/MAT/LAW2` の速度依存と温度依存を無効にし、硬化指数を1とする。入力は公称ひずみ e、初期降伏応力 Y、等方硬化係数 H。静的な単軸近似による相当塑性ひずみ p = (ln(1+e) − Y/E)/(1+H/E)、真応力 σ = Y + Hp と照合する。

- `plastic` は塑性仕事が正で要素が有効なことを確認する。完全塑性の例は `--hardening 0`。
- `failure` は独立した同寸法の対照片を追加する。要素1だけに `/FAIL/JOHNSON` を指定し、D₁ を限界塑性ひずみ、D₂～D₅ を0、Ifail_so を1とする。Engine の削除通知が要素1の1件だけで、最終 OFF と応力が0、要素2が有効なことも確認する。
- `failure_s` は OFF が初めて1を下回った標本の時刻。p = D₁ から公称ひずみを逆算した理論時間と比較する。`deactivated_s` は OFF が初めて0になった時刻、`stress_zero_s` は OFF と軸応力が初めて同時に0になった時刻。後二つは時刻歴からの観測値で、理論照合には含めない。
- `failure` の `axial_stress_Pa` と `plastic_strain` は対照片の最終値。`total_plastic_work_J` はモデル全体の値。`work_balance` は全出力時刻での |内部エネルギー＋運動エネルギー−外力仕事| の最大値を最終外力仕事で割る。印字された各サイクルの ERROR とは正規化が異なる。
- e は0.005～0.05、Y/E は0.0005～0.005、H/E は0～0.05。予測 p は0.003以上、D₁ は0.002以上かつ p の85%以下。材料定数は検証用の仮定であり、実材の限界ひずみを示さない。

## 単一ホストの MPI

```sh
python scripts/run.py serial --case contact --execute --root "/path/to/OpenCourant"
python scripts/run.py parallel --case contact --ranks 2 --execute --root "/path/to/OpenCourant"
python scripts/compare_mpi.py serial parallel
```

`bar`、`contact`、`drop` で利用できる。ランク数はローカル資源と要素数の範囲内で選ぶ。1なら SMP、2以上なら Starter の分割数と MPI プロセス数を揃える。Windows は配布物の Intel MPI を `-localonly` で、Linux は PATH または `/opt/openmpi/bin` の OpenMPI を `--host localhost:N` で起動する。管理者サービスや複数ノードは使用しない。

同じ入力で直列・並列を比較する依頼の場合は別ディレクトリで両方実行する。全領域の再開ファイルと Engine の `domains`、`processes` は実行時に確認される。

`compare_mpi.py` は両方が `within_limits` の場合に利用する。入力デッキ、実行条件、サイクル数、`observed` と全標本の時刻・内部エネルギー・運動エネルギー・軸方向運動量・変位・速度を比較する。接触と落下では壁の力積も含める。数値比較は相対許容差 10⁻⁵、絶対許容差 10⁻¹²。補間はしない。

一致は `matched`、差があれば `review`。各列の最大絶対差は `max_abs_difference`、最初の不一致の直列側時刻は `first_mismatch_s` にある。異なる入力、標本数の違い、壊れたファイルなどで照合できない場合は終了コード2。小規模例題の結果は並列性能の指標にはしない。
