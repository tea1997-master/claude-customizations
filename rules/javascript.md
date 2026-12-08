---
paths:
  - "**/*.js"
  - "**/*.mjs"
---

# JavaScript

## フォーマットとリンター
- ESLint や Prettier の設定ファイル（`eslint.config.*`, `.prettierrc*`, `package.json` 等）がある場合はそれに従う。導入済みの場合は変更ファイルにリンター・フォーマッタを通してから完了とする。

## 命名規則

| 対象 | 形式 | 例 |
|---|---|---|
| 変数・関数 | camelCase | `getUserName` |
| クラス・コンストラクタ | PascalCase | `UserProfile` |
| 定数（モジュールトップレベル） | UPPER_SNAKE_CASE | `MAX_RETRY_COUNT` |

## 変数宣言とモジュール
- `var` は使わない。再代入しない変数は `const`、再代入が必要な場合のみ `let` を使う。
- モジュール構文は ES Modules（`import` / `export`）を基本とする。CommonJS（`require`）のプロジェクトでは既存に合わせる。
- 比較は厳密等価（`===`, `!==`）を使う。

## 非同期処理と DOM 操作
- 非同期処理は `async` / `await` を基本とし、コールバックのネストを避ける。
- ユーザー入力や外部データを DOM に挿入する際は `textContent` を使い、`innerHTML` による XSS を防ぐ。
- イベントリスナーで動的な要素を扱う場合や不要になった監視は適切に解除する。

## 例外処理とログ
- 非同期処理のエラーは `try` / `catch` で捕捉し、握りつぶさず呼び出し元へ伝えるかエラー状態を表示・記録する。
- `console.log` は試行用のみとし、残す出力は `console.error` / `console.warn` やプロジェクトのロガーを使う。

## 依存管理とテスト
- `package.json` で管理している依存を追加した場合は `package.json` とロックファイルも更新する。
- テストフレームワークが導入されている場合は、変更した関数に対応するテストも更新・実行する。
