# Circuit Lab 開発ロードマップ

## Ver.0.3.6 の責務整理

| 責務 | 現在の担当 | Ver.0.4 での扱い |
| --- | --- | --- |
| コード編集・構文強調 | `editor.py`、`syntax.py` | Python、Arduino、Raspberry Pi 向け Python の違いを編集側で明示する |
| デバイス確認 | `arduino_cli.py` | Arduino 固有の FQBN・ポート取得を維持。Pi の接続設定と混ぜない |
| 実行先選択 | `execution.py`、`app.py` | この PC と Raspberry Pi の Python 実行先を区別。画面の対象機器名とは分ける |
| ローカル Python 実行 | `runner.py` | 実行先ごとの処理を独立させる |
| Arduino コンパイル・転送 | `arduino_runner.py` | FQBN とポートを引数として受け取り、UI から独立させる |
| シリアル通信 | `serial_monitor.py` | Arduino の接続状態と送受信を専任で管理する |
| ログ | 処理層のイベント、`app.py` の表示上限 | 実行と通信のイベントを区別し、ログを上限付きで表示する |
| 画面表示 | `app.py`、`theme.py` | 共通テーマを保ち、通信・実行処理を UI に埋め込まない |

## Ver.0.4 への段階案

1. この PC と Raspberry Pi の実行先・接続状態・設定を画面で区別し、既存の Arduino モードとの関係を決める。
2. Pi への接続を担当する小さな処理層を追加し、接続失敗・認証失敗・中断を GUI から独立して扱う。認証情報の保存方法と外部ツールの要否を実装前に決める。
3. Python ファイルの転送と遠隔実行を別操作として追加し、コンソールに結果を表示する。GUI は非同期のイベントだけを受け取る。
4. Arduino のコンパイル・書込、シリアル通信、ローカル Python 実行の回帰テストを継続し、macOS と ASUS UL20A の実機で性能を比較する。

現段階では Raspberry Pi への SSH 接続は未実装です。共通インターフェースは実際に2つ以上の実行先で必要になった時点で定め、大規模な先行改修を避けます。
