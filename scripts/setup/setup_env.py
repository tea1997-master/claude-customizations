"""開発環境の初期セットアップおよび依存パッケージ同期スクリプト。

カレントディレクトリに対して以下を冪等に実行する:
1. .gitignore の作成または playground / Python / .venv / Ruff 関連エントリの追記
2. playground/ ディレクトリの作成
3. .claude/CLAUDE.md のアプリルートへのコピー（既存時は上書き）
4. pyproject.toml の生成（既存時はスキップ）
5. pyproject.toml に記載された依存パッケージを .venv へインストール
"""

from __future__ import annotations

import argparse
import sys
import tempfile
import tomllib
import unittest
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path
from unittest.mock import patch

if __package__ in (None, ""):
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from scripts.common.fs import ensure_dir
from scripts.common.log import Logger
from scripts.common.runner import CommandError
from scripts.setup.claude_md_link import setup_claude_md_link
from scripts.setup.gitignore import setup_gitignore
from scripts.setup.pyproject import read_pyproject_dependencies, setup_pyproject
from scripts.setup.venv import setup_venv


@dataclass(frozen=True)
class SetupOptions:
    """セットアップ実行オプション。"""

    target_dir: Path
    force: bool
    dry_run: bool


def build_parser() -> argparse.ArgumentParser:
    """CLI 引数パーサーを構築する。"""
    parser = argparse.ArgumentParser(
        description="カレントディレクトリに対して初期セットアップおよび依存同期を実行します。",
    )
    parser.add_argument(
        "--force",
        action="store_true",
        help="既存の pyproject.toml・.venv を上書き・再作成する",
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="変更を行わず実行予定のみ表示する",
    )
    parser.add_argument(
        "--test",
        action="store_true",
        help="このスクリプト内の単体テストを実行する",
    )
    return parser


def parse_options(argv: Sequence[str] | None = None) -> tuple[SetupOptions, bool]:
    """CLI 引数を解析して (SetupOptions, run_tests) を返す。"""
    parser = build_parser()
    args = parser.parse_args(list(argv) if argv is not None else None)
    options = SetupOptions(
        target_dir=Path.cwd().resolve(),
        force=args.force,
        dry_run=args.dry_run,
    )
    return options, bool(args.test)


def run_setup(options: SetupOptions, *, logger: Logger | None = None) -> int:
    """指定されたオプションでセットアップおよび依存同期を実行する。"""
    log = logger or Logger(prefix="setup", dry_run=options.dry_run)
    log.info(f"セットアップを開始します: {options.target_dir}")

    try:
        ensure_dir(options.target_dir, dry_run=options.dry_run)
        ensure_dir(options.target_dir / "playground", dry_run=options.dry_run)
        setup_gitignore(options.target_dir, dry_run=options.dry_run, logger=log)
        setup_claude_md_link(
            options.target_dir,
            dry_run=options.dry_run,
            logger=log,
        )
        setup_pyproject(
            options.target_dir,
            force=options.force,
            dry_run=options.dry_run,
            logger=log,
        )
        packages = read_pyproject_dependencies(options.target_dir / "pyproject.toml")
        setup_venv(
            options.target_dir,
            packages=packages,
            force=options.force,
            dry_run=options.dry_run,
            logger=log,
        )
    except (CommandError, OSError, tomllib.TOMLDecodeError) as exc:
        log.error(str(exc))
        return 1

    log.info("セットアップが完了しました")
    return 0


def main(argv: Sequence[str] | None = None) -> int:
    """CLI エントリポイント。"""
    options, run_tests = parse_options(argv)
    if run_tests:
        suite = unittest.defaultTestLoader.loadTestsFromModule(sys.modules[__name__])
        result = unittest.TextTestRunner(verbosity=2).run(suite)
        return 0 if result.wasSuccessful() else 1
    return run_setup(options)


class TestSetupEnv(unittest.TestCase):
    """setup_env モジュールの単体テスト。"""

    def test_parse_options_defaults_and_flags(self) -> None:
        opts, run_tests = parse_options(["--force", "--dry-run"])
        self.assertEqual(opts.target_dir, Path.cwd().resolve())
        self.assertFalse(run_tests)
        self.assertTrue(opts.force)
        self.assertTrue(opts.dry_run)

        _, run_tests_flag = parse_options(["--test"])
        self.assertTrue(run_tests_flag)

    def test_run_setup_creates_files_links_claude_md_and_installs_ruff(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            target = Path(tmp) / "new-app"
            target.mkdir()
            opts = SetupOptions(target_dir=target, force=False, dry_run=False)

            with (
                patch.object(sys.modules[__name__], "setup_claude_md_link") as mock_claude_md,
                patch.object(sys.modules[__name__], "setup_venv") as mock_venv,
            ):
                code = run_setup(opts)
                self.assertEqual(code, 0)
                self.assertTrue((target / "playground").is_dir())
                self.assertTrue((target / ".gitignore").exists())
                self.assertTrue((target / "pyproject.toml").exists())
                mock_claude_md.assert_called_once()
                mock_venv.assert_called_once()
                self.assertEqual(
                    mock_venv.call_args.kwargs["packages"],
                    ["ruff", "pytest", "pytest-xdist", "pytest-cov"],
                )

    def test_run_setup_syncs_added_packages_from_existing_pyproject(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            target = Path(tmp) / "existing-app"
            target.mkdir()
            (target / "pyproject.toml").write_text(
                '[project]\nname = "existing-app"\ndependencies = ["httpx"]\n'
                '[dependency-groups]\ndev = ["ruff", "pytest"]\n',
                encoding="utf-8",
            )
            opts = SetupOptions(target_dir=target, force=False, dry_run=False)

            with (
                patch.object(sys.modules[__name__], "setup_claude_md_link"),
                patch.object(sys.modules[__name__], "setup_venv") as mock_venv,
            ):
                code = run_setup(opts)
                self.assertEqual(code, 0)
                self.assertEqual(
                    mock_venv.call_args.kwargs["packages"],
                    ["httpx", "ruff", "pytest"],
                )

    def test_run_setup_returns_nonzero_on_error(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            target = Path(tmp)
            opts = SetupOptions(target_dir=target, force=False, dry_run=False)
            with (
                patch.object(sys.modules[__name__], "setup_claude_md_link"),
                patch.object(
                    sys.modules[__name__],
                    "setup_venv",
                    side_effect=OSError("disk full"),
                ),
            ):
                code = run_setup(opts)
                self.assertEqual(code, 1)

    def test_run_setup_returns_nonzero_on_invalid_pyproject(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            target = Path(tmp)
            (target / "pyproject.toml").write_text("[broken", encoding="utf-8")
            opts = SetupOptions(target_dir=target, force=False, dry_run=False)
            with patch.object(sys.modules[__name__], "setup_claude_md_link"):
                code = run_setup(opts)
                self.assertEqual(code, 1)


if __name__ == "__main__":
    raise SystemExit(main())
