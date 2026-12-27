---
name: calculix-assistant
description: CalculiX（ccx）で単一C3D8要素の弾性引張、等方硬化材の弾塑性負荷・除荷を生成し、変位・応力・塑性ひずみと再起動結果を検証する。Use for uniaxial benchmark decks and load-step restart checks.
license: MIT
---

# CalculiX Assistant

Python 3.9以上。単一の直方体を対象に、長手方向の引張力を端面4節点に等分する。横収縮は拘束しない。任意の既存INP、接触、大変形、動解析は対象外。

## 入力と実行

このスキルのディレクトリから実行する。出力先は毎回新規とする。単位は mm、N、MPa。以下は検証用の仮想材料で、実部品の物性には転用しない。

```sh
python scripts/run.py elastic --length 100 --width 10 --height 5 --force 1000 --young 210000 --poisson .3
python scripts/run.py cycle --length 100 --width 10 --height 10 --force 30000 --young 200000 --poisson .3 --yield-stress 250 --hardening 10000
```

標準動作では `test.inp` と理論値を含む `result.json` を作る。計算を依頼された場合だけ `--execute` を加える。信頼できる実行ファイルがPATHにないときは `--ccx "実行ファイルのパス"` で指定する。

- 弾性は1ステップ。軸応力は σ = F/(幅×高さ)、変位は Lσ/E。
- 弾塑性は両方の材料引数を指定する。初期降伏応力 Y と硬化係数 H は MPa。H は応力を**塑性ひずみ**で微分した値。全ひずみの接線係数とは異なる。微小変形を想定し、この例題では降伏超過かつ最大軸ひずみ1%以下に限定する。
- 等方硬化の負荷で εp = (σmax − Y)/H、最大変位は L(σmax/E + εp)。荷重をゼロまで戻すと残留変位は Lεp。各ステップの長さ1は静解析の荷重パラメータで、実時間ではない。

## 再開と判定

同じ弾塑性引数と同じ実行ファイルで、出力先だけを替えて比較する。

1. `--execute` で連続計算する。
2. `--execute --stop-after-load` で負荷のみを別途計算する。合格したときに `checkpoint.json` と `test.rout` を確認する。
3. `--execute --restart-from 負荷の出力先` で除荷する。信頼できる前段の出力だけを使う。入力、保存データ、実行ファイルのハッシュを照合し、新規出力先へ `test.rin` としてコピーする。増分途中の復元は扱わない。

`result.json` の `executed`、`status`、`failed_fields`、`observed` を確認する。各増分の `history.csv` は右端4節点のU1、8積分点のSXXと弾塑性時のPEEQについて、平均・理論値・最大絶対誤差を示す。全点を個別に照合する。終了コード1は数値不一致、2は入力・実行・出力形式の異常。異常時は `solver.log`、`test.sta`、`test.dat` を確認する。

**再開結果は連続計算とも比較する。** Linux版2.20で上記例の再開後に残留変位が0.20 mmとなった例がある。連続計算の0.50 mmと一致しない場合は採用せず、相当塑性ひずみ、版、各実行の判定を報告する。
