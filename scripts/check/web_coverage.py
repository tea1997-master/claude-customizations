"""Node.js 不要で Playwright (CDP) の HTML / CSS / JS カバレッジを集計するモジュール。"""

from __future__ import annotations

import argparse
import json
import sys
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

if __package__ in (None, ""):
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from scripts.check.run_checks import IGNORE_DIRS
from scripts.common.log import Logger

DEFAULT_WEB_COVERAGE_REL_DIR = Path("playground") / "coverage" / "web"
TARGET_WEB_EXTENSIONS: set[str] = {".js", ".mjs", ".css", ".html"}


@dataclass(frozen=True)
class FileCoverageResult:
    """単一 Web ファイルの計測結果。"""

    rel_path: str
    kind: str  # "JS" | "CSS" | "HTML"
    total_units: int
    covered_units: int
    missing_lines: tuple[int, ...] = ()

    @property
    def percent(self) -> float:
        if self.total_units == 0:
            return 100.0
        return (self.covered_units / self.total_units) * 100.0


def discover_web_files(root_dir: Path, target_dir: Path | None = None) -> list[Path]:
    """ワークスペース内の対象 HTML / CSS / JS ファイルを収集する。"""
    if target_dir is not None:
        search_root = target_dir if target_dir.is_absolute() else (root_dir / target_dir)
    elif (root_dir / "src").is_dir():
        search_root = root_dir / "src"
    else:
        search_root = root_dir

    if not search_root.is_dir():
        return []

    files: list[Path] = []
    for path in sorted(search_root.rglob("*")):
        if not path.is_file() or path.suffix not in TARGET_WEB_EXTENSIONS:
            continue
        rel_parts = path.relative_to(root_dir).parts
        if any(part in IGNORE_DIRS for part in rel_parts):
            continue
        files.append(path)
    return files


def match_url_to_file(url: str, candidates: list[Path], root_dir: Path) -> Path | None:
    """配信 URL をワークスペース内のローカルファイルへ最長サフィックス一致で対応付ける。"""
    parsed = urlparse(url)
    url_path = parsed.path.strip("/")
    if not url_path:
        return None

    url_parts = tuple(p for p in url_path.split("/") if p)
    best_match: Path | None = None
    best_score = 0

    for candidate in candidates:
        rel_parts = candidate.relative_to(root_dir).parts
        score = 0
        for u_part, f_part in zip(reversed(url_parts), reversed(rel_parts), strict=False):
            if u_part != f_part:
                break
            score += 1
        if score > best_score:
            best_score = score
            best_match = candidate

    return best_match if best_score > 0 else None


def _line_char_spans(text: str) -> list[tuple[int, int, int]]:
    """各非空行の (行番号, start_offset, end_offset) を返す。"""
    spans: list[tuple[int, int, int]] = []
    offset = 0
    for line_no, line in enumerate(text.splitlines(keepends=True), start=1):
        stripped = line.strip()
        length = len(line)
        if stripped and not stripped.startswith(("//", "/*", "*", "*/")):
            spans.append((line_no, offset, offset + length))
        offset += length
    return spans


def _is_js_offset_covered(pos: int, ranges: list[dict[str, Any]]) -> bool:
    """V8 Precise Coverage の仕様に従い、最小包含レンジの count > 0 で実行済みか判定する。"""
    best_span: int | None = None
    best_count = 0
    for rng in ranges:
        start = int(rng.get("startOffset", 0))
        end = int(rng.get("endOffset", 0))
        if start <= pos < end:
            span = end - start
            if best_span is None or span < best_span:
                best_span = span
                best_count = int(rng.get("count", 0))
    return best_count > 0


