---
name: calculix-assistant
description: CalculiX（ccx）の部品・組立INPのメッシュ点検と異常診断、DATの集合別応力・節点力集計、弾塑性・接触・過渡応答の再開、摩擦、大変形、固有値・座屈の検証とFRDのPyVista変換に使う。Use for CalculiX mesh checks, stress and reaction summaries, restarts and structural benchmarks.
license: MIT
---

# CalculiX Assistant

Python 3.9以上。このスキルのディレクトリから実行する。既存入力の点検と例題の生成・検証を分けて扱う。

## 既存INPの点検と異常診断

まず次のコマンドで点検する。ログや進捗ファイルがなければ該当オプションを省く。元ファイルを編集せず、ccxも起動しない。

~~~sh
python scripts/inspect_inp.py model.inp --log solver.log --sta model.sta
~~~

- JSON の issues をファイル名・行番号とともに報告する。最初の原因候補と後続のエラーを分け、修正案と再確認の方法を示す。再試行数、最後の成功増分と時刻を確認する。反復途中の未収束や再試行だけで失敗と判断しない。
- screened は対応範囲で指摘なし。review は警告や未対応項目、invalid は入力やログでエラーを検出した状態。指摘ありは終了コード1、読み取り失敗等は2。表示は先頭100件。異常終了時はログの該当行の前後も読む。
- UTF-8 の主ファイルを基準に配下の相対パスの `*INCLUDE` を展開する（計32 MiB、512ファイル、深さ16まで）。節点・要素・集合、材料、材料方向名、接触面、荷重の参照とステップ構成を部分検査する。ソリッド要素では `*SOLID SECTION` の割り当て漏れを調べる。集合を解決できない場合は先に参照先を直す。
- C3D4 は符号付き体積、C3D8・C3D8R・C3D8I は中心と8点のヤコビ行列式で退化や反転を調べる。C3D10 は頂点だけで判定するため警告に留める。全域の要素品質、中間節点の曲がり、局所座標の変換、拘束の過不足、単位、再開時の外部状態は別途確認する。

## 部品・組立の応力と節点力

既存の DAT を次のように集計する。集合の指定は繰り返し可能。省略すると出力済みの全応力表・節点力表を対象とする。JSON を標準出力に表示し、`--csv` で新規ファイルにも保存する。

~~~sh
python scripts/summarize_dat.py model.dat --elset STRIP_A --elset STRIP_B --nset FIXED --nset DRIVEN --csv loads.csv
~~~

- 要素集合ごとに `*EL PRINT` の S から各積分点のミーゼス応力を計算する。時刻ごとの最大値、要素番号、積分点番号を報告する。同値は先頭の点。材料境界で節点応力が平均化されることがあるため、部品別の値は DAT で確認する。
- 節点集合ごとに `*NODE PRINT` の RF を成分別に加算する。全節点で共通の座標系を使う（`GLOBAL=YES` を推奨）。`TOTALS=YES` の合計行と各節点の和を照合し、`TOTALS=ONLY` なら合計行を使う。集合どうしの重複節点は除外しない。RF には節点・分布荷重も含まれる。拘束・荷重・多点拘束を確認してから反力として解釈する。
- 単位は入力と同じ。時刻は静解析では荷重パラメータ。DAT にステップ・増分の記載がなければ空欄。固定メッシュの実数出力を想定し、重複や同じ集合内の出力点の変化を検出すると停止する。出力されなかった時刻や初回から欠けている点は判定できない。集計前にログ、STA、出力範囲と頻度を確認する。

## 入力と実行

出力先は毎回新規とする。単位は mm、N、MPa、s、t。以下は検証用の仮想材料で、実部品の物性には転用しない。

