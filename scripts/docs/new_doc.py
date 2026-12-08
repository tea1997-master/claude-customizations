"""テンプレートから設計資料・ADR・Handoff の雛形を生成するスクリプト。"""

from __future__ import annotations

import argparse
import re
import sys
from collections.abc import Sequence
from datetime import date, datetime
from pathlib import Path

if __package__ in (None, ""):
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from scripts.common.fs import write_text_file
from scripts.common.log import Logger

KEBAB_CASE_PATTERN = re.compile(r"^[a-z0-9]+(?:-[a-z0-9]+)*$")

DOC_SPECS: dict[str, tuple[str, str]] = {
    "feature": ("docs/features", "docs/features/feature.md"),
    "http_api": ("docs/interfaces", "docs/interfaces/http_api.md"),
    "non_http": ("docs/interfaces", "docs/interfaces/non_http.md"),
    "model": ("docs/models", "docs/models/model.md"),
    "screen": ("docs/screens", "docs/screens/screen.md"),
    "part": ("docs/screens/parts", "docs/screens/parts/part.md"),
    "adr": ("docs/adrs", "docs/adrs/adr.md"),
    "handoff": ("playground", "workflow/handoff.md"),
}

APP_DOC_TYPES: tuple[str, ...] = ("project", "architecture", "conventions", "verification")
ALLOWED_ADR_STATUSES: tuple[str, ...] = ("提案", "採用", "非推奨", "置換")


def default_templates_dir() -> Path:
    """このスクリプト配下からみたデフォルトの templates ディレクトリを返す。"""
    return Path(__file__).resolve().parents[2] / "templates"


def validate_kebab_name(name: str) -> None:
    """ファイル名スラッグが英語 kebab-case か検証する。"""
    if not KEBAB_CASE_PATTERN.match(name):
        raise ValueError(f"スラッグは英語 kebab-case で指定してください: '{name}'")


def render_template(
    doc_type: str,
    template_text: str,
    *,
    stem: str,
    title: str | None = None,
    adr_status: str = "提案",
    today: date | None = None,
    now: datetime | None = None,
) -> str:
    """種別に応じてテンプレート内の見出し・日付・ステータスを置換する。"""
    current_date = (today or date.today()).isoformat()
    current_dt = (now or datetime.now()).strftime("%Y-%m-%d %H:%M")
    heading_title = title or stem

    if doc_type == "adr":
        rendered = template_text.replace("# ADR: <タイトル>", f"# ADR: {heading_title}", 1)
        rendered = rendered.replace("- 日付: YYYY-MM-DD", f"- 日付: {current_date}", 1)
        rendered = rendered.replace(
            "- ステータス: 提案 / 採用 / 非推奨 / 置換",
            f"- ステータス: {adr_status}",
            1,
        )
        return rendered

    if doc_type == "handoff":
        rendered = template_text.replace(
            "# Handoff: <タスク / 親要求タイトル>",
            f"# Handoff: {heading_title}",
            1,
        )
        rendered = rendered.replace("- 更新日時: YYYY-MM-DD HH:MM", f"- 更新日時: {current_dt}", 1)
        rendered = rendered.replace("- 状態: 進行中 / 中断 / 完了", "- 状態: 進行中", 1)
        return rendered

    if doc_type in ("feature", "http_api", "non_http", "model", "screen", "part"):
        lines = template_text.splitlines(keepends=True)
        if lines and lines[0].startswith("# "):
            newline = "\n" if lines[0].endswith("\n") else ""
            lines[0] = f"# {stem}{newline}"
        return "".join(lines)

    return template_text


def create_docs(
    doc_type: str,
    *,
    name: str | None = None,
    title: str | None = None,
    adr_status: str = "提案",
    root_dir: Path | None = None,
    templates_dir: Path | None = None,
    force: bool = False,
    dry_run: bool = False,
    today: date | None = None,
    logger: Logger | None = None,
) -> list[Path]:
    """指定種別のドキュメント雛形を生成し、対象パス一覧を返す。"""
    base_dir = (root_dir or Path.cwd()).resolve()
    tpl_dir = (templates_dir or default_templates_dir()).resolve()
    log = logger or Logger(prefix="new_doc", dry_run=dry_run)

    created_paths: list[Path] = []
    if doc_type == "app":
        for app_doc in APP_DOC_TYPES:
            src = tpl_dir / "docs" / "apps" / f"{app_doc}.md"
            dst = base_dir / "docs" / "apps" / f"{app_doc}.md"
            content = src.read_text(encoding="utf-8")
            status = write_text_file(dst, content, force=force, dry_run=dry_run)
            log.info(f"{dst.relative_to(base_dir)} ({status})")
            created_paths.append(dst)
        return created_paths

    if not name:
        raise ValueError(f"--type {doc_type} では --name が必須です")
    validate_kebab_name(name)

    out_rel_dir, tpl_rel_path = DOC_SPECS[doc_type]
    src = tpl_dir / tpl_rel_path
    content = src.read_text(encoding="utf-8")

    current_date = today or date.today()
    if doc_type == "adr":
        filename = f"{current_date.strftime('%Y%m%d')}-{name}.md"
    elif doc_type == "handoff":
        filename = f"handoff-{name}.md"
    else:
        filename = f"{name}.md"

    dst = base_dir / out_rel_dir / filename
    rendered = render_template(
        doc_type,
        content,
        stem=Path(filename).stem,
        title=title,
        adr_status=adr_status,
        today=current_date,
    )
    status = write_text_file(dst, rendered, force=force, dry_run=dry_run)
    log.info(f"{dst.relative_to(base_dir)} ({status})")
    created_paths.append(dst)
    return created_paths


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="テンプレートから設計資料・ADR・Handoff の雛形を生成します。",
    )
    parser.add_argument(
        "--type",
        required=True,
        choices=[*DOC_SPECS.keys(), "app"],
        help="生成するドキュメント種別",
    )
    parser.add_argument(
        "--name",
        help="ファイル名スラッグ（英語 kebab-case、--type app 以外は必須）",
    )
    parser.add_argument(
        "--title",
        help="ADR / Handoff の見出しタイトル（省略時は --name を使用）",
    )
    parser.add_argument(
        "--status",
        default="提案",
        choices=ALLOWED_ADR_STATUSES,
        help="ADR の初期ステータス（デフォルト: 提案）",
    )
    parser.add_argument("--root", default=".", help="出力先プロジェクトルート（デフォルト: .）")
    parser.add_argument("--templates-dir", help="テンプレートディレクトリの明示指定")
    parser.add_argument("--force", action="store_true", help="既存ファイルを上書きする")
    parser.add_argument("--dry-run", action="store_true", help="ファイルを書き込まず予定のみ表示")
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(list(argv) if argv is not None else None)
    log = Logger(prefix="new_doc", dry_run=args.dry_run)
    try:
        create_docs(
            args.type,
            name=args.name,
            title=args.title,
            adr_status=args.status,
            root_dir=Path(args.root),
            templates_dir=Path(args.templates_dir) if args.templates_dir else None,
            force=args.force,
            dry_run=args.dry_run,
            logger=log,
        )
    except (ValueError, OSError) as exc:
        log.error(str(exc))
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
