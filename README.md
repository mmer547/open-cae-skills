# Open CAE Skills

オープンソースCAEの作業を支援する、個別に導入できるAIエージェント用スキル集です。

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

A collection of independent agent skills for open-source CAE. Copy the entire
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
