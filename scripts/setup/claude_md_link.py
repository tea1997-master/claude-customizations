"""サブモジュール内の CLAUDE.md を対象ルートへコピーするモジュール。"""

from __future__ import annotations

import shutil
import sys
import tempfile
import unittest
from pathlib import Path
from typing import Literal

if __package__ in (None, ""):
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from scripts.common.log import Logger

CopyStatus = Literal["copied", "skipped", "dry-run"]


def default_claude_md_source() -> Path:
    """このスクリプトが属するリポジトリルートの CLAUDE.md パスを返す。"""
    return Path(__file__).resolve().parents[2] / "CLAUDE.md"


def setup_claude_md_link(
    target_dir: Path,
    *,
    source_file: Path | None = None,
    dry_run: bool = False,
    logger: Logger | None = None,
) -> CopyStatus:
    """対象ディレクトリのルートへ CLAUDE.md をコピーする（既存時は上書き）。"""
    log = logger or Logger(prefix="claude-md", dry_run=dry_run)
    src = (source_file or default_claude_md_source()).resolve()
    dest = target_dir.resolve() / "CLAUDE.md"

    if not src.exists():
        log.warn(f"コピー元の CLAUDE.md が見つからないためスキップしました: {src}")
        return "skipped"

    if src == dest:
        log.info(f"コピー元と対象が同一のためスキップしました: {dest}")
        return "skipped"

    exists = dest.exists() or dest.is_symlink()
    if dry_run:
        action = "上書きコピー予定" if exists else "コピー予定"
        log.info(f"CLAUDE.md を{action}です: {dest} <- {src}")
        return "dry-run"

    # ハードリンク・シンボリックリンク経由でコピー元を書き換えないよう先に削除する
    if exists:
        dest.unlink()

    shutil.copy2(src, dest)
    action = "上書きコピー" if exists else "コピー"
    log.info(f"CLAUDE.md を{action}しました: {dest} <- {src}")
    return "copied"


class TestClaudeMdLinkSetup(unittest.TestCase):
    """claude_md_link モジュールの単体テスト。"""

    def test_skips_when_source_missing(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            self.assertEqual(
                setup_claude_md_link(root, source_file=root / "missing" / "CLAUDE.md"),
                "skipped",
            )

    def test_skips_when_source_and_dest_are_same(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            src = root / "CLAUDE.md"
            src.write_text("# CLAUDE\n", encoding="utf-8")
            self.assertEqual(setup_claude_md_link(root, source_file=src), "skipped")

    def test_dry_run_does_not_create_or_overwrite(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            sub = root / ".claude"
            sub.mkdir()
            src = sub / "CLAUDE.md"
            src.write_text("# NEW\n", encoding="utf-8")

            self.assertEqual(setup_claude_md_link(root, source_file=src, dry_run=True), "dry-run")
            self.assertFalse((root / "CLAUDE.md").exists())

            dest = root / "CLAUDE.md"
            dest.write_text("# OLD\n", encoding="utf-8")
            self.assertEqual(setup_claude_md_link(root, source_file=src, dry_run=True), "dry-run")
            self.assertEqual(dest.read_text(encoding="utf-8"), "# OLD\n")

    def test_copies_and_overwrites_existing_file_and_hardlink(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            sub = root / ".claude"
            sub.mkdir()
            src = sub / "CLAUDE.md"
            src.write_text("# CLAUDE v1\n", encoding="utf-8")
            dest = root / "CLAUDE.md"

            self.assertEqual(setup_claude_md_link(root, source_file=src), "copied")
            self.assertEqual(dest.read_text(encoding="utf-8"), "# CLAUDE v1\n")
            self.assertFalse(src.samefile(dest))

            # 既存ファイルがあっても上書きされる
            src.write_text("# CLAUDE v2\n", encoding="utf-8")
            self.assertEqual(setup_claude_md_link(root, source_file=src), "copied")
            self.assertEqual(dest.read_text(encoding="utf-8"), "# CLAUDE v2\n")
            self.assertFalse(src.samefile(dest))


if __name__ == "__main__":
    unittest.main()
