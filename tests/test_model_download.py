import hashlib
import io
import json
import os
import sys
from contextlib import nullcontext
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import tempfile
import threading
import time
from types import SimpleNamespace
import unittest
from unittest.mock import patch

import guided_runner
from model_assets import bind_arguments, bind_models, model_files, model_requirements, public_model
from model_hub import ModelFailure
from model_transfer import _stream, mirror_url, partial, retry, stage_model_file
from resource_cache import stage_resolved_resources
from test_resource_cache import ResourceSFTP

PIN = "d" * 40
QWEN = "Qwen/Qwen3-VL-8B-Instruct"
ALIAS = "qwen3_vl_8b_instruct"


class ModelResolution(unittest.TestCase):
    def test_binding_preserves_the_contract_and_original_files(self):
        files = [{"path": "run.py", "content": f"AutoProcessor.from_pretrained('{ALIAS}')"},
                 {"path": "cfg.json", "content": json.dumps({"model_id": QWEN})},
                 {"path": "config.yml", "content": f"model_path: {ALIAS}\n"}]
        tokens = ["--model-id", ALIAS, "--tokenizer-name=" + QWEN, "--output", ALIAS]
        guided = {"executionPlan": {"arguments": {"run": tokens}}, "design": {"files": files}}
        resources = [{"id": k, "kind": "model", "repoId": v} for k, v in ((ALIAS, ALIAS), ("vl", QWEN))]
        [row] = model_requirements(guided, resources)
        self.assertEqual(row["repoId"], QWEN)
        self.assertEqual(set(row["components"]), {"tokenizer", "processor", "weights", "config"})
        self.assertEqual(row["resourceIds"], [ALIAS, "vl"])
        paths = {k: "/assets/checked" for k in [row["repoId"], *row["aliases"]]}
        self.assertTrue(all("/assets/checked" in f["content"] for f in bind_models(files, paths)))
        self.assertEqual(bind_arguments(tokens, paths), ["--model-id", "/assets/checked",
                         "--tokenizer-name=/assets/checked", "--output", ALIAS])
        self.assertIn(ALIAS, files[0]["content"])
        self.assertEqual(tokens[1], ALIAS)

    def test_alias_can_resolve_alone_or_from_unique_evidence_and_detect_ambiguity(self):
        def lookup(name, **context):
            return model_requirements(context, [{"kind": "model", "id": name}])[0]
        self.assertEqual(lookup(ALIAS)["repoId"], QWEN)
        self.assertEqual(lookup("demo_v1", notes="使用 lab/demo-v1")["repoId"], "lab/demo-v1")
        self.assertTrue(lookup("demo", notes="one/demo 和 two/demo")["issue"])
        self.assertTrue(lookup("missing")["canResolve"])
        self.assertEqual(lookup("missing", modelRepositories={"missing": "lab/net"})["repoId"], "lab/net")
        self.assertFalse(lookup("missing", modelRepositories={"missing": "../danger"})["repoId"].startswith("."))
        self.assertFalse(lookup("demo", notes="使用 lab/not-demo")["aliases"])

    def test_lookups_in_static_settings_and_environment_bindings(self):
        code = """paths = json.loads(os.environ.get("RESEARCH_MODEL_PATHS", "{}"))
name = paths["qwen3_vl_8b_instruct"]
config = {"model": "org/vision"}
fallback = os.getenv("MODEL_ID", "org/vision")
AutoProcessor.from_pretrained(paths.get("qwen3_vl_8b_instruct"))
AutoModel.from_pretrained(config["model"])
AutoModel.from_pretrained(fallback)
"""
        files = [{"path": "experiment.py", "content": code}]
        rows = model_requirements({"design": {"files": files}})
        self.assertEqual({m["repoId"] for m in rows}, {QWEN, "org/vision"})
        [result] = bind_models(files, {ALIAS: "/vision", "org/vision": "/model"})
        self.assertIn("from_pretrained('/vision')", result["content"])
        self.assertEqual(result["content"].count("from_pretrained('/model')"), 2)

    def test_client_manifest_and_pinned_revision(self):
        row = model_requirements({}, [{"kind": "model", "id": ALIAS}])[0]
        names = ["config.json", "tokenizer.json", "preprocessor_config.json", "video_preprocessor_config.json",
                 "model.safetensors.index.json", "model-00001-of-00002.safetensors", "model-00002-of-00002.safetensors"]
        manifest = {"sha": PIN, "files": [{"type": "file", "path": n, "oid": "a"*40, "size": 24}
                                             for n in names + ["remote.py", "pytorch_model.bin"]]}
        with patch("model_hub.available", return_value=True), patch("model_hub.call", return_value=manifest):
            result = public_model(row, threading.Event(), time.monotonic()+5)
            self.assertEqual({f["path"] for f in result["files"]}, set(names))
            with self.assertRaisesRegex(ModelFailure, "分片"):
                model_files(row, result["files"][:-1])
            with self.assertRaises(ModelFailure):
                public_model(dict(row, pinned="b"*40), threading.Event(), time.monotonic()+5)

    def test_backoff_and_source_validation(self):
        waits = []
        stop = SimpleNamespace(wait=lambda n: waits.append(n))
        for i in range(3):
            retry(ModelFailure("HF_NETWORK"), i, lambda _: None, stop, time.monotonic()+30)
        retry(ModelFailure("HF_RATE_LIMITED", retry_after=12), 1, lambda _: None, stop, time.monotonic()+30)
        self.assertEqual(waits, [1, 2, 4, 12])
        for code in ("HF_NOT_FOUND", "HF_AUTH_REQUIRED", "HF_ACCESS_DENIED", "HF_RESTRICTED"):
            with self.assertRaises(ModelFailure):
                retry(ModelFailure(code), 0, lambda _: None, stop, time.monotonic()+30)
        self.assertEqual(mirror_url("https://mirror.example.com/"), "https://mirror.example.com")
        for bad in ("https://127.0.0.1", "http://mirror.example.com", "https://test:a@lab.com", "https://lab.com/other"):
            with self.assertRaises(ValueError):
                mirror_url(bad)


