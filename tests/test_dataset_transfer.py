from contextlib import contextmanager
import hashlib
from io import BytesIO
import ipaddress
from threading import Event
from time import monotonic
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

import dataset_transfer as transfer


SOURCE = "https://data.example.org/dataset.zip"
PUBLIC_IP = "8.8.8.8"


def dns_record(address):
    return [(None, None, None, None, (address, 443))]


def response(status, *, location=None, body=b"", size=None):
    stream = BytesIO(body)
    stream.status = status
    stream.headers = {"Location": location} if location else {}
    if size is not None:
        stream.headers["Content-Length"] = str(size)
    stream.getheader = stream.headers.get
    return stream


class MemorySftp:
    def __init__(self):
        self.files = {}
        self.rename_log = []

    def get_channel(self):
        return self

    def settimeout(self, timeout):
        pass

    @contextmanager
    def open(self, path, flags):
        if flags != "wbx" or path in self.files:
            raise FileExistsError(path)
        data = self.files[path] = bytearray()
        yield SimpleNamespace(write=data.extend, set_pipelined=lambda _: None)

    def stat(self, path):
        return SimpleNamespace(st_size=len(self.files[path]))

    def rename(self, source, destination):
        assert destination not in self.files
        self.rename_log.append((source, destination))
        self.files[destination] = self.files.pop(source)

    def remove(self, path):
        del self.files[path]


