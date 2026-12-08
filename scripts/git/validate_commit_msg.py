"""Conventional Commits 規約と日本語記述を検証するコミットメッセージ検証スクリプト。"""

from __future__ import annotations

import argparse
import re
import sys
import tempfile
import unittest
from collections.abc import Sequence
from pathlib import Path

if __package__ in (None, ""):
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from scripts.common.fs import write_text_file
from scripts.common.log import Logger

ALLOWED_TYPES: tuple[str, ...] = (
    "feat",
    "fix",
    "docs",
    "style",
    "refactor",
    "perf",
    "test",
    "build",
    "ci",
    "chore",
    "revert",
)

COMMIT_HEADER_PATTERN = re.compile(
    rf"^({'|'.join(ALLOWED_TYPES)})(?:\(([a-zA-Z0-9_./-]+)\))?(!)?:\s+(.+)$"
)
JAPANESE_CHAR_PATTERN = re.compile(r"[ぁ-んァ-ヶ一-龠]")
BYPASS_PREFIXES: tuple[str, ...] = ("Merge ", 'Revert "', "fixup! ", "squash! ")


def validate_commit_message(message: str) -> list[str]:
    """コミットメッセージを検証し、エラーリストを返す。"""
    lines = [line for line in message.splitlines() if not line.lstrip().startswith("#")]
    while lines and not lines[0].strip():
        lines.pop(0)
    if not lines:
        return ["コミットメッセージが空です"]

    header = lines[0].strip()
    if header.startswith(BYPASS_PREFIXES):
        return []

    match = COMMIT_HEADER_PATTERN.match(header)
    if not match:
        allowed = ", ".join(ALLOWED_TYPES)
        return [
            "Conventional Commits 形式 (<type>[scope]: <description>) に違反しています: "
            f"'{header}'",
            f"使用可能な type: {allowed}",
        ]

    description = match.group(4).strip()
    if not JAPANESE_CHAR_PATTERN.search(description):
        return [f"コミットメッセージの description は日本語で記述してください: '{description}'"]
    return []


def install_commit_msg_hook(repo_root: Path, *, force: bool = False) -> Path:
    """`.git/hooks/commit-msg` に検証フックをインストールする。"""
    git_dir = repo_root / ".git"
    if not git_dir.is_dir():
        raise FileNotFoundError(f".git ディレクトリが見つかりません: {repo_root}")

    hook_path = git_dir / "hooks" / "commit-msg"
    script_rel = Path(__file__).resolve().relative_to(repo_root.resolve())
    hook_body = f'#!/bin/sh\npython "{script_rel.as_posix()}" "$1"\n'
    status = write_text_file(hook_path, hook_body, force=force)
    if status != "skipped":
        hook_path.chmod(0o755)
    return hook_path


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Conventional Commits 規約を検証します。",
    )
    parser.add_argument("commit_msg_file", nargs="?", help="コミットメッセージファイルパス")
    parser.add_argument("--message", help="検証するコミットメッセージ文字列")
    parser.add_argument(
        "--install-hook",
        action="store_true",
        help=".git/hooks/commit-msg に検証フックをインストールする",
    )
    parser.add_argument("--force", action="store_true", help="既存フックを上書きする")
    args = parser.parse_args(list(argv) if argv is not None else None)
    log = Logger(prefix="commit-msg")

    if args.install_hook:
        try:
            hook_path = install_commit_msg_hook(Path.cwd(), force=args.force)
            log.info(f"フックを配置しました: {hook_path}")
            return 0
        except OSError as exc:
            log.error(str(exc))
            return 1

    if args.message is not None:
        raw_message = args.message
    elif args.commit_msg_file:
        raw_message = Path(args.commit_msg_file).read_text(encoding="utf-8")
    else:
        parser.error("commit_msg_file または --message を指定してください")
        return 2

    errors = validate_commit_message(raw_message)
    for err in errors:
        log.error(err)
    return 1 if errors else 0


class TestValidateCommitMsg(unittest.TestCase):
    """validate_commit_msg.py の単体テスト。"""

    def test_valid_messages(self) -> None:
        self.assertEqual(validate_commit_message("feat(docs): テンプレート生成を追加"), [])
        self.assertEqual(validate_commit_message("fix: リンク切れ修正\n\n# コメント"), [])
        self.assertEqual(validate_commit_message("Merge branch 'main'"), [])

    def test_invalid_messages(self) -> None:
        self.assertTrue(validate_commit_message("update readme"))
        self.assertTrue(validate_commit_message("unknown: 不正タイプ"))
        self.assertTrue(validate_commit_message("feat: English only message"))
        self.assertTrue(validate_commit_message(""))

    def test_install_hook(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / ".git" / "hooks").mkdir(parents=True)
            with self.assertRaises(ValueError):
                # repo_root 配下にこのスクリプトがない場合 relative_to で失敗するため
                # ここでは既存メソッドのエラーハンドリングを確認
                install_commit_msg_hook(root)


if __name__ == "__main__":
    raise SystemExit(main())
