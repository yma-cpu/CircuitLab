# Circuit Lab Ver.0.3.1

Raspberry Pi と Arduino 向け電子工作を学ぶための、軽量な日本語エディタです。

## 起動

Python 3.12 と Tkinter が必要です。プロジェクトのフォルダで実行します。

```sh
python3.12 main.py
```

macOS で `python3` が古いバージョンを指す場合は `python3.12` を指定してください。

## 使い方

- 「新規」「開く」「保存」で UTF-8 のテキストファイルを編集できます。
- `.py` ファイルでは Python のキーワード、文字列、コメントが色分けされます。
- 「Python を実行」は保存済みのファイルを、この PC の Python 3.12 で実行します。未保存の変更がある場合は保存を促します。
- 実行結果とエラーは下部のコンソールに表示されます。「停止」で実行中の処理を終了できます。
- 対象機器欄は Raspberry Pi / Arduino の選択表示です。実行先には影響しません。
- 「プロジェクト」→「フォルダを開く」でフォルダ内のファイルを左側に表示できます。フォルダの内容が変わったら「更新」を押してください。プロジェクトを開かなくても従来どおり単一ファイルを編集できます。
- 画面上部の「プロジェクト」→「新規プロジェクト...」で保存先と名前を選ぶと、新しい空のフォルダを作って開きます。同名のフォルダが既にある場合は上書きしません。
- 編集欄は方眼のない文字表示です。行番号と Python の構文強調は引き続き使えます。
- SVG デザイン案を参考にしたダークテーマを初期値とし、「表示」メニューでライトテーマにも切り替えられます。選択したテーマと最後に開いたプロジェクトは次回起動時にも引き継がれます。
- 現在の実行先は「この PC」の Python のみです。対象機器欄の選択は実行先を変えません。
- 左側の「Arduino 接続」で「更新」を押すと、Arduino CLI の版、接続ポート、候補ボードの FQBN を確認できます。起動時には自動検出を行いません。Arduino CLI がなくても Python 編集・実行は使えます。
- v0.3.1 は機器検出の段階です。Arduino コード編集、コンパイル、書き込み、シリアルモニターは後続の段階で追加します。
- Arduino 接続の確認で JSON の読み取りに問題があった場合は、下部コンソールにコマンド名・問題の項目を表示します。ボード定義一覧の取得だけが失敗しても、検出済みポートと候補 FQBN は表示します。

Arduino CLI は別途インストールが必要です。Circuit Lab は自動でインストールやボード用コアの取得を行いません。導入方法は [Arduino CLI 公式案内](https://arduino.github.io/arduino-cli/latest/installation/) を参照してください。

設定ファイルは macOS では `~/Library/Application Support/CircuitLab/settings.json`、Linux では `${XDG_CONFIG_HOME:-~/.config}/CircuitLab/settings.json` に保存します。設定が壊れていた場合は初期値で起動します。

## テスト

```sh
python3.12 -m unittest discover -s tests -v
```

## 構成

- `main.py`: 起動入口
- `circuit_lab/app.py`: ウィンドウ、メニュー、ファイル操作、コンソール
- `circuit_lab/editor.py`: テキスト編集欄、スクロールに追従する行番号
- `circuit_lab/syntax.py`: Python の構文強調
- `circuit_lab/runner.py`: Python 子プロセスの実行、出力取得、停止
- `circuit_lab/execution.py`: 実行先の内部管理
- `circuit_lab/arduino_cli.py`: Arduino CLI の確認、機器・FQBN の取得と JSON 解析
- `circuit_lab/project.py`: プロジェクトフォルダのファイル一覧
- `circuit_lab/settings.py`: 設定の読み書き
- `circuit_lab/theme.py`: ライト・ダークテーマ
- `docs/benchmark.md`: Ver.0.1 の実機検証結果
- `docs/module-design.md`: 将来のモジュール管理方針
- `docs/design/ui-guidelines.md`: SVG に基づく UI 設計方針
- `tests/`: 画面を開かずに確認できる処理のテスト

## 今後の予定

Arduino C++ 編集と書き込み、ノード編集とコード生成、JSON モジュール、SSH、シリアルモニター、シミュレーション、チュートリアル、外部 AI 連携は未実装です。
