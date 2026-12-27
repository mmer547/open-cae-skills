---
name: calculix-assistant
description: CalculiX（ccx）の既存INPの点検、計算異常の診断、多要素引張、弾塑性再起動、接触、縦振動の過渡応答を支援する。Use for CalculiX INP checks, solver diagnostics and structural benchmarks.
license: MIT
---

# CalculiX Assistant

Python 3.9以上。既存入力の点検と例題の生成・検証を分けて扱う。

## 既存INPの点検と異常診断

まず次のコマンドで点検する。ログや進捗ファイルがなければ該当オプションを省く。元ファイルを編集せず、ccxも起動しない。

~~~sh
python scripts/inspect_inp.py model.inp --log solver.log --sta model.sta
~~~

- JSON の issues をファイル名・行番号とともに報告する。最初の原因候補と後続のエラーを分け、修正案と再確認の方法を示す。再試行数、最後の成功増分と時刻を確認する。反復途中の未収束や再試行だけで失敗と判断しない。
- screened は対応範囲で指摘なし。review は警告や未対応項目、invalid は入力やログでエラーを検出した状態。指摘ありは終了コード1、読み取り失敗等は2。表示は先頭100件。異常終了時はログの該当行の前後も読む。
- UTF-8 の主ファイルを基準に配下の相対パスの *INCLUDE を展開する（計32 MiB、512ファイル、深さ16まで）。節点・要素・集合の参照、主要な材料値、断面・接触面・荷重の参照、ステップ構成を部分検査する。再開入力の外部状態、未知のキーワード、単位の整合、要素品質、拘束の過不足、計算の妥当性は別途確認する。

## 入力と実行

このスキルのディレクトリから実行する。出力先は毎回新規とする。単位は mm、N、MPa、s、t。以下は検証用の仮想材料で、実部品の物性には転用しない。

```sh
python scripts/run.py elastic --length 100 --width 10 --height 5 --force 1000 --young 210000 --poisson .3
python scripts/run.py cycle --length 100 --width 10 --height 10 --force 30000 --young 200000 --poisson .3 --yield-stress 250 --hardening 10000 --elements 8
python scripts/response.py contact press --width 10 --height 10 --young 200000 --gap 0.022 --stroke 0.05 --penalty 100000
python scripts/response.py transient mode --length 100 --width 10 --young 200000 --density 8e-9 --velocity 1000 --elements 16 --samples 80
```

標準動作では `test.inp` と理論値を含む `result.json` を作る。計算を依頼された場合だけ `--execute` を加える。信頼できる実行ファイルがPATHにないときは `--ccx "実行ファイルのパス"` で指定する。

## 一軸引張

- 軸方向に1〜100要素（既定1）。端面4節点に引張力を等分し、横収縮を許す。弾性は1ステップ。軸応力は σ = F/(幅×高さ)、変位は Lσ/E。
- 弾塑性は両方の材料引数を指定する。初期降伏応力 Y と硬化係数 H は MPa。H は応力を**塑性ひずみ**で微分した値。全ひずみの接線係数とは異なる。微小変形を想定し、この例題では降伏超過かつ最大軸ひずみ1%以下に限定する。
- 等方硬化の負荷で εp = (σmax − Y)/H、最大変位は L(σmax/E + εp)。荷重をゼロまで戻すと残留変位は Lεp。各ステップの長さ1は静解析の荷重パラメータで、実時間ではない。

## 弾塑性の再開

同じ弾塑性引数と同じ実行ファイルで、出力先だけを替えて比較する。

1. `--execute` で連続計算する。
2. `--execute --stop-after-load` で負荷のみを別途計算する。`restart_ready` が真であり、`checkpoint.json` と `test.rout` があることを確認する。
3. `--execute --restart-from 負荷の出力先` で除荷する。信頼できる前段の出力だけを使う。入力、保存データ、実行ファイルのハッシュを照合し、新規出力先へ `test.rin` としてコピーする。増分途中の復元は扱わない。

全要素の各8積分点の内部状態を検査する。検証済みの保存形式はリトルエンディアン、4バイトのレコード長、倍精度、積分点あたり13変数。標準2.20ではこの非接触例で内部状態が保存されない。`restart_state` が不合格ならそのファイルは再利用せず、連続計算を使うか、検証済みの2.22で負荷から計算する。除荷後の変位・PEEQと連続計算の結果を比較する。

## 接触と過渡応答

- `contact` は正方形断面の2ブロック（各1要素、高さh、ν=0）の面同士を接触させる。初期間隔の半分まで接近して初期化し、最大押込量まで進めて戻す。押込量d、初期間隔g、ペナルティ剛性K [MPa/mm] に対する圧力は max(0,d−g)/(2h/E+1/K)。負の隙間はペナルティ法の食い込み。反力の釣り合い、最大反力、再開口を確認する。
- `transient` は正方形断面の固定自由棒（ν=0、減衰なし）。密度は **t/mm³**、先端の初速は mm/s。軸方向に正弦分布の初速を与え、陰解法で1周期を20〜400分割する。理論周期は 4L/√(E/ρ)。先端変位と速度の誤差を各理論振幅で割り、全時刻・全先端節点で各1%以内を要求する。粗い分割で不合格なら時間刻みと要素数を別々に変えて比較する。

## 判定

`result.json` の `executed`、`status`、`failed_fields`、`observed` と `history.csv` を確認する。引張ではU1、SXX、弾塑性時のPEEQを全点で照合する。時間列は過渡応答のみ秒。終了コード1は数値または再開データの要確認、2は入力・実行・出力形式の異常。異常時は `solver.log`、`test.sta`、`test.dat` を確認する。
