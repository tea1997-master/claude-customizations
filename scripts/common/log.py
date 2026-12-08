"""シンプルなコンソール出力・ロギングユーティリティ。

標準出力・標準エラー出力へのフォーマット済みメッセージ出力を提供する。
"""

from __future__ import annotations

import io
import sys
import unittest
from dataclasses import dataclass


@dataclass
class Logger:
    """スクリプト実行用の軽量ロガー。"""

    prefix: str = "setup"
    dry_run: bool = False
    stdout: io.TextIOBase | None = None
    stderr: io.TextIOBase | None = None

    def _out(self) -> io.TextIOBase:
        return self.stdout if self.stdout is not None else sys.stdout

    def _err(self) -> io.TextIOBase:
        return self.stderr if self.stderr is not None else sys.stderr

    def _format(self, level: str, message: str) -> str:
        dry_tag = "[DRY-RUN] " if self.dry_run else ""
        return f"[{self.prefix}] {dry_tag}{level}: {message}"

    def info(self, message: str) -> None:
        """情報メッセージを出力する。"""
        print(self._format("INFO", message), file=self._out())

    def warn(self, message: str) -> None:
        """警告メッセージを出力する。"""
        print(self._format("WARN", message), file=self._err())

    def error(self, message: str) -> None:
        """エラーメッセージを出力する。"""
        print(self._format("ERROR", message), file=self._err())


class TestLogger(unittest.TestCase):
    """Logger クラスの単体テスト。"""

    def test_info_writes_to_stdout(self) -> None:
        out = io.StringIO()
        err = io.StringIO()
        logger = Logger(prefix="test", stdout=out, stderr=err)
        logger.info("完了しました")
        self.assertEqual(out.getvalue().strip(), "[test] INFO: 完了しました")
        self.assertEqual(err.getvalue(), "")

    def test_warn_and_error_write_to_stderr(self) -> None:
        out = io.StringIO()
        err = io.StringIO()
        logger = Logger(prefix="test", stdout=out, stderr=err)
        logger.warn("注意が必要です")
        logger.error("失敗しました")
        self.assertEqual(out.getvalue(), "")
        lines = err.getvalue().strip().splitlines()
        self.assertEqual(
            lines,
            [
                "[test] WARN: 注意が必要です",
                "[test] ERROR: 失敗しました",
            ],
        )

    def test_dry_run_tag_is_included(self) -> None:
        out = io.StringIO()
        logger = Logger(prefix="setup", dry_run=True, stdout=out)
        logger.info("作成予定")
        self.assertEqual(out.getvalue().strip(), "[setup] [DRY-RUN] INFO: 作成予定")


if __name__ == "__main__":
    unittest.main()