class DatasetTransferTest(unittest.TestCase):
    def test_generic_public_url_and_initial_url_restrictions(self):
        self.assertTrue(transfer.can_relay_dataset(SOURCE))
        self.assertTrue(transfer.can_relay_dataset("https://zenodo.org/records/123/files/annotations.json"))
        for url in ("http://data.example.org/dataset.zip", SOURCE + "?signature=secret",
                    "https://user:secret@data.example.org/dataset.zip",
                    "https://127.0.0.1/dataset.zip", "https://[::ffff:127.0.0.1]/dataset.zip"):
            with self.subTest(url=url):
                self.assertFalse(transfer.can_relay_dataset(url))

    def test_signed_redirect_uses_each_host_name_and_pins_each_network_address(self):
        signature = "signature=transient"
        first = Mock()
        second = Mock()
        first.getresponse.return_value = response(
            302, location="https://storage.example.net/file?" + signature)
        second.getresponse.return_value = response(200, body=b"dataset")
        output = BytesIO()
        events = []
        with (patch.object(transfer.socket, "getaddrinfo",
                           side_effect=[dns_record(PUBLIC_IP), dns_record("1.1.1.1")]),
              patch.object(transfer, "getproxies", return_value={}),
              patch.object(transfer, "_PinnedDatasetConnection", side_effect=[first, second]) as connect):
            item = {"name": "dataset.zip", "source": SOURCE}
            size = transfer._download_relay(item, output, events.append, Event(), monotonic() + 10)
        self.assertEqual(size, len(b"dataset"))
        self.assertEqual(output.read(), b"dataset")
        self.assertNotIn(signature, repr(events))

        endpoints = [call.args[:3] for call in connect.call_args_list]
        self.assertEqual(endpoints, [
            ("data.example.org", 443, ipaddress.ip_address(PUBLIC_IP)),
            ("storage.example.net", 443, ipaddress.ip_address("1.1.1.1")),
        ])
        self.assertEqual(second.request.call_args.args, ("GET", "/file?" + signature))
        self.assertEqual(second.request.call_args.kwargs["headers"]["Host"], "storage.example.net")
        first.close.assert_called_once()
        second.close.assert_called_once()

    def test_rejects_redirect_when_dns_includes_a_private_address(self):
        first = Mock()
        first.getresponse.return_value = response(
            302, location="https://storage.example.net/file?signature=transient")
        with (patch.object(transfer.socket, "getaddrinfo", side_effect=[
                    dns_record(PUBLIC_IP), dns_record(PUBLIC_IP) + dns_record("10.0.0.10")]),
              patch.object(transfer, "getproxies", return_value={}),
              patch.object(transfer, "_PinnedDatasetConnection", return_value=first) as connect):
            with self.assertRaises(transfer.DatasetTransferError) as caught:
                with transfer._open_relay(SOURCE, Event(), monotonic() + 10):
                    self.fail("A private redirect was accepted")
        connect.assert_called_once()
        self.assertNotIn("transient", str(caught.exception))

    def test_configured_proxy_tunnels_to_public_ip_with_origin_tls(self):
        url = transfer.validate_public_dataset_url(SOURCE)
        with (patch.object(transfer, "getproxies", return_value={"https": "http://u:p@proxy.example.org:8080"}),
              patch.object(transfer, "proxy_bypass", side_effect=[False, True])):
            proxy = transfer._workbench_proxy(url)
            self.assertIsNone(transfer._workbench_proxy(url))
        connection = transfer._PinnedDatasetConnection(url.hostname, 443, ipaddress.ip_address(PUBLIC_IP), 5, proxy)
        raw = Mock()
        with (patch.object(transfer.socket, "create_connection", return_value=raw) as create_socket,
              patch.object(connection, "_tunnel") as tunnel,
              patch.object(connection, "_context") as context):
            connection.connect()
        create_socket.assert_called_once_with(("proxy.example.org", 8080), timeout=5)
        tunnel.assert_called_once()
        context.wrap_socket.assert_called_once_with(raw, server_hostname="data.example.org")
        self.assertEqual(connection._tunnel_host, PUBLIC_IP)
        self.assertEqual(connection._tunnel_headers["Proxy-Authorization"], "Basic dTpw")

    def test_metadata_allows_query_only_explicitly(self):
        url = "https://api.example.org/tree?recursive=1"
        connection = Mock()
        contents = b'{"files":[]}'
        with patch.object(transfer, "_request_relay", return_value=(connection, response(200, body=contents))) as send:
            with self.assertRaises(transfer.DatasetTransferError):
                transfer.read_public_resource(url, stop=Event(), deadline=monotonic() + 10)
            send.assert_not_called()
            result = transfer.read_public_resource(url, stop=Event(), deadline=monotonic() + 10, allow_query=True)
        self.assertEqual(result, contents)
        self.assertEqual(send.call_args.args[0].geturl(), url)
        connection.close.assert_called_once()

    def test_metadata_limits_advertised_and_unadvertised_bytes(self):
        for size in (None, 6):
            with self.subTest(size=size):
                reply = response(200, body=b"abcdef", size=size)
                with patch.object(transfer, "_request_relay", return_value=(Mock(), reply)):
                    with self.assertRaises(transfer.DatasetTransferError):
                        transfer.read_public_resource(SOURCE, stop=Event(), deadline=monotonic() + 10, max_bytes=5)

    def test_resolved_streams_chunks_and_validates_git_and_sha256_before_publish(self):
        payload = b"a" * 1024 + b"b" * 1024 + b"c" * 1024
        target = "/staging/dataset.zip"
        partial = "/staging/.dataset.zip.partial"
        sftp = MemorySftp()
        reply = response(200, size=len(payload))

        def chunks(_):
            self.assertNotIn(target, sftp.files)
            offset = len(sftp.files[partial])
            return payload[offset:offset + 1024]

        reply.read1 = chunks
        item = {"name": "dataset.zip", "path": "upstream/original.zip", "source": SOURCE,
                "size": len(payload), "resourceFile": True,
                "sha256": hashlib.sha256(payload).hexdigest(),
                "gitSha": hashlib.sha1(b"blob 3072\0" + payload, usedforsecurity=False).hexdigest()}
        events = []
        with (patch.object(transfer, "_request_relay", return_value=(Mock(), reply)),
              patch.object(transfer, "_PROGRESS_SECONDS", 0),
              patch.object(transfer.tempfile, "TemporaryFile", side_effect=AssertionError("local staging used"))):
            result = transfer.stage_dataset_relay(item, sftp, "/staging", events.append, Event(), monotonic() + 10)
        self.assertEqual(result, target)
        self.assertEqual(sftp.files, {target: payload})
        self.assertEqual(sftp.rename_log, [(partial, target)])
        messages = [event["message"] for event in events]
        self.assertIn("/staging", messages[0])
        self.assertTrue(any("upstream/original.zip" in message and "3,072 / 3,072" in message for message in messages))

    def test_resource_stream_rejects_bad_hashes_or_json_and_cleans_part(self):
        for fields, body in (({"sha256": "0" * 64}, b"resource"),
                             ({"gitSha": "0" * 40, "size": 8}, b"resource"),
                             ({"name": "data.json"}, b"{bad json"),
                             ({}, b""), ({"size": 3}, b"excess")):
            with self.subTest(fields=fields, body=body):
                sftp = MemorySftp()
                item = {"name": "dataset.zip", "source": SOURCE, "resourceFile": True, **fields}
                with patch.object(transfer, "_request_relay", return_value=(Mock(), response(200, body=body))):
                    with self.assertRaises(transfer.DatasetTransferError):
                        transfer.stage_dataset_relay(item, sftp, "/staging", lambda _: None, Event(), monotonic() + 10)
                self.assertEqual(sftp.files, {})
                self.assertEqual(sftp.rename_log, [])

    def test_resource_stream_retries_from_clean_part_and_accepts_unknown_size(self):
        payload = b"download"
        stale = response(200, size=len(payload), body=b"down")
        fresh = response(200, body=payload)
        sftp = MemorySftp()
        item = {"name": "dataset.zip", "source": SOURCE, "resourceFile": True,
                "sha256": hashlib.sha256(payload).hexdigest()}
        events = []
        stop = Event()
        with (patch.object(transfer, "_request_relay", side_effect=[(Mock(), stale), (Mock(), fresh)]) as send,
              patch.object(stop, "wait", return_value=False) as wait):
            result = transfer.stage_dataset_relay(item, sftp, "/staging", events.append, stop, monotonic() + 10)
        self.assertEqual(send.call_count, 2)
        wait.assert_called_once_with(transfer._RETRY_DELAY_SECONDS)
        self.assertTrue(any(event["level"] == "warning" for event in events))
        self.assertEqual(sftp.files, {result: payload})

    def test_retry_after_on_signed_redirect_reports_host_and_original_resource_name(self):
        signed_url = "https://storage.example.net/signed-file?signature=transient"
        limited = response(429)
        limited.headers["Retry-After"] = "7"
        replies = [
            (Mock(), response(302, location=signed_url)),
            (Mock(), limited),
            (Mock(), response(302, location=signed_url)),
            (Mock(), response(200, body=b"archive segment")),
        ]
        item = {"name": "resource.partad", "path": "src_videos.tar.partad", "source": SOURCE, "resourceFile": True}
        sftp = MemorySftp()
        events = []
        stop = Event()
        with (patch.object(transfer, "_request_relay", side_effect=replies) as send,
              patch.object(stop, "wait", return_value=False) as wait):
            result = transfer.stage_dataset_relay(item, sftp, "/staging", events.append, stop, monotonic() + 30)
        self.assertEqual(sftp.files, {result: b"archive segment"})
        wait.assert_called_once_with(7)
        self.assertEqual(send.call_count, 4)
        warning, = [event["message"] for event in events if event["level"] == "warning"]
        self.assertIn("src_videos.tar.partad", warning)
        self.assertIn("storage.example.net", warning)
        self.assertIn("HTTP 429", warning)
        self.assertNotIn("/signed-file", repr(events))
        self.assertNotIn("signature=transient", repr(events))

    def test_no_retry_when_retry_after_exceeds_deadline_or_automatic_wait_limit(self):
        for provider_delay, budget in ((15, 10), (120, 200)):
            with self.subTest(provider_delay=provider_delay, budget=budget):
                limited = response(429)
                limited.headers["Retry-After"] = str(provider_delay)
                item = {"name": "resource.partad", "path": "src_videos.tar.partad",
                        "source": SOURCE, "resourceFile": True}
                sftp = MemorySftp()
                events = []
                stop = Event()
                with (patch.object(transfer, "_request_relay", return_value=(Mock(), limited)) as send,
                      patch.object(stop, "wait", return_value=False) as wait):
                    with self.assertRaisesRegex(transfer.DatasetTransferError, "HTTP 429") as caught:
                        transfer.stage_dataset_relay(item, sftp, "/staging", events.append, stop, monotonic() + budget)
                send.assert_called_once()
                wait.assert_not_called()
                self.assertEqual(caught.exception.retry_after_seconds, provider_delay)
                self.assertTrue(any(str(provider_delay) in event["message"] and item["path"] in event["message"]
                                    for event in events if event["level"] == "warning"))
                self.assertEqual(sftp.files, {})

    def test_github_api_quota_is_distinguished_from_generic_forbidden(self):
        for remaining in ("0", "1"):
            with self.subTest(remaining=remaining):
                forbidden = response(403, body=b"upstream private diagnostic")
                forbidden.headers["X-RateLimit-Remaining"] = remaining
                url = "https://api.github.com/repos/owner/repo/commits/main"
                with patch.object(transfer, "_request_relay", return_value=(Mock(), forbidden)):
                    with self.assertRaisesRegex(transfer.DatasetTransferError, "api.github.com.*HTTP 403") as caught:
                        transfer.read_public_resource(url, stop=Event(), deadline=monotonic() + 10)
                self.assertEqual(caught.exception.retryable, remaining == "0")
                self.assertEqual("GitHub 公开 API 的请求额度已用完" in str(caught.exception), remaining == "0")
                self.assertNotIn("upstream private diagnostic", str(caught.exception))


if __name__ == "__main__":
    unittest.main()
