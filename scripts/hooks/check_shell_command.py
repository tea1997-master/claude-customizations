"""PreToolUse フックで Bash / PowerShell コマンドの事前検証と自動承認を行うスクリプト。

Claude Code から標準入力で受け取る JSON（`tool_name` / `tool_input.command` /
`cwd`）を評価し、`hookSpecificOutput` の
`permissionDecision`（allow / deny / ask）を標準出力へ返す。判断しない場合は何も出力せず
終了コード 0 で終了し、通常の権限確認に委ねる。
"""

from __future__ import annotations

import contextlib
import io
import json
import re
import sys
import tempfile
import unittest
from pathlib import Path
from typing import Any
from unittest.mock import patch

if __package__ in (None, ""):
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from scripts.git.validate_commit_msg import validate_commit_message

SHELL_TOOLS: frozenset[str] = frozenset({"Bash", "PowerShell"})

# 権限確認なしで自動許可する固定コマンド（完全一致。比較時は \ を / に正規化）。
# サンドボックスの有無に依存せず常に適用する（native Windows にサンドボックスは無い）
ALLOWED_COMMANDS: set[str] = {
    ".venv/Scripts/python.exe .claude/scripts/check/run_checks.py --e2e --cov",
    ".venv/Scripts/python.exe .claude/scripts/check/run_checks.py --e2e",
    ".venv/Scripts/python.exe .claude/scripts/check/capture_screenshots.py",
    '.venv/Scripts/pytest.exe -m "e2e or slow"',
    ".venv/Scripts/pytest.exe -m e2e",
    ".venv/Scripts/pytest.exe -m slow",
    "git add -A",
    "git add -u",
    "git push",
}

GIT_COMMIT_FROM_FILE_CMD = "git commit -F playground/commit_msg.txt"


def _normalize_cmd(cmd: str) -> str:
    return " ".join(cmd.strip().split()).replace("\\", "/")


def _deny(reason: str) -> dict[str, str]:
    return {"decision": "deny", "reason": reason}


def evaluate_shell_command(payload: dict[str, Any]) -> dict[str, str]:
    """PreToolUse の入力ペイロードを評価し、decision（allow / deny / ask / none）を返す。

    none は判断なし（通常の権限確認に委ねる）、ask は毎回ユーザー確認を要求する。
    """
    if payload.get("tool_name") not in SHELL_TOOLS:
        return {"decision": "none"}

    tool_input = payload.get("tool_input")
    if not isinstance(tool_input, dict):
        return {"decision": "none"}

    cmd = str(tool_input.get("command") or "").strip()
    cwd_raw = payload.get("cwd")
    cwd = Path(str(cwd_raw)) if cwd_raw else Path.cwd()

    if not cmd:
        return {"decision": "none"}

    normalized = _normalize_cmd(cmd)

    # -m 直指定は規約検証（commit_msg.txt 経由）を迂回するため拒否
    if re.match(r"^git\s+commit\b", normalized) and (
        " -m " in normalized or " --message" in normalized
    ):
        return _deny(
            "コミットメッセージ引数 (-m) は禁止です。"
            "playground/commit_msg.txt にメッセージを書き込み、"
            f"`{GIT_COMMIT_FROM_FILE_CMD}` を実行してください。"
        )

    if normalized == GIT_COMMIT_FROM_FILE_CMD:
        msg_file = cwd / "playground" / "commit_msg.txt"
        if not msg_file.is_file():
            return _deny("コミット前に `playground/commit_msg.txt` を作成してください。")
        errors = validate_commit_message(msg_file.read_text(encoding="utf-8"))
        if errors:
            return _deny("コミットメッセージ規約違反: " + " / ".join(errors))
        return {"decision": "allow"}

    if normalized in ALLOWED_COMMANDS:
        return {"decision": "allow"}

    if re.match(r"^git\s+push\b", normalized) and (
        " -f" in normalized or " --force" in normalized
    ):
        return {
            "decision": "ask",
            "reason": "強制プッシュ (--force / -f) のため毎回ユーザー確認が必要です。",
        }

    return {"decision": "none"}


