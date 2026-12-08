# scripts

Python 標準ライブラリのみで動作する定型作業自動化・検証スクリプト群。
各アプリケーションの `.claude/` へサブモジュールとして配置する（このリポジトリのルートが `.claude/` に相当し、`agents/`・`skills/`・`rules/`・`settings.json` は Claude Code に直接読み込まれる）。

## 構成

- `common/` : ログ出力・ファイル操作・コマンド実行・ループバック事前検証の共通モジュール
- `setup/` : 初期セットアップおよび依存パッケージ同期
- `build/` : exe ビルド（PyInstaller）
- `docs/` : 設計資料の雛形生成・参照逆引き・構造/リンク検証
- `check/` : Ruff・テスト・禁止パターン・UI 規約の静的監査
- `git/` : コミットメッセージ規約検証・Git フック導入
- `hooks/` : Claude Code の PreToolUse フック（`settings.json` から呼び出し）
- `repo/` : このリポジトリ（`.claude/`）自体の整合性検証

## 導入と運用（サブモジュール）

このリポジトリを各アプリの `.claude/` へサブモジュールとして配置する。

```powershell
git submodule add <このリポジトリの URL> .claude      # 導入
git clone --recurse-submodules <アプリの URL>         # 既存アプリの clone（済みなら git submodule update --init）
git submodule update --remote .claude                 # 共通環境の更新取り込み
git add .claude; git commit                           # 更新後、アプリ側で参照コミットを記録
```

- **編集の場所**: 共通環境の変更は、このリポジトリ（または `.claude/` 内でブランチを切って push）で行い、アプリ側では参照コミットの更新のみコミットする。`.claude/` 内を detached HEAD のまま編集して失う事故を避けるため、変更前に `git -C .claude switch main` する
- **アプリ固有設定**: アプリ固有の `permissions` / `hooks` / `env` は `.claude/settings.local.json` に書く（このリポジトリの `.gitignore` が除外済みのため、サブモジュールを汚さない）。`.claude/settings.json` はサブモジュール内の共通設定なのでアプリ側では編集しない。`permissions` の配列（allow / deny / ask）とフックは設定ファイル間でマージされる
- **MCP サーバー**: アプリルートの `.mcp.json` に書く（`.claude/` 内ではない）
- **git status**: サブモジュールの更新・未コミット変更が `.claude` として表示される。アプリ側の変更確認は `git status --ignore-submodules=all` が使える。共通環境側の変更確認は `git -C .claude status`
- **環境変数の改名**: 旧 `ANTIGRAVITY_*` は `DEVENV_*`（`DEVENV_CAPTURE_SCREENSHOTS` / `DEVENV_SCREENSHOT_DIR` / `DEVENV_SCREENSHOT_LOG` / `DEVENV_WEB_COVERAGE_DIR`）へ変更した。既存アプリの `tests/e2e/conftest.py` が旧名を参照している場合は更新が必要（`rules/testing.md` 参照）

## CLAUDE.md の読み込み

共通の `CLAUDE.md` は `.claude/CLAUDE.md`（このリポジトリ直下）として Claude Code が自動で読み込む。アプリルートへコピーしない（コピーすると二重に読み込まれる）。アプリ固有の指示は、各アプリ既存のルート `CLAUDE.md`（`./CLAUDE.md`）に書き、共通分と併せて読み込まれる。

## 初期セットアップ・依存同期 (`setup/setup_env.py`)

アプリケーションのルートで実行すると、前提診断（サブモジュール初期化・Python 3.11 以上・`python` の PATH・`playground/` の gitignore。警告のみで継続）の後、以下を冪等に行う。

1. `.gitignore` への `playground/` / Python / `.venv` / Ruff エントリ追記
2. `playground/` ディレクトリの作成
3. `pyproject.toml` の生成（既存時はスキップ）
4. `pyproject.toml` に記載された依存パッケージの `.venv` への導入

```powershell
python .claude/scripts/setup/setup_env.py
python .claude/scripts/setup/setup_env.py --dry-run
```

## 設計資料管理 (`docs/`)

| スクリプト | 用途 | 実行例 |
| --- | --- | --- |
| `docs/new_doc.py` | テンプレートから雛形生成（配置・命名・1行目見出しを統一） | `python .claude/scripts/docs/new_doc.py --type feature --name user-login` |
| `docs/find_refs.py` | 指定資料を参照しているリンクを逆引き検索（削除前後は `--fail-on-found`） | `python .claude/scripts/docs/find_refs.py docs/models/user.md` |
| `docs/validate_structure.py` | 必須見出し・1行目一致・未記入プレースホルダ・ADR ステータス・肥大化警告を検証 | `python .claude/scripts/docs/validate_structure.py docs/` |
| `docs/validate_links.py` | リンク切れ・片方向リンク規約違反を検証 | `python .claude/scripts/docs/validate_links.py docs/` |

## 品質・UI 監査 (`check/`)

