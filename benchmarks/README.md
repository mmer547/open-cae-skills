# 実計算と拡張機能 / Regression guide

前回の開発案11件を以下に対応づけました。数値例はLinux上の小規模な回帰試験です。実験に対する検証や、任意の格子で同じ精度が出ることを意味しません。

## 環境と実行

Python 3.12、[追加ライブラリ](requirements.txt)、ParaView 5.13.2 の pvpython と FreeCAD の Python モジュールを使用しました。各ソルバーは事前に準備し、対象版だけが優先されるシェルで各コマンドを実行します。実行した Linux x86-64 配布物とそのハッシュは [packages.sha256](packages.sha256) に記録しています。配布物自体は含めません。

- OpenFOAM 1912 patch 200626 と CalculiX 2.20 は Debian パッケージ。OpenFOAM の標準環境設定を読み込みます。
- OpenFOAM 2412 と SU2 8.3.0 は conda-forge の別環境。下記はバージョンとビルドの指定例です。テスト時は配布物を作業用フォルダに展開し、実行ファイルとライブラリの検索パスを分けました。
- ElmerSolver 26.2 は Elmer CSC PPA の Ubuntu 24.04 ビルド。パッケージ名の 9.0 と実行時の版表示が異なるため、ログの 26.2 をチェックします。
- 並列数を固定し、リポジトリ直下から新規出力先で実行します。実行時には一時ファイル、ログ、計算場を生成します。信頼できる入力だけを使用してください。

```sh
# Example environment specs. Activate each separately.
micromamba create -n of2412 -c conda-forge openfoam=2412=h946d6a9_1
micromamba create -n su283 -c conda-forge su2=8.3.0=py311h97eaa5e_1
```

```sh
mkdir -p runs
export OMP_NUM_THREADS=1 OPENBLAS_NUM_THREADS=1
python -m pip install -r benchmarks/requirements.txt
CAE_EXTERNAL=1 CAE_EXTENDED=1 FREECAD_LIB=/usr/lib/freecad/lib FREECAD_PYTHON=/usr/bin/python3 python -B -m unittest discover -s tests -v
# Run each profile in the corresponding solver environment
python benchmarks/solvers.py 1912 runs/of1912
python benchmarks/solvers.py 2412 runs/of2412
python benchmarks/cellset.py runs/of2412/good runs/cells
python benchmarks/solvers.py ccx runs/ccx
python benchmarks/solvers.py elmer runs/elmer
python benchmarks/solvers.py su2 runs/su2
python benchmarks/pareto.py
```

Create the parent runs/ directory first. Each solver profile verifies its version and fails on a missing dependency or an out-of-tolerance result. Use a fresh run directory. The Python tests alone do not launch these five solver profiles.

## 11件の実装結果

1. **OpenFOAM** — [solvers.py](solvers.py) で両版とも Re=10 のキャビティを blockMesh、checkMesh、icoFoam の順に実行し 0.5 s の速度場を確認。内点をずらした別ケースは両版で4項目不合格となり、ソルバー起動前に停止。通常の例外トラップ有効化メッセージを異常と誤認する問題も修正。
2. **固定版の解析比較** — ccx の変位 0.00952381 mm を FL/EA と比較し相対誤差 5×10⁻⁸。Elmerの内部点 (1,0.5) で 325 K をVTUから確認。SU2は [生成格子](airfoil.py) と [固定条件](naca.cfg) で CL=0.2243292062、CD=0.004458752656。両係数は同一格子での初回計算値を基準に再計算し相対許容差 0.0001。実験値ではありません。
3. **STL** — [topology.py](../skills/stl-geometry-inspector/scripts/topology.py) で交差する箱、二重シェル、指定開口と四面体の修復前後をテスト。開口の意図は利用者が座標と許容値で指定します。
4. **不良セル** — [cellset.py](cellset.py) は 2412 の格子を不等間隔に変更し、高アスペクト比100セルを全400セルのVTUに重ねてPNG出力。直列のASCII cellSetに対応。
5. **統計** — [statistics_window.py](../skills/cfd-convergence-analyzer/scripts/statistics_window.py) は再開後のデータを優先。指定周期の整数倍で区切り、不等時間刻みを区分線形積分。独立とみなせるブロック平均に対する近似95%信頼区間です。
6. **GCI** — [run.py](../skills/cfd-verification/scripts/run.py) は格子幅 1,2,5 と解 3,6,27 から次数2、外挿値2を再現。振動時は推定を停止。
7. **境界層** — [layers.py](../skills/cfd-boundary-designer/scripts/layers.py) はCSVまたはOpenFOAM ASCII場を読みます。2412 の pitzDaily のコピーで streamlines を yPlus に替え100反復時の upperWall 223点から P95=13.1981。仮の一様第一層 0.2 mm、目標1、成長比1.2、全厚2 mm の例では19層、推定16,462セルで上限15,000を超過。未収束の入出力試験であり推奨条件ではありません。
8. **SU2随伴** — [verify_step.py](../skills/su2-assistant/scripts/verify_step.py) で離散随伴用 SU2_DOT_AD と SU2_DEF を連携。Hicks–Henne上面位置0.2、中央差分幅±0.0001。勾配 −0.0740685 と −0.07397168 の差0.131%を確認後、変形量 +0.0005 で CD=0.004421415564、CL=0.2261758104。位置0.5では差22.24%で更新を拒否。粗い64×16格子は負の抗力を示したため採用せず、96×28で回帰テストを固定。粘性を含まないモデルで、格子独立性や揚力一定での改善は未確認。
9. **代理モデル** — [pareto.py](pareto.py) で二目的 x²+y² と (1−x)²+y² を単位正方形で最小化。理論前線 y=0 の201点から観測非劣解への平均最短距離が、初期5点の0.3340から4点追加後0.1837に低下。一般的な優越性は未評価。
10. **複数部品** — [assembly.py](../skills/freecad-parametric-designer/scripts/assembly.py) で穴とフィレットを持つ2部品をSTEP再読込。重なり 440.785398 mm³ と離れた配置の両方を確認。
11. **途中再開** — [統合点検](../skills/open-cae-orchestrator/SKILL.md) に --resume と --figure を追加。中断後の再利用、閾値変更、CSV破損後の再生成、PNG埋め込みを確認。解析ソルバーの再スタート機能とは別です。

