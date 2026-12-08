""".venv 仮想環境の作成およびパッケージ導入モジュール。"""

from __future__ import annotations

import shutil
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

if __package__ in (None, ""):
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from scripts.common.log import Logger
from scripts.common.runner import CommandError, CommandResult, run_command

DEFAULT_VENV_DIR_NAME = ".venv"
DEFAULT_INSTALL_PACKAGES: tuple[str, ...] = ("ruff",)


def get_venv_python(venv_dir: Path) -> Path:
    """仮想環境内の Python 実行ファイルパス（Windows）を返す。"""
    return venv_dir / "Scripts" / "python.exe"


def create_venv(
    target_dir: Path,
    *,
    venv_name: str = DEFAULT_VENV_DIR_NAME,
    python_executable: str = sys.executable,
    force: bool = False,
    dry_run: bool = False,
    logger: Logger | None = None,
) -> Path:
    """仮想環境 (.venv) を作成する。

    Returns:
        仮想環境ディレクトリの Path。
    """
    log = logger or Logger(prefix="venv", dry_run=dry_run)
    venv_dir = target_dir / venv_name

    if venv_dir.exists():
        if not force:
            log.info(f"仮想環境は既に存在するためスキップしました: {venv_dir}")
            return venv_dir
        log.info(f"既存の仮想環境を削除して再作成します: {venv_dir}")
        if not dry_run:
            shutil.rmtree(venv_dir)

    log.info(f"仮想環境を作成します: {venv_dir}")
    run_command([python_executable, "-m", "venv", str(venv_dir)], dry_run=dry_run)
    return venv_dir


def install_packages(
    venv_python: Path,
    packages: list[str],
    *,
    upgrade_pip: bool = True,
    dry_run: bool = False,
    logger: Logger | None = None,
) -> list[str]:
    """仮想環境内の pip を用いてパッケージをインストールする。"""
    log = logger or Logger(prefix="venv", dry_run=dry_run)
    unique_packages = list(dict.fromkeys(pkg.strip() for pkg in packages if pkg.strip()))

    if not dry_run and not venv_python.exists():
        raise FileNotFoundError(f"仮想環境の Python が見つかりません: {venv_python}")

    if upgrade_pip:
        log.info("pip を最新化します")
        run_command(
            [str(venv_python), "-m", "pip", "install", "--upgrade", "pip"],
            dry_run=dry_run,
        )

    if not unique_packages:
        log.info("追加インストール対象のパッケージはありません")
        return []

    log.info(f"パッケージをインストールします: {', '.join(unique_packages)}")
    run_command(
        [str(venv_python), "-m", "pip", "install", *unique_packages],
        dry_run=dry_run,
    )
    return unique_packages


def setup_venv(
    target_dir: Path,
    *,
    packages: list[str] | None = None,
    venv_name: str = DEFAULT_VENV_DIR_NAME,
    python_executable: str = sys.executable,
    upgrade_pip: bool = True,
    force: bool = False,
    dry_run: bool = False,
    logger: Logger | None = None,
) -> Path:
    """仮想環境の作成と初期パッケージ（Ruff 等）の導入をまとめて実行する。"""
    venv_dir = create_venv(
        target_dir,
        venv_name=venv_name,
        python_executable=python_executable,
        force=force,
        dry_run=dry_run,
        logger=logger,
    )
    venv_python = get_venv_python(venv_dir)
    target_packages = list(DEFAULT_INSTALL_PACKAGES) if packages is None else list(packages)
    install_packages(
        venv_python,
        target_packages,
        upgrade_pip=upgrade_pip,
        dry_run=dry_run,
        logger=logger,
    )
    return venv_dir


class TestVenvSetup(unittest.TestCase):
    """venv モジュールの単体テスト。"""

    def test_get_venv_python_path(self) -> None:
        base = Path("C:/work/.venv")
        self.assertEqual(get_venv_python(base), base / "Scripts" / "python.exe")

    def test_create_venv_skips_when_exists_without_force(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / ".venv").mkdir()
            with patch.object(sys.modules[__name__], "run_command") as mock_run:
                venv_dir = create_venv(root, force=False)
                self.assertEqual(venv_dir, root / ".venv")
                mock_run.assert_not_called()

    def test_create_venv_recreates_when_force_true(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            existing = root / ".venv"
            existing.mkdir()
            (existing / "marker.txt").write_text("old", encoding="utf-8")

            with patch.object(
                sys.modules[__name__],
                "run_command",
                return_value=CommandResult(command=("py",), returncode=0),
            ) as mock_run:
                create_venv(root, python_executable="py", force=True)
                self.assertFalse(existing.exists())
                mock_run.assert_called_once_with(
                    ["py", "-m", "venv", str(existing)],
                    dry_run=False,
                )

    def test_create_venv_dry_run_does_not_delete_existing(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            existing = root / ".venv"
            existing.mkdir()
            with patch.object(sys.modules[__name__], "run_command") as mock_run:
                create_venv(root, force=True, dry_run=True)
                self.assertTrue(existing.exists())
                mock_run.assert_called_once()

    def test_install_packages_raises_when_python_missing(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            missing_py = Path(tmp) / ".venv" / "Scripts" / "python.exe"
            with self.assertRaises(FileNotFoundError):
                install_packages(missing_py, ["ruff"])

    def test_install_packages_deduplicates_and_runs_pip(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            fake_py = Path(tmp) / "python"
            fake_py.write_text("", encoding="utf-8")

            with patch.object(
                sys.modules[__name__],
                "run_command",
                return_value=CommandResult(command=("pip",), returncode=0),
            ) as mock_run:
                installed = install_packages(
                    fake_py,
                    ["ruff", "pytest", "ruff", "  "],
                    upgrade_pip=True,
                )
                self.assertEqual(installed, ["ruff", "pytest"])
                self.assertEqual(mock_run.call_count, 2)
                self.assertEqual(
                    mock_run.call_args_list[0].args[0],
                    [str(fake_py), "-m", "pip", "install", "--upgrade", "pip"],
                )
                self.assertEqual(
                    mock_run.call_args_list[1].args[0],
                    [str(fake_py), "-m", "pip", "install", "ruff", "pytest"],
                )

    def test_install_packages_propagates_command_error(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            fake_py = Path(tmp) / "python"
            fake_py.write_text("", encoding="utf-8")
            err = CommandError(CommandResult(command=("pip",), returncode=1))
            with patch.object(sys.modules[__name__], "run_command", side_effect=err):
                with self.assertRaises(CommandError):
                    install_packages(fake_py, ["ruff"], upgrade_pip=False)


if __name__ == "__main__":
    unittest.main()
