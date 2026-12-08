---
name: record-adr
description: >-
  Record a significant architectural or technical decision as an Architecture Decision Record
  (ADR) using .claude/templates/docs/adrs/adr.md, capturing context, rationale, rejected alternatives, and
  links to updated docs. Use when choosing between competing technologies, libraries, or
  architectures, changing an established design policy, or when explicitly asked to document
  a design decision or ADR. Do not use for routine implementation choices, trivial bug fixes,
  or writing detailed feature, API, model, or screen specifications.
---

# 設計判断記録の作成・更新 (`record-adr`)

`.claude/templates/docs/adrs/adr.md` を用いて、重要な技術選定や設計方針の決定経緯を記録する手順。

## 役割の境界（重複排除）

- **ADR に書くこと**: なぜその決定に至ったか（背景・課題・採用理由・見送った選択肢・反映先リンク）。
- **ADR に書かないこと**: 決定後の詳細な仕様・規約・運用手順（これらは `docs/apps/` や個別仕様書に一元化し、ADR 側へ重複記載しない）。

## 手順

1. **背景と関連資料の確認**
   - 判断が必要になった課題と、影響を受ける `docs/apps/` または個別仕様資料を確認する。
2. **不足情報の確認**
   - 決定理由や見送った代替案が不明確な場合のみユーザーへ確認する（複数の論点が絡む大きな方針転換の場合のみ `grilling` スキルの形式を活用する）。
3. **ADR の作成とリンク整理**
   - `.claude/scripts/docs/new_doc.py --type adr --name <kebab-case> --title "<タイトル>"` で雛形を生成して記述する。
   - ステータスは `提案` / `採用` / `非推奨` / `置換` のいずれかのみを使用する（「承認」等の独自表記は構造検証でエラーになる）。
   - 既存方針を置き換える場合は、旧 ADR のステータスを「置換」に更新し、`.claude/scripts/docs/find_refs.py` で参照箇所を確認して新しい ADR 側へリンクを残す。
   - 機能や方針を代替なしで廃止する場合は、以下の基準で扱う：
     - **残す（ステータスを「非推奨」に更新）**：将来の再検討・同じ失敗を防ぐための教訓や制約の知見があるもの。
     - **削除する**：機能ごと消滅し、技術的教訓や再検討の余地がないもの（削除時は `find_refs.py --fail-on-found` で参照残骸がないか確認する）。
4. **スクリプト検証と即時修正**
   - 対象 ADR（および関連ディレクトリ）に構造検証（`.claude/scripts/docs/validate_structure.py --type adr`）とリンク検証（`.claude/scripts/docs/validate_links.py`）を実行する。
   - ステータス不正やリンク切れが検出された場合は、確認フェーズへ持ち越さず**その場で直ちに修正**し、両スクリプトが終了コード 0 で通過するまで再実行する。
