"""pyproject.toml の生成および依存パッケージ読み取りモジュール。"""

from __future__ import annotations

import re
import sys
import tempfile
import tomllib
import unittest
from pathlib import Path

if __package__ in (None, ""):
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from scripts.common.fs import WriteStatus, write_text_file
from scripts.common.log import Logger

DEFAULT_DEV_PACKAGES: tuple[str, ...] = ("ruff", "pytest", "pytest-xdist", "pytest-cov")


def default_requires_python() -> str:
    """実行中の Python バージョンから既定の requires-python を返す。"""
    return f">={sys.version_info.major}.{sys.version_info.minor}"


def normalize_project_name(raw_name: str) -> str:
    """ディレクトリ名などから安全な PEP 508 準拠のプロジェクト名を生成する。"""
    cleaned = re.sub(r"[^A-Za-z0-9._-]+", "-", raw_name.strip()).strip("-._").lower()
    return cleaned or "my-project"


def _ruff_target_version(requires_python: str) -> str:
    """requires-python 文字列から Ruff の target-version を推定する。"""
    match = re.search(r"(\d+)\.(\d+)", requires_python)
    if not match:
        return f"py{sys.version_info.major}{sys.version_info.minor}"
    major, minor = match.group(1), match.group(2)
    return f"py{major}{minor}"


def render_pyproject_toml(
    project_name: str,
    *,
    requires_python: str | None = None,
    dev_packages: list[str] | None = None,
) -> str:
    """pyproject.toml の内容をレンダリングする。"""
    safe_name = normalize_project_name(project_name)
    req_py = requires_python or default_requires_python()
    packages = list(dict.fromkeys(dev_packages or DEFAULT_DEV_PACKAGES))
    dev_deps_lines = ",\n".join(f'    "{pkg}"' for pkg in packages)
    target_ver = _ruff_target_version(req_py)

    return (
        f"[project]\n"
        f'name = "{safe_name}"\n'
        f'version = "0.1.0"\n'
        f'description = ""\n'
        f'requires-python = "{req_py}"\n'
        f"dependencies = []\n\n"
        f"[dependency-groups]\n"
        f"dev = [\n"
        f"{dev_deps_lines},\n"
        f"]\n\n"
        f"[tool.ruff]\n"
        f"line-length = 100\n"
        f'target-version = "{target_ver}"\n\n'
        f"[tool.ruff.lint]\n"
        f'select = ["E", "F", "I", "UP", "B"]\n\n'
        f"[tool.pytest.ini_options]\n"
        f'testpaths = ["tests"]\n'
        f"addopts = \"-m 'not e2e and not slow'\"\n"
        f"markers = [\n"
        f'    "e2e: Playwright 等のブラウザ結合テスト",\n'
        f'    "slow: 実行時間が長い重量テスト",\n'
        f"]\n\n"
        f"[tool.coverage.run]\n"
        f'source = ["src"]\n'
        f"branch = true\n"
        f'omit = ["tests/*", "playground/*", ".claude/*"]\n\n'
        f"[tool.coverage.report]\n"
        f"fail_under = 80\n"
        f"show_missing = true\n"
        f"skip_covered = true\n"
    )


def read_pyproject_dependencies(pyproject_path: Path) -> list[str]:
    """pyproject.toml から project.dependencies と dependency-groups を読み取る。

    ファイルが存在しない場合は既定の開発パッケージ (ruff) を返す。
    """
    if not pyproject_path.exists():
        return list(DEFAULT_DEV_PACKAGES)

    data = tomllib.loads(pyproject_path.read_text(encoding="utf-8"))
    collected: list[str] = []

    project = data.get("project")
    if isinstance(project, dict):
        deps = project.get("dependencies")
        if isinstance(deps, list):
            collected.extend(
                item.strip() for item in deps if isinstance(item, str) and item.strip()
            )

    dep_groups = data.get("dependency-groups")
    if isinstance(dep_groups, dict):
        for group_items in dep_groups.values():
            if isinstance(group_items, list):
                collected.extend(
                    item.strip() for item in group_items if isinstance(item, str) and item.strip()
                )

    return list(dict.fromkeys(collected))


