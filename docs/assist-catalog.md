# コードアシスト学習ガイド（Ver.0.4.9）

ASSISTの標準辞書は61件・19分類。現在の対象機器で最初に絞られるため、全件を見るときは「すべての対象」を選ぶ。各対象機器で「初級」→「中級」→「上級」の順に選び、名称から興味のある例を開く。TEMPLATEは新しいファイルに作られ、挿入だけでは実行・書込は起こらない。Ver.0.4.11で追加したPCの「メッセージを指定回数表示」、Arduinoの「間隔を変える内蔵LED点滅」、Piの「点灯時間を変えるPiのLED」は、値の入力画面で範囲と生成コードを確認できる。例を変更して保存し、必要条件を確認してから実行する。

| 対象 | 初級 | 中級 | 上級 | 例 |
| --- | ---: | ---: | ---: | --- |
| このPC（Python） | 9 | 10 | 5 | 計算、条件分岐、ファイル、CSV、JSON、集計 |
| Arduino | 8 | 8 | 4 | 内蔵LED、ボタン、アナログ入力、PWM、シリアル、状態制御 |
| Raspberry Pi | 6 | 6 | 3 | GPIO LED、ボタン、PIR、記録、システム情報 |

同じ「回数を指定して繰り返す」項目はPythonとPiの両方で使えるため、表の件数の合計は標準辞書の実件数より1件多い。

## おすすめの順番

1. **このPC・初級:** 「文字を表示」→「買い物の合計と税込み」→「点数で判定する」→「リストを番号付きで表示」→「関数で長方形の面積を計算」。数値と文字を変え、コンソールの結果を確かめる。
2. **このPC・中級:** 「テキストを新規ファイルに保存」→「テキストファイルを読む」、「測定値をCSVに追記」→「CSV測定値の平均を計算」、「設定をJSONに新規保存」→「JSON設定を読み取り検査」。同じフォルダへ保存して順に実行する。
3. **このPC・上級:** 「支出CSVを集計する」「JSONでタスクを記録」「CSVの不正行を検出」で、既存のデータを読む・更新する処理を試す。
4. **Arduino・初級:** 「内蔵LEDを点滅」→「シリアルに時刻を表示」。次にボタンの`INPUT_PULLUP`配線と、可変抵抗のアナログ入力を試す。書込後にArduino本体のプログラムが続くことに注意する。
5. **Arduino・中級〜上級:** 「待たずにLEDを点滅」→「LEDと通信を別周期で動かす」へ進み、`millis()`で複数処理を進める。「ボタンを押した回数を表示」「境界でちらつかないしきい値」で入力の揺れを扱う。
6. **Pi・初級〜上級:** 抵抗付きLEDとボタンを個別に確認してから組み合わせる。PIR人感センサーの出力電圧を確かめて「人感センサーでLEDを点灯」へ進み、最後にイベントのCSV記録を試す。

## 配線と保存の注意

- PiのGPIOは3.3V専用で、5Vを直接入れない。GPIO Zeroの例はBCM番号を使う。LEDには直列の電流制限抵抗を必ず入れる。PIRの出力が3.3V以下であることを確認する。[Raspberry PiのGPIO仕様](https://www.raspberrypi.com/documentation/computers/raspberry-pi.html)、[GPIO Zeroの基本レシピ](https://gpiozero.readthedocs.io/en/stable/recipes.html)
- Arduinoの`INPUT_PULLUP`例は、ボタンをD2とGNDの間に接続する。PWM D9、A0の10bit値を使う例はUno互換を基準にしている。他のボードでは電圧、PWM対応ピン、ADC分解能を確認する。[Arduinoの内蔵例](https://docs.arduino.cc/built-in-examples)、[InputPullupSerial](https://docs.arduino.cc/built-in-examples/digital/InputPullupSerial)、[Analog入力](https://docs.arduino.cc/built-in-examples/basics/ReadAnalogVoltage)
- Pythonのファイル例は保存したスクリプトと同じフォルダの相対パスを使う。`x`モードの例は同名ファイルを上書きしない。タスク例は既存の`tasks.json`を更新する。PiのCSV記録は実行ごとのPi上の専用フォルダに置かれ、次回実行には自動で引き継がれない。[Python 3.12の入出力](https://docs.python.org/3.12/tutorial/inputoutput.html)、[CSV](https://docs.python.org/3.12/library/csv.html)
- 項目の「未検証」は実機での動作保証を意味しない。回路例は手元の部品の仕様と端子配置を照合してから試す。標準辞書の例は自動的にパッケージを入れない。

## 参照した公式資料

例のコードは以下のAPIと学習項目を確認して独自に作成した。公式ページのコードをそのまま転記したものではない。

- [Python 3.12チュートリアル](https://docs.python.org/3.12/tutorial/)、[pathlib](https://docs.python.org/3.12/library/pathlib.html)、[statistics](https://docs.python.org/3.12/library/statistics.html)
- [Arduinoの内蔵例一覧](https://docs.arduino.cc/built-in-examples)、[Blink Without Delay](https://docs.arduino.cc/built-in-examples/digital/BlinkWithoutDelay)、[Debounce](https://docs.arduino.cc/built-in-examples/digital/Debounce)、[Smoothing](https://docs.arduino.cc/built-in-examples/analog/Smoothing/)
- [Raspberry Pi OSのGPIO Zero案内](https://www.raspberrypi.com/documentation/computers/os.html)、[GPIO Zeroレシピ](https://gpiozero.readthedocs.io/en/stable/recipes.html)、[ボタン・センサーAPI](https://gpiozero.readthedocs.io/en/stable/api_input.html)、[CPU温度API](https://gpiozero.readthedocs.io/en/stable/api_internal.html)
