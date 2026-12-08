---
name: app-docs
description: >-
  Gather application-level specifications and write or update the foundational
  project documentation (project.md, architecture.md, conventions.md, verification.md).
  Use when starting a new application, defining project-wide architecture, data storage,
  API/UI conventions, error handling, or verification baselines, or updating cross-cutting
  app policies. Do not use for individual feature, API, model, or screen specs,
  standalone architectural decision records (ADR), or routine code implementation.
---

# アプリ基盤ドキュメント作成・更新 (`app-docs`)

`.claude/templates/docs/apps/` 配下の 4 テンプレートを用いて、アプリケーション全体の基盤資料を作成・更新する手順。

## 対象テンプレートと責務

- `.claude/templates/docs/apps/project.md`: アプリ概要、使用技術、起動・ビルド方法、環境変数・シークレット方針、制約と既知の落とし穴
- `.claude/templates/docs/apps/architecture.md`: レイヤー構成、依存境界、状態の正本、データ永続化・マイグレーション方針
- `.claude/templates/docs/apps/conventions.md`: 通信・API 規約、UI/UX 方針、エラーハンドリング・ログ・セキュリティの横断規約
- `.claude/templates/docs/apps/verification.md`: テスト環境分離、テスト範囲・モック境界、動作確認・評価基準

## 手順

1. **現状把握と事実確認**
   - 既存の `docs/apps/`（未作成なら `.claude/templates/docs/apps/`）およびリポジトリ内の既存コード・設定ファイルを調査し、すでに判明している事実を整理する。
2. **未確定事項のヒアリング（`grilling` の活用）**
   - 今回決めるべき未確定事項のみを設計ツリーとして整理し、`grilling` スキル（`../grilling/SKILL.md`）の形式（ラウンド制・質問番号・推奨案提示）でユーザーと合意形成する。
   - 調査で確定できる事実を質問しない。また、現段階で決める必要がない細部は無理に埋めず「未定義」のまま残す。
   - UI を持つアプリでは、`conventions.md` の UI/UX 方針（共通部品の配置・トークン基準・画面側の直書き禁止・Lint や依存制限等の機械的強制手段）を確認対象に含める。
3. **資料の作成・更新**
   - 初回は `.claude/scripts/docs/new_doc.py --type app` で雛形を生成し、変更が必要なファイルだけを更新する（ファイル間で同じ内容を重複記載しない）。
   - 全体方針を変更・削除した場合は、`.claude/scripts/docs/find_refs.py` で既存の個別仕様書への影響を確認する。
   - 重要な設計判断・変更を伴った場合は、別途 `record-adr` スキルでの記録を検討する。
4. **スクリプト検証と即時修正**
   - 作成・更新した資料に構造検証（`.claude/scripts/docs/validate_structure.py`）とリンク検証（`.claude/scripts/docs/validate_links.py`）を実行する。
   - 1 件でもエラーが出た場合は、確認フェーズへ持ち越さず**その場で直ちに修正**し、両スクリプトが終了コード 0 で通過するまで再実行する。