def to_hook_output(result: dict[str, str]) -> dict[str, Any] | None:
    """内部 decision を Claude Code の hookSpecificOutput 形式へ変換する（none は None）。"""
    decision = result["decision"]
    if decision == "none":
        return None
    output: dict[str, Any] = {"hookEventName": "PreToolUse", "permissionDecision": decision}
    if result.get("reason"):
        output["permissionDecisionReason"] = result["reason"]
    return {"hookSpecificOutput": output}


def main() -> int:
    try:
        raw = sys.stdin.buffer.read().decode("utf-8", errors="replace")
        payload = json.loads(raw) if raw.strip() else {}
        if not isinstance(payload, dict):
            payload = {}
    except (OSError, json.JSONDecodeError) as exc:
        # 入力を解釈できない場合は素通り（fail-open）させず、終了コード 2 でツール実行をブロックする
        print(f"フック入力を解釈できませんでした: {exc}", file=sys.stderr)
        return 2

    output = to_hook_output(evaluate_shell_command(payload))
    if output is not None:
        print(json.dumps(output))
    return 0


def _payload(command: str, *, cwd: Path | None = None, tool: str = "Bash") -> dict[str, Any]:
    payload: dict[str, Any] = {"tool_name": tool, "tool_input": {"command": command}}
    if cwd is not None:
        payload["cwd"] = str(cwd)
    return payload


class TestCheckShellCommandHook(unittest.TestCase):
    """PreToolUse Bash / PowerShell フックの単体テスト。"""

    def test_denies_commit_m(self) -> None:
        res = evaluate_shell_command(_payload('git commit -m "feat: テスト"'))
        self.assertEqual(res["decision"], "deny")

    def test_does_not_block_read_only_git_commands(self) -> None:
        for cmd in ("git status --short", "git diff", "git log --oneline"):
            for tool in ("Bash", "PowerShell"):
                res = evaluate_shell_command(_payload(cmd, tool=tool))
                self.assertEqual(res["decision"], "none", cmd)

    def test_allows_fixed_safe_commands(self) -> None:
        res = evaluate_shell_command(
            _payload(".venv\Scripts\python.exe .claude/scripts/check/run_checks.py --e2e --cov")
        )
        self.assertEqual(res["decision"], "allow")

    def test_validates_commit_msg_file_before_allowing(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            pg = root / "playground"
            pg.mkdir()
            msg_path = pg / "commit_msg.txt"

            res_missing = evaluate_shell_command(_payload(GIT_COMMIT_FROM_FILE_CMD, cwd=root))
            self.assertEqual(res_missing["decision"], "deny")

            msg_path.write_text("bad commit message\n", encoding="utf-8")
            res_bad = evaluate_shell_command(_payload(GIT_COMMIT_FROM_FILE_CMD, cwd=root))
            self.assertEqual(res_bad["decision"], "deny")

            msg_path.write_text("feat(auth): ログイン機能を追加\n", encoding="utf-8")
            res_ok = evaluate_shell_command(_payload(GIT_COMMIT_FROM_FILE_CMD, cwd=root))
            self.assertEqual(res_ok["decision"], "allow")

    def test_asks_on_force_push_and_ignores_others(self) -> None:
        res_force = evaluate_shell_command(_payload("git push --force"))
        self.assertEqual(res_force["decision"], "ask")

        res_other_tool = evaluate_shell_command(
            {"tool_name": "Read", "tool_input": {"command": "git push --force"}}
        )
        self.assertEqual(res_other_tool["decision"], "none")

    def test_main_blocks_on_invalid_stdin(self) -> None:
        class _Stdin:
            buffer = io.BytesIO(b"{not json")

        with patch.object(sys, "stdin", _Stdin()), contextlib.redirect_stderr(io.StringIO()):
            self.assertEqual(main(), 2)

    def test_hook_output_format(self) -> None:
        self.assertIsNone(to_hook_output({"decision": "none"}))
        out = to_hook_output({"decision": "deny", "reason": "理由"})
        assert out is not None
        self.assertEqual(out["hookSpecificOutput"]["permissionDecision"], "deny")
        self.assertEqual(out["hookSpecificOutput"]["permissionDecisionReason"], "理由")
        self.assertEqual(out["hookSpecificOutput"]["hookEventName"], "PreToolUse")


if __name__ == "__main__":
    raise SystemExit(main())
