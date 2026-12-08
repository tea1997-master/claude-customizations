"""指定ドキュメントを参照している Markdown リンクを逆引き検索するスクリプト。"""

from __future__ import annotations

import argparse
import sys
from collections.abc import Sequence
from pathlib import Path

if __package__ in (None, ""):
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from scripts.docs.validate_links import (
    LINK_PATTERN,
    collect_markdown_files,
    is_external_or_anchor,
    resolve_link_path,
)


def find_references(
    target_paths: Sequence[Path],
    search_paths: Sequence[Path],
    root_dir: Path,
) -> list[str]:
    """search_paths 内の .md から target_paths を参照している箇所を返す。"""
    resolved_targets = {p.resolve() for p in target_paths}
    md_files = collect_markdown_files([str(p) for p in search_paths])
    hits: list[str] = []

    for md_file in md_files:
        try:
            content = md_file.read_text(encoding="utf-8")
        except OSError:
            continue

        in_code_block = False
        for line_no, line in enumerate(content.splitlines(), start=1):
            if line.strip().startswith("```"):
                in_code_block = not in_code_block
                continue
            if in_code_block:
                continue

            for match in LINK_PATTERN.finditer(line):
                raw_target = match.group(1).strip()
                if not raw_target or is_external_or_anchor(raw_target):
                    continue
                resolved = resolve_link_path(md_file, raw_target, root_dir)
                if resolved in resolved_targets:
                    hits.append(f"{md_file}:{line_no}: {match.group(0)}")

    return hits


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="指定したドキュメントを参照している Markdown リンクを逆引き検索します。",
    )
    parser.add_argument("targets", nargs="+", help="被参照を調べたいファイルパス")
    parser.add_argument(
        "--search",
        nargs="+",
        default=["docs"],
        help="検索対象のディレクトリまたはファイル（デフォルト: docs）",
    )
    parser.add_argument(
        "--root",
        default=".",
        help="ルート相対リンク解決時の基準ディレクトリ（デフォルト: .）",
    )
    parser.add_argument(
        "--fail-on-found",
        action="store_true",
        help="参照が 1 件以上見つかった場合に終了コード 1 を返す（削除確認用）",
    )
    args = parser.parse_args(list(argv) if argv is not None else None)

    root_dir = Path(args.root).resolve()
    target_paths = [Path(p) for p in args.targets]
    search_paths = [Path(p) for p in args.search]

    hits = find_references(target_paths, search_paths, root_dir)
    for hit in hits:
        print(hit)

    if args.fail_on_found and hits:
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
