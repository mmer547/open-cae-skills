# Open CAE Skills

[N11–N20 計算復旧・資源監視・並列数変更・周期統計・境界層・非定常解析](OPERATIONS.md)

オープンソースCAEの作業を支援する、個別に導入できるAIエージェント用スキル集です。

## OpenCourant で衝撃と材料応答を検証する

[第22弾の使い方](GUIDE.md#22-opencourant-assistant) · [スキル定義](skills/opencourant-assistant/SKILL.md) · [Windows・Linux での検証結果](VERIFICATION.md#opencourant)

[落下試験](skills/opencourant-assistant/references/drop.md)では接触・塑性変形・破壊を同時に扱い、破壊則の有無を比較します。[STEP・STL から六面体を生成](skills/opencourant-assistant/references/mesh.md)し、[変形、応力、塑性ひずみ、要素の状態を ParaView で表示](skills/opencourant-assistant/references/visualization.md)できます。

STEP 組立品は部品間の面を共有して接合できます。[引張試験からの材料同定](skills/opencourant-assistant/references/calibration.md)では別の試験片で計算と実測を比較します。落下試験では分割依存性を比較でき、[複数の保存点からの復旧](skills/opencourant-assistant/references/recovery.md)は5例題と対応形式の既存入力で使えます。以下の入力生成と模擬ログの点検には Python 3.9 以上の標準ライブラリを使います。

[既存デッキの点検・途中再開・分割数の比較](skills/opencourant-assistant/references/operations.md) · [一括実行と監視](EXECUTION.md#opencourant) · [OpenFOAM と共通の作業と対応範囲](VERIFICATION.md#opencourant-operations)

```sh
python skills/opencourant-assistant/scripts/run.py runs/bar-input
python skills/opencourant-assistant/scripts/run.py runs/drop-input --case drop --height 0.01
python skills/opencourant-assistant/scripts/drop_test.py runs/paired-input
python skills/opencourant-assistant/scripts/inspect_out.py engine examples/opencourant.out
```

## 計算実行 / CAE Execution Manager

[第21弾の使い方とN01–N10の実装記録](EXECUTION.md) · [スキル定義](skills/cae-execution-manager/SKILL.md)

OpenFOAMの格子生成、並列計算、監視、再試行、再開、結果報告を連携します。OpenCourant、CalculiX、Elmer、SU2の例題も同じ一覧に指定できます。全体を取得し、Linuxで次のコマンドを使うと計算を開始せずにソルバー選択を確認できます。

```bash
python skills/cae-execution-manager/scripts/run.py examples/batch.json runs/demo
```

## 拡張機能 / Extended workflows

[11件の実装と実計算の再現手順](benchmarks/README.md) · [次の開発候補](BACKLOG.md)

第1〜20弾に、STL交差検査、格子不良の可視化、時系列統計、不等細分化比GCI、y⁺からの格子提案、複数部品の干渉検出、代理モデル、離散随伴の設計更新、点検の途中再開などを追加しました。外部ツールが必要な機能は各 SKILL.md と検証記録を参照してください。

The extended suite includes reproducible solver checks for OpenFOAM 1912 and 2412, CalculiX 2.20, Elmer 26.2 and SU2 8.3.0. Read the [benchmark guide](benchmarks/README.md) for the tested cases, error gates and limitations. The basic commands below remain available.

## スキル一覧 / Catalog

手元の入力データを対象に個別のスキルを選べます。第20弾の統合点検と第21弾の計算実行はリポジトリ全体を使います。各スキルは対応するモデルや実行環境を限定しています。

[実行例 / Recipes](GUIDE.md) · [検証範囲 / Verification](VERIFICATION.md) · [開発案 / Backlog](BACKLOG.md)

| # | Skill | 用途 | Scope |
| --- | --- | --- | --- |
| 1 | [openfoam-case-inspector](skills/openfoam-case-inspector/SKILL.md) | ケースとログの点検 | Inspect layout and residuals. |
| 2 | [stl-geometry-inspector](skills/stl-geometry-inspector/SKILL.md) | STLの形状点検 | Check dimensions and topology. |
| 3 | [mesh-quality-inspector](skills/mesh-quality-inspector/SKILL.md) | OpenFOAM checkMesh ログを読み、格子品質と指定上限を点検 | Review the latest checkMesh section for failed checks, skewness and non-orthogonality. |
| 4 | [cfd-convergence-analyzer](skills/cfd-convergence-analyzer/SKILL.md) | 定常計算の残差・連続誤差・監視量の安定性を評価 | Screen a steady run using the last consecutive steps in a solver log and a monitored quantity CSV. |
| 5 | [cfd-verification](skills/cfd-verification/SKILL.md) | 3格子の結果から観測精度次数・Richardson外挿・GCIを算出 | Estimate grid convergence for three monotonically converging solutions at a constant refinement ratio. |
| 6 | [stl-geometry-repair](skills/stl-geometry-repair/SKILL.md) | STLの重複面・退化面を除去し、面の向きと小さな穴を修復 | Repair triangle soups on a copy and report before and after metrics. |
| 7 | [gmsh-mesh-generator](skills/gmsh-mesh-generator/SKILL.md) | Gmshで直方体またはSTEPソリッドの四面体格子を生成 | Generate a 3D MSH mesh with volume and surface physical groups from a box or STEP model. |
| 8 | [snappyhexmesh-assistant](skills/snappyhexmesh-assistant/SKILL.md) | 外部流れのsnappyHexMeshDictを生成し、表面の細分化レベルを推定 | Size surface refinement and write an OpenCFD snappyHexMeshDict for a single closed surface. |
| 9 | [paraview-postprocessor](skills/paraview-postprocessor/SKILL.md) | ParaViewで断面・コンター・流線を作成しデータを出力 | Use pvpython to extract a plane, isosurface or streamlines and export data with optional PNG. |
| 10 | [openfoam-case-generator](skills/openfoam-case-generator/SKILL.md) | 2次元ふた駆動キャビティのOpenFOAMケースを生成 | Generate a transient laminar lid-driven cavity for OpenCFD icoFoam. |
| 11 | [openfoam-solver-assistant](skills/openfoam-solver-assistant/SKILL.md) | OpenFOAMのソルバー選択、段階実行、異常診断 | Plan or run a trusted classic OpenFOAM case and diagnose common log failures. |
| 12 | [cfd-boundary-designer](skills/cfd-boundary-designer/SKILL.md) | Reynolds数、乱流流入値、目標y+から第一層厚さを設計 | Estimate inlet turbulence and first layer thickness from a prescribed skin friction coefficient. |
| 13 | [cae-parameter-study](skills/cae-parameter-study/SKILL.md) | CAEの全因子実験とラテン超方格サンプリングの計画表を作成 | Write reproducible full factorial or Latin hypercube design tables. |
| 14 | [cae-optimization](skills/cae-optimization/SKILL.md) | 設計候補を制約条件で絞り込み、複数目的のPareto解と次の形状候補を探索 | Rank measured designs by Pareto dominance and suggest midpoint refinements. |
| 15 | [freecad-parametric-designer](skills/freecad-parametric-designer/SKILL.md) | FreeCADで寸法指定の有孔・無孔プレートをソリッド化してSTEP出力 | Create a parametric plate with an optional central through-hole and verify a STEP round trip. |
| 16 | [calculix-assistant](skills/calculix-assistant/SKILL.md) | INP診断、弾塑性・接触・過渡の再開、摩擦・大変形・固有値・座屈、FRDのPyVista変換 | Inspect INP, verify structural benchmarks and restarts, and export FRD to PyVista. |
| 17 | [elmer-fem-assistant](skills/elmer-fem-assistant/SKILL.md) | Elmer FEMの定常熱伝導モデル、格子、解析解を生成 | Build a 2D Elmer heat conduction benchmark with four triangular elements and fixed edge temperatures. |
| 18 | [su2-assistant](skills/su2-assistant/SKILL.md) | SU2の2D Euler空力解析と離散随伴の設定を作成し履歴を抽出、勾配から設計更新案を作成 | Generate a SU2 inviscid airfoil configuration and a discrete adjoint restart configuration for drag. |
| 19 | [cae-report-generator](skills/cae-report-generator/SKILL.md) | 解析結果のJSONを出典と単位付きの技術報告書にまとめる | Generate a traceable Markdown report from one or more JSON outputs. |
| 20 | [open-cae-orchestrator](skills/open-cae-orchestrator/SKILL.md) | STL・OpenFOAMケース・格子・収束性の点検を連携し報告書を作成 | Coordinate inspection stages, record a manifest and build a Markdown report from local results. |
| 21 | [cae-execution-manager](skills/cae-execution-manager/SKILL.md) | 格子生成、並列計算、監視、再開、報告 | Plan, run and review supported CAE batches. |
| 22 | [opencourant-assistant](skills/opencourant-assistant/SKILL.md) | 六面体メッシュの生成、弾性波・接触・塑性・破壊を伴う落下の検証、MPI、復旧と可視化 | Mesh a solid, compare drop tests with and without failure, recover benchmarks and export VTK fields. |

## まず試す / Quick start

Python 3.9+ で外部ソルバーなしに、サンプルの形状・格子ログ・定常収束性をまとめて点検できます。

```sh
python skills/open-cae-orchestrator/scripts/run.py review --stl examples/tetrahedron.stl --mesh examples/checkMesh.log --log examples/steady.log --monitor examples/monitor.csv --window 3 --residual 1e-4 --continuity 1e-5 --span 0.01
```

Open review/report.md for the report and review/manifest.json for the stage results. These synthetic data illustrate file formats. The thresholds are examples. Select project-specific acceptance criteria. Use a new directory on each run.

スキルを単独で使うには必要なフォルダをそのままコピーしてください。第6・7弾は各フォルダの requirements.txt、第9弾は pvpython、第15弾は FreeCAD の Python モジュールが必要です。計算実行は信頼できる作業用コピーでのみ行います。第11・16・17・18・21・22弾の外部計算は --execute の明示が必要です。

## STL Geometry Inspector · v0.2.0

[スキル本体](skills/stl-geometry-inspector/SKILL.md) は ASCII・バイナリ STL を読み取り、XYZ 寸法、表面積、開いた辺、非多様体辺、重複面、面積ゼロの面、隣接面の向きの不一致を JSON で報告します。Python 3.9 以上の標準ライブラリで動作し、元ファイルは変更しません。

導入時は skills/stl-geometry-inspector をフォルダごとコピーしてください。依頼例「この STL は mm 単位の閉じた部品です。格子生成前に寸法と開いた辺を確認してください」

```sh
python skills/stl-geometry-inspector/scripts/inspect_stl.py examples/tetrahedron.stl --strict
```

[四面体の例](examples/tetrahedron.stl) は XYZ 各 1、表面積約 2.366025、指摘 0 件です。単位は未指定なら不明です。--unit mm は表示指定で、座標変換はしません。頂点は完全一致で判定し、重複面と面積ゼロの面を除いて辺を集計します。開いた辺は意図的な境界の場合もあります。自己交差や閉じた殻全体の裏返りは判定しません。

## OpenFOAM Case Inspector · v0.1.0

[スキル本体](skills/openfoam-case-inspector/SKILL.md) は、計算前のファイル確認と計算後のログ調査を支援します。Python 3.9 以上の標準ライブラリだけで動きます。OpenFOAM のインストールは不要です。

1. リポジトリをダウンロードし、skills/openfoam-case-inspector ディレクトリを丸ごと利用するエージェントのスキルフォルダへコピーします。
2. 例「このケースで不足している辞書を調べ、ログの残差を同一時刻の内部反復も含めて CSV にしてください」
3. コマンドだけで試す場合はリポジトリ直下で以下を実行します。

```sh
python skills/openfoam-case-inspector/scripts/inspect_cfd.py log examples/solver.log --csv residuals.csv
python skills/openfoam-case-inspector/scripts/inspect_cfd.py cases path/to/cases
python -m unittest discover -s tests -v
```

付属の模擬ログでは Ux が1件、p が2件です。既存の CSV は上書きしません。標準的な単一領域構成と平文ログが対象です。辞書の構文検証、ソルバー実行、収束の自動判定は行いません。

## English

**[STL Geometry Inspector](skills/stl-geometry-inspector)** reads ASCII and binary
STL and reports XYZ spans, area, boundary and non-manifold edges, duplicate
and zero-area faces, and local winding conflicts. Copy its complete folder
or use the command above. The tetrahedron has unit spans and area 2.366025.
Units are labels only. Vertices match exactly. The check cannot rule out
self-intersections or globally reversed shells. With --strict, findings
return exit code 1. Input errors return 2.

**OpenFOAM Case Inspector**

Copy the entire
[openfoam-case-inspector](skills/openfoam-case-inspector) directory into your
agent's skills folder or run the commands above with Python 3.9+.
Replace path/to/cases with your case directory. The synthetic log yields one
Ux record and two pressure records. Choose a new CSV filename for each export.

The inspector checks conventional single-region layouts and extracts linear
solver residuals and selected events from plain-text logs. It does not parse
dictionary syntax, run OpenFOAM or certify convergence.

## Development

Keep each skill under skills/ with its own SKILL.md and scripts. Add small
synthetic examples and regression tests. Do not commit private case data.

Related project: [CFD Agent Toolkit](https://github.com/mmer547/cfd-agent-toolkit).
This standalone inspector does not require its Windows/WSL controller.

[MIT License](LICENSE)
