"""Connection checks distinguish transport failures from model-list failures."""

from http.client import IncompleteRead
import socket
import ssl
import unittest
from unittest.mock import patch
from urllib.error import HTTPError, URLError

from connections import check_ai


SETTINGS = {"aiBaseUrl": "https://example.invalid/v1", "aiModel": "model", "apiKey": "test-key"}


class ModelConnectionTests(unittest.TestCase):
    @patch("connections.build_opener")
    def test_transport_failures_report_the_stage_without_echoing_raw_errors(self, opener):
        cases = (
            (URLError(socket.gaierror(socket.EAI_AGAIN, "private lookup detail")), "解析"),
            (URLError(ssl.SSLCertVerificationError("private certificate detail")), "加密连接"),
            (URLError(TimeoutError("private timeout detail")), "超时"),
            (URLError(OSError("Tunnel connection failed: 407 private proxy detail")), "代理需要认证（HTTP 407）"),
            (IncompleteRead(b"private response detail"), "响应不完整"),
        )
        for failure, expected in cases:
            with self.subTest(failure=type(failure).__name__, expected=expected):
                opener.return_value.open.side_effect = failure
                status, message = check_ai(SETTINGS)
                self.assertEqual(status, "failed")
                self.assertIn(expected, message)
                self.assertNotIn("private", message)

    @patch("connections.build_opener")
    def test_model_list_errors_are_distinct_from_transport_errors(self, opener):
        open_request = opener.return_value.open
        for code, expected_status in ((401, "failed"), (403, "attention"), (407, "failed")):
            with self.subTest(code=code):
                open_request.side_effect = HTTPError(SETTINGS["aiBaseUrl"], code, "private upstream detail", {}, None)
                status, message = check_ai(SETTINGS)
                self.assertEqual(status, expected_status)
                self.assertIn(f"HTTP {code}", message)
                self.assertNotIn("private", message)

        open_request.side_effect = None
        response = open_request.return_value.__enter__.return_value
        response.read.return_value = b"<html>private proxy page</html>"
        status, message = check_ai(SETTINGS)
        self.assertEqual(status, "attention")
        self.assertIn("模型列表无法解析", message)
        self.assertNotIn("private", message)

        response.read.return_value = b'{"data":[{"id":"model"}]}'
        self.assertEqual(check_ai(SETTINGS)[0], "connected")
