"""画面コードでの生 UI 要素・視覚値リテラル直書きを監査するスクリプト。"""

from __future__ import annotations

import argparse
import re
import sys
from collections.abc import Sequence
from pathlib import Path

if __package__ in (None, ""):
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

UI_EXTENSIONS: set[str] = {".html", ".htm", ".jsx", ".tsx", ".vue", ".svelte", ".css", ".scss"}
MARKUP_EXTENSIONS: set[str] = {".html", ".htm", ".jsx", ".tsx", ".vue", ".svelte"}

# 共通 UI 部品・トークン定義自身のディレクトリは監査対象外
EXEMPT_DIR_NAMES: set[str] = {
    ".git",
    ".venv",
    ".claude",
    "node_modules",
    "playground",
    "components",
    "parts",
    "tokens",
    "ui",
}

RAW_TAG_PATTERN = re.compile(r"<(?:button|input|select|textarea)\b", re.IGNORECASE)
INLINE_STYLE_PATTERN = re.compile(r"""\bstyle\s*=\s*(?:["'{])""", re.IGNORECASE)
COLOR_LITERAL_PATTERN = re.compile(
    r"(?:#[0-9a-fA-F]{3,8}\b|\brgba?\s*\(|\bhsla?\s*\()",
    re.IGNORECASE,
)
LINT_DISABLE_PATTERN = re.compile(r"(?:eslint-disable|stylelint-disable)")


def is_exempt_path(path: Path, root_dir: Path) -> bool:
    """共通部品・トークン定義など適用除外対象のパスかを判定する。"""
    try:
        rel = path.resolve().relative_to(root_dir.resolve())
    except ValueError:
        rel = path
    return any(part.lower() in EXEMPT_DIR_NAMES for part in rel.parts)


def audit_ui_file(path: Path) -> list[str]:
    """1 つの UI ファイル内の規約違反を検出して返す。"""
    findings: list[str] = []
    try:
        content = path.read_text(encoding="utf-8")
    except OSError as exc:
        return [f"{path}: 読み込み失敗 ({exc})"]

    is_markup = path.suffix.lower() in MARKUP_EXTENSIONS
    for line_no, line in enumerate(content.splitlines(), start=1):
        if is_markup and RAW_TAG_PATTERN.search(line):
            findings.append(f"{path}:{line_no}: 生の標準 UI 要素の直書きを検出しました")
        if is_markup and INLINE_STYLE_PATTERN.search(line):
            findings.append(f"{path}:{line_no}: インライン style 属性の直書きを検出しました")
        if COLOR_LITERAL_PATTERN.search(line):
            findings.append(f"{path}:{line_no}: カラーリテラルの直書きを検出しました")
        if LINT_DISABLE_PATTERN.search(line):
            findings.append(f"{path}:{line_no}: Lint 無効化コメントを検出しました")
    return findings


def audit_ui_paths(paths: Sequence[Path], root_dir: Path) -> list[str]:
    """指定パス配下の画面コードを監査して違反リストを返す。"""
    findings: list[str] = []
    for target in paths:
        if not target.exists():
            continue
        files = [target] if target.is_file() else sorted(target.rglob("*"))
        for file_path in files:
            if not file_path.is_file() or file_path.suffix.lower() not in UI_EXTENSIONS:
                continue
            if is_exempt_path(file_path, root_dir):
                continue
            findings.extend(audit_ui_file(file_path))
    return findings


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="画面コードでの生 UI 要素・視覚値直書きを監査します。",
    )
    parser.add_argument(
        "paths",
        nargs="*",
        default=["src", "app", "screens", "pages"],
        help="監査対象のディレクトリまたはファイル",
    )
    parser.add_argument("--root", default=".", help="除外判定の基準ルート（デフォルト: .）")
    args = parser.parse_args(list(argv) if argv is not None else None)

    root_dir = Path(args.root).resolve()
    findings = audit_ui_paths([Path(p) for p in args.paths], root_dir)
    for item in findings:
        print(f"[ERROR] {item}", file=sys.stderr)
    return 1 if findings else 0


if __name__ == "__main__":
    raise SystemExit(main())
