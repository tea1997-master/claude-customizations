"""Ruff・テスト・禁止パターン監査を一括実行する品質ゲートスクリプト。"""

from __future__ import annotations

import argparse
import re
import shutil
import sys
from collections.abc import Sequence
from pathlib import Path

if __package__ in (None, ""):
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from scripts.common.log import Logger
from scripts.common.loopback import check_loopback_available
from scripts.common.runner import CommandError, run_command

IGNORE_DIRS: set[str] = {
    ".git",
    ".venv",
    ".claude",
    ".ruff_cache",
    ".pytest_cache",
    "__pycache__",
    "node_modules",
    "playground",
}

SUPPRESSION_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("Lint無効化(# noqa)", re.compile(r"#\s*noqa\b")),
    ("型チェック無効化(# type: ignore)", re.compile(r"#\s*type:\s*ignore\b")),
    ("ESLint無効化", re.compile(r"eslint-disable")),
    ("テストスキップ(@pytest.mark.skip)", re.compile(r"@pytest\.mark\.skip\b")),
    ("テストスキップ(@unittest.skip)", re.compile(r"@unittest\.skip\b")),
)

AUDIT_EXTENSIONS: set[str] = {".py", ".js", ".jsx", ".ts", ".tsx", ".vue", ".svelte"}


def resolve_venv_tool(root_dir: Path, tool_name: str) -> str | None:
    """`.venv` 内または PATH から実行可能ツールのパスを探す。"""
    candidates = [
        root_dir / ".venv" / "Scripts" / f"{tool_name}.exe",
        root_dir / ".venv" / "Scripts" / tool_name,
        root_dir / ".venv" / "bin" / tool_name,
    ]
    for candidate in candidates:
        if candidate.is_file():
            return str(candidate)
    return shutil.which(tool_name)


def resolve_venv_python(root_dir: Path) -> str:
    """`.venv` 内の Python または現在のインタプリタを返す。"""
    for candidate in (
        root_dir / ".venv" / "Scripts" / "python.exe",
        root_dir / ".venv" / "bin" / "python",
    ):
        if candidate.is_file():
            return str(candidate)
    return sys.executable


def audit_suppressions(root_dir: Path) -> list[str]:
    """製品コード・テスト内の Lint 無効化やテストスキップを検出する。"""
    findings: list[str] = []
    for path in sorted(root_dir.rglob("*")):
        if not path.is_file() or path.suffix not in AUDIT_EXTENSIONS:
            continue
        rel_parts = path.relative_to(root_dir).parts
        if any(part in IGNORE_DIRS for part in rel_parts):
            continue
        # チェッカー自身のパターン定義・テスト用文字列の誤検知を防ぐ
        if rel_parts[:2] == ("scripts", "check"):
            continue
        try:
            content = path.read_text(encoding="utf-8")
        except OSError:
            continue
        for line_no, line in enumerate(content.splitlines(), start=1):
            for label, pattern in SUPPRESSION_PATTERNS:
                if pattern.search(line):
                    findings.append(f"{path}:{line_no}: {label} を検出しました")
    return findings


def has_pytest_cov(root_dir: Path) -> bool:
    """対象環境の Python に pytest-cov が導入されているか確認する。"""
    py_bin = resolve_venv_python(root_dir)
    result = run_command(
        [py_bin, "-c", "import pytest_cov"],
        cwd=root_dir,
        check=False,
        capture_output=True,
    )
    return result.returncode == 0


