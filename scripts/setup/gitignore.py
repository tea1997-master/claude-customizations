""".gitignore の生成・不足エントリ追記モジュール。"""

from __future__ import annotations

import sys
import tempfile
import unittest
from pathlib import Path

if __package__ in (None, ""):
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from scripts.common.fs import append_missing_lines
from scripts.common.log import Logger

DEFAULT_GITIGNORE_ENTRIES: tuple[str, ...] = (
    "# Playground",
    "playground/",
    "# Python",
    "__pycache__/",
    "*.py[cod]",
    "*$py.class",
    ".pytest_cache/",
    ".mypy_cache/",
    ".coverage",
    "htmlcov/",
    "# Virtual environments",
    ".venv/",
    "venv/",
    "# Ruff",
    ".ruff_cache/",
    "# PyInstaller",
    "build/",
    "dist/",
    "*.spec",
    "# Playwright",
    "test-results/",
    "playwright-report/",
)


def setup_gitignore(
    target_dir: Path,
    *,
    extra_entries: list[str] | None = None,
    dry_run: bool = False,
    logger: Logger | None = None,
) -> list[str]:
    """対象ディレクトリの .gitignore に playground / Python / .venv / Ruff 関連エントリを追記する。

    既存ファイルがある場合は不足している行のみを末尾に追記する。
    """
    log = logger or Logger(prefix="gitignore", dry_run=dry_run)
    gitignore_path = target_dir / ".gitignore"

    entries = list(DEFAULT_GITIGNORE_ENTRIES)
    if extra_entries:
        entries.extend(extra_entries)

    added = append_missing_lines(gitignore_path, entries, dry_run=dry_run)
    if added:
        log.info(f".gitignore に {len(added)} 行を追加しました: {gitignore_path}")
    else:
        log.info(f".gitignore は既に最新です（スキップ）: {gitignore_path}")
    return added


class TestGitignoreSetup(unittest.TestCase):
    """gitignore モジュールの単体テスト。"""

    def test_creates_gitignore_when_missing(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            added = setup_gitignore(root)
            self.assertIn("playground/", added)
            self.assertIn(".venv/", added)
            self.assertIn(".ruff_cache/", added)
            self.assertIn("build/", added)
            self.assertIn("dist/", added)
            self.assertIn("*.spec", added)
            content = (root / ".gitignore").read_text(encoding="utf-8")
            self.assertIn("playground/", content)
            self.assertIn("__pycache__/", content)
            self.assertIn(".venv/", content)
            self.assertIn("dist/", content)

    def test_appends_only_missing_entries_idempotently(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            gitignore = root / ".gitignore"
            gitignore.write_text(".venv/\nnode_modules/\n", encoding="utf-8")

            added = setup_gitignore(root, extra_entries=["*.log"])
            self.assertNotIn(".venv/", added)
            self.assertIn(".ruff_cache/", added)
            self.assertIn("dist/", added)
            self.assertIn("*.log", added)

            # 2回目は何も追加されない
            added_again = setup_gitignore(root, extra_entries=["*.log"])
            self.assertEqual(added_again, [])

    def test_dry_run_does_not_create_file(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            added = setup_gitignore(root, dry_run=True)
            self.assertTrue(len(added) > 0)
            self.assertFalse((root / ".gitignore").exists())


if __name__ == "__main__":
    unittest.main()
