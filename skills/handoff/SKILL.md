---
name: handoff
description: >-
  Create, update, or resume from a concise handoff summary when pausing work,
  switching sessions or agents, or preventing context loss in long conversations.
  Use when explicitly asked to hand off, pause, summarize progress for another
  session/agent, or resume from a handoff file. Do not use for summarizing general
  chat explanations, writing permanent specs or ADRs, or running end-to-end
  development workflows from scratch.
argument-hint: "[作成 | 再開] [名前]"
---

# 作業引き継ぎ (`handoff`)

途中中断・コンテキスト肥大化・サブエージェント間の引き継ぎにおいて、情報欠落を防ぎつつ最小トークンで作業を受け渡す手順。

## 原則（重複と肥大化の防止）

- **仕様や経緯を転記しない**: 仕様の詳細は仕様書に、判断理由は ADR に残し、`handoff` には「参照パス・現在地・引き継ぐべき制約・次アクション」だけを書く。
- **1 タスク＝1 ファイル・トラック分離**: 複数要求がある場合は `.claude/templates/workflow/handoff.md` に沿って 1 ファイル内でトラック別にブロックを分け、サブエージェントには該当トラックのブロック（および対象パス）だけを渡す。

## 手順

1. **作成・更新時（中断・フェーズ移行時）**
   - 新規作成時は `.claude/scripts/docs/new_doc.py --type handoff --name <kebab-case>` で雛形を生成し、全体サマリと未完了トラックのブロックを記述・更新する。
   - 完了したトラックは詳細ブロックを削除し、「全体サマリ」の 1 行要約のみに圧縮する。
2. **再開時**
   - `handoff` の「全体サマリ」と対象トラックだけを読み込み、記載された参照パスから必要な資料のみを開いて次のアクションを実行する。
3. **全完了時**
   - すべてのトラックが完了したら、一時的な `handoff` ファイルは削除（または破棄）して不要なファイルを残さない。
