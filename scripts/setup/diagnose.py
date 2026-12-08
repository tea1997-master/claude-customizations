"""セットアップ前の前提診断モジュール。

サブモジュール配置の `.claude/` と PreToolUse フックが前提とする環境を確認し、警告文のリストを返す。
診断は読み取りのみで、警告があってもセットアップは継続する。
"""

from __future__ import annotations

import shutil
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

if __package__ in (None, ""):
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

MIN_PYTHON = (3, 11)


def diagnose_prerequisites(target_dir: Path) -> list[str]:
    """前提を満たさない項目の警告文を返す（問題がなければ空リスト）。"""
    warnings: list[str] = []

    if sys.version_info < MIN_PYTHON:
        warnings.append(
            f"Python {MIN_PYTHON[0]}.{MIN_PYTHON[1]} 以上が必要です（現在 {sys.version.split()[0]}）"
        )

    python_path = shutil.which("python")
    if python_path is None:
        warnings.append(
            "`python` が PATH にありません。PreToolUse フックが失敗し、"
            "シェルコマンドが全てブロックされます（Windows ストアのスタブではなく実体を PATH へ）"
        )
    elif "/windowsapps/" in python_path.replace("\\", "/").lower():
        warnings.append(
            f"`python` が Windows ストアのスタブ（{python_path}）を指しています。"
            "Python 未導入時はフックが失敗し、シェルコマンドが全てブロックされます"
            "（実体の python.exe を PATH の先頭へ置くか、アプリ実行エイリアスを無効化する）"
        )

    gitmodules = target_dir / ".gitmodules"
    if gitmodules.is_file() and ".claude" in gitmodules.read_text(encoding="utf-8", errors="replace"):
        if not (target_dir / ".claude" / "settings.json").is_file():
            warnings.append(
                "サブモジュール `.claude` が未初期化です。`git submodule update --init` を実行してください"
            )

    gitignore = target_dir / ".gitignore"
    lines = (
        {line.strip() for line in gitignore.read_text(encoding="utf-8").splitlines()}
        if gitignore.is_file()
        else set()
    )
    if not lines & {"playground", "playground/", "/playground", "/playground/"}:
        warnings.append("`playground/` が .gitignore に未記載です（このセットアップで追記します）")

    return warnings


class TestDiagnosePrerequisites(unittest.TestCase):
    """diagnose_prerequisites の単体テスト。"""

    def test_clean_environment_has_no_warnings(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / ".gitignore").write_text("playground/\n", encoding="utf-8")
            with patch("shutil.which", return_value="python"):
                self.assertEqual(diagnose_prerequisites(root), [])

    def test_warns_when_python_missing_from_path(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / ".gitignore").write_text("playground/\n", encoding="utf-8")
            with patch("shutil.which", return_value=None):
                warnings = diagnose_prerequisites(root)
            self.assertEqual(len(warnings), 1)
            self.assertIn("PATH", warnings[0])

    def test_warns_when_python_is_windows_store_stub(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / ".gitignore").write_text("playground/\n", encoding="utf-8")
            stub = "C:/Users/u/AppData/Local/Microsoft/WindowsApps/python.exe"
            with patch("shutil.which", return_value=stub):
                warnings = diagnose_prerequisites(root)
            self.assertEqual(len(warnings), 1)
            self.assertIn("スタブ", warnings[0])

    def test_warns_when_playground_not_ignored(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            with patch("shutil.which", return_value="python"):
                warnings = diagnose_prerequisites(Path(tmp))
            self.assertEqual(len(warnings), 1)
            self.assertIn("playground", warnings[0])

    def test_warns_when_submodule_not_initialized(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / ".gitignore").write_text("playground/\n", encoding="utf-8")
            (root / ".gitmodules").write_text(
                '[submodule ".claude"]\n\tpath = .claude\n\turl = x\n', encoding="utf-8"
            )
            with patch("shutil.which", return_value="python"):
                self.assertEqual(len(diagnose_prerequisites(root)), 1)
                (root / ".claude").mkdir()
                (root / ".claude" / "settings.json").write_text("{}", encoding="utf-8")
                self.assertEqual(diagnose_prerequisites(root), [])


if __name__ == "__main__":
    unittest.main()