class ModelTransfer(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory(dir=Path.cwd())
        self.addCleanup(temp.cleanup)
        self.remote = ResourceSFTP(Path(temp.name))
        for folder in ("/assets/cache/one", "/assets/cache/two", "/work", "/home/researcher"):
            self.remote.path(folder).mkdir(parents=True)
        self.body = b"abcdefghij"
        self.file = self.entry("model.safetensors", self.body)
        self.stop = threading.Event()
        self.until = time.monotonic() + 20
        self.logs = []
        self.sdk = patch("model_hub.available", return_value=False)
        self.sdk.start()
        self.addCleanup(self.sdk.stop)

    def entry(self, name, data):
        return dict(name="resource.bin", path=name, sha256=hashlib.sha256(data).hexdigest(), size=len(data),
                    source=f"https://huggingface.co/lab/net/resolve/{PIN}/{name}")

    def stage(self, folder="one", **options):
        return stage_model_file(self.file, self.remote, "/assets/cache/" + folder, self.logs.append,
                                self.stop, self.until, repo="lab/net", pin=PIN,
                                verify_large=None, report=lambda *_: None, **options)

    @staticmethod
    def response(body, status=200, content_range=""):
        stream = io.BytesIO(body)
        stream.status = status
        stream.getheader = {"Content-Range": content_range}.get
        return stream

    def test_interrupt_during_stream_next_task_resumes_and_verifies(self):
        def chunks(*args):
            yield self.body[:4]
            raise InterruptedError
        with patch("model_transfer._open_relay", return_value=self.response(self.body)), \
                patch("model_transfer._response_chunks", chunks):
            with self.assertRaises(InterruptedError):
                self.stage()
        path, offset = partial(self.remote, "/assets/cache", self.file)
        self.assertEqual(offset, 4)
        self.assertFalse(self.remote.path("/assets/cache/one/resource.bin").exists())
        with patch("model_transfer._open_relay", return_value=self.response(self.body[4:], 206, "bytes 4-9/10")) as get:
            target = self.stage("two")
        self.assertEqual(get.call_args.kwargs["range_start"], 4)
        self.assertEqual(self.remote.path(target).read_bytes(), self.body)
        self.assertFalse(self.remote.path(path).exists())

    def test_invalid_range_ignored_range_and_corrupt_download(self):
        part = self.remote.path(partial(self.remote, "/assets/cache", self.file)[0])
        part.write_bytes(self.body[:4])
        with patch("model_transfer._open_relay", return_value=self.response(self.body[5:], 206, "bytes 5-9/10")):
            with self.assertRaisesRegex(ModelFailure, "续传范围"):
                self.stage()
        self.assertEqual(part.read_bytes(), self.body[:4])
        with patch("model_transfer._open_relay", return_value=self.response(self.body)):
            self.assertEqual(self.remote.path(self.stage()).read_bytes(), self.body)
        with patch("model_transfer._open_relay", side_effect=lambda *a, **kw: self.response(b"x"*10)):
            with self.assertRaisesRegex(ModelFailure, "官方清单"):
                self.stage("two")
        self.assertFalse(part.exists())
        self.assertFalse(self.remote.path("/assets/cache/two/resource.bin").exists())

    def test_network_fallback_only_uses_sha256_pinned_file(self):
        from dataset_transfer import DatasetTransferError
        with patch("model_transfer.retry"), patch("model_transfer._open_relay",
                side_effect=[DatasetTransferError("network"), DatasetTransferError("network"), self.response(self.body)]) as get:
            self.assertEqual(self.remote.path(self.stage(mirror="https://mirror.example.com")).read_bytes(), self.body)
        self.assertEqual(get.call_args.args[0], f"https://mirror.example.com/lab/net/resolve/{PIN}/model.safetensors")
        with patch("model_transfer._open_relay", side_effect=DatasetTransferError("HTTP 403")) as get:
            with self.assertRaises(ModelFailure) as caught:
                self.stage("two", mirror="https://mirror.example.com")
            self.assertEqual(caught.exception.code, "HF_ACCESS_DENIED")
            self.assertEqual(get.call_count, 1)

    def test_official_range_stream_strips_credentials_and_checks_redirect(self):
        calls = []
        redirect = "https://cas-bridge.xethub.hf.co/shard"
        def stream(method, url, *, headers, **_):
            calls.append((url, headers.copy()))
            if url == self.file["source"]:
                return nullcontext(SimpleNamespace(status_code=302, headers={"Location": redirect}))
            return nullcontext(SimpleNamespace(status_code=206, headers={"Content-Range": "bytes 4-9/10"},
                                               iter_raw=lambda chunk_size: iter([self.body[4:]])))
        modules = {"huggingface_hub": SimpleNamespace(get_session=lambda: SimpleNamespace(stream=stream)),
                   "httpx": SimpleNamespace(HTTPError=ConnectionError)}
        with patch.dict(sys.modules, modules), patch.dict(os.environ, {"RESEARCH_HF_TOKEN": "fixture-secret"}):
            with _stream(self.file["source"], 4, 10, self.stop, self.until, official=True) as (start, chunks):
                self.assertEqual((start, b"".join(chunks)), (4, self.body[4:]))
            self.assertEqual(calls[0][1]["Authorization"], "Bearer fixture-secret")
            self.assertEqual(calls[1][1], {"Accept-Encoding": "identity", "Range": "bytes=4-"})
            redirect = "https://unverified.example.org/shard"
            with self.assertRaises(ModelFailure), _stream(self.file["source"], 4, 10, self.stop, self.until, official=True):
                self.fail("unexpected redirect")
            self.assertEqual(len(calls), 3)

    def test_stale_bound_path_recovers_automatically_but_manual_decisions_hold(self):
        def ssh(_, send, abort, until, operation, *args, **kwargs):
            return operation(SimpleNamespace(open_sftp=lambda: self.remote), send, abort, until)
        settings = {"taskId": "3"*32, "assetRoot": "/assets", "codeDir": "/work", "remotePython": "/env/python"}
        rows = model_requirements({}, [{"id": "backbone", "repoId": "lab/net", "kind": "model"}])
        def run(policy="auto", **extras):
            return guided_runner.prepare_guided_models(settings, [dict(rows[0], **extras)], [], self.logs.append,
                                                       self.stop, self.until, lambda _: None, policy=policy)[0]
        def probe(_, python, path, req):
            if req.get("space"):
                return {"freeBytes": 1000}
            if path == "/stale":
                raise ValueError("缺少权重分片")
            return {"bytes": 12, "load": "CPU 离线加载通过"}
        resource = dict(kind="model", provider="huggingface", id="backbone", repoId="lab/net", source="official",
                        files=[self.entry("config.json", b"{}"), self.file], revision=PIN)
        with patch.object(guided_runner, "_protected_ssh", ssh), patch.object(guided_runner, "check_remote", probe), \
                patch.object(guided_runner, "public_model", return_value=resource) as resolve, \
                patch("model_transfer._open_relay", side_effect=[self.response(b"{}"), self.response(self.body)]) as get:
            self.assertEqual(run(manualPath="/stale")["reasonCode"], "MODEL_MANUAL_PATH_INVALID")
            settings["modelAutoDownload"] = False
            self.assertEqual(run(priorPath="/stale")["reasonCode"], "AUTO_DOWNLOAD_DISABLED")
            self.assertEqual(run(repoId="shared-vlm", policy="lookup")["reasonCode"], "MODEL_REPOSITORY_UNRESOLVED")
            settings["modelAutoDownload"] = True
            self.assertEqual(run(repoId="unknown_name")["reasonCode"], "MODEL_REPOSITORY_UNRESOLVED")
            resolve.assert_not_called()
            result = run(priorPath="/stale")
            self.assertEqual(result["status"], "ready", result)
            self.assertEqual(result["downloadedFiles"], 2)
            self.assertEqual(get.call_count, 2)
            self.assertEqual(run()["status"], "ready")
            resolve.assert_called_once()
        self.assertIn({"kind": "deployment", "projectPath": "/work/r-" + settings["taskId"][:12]}, self.logs)
        log = "\n".join(e["message"] for e in self.logs if e["kind"] == "log")
        for part in ("[MODEL]", "[REASON] AUTO_DOWNLOAD_DISABLED", "候选核验失败", "资源绑定成功", "复用 0 个"):
            self.assertIn(part, log)

    def test_concurrent_model_tasks_share_one_transfer(self):
        resource = dict(kind="model", provider="huggingface", id="backbone", repoId="lab/net", repoKind="model",
                        files=[self.file], revision=PIN)
        barrier = threading.Barrier(2)
        def download(item, sftp, folder, emit, stop, deadline):
            return stage_model_file(item, sftp, folder, emit, stop, deadline, repo="lab/net", pin=PIN,
                                    verify_large=None, report=lambda *_: None)
        def run(_):
            return stage_resolved_resources(self.remote, [resource], "/work", stage_file=download,
                emit=self.logs.append, stop=self.stop, deadline=self.until, asset_root="/assets",
                preflight=lambda folder, missing: barrier.wait(5))[0]
        with patch("model_transfer._open_relay", side_effect=lambda *a, **kw: self.response(self.body)) as get:
            with ThreadPoolExecutor(max_workers=2) as pool:
                first, second = list(pool.map(run, range(2)))
        self.assertEqual(first["path"], second["path"])
        self.assertEqual(first["downloadedFiles"] + second["downloadedFiles"], 1)
        get.assert_called_once()
