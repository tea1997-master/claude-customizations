---
name: spec-writing
description: >-
  Gather requirements and write, update, or delete detailed specifications for individual
  features, HTTP APIs, non-HTTP interfaces (CLI, IPC, batch), data models, or UI screens
  using feature.md, http_api.md, non_http.md, model.md, and screen.md templates.
  Use when designing or modifying specific application behaviors, endpoints, commands,
  domain entities, or screen layouts before planning or implementation.
  Do not use for project-wide app setup docs (docs/apps/*), standalone ADRs, or pure
  code implementation and bug fixes without specification changes.
---

# 個別機能・仕様の作成・更新・削除 (`spec-writing`)

個別仕様テンプレートを用いて、機能・API/I/F・モデル・画面の仕様を作成・修正・削除する手順。

## 対象テンプレート

- `.claude/templates/docs/features/feature.md`: 機能の権限、関連資料ハブ、前提・事後条件、振る舞い、業務/異常規則、受け入れ条件
- `.claude/templates/docs/interfaces/http_api.md`: HTTP エンドポイント、認証・認可、リクエスト/レスポンス、進捗通知、エラー定義
- `.claude/templates/docs/interfaces/non_http.md`: 非 HTTP インターフェース（CLI / IPC・ブリッジ / バッチ / イベント等）の入出力・エラー定義
- `.claude/templates/docs/models/model.md`: ドメインモデルの識別子・削除・一意性、属性、不変条件、計算、ライフサイクル、関連モデル、マイグレーション
- `.claude/templates/docs/screens/screen.md`: 画面種別（ページ / ダイアログ）、ルート・アクセス権限、レイアウト、画面全体の状態、項目・状態表示、操作仕様
- `.claude/templates/docs/screens/parts/part.md`: 部品種別（共通部品 / 画面部品）、パラメータ・バリアント、スタイル上書き制約、状態・表示、操作・イベント

## 手順

1. **前提・横断規約と影響範囲の把握**
   - 対象アプリの `docs/apps/architecture.md` と `docs/apps/conventions.md`（存在する場合）、および関連する既存仕様・コードを読み込み、責務境界と共通規約を確認する。
   - 画面仕様（`screen.md`）を扱う場合は、`docs/screens/parts/` 配下の既存 `共通部品` 仕様を先に確認し、既存部品の流用または部品仕様（`part.md`）の更新を優先する。
   - 既存仕様を変更・削除する場合は、`.claude/scripts/docs/find_refs.py` で対象を参照している他仕様書を検索し、影響範囲を把握する。
2. **対象テンプレートの選定・雛形生成**
   - 変更・新規作成が必要な種別のみ選び、新規時は `.claude/scripts/docs/new_doc.py --type <種別> --name <kebab-case>` で雛形を生成する（配置先・1行目見出しは自動設定される）。
3. **仕様情報の収集（`grilling` の活用）**
   - 調査で確定できる事実を先に埋めた上で、未確定の振る舞い・権限・I/F・異常系・画面状態・受け入れ条件を `grilling` スキル（`../grilling/SKILL.md`）の形式（ラウンド制・推奨案の提示）で確認し、仕様を固める。
   - 軽微な修正や自明な箇所まで過剰に質問せず、今回の変更スコープに絞る。
4. **仕様書の出力・整合確認**
   - 重複排除の原則に従い、入出力項目は I/F・画面側、状態遷移は `model.md`、関連リンクは `feature.md` からの片方向に統一して記載する。
   - レビュー差し戻しを防ぐため、出力前に `project.md` の環境・ステートレス制約（永続先の配置・ローカル揮発性）および `conventions.md` の UI 共通部品化・エラー応答形式・日時変換・認証境界との整合をセルフチェックする。
   - 仕様を削除した場合は、`.claude/scripts/docs/find_refs.py --fail-on-found` で参照リンクの残骸がないことを確認する。
   - 個別仕様の作成・変更に伴いアプリ全体の横断方針や制約が変わった場合は該当する `docs/apps/` 資料を更新し、大きな設計変更・廃止を伴う場合は `record-adr` スキルでの記録を検討する。
5. **スクリプト検証と即時修正**
   - 対象ディレクトリを指定して `python .claude/scripts/docs/validate_structure.py docs/` と `python .claude/scripts/docs/validate_links.py docs/` を実行する（必須見出し・1行目一致・プレースホルダ・リンク切れ・片方向リンク違反・肥大化警告を検証）。
   - エラーが出た場合は確認フェーズへ持ち越さず**その場で直ちに修正**し、両スクリプトが終了コード 0 で通過するまで再実行する。

## 記述・表記の統一ルール

- **「該当なし」の表記**: 箇条書き・文章・リンク欄で該当がない場合は `なし`、表のセル（入力規則・遷移先・補足・詳細など）で該当がない場合は `-` を用いる（`未定義` は `docs/apps/` でのみ使用する）。
- **任意セクションの扱い**: 必須見出しは削除しない。`GET` リクエストのボディや `進捗通知`、`計算`、`マイグレーション` など任意の見出し・サブセクションが不要な場合も、見出しを残して本文を `- なし` と記載する。
- **型・区分・エラー種類の統一**:
  - 型は原則 `string` / `integer` / `number` / `boolean` / `object` / `array` / `datetime`（または `docs/apps/conventions.md` の定義）に揃える。
  - 業務規則・異常規則・不変条件の `区分` 列は `入力` / `権限` / `状態` / `整合性` / `業務` / `システム` などの論理分類を用いる。
  - `http_api.md` のエラー `種類` は `screen.md`（`<API 名>#<種類>`）から参照できるよう、`VALIDATION_ERROR` 等の英大文字スネークケース（または `conventions.md` 準拠）で統一し、入力不正の HTTP ステータス（`400` / `422`）も `conventions.md` の方針に揃える。
- **図（Mermaid）の粒度**:
  - `feature.md` の `sequenceDiagram` は `利用者` / `画面` / `API` / `システム` 等の論理レイヤー単位で記述し、実装クラス名までは書かない。
  - `model.md` の `stateDiagram-v2` の状態名は日本語またはコード上の定数名のどちらかにプロジェクト内で統一する。

## 分割単位と肥大化防止の基準

肥大化によるコンテキスト効率・可読性の低下を防ぐため、1 ファイル＝1 責務で分割する。

- **種別ごとの基本単位（1 ファイル＝1 責務）**:
  - `feature.md`: **1 ユースケース（利用者にとって完結した 1 つの操作・目的）** 単位（例: 「ユーザー管理」でまとめず、`user-create` / `user-update` / `user-delete` / `user-list` 等に分割する）。
  - `http_api.md`: **1 エンドポイント（1 メソッド＋1 パス）** 単位。
  - `non_http.md`: **1 コマンド / 1 IPC 関数 / 1 バッチ / 1 イベント** 単位。
  - `model.md`: **1 ドメインエンティティ（または 1 集約ルート）** 単位。
  - `screen.md`: **1 ページ / 1 ダイアログ** 単位（モーダルは `親画面` リンクを張って切り出す）。
  - `part.md`: **1 共通部品 / 1 画面部品** 単位（`docs/screens/parts/` 配下に配置し、再利用部品はここに集約する）。
- **肥大化時の分割サイン（定性・定量目安）**:
  - 1 つの `feature.md` に**異なる利用権限・認可**や**独立した複数フロー**が混在している場合は分割する。
  - `feature.md` が **150〜200 行**（または受け入れ条件 10〜15 個）超、`screen.md` が **200〜250 行**超の場合は、サブユースケースや `ダイアログ` / `画面部品` へ分割する。
