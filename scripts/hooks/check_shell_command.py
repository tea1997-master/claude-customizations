"""PreToolUse フックで Bash / PowerShell コマンドの事前検証と自動承認を行うスクリプト。

標準入力の JSON を評価し、`hookSpecificOutput` の `permissionDecision` を標準出力へ返す。
判断しない場合は無出力で終了する。仕様（拒否・確認・自動許可の規則、失敗時の扱い）の正本は
`scripts/README.md` の「Claude Code フック」節。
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

COMMIT_MSG_FILE = "playground/commit_msg.txt"
GIT_COMMIT_FROM_FILE_CMD = f"git commit -F {COMMIT_MSG_FILE}"

# git のグローバルオプションのうち値を 1 つ取るもの
GIT_OPTS_WITH_VALUE: frozenset[str] = frozenset(
    {"-C", "-c", "--git-dir", "--work-tree", "--namespace", "--exec-path", "--super-prefix"}
)
# コマンド名の前に付く、実コマンドへ処理を委ねるラッパー
WRAPPERS: frozenset[str] = frozenset({"env", "sudo", "command", "nohup", "time", "exec", "call"})
# 文字列引数をコマンドとして実行するシェル（`-c` / `-Command` / `/c`）
SHELLS: frozenset[str] = frozenset({"bash", "sh", "zsh", "dash", "pwsh", "powershell", "cmd"})
POSIX_SHELLS: frozenset[str] = frozenset({"bash", "sh", "zsh", "dash"})
# PowerShell の -Command は省略形（-c / -co / -com ...）も有効。cmd は /c
POWERSHELL_COMMAND_FLAG = "-command"
# コマンド名の前に付くラッパーのオプションのうち、値を 1 つ取るもの
WRAPPER_OPTS_WITH_VALUE: dict[str, frozenset[str]] = {
    "env": frozenset({"-u", "-C", "--unset", "--chdir"}),
    "sudo": frozenset(
        {"-u", "-g", "-h", "-p", "-C", "-D", "-R", "-T", "-U", "--user", "--group", "--host"}
    ),
}
# git commit の短縮オプションのうち、値を取る（以降の文字は値なので走査しない）もの
COMMIT_SHORT_OPTS_WITH_VALUE = "SutF"

ASSIGNMENT_PATTERN = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*=")
SUBSTITUTION_PATTERN = re.compile(r"\$\(([^)]*)\)|`([^`]*)`")
MAX_DEPTH = 3

Decision = tuple[str, str]  # (deny | ask, 理由)


def _normalize_cmd(cmd: str) -> str:
    return " ".join(cmd.strip().split()).replace("\\", "/")


def _is_commit_from_file_cmd(normalized: str) -> bool:
    """正規化済みコマンドが `git commit -F playground/commit_msg.txt`（`./` 付きも可）か。"""
    tokens = normalized.split(" ")
    return (
        len(tokens) == 4
        and tokens[:3] == ["git", "commit", "-F"]
        and tokens[3].removeprefix("./") == COMMIT_MSG_FILE
    )


def _deny(reason: str) -> dict[str, str]:
    return {"decision": "deny", "reason": reason}


def split_segments(cmd: str) -> list[list[str]]:
    """コマンド文字列をクォートを解釈して、セグメントごとの単語リストへ分割する。

    セグメント区切りは `&&` `||` `;` `|` `&` 改行 `(` `)` バッククォート。リダイレクト記号
    (`<` `>`) は単語の区切りとして扱い、セグメントは分けない。ダブルクォート内の
    `$(...)` / バッククォートは内側を別コマンドとして追加で解析する。
    """
    segments: list[list[str]] = []
    words: list[str] = []
    cur: list[str] = []
    in_word = False
    quote = ""
    nested: list[str] = []

    def flush_word() -> None:
        nonlocal in_word
        if in_word:
            words.append("".join(cur))
            cur.clear()
            in_word = False

    def end_segment() -> None:
        nonlocal words
        flush_word()
        if words:
            segments.append(words)
        words = []

    for ch in cmd:
        if quote:
            if ch == quote:
                quote = ""
            else:
                cur.append(ch)
            continue
        if ch in "'\"":
            quote = ch
            in_word = True
        elif ch in " \t\r<>":
            flush_word()
        elif ch in "\n;&|()`":
            end_segment()
        else:
            cur.append(ch)
            in_word = True
    end_segment()

    for segment in list(segments):
        for word in segment:
            for m in SUBSTITUTION_PATTERN.finditer(word):
                nested.append(m.group(1) or m.group(2) or "")
    for inner in nested:
        segments.extend(split_segments(inner))
    return segments


def _command_name(token: str) -> str:
    name = token.replace("\\", "/").rsplit("/", 1)[-1].lower()
    return name[:-4] if name.endswith(".exe") else name


def _strip_prefix(words: list[str]) -> list[str]:
    """先頭の環境変数代入とラッパーコマンドを取り除く。"""
    i = 0
    while i < len(words):
        if ASSIGNMENT_PATTERN.match(words[i]):
            i += 1
            continue
        name = _command_name(words[i])
        if name not in WRAPPERS:
            break
        i += 1
        value_opts = WRAPPER_OPTS_WITH_VALUE.get(name, frozenset())
        # ラッパー自身のオプション（`env -u A` / `sudo -u root` など）を読み飛ばす
        while i < len(words) and words[i].startswith("-") and len(words[i]) > 1:
            tok = words[i]
            i += 1
            if tok == "--":
                break
            if tok in value_opts:
                i += 1
        while i < len(words) and name == "env" and ASSIGNMENT_PATTERN.match(words[i]):
            i += 1
    return words[i:]


def _is_shell_command_flag(shell: str, tok: str) -> bool:
    """シェルに文字列をコマンドとして実行させるフラグか（`-c` `-lc` `-ec` `-Command` `/c`）。"""
    low = tok.lower()
    if shell == "cmd":
        return low == "/c"
    if shell in POSIX_SHELLS:
        return bool(re.fullmatch(r"-[a-z]*c[a-z]*", tok)) or low == "/c"
    return len(low) >= 2 and low.startswith("-c") and POWERSHELL_COMMAND_FLAG.startswith(low)


def _git_subcommand(args: list[str]) -> tuple[str, list[str]]:
    """git のグローバルオプションを読み飛ばし、(サブコマンド, 以降の引数) を返す。"""
    i = 0
    while i < len(args):
        tok = args[i]
        if tok in GIT_OPTS_WITH_VALUE:
            i += 2
        elif tok.startswith("-"):
            i += 1
        else:
            return tok, args[i + 1 :]
    return "", []


def _check_commit(args: list[str]) -> Decision | None:
    """`git commit` の引数を検査する。-m 系・-F 他ファイル・--no-verify は拒否、--amend は確認。"""
    msg_hint = f"{COMMIT_MSG_FILE} にメッセージを書き、`{GIT_COMMIT_FROM_FILE_CMD}` を実行してください。"
    file_msg = f"-F / --file は {COMMIT_MSG_FILE} のみ使用できます。{msg_hint}"
    amend = False
    i = 0
    while i < len(args):
        tok = args[i]
        i += 1
        if tok.startswith("--"):
            name = tok.split("=", 1)[0]
            if name in {"--message", "--reuse-message", "--reedit-message"}:
                return ("deny", f"コミットメッセージの直接指定 ({name}) は禁止です。{msg_hint}")
            if name == "--no-verify":
                return ("deny", "--no-verify（フック回避）は禁止です。")
            if name == "--amend":
                amend = True
            if name == "--file":
                value = tok.split("=", 1)[1] if "=" in tok else (args[i] if i < len(args) else "")
                if _normalize_cmd(value).removeprefix("./") != COMMIT_MSG_FILE:
                    return ("deny", file_msg)
            continue
        if tok.startswith("-") and len(tok) > 1:
            for pos, letter in enumerate(tok[1:], start=1):
                if letter == "F":
                    rest = tok[pos + 1 :]
                    value = rest or (args[i] if i < len(args) else "")
                    if _normalize_cmd(value).removeprefix("./") != COMMIT_MSG_FILE:
                        return ("deny", file_msg)
                    break
                if letter in COMMIT_SHORT_OPTS_WITH_VALUE:
                    break
                if letter in "mcC":
                    return ("deny", f"コミットメッセージの直接指定 (-{letter}) は禁止です。{msg_hint}")
                if letter == "n":
                    return ("deny", "--no-verify（-n。フック回避）は禁止です。")
    if amend:
        return ("ask", "--amend は既存コミットを書き換えるため毎回ユーザー確認が必要です。")
    return None


def _check_push(args: list[str]) -> Decision | None:
    """`git push` の強制・削除系オプションと `+refspec` を検出して確認を要求する。"""
    for tok in args:
        flag = tok.split("=", 1)[0]
        is_force = (
            flag in {"--force", "--force-if-includes", "--mirror", "--delete", "--no-verify"}
            or flag.startswith("--force-with-lease")
            or (tok.startswith("-") and not tok.startswith("--") and re.search("[fd]", tok))
            or tok.startswith("+")
            or ":+" in tok
        )
        if is_force:
            return (
                "ask",
                f"強制・削除系の push ({tok}) のため毎回ユーザー確認が必要です。",
            )
    return None


def _scan(cmd: str, depth: int = 0) -> list[Decision]:
    """コマンド全体を走査し、各セグメントの deny / ask 判定を集める。"""
    found: list[Decision] = []
    for words in split_segments(cmd):
        words = _strip_prefix(words)
        if not words:
            continue
        name = _command_name(words[0])
        args = words[1:]
        if name in SHELLS and depth < MAX_DEPTH:
            for idx, tok in enumerate(args):
                if _is_shell_command_flag(name, tok):
                    found.extend(_scan(" ".join(args[idx + 1 :]), depth + 1))
                    break
            continue
        if name != "git":
            continue
        sub, sub_args = _git_subcommand(args)
        result: Decision | None = None
        if sub == "commit":
            result = _check_commit(sub_args)
        elif sub == "push":
            result = _check_push(sub_args)
        elif sub == "reset" and "--hard" in sub_args:
            result = ("deny", "git reset --hard は作業内容を破棄するため禁止です。")
        if result is not None:
            found.append(result)
    return found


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

    if _is_commit_from_file_cmd(normalized):
        msg_file = cwd / "playground" / "commit_msg.txt"
        if not msg_file.is_file():
            return _deny("コミット前に `playground/commit_msg.txt` を作成してください。")
        errors = validate_commit_message(msg_file.read_text(encoding="utf-8"))
        if errors:
            return _deny("コミットメッセージ規約違反: " + " / ".join(errors))
        return {"decision": "allow"}

    findings = _scan(cmd)
    for kind in ("deny", "ask"):
        for decision, reason in findings:
            if decision == kind:
                return {"decision": kind, "reason": reason}

    # 自動許可は文字列全体が固定コマンドと完全一致する場合のみ（連結・リダイレクト付きは対象外）
    if normalized in ALLOWED_COMMANDS:
        return {"decision": "allow"}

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


def _decision(command: str, tool: str = "Bash") -> str:
    return evaluate_shell_command(_payload(command, tool=tool))["decision"]


class TestCheckShellCommandHook(unittest.TestCase):
    """PreToolUse Bash / PowerShell フックの単体テスト。"""

    def test_denies_commit_message_options_in_all_forms(self) -> None:
        cases = [
            'git commit -m "feat: テスト"',
            "git commit -m'x'",
            'git commit -m"x"',
            'git commit -am "x"',
            "git commit -sm x",
            'git commit --message "x"',
            "git commit --message=x",
            "git commit -C HEAD",
            "git commit --reuse-message=HEAD",
            'git -C . commit -m "x"',
            'git -c user.name=a commit -m "x"',
            'git --no-pager commit -m "x"',
            'GIT_AUTHOR_NAME=a git commit -m "x"',
            'git.exe commit -m "x"',
            'git add -A && git commit -m "x"',
            'git add -A; git commit -m "x"',
            'git add -A\ngit commit -m "x"',
            'git status | git commit -m "x"',
            'git status & git commit -m "x"',
            'echo $(git commit -m "x")',
            'echo "$(git commit -m x)"',
            'bash -c "git commit -m x"',
            "sh -c 'git commit -am x'",
            'powershell -Command "git commit -m x"',
            'pwsh -c "git add -A; git commit -m x"',
            'sudo git commit -m "x"',
            'env FOO=1 git commit -m "x"',
            'git commit -F other.txt',
            "git commit -F playground/other.txt",
            "git commit --file=other.txt",
            "git commit -Fother.txt",
            'bash -lc "git commit -m x"',
            "sh -ec 'git commit -am x'",
            'zsh -ic "git commit -m x"',
            'env -u A git commit -m x',
            'env -C . FOO=1 git commit -m x',
            'sudo -u root git commit -m x',
            'powershell -NoProfile -ExecutionPolicy Bypass -Command "git commit -m x"',
            'pwsh -NoProfile -c "git commit -m x"',
            'powershell -Com "git commit -m x"',
            'cmd /c git commit -m x',
        ]
        for cmd in cases:
            for tool in ("Bash", "PowerShell"):
                self.assertEqual(_decision(cmd, tool), "deny", cmd)

    def test_denies_reset_hard_in_all_forms(self) -> None:
        for cmd in (
            "git reset --hard",
            "git reset --hard HEAD~1",
            "git -C . reset --hard",
            "git add -A && git reset --hard",
            'bash -c "git reset --hard"',
        ):
            for tool in ("Bash", "PowerShell"):
                self.assertEqual(_decision(cmd, tool), "deny", cmd)
        self.assertEqual(_decision("git reset --soft HEAD~1"), "none")

    def test_does_not_misdetect_no_verify_after_value_options(self) -> None:
        for cmd in (
            "git commit -unormal -F playground/commit_msg.txt",
            "git commit -S0ABCnD -F playground/commit_msg.txt",
            "git commit -t template.txt -F playground/commit_msg.txt",
            "git commit -Fplayground/commit_msg.txt",
        ):
            self.assertNotEqual(_decision(cmd), "deny", cmd)
        self.assertEqual(_decision("git commit -unormal -n"), "deny")

    def test_denies_no_verify(self) -> None:
        for cmd in (
            "git commit --no-verify -F playground/commit_msg.txt",
            "git commit -n -F playground/commit_msg.txt",
            "git commit -an",
        ):
            self.assertEqual(_decision(cmd), "deny", cmd)

    def test_asks_on_amend_and_no_verify_push(self) -> None:
        self.assertEqual(_decision("git commit --amend -F playground/commit_msg.txt"), "ask")
        self.assertEqual(_decision("git commit --amend"), "ask")
        self.assertEqual(_decision("git push --no-verify"), "ask")

    def test_asks_on_force_push_in_all_forms(self) -> None:
        cases = [
            "git push --force",
            "git push -f",
            "git push origin main --force",
            "git push origin main -f",
            "git push -uf origin main",
            "git push --force-with-lease",
            "git push --force-with-lease=main",
            "git push --force-if-includes",
            "git push origin +main",
            "git push origin HEAD:+main",
            "git push --mirror",
            "git push --delete origin topic",
            "git push origin -d topic",
            "git -C . push --force",
            "git -c push.default=current push -f",
            "git add -A && git push -f",
            "git add -A\ngit push --force",
            "git push origin main | cat && git push -f",
            'bash -c "git push -f"',
            "echo $(git push --force)",
        ]
        for cmd in cases:
            for tool in ("Bash", "PowerShell"):
                self.assertEqual(_decision(cmd, tool), "ask", cmd)

    def test_does_not_block_read_only_or_plain_git_commands(self) -> None:
        for cmd in (
            "git status --short",
            "git diff",
            "git log --oneline",
            "git push origin main",
            "git push -u origin feature/x",
            'git log --grep="-m"',
            "echo git commit -m x > note.txt",
        ):
            decision = _decision(cmd)
            self.assertNotEqual(decision, "allow", cmd)
            self.assertIn(decision, ("none", "deny"), cmd)
        for cmd in ("git status --short", "git diff", "git log --oneline", "git push origin main"):
            self.assertEqual(_decision(cmd), "none", cmd)

    def test_allows_only_exact_fixed_commands(self) -> None:
        for cmd in (
            ".venv\\Scripts\\python.exe .claude/scripts/check/run_checks.py --e2e --cov",
            ".venv/Scripts/pytest.exe -m e2e",
            '.venv/Scripts/pytest.exe -m "e2e or slow"',
            "git add -A",
            "git add -u",
            "git push",
        ):
            self.assertEqual(_decision(cmd), "allow", cmd)

    def test_never_allows_chained_or_redirected_fixed_commands(self) -> None:
        for cmd in (
            "git add -A; rm -rf x",
            "git add -A && git push origin main",
            "git add -A\nrm -rf x",
            "git add -A | tee out.txt",
            "git add -A & calc",
            "git add -A > out.txt",
            "git add -A 2>&1",
            "git push > out.txt",
            "git push && curl x",
            ".venv/Scripts/pytest.exe -m e2e > out.txt",
            ".venv/Scripts/pytest.exe -m e2e && echo done",
            ".venv/Scripts/pytest.exe -m e2e `whoami`",
            "git add -A $(whoami)",
            "git add -A -- extra",
        ):
            for tool in ("Bash", "PowerShell"):
                self.assertNotEqual(_decision(cmd, tool), "allow", cmd)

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
            res_win = evaluate_shell_command(
                _payload("git commit -F playground\\commit_msg.txt", cwd=root)
            )
            self.assertEqual(res_win["decision"], "allow")
            res_dot = evaluate_shell_command(
                _payload("git commit -F ./playground/commit_msg.txt", cwd=root)
            )
            self.assertEqual(res_dot["decision"], "allow")
            # 連結した場合は自動許可しない
            res_chain = evaluate_shell_command(
                _payload(GIT_COMMIT_FROM_FILE_CMD + " && git push", cwd=root)
            )
            self.assertNotEqual(res_chain["decision"], "allow")

    def test_ignores_other_tools_and_empty_commands(self) -> None:
        self.assertEqual(
            evaluate_shell_command({"tool_name": "Read", "tool_input": {"command": "git push -f"}})[
                "decision"
            ],
            "none",
        )
        self.assertEqual(_decision("   "), "none")

    def test_split_segments_handles_quotes_and_operators(self) -> None:
        self.assertEqual(
            split_segments('git commit -m "a && b"; echo x'),
            [["git", "commit", "-m", "a && b"], ["echo", "x"]],
        )
        self.assertEqual(split_segments("a\nb | c & d"), [["a"], ["b"], ["c"], ["d"]])
        self.assertEqual(split_segments("git add -A > out.txt"), [["git", "add", "-A", "out.txt"]])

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
