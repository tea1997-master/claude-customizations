---
paths:
  - "**/*.html"
---

# HTML

## 基本構造とフォーマット
- 先頭に `<!DOCTYPE html>` と `lang` 属性付き `<html>` を置く。`<head>` には `<meta charset="utf-8">` と viewport 指定を含める。
- インデントや属性の引用符は Prettier 等のフォーマッタ設定がある場合はそれに従う。設定がない場合はダブルクォートを使う。

## セマンティクスとアクセシビリティ
- 見出し（`<h1>`〜`<h6>`）、ランドマーク（`<header>`, `<nav>`, `<main>`, `<footer>`）、`<button>`, `<a>` など用途に合った要素を使う。クリック可能な要素に `<div>` や `<span>` を使わない。
- `<button>` のデフォルトは `submit` のため、フォーム送信以外のボタンには `type="button"` を明記する。
- 画像には代替テキスト（`alt`）を付ける。装飾目的の画像は `alt=""` にする。
- フォーム部品には `<label for="...">` または内包でラベルを紐付ける。

## 命名規則と属性
- `id`、`class`、`data-*` 属性は kebab-case（例: `user-profile`, `data-item-id`）にする。
- インラインスタイル（`style` 属性）やインラインイベントハンドラ（`onclick` 等）は書かず、CSS・JavaScript ファイルに分離する。

## 外部リソース読み込み
- `<script>` は原則 `defer` または `type="module"` で読み込む。
- 外部リンクに `target="_blank"` を付ける場合は `rel="noopener noreferrer"` を併記する。

## 適用除外
- `playground/` 配下の一時検証ファイルは対象外とする。
