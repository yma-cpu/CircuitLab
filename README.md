# Circuit Lab Ver.0.3.5

Raspberry Pi と Arduino 向け電子工作を学ぶための、軽量な日本語エディタです。

## 起動

Python 3.12 と Tkinter が必要です。プロジェクトのフォルダで実行します。

```sh
python3.12 main.py
```

macOS で `python3` が古いバージョンを指す場合は `python3.12` を指定してください。

## 使い方

- 「新規」「開く」「保存」で UTF-8 のテキストファイルを編集できます。
- 対象機器が「Raspberry Pi」のときは Python モードです。`.py` ファイルを保存し、「Python を実行」でこの PC の Python 3.12 を実行します。Raspberry Pi への転送・実行は未実装です。
- 対象機器が「Arduino」のときは Arduino モードです。`.ino` ファイルを保存し、「コンパイル」「書込」を使います。`.ino` を開くと Arduino モードに切り替わります。
- Python と Arduino/C++ のキーワード、文字列、コメントが色分けされます。
- Arduino の新規保存では、例えば `Blink.ino` を選ぶと、確認後に `Blink/Blink.ino` として保存します。既存の `.ino` を使う場合も、フォルダ名とメインファイル名を一致させてください。
- `examples/Blink/Blink.ino` に Arduino Uno の内蔵 LED を点滅させる例があります。編集する際は自分のプロジェクトに「名前を付けて保存」してください。
- Arduino モードでは左の「Arduino 接続」→「更新」で機器を確認し、ボード / FQBN とポートを選んでください。接続されていない状態でも、ボード定義があればコンパイルを試せます。書込にはポートが必要です。
- 「書込」は現在の内容を保存し、再コンパイルしてから、同じビルド結果を書き込みます。コンパイルに失敗した場合は書き込みません。
- 下部の「シリアルモニター」タブでは、Arduino モードでポートとボードを選び、通信速度を選択して「接続」を押します。受信した文字は時刻付きで表示されます。`Serial.begin(9600);` の場合は通信速度も `9600` を選びます。
- 送信欄に文字を入力し、「送信」または Enter キーで送ります。改行コードは「なし」「LF」「CR」「CRLF」から選べます。送信文字は UTF-8 で送り、1 回の上限は 4,096 バイトです。
- 「自動スクロール」を外すと表示位置を維持できます。「ログ消去」は画面の表示だけを消します。「切断」で通信を終えます。
- シリアルモニター接続中に「書込」を押すと、先にモニターを切断してから書き込みます。USB が外れるなどして通信が終わった場合は状態欄を確認し、必要なら左側の「更新」を押してください。
- `examples/SerialHello/SerialHello.ino` は受信文字を返し、1 秒ごとにメッセージを送る確認用の例です。自分のプロジェクトに保存して書き込み、通信速度 `9600` で接続すると動作を確認できます。
- エディタと下部パネルの境界をドラッグすると表示の高さを変更できます。上の「下部を隠す／下部を表示」で折りたたみ・再表示できます。
- 各タブの「別ウィンドウ」でコンソールとシリアルモニターを個別に外へ出せます。別ウィンドウは通常のウィンドウと同様に移動・拡大・最大化できます。「格納」または別ウィンドウを閉じる操作で元のタブに戻ります。両方を同時に外へ出せます。
- パネルの「A-」「A+」で文字サイズを変更できます。別ウィンドウの「常に手前」は各ウィンドウごとに切り替えられます。位置・大きさ、格納状態、下部の高さ、文字サイズは次回起動時にも復元します。
- 表示場所を切り替えても通信は続き、ログと通信速度・送信欄の内容を引き継ぎます。
- `.py` を Arduino として、または `.ino` を Python として実行することはできません。
- 実行結果とエラーは下部のコンソールに表示されます。「停止」で実行中の処理を終了できます。
- 「プロジェクト」→「フォルダを開く」でフォルダ内のファイルを左側に表示できます。フォルダの内容が変わったら「更新」を押してください。プロジェクトを開かなくても従来どおり単一ファイルを編集できます。
- 画面上部の「プロジェクト」→「新規プロジェクト...」で保存先と名前を選ぶと、新しい空のフォルダを作って開きます。同名のフォルダが既にある場合は上書きしません。
- 編集欄は方眼のない文字表示です。行番号は引き続き使えます。
- SVG デザイン案を参考にしたダークテーマを初期値とし、「表示」メニューでライトテーマにも切り替えられます。選択したテーマと最後に開いたプロジェクトは次回起動時にも引き継がれます。
- Arduino CLI がなくても Python 編集・実行は使えます。Arduino CLI と Core は自動では導入しません。Core が見つからない場合はコンソールの案内を参照してください。
- Arduino 接続の確認で JSON の読み取りに問題があった場合は、下部コンソールにコマンド名・問題の項目を表示します。ボード定義一覧の取得だけが失敗しても、検出済みポートと候補 FQBN は表示します。

Arduino CLI は別途インストールが必要です。Circuit Lab は自動でインストールやボード用コアの取得を行いません。導入方法は [Arduino CLI 公式案内](https://arduino.github.io/arduino-cli/latest/installation/) を参照してください。

設定ファイルは macOS では `~/Library/Application Support/CircuitLab/settings.json`、Linux では `${XDG_CONFIG_HOME:-~/.config}/CircuitLab/settings.json` に保存します。設定が壊れていた場合は初期値で起動します。

## テスト

```sh
python3.12 -m unittest discover -s tests -v
```

macOS または Linux の画面が使える環境では、パネルの表示・格納・復元を確認できます。

```sh
python3.12 tests/gui_smoke.py
```

## 構成

- `main.py`: 起動入口
- `circuit_lab/app.py`: ウィンドウ、モード切替、ファイル操作、コンソール
- `circuit_lab/editor.py`: テキスト編集欄、スクロールに追従する行番号
- `circuit_lab/syntax.py`: Python と Arduino/C++ の構文強調
- `circuit_lab/runner.py`: Python 子プロセスの実行、出力取得、停止
- `circuit_lab/execution.py`: 実行先の内部管理
- `circuit_lab/arduino_cli.py`: Arduino CLI の確認、機器・FQBN の取得と JSON 解析
- `circuit_lab/arduino_runner.py`: Arduino CLI の非同期コンパイル・書込・停止
- `circuit_lab/serial_monitor.py`: シリアル通信の接続・送受信・切断と受信イベントの上限
- `circuit_lab/panel_layout.py`: パネル設定の検証とウィンドウ位置の補正
- `circuit_lab/sketch.py`: ファイル形式と Arduino スケッチ名の確認
- `circuit_lab/project.py`: プロジェクトフォルダのファイル一覧
- `circuit_lab/settings.py`: 設定の読み書き
- `circuit_lab/theme.py`: ライト・ダークテーマ
- `examples/Blink/Blink.ino`: LED 点滅のサンプル
- `examples/SerialHello/SerialHello.ino`: シリアル通信のサンプル
- `docs/benchmark.md`: 実機性能と動作の記録
- `docs/releases/v0.3.4.md`: シリアルモニター追加時の変更と検証状況
- `docs/releases/v0.3.5.md`: パネル表示の変更と検証状況
- `docs/module-design.md`: 将来のモジュール管理方針
- `docs/design/ui-guidelines.md`: SVG に基づく UI 設計方針
- `tests/`: 画面を開かずに確認できる処理のテスト

## 今後の予定

ノード編集とコード生成、JSON モジュール、SSH、シミュレーション、チュートリアル、外部 AI 連携は未実装です。
