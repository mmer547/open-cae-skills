# 実行例 / Recipes

[N11–N20 計算復旧・資源監視・並列数変更・周期統計・境界層・非定常解析](OPERATIONS.md)

[追加機能と実計算の手順](benchmarks/README.md) も参照してください。

リポジトリ直下から実行します。入力はすべて例示用です。出力先には未使用の名前を選んでください。第11・20弾の cavity は第10弾で作成します。第8弾は辞書の作成例で、格子生成には背景格子と三角形面の配置、流体側の点の確認が必要です。

Run from the repository root. Use fresh output paths. Steps 11 and 20 rely on the cavity from step 10. Step 8 generates a dictionary only. The coarse ring in step 18 tests marker handling, not aerodynamic accuracy. See each linked skill for units, assumptions and execution options. Steps 1–2 are in the [README](README.md).

### 3. [mesh-quality-inspector](skills/mesh-quality-inspector/SKILL.md)

OpenFOAM checkMesh ログを読み、格子品質と指定上限を点検。 Python 3.9+.

```sh
python skills/mesh-quality-inspector/scripts/run.py examples/checkMesh.log --max-skew 4 --max-angle 65
```

### 4. [cfd-convergence-analyzer](skills/cfd-convergence-analyzer/SKILL.md)

定常計算の残差・連続誤差・監視量の安定性を評価。 Python 3.9+.

```sh
python skills/cfd-convergence-analyzer/scripts/run.py examples/steady.log examples/monitor.csv --window 3 --residual 1e-4 --continuity 1e-5 --span 0.01
```

### 5. [cfd-verification](skills/cfd-verification/SKILL.md)

3格子の結果から観測精度次数・Richardson外挿・GCIを算出。 Python 3.9+.

```sh
python skills/cfd-verification/scripts/run.py --h 1 2 4 --values 1.01 1.04 1.16
```

### 6. [stl-geometry-repair](skills/stl-geometry-repair/SKILL.md)

STLの重複面・退化面を除去し、面の向きと小さな穴を修復。 Python 3.10+ with trimesh, scipy and networkx.

```sh
python skills/stl-geometry-repair/scripts/run.py examples/tetrahedron.stl repaired.stl --fill-small-holes
```

### 7. [gmsh-mesh-generator](skills/gmsh-mesh-generator/SKILL.md)

Gmshで直方体またはSTEPソリッドの四面体格子を生成。 Python 3.10+ with gmsh 4.11+ and system GLU.

```sh
python skills/gmsh-mesh-generator/scripts/run.py box.msh --box 1 1 1 --size 0.25
```

### 8. [snappyhexmesh-assistant](skills/snappyhexmesh-assistant/SKILL.md)

外部流れのsnappyHexMeshDictを生成し、表面の細分化レベルを推定。 Python 3.9+.

```sh
python skills/snappyhexmesh-assistant/scripts/run.py tetrahedron.stl --base 0.04 --target 0.005 --inside 1 1 1 --cells 500000 --out snappyHexMeshDict
```

### 9. [paraview-postprocessor](skills/paraview-postprocessor/SKILL.md)

ParaViewで断面・コンター・流線を作成しデータを出力。 ParaView 5.13 pvpython.

```sh
pvpython skills/paraview-postprocessor/scripts/run.py examples/field.vtk slice.vtp --mode slice --point 0.5 0.5 0.5 --direction 1 0 0
```

### 10. [openfoam-case-generator](skills/openfoam-case-generator/SKILL.md)

2次元ふた駆動キャビティのOpenFOAMケースを生成。 Python 3.9+.

```sh
python skills/openfoam-case-generator/scripts/run.py cavity --length 0.1 --speed 1 --nu 0.01 --cells 20 --end 0.5
```

### 11. [openfoam-solver-assistant](skills/openfoam-solver-assistant/SKILL.md)

OpenFOAMのソルバー選択、段階実行、異常診断。 Python 3.9+.

