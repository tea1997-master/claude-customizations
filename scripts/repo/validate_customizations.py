"""スキル・エージェント・ルール・フック設定・テンプレート間の整合性を検証するメタ検証スクリプト。

このリポジトリはアプリの `.claude/` としてサブモジュール配置される前提のため、
`.claude/scripts/...` 形式の参照はリポジトリルート基準で解決する。
"""

from __future__ import annotations

import argparse
import json
import re
import subprocess
import sys
import tempfile
import unittest
from collections.abc import Sequence
from pathlib import Path

if __package__ in (None, ""):
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from scripts.common.log import Logger
from scripts.common.runner import CommandError, run_command
from scripts.docs.validate_structure import validate_file

VALID_AGENT_MODEL_ALIASES = {"sonnet", "haiku"}
MAX_RULE_BYTES = 24_000
# 公式 docs（sub-agents / skills）のフロントマター。未知のキーは Claude Code が無視するため誤記は無症状になる
KNOWN_AGENT_KEYS = {
    "name", "description", "tools", "disallowedTools", "model", "permissionMode", "maxTurns",
    "autoCompactWindow", "skills", "mcpServers", "hooks", "memory", "background", "isolation",
    "effort", "color", "initialPrompt", "omitClaudeMd", "experimental",
}  # fmt: skip
KNOWN_SKILL_KEYS = {
    "name", "description", "when_to_use", "argument-hint", "disable-model-invocation",
    "user-invocable", "allowed-tools", "context", "agent", "background", "paths", "hooks",
    "model", "arguments", "disallowed-tools", "effort", "shell", "metadata", "license",
    "compatibility",
}  # fmt: skip
FRONTMATTER_PATTERN = re.compile(r"\A---\r?\n(.*?)\r?\n---", re.DOTALL)
KEY_PATTERN = re.compile(r"^([a-zA-Z0-9_-]+):\s*(.*)$")
REF_PATH_PATTERN = re.compile(
    r"`((?:\.claude/|(?:\.\.?/)*)(?:scripts|templates|skills|agents|rules)/[a-zA-Z0-9_./*-]+)`"
)
CLAUDE_DIR_PREFIX = ".claude/"
BARE_PATH_PREFIXES = ("templates/", "scripts/")
HOOK_SCRIPT_PATTERN = re.compile(r"\$\{CLAUDE_PROJECT_DIR\}/\.claude/(\S+)")


def parse_frontmatter(content: str) -> dict[str, str | list[str]] | None:
    """Markdown 先頭の簡易 YAML フロントマターからトップレベルキーを抽出する。

    値が空でインデント付きの `- item` 行が続くキーは文字列のリスト（引用符付きのまま）で返す。
    """
    match = FRONTMATTER_PATTERN.match(content)
    if not match:
        return None
    fields: dict[str, str | list[str]] = {}
    current_list: list[str] | None = None
    for line in match.group(1).splitlines():
        if not line.strip() or line.lstrip().startswith("#"):
            continue
        if line.startswith((" ", "\t")):
            item = line.strip()
            if current_list is not None and item.startswith("- "):
                current_list.append(item[2:].strip())
            continue
        current_list = None
        key_match = KEY_PATTERN.match(line)
        if key_match:
            value = key_match.group(2).strip()
            if value:
                fields[key_match.group(1)] = value
            else:
                current_list = []
                fields[key_match.group(1)] = current_list
    return fields