def run_quality_checks(
    root_dir: Path,
    *,
    skip_ruff: bool = False,
    skip_tests: bool = False,
    skip_audit: bool = False,
    allow_suppressions: bool = False,
    include_e2e: bool = False,
    coverage: bool = False,
    cov_fail_under: float | None = None,
    logger: Logger | None = None,
) -> int:
    """Ruff・テスト・抑制コメント監査を順次実行する。"""
    log = logger or Logger(prefix="check")
    exit_code = 0

    if not skip_ruff:
        ruff_bin = resolve_venv_tool(root_dir, "ruff")
        if ruff_bin:
            for subcmd in (["check", "."], ["format", "--check", "."]):
                try:
                    run_command([ruff_bin, *subcmd], cwd=root_dir, capture_output=False)
                except CommandError as exc:
                    log.error(str(exc))
                    exit_code = 1
        else:
            log.info("ruff が見つからないためスキップします")

    if not skip_tests:
        pytest_bin = resolve_venv_tool(root_dir, "pytest")
        if pytest_bin:
            pytest_args = ["-m", ""] if include_e2e else ["-m", "not e2e and not slow"]
            use_web_cov = False
            web_cov_dir = root_dir / "playground" / "coverage" / "web"

            if coverage:
                if has_pytest_cov(root_dir):
                    pytest_args.extend(["--cov", "--cov-report=term-missing"])
                    if cov_fail_under is not None:
                        pytest_args.append(f"--cov-fail-under={cov_fail_under}")
                else:
                    log.info("pytest-cov が未導入のため Python カバレッジ計測をスキップします")

                if include_e2e and (root_dir / "tests" / "e2e").is_dir():
                    use_web_cov = True
                    web_cov_dir.mkdir(parents=True, exist_ok=True)
                    for old_json in web_cov_dir.glob("*.json"):
                        old_json.unlink(missing_ok=True)

            env = {"DEVENV_WEB_COVERAGE_DIR": str(web_cov_dir)} if use_web_cov else None
            loopback_err = check_loopback_available() if include_e2e else None
            if loopback_err is not None:
                log.error(loopback_err)
                exit_code = 1
            else:
                try:
                    run_command(
                        [pytest_bin, *pytest_args],
                        cwd=root_dir,
                        env=env,
                        capture_output=False,
                    )
                except CommandError as exc:
                    if exc.result.returncode == 5 and not (root_dir / "tests").is_dir():
                        log.info("tests/ が存在せずテスト 0 件のため pytest をスキップします")
                    else:
                        log.error(str(exc))
                        exit_code = 1
                else:
                    if use_web_cov:
                        from scripts.check.web_coverage import report_web_coverage

                        if (
                            report_web_coverage(
                                root_dir, web_cov_dir, fail_under=cov_fail_under, logger=log
                            )
                            != 0
                        ):
                            exit_code = 1
        elif (root_dir / "tests").is_dir():
            py_bin = resolve_venv_python(root_dir)
            try:
                run_command(
                    [py_bin, "-m", "unittest", "discover", "-s", "tests", "-v"],
                    cwd=root_dir,
                    capture_output=False,
                )
            except CommandError as exc:
                log.error(str(exc))
                exit_code = 1
        else:
            log.info("pytest および tests/ が見つからないためテストをスキップします")

    if not skip_audit:
        findings = audit_suppressions(root_dir)
        for item in findings:
            if allow_suppressions:
                log.warn(item)
            else:
                log.error(item)
        if findings and not allow_suppressions:
            exit_code = 1

    return exit_code


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Ruff・テスト・禁止パターン監査を一括実行します。",
    )
    parser.add_argument("--root", default=".", help="対象プロジェクトルート（デフォルト: .）")
    parser.add_argument("--skip-ruff", action="store_true", help="Ruff 実行をスキップ")
    parser.add_argument("--skip-tests", action="store_true", help="テスト実行をスキップ")
    parser.add_argument("--skip-audit", action="store_true", help="抑制コメント監査をスキップ")
    parser.add_argument(
        "--allow-suppressions",
        action="store_true",
        help="抑制コメント・テストスキップを警告扱いにする",
    )
    parser.add_argument(
        "--e2e",
        action="store_true",
        help="e2e / slow マーカーを含む全テストを実行する",
    )
    parser.add_argument(
        "--cov",
        action="store_true",
        help="Python (pytest-cov) および E2E 時は HTML/CSS/JS カバレッジを計測する",
    )
    parser.add_argument(
        "--cov-fail-under",
        type=float,
        default=None,
        help="カバレッジ最低閾値 (%%) を上書き指定する",
    )
    args = parser.parse_args(list(argv) if argv is not None else None)
    return run_quality_checks(
        Path(args.root).resolve(),
        skip_ruff=args.skip_ruff,
        skip_tests=args.skip_tests,
        skip_audit=args.skip_audit,
        allow_suppressions=args.allow_suppressions,
        include_e2e=args.e2e,
        coverage=args.cov,
        cov_fail_under=args.cov_fail_under,
    )


if __name__ == "__main__":
    raise SystemExit(main())
