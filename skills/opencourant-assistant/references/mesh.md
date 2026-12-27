# STEP・STL から六面体メッシュを作成する

STEP のソリッドを1個以上、または三角形の向きが外向きで閉じた一つの STL 表面を使う。手元に両方あるときは、元の曲面と体積を参照できる STEP を優先する。メッシュ生成には Gmsh の Python パッケージと実行時ライブラリが必要。生成だけならソルバーは起動しない。

## 入力と出力

スキルのディレクトリから次のように実行する。出力先は新しいディレクトリを指定する。Gmsh がない場合は解析用の Python 環境に `python -m pip install gmsh==5.0.0` で検証時の版を導入できる。出力を[対照付きの落下試験](drop.md)に渡すときは `--mesh plate-mesh/mesh.json` を指定する。

```sh
python scripts/volume_mesh.py plate.step plate-mesh --size-m 0.006
python scripts/volume_mesh.py cube.stl cube-mesh --size-m 0.004 --stl-unit mm
```

- `--size-m` は母要素となる四面体の目標寸法（m）。分割後の六面体の辺長はこれより短くなる。STEP はファイルの単位に従い、STL は `--stl-unit mm` または `--stl-unit m` が必須。出力座標はすべて m。
- `mesh.json` の `nodes_m` は XYZ 座標の配列、`bricks` は1から始まる節点番号を8個並べた要素の配列。隣接する四面体では辺の中点と面の重心を共有し、各四面体を4個の六面体に分割する。
- `--max-bricks` は出力要素数の上限で、既定値は200000。生成途中のメモリ使用量を制限する機能はない。解析側の要素数の上限、最短辺 `shortest_edge_m` と時間刻みも確認する。

## 複数部品の STEP

一つの STEP に複数のソリッドを入れるか、同じ座標系で配置した STEP を `--add-step` で順に追加する。複数部品では接合条件の指定が必須。体積が重なる部品、辺や点だけで接する部品、接合部品と独立部品が混在する組立品はエラーになる。微小な隙間や重なりは CAD の処理精度に左右されるため、入力寸法と出力の共有面を照合する。

### 面を接合して一体で落とす

`--assembly bonded` で接触する面を一致させ、両側の要素が同じ節点を使うように分割する。全体が面を介してつながっていることを確認する。次の例では2個のソリッドを含む `pair.step` を使う。別ファイルなら1行目の `pair.step` を `base.step --add-step top.step` に置き換える。

```sh
python scripts/volume_mesh.py pair.step stacked --assembly bonded --size-m .01
python scripts/drop_test.py impact --mesh stacked/mesh.json --height .1 --approach .0005 --failure-strain .025 --frames 8 --execute
```

`drop_test.py` は部品ごとに `/PART` と `/BRICK` を分ける。材料と破壊則の設定は全体で共通。共有節点では変位が連続する。界面の剥離や滑り、部品同士や破片同士の再接触は扱わない。

### 離れた部品を一つずつ落とす

`--assembly independent` では共有節点のない部品に限り、部品ごとに節点と要素を1から振り直す。全体の `mesh.json` は一覧確認用で、落下試験に直接指定するとエラーになる。各試験で部品の最下点を同じ落下高さに合わせるため、元の高さの差や部品間の衝突は再現しない。

```sh
python scripts/volume_mesh.py separated.step split --assembly independent --size-m .01
python scripts/drop_test.py first --mesh split/part-1/mesh.json --approach .0005 --frames 0 --execute
python scripts/drop_test.py second --mesh split/part-2/mesh.json --approach .0005 --frames 0 --execute
```

### 部品の照合

- `assembly.parts` の `id` は入力ファイル順、各ファイル内のソリッド読み込み順に1から振る。`source_index`、`solid_index`、`cad_name` で対応を確認する。元の CAD の部品番号や階層は引き継がない。独立部品のファイルでは `source_part` が分割前の番号になる。
- `first_solid`～`last_solid` は部品の要素番号の範囲。各部品の `quality` と `reference_volume_m3`、部品の組ごとの `assembly.interfaces` の共有面数と共有節点数を確認する。各部品の節点数には共有節点も含む。
- `source_sha256` は入力ファイルのハッシュ値。複数ファイルでは各ファイルの SHA-256 の32バイトを指定順に連結して再度 SHA-256 を求め、各部品には対応するファイルの値を残す。分割を変える場合は、入力ファイルに加えて STL の単位や部品の対応と接合条件もそろえる。

## 品質の確認と改善

Gmsh の最適化前後で六面体に分割し、各要素の8隅で3辺を正規化した行列式を計算する。`initial` と `optimized` のうち、反転・つぶれがなく体積条件を満たし、`min_scaled_corner_jacobian` が大きい方を採用する。同値なら初期メッシュを残す。`selected` と `quality` で採用結果、`worst_solid` で最小値をとる要素番号を確認する。

- `--min-quality` は上記最小値の下限で、既定値は0.05。`--max-volume-error` は |メッシュ体積 / 基準体積 − 1| の上限で、既定値は0.02。いずれも例題用の値。基準体積は STEP では CAD の体積、STL では入力三角形が囲む体積。
- 条件を満たさなければ出力せず終了コード2を返す。小さな面や細長い部分、単位、開いた辺を調べ、必要に応じて形状を修正するか `--size-m` を変えて再生成する。
- STEP の組立品は全体と各部品の体積誤差を検査する。STL は各辺を逆向きに共有する三角形が2枚であること、面の連結性、符号付き体積を確認し、面を再分割する。複数の STL 表面から部品の境界と空洞を自動判別しないため、組立品には STEP を使う。自己交差の完全な検出、CAD 面名の継承には未対応。体積と隅の品質だけでは局所形状や解析精度を保証できない。

## 確認例

Windows の Gmsh 5.0.0 で、20 × 16 × 8 mm の板の中心に直径6 mm の貫通穴を設けた STEP を使った。目標寸法6 mm で、最小値が0.03246から0.07676に改善した。採用した1224要素の体積は2355.06 mm³、形状から求めた (20 × 16 − 9π) × 8 = 2333.81 mm³ に対する相対誤差は0.911%だった。別の確認では、一辺10 mm の立方体を m と mm で表した STL から同じ体積 1.000 × 10⁻⁶ m³ を得た。

一辺10 mm の立方体を上下に2個重ねた STEP を上の接合例の条件で計算した。各部品96要素、共有面12、共有節点17で、全体は277節点。密度1000 kg/m³ と体積から求めた質量は2.000 g、自由落下から求めた衝突時の運動エネルギーは1.96133 mJ。OpenCourant の出力は2.000 g、接触直前で1.96114 mJ だった。対照では要素削除がなく、破壊ありでは下側の38要素が削除された。最終 VTK の非活性要素番号とも一致した。これは例題用の破壊条件を使った計算結果で、実験値ではない。

Gmsh の版と形状により分割結果は変わる。STL の作成時点で生じた近似誤差は `relative_volume_error` に含まれない。元の CAD があればそちらの寸法・体積とも照合する。

参考　[Gmsh リファレンスの STL 再分割例 t13](https://gmsh.info/doc/texinfo/gmsh.html#t13)・[STEP の単位換算例 t20](https://gmsh.info/doc/texinfo/gmsh.html#t20)
