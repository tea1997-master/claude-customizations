"""pyproject.toml の [tool.pyinstaller] 設定に基づき .venv 内で exe をビルドするスクリプト。

PyInstaller を利用しないプロジェクトには影響を与えず、実行時に .venv 内の
PyInstaller が未導入の場合は案内メッセージを出して終了する。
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
from typing import Any
from unittest.mock import patch

if __package__ in (None, ""):
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from scripts.common.log import Logger
from scripts.common.runner import CommandError, CommandResult, run_command
from scripts.setup.venv import get_venv_python


@dataclass(frozen=True)
class PyInstallerConfig:
    """PyInstaller ビルド設定。"""

    entry: str | None = None
    spec: str | None = None
    name: str | None = None
    onefile: bool = False
    windowed: bool = False
    clean: bool = True
    icon: str | None = None
    add_data: tuple[str, ...] = ()
    hidden_imports: tuple[str, ...] = ()
    collect_submodules: tuple[str, ...] = ()
    extra_args: tuple[str, ...] = ()


@dataclass(frozen=True)
class BuildOptions:
    """CLI 実行オプション。"""

    root_dir: Path
    entry: str | None = None
    name: str | None = None
    onefile: bool | None = None
    windowed: bool | None = None
    dry_run: bool = False


@dataclass(frozen=True)
class _ParsedArgs:
    """内部引数解析結果。"""

    options: BuildOptions
    run_tests: bool


def _as_str_tuple(value: Any, field_name: str) -> tuple[str, ...]:
    if value is None:
        return ()
    if not isinstance(value, list) or not all(isinstance(item, str) for item in value):
        raise ValueError(f"[tool.pyinstaller].{field_name} は文字列の配列で指定してください")
    return tuple(item.strip() for item in value if item.strip())


def _as_optional_str(value: Any, field_name: str) -> str | None:
    if value is None:
        return None
    if not isinstance(value, str):
        raise ValueError(f"[tool.pyinstaller].{field_name} は文字列で指定してください")
    cleaned = value.strip()
    return cleaned or None


def _as_bool(value: Any, field_name: str, default: bool) -> bool:
    if value is None:
        return default
    if not isinstance(value, bool):
        raise ValueError(f"[tool.pyinstaller].{field_name} は真偽値で指定してください")
    return value


def load_pyinstaller_config(root_dir: Path) -> PyInstallerConfig:
    """pyproject.toml から [tool.pyinstaller] 設定を読み込む。"""
    pyproject_path = root_dir / "pyproject.toml"
    if not pyproject_path.exists():
        return PyInstallerConfig(name=root_dir.resolve().name)

    data = tomllib.loads(pyproject_path.read_text(encoding="utf-8"))
    project = data.get("project")
    project_name = (
        project.get("name").strip()
        if isinstance(project, dict) and isinstance(project.get("name"), str)
        else None
    )

    tool_section = data.get("tool")
    pyinstaller_section = (
        tool_section.get("pyinstaller") if isinstance(tool_section, dict) else None
    )
    if pyinstaller_section is None:
        return PyInstallerConfig(name=project_name or root_dir.resolve().name)
    if not isinstance(pyinstaller_section, dict):
        raise ValueError("[tool.pyinstaller] はテーブル形式で指定してください")

    return PyInstallerConfig(
        entry=_as_optional_str(pyinstaller_section.get("entry"), "entry"),
        spec=_as_optional_str(pyinstaller_section.get("spec"), "spec"),
        name=_as_optional_str(pyinstaller_section.get("name"), "name")
        or project_name
        or root_dir.resolve().name,
        onefile=_as_bool(pyinstaller_section.get("onefile"), "onefile", False),
        windowed=_as_bool(pyinstaller_section.get("windowed"), "windowed", False),
        clean=_as_bool(pyinstaller_section.get("clean"), "clean", True),
        icon=_as_optional_str(pyinstaller_section.get("icon"), "icon"),
        add_data=_as_str_tuple(pyinstaller_section.get("add_data"), "add_data"),
        hidden_imports=_as_str_tuple(
            pyinstaller_section.get("hidden_imports"),
            "hidden_imports",
        ),
        collect_submodules=_as_str_tuple(
            pyinstaller_section.get("collect_submodules"),
            "collect_submodules",
        ),
        extra_args=_as_str_tuple(pyinstaller_section.get("extra_args"), "extra_args"),
    )


def merge_options(config: PyInstallerConfig, options: BuildOptions) -> PyInstallerConfig:
    """pyproject.toml の設定に CLI 引数の上書きを反映する。"""
    return PyInstallerConfig(
        entry=options.entry if options.entry is not None else config.entry,
        spec=config.spec,
        name=options.name if options.name is not None else config.name,
        onefile=options.onefile if options.onefile is not None else config.onefile,
        windowed=options.windowed if options.windowed is not None else config.windowed,
        clean=config.clean,
        icon=config.icon,
        add_data=config.add_data,
        hidden_imports=config.hidden_imports,
        collect_submodules=config.collect_submodules,
        extra_args=config.extra_args,
    )


def build_pyinstaller_command(venv_python: Path, config: PyInstallerConfig) -> list[str]:
    """PyInstaller 実行コマンド列を組み立てる。"""
    cmd = [str(venv_python), "-m", "PyInstaller", "--noconfirm"]
    if config.clean:
        cmd.append("--clean")

    if config.spec:
        cmd.append(config.spec)
        cmd.extend(config.extra_args)
        return cmd

    if not config.entry:
        raise ValueError(
            "ビルド対象が未指定です。pyproject.toml の [tool.pyinstaller].entry "
            "（または spec）を設定するか、--entry を指定してください。"
        )

    cmd.append("--onefile" if config.onefile else "--onedir")
    if config.windowed:
        cmd.append("--windowed")
    if config.name:
        cmd.extend(["--name", config.name])
    if config.icon:
        cmd.extend(["--icon", config.icon])
    for item in config.add_data:
        cmd.extend(["--add-data", item])
    for module in config.hidden_imports:
        cmd.extend(["--hidden-import", module])
    for pkg in config.collect_submodules:
        cmd.extend(["--collect-submodules", pkg])
    cmd.extend(config.extra_args)
    cmd.append(config.entry)
    return cmd


def _resolve_project_venv_python(root_dir: Path) -> Path:
    venv_dir = root_dir / ".venv"
    candidates = (
        get_venv_python(venv_dir),
        venv_dir / "bin" / "python",
    )
    for candidate in candidates:
        if candidate.is_file():
            return candidate
    raise FileNotFoundError(
        f".venv の Python が見つかりません: {venv_dir}\n"
        "先に setup_env.py を実行して仮想環境を作成してください。"
    )


def _ensure_pyinstaller_available(
    venv_python: Path,
    *,
    root_dir: Path,
    dry_run: bool,
) -> None:
    if dry_run:
        return
    result = run_command(
        [str(venv_python), "-m", "PyInstaller", "--version"],
        cwd=root_dir,
        check=False,
    )
    if result.returncode != 0:
        raise RuntimeError(
            ".venv 内に PyInstaller がインストールされていません。\n"
            "pyproject.toml の [dependency-groups]（build または dev）に "
            '"pyinstaller" を追加し、setup_env.py を実行してください。'
        )


def run_build(options: BuildOptions, *, logger: Logger | None = None) -> int:
    """設定を読み込み .venv 内で exe ビルドを実行する。"""
    log = logger or Logger(prefix="build", dry_run=options.dry_run)
    root_dir = options.root_dir.resolve()

    try:
        config = merge_options(load_pyinstaller_config(root_dir), options)
        venv_python = _resolve_project_venv_python(root_dir)
        command = build_pyinstaller_command(venv_python, config)
        _ensure_pyinstaller_available(venv_python, root_dir=root_dir, dry_run=options.dry_run)
        log.info(f"exe をビルドします: {' '.join(command)}")
        run_command(command, cwd=root_dir, capture_output=False, dry_run=options.dry_run)
    except (
        CommandError,
        FileNotFoundError,
        RuntimeError,
        ValueError,
        tomllib.TOMLDecodeError,
    ) as exc:
        log.error(str(exc))
        return 1

    log.info(f"ビルドが完了しました: {root_dir / 'dist'}")
    return 0


def build_parser() -> argparse.ArgumentParser:
    """CLI 引数パーサーを構築する。"""
    parser = argparse.ArgumentParser(
        description="pyproject.toml の [tool.pyinstaller] 設定で exe をビルドします。",
    )
    parser.add_argument("--root", default=".", help="対象プロジェクトルート（デフォルト: .）")
    parser.add_argument("--entry", default=None, help="エントリポイントの Python ファイル")
    parser.add_argument("--name", default=None, help="出力する実行ファイル名")

    mode_group = parser.add_mutually_exclusive_group()
    mode_group.add_argument("--onefile", action="store_true", help="--onefile 形式でビルドする")
    mode_group.add_argument("--onedir", action="store_true", help="--onedir 形式でビルドする")

    console_group = parser.add_mutually_exclusive_group()
    console_group.add_argument(
        "--windowed",
        action="store_true",
        help="GUI アプリ向けにコンソールを非表示にする",
    )
    console_group.add_argument(
        "--console",
        action="store_true",
        help="コンソールを表示する",
    )

    parser.add_argument("--dry-run", action="store_true", help="実行コマンドのみ表示する")
    parser.add_argument("--test", action="store_true", help="単体テストを実行する")
    return parser


def parse_args(argv: Sequence[str] | None = None) -> _ParsedArgs:
    """CLI 引数を解析する。"""
    args = build_parser().parse_args(list(argv) if argv is not None else None)
    onefile: bool | None = True if args.onefile else (False if args.onedir else None)
    windowed: bool | None = True if args.windowed else (False if args.console else None)
    return _ParsedArgs(
        options=BuildOptions(
            root_dir=Path(args.root).resolve(),
            entry=args.entry,
            name=args.name,
            onefile=onefile,
            windowed=windowed,
            dry_run=bool(args.dry_run),
        ),
        run_tests=bool(args.test),
    )


def main(argv: Sequence[str] | None = None) -> int:
    """CLI エントリポイント。"""
    parsed = parse_args(argv)
    if parsed.run_tests:
        suite = unittest.defaultTestLoader.loadTestsFromModule(sys.modules[__name__])
        result = unittest.TextTestRunner(verbosity=2).run(suite)
        return 0 if result.wasSuccessful() else 1
    return run_build(parsed.options)


class TestBuildExe(unittest.TestCase):
    """build_exe モジュールの単体テスト。"""

    def _create_fake_venv(self, root: Path) -> Path:
        py = get_venv_python(root / ".venv")
        py.parent.mkdir(parents=True, exist_ok=True)
        py.write_text("", encoding="utf-8")
        return py

    def test_load_config_reads_tool_pyinstaller_and_project_name(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "pyproject.toml").write_text(
                '[project]\nname = "demo-tool"\n\n'
                "[tool.pyinstaller]\n"
                'entry = "src/main.py"\n'
                "onefile = true\n"
                "windowed = true\n"
                'icon = "assets/app.ico"\n'
                'add_data = ["assets;assets"]\n'
                'hidden_imports = ["pkg.mod"]\n'
                'collect_submodules = ["pkg"]\n',
                encoding="utf-8",
            )
            cfg = load_pyinstaller_config(root)
            self.assertEqual(cfg.name, "demo-tool")
            self.assertEqual(cfg.entry, "src/main.py")
            self.assertTrue(cfg.onefile)
            self.assertTrue(cfg.windowed)
            self.assertEqual(cfg.icon, "assets/app.ico")
            self.assertEqual(cfg.add_data, ("assets;assets",))
            self.assertEqual(cfg.hidden_imports, ("pkg.mod",))
            self.assertEqual(cfg.collect_submodules, ("pkg",))

    def test_build_command_uses_spec_when_configured(self) -> None:
        cfg = PyInstallerConfig(
            spec="demo.spec",
            entry="src/main.py",
            clean=False,
            extra_args=("--log-level=WARN",),
        )
        cmd = build_pyinstaller_command(Path("C:/app/.venv/Scripts/python.exe"), cfg)
        self.assertEqual(
            cmd,
            [
                str(Path("C:/app/.venv/Scripts/python.exe")),
                "-m",
                "PyInstaller",
                "--noconfirm",
                "demo.spec",
                "--log-level=WARN",
            ],
        )

    def test_run_build_fails_gracefully_without_pyinstaller_setting(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            self._create_fake_venv(root)
            (root / "pyproject.toml").write_text(
                '[project]\nname = "plain-app"\n', encoding="utf-8"
            )
            code = run_build(BuildOptions(root_dir=root, dry_run=True))
            self.assertEqual(code, 1)

    def test_run_build_fails_when_venv_missing(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "pyproject.toml").write_text(
                '[tool.pyinstaller]\nentry = "main.py"\n',
                encoding="utf-8",
            )
            code = run_build(BuildOptions(root_dir=root))
            self.assertEqual(code, 1)

    def test_run_build_fails_when_pyinstaller_not_installed(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            self._create_fake_venv(root)
            (root / "pyproject.toml").write_text(
                '[tool.pyinstaller]\nentry = "main.py"\n',
                encoding="utf-8",
            )
            with patch.object(
                sys.modules[__name__],
                "run_command",
                return_value=CommandResult(command=("python",), returncode=1),
            ):
                code = run_build(BuildOptions(root_dir=root))
                self.assertEqual(code, 1)

    def test_run_build_succeeds_with_cli_overrides(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            py = self._create_fake_venv(root)
            (root / "pyproject.toml").write_text(
                '[project]\nname = "app"\n\n[tool.pyinstaller]\nentry = "src/main.py"\n',
                encoding="utf-8",
            )
            with patch.object(
                sys.modules[__name__],
                "run_command",
                return_value=CommandResult(command=("python",), returncode=0),
            ) as mock_run:
                code = run_build(
                    BuildOptions(root_dir=root, onefile=True, windowed=True, name="custom")
                )
                self.assertEqual(code, 0)
                self.assertEqual(mock_run.call_count, 2)
                build_cmd = mock_run.call_args_list[1].args[0]
                self.assertEqual(
                    build_cmd,
                    [
                        str(py),
                        "-m",
                        "PyInstaller",
                        "--noconfirm",
                        "--clean",
                        "--onefile",
                        "--windowed",
                        "--name",
                        "custom",
                        "src/main.py",
                    ],
                )


if __name__ == "__main__":
    raise SystemExit(main())
