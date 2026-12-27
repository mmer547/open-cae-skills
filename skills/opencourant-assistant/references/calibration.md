# 引張試験から弾塑性モデルを同定し、別の試験片で照合する

同じ材料・方向・処理・試験条件で得た2本の単調引張試験を使う。1本目だけで速度・温度依存のない `/MAT/LAW2` のヤング率 E、初期降伏応力 Y、線形等方硬化係数 H を求める。2本目を独立の照合用に残す。密度は別に与え、ポアソン比は[単軸引張例題](benchmarks.md)と同じ0.3を仮定する。

## 入力

スキル直下で次のように実行する。CSV は UTF-8、見出しの既定値は公称ひずみ `strain`、公称応力 `stress`。2ファイルは同じ単位で用意する。公称ひずみは `ratio`（1% を0.01）か `percent`（1% を1）、公称応力は `MPa` か `Pa`。引張を正とする。

```sh
python scripts/calibrate.py fit.csv check.csv calibrated --strain-unit ratio --stress-unit MPa --elastic .0005 .002 --plastic .01 .04 --density 2700 --limit .05
```

- `--elastic` と `--plastic` はそれぞれ弾性域・塑性域の公称ひずみの下限と上限。**コマンドのひずみはすべて比率**。降伏遷移を避け、両試験でくびれのない区間をあらかじめ決める。塑性域の上限が試験片モデルの目標ひずみになる（最大0.05）。密度は kg/m³。
- 出力先は新しいディレクトリ。通常は入力デッキと解析式による比較を出力する。実計算を依頼された場合は `--execute` を付け、`OPENCOURANT_PATH` または `--root` で配布物を指定する。計算は1要素、直列。既定の運動条件は材料試験機の載荷速度を再現しない。
- 測定値の重複や逆行は取得順のまま処理する。既に達した最大ひずみを更新する点だけを採用し、弾性域下限に達した後の 10⁻⁵ を超える逆行は拒否する。弾性域、遷移域、塑性域の各区間内で幅の20%を超えるデータの空白、最大公称応力の後まで及ぶ範囲、同一の照合曲線も拒否する。最大荷重点による判定はくびれの有無を保証しない。
- 同じ CSV に2本分ある場合は下の実例に従い、別の応力列を指定する。列の長さが異なる場合、末尾だけはその試験片の2列とも空欄にできる。別の試験片であること、計器の零点、ひずみの測定方法、試験条件は記録と照合する。

## 求め方と判定

公称ひずみ e、公称応力 s から、一様変形・体積一定の近似で真ひずみ ε = ln(1+e)、真応力 σ = s(1+e) を求める。[くびれ前の変換の仮定](https://ceae-server.colorado.edu/v2016/pdf_books/GET_STARTED.pdf#page=308)を確認する。

1. 線形補間で各区間を50等分し、各小区間の中央で評価する。弾性域で σ を ε に対し切片付きで最小二乗近似し、傾きを E とする。決定係数0.98未満は区間や単位を見直す。切片は診断用で、材料に初期応力を与えない。
2. 塑性域で p = ε − σ/E とし、σ = Y + Hp を最小二乗近似する。Y は切片で、0.2%耐力とは定義が異なる。例題の Y/E、H/E の[入力範囲](benchmarks.md)が適用される。
3. 弾性域の下限から塑性域の上限まで100等分した各小区間の中央で、両試験片の真応力、単軸近似、実行時は計算した軸応力 SX を `comparison.csv` に保存する。ソルバーの公称ひずみはつかみ部の変位 DX を初期長さで割る。いずれも外挿しない。
4. `result.json` の `training` と `validation` にファイル名、SHA-256、列名、標本数を記録する。`stress_errors.solver_vs_check` は計算と照合用試験の差。RMSE は真応力差の二乗平均平方根、NRMSE は RMSE を比較100点の照合先最大真応力で割った値。平均差と最大絶対差も確認する。100点は1本の曲線の標本であり、独立の試験100回を意味しない。
5. `--limit` は各 NRMSE と任意の破壊開始の相対誤差に適用する。例の0.05はこの照合用の仮定。超過や弾性切片の絶対値が Y の5%を超える場合は `review` とし、`issues` に記す。例題の変位、塑性ひずみ、応力、仕事収支に対する2%の内部検査は `exceeded` を確認する。`generated` では実計算していない。
6. `material_args` を `run.py --case plastic` の材料引数として使い、`--strain` に同じ目標ひずみを指定できる。D1 も与えた場合は `--case failure` を使う。落下試験へ転用する場合は `--poisson .3` も明示し、破壊則・密度・速度依存性の適用可否を別に検証する。

## 破壊開始を測った場合

局所の損傷開始を別途計測し、そこでの**相当塑性ひずみ**が2本分ある場合だけ `--onset-plastic 同定値 照合値` を追加する。同一応力状態に限定して [Johnson–Cook 破壊則](https://2023.help.altair.com/2023/hwsolvers/rad/topics/solvers/rad/failure_materials_explicit_fea_johnson_r.htm)の D1 に同定値を与え、D2～D5 は0とする。例題で扱える D1 は0.002以上、目標塑性ひずみの85%以下。実行時には OFF が初めて1を下回った時刻の PLAS を照合値と比較し、応力曲線は破壊則を外した対照要素で確認する。未実行時は入力した2値だけを比較する。

公称破断伸びや最大荷重点のひずみを D1 に代入しない。引張試験だけでは衝撃時の圧縮、せん断、ひずみ速度、温度、要素寸法の影響を同定できない。

## 公開試験データでの確認

[CCMEELBOOM の引張試験](https://github.com/CCMEELBOOM/tensile_test)から [使用した CSV](https://github.com/CCMEELBOOM/tensile_test/blob/283b2852050a3d20b8c85b8bbee0d3c2664ad219/tensile_testing_values.csv) を取得する。[公開図の軸ラベル](https://github.com/CCMEELBOOM/tensile_test/blob/283b2852050a3d20b8c85b8bbee0d3c2664ad219/Stress_Strain_Graphs.py)から単位は mm/mm と MPa とし、公称値と仮定した。6061-T6 アルミニウムの1本目で同定、2本目で照合した。密度とポアソン比は仮定値で、局所の破壊開始は未測定として扱った。

```sh
python scripts/calibrate.py tensile_testing_values.csv tensile_testing_values.csv aluminum --fit-columns Aluminum1_Strain Aluminum1_Stress --check-columns Aluminum2_Strain Aluminum2_Stress --strain-unit ratio --stress-unit MPa --elastic .0005 .002 --plastic .01 .04 --density 2700 --limit .05 --execute
```

Windows の OpenCourant latest-20261011 倍精度版で E = 74.43 GPa、Y = 309.40 MPa、H = 1.774 GPa を使用した。計算と2本目の比較は RMSE 13.49 MPa、比較点の最大真応力385.61 MPaに対する NRMSE 3.50%、平均差 −11.42 MPa、最大絶対差22.86 MPa。ソルバーと単軸近似の NRMSE は0.049%だった。弾性域だけを0.0003～0.0015に変更した再同定で E は77.43 GPaになった。区間選択と試験ばらつきの影響を考慮し、この結果を製品の破壊予測精度と解釈しない。