```sh
python skills/openfoam-solver-assistant/scripts/run.py cavity --solver icoFoam --block
```

### 12. [cfd-boundary-designer](skills/cfd-boundary-designer/SKILL.md)

Reynolds数、乱流流入値、目標y+から第一層厚さを設計。 Python 3.9+.

```sh
python skills/cfd-boundary-designer/scripts/run.py --u 10 --length 1 --nu 1.5e-5 --intensity .05 --scale .07 --cf .004 --yplus 1
```

### 13. [cae-parameter-study](skills/cae-parameter-study/SKILL.md)

CAEの全因子実験とラテン超方格サンプリングの計画表を作成。 Python 3.9+.

```sh
python skills/cae-parameter-study/scripts/run.py design.csv --axis width_mm 1 4 4 --axis angle_deg 0 30 3
```

### 14. [cae-optimization](skills/cae-optimization/SKILL.md)

設計候補を制約条件で絞り込み、複数目的のPareto解と次の形状候補を探索。 Python 3.9+.

```sh
python skills/cae-optimization/scripts/run.py examples/results.csv --min drag --max lift --limit mass 5 --axis angle_deg
```

### 15. [freecad-parametric-designer](skills/freecad-parametric-designer/SKILL.md)

FreeCADで寸法指定の有孔・無孔プレートをソリッド化してSTEP出力。 FreeCAD Python modules FreeCAD and Part.

```sh
python skills/freecad-parametric-designer/scripts/run.py plate.step --xyz 80 40 5 --bore 10
```

### 16. [calculix-assistant](skills/calculix-assistant/SKILL.md)

**既存ファイルの点検**　次のコマンドは入力を変更せず、ソルバーも実行しません。入力のみなら `--log` と `--sta` を省けます。

~~~sh
python skills/calculix-assistant/scripts/inspect_inp.py model.inp --log solver.log --sta model.sta
~~~

出力JSONの `issues` をファイル名と行番号で追い、`solver.last_accepted` で最後に収束した増分を確認します。対応範囲で指摘なしは `screened`、警告や未対応項目は `review`、入力や計算のエラーは `invalid` です。要素の反転・退化はC3D4、C3D8系とC3D10の頂点で調べます。ソリッド要素の断面割り当て漏れも点検します。全要素の品質、単位と拘束の妥当性は別に確認してください。

**組立の応力・反力集計**　[2部品を接合した例](examples/calculix-assembly.inp)を使います。次の手順はリポジトリ直下から、ccxを実行できる環境で行います。出力先は新しいディレクトリです。

~~~sh
python skills/calculix-assistant/scripts/inspect_inp.py examples/calculix-assembly.inp
mkdir strips
cd strips
cp ../examples/calculix-assembly.inp test.inp
ccx test > solver.log 2>&1
python ../skills/calculix-assistant/scripts/inspect_inp.py test.inp --log solver.log --sta test.sta
python ../skills/calculix-assistant/scripts/summarize_dat.py test.dat --elset STRIP_A --elset STRIP_B --nset FIXED --nset DRIVEN --csv assembly.csv
~~~

既存の計算結果では最後のコマンドにDATのパスと集合名を指定します。集合名をすべて省くと、DATに出力された実数の応力表と節点力表を集計します。最大ミーゼス応力 `max_mises` は積分点の値で、`element` と `integration_point` がその位置です。節点力は `fx`、`fy`、`fz` に符号付きで集計します。単位はモデルの単位系に従います。

