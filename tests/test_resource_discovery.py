import json
import threading
import unittest
from time import monotonic

from resource_discovery import blocked_resource_kinds, discover_catalog, published_media_time_policy, resolve_requirements, resolve_route_media


class ResourceDiscoveryTests(unittest.TestCase):
    def test_ovo_end_clipping_requires_the_oasis_route_and_pinned_official_media(self):
        contract = {"trusted_sources": ["ovo_bench_new.json"], "trusted_inventory": True}
        required = {"id": "video", "alias": "ovo_media", "label": "原始视频", "routeLabel": "同骨干 OASIS 选择题评测"}
        resource, _ = resolve_route_media(required, contract, [])
        self.assertEqual(published_media_time_policy(resource, contract), "clip-at-video-end")
        self.assertEqual(published_media_time_policy(dict(resource, revision="a" * 40), contract), "strict")
        self.assertEqual(published_media_time_policy(resource, dict(contract, trusted_inventory=False)), "strict")
        other, _ = resolve_route_media(dict(required, routeLabel="配对证据审计"), contract, [])
        self.assertEqual(published_media_time_policy(other, contract), "strict")

    def test_selected_benchmark_discovers_pinned_media_and_scoring_dependencies(self):
        git_pin = "a" * 40
        hub_pin = "b" * 40
        tree = "c" * 40
        git = "https://api.github.com/repos/example/VideoBench"
        raw = f"https://raw.githubusercontent.com/example/VideoBench/{git_pin}"
        hub = "https://huggingface.co/api/datasets/example/VideoBench"
        parts = ("media.tar.partaa", "media.tar.partab")
        source_docs = "Videos are released at https://huggingface.co/datasets/example/VideoBench."
        rows = (("README.md", len(source_docs)), ("data/annotations.json", 900), ("score.py", 300),
                ("utils/metrics.py", 440), ("results/published.json", 948), ("images/model.png", 4020))
        bodies = {
            f"{git}/commits/{git_pin}": {"sha": git_pin, "commit": {"tree": {"sha": tree}}},
            f"{git}/git/trees/{tree}?recursive=1": {"tree": [{"path": path, "size": size, "sha": "d" * 40,
                                                               "mode": "100644", "type": "blob"} for path, size in rows]},
            f"{raw}/README.md": source_docs,
            f"{hub}/revision/main": {"sha": hub_pin, "siblings": [{"rfilename": path} for path in parts]},
            f"{hub}/tree/{hub_pin}?recursive=true&expand=false&limit=1000": [
                {"path": path, "size": 1000, "type": "file", "lfs": {"oid": "e" * 64, "size": 1000}}
                for path in parts],
        }

        def fetch(url, **options):
            self.assertEqual(options["allow_query"], "?" in url)
            body = bodies[url]
            return (body if isinstance(body, str) else json.dumps(body)).encode()

        selected = [{"name": "annotations.json", "source": f"{raw}/data/annotations.json"}]
        assets, catalog, warnings = discover_catalog(selected, [], threading.Event(), deadline=monotonic() + 10, read=fetch)
        self.assertEqual(warnings, [])
        self.assertEqual([(row["repositoryKind"], row["revision"]) for row in catalog], [("repo", git_pin), ("dataset", hub_pin)])
        self.assertEqual(catalog[1]["archiveSets"], ["media.tar"])
        evidence = "VideoBench videos and fixed scoring script are required."
        proposal = {"requirements": [
            {"kind": "video", "alias": "videos", "candidate": "source-2", "path": "media.tar", "evidence": "VideoBench videos"},
            {"kind": "scorer", "alias": "scorer", "candidate": "source-1", "path": "score.py", "evidence": "fixed scoring script"},
        ]}
        resolved, missing = resolve_requirements(proposal, assets, selected, cited_material=evidence)
        self.assertFalse(missing)
        self.assertEqual(resolved[0]["archive"], "tar")
        self.assertEqual([row["path"] for row in resolved[0]["files"]], list(parts))
        self.assertEqual(resolved[0]["files"][0]["sha256"], "e" * 64)
        scorer_paths = {row["path"] for row in resolved[1]["files"]}
        self.assertIn("utils/metrics.py", scorer_paths)
        self.assertNotIn("results/published.json", scorer_paths)
        proposal["requirements"][0].update(candidate="source-1", path="data/annotations.json")
        _, missing = resolve_requirements(proposal, assets, selected, cited_material=evidence)
        self.assertEqual([row["kind"] for row in missing], ["video"])

    def test_unpublished_baseline_is_reported_and_similar_checkpoint_is_not_substituted(self):
        note = ("No approved OVO-Bench videos or timestamped frame sequences. No confirmed exact backbone checkpoint binding. "
                "No approved original StreamRAG implementation binding. No approved fixed OVO-Bench scoring script binding.")
        required = blocked_resource_kinds(note)
        self.assertEqual(required, {"video", "model", "baseline", "scorer"})
        model = {"id": "source-1", "ref": ("huggingface", "model", "publisher/Base-VL-Instruct", "", ""),
                 "files": {"model.safetensors": {"path": "model.safetensors"}}, "pin": "a" * 40,
                 "source": "https://huggingface.co/publisher/Base-VL-Instruct/tree/" + "a" * 40,
                 "evidence": "文献"}
        request = {"requirements": [{"kind": "model", "alias": "backbone", "candidate": "source-1",
                                     "evidence": "Base-VL model"}]}
        resolved, missing = resolve_requirements(request, [model], [], cited_material="Use Base-VL model. " + note,
                                                 required_kinds=required)
        self.assertEqual(resolved, [])
        self.assertEqual({row["kind"] for row in missing}, required)