def validate_repo_customizations(repo_root: Path) -> list[str]:
    """skills / agents / rules / settings.json / templates の整合性を検証しエラー一覧を返す。"""
    errors: list[str] = []

    # 1. skills/*/SKILL.md
    skills_dir = repo_root / "skills"
    if skills_dir.is_dir():
        for skill_md in sorted(skills_dir.glob("*/SKILL.md")):
            content = skill_md.read_text(encoding="utf-8")
            fm = parse_frontmatter(content)
            if fm is None:
                errors.append(f"{skill_md}: YAML フロントマターがありません")
                continue
            for req in ("name", "description"):
                if not fm.get(req):
                    errors.append(f"{skill_md}: フロントマター '{req}' が空または未定義です")
            for key in sorted(set(fm) - KNOWN_SKILL_KEYS):
                errors.append(f"{skill_md}: 未知のフロントマター '{key}' です（Claude Code は無視する）")
            if fm.get("name") and fm["name"] != skill_md.parent.name:
                errors.append(
                    f"{skill_md}: name '{fm['name']}' と"
                    f"ディレクトリ名 '{skill_md.parent.name}' が不一致です"
                )
            errors.extend(_check_referenced_paths(skill_md, content, repo_root))

    # 2. agents/*.md
    agents_dir = repo_root / "agents"
    if agents_dir.is_dir():
        for agent_md in sorted(agents_dir.glob("*.md")):
            content = agent_md.read_text(encoding="utf-8")
            fm = parse_frontmatter(content)
            if fm is None:
                errors.append(f"{agent_md}: YAML フロントマターがありません")
                continue
            for req in ("name", "description"):
                if not fm.get(req):
                    errors.append(f"{agent_md}: フロントマター '{req}' が空または未定義です")
            if fm.get("name") and fm["name"] != agent_md.stem:
                errors.append(
                    f"{agent_md}: name '{fm['name']}' とファイル名 '{agent_md.stem}' が不一致です"
                )
            model = fm.get("model")
            if isinstance(model, str) and (
                model not in VALID_AGENT_MODEL_ALIASES
            ):
                errors.append(
                    f"{agent_md}: 無効な model '{model}' です"
                    f"（許可: {sorted(VALID_AGENT_MODEL_ALIASES)}。最高でも sonnet）"
                )
            for key in sorted(set(fm) - KNOWN_AGENT_KEYS):
                errors.append(f"{agent_md}: 未知のフロントマター '{key}' です（Claude Code は無視する）")
            if "subagent" in fm:
                errors.append(f"{agent_md}: Claude Code 非対応のフロントマター 'subagent' です")
            errors.extend(_check_referenced_paths(agent_md, content, repo_root))

    # 3. rules/*.md
    rules_dir = repo_root / "rules"
    if rules_dir.is_dir():
        for rule_md in sorted(rules_dir.glob("*.md")):
            content = rule_md.read_text(encoding="utf-8")
            fm = parse_frontmatter(content)
            # フロントマターなしは常時読み込みルールとして許可する
            if fm is not None:
                unknown = sorted(set(fm) - {"paths"})
                if unknown:
                    errors.append(
                        f"{rule_md}: Claude Code が読まないフロントマター {unknown} があります"
                        "（rules で有効なのは 'paths' のみ）"
                    )
                paths_val = fm.get("paths")
                if paths_val is not None:
                    if not isinstance(paths_val, list) or not paths_val:
                        errors.append(
                            f"{rule_md}: 'paths' は YAML リスト（- \"**/*.py\" 形式）で指定してください"
                        )
                    else:
                        for item in paths_val:
                            if not (item[:1] in "\"'" and item[-1:] == item[:1] and len(item) > 2):
                                errors.append(
                                    f"{rule_md}: paths の要素 {item} は引用符で囲んでください"
                                )
            errors.extend(_check_referenced_paths(rule_md, content, repo_root))
            size_bytes = len(content.encode("utf-8"))
            if size_bytes > MAX_RULE_BYTES:
                errors.append(
                    f"{rule_md}: ファイルサイズ {size_bytes} bytes が"
                    f"上限 {MAX_RULE_BYTES} bytes を超えています"
                )

    # 4. CLAUDE.md / templates/workflow/*.md の参照パス検証
    claude_md = repo_root / "CLAUDE.md"
    if claude_md.is_file():
        errors.extend(
            _check_referenced_paths(claude_md, claude_md.read_text(encoding="utf-8"), repo_root)
        )

    # 4'. settings.json（フック設定）の JSON 構文とフックスクリプト実在の検証
    settings_json = repo_root / "settings.json"
    if settings_json.is_file():
        errors.extend(_check_settings(settings_json, repo_root))

    workflow_tpl_dir = repo_root / "templates" / "workflow"
    if workflow_tpl_dir.is_dir():
        for wf_md in sorted(workflow_tpl_dir.glob("*.md")):
            errors.extend(
                _check_referenced_paths(wf_md, wf_md.read_text(encoding="utf-8"), repo_root)
            )

    # 5. templates/docs/**/*.md
    tpl_docs_dir = repo_root / "templates" / "docs"
    if tpl_docs_dir.is_dir():
        for tpl_md in sorted(tpl_docs_dir.rglob("*.md")):
            errors.extend(validate_file(tpl_md, doc_type="auto", allow_placeholders=True))

    return errors