| スクリプト | 用途 | 実行例 |
| --- | --- | --- |
| `check/run_checks.py` | `.venv` の Ruff・高速テスト（`--e2e` で全テスト、`--cov` で Python / Web カバレッジ）・抑制コメント/テストスキップを一括検証 | `python .claude/scripts/check/run_checks.py` |
| `check/web_coverage.py` | Node.js 不要で Playwright (CDP) の HTML / CSS / JS カバレッジを集計・表示 | `python .claude/scripts/check/web_coverage.py` |
| `check/capture_screenshots.py` | Playwright E2E 資産から新規・変更画面のみ差分撮像し `playground/screenshots/index.html` を生成（古い画像も自動整理） | `python .claude/scripts/check/capture_screenshots.py` |
| `check/audit_ui_rules.py` | 画面コードでの生 UI 要素・インライン style・カラーリテラル直書きを検出 | `python .claude/scripts/check/audit_ui_rules.py src/screens` |

## exe ビルド (`build/build_exe.py`)

`pyproject.toml` の `[tool.pyinstaller]` 設定を読み取り、`.venv` 内の PyInstaller で `.exe` をビルドする（`pyinstaller` 未利用プロジェクトには影響しない）。

```toml
[dependency-groups]
build = ["pyinstaller"]

[tool.pyinstaller]
entry = "src/main.py"
onefile = false
windowed = false
add_data = ["assets;assets"]
```

```powershell
python .claude/scripts/build/build_exe.py
python .claude/scripts/build/build_exe.py --dry-run
```

## Git・リポジトリ保守 (`git/` / `repo/`)

| スクリプト | 用途 | 実行例 |
| --- | --- | --- |
| `git/validate_commit_msg.py` | Conventional Commits（日本語）検証と `commit-msg` フック導入 | `python .claude/scripts/git/validate_commit_msg.py --install-hook` |
| `repo/validate_customizations.py` | agents / skills / rules のフロントマター・`settings.json` のフック参照・参照パス切れ・テンプレート構造を検証 | `python .claude/scripts/repo/validate_customizations.py --run-tests` |

## Claude Code フック (`hooks/`)

`settings.json` の PreToolUse フック（matcher `Bash|PowerShell`）から `hooks/check_shell_command.py` を呼び出す。標準入力の JSON（`tool_input.command`）を評価し、`hookSpecificOutput.permissionDecision`（`allow` / `deny` / `ask`）を返す。判断しない場合は無出力で終了し通常の権限確認に委ねる。

native Windows には Claude Code のサンドボックスが無い（macOS / Linux / WSL2 のみ。公式 docs: Sandboxing）。フックはサンドボックスの有無に依存せず常に同じ規則を適用する。固定コマンド運用の目的は権限確認の削減であり、自動許可はフックの `allow`（または `permissions.allow`）で行う。

- コマンドは正規表現ではなくクォートを解釈したトークン分割で検査する。`&&` `||` `;` `|` `&` 改行 `(` `)` バッククォートで区切った各セグメント（`$(...)`・`bash -c` / `bash -lc` / `sh -ec`（`-` で始まり `c` を含む結合フラグ）/ `powershell -Command`（省略形含む）/ `cmd /c` 内も再帰解析、`git -C . commit`・環境変数代入・`sudo -u root` / `env -u A` 等の値付きオプションを持つ前置にも対応。`git commit` の `-m` / `-F` / `-S` / `-u` / `-t` 以降の文字は値として扱い `-n` と誤判定しない。`env -S` は未対応）の `git` サブコマンドと引数を判定し、deny > ask > 判断なしの順に採用する
- PowerShell ツールではバッククォートをエスケープ文字（直後の 1 文字を字面どおり扱い、改行直前は行継続）、`''` / `""` をクォート内の引用符、`{` `}` を区切りとして解釈する（Bash ツールではバッククォートは従来どおりコマンド置換）。here-string は中身を文字列として扱い、`@"..."@` 内の `$(...)` のみ解析する
- 入力 JSON を解釈できない場合は終了コード 2 でブロックする（fail-closed）
- 拒否: `git commit` の `-m` / `--message` / `-am` / `-C` / `--reuse-message` 等、`playground/commit_msg.txt` 以外の `-F`、`--no-verify` / `-n`、`git reset --hard`
- 確認: `git commit --amend`、`git push` の `--force` / `-f` / `--force-with-lease` / `+refspec` / `--mirror` / `--delete` / `--no-verify`（記述位置・連結・サブシェル内でも検出）
- 確認（中身が静的に読めないため毎回確認。PowerShell ツールの場合）: `Invoke-Expression` / `iex`、呼び出し演算子による変数・式経由の実行（`& $cmd` / `. $cmd` / `& (...)` / `& @args`）。`& git ...` や `& '.\x.ps1'` のようにコマンドが字面で読める場合は通常どおり解析する
- 確認（Bash / PowerShell 共通）: `powershell` / `pwsh` の `-EncodedCommand`（`-e` / `-ec` / `-enc` 等の省略形を含む）
- 自動許可（文字列全体が完全一致する場合のみ。連結・リダイレクト・追加引数付きは許可しない）: `run_checks.py --e2e [--cov]`・`capture_screenshots.py`・`pytest -m e2e|slow`・`git add -A|-u`・`git push`・検証済みの `git commit -F playground/commit_msg.txt`
- `git status` / `git log` / `git diff` は判断しない（通常の権限確認に委ねる）
- 位置づけ: フックは事故防止の層で、セキュリティ境界ではない。境界は `settings.json` の `permissions` の deny / ask。静的解析で見えない迂回（alias、環境変数、動的生成した文字列など）は対象外

