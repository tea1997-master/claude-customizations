"""PreToolUse フックで Bash / PowerShell コマンドの事前検証と自動承認を行うスクリプト。

Claude Code から標準入力で受け取る JSON（`tool_name` / `tool_input.command` /
`tool_input.dangerouslyDisableSandbox` / `cwd`）を評価し、`hookSpecificOutput` の
`permissionDecision`（allow / deny / ask）を標準出力へ返す。判断しない場合は何も出力せず
終了コード 0 で終了し、通常の権限確認に委ねる。
"""

from __future__ import annotations

import json
import re
import sys
import tempfile
import unittest
from pathlib import Path
from typing import Any

if __package__ in (None, ""):
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from scripts.git.validate_commit_msg import validate_commit_message

SHELL_TOOLS: frozenset[str] = frozenset({"Bash", "PowerShell"})

# 許可ルール（プレフィックスマッチ）の効力を失わせるシェル構文
DISALLOWED_SHELL_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("コマンド連結演算子 (;/&&/||)", re.compile(r"(?:;|&&|\|\|)")),
    ("コマンド置換 ($(...)/バッククォート)", re.compile(r"(?:\$\(|`)")),
    ("環境変数・シェル変数展開 ($VAR)", re.compile(r"\$[A-Za-z_][A-Za-z0-9_]*")),
    ("ディレクトリ移動 (Set-Location/cd)", re.compile(r"(?:^|\s)(?:Set-Location|cd)\s+", re.I)),
)

# サンドボックス外で安全に自動許可する固定コマンド（完全一致。比較時は \ を / に正規化）
ALLOWED_BYPASS_COMMANDS: set[str] = {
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


def _is_truthy(value: Any) -> bool:
    if isinstance(value, bool):
        return value
    if isinstance(value, str):
        return value.strip().lower() == "true"
    return False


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
    bypass = _is_truthy(tool_input.get("dangerouslyDisableSandbox"))
    cwd_raw = payload.get("cwd")
    cwd = Path(str(cwd_raw)) if cwd_raw else Path.cwd()

    if not cmd:
        return {"decision": "none"}

    normalized = _normalize_cmd(cmd)

    # -m 直指定は規約検証（commit_msg.txt 経由）を迂回するため、サンドボックス有無によらず拒否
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
        return {"decision": "allow"} if bypass else {"decision": "none"}

    # サンドボックス外実行時は許可ルールを壊す構文や非固定コマンドを事前ブロック
    if bypass:
        for label, pattern in DISALLOWED_SHELL_PATTERNS:
            if pattern.search(cmd):
                return _deny(
                    f"許可ルール維持のため、サンドボックス外で {label} は禁止です。"
                    "単一固定コマンドに分割するか playground/ へスクリプト出力してください。"
                )

        if re.match(r"^git\s+status\b", normalized) and "--ignore-submodules" not in normalized:
            return _deny(
                "通常の `git status` は `git status --ignore-submodules=all --short` を使い、"
                "サンドボックス内（dangerouslyDisableSandbox 未指定）で実行してください。"
            )

        if re.match(r"^git\s+(?:log|diff)\b", normalized):
            return _deny(
                "`git log` / `git diff` はサンドボックス内（dangerouslyDisableSandbox 未指定）で"
                "実行してください。"
            )

        if normalized in ALLOWED_BYPASS_COMMANDS:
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
    except (OSError, json.JSONDecodeError):
        return 0

    output = to_hook_output(evaluate_shell_command(payload))
    if output is not None:
        print(json.dumps(output))
    return 0


def _payload(
    command: str, *, bypass: bool = False, cwd: Path | None = None, tool: str = "Bash"
) -> dict[str, Any]:
    tool_input: dict[str, Any] = {"command": command}
    if bypass:
        tool_input["dangerouslyDisableSandbox"] = True
    payload: dict[str, Any] = {"tool_name": tool, "tool_input": tool_input}
    if cwd is not None:
        payload["cwd"] = str(cwd)
    return payload


class TestCheckShellCommandHook(unittest.TestCase):
    """PreToolUse Bash / PowerShell フックの単体テスト。"""

    def test_denies_chaining_in_bypass(self) -> None:
        res = evaluate_shell_command(_payload("git add -A; git status", bypass=True))
        self.assertEqual(res["decision"], "deny")

    def test_denies_commit_m_regardless_of_sandbox(self) -> None:
        for bypass in (True, False):
            res = evaluate_shell_command(_payload('git commit -m "feat: テスト"', bypass=bypass))
            self.assertEqual(res["decision"], "deny")

    def test_denies_sandbox_capable_git_commands_in_bypass(self) -> None:
        res_status = evaluate_shell_command(_payload("git status --short", bypass=True))
        self.assertEqual(res_status["decision"], "deny")
        res_diff = evaluate_shell_command(_payload("git diff", bypass=True, tool="PowerShell"))
        self.assertEqual(res_diff["decision"], "deny")

    def test_allows_fixed_safe_commands_in_bypass(self) -> None:
        res = evaluate_shell_command(
            _payload(
                ".venv\\Scripts\\python.exe .claude/scripts/check/run_checks.py --e2e --cov",
                bypass=True,
            )
        )
        self.assertEqual(res["decision"], "allow")

    def test_validates_commit_msg_file_before_allowing(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            pg = root / "playground"
            pg.mkdir()
            msg_path = pg / "commit_msg.txt"

            res_missing = evaluate_shell_command(
                _payload(GIT_COMMIT_FROM_FILE_CMD, bypass=True, cwd=root)
            )
            self.assertEqual(res_missing["decision"], "deny")

            msg_path.write_text("bad commit message\n", encoding="utf-8")
            res_bad = evaluate_shell_command(
                _payload(GIT_COMMIT_FROM_FILE_CMD, bypass=True, cwd=root)
            )
            self.assertEqual(res_bad["decision"], "deny")

            msg_path.write_text("feat(auth): ログイン機能を追加\n", encoding="utf-8")
            res_ok = evaluate_shell_command(
                _payload(GIT_COMMIT_FROM_FILE_CMD, bypass=True, cwd=root)
            )
            self.assertEqual(res_ok["decision"], "allow")
            res_sandbox = evaluate_shell_command(_payload(GIT_COMMIT_FROM_FILE_CMD, cwd=root))
            self.assertEqual(res_sandbox["decision"], "none")

    def test_asks_on_force_push_and_ignores_others(self) -> None:
        res_force = evaluate_shell_command(_payload("git push --force", bypass=True))
        self.assertEqual(res_force["decision"], "ask")

        res_sandbox = evaluate_shell_command(
            _payload("git status --ignore-submodules=all --short")
        )
        self.assertEqual(res_sandbox["decision"], "none")

        res_other_tool = evaluate_shell_command(
            {"tool_name": "Read", "tool_input": {"command": "git push --force"}}
        )
        self.assertEqual(res_other_tool["decision"], "none")

    def test_hook_output_format(self) -> None:
        self.assertIsNone(to_hook_output({"decision": "none"}))
        out = to_hook_output({"decision": "deny", "reason": "理由"})
        assert out is not None
        self.assertEqual(out["hookSpecificOutput"]["permissionDecision"], "deny")
        self.assertEqual(out["hookSpecificOutput"]["permissionDecisionReason"], "理由")
        self.assertEqual(out["hookSpecificOutput"]["hookEventName"], "PreToolUse")


if __name__ == "__main__":
    raise SystemExit(main())