## CalculiX 2.20 / 2.22

固定版の `python3 benchmarks/solvers.py ccx runs/ccx` は2.20で弾性引張、8要素の弾塑性引張・除荷の連続計算、面接触の開閉、縦振動の時刻歴を照合します。再開・摩擦・大変形・固有振動・座屈は下記の[別試験](../VERIFICATION.md#calculix)です。PyVistaを導入した環境ではFRDからVTUへの変換と読み戻しも検証します。

通常の単体テストはソルバーを起動しません。実計算の比較では `CAE_CCX` に実行ファイルを指定します。標準2.20の非接触弾塑性例で保存に必要な内部状態が抜ける現象は、切り分け用の環境変数を設定して検出を確認します。この設定では保存データを拒否できた場合に限り、その検査が合格します。

```bash
# Linux, from the repository root after setup.py --profile ccx
source runs/env/ccx.sh
CAE_CCX=ccx CAE_CCX_EXPECT_MISSING_STATE=1 python3 -B -m unittest discover -s tests -p 'test_calculix*.py' -v
# Set this to a separate 2.22 binary and use the normal restart test
CAE_CCX="$PWD/runs/ccx-222" python3 -B -m unittest discover -s tests -p 'test_calculix*.py' -v
```

### Linuxでの比較条件

WSLのUbuntu 24.04 x86-64、GCC・GFortran、GNU Make、SPOOLES、ARPACK、LAPACK、BLASを使用。下表の配布物を照合してから、検証用の新規ディレクトリに展開します。ソースとバイナリはリポジトリに含めません。

| 配布物 | SHA-256 |
| --- | --- |
| [ccx_2.20.src.tar.bz2](https://www.dhondt.de/ccx_2.20.src.tar.bz2) | `63bf6ea09e7edcae93e0145b1bb0579ea7ae82e046f6075a27c8145b72761bcf` |
| [ccx_2.22.src.tar.bz2](https://www.dhondt.de/ccx_2.22.src.tar.bz2) | `3a94dcc775a31f570229734b341d6b06301ebdc759863df901c8b9bf1854c0bc` |
| [SPOOLESのヘッダー](https://deb.debian.org/debian/pool/main/s/spooles/libspooles-dev_2.2-16+b1_amd64.deb) | `e7a35399668318eb3deab23280b92ab763500e052b0f3b691123cbff4211e0e1` |

以下は2.22のビルド例です。リポジトリ直下から、確認済みのソースとヘッダーを置いた `runs/packages` を参照します。SPOOLESの共有ライブラリは `setup.py` の展開先を使います。ビルドフォルダは空白を含まないLinux側のパスを選んでください。

```bash
(
  set -eu
  source runs/env/ccx.sh
  root="$PWD"
  test ! -e "$root/runs/ccx-222"
  build=$(mktemp -d /tmp/ccx222-XXXXXXXX)
  dpkg-deb -x runs/packages/libspooles-dev_2.2-16+b1_amd64.deb "$build/include"
  python3 -c 'import sys,tarfile; tarfile.open(sys.argv[1]).extractall(sys.argv[2],filter="data")' runs/packages/ccx_2.22.src.tar.bz2 "$build"
  cd "$build/CalculiX/ccx_2.22/src"
  make -j4 ccx_2.22.a ccx_2.22.o \
    CFLAGS="-O0 -I$build/include/usr/include/spooles -DARCH=Linux -DSPOOLES -DARPACK -DMATRIXSTORAGE -DNETWORKOUT -fcommon" \
    FFLAGS="-O0 -std=legacy -fallow-argument-mismatch"
  gfortran -o "$root/runs/ccx-222" ccx_2.22.o ccx_2.22.a \
    -L"$root/runs/env/deps/usr/lib/x86_64-linux-gnu" \
    -l:libspooles.so.2.2 -l:libarpack.so.2 -l:liblapack.so.3 -l:libblas.so.3 -lpthread -lm -fopenmp
)
```

2.20の比較では同じビルド条件でソースの版を替え、別の出力先を使いました。判定はソルバー版の文字列だけに依存せず、各保存データの内部状態と再開後の各増分を調べます。

## Small examples

```sh
python skills/cfd-convergence-analyzer/scripts/statistics_window.py examples/periods.csv --block 1
python skills/cfd-boundary-designer/scripts/layers.py examples/yplus.csv --first .001 --target 1 --growth 1 --thickness .001 --faces 100 --base 500 --cap 900
python skills/stl-geometry-inspector/scripts/topology.py examples/tetrahedron.stl --png surface.png
python skills/open-cae-orchestrator/scripts/run.py review --stl examples/tetrahedron.stl --figure surface.png
python skills/open-cae-orchestrator/scripts/run.py review --stl examples/tetrahedron.stl --figure surface.png --resume
PYTHONPATH=/usr/lib/freecad/lib /usr/bin/python3 skills/freecad-parametric-designer/scripts/assembly.py examples/assembly.json assembly.step
```
