"""テンプレートに基づく設計資料の構造・必須見出し・定型値を検証するスクリプト。"""

from __future__ import annotations

import argparse
import re
import sys
from pathlib import Path

REQUIRED_HEADINGS: dict[str, list[str]] = {
    "project": ["アプリ概要", "起動方法と環境変数・設定", "制約と既知の落とし穴"],
    "architecture": ["レイヤー構成と依存境界", "状態の正本", "データ永続化とマイグレーション"],
    "conventions": ["通信・API 規約", "UI/UX 方針", "エラーハンドリング・ログ・セキュリティ"],
    "verification": ["テスト環境と分離方針", "テスト範囲とモック境界", "動作確認と評価基準"],
    "feature": [
        "概要",
        "利用権限・認可",
        "関連資料",
        "前提・事後条件",
        "振る舞い",
        "業務規則",
        "異常規則",
        "受け入れ条件",
    ],
    "http_api": ["概要", "エンドポイント", "リクエスト", "レスポンス", "エラー"],
    "non_http": [
        "概要",
        "基本情報",
        "入力（引数・オプション・ペイロード）",
        "出力（戻り値・標準出力・副作用）",
        "エラー",
    ],
    "model": [
        "概要",
        "識別子・削除・一意性",
        "属性",
        "不変条件",
        "ライフサイクル",
        "関連モデル",
    ],
    "screen": [
        "概要",
        "種別",
        "ルート",
        "レイアウト",
        "画面全体の状態",
        "項目",
        "操作",
    ],
    "part": [
        "概要",
        "種別",
        "パラメータ・バリアント",
        "状態・表示",
        "操作・イベント",
    ],
    "adr": ["背景と課題", "決定事項と理由", "見送った選択肢", "反映先・関連資料"],
}

ALLOWED_ADR_STATUSES: set[str] = {"提案", "採用", "非推奨", "置換"}

# コードブロック外で未記入プレースホルダ（<日本語説明...>）を検出する
PLACEHOLDER_PATTERN = re.compile(r"<[^>\n]*[ぁ-んァ-ヶ一-龠][^>\n]*>")
HEADING_H1_PATTERN = re.compile(r"^#\s+(.+?)\s*$")
HEADING_H2_PATTERN = re.compile(r"^##\s+(.+?)\s*$")
ADR_STATUS_PATTERN = re.compile(r"^-\s*ステータス:\s*(.+?)\s*$")
CHECKLIST_PATTERN = re.compile(r"^-\s*\[[ xX]\]\s+.+$")

# ファイル名（stem）と 1 行目 H1 見出しの一致を必須とする個別仕様種別
SPEC_TYPES_REQUIRE_STEM_TITLE: set[str] = {
    "feature",
    "http_api",
    "non_http",
    "model",
    "screen",
    "part",
}

# 肥大化警告のしきい値（行数 / 受け入れ条件数）
BLOAT_LINE_LIMITS: dict[str, int] = {
    "feature": 150,
    "screen": 200,
}
FEATURE_ACCEPTANCE_LIMIT = 10


def infer_doc_type(path: Path, content: str) -> str | None:
    """ファイル名やパス・内容からテンプレート種別を推定する。"""
    stem = path.stem.lower()
    if stem in REQUIRED_HEADINGS:
        return stem
    if stem.startswith("adr"):
        return "adr"

    parts_lower = [p.lower() for p in path.parts]
    for candidate in ("features", "feature"):
        if candidate in parts_lower:
            return "feature"
    if "models" in parts_lower or "model" in parts_lower:
        return "model"
    if "parts" in parts_lower or "part" in parts_lower:
        return "part"
    if "screens" in parts_lower or "screen" in parts_lower:
        return "screen"
    if (
        "interfaces" in parts_lower
        or "interface" in parts_lower
        or "apis" in parts_lower
        or "api" in parts_lower
    ):
        if "## エンドポイント" in content:
            return "http_api"
        if "## 基本情報" in content:
            return "non_http"
    if "adr" in parts_lower or "adrs" in parts_lower:
        return "adr"

    # 内容の見出し特徴によるフォールバック判定
    if "## エンドポイント" in content:
        return "http_api"
    if "## 基本情報" in content and "## 入力（引数・オプション・ペイロード）" in content:
        return "non_http"
    if "## 識別子・削除・一意性" in content:
        return "model"
    if "## パラメータ・バリアント" in content:
        return "part"
    if "## 画面全体の状態" in content:
        return "screen"
    if "## 受け入れ条件" in content and "## 振る舞い" in content:
        return "feature"
    if "## 背景と課題" in content and "## 見送った選択肢" in content:
        return "adr"
    return None


def strip_code_blocks(lines: list[str]) -> list[tuple[int, str]]:
    """コードブロック外の (1始まり行番号, 行テキスト) リストを返す。"""
    result: list[tuple[int, str]] = []
    in_code_block = False
    for idx, line in enumerate(lines, start=1):
        stripped = line.strip()
        if stripped.startswith("```"):
            in_code_block = not in_code_block
            continue
        if not in_code_block:
            result.append((idx, line))
    return result


