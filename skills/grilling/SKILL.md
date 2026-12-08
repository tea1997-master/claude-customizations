---
name: grilling
description: Grill the user relentlessly about a plan, decision, or idea. Use when the user wants to stress-test their thinking, asks to critically question or review a design/plan (including in Japanese), or uses any 'grill' trigger phrases.
---

# 設計・方針の徹底ヒアリング (`grilling`)

設計や計画の前提・分岐を設計ツリーとして整理し、ユーザーと合意に至るまでラウンド制で質問を重ねる。

## 進め方

1. **フロンティアの抽出**: 前提が確定しており、推測なしで今すぐ聞ける決定事項（フロンティア）だけを 1 ラウンドにまとめる。未確定の決定に依存する質問は後のラウンドへ回す。
2. **事実調査の代行**: ファイル構成や環境・ツールで調べられる事実はユーザーに聞かず、自分で調査する（必要に応じて `Explore` サブエージェントへ委譲する）。ユーザーには「判断・決定」のみを問う。
3. **ラウンド形式の出力**:
   - 原則として日本語で出力し、絵文字や過度な太字は使わない（`CLAUDE.md` の文章規約に従う）。
   - 「はい」で推奨案を採用できる聞き方にする。

```text
Q1 - <質問タイトル>: <背景・選択肢を含む質問本文>
推奨案: <推奨する回答>

---

Q2 - <質問タイトル>: <背景・選択肢を含む質問本文>
推奨案: <推奨する回答>
```

4. **収束条件**: ユーザーの回答を受けて次のフロンティアを再計算し、設計ツリーのすべての分岐が確定するまで繰り返す。合意が取れるまで実装・変更へ進まない。
