# strWeb

strWeb は、Notepad のような素朴な見た目で Web ページをテキスト表示する、PyQt5 製の軽量ブラウザです。

JavaScript は実行せず、HTML を取得してテキストへ整形して表示します。動的サイトを完全に再現する用途ではなく、「できるだけ軽く、内容を文字中心で読む」ことに振ったアプリです。

## 特徴

- Web ページをテキスト中心で表示
- JavaScript を実行しない
- リンク・フォーム入力・送信を最低限サポート
- タブ、履歴、お気に入りに対応
- 前回開いていたタブやウィンドウサイズを復元
- タイトル表示モードや文字サイズを変更可能
- キーボード中心で操作しやすい設計

## 主な操作

- `Ctrl+L`: URL を開く
- `Ctrl+T`: 新しいタブを開く
- `Ctrl+W`: 現在のタブを閉じる
- `←` / `→`: 戻る / 進む
- `↑` / `↓`, `PageUp` / `PageDown`: スクロール
- `j` / `k`: 下 / 上へスクロール
- `h` / `l`: 戻る / 進む
- `Tab` / `Shift+Tab`: リンクや入力欄を順番に移動
- `Enter`: 選択中のリンクやボタンを実行
- 画面上の `[Q] [W] [E] ...` ヒントキー: 見えているリンクやフォームを直接操作
- `Shift + ヒントキー`: リンクを新しいタブで開く

## 対応していること

- 通常のテキスト表示
- 相対 URL を含むリンク解決
- `form` / `input` / `button` の基本的な処理
- GET / POST の簡易送信
- お気に入り保存
- タブ状態の保存と復元

## 向いていないこと

- JavaScript 前提のサイト閲覧
- CSS レイアウトや画像込みでの正確な再現
- 高機能ブラウザの代替

## 動作環境

- Windows 10 / 11 を想定
- Python 3.10 以上

Windows を前提に作られており、見た目やフォント設定もその前提です。他 OS でも動く可能性はありますが、未調整です。

## セットアップ

```powershell
pip install -r requirements.txt
```

## 起動方法

```powershell
python strWeb.py
```

## テスト

テスト実行には `pytest` が必要です。

```powershell
pip install pytest
pytest
```

現在のテストは、HTML 解析と設定保存まわりの非 GUI 部分を対象にしています。

## 実行ファイルのビルド

PyInstaller で単体実行ファイルを作れます。

```powershell
pip install pyinstaller
build.bat
```

生成物は `dist/strWeb.exe` に出力されます。

## ファイル構成

- `strWeb.py`: アプリ本体
- `test_strWeb.py`: 非 GUI テスト
- `build.bat`: Windows 向けビルドスクリプト
- `strWeb.spec`: PyInstaller 用設定
- `requirements.txt`: 実行時依存関係

## 設定ファイル

設定はユーザーごとのローカルファイルに保存されます。

- Windows: `%USERPROFILE%\.strweb.json`

このファイルには、フォントサイズ、最後に開いた URL、お気に入り、タブ状態、ウィンドウサイズなどが保存されます。

## 注意点

- JavaScript は実行しません
- `mailto:` や `javascript:` のようなリンクは開きません
- HTTPS 証明書エラーは現在無視する実装になっています

最後の点は、自己署名証明書の環境では便利ですが、一般的なブラウザより安全性は低くなります。公開時にも、この挙動は理解したうえで利用してください。