def validate_file(
    path: Path,
    doc_type: str = "auto",
    allow_placeholders: bool = False,
    warnings: list[str] | None = None,
) -> list[str]:
    """1ファイルの構造・定型値を検証し、エラーメッセージのリストを返す。"""
    errors: list[str] = []
    try:
        content = path.read_text(encoding="utf-8")
    except OSError as exc:
        return [f"{path}: ファイルの読み込みに失敗しました ({exc})"]

    resolved_type = infer_doc_type(path, content) if doc_type == "auto" else doc_type
    if resolved_type is None or resolved_type not in REQUIRED_HEADINGS:
        return [f"{path}: ドキュメント種別を判定できません (--type で指定してください)"]

    lines = content.splitlines()
    non_code_lines = strip_code_blocks(lines)

    # 0. 個別仕様の 1 行目 H1 見出しとファイル名（拡張子なし）の一致チェック
    if resolved_type in SPEC_TYPES_REQUIRE_STEM_TITLE and not allow_placeholders:
        first_line = lines[0] if lines else ""
        h1_match = HEADING_H1_PATTERN.match(first_line)
        if not h1_match or h1_match.group(1) != path.stem:
            errors.append(
                f"{path}:1: 1行目の '# 見出し' はファイル名 '{path.stem}' と一致させてください"
            )

    # 1. 必須見出し（##）の存在チェック
    found_headings: list[str] = []
    for _, line in non_code_lines:
        match = HEADING_H2_PATTERN.match(line)
        if match:
            found_headings.append(match.group(1))

    for required in REQUIRED_HEADINGS[resolved_type]:
        if required not in found_headings:
            errors.append(f"{path}: 必須見出し '## {required}' が不足しています")

    # 2. 未記入プレースホルダチェック
    if not allow_placeholders:
        for line_no, line in non_code_lines:
            match = PLACEHOLDER_PATTERN.search(line)
            if match:
                errors.append(
                    f"{path}:{line_no}: 未記入のプレースホルダが残っています: {match.group(0)}"
                )

    # 3. 種別固有の定型チェック
    if resolved_type == "adr":
        status_value: str | None = None
        for _, line in non_code_lines:
            match = ADR_STATUS_PATTERN.match(line.strip())
            if match:
                status_value = match.group(1).strip()
                break
        if status_value is None:
            errors.append(f"{path}: '- ステータス:' 行が見つかりません")
        elif status_value not in ALLOWED_ADR_STATUSES and not allow_placeholders:
            allowed_str = " / ".join(sorted(ALLOWED_ADR_STATUSES))
            errors.append(
                f"{path}: ADR ステータス '{status_value}' が不正です (許可: {allowed_str})"
            )

    if resolved_type == "feature":
        in_acceptance = False
        acceptance_count = 0
        for _, line in non_code_lines:
            h2_match = HEADING_H2_PATTERN.match(line)
            if h2_match:
                in_acceptance = h2_match.group(1) == "受け入れ条件"
                continue
            if in_acceptance and CHECKLIST_PATTERN.match(line.strip()):
                acceptance_count += 1
        if "受け入れ条件" in found_headings and acceptance_count == 0:
            errors.append(f"{path}: '## 受け入れ条件' にチェックリスト (- [ ] ...) がありません")
        if warnings is not None and acceptance_count > FEATURE_ACCEPTANCE_LIMIT:
            warnings.append(
                f"{path}: 受け入れ条件が {acceptance_count} 件あります"
                f"（{FEATURE_ACCEPTANCE_LIMIT} 件超のため分割を検討してください）"
            )

    if warnings is not None and resolved_type in BLOAT_LINE_LIMITS:
        limit = BLOAT_LINE_LIMITS[resolved_type]
        if len(lines) > limit:
            warnings.append(
                f"{path}: 行数が {len(lines)} 行あります"
                f"（{limit} 行超のため分割を検討してください）"
            )

    return errors


def collect_target_files(paths: list[str]) -> list[Path]:
    """指定されたファイル/ディレクトリから .md ファイル一覧を収集する。"""
    targets: list[Path] = []
    for raw in paths:
        p = Path(raw)
        if p.is_file():
            targets.append(p)
        elif p.is_dir():
            targets.extend(sorted(p.rglob("*.md")))
        else:
            targets.append(p)
    return targets


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="テンプレートに基づく設計資料の構造を検証します。")
    parser.add_argument("paths", nargs="+", help="検証対象のファイルまたはディレクトリ")
    parser.add_argument(
        "--type",
        default="auto",
        choices=["auto", *REQUIRED_HEADINGS.keys()],
        help="ドキュメント種別 (デフォルト: auto)",
    )
    parser.add_argument(
        "--allow-placeholders",
        action="store_true",
        help="未記入プレースホルダのチェックをスキップする",
    )
    parser.add_argument(
        "--strict",
        action="store_true",
        help="肥大化警告もエラー扱いにする",
    )
    args = parser.parse_args(argv)

    all_errors: list[str] = []
    all_warnings: list[str] = []
    for target in collect_target_files(args.paths):
        all_errors.extend(
            validate_file(
                target,
                doc_type=args.type,
                allow_placeholders=args.allow_placeholders,
                warnings=all_warnings,
            )
        )

    for warn in all_warnings:
        prefix = "[ERROR]" if args.strict else "[WARN]"
        print(f"{prefix} {warn}", file=sys.stderr)

    if all_errors or (args.strict and all_warnings):
        for err in all_errors:
            print(f"[ERROR] {err}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
