---
name: dev-workflow
description: >-
  Route multi-phase development work (triage, spec, review, plan, implement, evaluate)
  to the right skills and subagents. Use for new features, spec changes or removals,
  mixed requests (bug fix + spec change + feature), and full app builds. Do not use for
  standalone questions, trivial single-file fixes, or single-skill requests
  (spec-writing or record-adr alone).
argument-hint: "[要求の内容]"
---

# 全体開発オーケストレーター (`dev-workflow`)

混在した要求を分類・整理し、規模と性質に応じて適切なスキル・サブエージェントへ最小コンテキストで振り分ける司令塔手順。

## 1. 要求の分解・分類（トリアージ）

1. 入力された要求を、性質ごとに以下の 7 類型へ分解する（長大な要求や既存仕様との照合が必要な場合は `Explore` サブエージェント（読み取り専用の調査用）に調査・分解を委譲する）。
   - **A. 情報取得**：`1. 調査・質問`
   - **B. 基盤・判断**：`2. 全体方針・基盤変更` / `3. 技術選定・設計判断`
   - **C. 仕様を伴う開発**：`4. 新規機能追加` / `5. 既存仕様の変更・削除`
   - **D. 仕様変更なし**：`6. 不具合修正（バグ）` / `7. 内部品質改善（リファクタ・テスト追加等）`
2. 分類できない曖昧な要求は、推測で進めず `grilling` スキル形式でユーザーへ確認して確定する。
3. **実行順序と分離**：
   - 依存関係がある場合は **調査(1) → 全体方針・ADR(2,3) → 仕様を伴う開発(4,5)** の順に進める。
   - 独立した不具合修正(6)や品質改善(7)は、重い仕様フローに混ぜず別トラックとして切り分ける。

## 2. トラック別の実行マップ

| 分類 | 実行フロー（スキル / サブエージェント） |
|---|---|
| **1. 調査・質問** | `Explore`（または直接調査）で回答して完了 |
| **2. 全体方針変更** | `app-docs` スキル → 既存仕様への波及確認 |
| **3. 技術選定・判断** | 検討（必要時 `grilling`）→ `record-adr` スキル |
| **4/5. 機能追加・仕様変更/削除** | `spec-writing` スキル → `spec-reviewer`（原則 `sonnet`、軽微時は `haiku`）→ `planner`（`sonnet` で実装・評価計画＆確認）→ `implementer`（原則 `haiku`、`planner` の計画が指定したモデルで実行、必要時並列）→ `evaluator`（原則 `sonnet`） |
| **6/7. 仕様変更なしの修正・改善** | 原因調査 → 修正・テスト（**2ファイル以下かつ境界変更なし**は直接、**3ファイル以上またはインターフェース・永続化・認可境界変更あり**は `planner` → `implementer` → `evaluator`） |

## 3. 運用・コンテキスト分離ルール

- **最小コンテキスト受け渡しと `handoff` 連携**：
  - 複数フェーズや複数トラックをまたぐ場合、および中断時は `handoff` スキル（`.claude/templates/workflow/handoff.md`）を用いて状態をトラック単位で保持する。
  - 各サブエージェントには全体を渡さず、「該当トラックの引き継ぎ要点（対象パス・制約・完了条件）」のみを渡し、不要な資料や過去の ADR を読ませない。
- **ゲートと差し戻し**：
  - ドキュメント作成・更新時は各スキルの検証スクリプト（`.claude/scripts/docs/validate_structure.py` / `.claude/scripts/docs/validate_links.py`）が終了コード 0 になってから次フェーズへ進む。
  - `spec-reviewer` で要修正なら仕様を修正して再確認する。
  - `evaluator` で不合格なら、実装不備は `implementer` へ、計画・設計不備は `planner` へ差し戻す。
  - E2E・結合テストはサブエージェントが実装と静的検証（`ruff`・`pytest -m e2e --collect-only` 等、`addopts` の既定除外を回避する `-m e2e` 指定必須）まで行い、実テスト（`run_checks.py --e2e --cov`・`capture_screenshots.py`）は親（メイン会話）が固定コマンド形で実行する（失敗時はログを添えて `implementer` へ差し戻す）。
  - `docs/apps/project.md` 等に配布ビルド成果物（Windows `.exe` 等）が定義されている場合は、機能完了ゲートとしてビルドスクリプト（例: `.claude/scripts/build/build_exe.py`）の実行と起動スモークテストを行う。
  - UI 変更時は `run_checks.py --e2e` と `capture_screenshots.py` による画像確認を基本とし、新規画面や大幅なレイアウト変更時は親（メイン会話）がブラウザ操作ツール（Browser / Claude in Chrome 等の MCP）でも実画面確認を行う。
  - `evaluator` 合格後、対象の `feature.md` の受け入れ条件チェックリスト（`- [ ]` → `- [x]`）を更新し、`.claude/scripts/docs/validate_structure.py` を再実行してから完了報告する。
  - 仕様確定後や計画確定後にユーザー承認が必要な場合は、確認を取ってから実装へ進む。

## 4. サブエージェントのモデル選択基準

コスト・速度と推論精度を両立するため、`agents/*.md` の `model` フロントマターを既定とし、呼び出し元は `Agent` ツールの `model` 引数（エイリアス `haiku` / `sonnet` / `opus`。上限は `opus`、常用は最高でも `sonnet`、基本コストは `haiku` を活用して抑える。`opus` は下表の条件を満たす場合のみ。`fable`・`inherit`・完全なモデル ID は指定不可）で以下の方針に従い上書きする（ユーザーからモデル固定の指示がある場合はそちらを優先する）。`model` 引数を省略すると `agents/*.md` の `model` が使われる。各エージェントには `Agent` ツールを付与していない（`tools` に含めない）ため、サブエージェントは他のサブエージェントを起動せず、フェーズ間の受け渡しと並列起動は親（メイン会話）が行う。各エージェントのツール権限は `agents/*.md` の `tools` で定義済み（`planner` は読み取り専用、`implementer` のみ編集可）。

| サブエージェント | 標準 `model` | 上位モデルへ引き上げる条件（境界） |
|---|---|---|
| `planner` | `sonnet` | 認可・状態遷移・複数境界の横断変更を含む計画は `opus`（`haiku` 不可: 計画の精度を優先）。実装タスクごとに実装モデルを指定し、できる限り `haiku` で実装できる粒度に分割する |
| `spec-reviewer` | `sonnet` | **1〜2ファイルの軽微な仕様変更**（認可・状態遷移を含まない）は `haiku`。**3ファイル以上**または**認可・状態遷移・複数境界の横断変更**は `opus` |
| `implementer` | `haiku` | `planner` の計画が `sonnet` / `opus` を指定したタスクはその指定に従う。`haiku` が計画の曖昧さで中断した場合は、計画を補った上で `sonnet` で再実行する。`evaluator` が差し戻した場合は、計画は変えずに `sonnet` で再実装する（`haiku` での差し戻しは 1 回まで） |
| `evaluator` | `sonnet` | **単一機能の機械的な確認**（テスト実行・チェックリスト照合のみ）は `haiku`。**2機能以上の結合評価**または**セキュリティ境界の重点監査**は `opus` |
| `Explore`（組み込み） | `haiku` | **3ファイル以上の仕様照合・長大な要求分解**は `sonnet`（複雑な依存解析を伴う場合は `opus`） |
