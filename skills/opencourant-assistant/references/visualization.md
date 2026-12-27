# ParaView で変形と要素の状態を確認する

OpenCourant の Engine が出力する各時刻の形状と要素値を、配布物の `anim_to_vtk` で変換する。Python 3.9 以上の標準ライブラリを使用する。画面表示には別途 ParaView が必要。

## 例題の計算と出力

次の例では、スキル直下から [延性破壊の例題](benchmarks.md) を生成し、出力時刻を指定して別の場所で計算する。実計算の依頼がある場合のみ `--execute` を付ける。

```sh
python scripts/run.py coupon --case failure
python scripts/visualize.py coupon fields --frames 48 --execute --root "/path/to/OpenCourant"
```

- 1行目で生成した2デッキと `result.json` を照合する。作成済みの `run.py` の5例題も同様に使える。編集中のデッキや前半保存・再開データは対象外。
- 2行目で `/ANIM/DT` と出力項目を加えた入力を `fields` に生成する。`--execute` を付けると、元の物性、境界条件、ランク数で再計算して `fields/vtk/failure.vtk.series` と各時刻の `.vtk` を出力する。配布物の展開先は `OPENCOURANT_PATH` でも指定できる。
- `--frames` は出力数の目安（2～999）。出力間隔は「終了予定時刻と `--start-s` の差」をこの数で割る。既定の開始時刻は 0 s。高さ 10 mm の既定の落下例で接触付近を見る場合は、`--start-s 0.044 --frames 20` とすると落下中の出力を減らせる。

## 表示項目と単位

ParaView の **File → Open** から `.vtk.series` を開き、**Apply** を選択する。時刻は各 VTK の `TIME`（s）を使う。ファイル番号は出力順で、等間隔とは限らない。別の場所に移す場合は `vtk` ディレクトリごとコピーする。

| 配列 | 位置・単位 | 確認内容 |
| --- | --- | --- |
| `Displacement` | 節点・m | 変位ベクトル。座標は既に変形後の位置なので、実寸表示でさらに変位を加えない |
| `3DELEM_Stress` | 六面体要素・Pa | 応力テンソル。対象成分と要素の座標系を確認する |
| `3DELEM_Von_Mises` | 六面体要素・Pa | ミーゼス応力。軸応力との混同に注意する |
| `3DELEM_Plastic_Strain` | 六面体要素・無次元 | 相当塑性ひずみ。0.01 は 1% |
| `3DELEM_Element_status` | 六面体要素・無次元 | OFF。1 は有効、0 は完全非活性化、中間値は非活性化の途中 |

`ELEMENT_ID` で対象を特定し、比較時は表示時刻、視点、変形倍率、色の上下限を揃える。剛体壁の表示用四角形ではソリッドの配列が0になる場合がある。破壊の確認には六面体（VTK セル型12）だけを選ぶ。破壊試験片と対照片がある場合、全体の最大値がどちらで生じたかを確認する。

## ParaView で読み直して表示を保存する

ParaView 6.1.1 の `pvpython` と描画可能な環境で検証した。以下は [落下試験](drop.md)で作った各24時刻のうち11番目を同じ色の範囲で表示する例。入力の時刻数に合わせて `--frame` を指定する。

```sh
pvpython scripts/paraview_series.py pair/control/vtk/impact.vtk.series view-control --frame 11 --maximum .1
pvpython scripts/paraview_series.py pair/failure/vtk/impact.vtk.series view-failure --frame 11 --maximum .1
```

- `view.json` には全フレームの時刻、完全に非活性化した数、各最大値と最後の非活性要素番号を記録する。ParaView が読み込んだ時刻・要素番号・非活性要素番号と変位、塑性ひずみ、ミーゼス応力の最大値を元の ASCII VTK の読取結果と照合する。応力テンソルは成分数を検査する。
- `view.png` は指定時刻の画像。`--frame` は1始まりで、省略時は最終画像。`--field` は `plastic`（既定）、`mises`、`displacement`、`status`。床を除き、状態表示だけは完全非活性要素も含める。色の上限は全時刻の最大値（全て0なら1）。条件を比較するときは同一の `--maximum` を指定する。状態表示は0～1で固定する。
- `view.pvsm` を ParaView の **File → Load State** で開く。元の絶対パスが有効なら **Use File Names From State** を選ぶ。場所を移したらファイルを指定し直すか、移動先で再生成する。時刻欄の右側の番号は0始まり。**First Frame** と **Last Frame** で時刻、表示範囲、部品、凡例と変形を確認する。長い移動がある場合はカメラを調整する。

## 結果の読み方

`result.json` の `visualization` には保存した時刻数、最初と最後の時刻、変位の大きさ・相当塑性ひずみ・ミーゼス応力の各最大値が入る。最大値の対象は保存された時刻のみ。最終フレームが計算終了より早い場合や、出力間隔の間に最大値が生じる場合がある。

`deactivated_count` は最終フレームで OFF が0の六面体数。`deactivated_ids` は対象の要素番号を昇順で示す。Engine の削除通知、VTK の `EROSION_STATUS`、OFF が0になる時刻は一致しない場合がある。件数や要素番号が違うときは最終フレームと削除通知の順序、OFF の中間値、`T01.csv` の時刻歴を調べる。破壊開始の判定は要素と時刻を照合して行う。出力間隔を細かくしても計算時間刻みより細かい変化は分からない。

参考資料は [OpenCourant の配布物と変換ツール](https://github.com/OpenCourant/OpenCourant)、[六面体要素の出力項目](https://help.altair.com/2023.1/hwsolvers/rad/topics/solvers/rad/anim_brick_restype_engine_r.htm)、[ParaView の時系列ファイル](https://docs.paraview.org/en/v6.0.0/UsersGuide/dataIngestion.html)。
