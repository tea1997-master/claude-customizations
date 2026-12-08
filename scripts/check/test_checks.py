"""scripts/check/ 配下スクリプトの単体テスト。"""

from __future__ import annotations

import io
import json
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from unittest.mock import patch

from scripts.check.audit_ui_rules import audit_ui_paths
from scripts.check.audit_ui_rules import main as audit_ui_main
from scripts.check.capture_screenshots import run_capture
from scripts.check.run_checks import audit_suppressions, run_quality_checks
from scripts.check.run_checks import main as run_checks_main
from scripts.check.web_coverage import (
    aggregate_web_coverage,
    report_web_coverage,
)
from scripts.check.web_coverage import (
    main as web_coverage_main,
)
from scripts.common.runner import CommandError, CommandResult


class TestCheckScripts(unittest.TestCase):
    """品質チェック・UI 監査スクリプトのテスト群。"""

    def test_audit_suppressions_detects_noqa_and_skip(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            app_py = root / "app.py"
            app_py.write_text("x = 1  # noqa\n", encoding="utf-8")
            test_py = root / "test_app.py"
            test_py.write_text("@pytest.mark.skip\ndef test_x(): pass\n", encoding="utf-8")
            # playground 内は無視される
            pg = root / "playground"
            pg.mkdir()
            (pg / "tmp.py").write_text("y = 1  # noqa\n", encoding="utf-8")

            findings = audit_suppressions(root)
            self.assertEqual(len(findings), 2)

    def test_run_quality_checks_invokes_ruff_and_pytest(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "main.py").write_text("x = 1\n", encoding="utf-8")
            with (
                patch("scripts.check.run_checks.resolve_venv_tool", side_effect=lambda _, t: t),
                patch("scripts.check.run_checks.check_loopback_available", return_value=None),
                patch(
                    "scripts.check.run_checks.run_command",
                    return_value=CommandResult(command=("ok",), returncode=0),
                ) as mock_run,
            ):
                code = run_quality_checks(root)
                self.assertEqual(code, 0)
                self.assertEqual(mock_run.call_count, 3)
                self.assertEqual(
                    mock_run.call_args_list[2].args[0],
                    ["pytest", "-m", "not e2e and not slow"],
                )

                mock_run.reset_mock()
                code_e2e = run_quality_checks(root, include_e2e=True)
                self.assertEqual(code_e2e, 0)
                self.assertEqual(
                    mock_run.call_args_list[2].args[0],
                    ["pytest", "-m", ""],
                )

    def test_audit_ui_rules_flags_screen_and_exempts_components(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            screens = root / "src" / "screens"
            components = root / "src" / "components"
            screens.mkdir(parents=True)
            components.mkdir(parents=True)

            bad = screens / "login.html"
            bad.write_text(
                '<button style="color: #fff">送信</button>\n',
                encoding="utf-8",
            )
            good_component = components / "button.html"
            good_component.write_text(
                '<button style="color: #fff">共通ボタン</button>\n',
                encoding="utf-8",
            )

            findings = audit_ui_paths([root / "src"], root)
            self.assertEqual(len(findings), 3)
            self.assertEqual(audit_ui_main([str(screens), "--root", str(root)]), 1)
            self.assertEqual(audit_ui_main([str(components), "--root", str(root)]), 0)

    def test_run_capture_skips_when_playwright_not_configured(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            self.assertEqual(run_capture(root), 0)

            (root / "tests" / "e2e").mkdir(parents=True)
            (root / "pyproject.toml").write_text(
                '[project]\nname = "cli"\ndependencies = []\n',
                encoding="utf-8",
            )
            self.assertEqual(run_capture(root), 0)

    def test_run_capture_incremental_manifest_and_cleanup(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "pyproject.toml").write_text(
                '[dependency-groups]\ne2e = ["pytest-playwright"]\n',
                encoding="utf-8",
            )
            e2e_dir = root / "tests" / "e2e"
            e2e_dir.mkdir(parents=True)
            src_dir = root / "src"
            src_dir.mkdir()
            login_html = src_dir / "login.html"
            login_html.write_text("<h1>Login v1</h1>", encoding="utf-8")

            test_login = e2e_dir / "test_login.py"
            test_login.write_text(
                'SCREENSHOT_DEPS = ["src/login.html"]\ndef test_login(): pass\n',
                encoding="utf-8",
            )
            test_dash = e2e_dir / "test_dashboard.py"
            test_dash.write_text("def test_dash(): pass\n", encoding="utf-8")

            screenshots_dir = root / "playground" / "screenshots"

            def fake_pytest_initial(cmd, *, cwd=None, env=None, capture_output=True):
                log_path = Path(env["DEVENV_SCREENSHOT_LOG"])
                for rel_test, screen, state in (
                    ("tests/e2e/test_login.py", "login", "default"),
                    ("tests/e2e/test_login.py", "login", "error"),
                    ("tests/e2e/test_dashboard.py", "dashboard", "default"),
                ):
                    img = screenshots_dir / screen / f"{state}.png"
                    img.parent.mkdir(parents=True, exist_ok=True)
                    img.write_bytes(b"PNG")
                    with log_path.open("a", encoding="utf-8") as fh:
                        fh.write(f'{{"test": "{rel_test}", "image": "{screen}/{state}.png"}}\n')
                return CommandResult(command=tuple(cmd), returncode=0)

            with (
                patch("scripts.check.capture_screenshots.resolve_venv_tool", return_value="pytest"),
                patch(
                    "scripts.check.capture_screenshots.check_loopback_available",
                    return_value=None,
                ),
                patch(
                    "scripts.check.capture_screenshots.run_command",
                    side_effect=fake_pytest_initial,
                ) as mock_run,
            ):
                self.assertEqual(run_capture(root), 0)
                self.assertEqual(mock_run.call_count, 1)
                self.assertTrue((screenshots_dir / "login" / "default.png").is_file())
                self.assertTrue((screenshots_dir / "login" / "error.png").is_file())
                self.assertTrue((screenshots_dir / "dashboard" / "default.png").is_file())
                self.assertTrue((screenshots_dir / "index.html").is_file())

                # 2回目: 変更なしなら pytest は呼ばれない
                mock_run.reset_mock()
                self.assertEqual(run_capture(root), 0)
                self.assertEqual(mock_run.call_count, 0)

            # 依存ファイル変更 + test_dashboard.py 削除 + login/error 状態削除
            login_html.write_text("<h1>Login v2</h1>", encoding="utf-8")
            test_dash.unlink()

            def fake_pytest_update(cmd, *, cwd=None, env=None, capture_output=True):
                # test_login.py のみ実行される
                self.assertEqual(len(cmd), 4)
                self.assertTrue(cmd[3].endswith("test_login.py"))
                log_path = Path(env["DEVENV_SCREENSHOT_LOG"])
                img = screenshots_dir / "login" / "default.png"
                img.write_bytes(b"PNG2")
                with log_path.open("a", encoding="utf-8") as fh:
                    fh.write('{"test": "tests/e2e/test_login.py", "image": "login/default.png"}\n')
                return CommandResult(command=tuple(cmd), returncode=0)

            with (
                patch("scripts.check.capture_screenshots.resolve_venv_tool", return_value="pytest"),
                patch(
                    "scripts.check.capture_screenshots.check_loopback_available",
                    return_value=None,
                ),
                patch(
                    "scripts.check.capture_screenshots.run_command",
                    side_effect=fake_pytest_update,
                ),
            ):
                self.assertEqual(run_capture(root), 0)
                self.assertTrue((screenshots_dir / "login" / "default.png").is_file())
                self.assertFalse((screenshots_dir / "login" / "error.png").exists())
                self.assertFalse((screenshots_dir / "dashboard").exists())

    def test_run_quality_checks_coverage_options(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "main.py").write_text("x = 1\n", encoding="utf-8")
            with (
                patch("scripts.check.run_checks.resolve_venv_tool", side_effect=lambda _, t: t),
                patch("scripts.check.run_checks.has_pytest_cov", return_value=True),
                patch(
                    "scripts.check.run_checks.run_command",
                    return_value=CommandResult(command=("ok",), returncode=0),
                ) as mock_run,
            ):
                code = run_quality_checks(root, coverage=True, cov_fail_under=85.0)
                self.assertEqual(code, 0)
                self.assertEqual(
                    mock_run.call_args_list[2].args[0],
                    [
                        "pytest",
                        "-m",
                        "not e2e and not slow",
                        "--cov",
                        "--cov-report=term-missing",
                        "--cov-fail-under=85.0",
                    ],
                )

            # pytest-cov 未導入時は --cov を付けずにスキップする
            with (
                patch("scripts.check.run_checks.resolve_venv_tool", side_effect=lambda _, t: t),
                patch("scripts.check.run_checks.has_pytest_cov", return_value=False),
                patch(
                    "scripts.check.run_checks.run_command",
                    return_value=CommandResult(command=("ok",), returncode=0),
                ) as mock_run,
            ):
                code = run_quality_checks(root, coverage=True)
                self.assertEqual(code, 0)
                self.assertEqual(
                    mock_run.call_args_list[2].args[0],
                    ["pytest", "-m", "not e2e and not slow"],
                )

    def test_web_coverage_aggregates_html_css_js_without_node(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            src = root / "src"
            src.mkdir()
            js_file = src / "app.js"
            js_text = "function ok() {\n  return 1;\n}\nfunction unused() {\n  return 2;\n}\n"
            js_file.write_text(js_text, encoding="utf-8")

            css_file = src / "style.css"
            css_text = ".btn { color: red; }\n.unused { display: none; }\n"
            css_file.write_text(css_text, encoding="utf-8")

            (src / "login.html").write_text("<h1>Login</h1>\n", encoding="utf-8")
            (src / "admin.html").write_text("<h1>Admin</h1>\n", encoding="utf-8")
            # src/ がある場合はルート直下の紹介用 HTML 等は集計対象外になる
            (root / "introduce.html").write_text("<h1>Intro</h1>\n", encoding="utf-8")

            cov_dir = root / "playground" / "coverage" / "web"
            cov_dir.mkdir(parents=True)
            unused_start = js_text.index("function unused")
            css_first_end = css_text.index("\n")
            payload = {
                "urls": ["http://127.0.0.1:8000/login.html"],
                "js": [
                    {
                        "url": "http://127.0.0.1:8000/src/app.js",
                        "functions": [
                            {
                                "ranges": [
                                    {"startOffset": 0, "endOffset": len(js_text), "count": 1},
                                    {
                                        "startOffset": unused_start,
                                        "endOffset": len(js_text),
                                        "count": 0,
                                    },
                                ]
                            }
                        ],
                    }
                ],
                "css": [
                    {
                        "url": "http://127.0.0.1:8000/src/style.css",
                        "ranges": [
                            {"startOffset": 0, "endOffset": css_first_end, "used": True},
                            {
                                "startOffset": css_first_end + 1,
                                "endOffset": len(css_text),
                                "used": False,
                            },
                        ],
                    }
                ],
            }
            (cov_dir / "cov_1.json").write_text(json.dumps(payload), encoding="utf-8")

            results = aggregate_web_coverage(root, cov_dir)
            by_path = {r.rel_path: r for r in results}
            self.assertEqual(by_path["src/app.js"].covered_units, 3)
            self.assertEqual(by_path["src/app.js"].total_units, 6)
            self.assertEqual(by_path["src/app.js"].missing_lines, (4, 5, 6))
            self.assertEqual(by_path["src/style.css"].covered_units, 1)
            self.assertEqual(by_path["src/style.css"].total_units, 2)
            self.assertEqual(by_path["src/login.html"].covered_units, 1)
            self.assertEqual(by_path["src/admin.html"].covered_units, 0)
            self.assertNotIn("introduce.html", by_path)

            self.assertEqual(report_web_coverage(root, cov_dir, fail_under=40.0), 0)
            self.assertEqual(report_web_coverage(root, cov_dir, fail_under=80.0), 1)

    def test_run_quality_checks_skips_exit5_when_tests_dir_missing(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "main.py").write_text("x = 1\n", encoding="utf-8")

            def fake_run(cmd, *, cwd=None, env=None, capture_output=True):
                if cmd[0] == "pytest":
                    raise CommandError(CommandResult(command=tuple(cmd), returncode=5))
                return CommandResult(command=tuple(cmd), returncode=0)

            with (
                patch("scripts.check.run_checks.resolve_venv_tool", side_effect=lambda _, t: t),
                patch("scripts.check.run_checks.run_command", side_effect=fake_run),
            ):
                self.assertEqual(run_quality_checks(root), 0)

                (root / "tests").mkdir()
                self.assertEqual(run_quality_checks(root), 1)

    def test_run_quality_checks_e2e_fails_fast_when_loopback_blocked(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "main.py").write_text("x = 1\n", encoding="utf-8")
            with (
                patch("scripts.check.run_checks.resolve_venv_tool", side_effect=lambda _, t: t),
                patch(
                    "scripts.check.run_checks.check_loopback_available",
                    return_value="WinError 10013 blocked",
                ),
                patch("scripts.check.run_checks.run_command") as mock_run,
            ):
                code = run_quality_checks(root, skip_ruff=True, skip_audit=True, include_e2e=True)
                self.assertEqual(code, 1)
                mock_run.assert_not_called()

    def test_run_capture_fails_fast_when_loopback_blocked(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "pyproject.toml").write_text(
                '[dependency-groups]\ne2e = ["pytest-playwright"]\n',
                encoding="utf-8",
            )
            e2e_dir = root / "tests" / "e2e"
            e2e_dir.mkdir(parents=True)
            (e2e_dir / "test_sample.py").write_text("def test_ok(): pass\n", encoding="utf-8")
            with (
                patch("scripts.check.capture_screenshots.resolve_venv_tool", return_value="pytest"),
                patch(
                    "scripts.check.capture_screenshots.check_loopback_available",
                    return_value="WinError 10013 blocked",
                ),
                patch("scripts.check.capture_screenshots.run_command") as mock_run,
            ):
                self.assertEqual(run_capture(root), 1)
                mock_run.assert_not_called()

    def test_cli_help_exits_zero(self) -> None:
        for fn in (run_checks_main, web_coverage_main):
            buf = io.StringIO()
            with redirect_stdout(buf), self.assertRaises(SystemExit) as ctx:
                fn(["--help"])
            self.assertEqual(ctx.exception.code, 0)


if __name__ == "__main__":
    unittest.main()
