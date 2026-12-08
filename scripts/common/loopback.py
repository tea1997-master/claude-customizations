"""ループバック通信（127.0.0.1）の事前接続検証モジュール。"""

from __future__ import annotations

import socket
import unittest
from unittest.mock import MagicMock, patch


def check_loopback_available(timeout: float = 1.0) -> str | None:
    """127.0.0.1 への接続可否を確認し、不可時は原因メッセージを返す。"""
    # サンドボックス有効時の Windows で socketpair() が無期限ハングする前に接続拒否を検出する
    server: socket.socket | None = None
    client: socket.socket | None = None
    accepted: socket.socket | None = None
    try:
        server = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        server.settimeout(timeout)
        server.bind(("127.0.0.1", 0))
        server.listen(1)
        port = server.getsockname()[1]

        client = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        client.settimeout(timeout)
        client.connect(("127.0.0.1", port))
        accepted, _ = server.accept()
        return None
    except OSError as exc:
        return (
            "127.0.0.1 ループバック接続が OS/サンドボックスにより拒否されました "
            f"({exc})。Windows 環境では asyncio（Playwright・FastAPI TestClient 等）を"
            "使う処理が無期限ハングするため、サンドボックス外"
            "（`dangerouslyDisableSandbox` 指定・許可ルール運用）で実行してください。"
        )
    finally:
        for sock in (accepted, client, server):
            if sock is not None:
                sock.close()


class TestLoopbackCheck(unittest.TestCase):
    """check_loopback_available の単体テスト。"""

    def test_returns_none_when_loopback_succeeds(self) -> None:
        server_sock = MagicMock()
        server_sock.getsockname.return_value = ("127.0.0.1", 54321)
        accepted_sock = MagicMock()
        server_sock.accept.return_value = (accepted_sock, ("127.0.0.1", 54322))
        client_sock = MagicMock()

        with patch("socket.socket", side_effect=[server_sock, client_sock]):
            self.assertIsNone(check_loopback_available(timeout=0.5))

        client_sock.connect.assert_called_once_with(("127.0.0.1", 54321))
        accepted_sock.close.assert_called_once()
        client_sock.close.assert_called_once()
        server_sock.close.assert_called_once()

    def test_returns_message_and_closes_sockets_on_permission_error(self) -> None:
        server_sock = MagicMock()
        server_sock.getsockname.return_value = ("127.0.0.1", 54321)
        client_sock = MagicMock()
        client_sock.connect.side_effect = PermissionError("WinError 10013")

        with patch("socket.socket", side_effect=[server_sock, client_sock]):
            err = check_loopback_available(timeout=0.5)

        self.assertIsNotNone(err)
        assert err is not None
        self.assertIn("WinError 10013", err)
        self.assertIn("サンドボックス外", err)
        client_sock.close.assert_called_once()
        server_sock.close.assert_called_once()


if __name__ == "__main__":
    unittest.main()
