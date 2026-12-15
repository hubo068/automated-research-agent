"""Check the serialized HTTP requests without contacting GitHub or reading developer credentials."""

from concurrent.futures import ThreadPoolExecutor
from contextlib import ExitStack
from io import BytesIO
import json
import os
from pathlib import Path
import tempfile
import threading
import time
import unittest
from unittest.mock import patch
from urllib.parse import urlsplit

import baseline_materials
import dataset_transfer as transfer
from github_client import GitHubClient, GitHubError
from github_datasets import discover_datasets
import reproduction_evidence
from resource_discovery import discover_catalog
import server
from windows_credentials import CredentialStore


TOKEN = "github_pat_fixture_only_not_a_real_token"
SHA = "1" * 40
TREE = "2" * 40
REPO = "/repos/team/dataset"
ROOT = "https://github.com/team/dataset"
SEARCH = "/search/repositories?q=sample"
TITLE = "Reliable Example Data Processing"


class Wire:
    """Let http.client serialize the headers, replacing only its socket."""

    def __init__(self, host, respond):
        self.host, self.respond, self.request = host, respond, b""

    def sendall(self, data):
        self.request += data

    def settimeout(self, timeout):
        pass

    def close(self):
        pass

    def makefile(self, *_args, **_kwargs):
        lines = self.request.decode("ascii").split("\r\n")
        method, path, _ = lines[0].split()
        headers = {k.lower(): v.strip() for k, v in (line.split(":", 1) for line in lines[1:] if line)}
        status, body, extra = self.respond(self.host, method, path, headers)
        if not isinstance(body, bytes):
            body = json.dumps(body).encode()
        fields = {"Content-Type": "application/json", "Content-Length": len(body), "Connection": "close", **extra}
        reply = f"HTTP/1.1 {status} Test\r\n" + "".join(f"{k}: {v}\r\n" for k, v in fields.items())
        return BytesIO((reply + "\r\n").encode("ascii") + body)


def fixture(host, path):
    path = path.split("?")[0]
    if host == "raw.githubusercontent.com":
        return b"Example data source"
    if host == "papers.example.org":
        return f'<meta name="citation_title" content="{TITLE}">'.encode()
    if path == "/rate_limit":
        return {"resources": {k: {"limit": n, "remaining": n - 1, "reset": int(time.time()) + 300}
                              for k, n in (("core", 5000), ("search", 30))}}
    if path == "/user":
        return {"login": "test-researcher", "email": "private@example.org"}
    if path == "/search/repositories":
        return {"items": [{"full_name": "team/dataset", "private": False, "html_url": ROOT,
                           "default_branch": "main", "description": TITLE}]}
    if path == REPO:
        return {"private": False, "default_branch": "main"}
    if path.endswith("/releases"):
        return []
    if path.endswith("/readme"):
        return {}
    if "/git/trees/" in path:
        return {"tree": [{"path": "images/display.png", "mode": "100644", "type": "blob",
                          "size": 5000, "sha": "3" * 40}]}
    if "/commits" in path:
        commit = {"sha": SHA, "commit": {"tree": {"sha": TREE}}}
        return [commit] if path.endswith("/commits") else commit
    raise AssertionError((host, path))


