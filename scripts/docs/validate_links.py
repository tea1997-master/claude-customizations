"""設計資料のリンク切れおよび片方向リンク規約を検証する独立スクリプト。"""

from __future__ import annotations

import argparse
import re
import sys
from pathlib import Path
from urllib.parse import unquote

# コードブロック外で Markdown リンク [text](target) を抽出する（画像 ![alt](src) は除外）
LINK_PATTERN = re.compile(r"(?<!!)\[[^\]]+\]\(([^)\s]+)(?:\s+\"[^\"]*\")?\)")
HEADING_H2_PATTERN = re.compile(r"^##\s+(.+?)\s*$")
PLACEHOLDER_LINK_PATTERN = re.compile(r"^<.*>$")

# 片方向リンク規約により禁止されている逆リンク見出し
FORBIDDEN_REVERSE_HEADINGS: set[str] = {"関連機能", "利用する機能"}


def is_external_or_anchor(target: str) -> bool:
    """外部 URL やページ内アンカーのみなど、ローカルファイル検証対象外かを判定する。"""
    lowered = target.lower()
    return (
        lowered.startswith("http://")
        or lowered.startswith("https://")
        or lowered.startswith("mailto:")
        or lowered.startswith("file://")
        or target.startswith("#")
    )


def resolve_link_path(source_file: Path, raw_target: str, root_dir: Path) -> Path:
    """リンク先パスをローカルファイルシステム上の Path に解決する。"""
    path_part = unquote(raw_target.split("#", maxsplit=1)[0])
    if path_part.startswith("/"):
        return (root_dir / path_part.lstrip("/")).resolve()
    return (source_file.parent / path_part).resolve()


def validate_links_in_file(path: Path, root_dir: Path) -> list[str]:
    """1ファイル内のリンク切れおよび禁止された逆リンク見出しを検証する。"""
    errors: list[str] = []
    try:
        content = path.read_text(encoding="utf-8")
    except OSError as exc:
        return [f"{path}: ファイルの読み込みに失敗しました ({exc})"]

    in_code_block = False
    for line_no, line in enumerate(content.splitlines(), start=1):
        stripped = line.strip()
        if stripped.startswith("```"):
            in_code_block = not in_code_block
            continue
        if in_code_block:
            continue

        # 1. 片方向リンク規約違反（禁止された逆リンク見出し）
        h2_match = HEADING_H2_PATTERN.match(line)
        if h2_match and h2_match.group(1) in FORBIDDEN_REVERSE_HEADINGS:
            errors.append(
                f"{path}:{line_no}: 片方向リンク規約違反: "
                f"'## {h2_match.group(1)}' は使用できません（feature.md 側のみに記載してください）"
            )

        # 2. Markdown リンク先の存在確認
        for match in LINK_PATTERN.finditer(line):
            raw_target = match.group(1).strip()
            if (
                not raw_target
                or is_external_or_anchor(raw_target)
                or PLACEHOLDER_LINK_PATTERN.match(raw_target)
            ):
                continue

            resolved = resolve_link_path(path, raw_target, root_dir)
            if not resolved.exists():
                errors.append(
                    f"{path}:{line_no}: リンク切れです: '{raw_target}' (解決先: {resolved})"
                )

    return errors


def collect_markdown_files(paths: list[str]) -> list[Path]:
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
    parser = argparse.ArgumentParser(
        description="設計資料のリンク切れと片方向リンク規約を検証します。"
    )
    parser.add_argument("paths", nargs="+", help="検証対象のファイルまたはディレクトリ")
    parser.add_argument(
        "--root",
        default=".",
        help="ルート相対パス (/...) を解決する基準ディレクトリ (デフォルト: .)",
    )
    args = parser.parse_args(argv)

    root_dir = Path(args.root).resolve()
    all_errors: list[str] = []
    for target in collect_markdown_files(args.paths):
        all_errors.extend(validate_links_in_file(target, root_dir))

    if all_errors:
        for err in all_errors:
            print(f"[ERROR] {err}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
