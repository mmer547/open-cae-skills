# Open CAE Skills

オープンソースCAEの作業を支援する、個別に導入できるAIエージェント用スキル集です。

| Skill | 用途 / Purpose |
| --- | --- |
| [STL Geometry Inspector](skills/stl-geometry-inspector) | 形状の事前点検 / Surface checks before meshing |
| [OpenFOAM Case Inspector](skills/openfoam-case-inspector) | ケースとログの点検 / Case layout and residuals |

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
