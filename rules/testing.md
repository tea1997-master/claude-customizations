---
paths:
  - "**/tests/**/*.py"
  - "**/test_*.py"
  - "**/*_test.py"
  - "**/conftest.py"
---

# テスト規約（pytest / Playwright）

## ディレクトリとマーカーの併用
- テスト種別に応じてディレクトリとマーカーを両方設定する。
  - `tests/unit/` : マーカーなし。外部 I/O・ブラウザなしの高速単体テスト。
  - `tests/integration/` : DB やローカル API 結合。重いものは `@pytest.mark.slow` を付与。
  - `tests/e2e/` : Playwright を使うブラウザ E2E テスト。ファイル先頭または関数に `@pytest.mark.e2e`（`pytestmark = pytest.mark.e2e`）を付与。
- デフォルト実行（`pytest` / `run_checks.py`）では `not e2e and not slow` のみ実行し、開発ループを高速に保つ。
- **サンドボックス有効時（Windows）の実行切り分け**: Ruff と同期単体テストはサンドボックス内で実行し、`e2e` / `slow`・`run_checks.py --e2e`・`capture_screenshots.py`・ローカルサーバー起動はサンドボックス外（`dangerouslyDisableSandbox` 指定・許可ルール運用・固定コマンド形）で実行する。サブエージェントが E2E・結合テストを実装する場合は静的検証（`ruff`・`--collect-only`・`capture_screenshots.py --dry-run`）まで完了させ、親（メイン会話）がサンドボックス外で実テストを実行する。`run_checks.py --e2e` および `capture_screenshots.py` は事前ループバック検証（`scripts/common/loopback.py`）により制限環境で即座に停止する。

## 速度維持の基本ルール
- **Fixture スコープの最適化**: DB 接続・アプリサーバー起動・Playwright ブラウザ起動など重い初期化は `scope="session"` または `scope="module"` に置く。
- **軽量な状態リセット**: テスト間の分離はプロセス再起動ではなく、トランザクションロールバック・`tmp_path`・Playwright の `BrowserContext` で行う。
- **並列実行 (`pytest-xdist`) 前提の設計**: `pytest -n auto` で破綻しないよう、固定ポート・共有ファイル・グローバル状態の書き換えを避ける（ポートは動的割り当て、ファイルは `tmp_path` を使用）。
- **ボトルネック監視**: テストが遅くなった場合は `pytest --durations=10` で時間上位のテスト・fixture を特定する。

## pytest の書き方
- ファイル操作には `tmp_path`、環境変数や依存差し替えには `monkeypatch` を使う。
- 入力パターン違いの検証はループ展開せず `@pytest.mark.parametrize` で表形式にまとめる。
- `@pytest.mark.skip` は使わない（品質ゲートで禁止）。実行対象から外す場合はマーカー（`e2e` / `slow`）で分離する。

## Playwright (`pytest-playwright`) の書き方（導入アプリのみ）
- Playwright は Web UI を持つアプリのみ `[dependency-groups]` の `e2e`（`pytest-playwright`）としてオプトイン導入する。
- **ロケータ**: CSS / XPath ではなく `page.get_by_role()` / `get_by_label()` / `get_by_test_id()` を優先する。
- **待機とアサーション**: `time.sleep()` は使わず、`expect(locator).to_be_visible()` 等の Web-first assertions を使う。
- **認証状態の再利用**: ログイン画面自体を検証するテスト以外は、セッション単位で `context.storage_state()` を生成・注入してログイン操作を省略する。
- **外部通信の遮断**: 外部 API や重い通信は `page.route()` でモックし、待機時間を排除する。
- **失敗時の証跡**: トレース・動画は常時保存せず、失敗時のみ保持（`--tracing=retain-on-failure`）とする。

## 画面スクリーンショット資産の撮像（導入アプリのみ）
- 確認用の画面スクリーンショットは Git 管理外の `playground/screenshots/<画面名>/<状態名>.png` に保存する。
- 通常の `pytest` 実行時は撮像せず、`capture_screenshots.py` 実行時（環境変数 `DEVENV_CAPTURE_SCREENSHOTS=1`）のみ保存する。
- `tests/e2e/conftest.py` に `capture_screen(page, screen, state="default")` フィクスチャを用意し、`animations="disabled"`・`full_page=True` で保存するとともに `DEVENV_SCREENSHOT_LOG` へ `{"test": request.node.fspath, "image": f"{screen}/{state}.png"}` を追記する。
- 画面 HTML/JS/CSS の変更を自動検知させるため、E2E テストファイル先頭に `SCREENSHOT_DEPS = ["src/screens/...", ...]`（または `# screenshot-deps: ...`）を記載する。
- 撮像対象は「確認したい状態」（初期表示・データあり・空状態・エラー・権限別など）に絞り、不要な途中遷移は撮らない。

## カバレッジ計測とテスト補完
- **Python (`pytest-cov`)**: `pyproject.toml` の `[tool.coverage.*]`（`branch = true`, `fail_under = 80`）を基準とする。通常の開発ループでは計測せず、完了確認時に `run_checks.py --cov` で `Missing` 行・分岐を確認する。
- **未カバー分岐の補完**: 数値稼ぎのテストは書かず、`Missing` に出た業務ロジックの異常系・境界値・認可分岐を `tests/unit/` に追加する（E2E へ逃がして速度を落とさない）。
- **HTML / CSS / JS（Node.js 不要・CDP 計測）**: Playwright 導入アプリで `run_checks.py --e2e --cov` を実行する際、`tests/e2e/conftest.py` で `DEVENV_WEB_COVERAGE_DIR` が設定されていれば Chromium の `context.new_cdp_session(page)`（`Profiler.startPreciseCoverage` / `CSS.startRuleUsageTracking` + 訪問 URL）を収集して JSON 出力し、未到達画面・未実行 JS/CSS を特定して E2E ケースを補完する。


