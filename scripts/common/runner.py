"""外部コマンド実行の共通ユーティリティ。

サブプロセスの実行結果・エラーハンドリング・ドライラン対応を一元化する。
"""

from __future__ import annotations

import os
import subprocess
import unittest
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from unittest.mock import MagicMock, patch


@dataclass(frozen=True)
class CommandResult:
    """コマンド実行結果。"""

    command: tuple[str, ...]
    returncode: int
    stdout: str = ""
    stderr: str = ""


class CommandError(RuntimeError):
    """コマンド実行失敗時に送出する例外。"""

    def __init__(self, result: CommandResult) -> None:
        self.result = result
        cmd_str = " ".join(result.command)
        detail = result.stderr.strip() or result.stdout.strip() or "出力なし"
        super().__init__(
            f"コマンド実行に失敗しました (exit={result.returncode}): {cmd_str}\n{detail}"
        )


def run_command(
    command: Sequence[str],
    *,
    cwd: Path | None = None,
    env: Mapping[str, str] | None = None,
    check: bool = True,
    capture_output: bool = True,
    dry_run: bool = False,
) -> CommandResult:
    """外部コマンドを実行する。

    Args:
        command: 実行するコマンドと引数の列。
        cwd: 作業ディレクトリ。
        check: True の場合、終了コードが 0 以外なら ``CommandError`` を送出する。
        capture_output: 標準出力・標準エラー出力をキャプチャするか。
        dry_run: True の場合、実際には実行せず成功扱いの結果を返す。
    """
    cmd_tuple = tuple(str(part) for part in command)
    if not cmd_tuple:
        raise ValueError("command は空にできません")

    if dry_run:
        return CommandResult(command=cmd_tuple, returncode=0)

    merged_env = {**os.environ, **env} if env is not None else None

    try:
        completed = subprocess.run(
            cmd_tuple,
            cwd=str(cwd) if cwd is not None else None,
            env=merged_env,
            check=False,
            capture_output=capture_output,
            text=True,
            encoding="utf-8",
            errors="replace",
        )
    except FileNotFoundError as exc:
        result = CommandResult(
            command=cmd_tuple,
            returncode=127,
            stderr=f"コマンドが見つかりません: {cmd_tuple[0]} ({exc})",
        )
        if check:
            raise CommandError(result) from exc
        return result

    result = CommandResult(
        command=cmd_tuple,
        returncode=completed.returncode,
        stdout=completed.stdout or "",
        stderr=completed.stderr or "",
    )
    if check and result.returncode != 0:
        raise CommandError(result)
    return result


class TestRunnerUtils(unittest.TestCase):
    """runner モジュールの単体テスト。"""

    def test_empty_command_raises_value_error(self) -> None:
        with self.assertRaises(ValueError):
            run_command([])

    def test_dry_run_skips_subprocess(self) -> None:
        with patch("subprocess.run") as mock_run:
            res = run_command(["python", "--version"], dry_run=True)
            mock_run.assert_not_called()
            self.assertEqual(res.returncode, 0)
            self.assertEqual(res.command, ("python", "--version"))

    def test_success_returns_output(self) -> None:
        completed = MagicMock(returncode=0, stdout="ok\n", stderr="")
        with patch("subprocess.run", return_value=completed) as mock_run:
            res = run_command(["echo", "ok"], cwd=Path("."))
            mock_run.assert_called_once()
            self.assertEqual(res.returncode, 0)
            self.assertEqual(res.stdout, "ok\n")

    def test_nonzero_exit_raises_when_check_true(self) -> None:
        completed = MagicMock(returncode=2, stdout="", stderr="boom")
        with patch("subprocess.run", return_value=completed):
            with self.assertRaises(CommandError) as ctx:
                run_command(["false"], check=True)
            self.assertEqual(ctx.exception.result.returncode, 2)
            self.assertIn("boom", str(ctx.exception))

    def test_nonzero_exit_returns_result_when_check_false(self) -> None:
        completed = MagicMock(returncode=1, stdout="", stderr="err")
        with patch("subprocess.run", return_value=completed):
            res = run_command(["false"], check=False)
            self.assertEqual(res.returncode, 1)
            self.assertEqual(res.stderr, "err")

    def test_file_not_found_raises_command_error(self) -> None:
        with patch("subprocess.run", side_effect=FileNotFoundError("not found")):
            with self.assertRaises(CommandError) as ctx:
                run_command(["missing_cmd"])
            self.assertEqual(ctx.exception.result.returncode, 127)
            self.assertIn("コマンドが見つかりません", str(ctx.exception))


if __name__ == "__main__":
    unittest.main()
