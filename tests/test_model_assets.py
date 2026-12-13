import hashlib
import json
import posixpath
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import guided_runner
from asset_catalog import publish_asset
from model_assets import bind_models, declared_models, model_requirements, public_model
from model_check import PROBE
from test_resource_cache import ResourceSFTP


PIN = "a" * 40
REPO = "lab/vision"
CODE = """
from transformers import AutoModel, AutoTokenizer
from huggingface_hub import snapshot_download
NAME = 'lab/vision'
m = AutoModel.from_pretrained(NAME, revision='%s')
t = AutoTokenizer.from_pretrained("lab/vision")
p = snapshot_download(repo_id=NAME)
""" % PIN


def demand(code=CODE):
    return model_requirements({"design": {"files": [{"path": "candidate.py", "content": code}]}})


class ModelAssetTests(unittest.TestCase):
    def test_dependencies_merge_bind_and_exclude_comparison(self):
        [model] = demand()
        self.assertEqual(model["requested"], PIN)
        self.assertEqual(set(model["components"]), {"config", "weights", "tokenizer"})
        files = [{"path": "candidate.py", "content": CODE}]
        [deployed] = bind_models(files, {REPO: "/assets/vision"})
        self.assertEqual(files[0]["content"], CODE)
        self.assertEqual(deployed["content"].count("/assets/vision"), 3)
        self.assertNotIn("snapshot_download(", deployed["content"])
        compile(deployed["content"], "candidate.py", "exec")
        self.assertTrue(demand(CODE + "c=AutoModel.from_pretrained(NAME, revision='dev')")[0]["issue"])
        rows = declared_models([{"repoId": REPO, "role": "baseline"}, {"repoId": "unknown/repo"}], REPO)
        self.assertEqual(len(rows), 1)
        guided = {"directions": [{"id": "x", "modelRequirements": rows}], "selectedDirectionId": "x"}
        self.assertEqual(model_requirements(guided)[0]["roles"], ["文献基线"])
        guided["baselineReproduction"] = {"status": "skipped"}
        self.assertEqual(model_requirements(guided), [])
        self.assertEqual(demand("model = init_model(pretrained=False)"), [])
        self.assertTrue(demand("torch.hub.load('lab/net', 'run')")[0]["issue"])
        self.assertTrue(demand("AutoModel.from_pretrained('lab/net', trust_remote_code=True)")[0]["issue"])
        self.assertEqual(demand("torch.load('weights.pt')")[0]["components"], ["checkpoint"])

    def test_missing_shard_and_processor_rejected_before_importing_framework(self):
        with tempfile.TemporaryDirectory() as root:
            path = Path(root)
            (path / "config.json").write_text("{}")
            (path / "model.safetensors.index.json").write_text(json.dumps({"weight_map": {"weight": "part-2.safetensors"}}))
            for components, expected in ((["config", "weights"], "part-2.safetensors"),
                                         (["tokenizer"], "分词器"), (["processor"], "处理器")):
                result = subprocess.run([sys.executable, "-B", "-I", "-c", PROBE, root,
                                         json.dumps({"components": components})], capture_output=True, timeout=15)
                self.assertNotEqual(result.returncode, 0)
                self.assertIn(expected, json.loads(result.stdout.decode().split("ASSET_CHECK ")[1])["error"])

    @patch("model_hub.available", return_value=False)
    def test_public_commit_and_gated_repo(self, _available):
        entries = [{"type": "file", "path": path, "size": 30, "oid": "b" * 40}
                   for path in ("model.safetensors", "pytorch_model.bin", "config.json", "tokenizer.json", "remote.py")]
        meta = {"sha": PIN, "siblings": [{"rfilename": f["path"]} for f in entries]}
        with patch("model_assets.read_public_resource", side_effect=[json.dumps(meta), json.dumps(entries)]):
            resource = public_model(demand()[0], threading.Event(), time.monotonic() + 10)
        self.assertEqual({f["path"] for f in resource["files"]}, {"model.safetensors", "config.json", "tokenizer.json"})
        self.assertTrue(all(PIN in f["source"] for f in resource["files"]))
        with patch("model_assets.read_public_resource", return_value=json.dumps(dict(meta, gated=True))):
            with self.assertRaises(ValueError):
                public_model(demand()[0], threading.Event(), time.monotonic() + 10)

    def test_shared_views_download_once_bind_reuse_and_detect_no_space(self):
        with tempfile.TemporaryDirectory(dir=Path.cwd()) as root:
            remote = ResourceSFTP(Path(root))
            for path in ("/work", "/assets", "/home/researcher"):
                remote.path(path).mkdir(parents=True)
            def ssh(_, send, abort, until, operation, *args, **kwargs):
                return operation(SimpleNamespace(open_sftp=lambda: remote), send, abort, until)
            stop = threading.Event()
            deadline = time.monotonic() + 30
            settings = {"taskId": "1"*32, "codeDir": "/work", "assetRoot": "/assets", "remotePython": "/env/python"}
            body = {name: name.encode() for name in ("config.json", "model.safetensors", "tokenizer.json")}
            resource = {"id": "backbone", "kind": "model", "repoKind": "model", "provider": "huggingface",
                        "repoId": REPO, "revision": PIN, "source": "https://huggingface.co/" + REPO + "/tree/" + PIN,
                        "files": [{"path": name, "size": len(raw), "sha256": hashlib.sha256(raw).hexdigest(),
                                   "source": "https://huggingface.co/" + REPO + "/resolve/" + PIN + "/" + name}
                                  for name, raw in body.items()]}
            free = 0
            def probe(run, python, path, req):
                if req.get("space"):
                    return {"freeBytes": free}
                self.assertTrue(remote.path(remote.normalize(path)).is_dir())
                return {"bytes": 44, "load": "CPU 离线加载通过"}
            def transfer(item, channel, dest, send, abort, until, **kwargs):
                path = posixpath.join(dest, item["name"])
                channel.path(path).write_bytes(body[item["path"]])
                return path
            def run(**options):
                return guided_runner.prepare_guided_models(settings, demand(), [], lambda _: None, stop, deadline,
                                                            lambda _: None, **options)[0]
            with (patch.object(guided_runner, "_protected_ssh", ssh),
                  patch.object(guided_runner, "check_remote", probe),
                  patch.object(guided_runner, "public_model", return_value=resource) as resolve,
                  patch.object(guided_runner, "stage_model_file", side_effect=transfer) as relay):
                self.assertIn("空间不足", run()["message"])
                relay.assert_not_called()
                free = sum(map(len, body.values())) - 1
                self.assertEqual(run()["reasonCode"], "MODEL_DISK_FULL")
                relay.assert_not_called()
                free = 10**8
                first = run()
                self.assertEqual(first["status"], "ready", first)
                self.assertEqual(first["downloadedFiles"], 3)
                self.assertEqual(first["catalogPath"], "/assets/models/" + REPO + "/" + PIN)
                self.assertEqual(len(list(remote.path("/assets/manifests").glob("*.json"))), 1)
                settings["taskId"] = "2"*32
                resolve.reset_mock()
                second = run(policy="lookup")
                self.assertEqual(second["status"], "ready", second)
                resolve.assert_not_called()
                self.assertEqual(relay.call_count, 3)
                self.assertEqual(run(policy="download")["reusedFiles"], 3)
                self.assertEqual(relay.call_count, 3)
                for kind, category in (("scorer", "evaluation"), ("code", "repositories"), ("data", "datasets")):
                    alias = publish_asset(remote, "/assets", {"kind": kind, "id": kind}, first["serverPath"],
                                          lambda _: None, stop, deadline)
                    self.assertTrue(alias.startswith("/assets/" + category + "/"), alias)