class GitHubRequests(unittest.TestCase):
    def setUp(self):
        self.stack = ExitStack()
        self.addCleanup(self.stack.close)
        self.stop = threading.Event()
        self.deadline = time.monotonic() + 40
        self.client = GitHubClient(TOKEN)
        self.calls = []
        self.replies = []

        def respond(host, method, target, headers):
            self.calls.append((host, target, headers))
            self.assertEqual(method, "GET")
            self.assertNotIn(TOKEN, target)
            return self.replies.pop(0) if self.replies else (200, fixture(host, target), {})

        def connect(conn):
            conn.sock = Wire(conn.host, respond)

        self.stack.enter_context(patch.object(transfer, "_public_addresses", return_value=["192.0.2.1"]))
        self.stack.enter_context(patch.object(transfer, "_workbench_proxy", return_value=None))
        self.stack.enter_context(patch.object(transfer._PinnedDatasetConnection, "connect", connect))

    def get(self, path, **kw):
        return self.client.get(path, stop=self.stop, deadline=self.deadline, **kw)

    def assert_api(self, expected, token=TOKEN):
        self.assertCountEqual([path.split("?")[0] for host, path, _ in self.calls if host == "api.github.com"], expected)
        for host, path, headers in self.calls:
            if host == "api.github.com":
                self.assertEqual(headers.get("authorization"), "Bearer " + token if token else None, path)
                self.assertEqual(headers["accept"], "application/vnd.github+json")
                self.assertIn("x-github-api-version", headers)
            else:
                self.assertNotIn("authorization", headers)
        self.calls.clear()

    def test_dataset_lookup_all_five_endpoints_and_repeated_lookup(self):
        direction = {"datasetQueries": ["example dataset"]}
        lookup = discover_datasets(direction, [], stop=self.stop, github=self.client)
        self.assertTrue(lookup["candidates"][0]["files"])
        self.assert_api(["/search/repositories", REPO + "/releases", REPO + "/commits",
                         REPO + "/git/trees/" + TREE, REPO + "/readme"])
        self.assertEqual(lookup, discover_datasets(direction, [], stop=self.stop, github=self.client))
        self.assertEqual(self.calls, [])
        self.assertEqual(self.client.snapshot()["cacheHits"], 5)

    def test_baseline_search_and_verification_then_catalog_reuses_cache(self):
        record = baseline_materials.collect_baseline_materials(
            {"url": "https://papers.example.org/sample", "title": TITLE}, {}, stop=self.stop,
            deadline=self.deadline, github=self.client)
        self.assertFalse(record["repositories"])
        self.assert_api(["/search/repositories"])
        self.replies.append((200, f'<meta name="citation_title" content="{TITLE}"><a href="{ROOT}">Code</a>'.encode(), {}))
        baseline_materials.collect_baseline_materials(
            {"url": "https://papers.example.org/example", "title": TITLE}, {}, stop=self.stop,
            deadline=self.deadline, github=self.client)
        self.assert_api([REPO, REPO + "/commits/main", REPO + "/git/trees/" + TREE])
        entries, _, warnings = discover_catalog([{"name": "selected", "source": ROOT}], [], self.stop,
                                                 deadline=self.deadline, github=self.client)
        self.assertEqual(warnings, [])
        self.assertEqual(entries[0]["pin"], SHA)
        self.assertEqual(self.calls, [])

    def test_catalog_with_pinned_input_verifies_public_and_sends_bearer(self):
        source = f"https://raw.githubusercontent.com/team/dataset/{SHA}/train.csv"
        discover_catalog([{"name": "data", "source": source}], [], self.stop, deadline=self.deadline, github=self.client)
        self.assert_api([REPO, REPO + "/commits/" + SHA, REPO + "/git/trees/" + TREE])
        self.replies.append((200, {"private": True, "default_branch": "main"}, {}))
        entries, _, warnings = discover_catalog([{"name": "selected", "source": ROOT}], [], self.stop, deadline=self.deadline,
                                                 github=GitHubClient(TOKEN))
        self.assertFalse(entries)
        self.assertIn("仅支持核验公开", warnings[0])
        self.assert_api([REPO])

    def test_raw_public_links_and_redirects_never_inherit_pat(self):
        state = {"mode": "github", "repository": ROOT, "revision": SHA}
        sources, warnings = reproduction_evidence.collect_materials([], None, state, [], self.stop, self.deadline)
        self.assertTrue(sources)
        self.assertFalse(warnings)
        self.replies += [(302, {}, {"Location": "https://cdn.example.org/asset"}), (200, b"contents", {})]
        transfer.read_public_resource(ROOT + "/releases/download/v1/data", stop=self.stop, deadline=self.deadline)
        self.assertEqual(len(self.calls), 3)
        self.assert_api([])
        self.replies.append((302, {}, {"Location": "https://outside.example.org/file"}))
        with self.assertRaisesRegex(GitHubError, "跳转"):
            self.get(REPO)
        self.assertEqual(len(self.calls), 1)
        self.assert_api([REPO])
        for path in ("//outside.example.org", "https://api.github.com/user", "/repos/owner/../user",
                     "/user?other=1", "/repos/team/dataset/contents/private", "/repos/a/b#x"):
            with self.assertRaises((GitHubError, ValueError)):
                self.get(path)
        for addr in ("https://api.github.com.evil.example/a", "https://api.github.com:8443/a",
                     "https://github.com/a", "http://api.github.com/a"):
            with self.assertRaises(transfer.DatasetTransferError):
                transfer._request_relay(urlsplit(addr), self.stop, self.deadline, github_headers={"Authorization": TOKEN})
        self.assertFalse(self.calls)

    def test_cache_coalesces_threads_enforces_size_expiry_and_isolation(self):
        with ThreadPoolExecutor(max_workers=5) as pool:
            results = list(pool.map(self.get, [REPO] * 5))
        results[0]["private"] = True
        self.assertFalse(results[1]["private"])
        self.assert_api([REPO])
        with self.assertRaises(GitHubError):
            self.get(REPO, max_bytes=2)
        with patch("github_client.time.monotonic", return_value=time.monotonic() + 301):
            self.deadline += 400
            self.get(REPO)
        self.assert_api([REPO])
        self.client.retire()
        with self.assertRaisesRegex(GitHubError, "更换"):
            self.get(REPO)
        self.client = GitHubClient()
        self.get(REPO)
        self.assert_api([REPO], token="")

    def test_quota_check_tracks_headers_and_does_not_cache_user(self):
        self.replies = [(200, fixture("", "/rate_limit"), {}),
                        (200, fixture("", "/user"), {"X-RateLimit-Limit": "5000", "X-RateLimit-Remaining": "4960",
                                                      "X-RateLimit-Reset": str(int(time.time()) + 180)})]
        snapshot = self.client.check()
        self.assertEqual(snapshot["login"], "test-researcher")
        self.assertEqual(snapshot["quota"]["core"]["remaining"], 4960)
        self.assertEqual(snapshot["quota"]["search"]["remaining"], 29)
        self.assertNotIn("private@example", json.dumps(snapshot))
        self.assertNotIn(TOKEN, json.dumps(snapshot))
        self.client.check()
        self.assert_api(["/rate_limit", "/user"] * 2)
        anon = GitHubClient().check()
        self.assertFalse(anon["configured"])
        self.assert_api(["/rate_limit"], token="")

    def test_primary_limit_separate_buckets_block_until_reset_and_allow_cache(self):
        self.get(REPO)
        now = int(time.time())
        self.replies = [(403, {"message": TOKEN}, {"X-RateLimit-Remaining": "0", "X-RateLimit-Reset": str(now + 20)})]
        for _ in range(2):
            with self.assertRaisesRegex(GitHubError, "普通 API 额度已用完") as err:
                self.get(REPO + "/commits/main")
            self.assertNotIn(TOKEN, str(err.exception))
        self.get(REPO)
        self.get(SEARCH)
        self.assert_api([REPO, REPO + "/commits/main", "/search/repositories"])
        with patch("github_client.time.time", return_value=now + 21):
            self.get(REPO + "/commits/main")
        self.assert_api([REPO + "/commits/main"])

    def test_headers_win_over_rate_limit_body_and_primary_does_not_stop_search(self):
        reset = int(time.time()) + 80
        self.replies = [(200, fixture("", "/rate_limit"), {"X-RateLimit-Remaining": "0",
                         "X-RateLimit-Limit": "5000", "X-RateLimit-Reset": str(reset),
                         "X-RateLimit-Resource": "core"})]
        status = self.client.check()
        self.assertEqual(status["quota"]["core"]["remaining"], 0)
        self.assertIn("普通 API", status["warnings"][0])
        self.assertFalse(status["login"])
        self.get(SEARCH)
        self.assert_api(["/rate_limit", "/search/repositories"])
        with patch("github_client.time.time", return_value=reset + 1):
            self.assertFalse(self.client.snapshot()["warnings"])
            self.assertFalse(self.client.snapshot()["error"])

    def test_rate_limit_on_optional_readme_keeps_data_and_includes_warning(self):
        self.replies = [(200, fixture("", path), {}) for path in
                        (SEARCH, REPO + "/releases", REPO + "/commits", REPO + "/git/trees/" + TREE)]
        self.replies.append((403, {}, {"X-RateLimit-Remaining": "0"}))
        result = discover_datasets({"datasetQueries": ["example dataset"]}, [], github=self.client)
        self.assertTrue(result["candidates"][0]["files"])
        self.assertIn("额度已用完", result["warning"])
        self.assertEqual(len(self.calls), 5)

    def test_bad_payload_is_not_reused_and_generic_api_urls_stay_public(self):
        self.replies = [(200, b"not json", {}), (200, {"login": TOKEN}, {})]
        for _ in range(2):
            with self.assertRaises(GitHubError) as caught:
                self.get(REPO)
            self.assertNotIn(TOKEN, str(caught.exception))
        self.get(REPO)
        self.assert_api([REPO] * 3)
        transfer.read_public_resource("https://api.github.com" + REPO, stop=self.stop, deadline=self.deadline)
        self.assertNotIn("authorization", self.calls[0][2])

    def test_last_search_request_pauses_only_search_and_reports_next_attempt(self):
        self.replies = [(200, fixture("", SEARCH), {"X-RateLimit-Remaining": "0", "X-RateLimit-Limit": "30",
                                                   "X-RateLimit-Reset": str(int(time.time()) + 10)})]
        self.get(SEARCH)
        result = discover_datasets({"datasetQueries": ["airPLS dataset"]}, [], github=self.client)
        self.assertIn("仓库搜索", result["message"])
        self.assertIn("后重试", result["warning"])
        self.get(REPO)
        self.assert_api(["/search/repositories", REPO])

    def test_secondary_limits_stop_requests_without_leaking_error_body(self):
        for status, headers in [(429, {"Retry-After": "15"}), (403, {"X-RateLimit-Remaining": "300"})]:
            self.client = GitHubClient(TOKEN)
            self.replies = [(status, {"message": "secondary rate limit " + TOKEN}, headers)]
            for path in (SEARCH, REPO):
                with self.assertRaisesRegex(GitHubError, "频率限制") as err:
                    self.get(path)
                self.assertNotIn(TOKEN, str(err.exception))
            self.assert_api(["/search/repositories"])

    def test_bad_token_never_falls_back_to_anonymous_and_can_be_retested(self):
        self.replies = [(403, {}, {"X-RateLimit-Remaining": "20"}), (401, {"message": TOKEN}, {})]
        with self.assertRaisesRegex(GitHubError, "权限"):
            self.get(REPO)
        for _ in range(2):
            with self.assertRaisesRegex(GitHubError, "认证失败"):
                self.get(REPO)
        self.assert_api([REPO, REPO])
        self.assertTrue(self.client.check()["login"])
        self.assert_api(["/rate_limit", "/user"])

    def test_settings_and_real_workspace_lookup(self):
        folder = self.stack.enter_context(tempfile.TemporaryDirectory(dir=Path.cwd()))
        workspace = server.Workspace(Path(folder), seed_demo=False)
        self.stack.callback(workspace.close)
        self.assertTrue(workspace.check_github({"githubToken": TOKEN})["login"])
        self.assertFalse(workspace.github.configured)
        self.assert_api(["/rate_limit", "/user"])
        for body in [{"githubToken": "Bearer " + TOKEN}, {"githubToken": "bad\ntoken"},
                     {"githubToken": TOKEN, "clearGithubToken": True}]:
            with self.assertRaises(server.InputError):
                workspace.update_settings(body)
        workspace.update_settings({"githubToken": TOKEN})
        previous = workspace.github
        workspace.update_settings({"githubToken": "", "remoteUser": "alice"})
        self.assertIs(workspace.github, previous)
        self.assertTrue(workspace.state()["settings"]["hasGithubToken"])
        self.assertNotIn(TOKEN, json.dumps(workspace.state()))
        self.assertNotIn("githubToken", workspace._task_settings())
        self.assertNotIn(TOKEN, workspace._nonsecret_text("redact me " + TOKEN))
        task = server.new_task({"title": "Example", "goal": "Test github integration", "mode": "ssh", "guided": True})
        direction = {"title": "Public data", "id": "d1", "datasetQueries": ["example dataset"]}
        task.update(status="direction", guided={"stage": "choose", "directions": [direction]})
        workspace.tasks[task["id"]] = task
        workspace.search_direction_datasets(task["id"], {"directionId": "d1"})
        # The worker removes the job and records its final message in the same
        # critical section. Wait for both changes before reading the task.
        while True:
            with workspace.lock:
                if not workspace.dataset_jobs:
                    break
            self.assertLess(time.monotonic(), self.deadline, "dataset lookup did not finish")
            time.sleep(.01)
        self.assertEqual(task["guided"]["datasetDiscovery"]["d1"]["status"], "ready")
        self.assertEqual(len(self.calls), 5)
        self.assertTrue(all(h.get("authorization") == "Bearer " + TOKEN for _, _, h in self.calls))
        self.calls.clear()
        self.assertNotIn(TOKEN, workspace.path.read_text(encoding="utf-8"))
        self.assertIn("令牌访问", task["logs"][-1]["message"])
        self.replies = [(403, {}, {"X-RateLimit-Remaining": "0"})]
        workspace._lookup_direction_datasets((task["id"], "d1"), {"datasetQueries": ["another query"]}, [], self.stop)
        previous = task["guided"]["datasetDiscovery"]["d1"]
        self.assertEqual(previous["status"], "error")
        self.assertIn("额度已用完", previous["message"])
        self.assertTrue(previous["candidates"])
        self.assert_api(["/search/repositories"])
        workspace.update_settings({"githubToken": TOKEN + "_new"})
        self.assertEqual(workspace.github.snapshot()["cacheHits"], 0)
        workspace.check_github({})
        self.assert_api(["/rate_limit", "/user"], TOKEN + "_new")
        workspace.update_settings({"clearGithubToken": True})
        workspace.check_github({})
        self.assert_api(["/rate_limit"], token="")

    @unittest.skipUnless(os.name == "nt", "requires Windows DPAPI")
    def test_dpapi_upgrade_restart_clear_and_rollback(self):
        folder = Path(self.stack.enter_context(tempfile.TemporaryDirectory(dir=Path.cwd())))
        store = CredentialStore(folder / "credentials.dpapi")
        old = {"apiKey": "old-key", "remotePassword": "old-password"}
        store.save(old)
        workspace = server.Workspace(folder, seed_demo=False, remember_secrets=True)
        workspace.update_settings({"githubToken": TOKEN})
        self.assertNotIn(TOKEN.encode(), store.path.read_bytes())
        workspace.close()
        restored = server.Workspace(folder, seed_demo=False, remember_secrets=True)
        self.stack.callback(restored.close)
        restored.check_github({})
        self.assert_api(["/rate_limit", "/user"])
        with patch.object(restored, "_save", side_effect=OSError):
            with self.assertRaises(OSError):
                restored.update_settings({"clearGithubToken": True})
        self.assertTrue(restored.github.configured)
        self.assertEqual(store.load(), {**old, "githubToken": TOKEN})
        restored.update_settings({"clearGithubToken": True})
        self.assertEqual(store.load(), old)
        self.assertFalse(restored.github.configured)
