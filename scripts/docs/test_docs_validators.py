"""validate_structure.py と validate_links.py の単体テスト。"""

from __future__ import annotations

import tempfile
import unittest
from datetime import date
from pathlib import Path

from scripts.docs.find_refs import find_references
from scripts.docs.find_refs import main as find_refs_main
from scripts.docs.new_doc import create_docs
from scripts.docs.new_doc import main as new_doc_main
from scripts.docs.validate_links import main as validate_links_main
from scripts.docs.validate_structure import main as validate_structure_main
from scripts.docs.validate_structure import validate_file


class TestDocsValidators(unittest.TestCase):
    """設計資料検証スクリプトのテスト群。"""

    def test_templates_pass_structure_with_allow_placeholders(self) -> None:
        """リポジトリ内の全テンプレートが構造検証を通過することを確認する。"""
        templates_dir = Path("templates")
        if not templates_dir.exists():
            self.skipTest("templates ディレクトリが存在しません")

        for doc_type in ("project", "architecture", "conventions", "verification"):
            target = templates_dir / "docs" / "apps" / f"{doc_type}.md"
            code = validate_structure_main(
                [str(target), "--type", doc_type, "--allow-placeholders"]
            )
            self.assertEqual(code, 0, f"{target} の構造検証に失敗しました")

        for folder, doc_type in (
            ("features", "feature"),
            ("interfaces", "http_api"),
            ("interfaces", "non_http"),
            ("models", "model"),
            ("screens", "screen"),
            ("screens/parts", "part"),
            ("adrs", "adr"),
        ):
            target = templates_dir / "docs" / folder / f"{doc_type}.md"
            code = validate_structure_main(
                [str(target), "--type", doc_type, "--allow-placeholders"]
            )
            self.assertEqual(code, 0, f"{target} の構造検証に失敗しました")

    def test_structure_detects_missing_heading_and_placeholder(self) -> None:
        """必須見出しの欠落と未記入プレースホルダを検出することを確認する。"""
        with tempfile.TemporaryDirectory() as tmp:
            feature_file = Path(tmp) / "login.md"
            feature_file.write_text(
                "# ログイン\n\n## 概要\n- <概要を簡潔に記述>\n\n## 利用権限・認可\n- 全員可\n",
                encoding="utf-8",
            )
            code = validate_structure_main([str(feature_file), "--type", "feature"])
            self.assertEqual(code, 1)

    def test_structure_valid_adr_and_invalid_status(self) -> None:
        """ADR ステータスの正常系と不正値を検証する。"""
        with tempfile.TemporaryDirectory() as tmp:
            adr_file = Path(tmp) / "adr-001.md"
            base = (
                "# ADR-001: DB 選定\n"
                "- 日付: 2026-12-06\n"
                "- ステータス: {status}\n\n"
                "## 背景と課題\n- 永続化が必要\n\n"
                "## 決定事項と理由\n- 決定: SQLite\n- 理由: 軽量\n\n"
                "## 見送った選択肢\n| 選択肢 | 見送った理由 |\n|---|---|\n| PostgreSQL | 過剰 |\n\n"
                "## 反映先・関連資料\n- なし\n"
            )
            adr_file.write_text(base.format(status="採用"), encoding="utf-8")
            self.assertEqual(validate_structure_main([str(adr_file), "--type", "adr"]), 0)

            adr_file.write_text(base.format(status="保留"), encoding="utf-8")
            self.assertEqual(validate_structure_main([str(adr_file), "--type", "adr"]), 1)

    def test_links_detects_broken_link_and_reverse_heading(self) -> None:
        """リンク切れと禁止された逆リンク見出しを検出することを確認する。"""
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            api_file = root / "api.md"
            feature_file = root / "feature.md"

            api_file.write_text("# API\n\n## 関連機能\n- [機能](feature.md)\n", encoding="utf-8")
            feature_file.write_text("# 機能\n\n- [存在しない](missing.md)\n", encoding="utf-8")

            self.assertEqual(validate_links_main([str(api_file), "--root", str(root)]), 1)
            self.assertEqual(validate_links_main([str(feature_file), "--root", str(root)]), 1)

            # 修正後は通過する
            api_file.write_text("# API\n\n## 概要\n- テスト\n", encoding="utf-8")
            feature_file.write_text("# 機能\n\n- [API](api.md)\n", encoding="utf-8")
            self.assertEqual(validate_links_main([str(root), "--root", str(root)]), 0)

    def test_structure_stem_title_mismatch_and_bloat_warning(self) -> None:
        """1行目見出し不一致エラーと肥大化警告を検証する。"""
        with tempfile.TemporaryDirectory() as tmp:
            feature_file = Path(tmp) / "user-login.md"
            body = "\n".join(
                [
                    "# wrong-title",
                    "## 概要",
                    "- 説明",
                    "## 利用権限・認可",
                    "- 全員可",
                    "## 関連資料",
                    "- なし",
                    "## 前提・事後条件",
                    "- なし",
                    "## 振る舞い",
                    "- ログインする",
                    "## 業務規則",
                    "- なし",
                    "## 異常規則",
                    "- なし",
                    "## 受け入れ条件",
                    *[f"- [ ] 条件{i}" for i in range(1, 13)],
                    *[f"補足行 {i}" for i in range(140)],
                ]
            )
            feature_file.write_text(body, encoding="utf-8")
            warnings: list[str] = []
            errors = validate_file(feature_file, doc_type="feature", warnings=warnings)
            self.assertTrue(any("1行目の '# 見出し'" in e for e in errors))
            self.assertEqual(len(warnings), 2)

            # 1行目を修正すれば通常は exit 0、--strict では exit 1
            fixed = body.replace("# wrong-title", "# user-login", 1)
            feature_file.write_text(fixed, encoding="utf-8")
            self.assertEqual(validate_structure_main([str(feature_file), "--type", "feature"]), 0)
            self.assertEqual(
                validate_structure_main([str(feature_file), "--type", "feature", "--strict"]),
                1,
            )

    def test_new_doc_creates_feature_adr_and_app(self) -> None:
        """new_doc.py が各テンプレートから規約通りに生成することを確認する。"""
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            created = create_docs(
                "feature",
                name="user-login",
                root_dir=root,
            )
            self.assertEqual(created, [root / "docs" / "features" / "user-login.md"])
            text = created[0].read_text(encoding="utf-8")
            self.assertTrue(text.startswith("# user-login\n"))

            adr_created = create_docs(
                "adr",
                name="sqlite-choice",
                title="SQLite の採用",
                root_dir=root,
                today=date(2026, 12, 7),
            )
            self.assertEqual(adr_created, [root / "docs" / "adrs" / "20261207-sqlite-choice.md"])
            adr_text = adr_created[0].read_text(encoding="utf-8")
            self.assertIn("# ADR: SQLite の採用", adr_text)
            self.assertIn("- 日付: 2026-12-07", adr_text)
            self.assertIn("- ステータス: 提案", adr_text)

            app_created = create_docs("app", root_dir=root)
            self.assertEqual(len(app_created), 4)
            self.assertEqual(
                new_doc_main(["--type", "feature", "--name", "Invalid_Name", "--root", str(root)]),
                1,
            )

    def test_find_refs_detects_incoming_links(self) -> None:
        """find_refs.py が対象ファイルへの参照リンクを逆引きできることを確認する。"""
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            docs = root / "docs"
            (docs / "models").mkdir(parents=True)
            (docs / "features").mkdir(parents=True)
            model = docs / "models" / "user.md"
            feat = docs / "features" / "login.md"
            model.write_text("# user\n", encoding="utf-8")
            feat.write_text("# login\n- [User](../models/user.md)\n", encoding="utf-8")

            hits = find_references([model], [docs], root)
            self.assertEqual(len(hits), 1)
            self.assertIn("[User](../models/user.md)", hits[0])
            self.assertEqual(
                find_refs_main(
                    [str(model), "--search", str(docs), "--root", str(root), "--fail-on-found"]
                ),
                1,
            )


if __name__ == "__main__":
    unittest.main()
