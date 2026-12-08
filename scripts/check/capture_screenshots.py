"""Playwright E2E テスト資産を活用して画面スクリーンショットを差分撮像・自動整理するスクリプト。"""

from __future__ import annotations

import argparse
import ast
import hashlib
import html
import json
import re
import sys
import tomllib
from collections.abc import Sequence
from datetime import datetime
from pathlib import Path
from typing import Any

if __package__ in (None, ""):
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from scripts.check.run_checks import resolve_venv_tool
from scripts.common.log import Logger
from scripts.common.loopback import check_loopback_available
from scripts.common.runner import CommandError, run_command

SCREENSHOTS_REL_DIR = Path("playground") / "screenshots"
E2E_REL_DIR = Path("tests") / "e2e"
MANIFEST_FILENAME = "manifest.json"
CAPTURE_LOG_FILENAME = ".capture_log.jsonl"
INDEX_FILENAME = "index.html"
DEPS_COMMENT_PATTERN = re.compile(r"^\s*#\s*screenshot-deps:\s*(.+)$", re.MULTILINE)


def has_playwright_dependency(root_dir: Path) -> bool:
    """pyproject.toml に Playwright 系パッケージが記載されているか判定する。"""
    pyproject_path = root_dir / "pyproject.toml"
    if not pyproject_path.is_file():
        return False
    try:
        data = tomllib.loads(pyproject_path.read_text(encoding="utf-8"))
    except (OSError, tomllib.TOMLDecodeError):
        return False

    candidates: list[str] = []
    project = data.get("project")
    if isinstance(project, dict) and isinstance(project.get("dependencies"), list):
        candidates.extend(x for x in project["dependencies"] if isinstance(x, str))
    dep_groups = data.get("dependency-groups")
    if isinstance(dep_groups, dict):
        for items in dep_groups.values():
            if isinstance(items, list):
                candidates.extend(x for x in items if isinstance(x, str))

    return any("playwright" in pkg.lower() for pkg in candidates)


def discover_e2e_test_files(e2e_dir: Path) -> list[Path]:
    """tests/e2e 配下の pytest 対象ファイルをソート順で返す。"""
    if not e2e_dir.is_dir():
        return []
    found = {
        *e2e_dir.rglob("test_*.py"),
        *e2e_dir.rglob("*_test.py"),
    }
    return sorted(p for p in found if p.is_file())


def _extract_declared_deps(test_file: Path) -> list[str]:
    """テストファイル内の SCREENSHOT_DEPS 変数または # screenshot-deps: コメントを抽出する。"""
    deps: list[str] = []
    try:
        content = test_file.read_text(encoding="utf-8")
    except OSError:
        return deps

    for match in DEPS_COMMENT_PATTERN.finditer(content):
        for item in match.group(1).split(","):
            cleaned = item.strip()
            if cleaned:
                deps.append(cleaned)

    try:
        tree = ast.parse(content, filename=str(test_file))
    except SyntaxError:
        return deps

    for node in tree.body:
        if not isinstance(node, ast.Assign):
            continue
        for target in node.targets:
            if isinstance(target, ast.Name) and target.id == "SCREENSHOT_DEPS":
                try:
                    value = ast.literal_eval(node.value)
                except (ValueError, SyntaxError):
                    continue
                if isinstance(value, (list, tuple)):
                    deps.extend(str(item).strip() for item in value if str(item).strip())
    return list(dict.fromkeys(deps))


def compute_test_signature(test_file: Path, root_dir: Path) -> str:
    """テストファイル本体と宣言された依存ファイルの SHA-256 合算ハッシュを返す。"""
    hasher = hashlib.sha256()
    hasher.update(test_file.read_bytes())

    for raw_dep in _extract_declared_deps(test_file):
        dep_paths = (
            sorted(root_dir.glob(raw_dep))
            if any(c in raw_dep for c in "*?[")
            else [root_dir / raw_dep]
        )
        for dep_path in dep_paths:
            if dep_path.is_file():
                rel = dep_path.relative_to(root_dir).as_posix()
                hasher.update(rel.encode("utf-8"))
                hasher.update(dep_path.read_bytes())
    return hasher.hexdigest()