def evaluate_js_coverage(
    file_path: Path,
    root_dir: Path,
    ranges_list: list[list[dict[str, Any]]],
) -> FileCoverageResult:
    """JS ファイルの行単位カバレッジを算出する。"""
    text = file_path.read_text(encoding="utf-8", errors="replace")
    spans = _line_char_spans(text)
    merged_ranges = [rng for sub in ranges_list for rng in sub]

    covered = 0
    missing: list[int] = []
    for line_no, start, end in spans:
        # 行内のいずれかの文字オフセットが実行済みならカバー扱い
        line_hit = any(
            _is_js_offset_covered(pos, merged_ranges) for pos in (start, (start + end) // 2)
        )
        if line_hit:
            covered += 1
        else:
            missing.append(line_no)

    return FileCoverageResult(
        rel_path=file_path.relative_to(root_dir).as_posix(),
        kind="JS",
        total_units=len(spans),
        covered_units=covered,
        missing_lines=tuple(missing),
    )


def evaluate_css_coverage(
    file_path: Path,
    root_dir: Path,
    ranges_list: list[list[dict[str, Any]]],
) -> FileCoverageResult:
    """CSS ファイルの行単位ルール使用率を算出する。"""
    text = file_path.read_text(encoding="utf-8", errors="replace")
    spans = _line_char_spans(text)
    used_ranges = [
        (int(r.get("startOffset", 0)), int(r.get("endOffset", 0)))
        for sub in ranges_list
        for r in sub
        if r.get("used") is True
    ]

    covered = 0
    missing: list[int] = []
    for line_no, start, end in spans:
        if any(u_start < end and u_end > start for u_start, u_end in used_ranges):
            covered += 1
        else:
            missing.append(line_no)

    return FileCoverageResult(
        rel_path=file_path.relative_to(root_dir).as_posix(),
        kind="CSS",
        total_units=len(spans),
        covered_units=covered,
        missing_lines=tuple(missing),
    )


def aggregate_web_coverage(
    root_dir: Path,
    coverage_dir: Path,
    *,
    target_dir: Path | None = None,
) -> list[FileCoverageResult]:
    """収集された CDP JSON 群からワークスペース内 HTML / CSS / JS のカバレッジを集計する。"""
    if not coverage_dir.is_dir():
        return []

    json_files = sorted(coverage_dir.glob("*.json"))
    if not json_files:
        return []

    web_files = discover_web_files(root_dir, target_dir=target_dir)
    js_files = [p for p in web_files if p.suffix in {".js", ".mjs"}]
    css_files = [p for p in web_files if p.suffix == ".css"]
    html_files = [p for p in web_files if p.suffix == ".html"]

    js_by_file: dict[Path, list[list[dict[str, Any]]]] = {p: [] for p in js_files}
    css_by_file: dict[Path, list[list[dict[str, Any]]]] = {p: [] for p in css_files}
    visited_html: set[Path] = set()

    for jf in json_files:
        try:
            payload = json.loads(jf.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            continue

        for raw_url in payload.get("urls", []):
            if isinstance(raw_url, str):
                matched_html = match_url_to_file(raw_url, html_files, root_dir)
                if matched_html is not None:
                    visited_html.add(matched_html)

        for entry in payload.get("js", []):
            url = entry.get("url")
            if not isinstance(url, str):
                continue
            matched = match_url_to_file(url, js_files, root_dir)
            if matched is not None:
                ranges = [rng for fn in entry.get("functions", []) for rng in fn.get("ranges", [])]
                js_by_file[matched].append(ranges)

        for entry in payload.get("css", []):
            url = entry.get("url")
            if not isinstance(url, str):
                continue
            matched = match_url_to_file(url, css_files, root_dir)
            if matched is not None:
                css_by_file[matched].append(entry.get("ranges", []))

    results: list[FileCoverageResult] = []
    for path in js_files:
        results.append(evaluate_js_coverage(path, root_dir, js_by_file[path]))
    for path in css_files:
        results.append(evaluate_css_coverage(path, root_dir, css_by_file[path]))
    for path in html_files:
        hit = 1 if path in visited_html else 0
        results.append(
            FileCoverageResult(
                rel_path=path.relative_to(root_dir).as_posix(),
                kind="HTML",
                total_units=1,
                covered_units=hit,
                missing_lines=(),
            )
        )
    return results


def _format_missing(lines: tuple[int, ...], max_items: int = 8) -> str:
    if not lines:
        return "-"
    shown = [str(n) for n in lines[:max_items]]
    if len(lines) > max_items:
        shown.append(f"...(+{len(lines) - max_items})")
    return ", ".join(shown)


def report_web_coverage(
    root_dir: Path,
    coverage_dir: Path | None = None,
    *,
    target_dir: Path | None = None,
    fail_under: float | None = None,
    logger: Logger | None = None,
) -> int:
    """Web カバレッジを集計・表示し、閾値未満なら非0を返す。"""
    log = logger or Logger(prefix="web-cov")
    resolved_cov_dir = coverage_dir or (root_dir / DEFAULT_WEB_COVERAGE_REL_DIR)
    results = aggregate_web_coverage(root_dir, resolved_cov_dir, target_dir=target_dir)
    if not results:
        log.info("Web カバレッジ計測データがないためスキップします")
        return 0

    print("\n[Web Coverage (HTML / CSS / JS)]")
    print(f"{'Kind':<6} {'Cover':>7}  {'File':<45} Missing")
    print("-" * 80)
    total_units = 0
    covered_units = 0
    for item in results:
        total_units += item.total_units
        covered_units += item.covered_units
        missing_str = (
            "unvisited"
            if item.kind == "HTML" and item.covered_units == 0
            else _format_missing(item.missing_lines)
        )
        print(f"{item.kind:<6} {item.percent:6.1f}%  {item.rel_path:<45} {missing_str}")

    overall = (covered_units / total_units * 100.0) if total_units else 100.0
    print("-" * 80)
    print(f"TOTAL  {overall:6.1f}%  ({covered_units}/{total_units})")

    if fail_under is not None and overall < fail_under:
        log.error(f"Web カバレッジ {overall:.1f}% が目標 {fail_under:.1f}% 未満です")
        return 1
    return 0


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Node.js 不要で Playwright (CDP) の HTML / CSS / JS カバレッジを集計します。",
    )
    parser.add_argument("--root", default=".", help="対象プロジェクトルート（デフォルト: .）")
    parser.add_argument("--coverage-dir", default="", help="CDP JSON 格納ディレクトリ")
    parser.add_argument(
        "--target-dir",
        default="",
        help="集計対象ディレクトリ（未指定時は src/ があれば src/、なければルート全体）",
    )
    parser.add_argument("--fail-under", type=float, default=None, help="最低 Web カバレッジ率 (%%)")
    args = parser.parse_args(list(argv) if argv is not None else None)
    root = Path(args.root).resolve()
    cov_dir = Path(args.coverage_dir).resolve() if args.coverage_dir else None
    target_dir = Path(args.target_dir) if args.target_dir else None
    return report_web_coverage(root, cov_dir, target_dir=target_dir, fail_under=args.fail_under)


if __name__ == "__main__":
    raise SystemExit(main())
