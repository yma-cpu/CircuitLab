# Circuit Lab Ver.0.1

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
- 対象機器欄は Raspberry Pi / Arduino の選択表示です。Ver.0.1 では実行先に影響しません。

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
- `tests/`: 画面を開かずに確認できる処理のテスト

## 今後の予定

Arduino C++ 編集と書き込み、ノード編集とコード生成、JSON モジュール、SSH、シリアルモニター、シミュレーション、チュートリアル、外部 AI 連携は未実装です。