この例では両端を変位拘束し、集中荷重と分布荷重を与えていないので、両端の節点力を反力として扱えます。第2ステップで両端の軸方向反力が −27,000 N、+27,000 N、各部品の最大ミーゼス応力が200 MPa、70 MPaとなることを確認します。[計算条件と照合結果](VERIFICATION.md#calculix)も参照してください。

**例題の作成**

Python 3.9以上。引張は軸方向にC3D8要素を1〜100個並べます。寸法はmm、力はN、応力と弾性・硬化係数はMPaです。弾塑性例は初期降伏応力250 MPa、塑性ひずみに対する硬化係数10,000 MPaで、負荷後にゼロまで除荷します。

```sh
python skills/calculix-assistant/scripts/run.py tension --length 100 --width 10 --height 5 --force 1000 --young 210000 --poisson .3
python skills/calculix-assistant/scripts/run.py cycle --length 100 --width 10 --height 10 --force 30000 --young 200000 --poisson .3 --yield-stress 250 --hardening 10000 --elements 8
python skills/calculix-assistant/scripts/response.py contact press --width 10 --height 10 --young 200000 --gap 0.022 --stroke 0.05 --penalty 100000
python skills/calculix-assistant/scripts/response.py transient mode --length 100 --width 10 --young 200000 --density 8e-9 --velocity 1000 --elements 16 --samples 80
python skills/calculix-assistant/scripts/response.py friction sliding --width 10 --height 10 --young 200000 --gap 0.022 --stroke 0.05 --penalty 100000 --mu 0.2 --stick 100000 --slide 0.01
python skills/calculix-assistant/scripts/response.py stretch extension --length 100 --width 10 --young 200000 --strain 0.2 --elements 8
python skills/calculix-assistant/scripts/response.py frequency axial --length 100 --width 10 --young 200000 --density 8e-9 --elements 16
python skills/calculix-assistant/scripts/response.py buckling column --length 500 --width 10 --height 12 --young 200000 --elements 16
```

既定は入力と理論値の生成です。計算するには新しい出力先で `--execute` を加えます。接触は隙間と押込量をmm、ペナルティ剛性をMPa/mmで指定し、再開口までの反力を照合します。過渡応答は密度をt/mm³、初速をmm/sで指定し、固定自由棒の縦振動を1周期計算します。Linuxでは[3例題の一括実行](EXECUTION.md)もできます。

摩擦係数と滑り時の反力比、一軸伸長の反力、棒の縦振動数3モード、片持ち柱の線形座屈荷重2方向をそれぞれ照合します。[モデルの仮定・引数と許容値](skills/calculix-assistant/SKILL.md)も確認してください。

**接触と過渡の再開**　上の `contact` と `transient` では、連続計算に加え、出力先だけを変えた同条件で `--execute --stop-at-checkpoint` を指定します。接触では最大押込み、過渡では半周期（偶数分割）で停止します。`restart_ready` が真なら、さらに別の出力先で `--execute --restart-from 前半の出力先` を指定します。再開後の `history.csv` は前半を含みます。時刻を合わせて連続計算と比較してください。

**PyVista連携**　PyVistaのあるPython環境で、計算済みの `extension/test.frd` から節点変位・応力を取り出す例です。長形式ASCIIの四面体（4・10節点）、三角柱（6・15節点）、六面体（8・20節点）に対応し、`--frame 10` を省くと全フレームを変換します。ParaViewは使用しません。

~~~sh
python skills/calculix-assistant/scripts/frd_to_pyvista.py extension/test.frd grids --frame 10
python -c "import pyvista as pv; g=pv.read('grids/frame_00010.vtu'); print(g['von_Mises'].max())"
~~~

**弾塑性引張の再開**　以下はWindows PowerShellでの再起動試験です。インストール先に合わせて実行ファイルを指定し、出力には新しいディレクトリ名を使います。

```powershell
$runner = 'skills/calculix-assistant/scripts/run.py'
$ccx = 'C:\PrePoMax v2.6.0\Solver\ccx_dynamic.exe'
$model = @('--length',100,'--width',10,'--height',10,'--force',30000,'--young',200000,'--poisson',0.3,'--yield-stress',250,'--hardening',10000,'--elements',8)
python $runner continuous @model --ccx $ccx --execute
if ($LASTEXITCODE) { throw 'Check the continuous solution' }
python $runner loaded @model --ccx $ccx --execute --stop-after-load
if ($LASTEXITCODE) { throw 'Check the plastic state before restart' }
python $runner unloaded @model --ccx $ccx --execute --restart-from loaded
```

負荷だけを計算した `loaded` の検証済み保存データから、別の出力先に除荷を再開します。入力条件、実行ファイル、保存データを変更した場合は停止します。信頼できる保存元だけを指定してください。各出力先の `history.csv` と `result.json` で全増分の判定、残留変位と相当塑性ひずみを比較します。[2.20の内部状態欠落](VERIFICATION.md#calculix)で `restart_ready` が偽なら2.22で負荷から計算し直します。

新しく作成する等方性引張の保存用入力には全体座標と同じ材料軸を指定します。再開時の `result.json` で `stress_output` が `dat+frd` なら、DATの積分点応力とFRDの節点応力を取得できます。以前の入力で保存した場合は `dat` となり、応力はDATで確認します。旧形式のまま再開入力へ `*EL FILE` を追加すると、Linux版2.22の一部のビルドで停止します。

### 17. [elmer-fem-assistant](skills/elmer-fem-assistant/SKILL.md)

Elmer FEMの定常熱伝導モデル、格子、解析解を生成。 Python 3.9+ and optional ElmerSolver.

```sh
python skills/elmer-fem-assistant/scripts/run.py heat --length 2 --height 1 --hot 350 --cold 300 --k 10
```

### 18. [su2-assistant](skills/su2-assistant/SKILL.md)

SU2の2D Euler空力解析と離散随伴の設定を作成し履歴を抽出、勾配から設計更新案を作成。 Python 3.9+ and optional SU2 8.x with AD support.

```sh
python skills/su2-assistant/scripts/run.py wing --mesh examples/ring.su2 --wall airfoil --far farfield --mach .3 --aoa 2
python skills/su2-assistant/scripts/design_step.py examples/gradients.csv
```

### 19. [cae-report-generator](skills/cae-report-generator/SKILL.md)

解析結果のJSONを出典と単位付きの技術報告書にまとめる。 Python 3.9+.

```sh
python skills/mesh-quality-inspector/scripts/run.py examples/checkMesh.log > inspection.json
python skills/cae-report-generator/scripts/run.py report.md inspection.json --title Inspection --units SI --note 'Check mesh independence'
```

### 20. [open-cae-orchestrator](skills/open-cae-orchestrator/SKILL.md)

STL・OpenFOAMケース・格子・収束性の点検を連携し報告書を作成。 Python 3.9+ with the sibling inspector and report skills.

```sh
python skills/open-cae-orchestrator/scripts/run.py review --case cavity --mesh examples/checkMesh.log --stl examples/tetrahedron.stl --log examples/steady.log --monitor examples/monitor.csv --window 3 --residual 1e-4 --continuity 1e-5 --span 0.01
```

### 21. [cae-execution-manager](skills/cae-execution-manager/SKILL.md)

[実行環境の準備、計算と再開、N01–N10のコマンド](EXECUTION.md) · Linux x86-64. Preview with `python skills/cae-execution-manager/scripts/run.py examples/batch.json runs/demo`.

### 22. [opencourant-assistant](skills/opencourant-assistant/SKILL.md)

依頼例「OpenCourant で長さ 1 m、10 mm 角の弾性棒に固定端方向の初速 1 m/s を与えてください。100分割で実行し、縦波の到達時刻、自由端変位、エネルギー変動を確認してください」

**入力生成と出力点検**には Python 3.9 以上を使います。1行目で Starter と Engine の入力、理論値を含む `result.json` を生成します。2行目は独立した模擬ログの読み取り例です。

```sh
python skills/opencourant-assistant/scripts/run.py runs/bar-plan --length 1 --side 0.01 --young 2e11 --density 8000 --speed 1 --cells 100
python skills/opencourant-assistant/scripts/inspect_out.py engine examples/opencourant.out
```

**実計算**には [OpenCourant 公式パッケージ](https://opencourant.org/downloads/)を展開し、`--root` に `exec` と `hm_cfg_files` を含むディレクトリを指定してください。`OPENCOURANT_PATH` が設定済みなら `--root` は省略できます。各実行で新しいディレクトリを使います。

```sh
python skills/opencourant-assistant/scripts/run.py runs/bar-100 --execute --root "/path/to/OpenCourant"
python skills/opencourant-assistant/scripts/inspect_out.py starter runs/bar-100/bar_0000.out
python skills/opencourant-assistant/scripts/inspect_out.py engine runs/bar-100/bar_0001.out
python skills/cae-report-generator/scripts/run.py runs/bar-100/report.md runs/bar-100/result.json --title OpenCourant --units SI
```

入力は m、Pa、kg/m³、m/s です。実計算の時刻歴は `barT01.csv`、理論値・計算値・相対誤差は `result.json` に出力します。`--tolerance 0.02` は各項目の許容値を2%とする例です。超過した項目は `exceeded` に記録します。[分割数による差と適用範囲](VERIFICATION.md#opencourant)も参照してください。

#### 接触、落下、塑性、破壊と MPI

最初の5行は独立した実計算です。`OPENCOURANT_PATH` を展開先に設定するか、各 `run.py` に `--root` を追加してください。入力だけを確認するときは `--execute` を外し、最後の比較を省きます。

```sh
python skills/opencourant-assistant/scripts/run.py runs/wall --case contact --speed 1 --execute
python skills/opencourant-assistant/scripts/run.py runs/fall --case drop --height 0.01 --execute
python skills/opencourant-assistant/scripts/run.py runs/tension --case plastic --strain .02 --execute
python skills/opencourant-assistant/scripts/run.py runs/rupture --case failure --strain .02 --failure-strain .01 --execute
python skills/opencourant-assistant/scripts/run.py runs/fall-mpi --case drop --height 0.01 --ranks 2 --execute
python skills/opencourant-assistant/scripts/compare_mpi.py runs/fall runs/fall-mpi
```

初速を与える `contact` と、静止状態から重力を加える `drop` を使い分けます。落下の例では `runs/fall/dropT01.csv` に時刻歴が残ります。5行目で同じ高さからの落下を MPI 2ランクで実行し、最後の行で直列との時刻歴の差を調べます。比較だけならソルバーは不要です。

`plastic` は単軸引張です。`failure` には破壊則を適用しない対照試験片が含まれます。`--strain` は公称ひずみ、`--failure-strain` は限界相当塑性ひずみです。既定値は動作確認用です。[各モデルの入力範囲・比較式・MPI 環境](skills/opencourant-assistant/references/benchmarks.md)を参照してください。

#### 入力点検、監視と再開

次の最初の2行はソルバーを起動しません。前半を保存した後は、再開前の確認と後半の実行を分けられます。実計算には `OPENCOURANT_PATH` を設定します。

```sh
python skills/opencourant-assistant/scripts/case.py runs/bar-plan/bar_0000.rad
python skills/opencourant-assistant/scripts/inspect_out.py engine examples/opencourant.out --csv runs/cycles.csv
python skills/opencourant-assistant/scripts/run.py runs/half --case contact --ranks 2 --checkpoint --execute
python skills/opencourant-assistant/scripts/resume.py runs/half
python skills/opencourant-assistant/scripts/resume.py runs/half runs/restored --execute
```

既存デッキの対応範囲、時間刻み・エネルギー誤差の警告、分割数を変えた比較は[運用手順](skills/opencourant-assistant/references/operations.md)にまとめました。[一括実行の例](EXECUTION.md#opencourant)では7件の実計算を監視し、ジョブごとの報告書を作ります。

**接触・塑性変形・破壊を伴う落下**では、高さ100 mmから試験片を剛体床へ落とし、破壊則だけを変えた2通りを比較します。最初の行は内蔵の試験片を使います。2、3行目は手元の単一ソリッドの STEP を使う場合の例です。実計算には `OPENCOURANT_PATH` を設定してください。

```sh
python skills/opencourant-assistant/scripts/drop_test.py runs/pair --execute
python skills/opencourant-assistant/scripts/volume_mesh.py plate.step runs/mesh --size-m .006
python skills/opencourant-assistant/scripts/drop_test.py runs/plate --mesh runs/mesh/mesh.json --approach .0005 --post-time .0015 --frames 20 --execute
```

[メッシュ生成](skills/opencourant-assistant/references/mesh.md)には Gmsh の Python パッケージが必要です。三角形で閉じた STL なら単位も指定します（例 `--stl-unit mm`）。3行目は最後の0.5 mmを数値計算し、そこまでの自由落下は式から求めます。[材料の仮定と照合方法](skills/opencourant-assistant/references/drop.md)も確認してください。

**ParaView での確認**には、対照と破壊ありの各フォルダーから `vtk/impact.vtk.series` を開きます。現象別の5例題で[時系列データ](skills/opencourant-assistant/references/visualization.md)を作る例は次のとおりです。

```sh
python skills/opencourant-assistant/scripts/run.py runs/coupon-input --case failure
python skills/opencourant-assistant/scripts/visualize.py runs/coupon-input runs/coupon-fields --frames 48 --execute
```

**複数の保存点からの復旧**は現象別の5例題と、入力点検に対応する既存デッキで使えます。次の例では4区間のうち3区間を計算し、[再利用できる保存点](skills/opencourant-assistant/references/recovery.md)を表示します。4行目は同じランク数でスレッド数を変える例、最後の行は元の入力を4ランクに再分割し、時刻0から計算し直す例です。

```sh
python skills/opencourant-assistant/scripts/run.py runs/rod --case bar --ranks 2
python skills/opencourant-assistant/scripts/recovery.py runs/rod runs/saved --segments 4 --until 3 --execute
python skills/opencourant-assistant/scripts/recovery.py runs/saved
python skills/opencourant-assistant/scripts/recovery.py runs/saved runs/continued --threads 2 --execute
python skills/opencourant-assistant/scripts/recovery.py runs/saved runs/recomputed --ranks 4 --execute
```

ランク数を変える際、同じ入力・区間で変更先のランク数の保存点を用意済みなら `--target-prefix` で指定できます。元のランク数の保存状態を直接変換する機能はありません。

**STEP 組立品の落下と可視化**では、面を共有して接合する2部品を例にします。部品同士の滑り・剥離は表現しません。4行目で破壊ありの計算を4区間に分けて再実行し、連続計算の履歴と削除要素を照合します。対照も同様に `failure` を `control` に置き換え、別の出力先で実行します。

```sh
python skills/opencourant-assistant/scripts/volume_mesh.py pair.step runs/stacked --assembly bonded --size-m .01
python skills/opencourant-assistant/scripts/drop_test.py runs/assembly --mesh runs/stacked/mesh.json --approach .0005 --frames 8 --failure-strain .025 --execute
pvpython skills/opencourant-assistant/scripts/paraview_series.py runs/assembly/failure/vtk/impact.vtk.series runs/view --field mises
python skills/opencourant-assistant/scripts/recovery.py runs/assembly/failure/impact_0000.rad runs/split --continuous runs/assembly/failure --vtk --execute
```

ParaView で `runs/view/view.pvsm` を開くと時刻を切り替えられます。要素削除のある既存デッキの復旧では `review` が返るため、元の破壊則と削除位置を確認してください。

材料を実測に合わせる場合は[公開引張試験での同定と独立照合](skills/opencourant-assistant/references/calibration.md)を参照してください。[分割依存性の比較](skills/opencourant-assistant/references/drop.md)には同じ条件で要素分割を変えた3件以上の落下試験を使います。