```sh
python scripts/run.py elastic --length 100 --width 10 --height 5 --force 1000 --young 210000 --poisson .3
python scripts/run.py cycle --length 100 --width 10 --height 10 --force 30000 --young 200000 --poisson .3 --yield-stress 250 --hardening 10000 --elements 8
python scripts/response.py contact press --width 10 --height 10 --young 200000 --gap 0.022 --stroke 0.05 --penalty 100000
python scripts/response.py transient mode --length 100 --width 10 --young 200000 --density 8e-9 --velocity 1000 --elements 16 --samples 80
python scripts/response.py friction sliding --width 10 --height 10 --young 200000 --gap 0.022 --stroke 0.05 --penalty 100000 --mu 0.2 --stick 100000 --slide 0.01
python scripts/response.py stretch extension --length 100 --width 10 --young 200000 --strain 0.2 --elements 8
python scripts/response.py frequency axial --length 100 --width 10 --young 200000 --density 8e-9 --elements 16
python scripts/response.py buckling column --length 500 --width 10 --height 12 --young 200000 --elements 16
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

新規の等方性引張の保存用入力は、全体座標と一致する材料軸を明示する。これにより Linux 2.22 の再開時の異常終了を避け、負荷・除荷とも FRD に変位と応力を出力する（`stress_output=dat+frd`）。旧形式の保存用入力と完全に一致する場合、除荷の FRD は変位のみ、応力と PEEQ は DAT で確認する（`stress_output=dat`）。既存の保存ファイルを編集しない。実部品の材料軸は材質と物理条件に応じて決める。

## 接触と過渡応答

- `contact` は正方形断面の2ブロック（各1要素、高さh、ν=0）の面同士を接触させる。初期間隔の半分まで接近して初期化し、最大押込量まで進めて戻す。押込量d、初期間隔g、ペナルティ剛性K [MPa/mm] に対する圧力は max(0,d−g)/(2h/E+1/K)。負の隙間はペナルティ法の食い込み。反力の釣り合い、最大反力、再開口を確認する。
- `transient` は正方形断面の固定自由棒（ν=0、減衰なし）。密度は **t/mm³**、先端の初速は mm/s。軸方向に正弦分布の初速を与え、陰解法で1周期を20〜400分割する。理論周期は 4L/√(E/ρ)。先端変位と速度の誤差を各理論振幅で割り、全時刻・全先端節点で各1%以内を要求する。粗い分割で不合格なら時間刻みと要素数を別々に変えて比較する。

### 接触と過渡応答の再開

上記の `contact` または `transient` の例を同じ実行ファイル・条件で3回実行する。各回の出力先を変える。

1. `--execute` で連続計算する。
2. `--execute --stop-at-checkpoint` で最大押込み時（ステップ2）または半周期（ステップ1、偶数分割のみ）まで計算し、`restart_ready` を確認する。
3. `--execute --restart-from 前半の出力先` で信頼できる保存元から再開する。入力・ソルバー・rout・sta・dat のハッシュを確認し、新しいディレクトリで後半を解く。履歴CSVは前半を再読して全区間を収録する。生の解析結果は前半と後半で別ファイルになる。

時刻列で連続計算と突き合わせ、接触は反力と隙間、過渡は先端変位と速度を全増分で確認する。過渡の再開時はステップ番号と増分番号が変わる。任意増分・任意INP・摩擦ありの再開は対象外。

## 摩擦と大変形

- `friction` は接触圧をかけた後、上ブロックの全節点を横移動させる。摩擦係数μ、固着剛性k（MPa/mm）、移動量x（mm）、面積A、圧力pで接線力は A min(kx,μp)。移動量は滑り開始量μp/kを超え、幅の0.2%以内とする。法線力・接線力の誤差は各基準最大値の0.5%以内、最後の接線力と法線力の比はμの0.5%以内を確認する。
- `stretch` は NLGEOM を有効にした一軸伸長。ν=0、St. Venant–Kirchhoff 材、工学ひずみ1〜50%。伸長比λ、初期断面積Aで端面反力は AEλ(λ²−1)/2。各増分で荷重と伸びを照合する。

## 固有振動と線形座屈

- `frequency` は横変位を拘束した固定自由棒の縦振動。最初の3モードを (2n−1)√(E/ρ)/(4L) と照合する。出力の Hz と rad/s を区別する。
- `buckling` は C3D8I の片持ち柱。1 Nの圧縮を4節点に等分し、2方向の一次座屈荷重を π²EI/(4L²) と照合する。長さは高さの30倍以上、高さは幅の1.05〜2倍。座屈係数から求めた理想柱の分岐荷重であり、実物の許容荷重には使えない。
- どちらも8〜100要素。全モードで理論値との相対誤差2%以内を確認し、粗い場合は要素数を増やして比較する。

## FRDをPyVistaで読む

変換に限りPyVistaを導入したPython環境を使う。ParaViewやGUIは不要。次は上記の `stretch` を実行した後の例。

~~~sh
python scripts/frd_to_pyvista.py extension/test.frd grids --frame 10
~~~

~~~python
import pyvista as pv
grid = pv.read("grids/frame_00010.vtu")
print(grid["node_id"][grid["DISP"][:, 0].argmax()], grid["von_Mises"].max())
~~~

フレームは1始まり。省略時は全件を書き出す。`frames.json` の value は静解析では荷重パラメータ、過渡では時刻、固有振動では周波数、座屈では荷重係数。座屈の先頭には係数ゼロの基準状態が入る場合がある。モード形状の振幅は実変位を示さない。

長形式ASCIIの四面体（4・10節点）、三角柱（6・15節点）、六面体（8・20節点）と全節点の DISP・VELO・FORC・STRESS・ERROR・PE・NDTEMP に対応する。元の節点・要素番号を保持する。FRDの要素番号から C3D20 と C3D20R は区別できない。von_Mises は節点応力から計算する。積分点の検証には DAT を使う。メッシュしかない場合は元ファイルを保持し、別の入力で `*NODE FILE` や `*EL FILE` を指定する。

## 判定

`result.json` の `executed`、`status`、`failed_fields`、`observed` と `history.csv` を確認する。引張ではU1、SXX、弾塑性時のPEEQを全点で照合する。時間列は過渡応答のみ秒。終了コード1は数値または再開データの要確認、2は入力・実行・出力形式の異常。異常時は `solver.log`、`test.sta`、`test.dat` を確認する。