def _check_referenced_paths(source_md: Path, content: str, repo_root: Path) -> list[str]:
    """Markdown 内のバッククォート囲みローカルパス参照が存在するか確認する。"""
    errors: list[str] = []
    for match in REF_PATH_PATTERN.finditer(content):
        raw_path = match.group(1)
        if "*" in raw_path or raw_path.endswith("/"):
            continue
        if raw_path.startswith(BARE_PATH_PREFIXES):
            errors.append(
                f"{source_md}: 素の相対パス '{raw_path}' です"
                f"（アプリルートから解決できるよう '{CLAUDE_DIR_PREFIX}' 付きで記述する）"
            )
            continue
        if raw_path.startswith("."):
            if raw_path.startswith(CLAUDE_DIR_PREFIX):
                pass
            else:
                errors.append(
                    f"{source_md}: ../ 始まりの相対パス '{raw_path}' です"
                    f"（サブモジュール配置で解決できないため '{CLAUDE_DIR_PREFIX}' 付きで記述する）"
                )
                continue
        if raw_path.startswith(CLAUDE_DIR_PREFIX):
            resolved = (repo_root / raw_path[len(CLAUDE_DIR_PREFIX) :]).resolve()
        else:
            resolved = (repo_root / raw_path).resolve()
        if not resolved.exists():
            errors.append(f"{source_md}: 参照先が存在しません: '{raw_path}'")
    return errors


def _check_settings(settings_json: Path, repo_root: Path) -> list[str]:
    """settings.json が JSON として有効で、hooks のスクリプト参照先が存在するか確認する。"""
    try:
        data = json.loads(settings_json.read_text(encoding="utf-8"))
    except json.JSONDecodeError as exc:
        return [f"{settings_json}: JSON として不正です: {exc}"]

    errors: list[str] = []
    hooks = data.get("hooks", {}) if isinstance(data, dict) else {}
    for event, groups in hooks.items():
        for group in groups:
            for hook in group.get("hooks", []):
                if event == "PreToolUse" and hook.get("onFailure") != "block":
                    errors.append(
                        f"{settings_json}: PreToolUse のフックに onFailure: \"block\" が必要です"
                        "（フック失敗時に素通り（fail-open）させないため）"
                    )
                parts = [str(hook.get("command", "")), *map(str, hook.get("args", []))]
                for part in parts:
                    m = HOOK_SCRIPT_PATTERN.search(part)
                    if m and not (repo_root / m.group(1)).exists():
                        errors.append(
                            f"{settings_json}: {event} のフック参照先が存在しません: '{m.group(1)}'"
                        )
    return errors


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="カスタマイズリポジトリの整合性検証を実行します。",
    )
    parser.add_argument(
        "--root",
        default=None,
        help="リポジトリルート（デフォルト: このスクリプトが属する .claude ルート）",
    )
    parser.add_argument(
        "--run-tests",
        action="store_true",
        help="scripts 配下の単体テストもあわせて実行する",
    )
    args = parser.parse_args(list(argv) if argv is not None else None)
    log = Logger(prefix="repo")

    repo_root = Path(args.root).resolve() if args.root else Path(__file__).resolve().parents[2]
    errors = validate_repo_customizations(repo_root)
    for err in errors:
        log.error(err)

    exit_code = 1 if errors else 0
    if args.run_tests:
        try:
            run_command(
                [
                    sys.executable,
                    "-m",
                    "unittest",
                    "discover",
                    "-s",
                    "scripts",
                    "-t",
                    ".",
                    "-p",
                    "*.py",
                    "-v",
                ],
                cwd=repo_root,
                capture_output=False,
            )
        except CommandError as exc:
            log.error(str(exc))
            exit_code = 1
    return exit_code