### フック失敗時の扱い（fail-open 対策）

既定ではフックの起動失敗（`python` が PATH に無い等）・タイムアウト・終了コード 0/2 以外は、警告のみでツール実行が続行される（fail-open。公式 docs: Hooks）。`settings.json` の PreToolUse フックには `"onFailure": "block"` を指定し、失敗時は実行をブロックする。

- 最低バージョン: Claude Code v2.1.295 以降（`onFailure` は command / http フック対応）。未満では未知のキーとして無視され fail-open に戻る
- 前提: `python`（実体の `python.exe`）が PATH 上で解決できること。解決できない環境ではシェルコマンドが全てブロックされるため、`python` を PATH へ導入する（Windows ストアのスタブではなく実体）
- `repo/validate_customizations.py` が PreToolUse フックの `onFailure: "block"` 指定を検証する

### permissions（宣言的ルール）

`settings.json` の `permissions` は deny / ask のみ定義し、allow は追加しない（自動許可はフックの完全一致のみ）。

- deny: `.env` / `.env.*` の Read、`git reset --hard`（`Bash(...)` と `PowerShell(...)` の両方を定義。Bash ルールは PowerShell ツールには効かない。公式 docs: Permissions）
- ask: `git push` の `--force` / `-f`（フックの確認と二重化。同じく Bash / PowerShell 両方）
- `git reset --hard` はフックでも deny する（記述形・ツールによらず確実に止めるため）
- Bash ルールは記述形（`git -C . push` 等）を網羅できないため、境界ではなく補助。トークン分割による判定はフック側が担う

## 実機検証手順

単体テスト（`python -m unittest discover -s scripts -t . -p "*.py" -v`）は settings.json の配線（matcher・`${CLAUDE_PROJECT_DIR}` 形式・フックの実行結果）まで確認するが、Claude Code 本体が読み込むかは実機で確認する。

### 最小サンプルでのスモーク

1. 空のディレクトリを作り `git init` し、`git submodule add <このリポジトリの URL> .claude` で導入する
2. `python .claude/scripts/setup/setup_env.py` を実行し、前提診断に警告が出ないことを確認する
3. `python .claude/scripts/repo/validate_customizations.py --run-tests` が終了コード 0 で通ることを確認する
4. アプリルートで `claude` を起動し、以下を確認する

| 確認 | 操作 | 期待結果 |
| --- | --- | --- |
| フック登録 | `/hooks` で PreToolUse を開く | `Bash\|PowerShell` の matcher と `check_shell_command.py` が project settings 由来で表示される |
| フックの実行ログ | `claude --debug=hooks` で起動（フィルタは `=` 形式のみ有効。カテゴリ名が合わない場合は `--debug` のみで起動しログを検索）、シェルコマンドを実行 | デバッグログにフックの実行記録が出る |
| コミット拒否 | Claude に `git commit -m x` の実行を依頼 | フックが deny する（実行されない） |
| 失敗時ブロック | 一時的に `python` を PATH から外して起動 | シェルコマンドがブロックされる（fail-open でない） |
| CLAUDE.md | `/context all` | `.claude/CLAUDE.md` が 1 回だけ載り、二重に読み込まれていない |
| スキル | `/skills` | `app-docs` `dev-workflow` `grill-me` `grilling` `handoff` `record-adr` `spec-writing` が並ぶ |
| エージェント | `/agents`（v2.1.197 以前は一覧 UI、以降は案内のみ）、または Claude に利用可能なサブエージェントを尋ねる | `evaluator` `implementer` `planner` `spec-reviewer` が認識される |
| ルール | `.py` を Read させた後 `/context all` | `python.md` / `coding_principles.md` が読み込まれ、無関係なルールは載らない |


注記: `paths` 付きルールは、対象パターンに合致するファイルを Claude が Read したときに読み込まれる。新規ファイルの作成（Write）だけでは読み込まれない場合があるのは仕様であり、不具合ではない。

## 将来の検討事項

- plugin 化（Claude Code のプラグインとして配布し、サブモジュール運用を置き換える）は未実装。
- 実施する場合は `agents/` `skills/` `hooks` をプラグイン構成へ移し、`rules/` と `CLAUDE.md` の配布方法を別途決める。

## 単体テスト

```powershell
python -m unittest discover -s scripts -t . -p "*.py" -v
```
