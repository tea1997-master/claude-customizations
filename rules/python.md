---
paths:
  - "**/*.py"
---

# Python

## フォーマット
- 書き方はPEP 8に沿う。Ruffを導入しているプロジェクトでは細かい整形をRuffに任せる。
- Ruffを導入している場合は、変更したファイルに `ruff check` と `ruff format --check`（または `run_checks.py`）を通してから完了とする。
- pyproject.tomlがある場合は、その設定を正とする。

## 命名規則

| 対象 | 形式 | 例 |
|---|---|---|
| 関数・変数 | snake_case | `get_user_name` |
| クラス | PascalCase | `UserProfile` |
| 定数 | UPPER_SNAKE_CASE | `MAX_RETRY_COUNT` |

## 型ヒントとdocstring
- 新しい関数には型ヒントを付ける。
- docstringは、名前と型だけでは分からない場合に1行で付ける。全ての関数に付ける必要はない。

## パス操作とリソース管理
- パス操作にはpathlibを使う。
- ファイルや接続はwith文で開閉する。

## 例外処理とログ
- 例外は型を指定して捕まえる。`except:`だけの書き方はしない。
- 握りつぶさない。投げ直すか、ログに残す。
- printは試行用のみとする。残す出力はloggingにする。

## 依存管理とテスト
- pyproject.tomlで依存管理している場合は、依存を追加したらpyproject.tomlにも書く。
- テストはpytestを使う。変更した関数に対応するテストも一緒に更新する。

## exe化（PyInstaller）対応
- 同梱リソースのパス解決に `Path(__file__)` を各所へ直書きせず、`getattr(sys, "frozen", False)` と `sys._MEIPASS` を使う共通ヘルパー経由で参照する。
- 外部設定ファイルや出力先など永続化するパスは、frozen時は `Path(sys.executable).parent` 基準で解決し、一時展開先（`_MEIPASS`）へ書き込まない。
- exe化するアプリでは `pyproject.toml` の `[dependency-groups]`（`dev` または `build`）に `pyinstaller` を記載し、`.venv` 内でビルドする。