def setup_pyproject(
    target_dir: Path,
    *,
    force: bool = False,
    dry_run: bool = False,
    logger: Logger | None = None,
) -> WriteStatus:
    """対象ディレクトリに pyproject.toml を生成する。"""
    log = logger or Logger(prefix="pyproject", dry_run=dry_run)
    pyproject_path = target_dir / "pyproject.toml"
    content = render_pyproject_toml(target_dir.resolve().name)
    status = write_text_file(pyproject_path, content, force=force, dry_run=dry_run)

    if status == "skipped":
        log.info(f"pyproject.toml は既に存在するためスキップしました: {pyproject_path}")
    elif status == "dry-run":
        log.info(f"pyproject.toml を生成予定です: {pyproject_path}")
    elif status == "overwritten":
        log.info(f"pyproject.toml を上書きしました: {pyproject_path}")
    else:
        log.info(f"pyproject.toml を生成しました: {pyproject_path}")

    return status


class TestPyprojectSetup(unittest.TestCase):
    """pyproject モジュールの単体テスト。"""

    def test_normalize_project_name(self) -> None:
        self.assertEqual(normalize_project_name("My App_01"), "my-app_01")
        self.assertEqual(normalize_project_name("___"), "my-project")
        self.assertEqual(
            normalize_project_name("claude-customizations"),
            "claude-customizations",
        )

    def test_render_pyproject_toml_contains_ruff_and_packages(self) -> None:
        toml_text = render_pyproject_toml(
            "Sample App",
            requires_python=">=3.11",
            dev_packages=["ruff", "pytest", "ruff"],
        )
        self.assertIn('name = "sample-app"', toml_text)
        self.assertIn('requires-python = ">=3.11"', toml_text)
        self.assertIn('target-version = "py311"', toml_text)
        self.assertIn('"ruff"', toml_text)
        self.assertIn('"pytest"', toml_text)
        self.assertEqual(toml_text.count('"ruff"'), 1)
        self.assertIn("[tool.pytest.ini_options]", toml_text)
        self.assertIn("not e2e and not slow", toml_text)
        self.assertIn("[tool.coverage.run]", toml_text)
        self.assertIn("fail_under = 80", toml_text)

    def test_read_pyproject_dependencies_reads_project_and_groups(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            pyproject = Path(tmp) / "pyproject.toml"
            # 未存在時はデフォルト
            self.assertEqual(
                read_pyproject_dependencies(pyproject),
                ["ruff", "pytest", "pytest-xdist", "pytest-cov"],
            )

            pyproject.write_text(
                "[project]\n"
                'name = "app"\n'
                'dependencies = ["fastapi>=0.115", "httpx"]\n\n'
                "[dependency-groups]\n"
                'dev = ["ruff", "pytest", "httpx", {include-group = "other"}]\n',
                encoding="utf-8",
            )
            deps = read_pyproject_dependencies(pyproject)
            self.assertEqual(deps, ["fastapi>=0.115", "httpx", "ruff", "pytest"])

    def test_read_pyproject_dependencies_raises_on_invalid_toml(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            pyproject = Path(tmp) / "pyproject.toml"
            pyproject.write_text("[project\ninvalid", encoding="utf-8")
            with self.assertRaises(tomllib.TOMLDecodeError):
                read_pyproject_dependencies(pyproject)

    def test_setup_pyproject_create_skip_and_force(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "demo-app"
            root.mkdir()
            self.assertEqual(setup_pyproject(root), "created")
            pyproject = root / "pyproject.toml"
            self.assertTrue(pyproject.exists())

            pyproject.write_text("custom", encoding="utf-8")
            self.assertEqual(setup_pyproject(root), "skipped")
            self.assertEqual(pyproject.read_text(encoding="utf-8"), "custom")

            self.assertEqual(setup_pyproject(root, force=True), "overwritten")
            self.assertIn('name = "demo-app"', pyproject.read_text(encoding="utf-8"))

    def test_setup_pyproject_dry_run(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            status = setup_pyproject(root, dry_run=True)
            self.assertEqual(status, "dry-run")
            self.assertFalse((root / "pyproject.toml").exists())


if __name__ == "__main__":
    unittest.main()