class TestValidateCustomizations(unittest.TestCase):
    """validate_customizations.py の単体テスト。"""

    def test_detects_missing_frontmatter_and_broken_ref(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            skill_dir = root / "skills" / "demo"
            skill_dir.mkdir(parents=True)
            (skill_dir / "SKILL.md").write_text(
                "---\nname: wrong-name\ndescription: demo\n---\n\n`scripts/missing.py`\n",
                encoding="utf-8",
            )
            errors = validate_repo_customizations(root)
            self.assertEqual(len(errors), 2)

    def test_detects_bare_relative_template_path(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "templates").mkdir()
            (root / "templates" / "a.md").write_text("# a", encoding="utf-8")
            skill_dir = root / "skills" / "demo"
            skill_dir.mkdir(parents=True)
            head = "---" + chr(10) + "name: demo" + chr(10) + "description: demo" + chr(10) + "---"
            skill_md = skill_dir / "SKILL.md"
            skill_md.write_text(head + chr(10) + "`templates/a.md`", encoding="utf-8")
            self.assertEqual(len(validate_repo_customizations(root)), 1)
            skill_md.write_text(head + chr(10) + "`.claude/templates/a.md`", encoding="utf-8")
            self.assertEqual(validate_repo_customizations(root), [])

    def test_detects_parent_relative_path_reference(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "scripts").mkdir()
            (root / "scripts" / "a.py").write_text("", encoding="utf-8")
            skill_dir = root / "skills" / "demo"
            skill_dir.mkdir(parents=True)
            head = "---" + chr(10) + "name: demo" + chr(10) + "description: demo" + chr(10) + "---"
            skill_md = skill_dir / "SKILL.md"
            skill_md.write_text(head + chr(10) + "`../../scripts/a.py`", encoding="utf-8")
            self.assertEqual(len(validate_repo_customizations(root)), 1)
            skill_md.write_text(head + chr(10) + "`.claude/scripts/a.py`", encoding="utf-8")
            self.assertEqual(validate_repo_customizations(root), [])

    def test_detects_invalid_rule_frontmatter(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            rules_dir = root / "rules"
            rules_dir.mkdir(parents=True)
            (rules_dir / "legacy_trigger.md").write_text(
                "---\ntrigger: glob\nglobs: \"*.py\"\n---\n",
                encoding="utf-8",
            )
            (rules_dir / "string_paths.md").write_text(
                '---\npaths: "**/*.py"\n---\n',
                encoding="utf-8",
            )
            (rules_dir / "unquoted_paths.md").write_text(
                "---\npaths:\n  - **/*.py\n---\n",
                encoding="utf-8",
            )
            (rules_dir / "valid.md").write_text(
                '---\npaths:\n  - "**/*.py"\n  - "**/*.{js,mjs}"\n---\n',
                encoding="utf-8",
            )
            (rules_dir / "always_loaded.md").write_text("# 常時読み込み\n", encoding="utf-8")
            errors = validate_repo_customizations(root)
            self.assertEqual(len(errors), 3)

    def test_rejects_models_above_sonnet(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            agents_dir = root / "agents"
            agents_dir.mkdir()
            for name in ("opus", "fable", "inherit", "claude-opus-5-5"):
                (agents_dir / f"{name.replace('-', '_')}.md").write_text(
                    "---\nname: " + name.replace("-", "_") + "\ndescription: demo\nmodel: " + name + "\n---\n",
                    encoding="utf-8",
                )
            errors = validate_repo_customizations(root)
            self.assertEqual(len([e for e in errors if "無効な model" in e]), 4)

    def test_detects_invalid_agent_and_settings(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            agents_dir = root / "agents"
            agents_dir.mkdir()
            (agents_dir / "bad.md").write_text(
                "---\nname: bad\ndescription: demo\nsubagent: true\nmodel: flash\n---\n",
                encoding="utf-8",
            )
            (root / "settings.json").write_text(
                json.dumps(
                    {
                        "hooks": {
                            "PreToolUse": [
                                {
                                    "matcher": "Bash",
                                    "hooks": [
                                        {
                                            "type": "command",
                                            "command": "python",
                                            "args": ["${CLAUDE_PROJECT_DIR}/.claude/missing.py"],
                                            "onFailure": "block",
                                        }
                                    ],
                                }
                            ]
                        }
                    }
                ),
                encoding="utf-8",
            )
            errors = validate_repo_customizations(root)
            self.assertEqual(len(errors), 4)

    def test_requires_on_failure_block_for_pretooluse_hooks(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            hook = {"type": "command", "command": "python", "args": []}
            (root / "settings.json").write_text(
                json.dumps({"hooks": {"PreToolUse": [{"matcher": "Bash", "hooks": [hook]}]}}),
                encoding="utf-8",
            )
            self.assertEqual(len(validate_repo_customizations(root)), 1)
            hook["onFailure"] = "block"
            (root / "settings.json").write_text(
                json.dumps({"hooks": {"PreToolUse": [{"matcher": "Bash", "hooks": [hook]}]}}),
                encoding="utf-8",
            )
            self.assertEqual(validate_repo_customizations(root), [])

    def test_settings_pretooluse_wiring_runs_hook(self) -> None:
        repo_root = Path(__file__).resolve().parents[2]
        settings = json.loads((repo_root / "settings.json").read_text(encoding="utf-8"))
        (group,) = settings["hooks"]["PreToolUse"]
        # matcher は英数字・_・-・空白・, と | のみなら完全一致のツール名リスト（公式 docs: Hooks）
        self.assertRegex(group["matcher"], r"^[A-Za-z0-9_\- ,|]+$")
        self.assertEqual(set(re.split(r"[|,]", group["matcher"])), {"Bash", "PowerShell"})
        (hook,) = group["hooks"]
        self.assertEqual(hook["command"], "python")
        self.assertGreater(hook["timeout"], 0)
        (arg,) = hook["args"]
        self.assertTrue(arg.startswith("${CLAUDE_PROJECT_DIR}/.claude/"))
        script = repo_root / arg.removeprefix("${CLAUDE_PROJECT_DIR}/.claude/")

        def run(tool: str, command: str) -> subprocess.CompletedProcess[str]:
            payload = {"tool_name": tool, "tool_input": {"command": command}, "cwd": str(repo_root)}
            return subprocess.run(
                [sys.executable, str(script)],
                input=json.dumps(payload),
                capture_output=True,
                text=True,
                encoding="utf-8",
                check=False,
            )

        for tool in ("Bash", "PowerShell"):
            denied = run(tool, "git commit -m x")
            self.assertEqual(denied.returncode, 0)
            decision = json.loads(denied.stdout)["hookSpecificOutput"]["permissionDecision"]
            self.assertEqual(decision, "deny")
        self.assertEqual(run("Bash", "git status").stdout.strip(), "")

    def test_settings_permissions_cover_both_shell_tools(self) -> None:
        repo_root = Path(__file__).resolve().parents[2]
        perms = json.loads((repo_root / "settings.json").read_text(encoding="utf-8"))["permissions"]
        for kind in ("deny", "ask"):
            rules = perms[kind]
            bash = {r.removeprefix("Bash(") for r in rules if r.startswith("Bash(")}
            ps = {r.removeprefix("PowerShell(") for r in rules if r.startswith("PowerShell(")}
            self.assertEqual(bash, ps, kind)

    def test_current_repo_passes(self) -> None:
        repo_root = Path(__file__).resolve().parents[2]
        self.assertEqual(validate_repo_customizations(repo_root), [])


if __name__ == "__main__":
    raise SystemExit(main())
