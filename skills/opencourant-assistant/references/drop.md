# 剛体床への落下で接触・塑性・破壊を比較する

同じ試験片で破壊則の有無だけを変えて計算する。目的は入力条件、接触前の運動、塑性仕事、要素削除、保存された変形と応力を照合すること。以下はスキル直下での例。実計算には配布物の展開先を `OPENCOURANT_PATH` または `--root` で指定する。いずれも新しい出力先を使う。

```sh
python scripts/drop_test.py inputs
python scripts/drop_test.py pair --execute
python scripts/drop_test.py parallel --ranks 2 --execute
```

1行目は入力と理論値を生成する。2、3行目はそれぞれ直列、単一ホストの MPI 2ランクで対照と破壊ありを計算する。`control` と `failure` の各ディレクトリにデッキ、ログ、`impactT01.csv`、[ParaView 用の時系列](visualization.md)が入る。親の `result.json` に入力、理論値、許容値、両計算の結果を保存する。

## モデルと単位

- 既定の試験片は高さ60 mm、下端10 mm角、上端24 mm角の正四角錐台。断面2 × 2、軸方向20層の8節点六面体で、`--layers` は5～100層。体積は高さと両端の辺長から求める。
- 最下点を水平な剛体床（z = 0）から `--height`（既定0.1 m）だけ離して静止させる。全節点に −z 方向の重力 `--gravity`（9.80665 m/s²）を与え、床の接触対象とする。側方拘束、空気抵抗、初期回転はない。
- `/MAT/LAW2` の線形等方硬化で速度・温度依存性は省略する。既定の `--young` は10⁷ Pa、`--poisson` は0.25、`--density` は1000 kg/m³、`--yield-stress` は80000 Pa、`--hardening` は10⁶ Pa。すべて動作確認用の仮定値。
- `failure` にだけ `/FAIL/JOHNSON` を加える。D1 は `--failure-strain`（既定0.07）、D2～D5 は0、Ifail_so は1。圧縮でも相当塑性ひずみが蓄積し、要素削除が起こり得る。積分点での判定と、保存時刻の要素代表値は区別する。削除された要素の形状からき裂経路や破片の挙動を推定しない。
- [ソリッド要素の定式化](https://2024.help.altair.com/2024/hwsolvers/rad/topics/solvers/rad/prop_type14_solid_starter_r.htm)は完全積分の Isolid = 18 を使う。四面体から分割した10 mm角の立方体で、密度と体積から求めた質量1 gに対し、Isolid = 24 で0.955 g、18 で1.000 gを得た。形状を変えたら改めて質量を確認する。
- 接触後の出力期間 `--post-time`（s）は理論接触時刻から数える。既定値は試験片の高さを √(E/ρ) で割った時間の6倍。この値は計算期間を決める目安。反発や損傷の終了を保証しない。`--frames` は接触前後の保存枚数の目安（既定24、2～200、0で出力しない）。

## STEP・STL から計算する

```sh
python scripts/volume_mesh.py plate.step mesh --size-m .006
python scripts/drop_test.py plate --mesh mesh/mesh.json --height .1 --approach .0005 --post-time .0015 --frames 20 --execute
```

[体積と要素品質](mesh.md)を確認した単一部品か、面を共有して一体化した STEP 組立品（`--assembly bonded`）を使う。独立部品は `part-1/mesh.json` などを個別に計算する。座標の向きはそのまま、試験片全体を高さ方向に平行移動して最低点を床から指定距離に合わせる。全体を同じ材料とし、履歴の計測点は最下点のうち先頭の節点と、それに接続する最初の要素。形状や分割が違う場合、同じ番号でも同じ場所とは限らない。

`--approach` を省くと静止から全落下を計算する。この例では、落下高さ h のうち残り d = 0.5 mm までを自由落下の式で求め、下向き初速 v₀ = √(2g(h−d)) を与える。ソルバーの開始時刻は0 s。解放からの時刻は CSV や VTK の時刻に `reference.time_offset_s`（v₀/g）を足す。接触前に他の荷重、変形、姿勢変化を伴う場合にはこの短縮を使わない。

## 分割依存性を調べる

同じ入力条件で分割を変えた3件以上の結果を粗い順に渡す。初めの4行は内蔵試験片、最後の行は別途計算済みの形状を比べる例。すべての実行で `within_limits` を確認する。中断からの復旧手順は [recovery.md](recovery.md)、材料を実測から求める手順は [calibration.md](calibration.md) を参照する。

```sh
python scripts/drop_test.py d20 --layers 20 --frames 0 --execute
python scripts/drop_test.py d40 --layers 40 --frames 0 --execute
python scripts/drop_test.py d80 --layers 80 --frames 0 --execute
python scripts/drop_study.py d20 d40 d80 --out spread.json
python scripts/drop_study.py run1 run2 run3 --meshes m1/mesh.json m2/mesh.json m3/mesh.json --out cad.json
```

- メッシュ、デッキ、Engine ログ、履歴と計測値を再照合する。新規計算では CSV の SHA-256 も照合し、旧版でこの記録がない場合は `all_histories_fingerprinted` が偽になる。履歴の累積量の逆行と、比較時刻の運動量収支も検査する。読み込み形状では同じ元ファイル・単位・部品構成を要求する。形状のハッシュを含む版でメッシュを生成する。終了予定時刻が異なる場合は条件を揃えて `--post-time` を明示する。
- 全対照・破壊計算の最終標本のうち最も早い時刻 `common_time_s` へ、上向き力積と塑性仕事を線形補間する。削除数と削除体積率は各 Engine の計算終了までの全通知が対象。終盤にも削除が続く場合は、観測期間と最終出力のずれに注意する。体積率は削除要素の初期体積の和を全初期体積で割る。8点のガウス積分を使い、削除後の変形形状は使わない。
- 最も細かい3条件について、各量の最大値と最小値の差を絶対値の最大で割る。全て0なら幅は0。どれかが `--tolerance`（既定0.05）を超えると `review` と終了コード1を返す。範囲内は `within_spread`。軸方向だけの細分化や時間刻みの変化も含むため、収束次数、誤差の上限、実機との一致を保証しない。

## 判定と限界

1. 初めて床の力積が負となる時刻と、その直前の最下点の速さ・全体の運動エネルギーを調べる。理論値はそれぞれ 2d/(v₀+√(2gh))、√(2gh)、mgh。両計算で衝突前の質量・接触時刻・速さ・運動エネルギーも照合する。
2. 床が物体に与えた上向き力積を `−FNZ` として、運動量変化と重力から求めた pz(t)−pz(0)+mgt と比較する。差は m√(2gh) で正規化する。エネルギー収支は各時刻で内部・運動エネルギーの和の変化から外力仕事を引き、絶対値を mgh で割った最大値。`plastic_work_J` は最終標本の出力値で、破壊エネルギーを表さない。
3. 例題用の上限は質量誤差0.1%、接触時刻・速さ・運動エネルギー・力積の誤差各2%、エネルギー収支5%、付加質量比10⁻⁶。接触時刻には出力間隔と前後の最大刻みの和までのずれを許す。この時間幅が接触までの時間の20%を超えたら要確認とする。
4. `response` は弾性、塑性のみ、要素削除のいずれか。`observed.deleted_ids` と `visualization.deactivated_ids` を比較し、通知されたが最終フレームで完全非活性でない要素を `not_yet_inactive_ids`、逆を `unreported_inactive_ids` に記録する。差があれば最終の画像、CSV、Engine の時刻と出力順を確認する。
5. `within_limits` は上記検査の範囲内。`review` では `runs.control.issues` と `runs.failure.issues` を確認し、`failed` では `stage`、`error` と該当ログを読む。どちらも終了コード1。既定例でも要素削除と力積には分割依存性がある。実測値との照合、破壊則の同定、収束性の確認を経ずに製品の合否には使わない。
