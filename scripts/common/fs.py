"""ファイルシステム操作の共通ユーティリティ。

ディレクトリ作成、冪等なファイル生成、重複しない行追記を提供する。
"""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path
from typing import Literal

WriteStatus = Literal["created", "overwritten", "skipped", "dry-run"]


def ensure_dir(path: Path, *, dry_run: bool = False) -> bool:
    """ディレクトリが存在しない場合に作成する。

    Returns:
        新規作成した場合（またはドライランで未存在の場合）は True、既存なら False。
    """
    if path.exists():
        if not path.is_dir():
            raise NotADirectoryError(f"ディレクトリではないパスが既に存在します: {path}")
        return False
    if not dry_run:
        path.mkdir(parents=True, exist_ok=True)
    return True


def write_text_file(
    path: Path,
    content: str,
    *,
    force: bool = False,
    dry_run: bool = False,
    encoding: str = "utf-8",
) -> WriteStatus:
    """テキストファイルを書き込む。

    既存ファイルがある場合は ``force=True`` のときのみ上書きし、
    それ以外はスキップする。
    """
    exists = path.exists()
    if exists and not force:
        return "skipped"

    if dry_run:
        return "dry-run"

    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(content, encoding=encoding, newline="\n")
    return "overwritten" if exists else "created"


def append_missing_lines(
    path: Path,
    lines: list[str],
    *,
    dry_run: bool = False,
    encoding: str = "utf-8",
) -> list[str]:
    """ファイルに不足している行のみを末尾へ追記する。

    空行や前後空白を除外した比較はせず、各行の末尾改行を除いた完全一致で判定する。
    ただし、追記対象リスト内の空文字 ``""`` は比較対象とせず、必要行の重複のみ防ぐ。

    Returns:
        実際に追記した（またはドライランで追記予定の）行のリスト。
    """
    if path.exists():
        existing_text = path.read_text(encoding=encoding)
        existing_lines = existing_text.splitlines()
    else:
        existing_text = ""
        existing_lines = []

    existing_set = set(existing_lines)
    to_add: list[str] = []
    seen_new: set[str] = set()

    for line in lines:
        stripped = line.rstrip("\r\n")
        if stripped in existing_set or stripped in seen_new:
            continue
        to_add.append(stripped)
        if stripped != "":
            seen_new.add(stripped)

    if not to_add or dry_run:
        return to_add

    path.parent.mkdir(parents=True, exist_ok=True)
    prefix = ""
    if existing_text and not existing_text.endswith(("\n", "\r")):
        prefix = "\n"

    addition = prefix + "\n".join(to_add) + "\n"
    with path.open("a", encoding=encoding, newline="\n") as fh:
        fh.write(addition)

    return to_add


class TestFsUtils(unittest.TestCase):
    """fs モジュールの単体テスト。"""

    def test_ensure_dir_creates_and_is_idempotent(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            target = Path(tmp) / "a" / "b"
            self.assertTrue(ensure_dir(target))
            self.assertTrue(target.is_dir())
            # 2回目は既存のため False
            self.assertFalse(ensure_dir(target))

    def test_ensure_dir_dry_run_does_not_create(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            target = Path(tmp) / "dry"
            self.assertTrue(ensure_dir(target, dry_run=True))
            self.assertFalse(target.exists())

    def test_ensure_dir_raises_when_file_exists(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            file_path = Path(tmp) / "file.txt"
            file_path.write_text("x", encoding="utf-8")
            with self.assertRaises(NotADirectoryError):
                ensure_dir(file_path)

    def test_write_text_file_skip_and_force(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp) / "sub" / "sample.txt"
            self.assertEqual(write_text_file(p, "v1"), "created")
            self.assertEqual(p.read_text(encoding="utf-8"), "v1")

            # force=False ならスキップ
            self.assertEqual(write_text_file(p, "v2"), "skipped")
            self.assertEqual(p.read_text(encoding="utf-8"), "v1")

            # force=True なら上書き
            self.assertEqual(write_text_file(p, "v2", force=True), "overwritten")
            self.assertEqual(p.read_text(encoding="utf-8"), "v2")

    def test_write_text_file_dry_run(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp) / "sample.txt"
            self.assertEqual(write_text_file(p, "v1", dry_run=True), "dry-run")
            self.assertFalse(p.exists())

    def test_append_missing_lines_creates_and_deduplicates(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp) / ".gitignore"
            added1 = append_missing_lines(p, [".venv/", "__pycache__/", ".venv/"])
            self.assertEqual(added1, [".venv/", "__pycache__/"])
            self.assertEqual(p.read_text(encoding="utf-8"), ".venv/\n__pycache__/\n")

            # 既存行はスキップされ、新規行のみ追記
            added2 = append_missing_lines(p, [".venv/", ".ruff_cache/"])
            self.assertEqual(added2, [".ruff_cache/"])
            self.assertEqual(
                p.read_text(encoding="utf-8"),
                ".venv/\n__pycache__/\n.ruff_cache/\n",
            )

    def test_append_missing_lines_handles_no_trailing_newline(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp) / ".gitignore"
            p.write_text("*.log", encoding="utf-8")
            added = append_missing_lines(p, [".venv/"])
            self.assertEqual(added, [".venv/"])
            self.assertEqual(p.read_text(encoding="utf-8"), "*.log\n.venv/\n")

    def test_append_missing_lines_dry_run(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp) / ".gitignore"
            added = append_missing_lines(p, [".venv/"], dry_run=True)
            self.assertEqual(added, [".venv/"])
            self.assertFalse(p.exists())


if __name__ == "__main__":
    unittest.main()