def load_manifest(manifest_path: Path) -> dict[str, Any]:
    """manifest.json を読み込む。未存在・破損時は空構造を返す。"""
    if not manifest_path.is_file():
        return {"version": 1, "tests": {}}
    try:
        data = json.loads(manifest_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return {"version": 1, "tests": {}}
    if not isinstance(data, dict) or not isinstance(data.get("tests"), dict):
        return {"version": 1, "tests": {}}
    return data


def save_manifest(manifest_path: Path, manifest: dict[str, Any]) -> None:
    """manifest.json を整形して保存する。"""
    manifest_path.parent.mkdir(parents=True, exist_ok=True)
    manifest_path.write_text(
        json.dumps(manifest, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )


def _matches_screen_filter(
    test_file: Path,
    recorded_images: list[str],
    screen_filters: set[str],
) -> bool:
    """テストファイル名または記録済みスクリーン名がフィルタに一致するか判定する。"""
    stem = test_file.stem
    normalized_stem = stem.removeprefix("test_").removesuffix("_test")
    if stem in screen_filters or normalized_stem in screen_filters:
        return True
    for img_rel in recorded_images:
        screen_name = Path(img_rel).parts[0] if Path(img_rel).parts else ""
        if screen_name in screen_filters:
            return True
    return False


def select_target_tests(
    root_dir: Path,
    test_files: list[Path],
    manifest: dict[str, Any],
    screenshots_dir: Path,
    *,
    capture_all: bool = False,
    screen_filters: Sequence[str] = (),
) -> tuple[list[Path], dict[str, str]]:
    """再撮像が必要なテストファイル一覧と各ファイルのハッシュ辞書を返す。"""
    filter_set = {s.strip() for s in screen_filters if s.strip()}
    recorded_tests: dict[str, Any] = manifest.get("tests", {})
    targets: list[Path] = []
    signatures: dict[str, str] = {}

    for test_file in test_files:
        rel_key = test_file.relative_to(root_dir).as_posix()
        sig = compute_test_signature(test_file, root_dir)
        signatures[rel_key] = sig
        entry = recorded_tests.get(rel_key)
        recorded_images = entry.get("images", []) if isinstance(entry, dict) else []

        if filter_set:
            if _matches_screen_filter(test_file, recorded_images, filter_set):
                targets.append(test_file)
            continue

        if capture_all:
            targets.append(test_file)
            continue

        missing_image = not recorded_images or any(
            not (screenshots_dir / img_rel).is_file() for img_rel in recorded_images
        )
        hash_changed = not isinstance(entry, dict) or entry.get("hash") != sig
        if missing_image or hash_changed:
            targets.append(test_file)

    return targets, signatures


def _read_capture_log(
    log_path: Path, root_dir: Path, screenshots_dir: Path
) -> dict[str, list[str]]:
    """撮像ログ JSONL からテストごとの生成画像相対パス一覧を集計する。"""
    captured: dict[str, list[str]] = {}
    if not log_path.is_file():
        return captured

    for line in log_path.read_text(encoding="utf-8").splitlines():
        if not line.strip():
            continue
        try:
            record = json.loads(line)
        except json.JSONDecodeError:
            continue
        raw_test = record.get("test")
        raw_image = record.get("image")
        if not isinstance(raw_test, str) or not isinstance(raw_image, str):
            continue
        test_path = Path(raw_test)
        rel_test = (
            test_path.resolve().relative_to(root_dir.resolve()).as_posix()
            if test_path.is_absolute()
            else Path(raw_test).as_posix()
        )
        img_path = Path(raw_image)
        rel_img = (
            img_path.resolve().relative_to(screenshots_dir.resolve()).as_posix()
            if img_path.is_absolute()
            else Path(raw_image).as_posix()
        )
        items = captured.setdefault(rel_test, [])
        if rel_img not in items:
            items.append(rel_img)
    return captured


def cleanup_stale_screenshots(
    screenshots_dir: Path,
    manifest: dict[str, Any],
    *,
    logger: Logger | None = None,
) -> int:
    """マニフェストに紐づかない古い画像ファイルおよび空ディレクトリを削除する。"""
    if not screenshots_dir.is_dir():
        return 0
    log = logger or Logger(prefix="screenshots")
    valid_images: set[str] = set()
    for entry in manifest.get("tests", {}).values():
        if isinstance(entry, dict):
            for img in entry.get("images", []):
                if isinstance(img, str):
                    valid_images.add(img)

    removed_count = 0
    for png_path in sorted(screenshots_dir.rglob("*.png")):
        rel_img = png_path.relative_to(screenshots_dir).as_posix()
        if rel_img not in valid_images:
            png_path.unlink(missing_ok=True)
            removed_count += 1
            log.info(f"古いスクリーンショットを削除しました: {rel_img}")

    for child in sorted(screenshots_dir.rglob("*"), reverse=True):
        if child.is_dir() and not any(child.iterdir()):
            child.rmdir()

    return removed_count


def generate_index_html(screenshots_dir: Path) -> Path:
    """playground/screenshots 配下の画像一覧 HTML を生成する。"""
    screenshots_dir.mkdir(parents=True, exist_ok=True)
    grouped: dict[str, list[Path]] = {}
    for png_path in sorted(screenshots_dir.rglob("*.png")):
        rel = png_path.relative_to(screenshots_dir)
        screen = rel.parts[0] if len(rel.parts) > 1 else "root"
        grouped.setdefault(screen, []).append(rel)

    sections: list[str] = []
    for screen, images in grouped.items():
        cards: list[str] = []
        for rel in images:
            img_src = html.escape(rel.as_posix())
            state_label = html.escape(rel.stem)
            cards.append(
                f'<figure class="card">'
                f'<a href="{img_src}" target="_blank" rel="noopener">'
                f'<img src="{img_src}" alt="{html.escape(screen)} - {state_label}" loading="lazy">'
                f"</a>"
                f"<figcaption>{state_label}</figcaption>"
                f"</figure>"
            )
        sections.append(
            f'<section class="screen-group">'
            f"<h2>{html.escape(screen)}</h2>"
            f'<div class="grid">{"".join(cards)}</div>'
            f"</section>"
        )

    body_content = "".join(sections) if sections else "<p>スクリーンショットはまだありません。</p>"
    generated_at = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    page_html = f"""<!DOCTYPE html>
<html lang="ja">
<head>
  <meta charset="UTF-8">
  <meta name="viewport" content="width=device-width, initial-scale=1.0">
  <title>画面スクリーンショット一覧</title>
  <style>
    body {{
      font-family: system-ui, sans-serif; margin: 24px;
      background: #f6f7f9; color: #1f2328;
    }}
    header {{
      display: flex; justify-content: space-between;
      align-items: baseline; margin-bottom: 24px;
    }}
    h1 {{ font-size: 20px; margin: 0; }}
    .meta {{ color: #636c76; font-size: 13px; }}
    .screen-group {{ margin-bottom: 32px; }}
    .screen-group h2 {{
      font-size: 16px; border-bottom: 1px solid #d0d7de;
      padding-bottom: 6px; margin-bottom: 12px;
    }}
    .grid {{
      display: grid; grid-template-columns: repeat(auto-fill, minmax(280px, 1fr));
      gap: 16px;
    }}
    .card {{
      background: #fff; border: 1px solid #d0d7de;
      border-radius: 8px; padding: 10px; margin: 0;
    }}
    .card img {{
      width: 100%; height: 180px; object-fit: cover; object-position: top;
      border-radius: 4px; border: 1px solid #eaeef2; display: block;
    }}
    .card figcaption {{ margin-top: 8px; font-size: 13px; font-weight: 600; }}
  </style>
</head>
<body>
  <header>
    <h1>画面スクリーンショット一覧</h1>
    <span class="meta">更新: {html.escape(generated_at)}</span>
  </header>
  {body_content}
</body>
</html>
"""
    index_path = screenshots_dir / INDEX_FILENAME
    index_path.write_text(page_html, encoding="utf-8")
    return index_path


def run_capture(
    root_dir: Path,
    *,
    capture_all: bool = False,
    screen_filters: Sequence[str] = (),
    force: bool = False,
    dry_run: bool = False,
    logger: Logger | None = None,
) -> int:
    """差分判定・E2E 実行・古い画像の自動整理・一覧生成を実行する。"""
    log = logger or Logger(prefix="screenshots", dry_run=dry_run)
    e2e_dir = root_dir / E2E_REL_DIR
    screenshots_dir = root_dir / SCREENSHOTS_REL_DIR
    manifest_path = screenshots_dir / MANIFEST_FILENAME

    if not e2e_dir.is_dir():
        log.info("tests/e2e が存在しないためスクリーンショット撮像をスキップします")
        return 0
    if not force and not has_playwright_dependency(root_dir):
        log.info("Playwright 依存が pyproject.toml に未定義のためスキップします")
        return 0

    pytest_bin = resolve_venv_tool(root_dir, "pytest")
    if not pytest_bin:
        log.info("pytest が見つからないためスキップします")
        return 0

    test_files = discover_e2e_test_files(e2e_dir)
    manifest = load_manifest(manifest_path)

    # 削除されたテストのエントリを先に整理
    current_keys = {p.relative_to(root_dir).as_posix() for p in test_files}
    stale_keys = [k for k in manifest["tests"] if k not in current_keys]
    for stale_key in stale_keys:
        del manifest["tests"][stale_key]
        log.info(f"削除されたテストをマニフェストから除外しました: {stale_key}")

    targets, signatures = select_target_tests(
        root_dir,
        test_files,
        manifest,
        screenshots_dir,
        capture_all=capture_all,
        screen_filters=screen_filters,
    )

    if not targets:
        log.info("新規・変更された画面テストはありません")
        if not dry_run:
            cleanup_stale_screenshots(screenshots_dir, manifest, logger=log)
            save_manifest(manifest_path, manifest)
            generate_index_html(screenshots_dir)
        return 0

    log.info(f"撮像対象テスト ({len(targets)} 件): {', '.join(p.name for p in targets)}")
    if dry_run:
        return 0

    loopback_err = check_loopback_available()
    if loopback_err is not None:
        log.error(loopback_err)
        return 1

    screenshots_dir.mkdir(parents=True, exist_ok=True)
    log_path = screenshots_dir / CAPTURE_LOG_FILENAME
    log_path.unlink(missing_ok=True)

    env = {
        "DEVENV_CAPTURE_SCREENSHOTS": "1",
        "DEVENV_SCREENSHOT_DIR": str(screenshots_dir),
        "DEVENV_SCREENSHOT_LOG": str(log_path),
    }
    try:
        run_command(
            [pytest_bin, "-m", "e2e", *[str(p) for p in targets]],
            cwd=root_dir,
            env=env,
            capture_output=False,
        )
    except CommandError as exc:
        log.error(str(exc))
        log_path.unlink(missing_ok=True)
        return 1

    captured_map = _read_capture_log(log_path, root_dir, screenshots_dir)
    log_path.unlink(missing_ok=True)

    for target in targets:
        rel_key = target.relative_to(root_dir).as_posix()
        manifest["tests"][rel_key] = {
            "hash": signatures[rel_key],
            "images": captured_map.get(rel_key, []),
        }

    cleanup_stale_screenshots(screenshots_dir, manifest, logger=log)
    save_manifest(manifest_path, manifest)
    index_path = generate_index_html(screenshots_dir)
    log.info(f"スクリーンショット一覧を更新しました: {index_path}")
    return 0


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Playwright E2E テストから画面スクリーンショットを差分撮像・整理します。",
    )
    parser.add_argument("--root", default=".", help="対象プロジェクトルート（デフォルト: .）")
    parser.add_argument("--all", action="store_true", help="全 E2E テストを再撮像する")
    parser.add_argument(
        "--screens",
        default="",
        help="再撮像する画面名またはテスト名（カンマ区切り）",
    )
    parser.add_argument(
        "--force",
        action="store_true",
        help="pyproject.toml の Playwright 依存チェックを無視して実行する",
    )
    parser.add_argument("--dry-run", action="store_true", help="対象判定のみ行い実行しない")
    args = parser.parse_args(list(argv) if argv is not None else None)
    filters = [s for s in args.screens.split(",") if s.strip()] if args.screens else []
    return run_capture(
        Path(args.root).resolve(),
        capture_all=args.all,
        screen_filters=filters,
        force=args.force,
        dry_run=args.dry_run,
    )


if __name__ == "__main__":
    raise SystemExit(main())
