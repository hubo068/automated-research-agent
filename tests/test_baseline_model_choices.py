import json
from threading import Event
from time import monotonic
from unittest import TestCase
from unittest.mock import Mock

from baseline_model_choices import discover_baseline_model_choices


MODEL = "lab/experiment-image-encoder"
PIN = "b" * 40
ROOT = f"/assets/models--{MODEL.replace('/', '--')}/snapshots"
FILES = ["config.json", "preprocessor_config.json", "model.safetensors"]
INPUTS = [{
    "id": "frame_model", "kind": "model", "label": "Frame encoder",
    "modelSearch": {"pipeline": "image-feature-extraction", "terms": ["experiment-image"], "architectures": ["vit"]},
}]


def record(repo=MODEL, pin=PIN, **change):
    return dict({
        "id": repo, "sha": pin, "private": False, "gated": False,
        "pipeline_tag": "image-feature-extraction", "tags": ["vit", "safetensors"],
        "siblings": [{"rfilename": path} for path in FILES],
    }, **change)


def hub_read(repos):
    def read(url, *, allow_query, **_):
        if allow_query:
            return json.dumps([{"id": repo} for repo in repos])
        suffix = url.removeprefix("https://huggingface.co/api/models/").removesuffix("/revision/main")
        return json.dumps(repos[suffix])
    return Mock(side_effect=read)


class BaselineModelChoicesTests(TestCase):
    def test_verified_public_identity_and_search_kind(self):
        read = hub_read({MODEL: record()})
        options, warnings = discover_baseline_model_choices(
            {}, INPUTS, stop=Event(), deadline=monotonic() + 25, read=read,
        )
        self.assertEqual(warnings, [])
        self.assertEqual(options["frame_model"][0]["value"], f"{MODEL}@{PIN}")
        self.assertEqual(options["frame_model"][0]["source"], f"https://huggingface.co/{MODEL}/tree/{PIN}")
        self.assertTrue(all(call.args[0].startswith("https://huggingface.co/") for call in read.call_args_list))
        self.assertIn("pipeline_tag=image-feature-extraction", read.call_args_list[0].args[0])

    def test_wrong_family_gated_and_incomplete_candidates_remain_unlisted(self):
        repos = {
            "lab/wrong": record("lab/wrong", tags=["bert"]),
            "lab/incomplete": record("lab/incomplete", siblings=[{"rfilename": path} for path in
                                                                 ["config.json", "preprocessor_config.json",
                                                                  "model-00001-of-00002.safetensors",
                                                                  "model.safetensors.index.json"]]),
            "lab/gated": record("lab/gated", gated="manual"),
            MODEL: record(),
        }
        choices, _ = discover_baseline_model_choices(
            {}, INPUTS, stop=Event(), deadline=monotonic() + 25, read=hub_read(repos),
        )
        self.assertEqual([option["label"] for option in choices["frame_model"]], [MODEL])

    def test_server_model_is_first_and_same_public_snapshot_is_not_repeated(self):
        live = {"path": f"{ROOT}/{PIN}", "kind": "model", "signals": ["config.json", "model.safetensors"],
                "cachedFiles": FILES, "cachedRevision": "main"}
        lookup = Mock(return_value=[live])
        choices, warnings = discover_baseline_model_choices({}, INPUTS, stop=Event(), deadline=monotonic() + 25,
                                                            local_lookup=lookup, read=hub_read({MODEL: record()}))
        self.assertEqual(warnings, [])
        self.assertEqual(lookup.call_args.args[0], [MODEL])
        self.assertEqual([row["availability"] for row in choices["frame_model"]], ["server"])
        self.assertEqual(choices["frame_model"][0]["value"], live["path"])
        self.assertEqual(choices["frame_model"][0]["revision"], PIN)

    def test_no_remote_results_still_allows_a_prepared_pinned_snapshot(self):
        failure = Mock(side_effect=OSError("unreachable"))
        inputs = [dict(INPUTS[0], modelSearch=dict(INPUTS[0]["modelSearch"], repoIds=[MODEL]))]
        manifest_row = {"id": "chosen-model", "provider": "huggingface", "repoKind": "model", "repoId": MODEL,
                        "revision": PIN, "files": [{"path": path} for path in FILES]}
        ready = {"id": "chosen-model", "kind": "model", "state": "ready",
                 "revision": PIN, "serverPath": "/assets/cache/chosen-model"}
        guided = {"resourcePlan": {"manifest": [manifest_row]}, "automaticResources": [ready]}
        choices, warnings = discover_baseline_model_choices(
            guided, inputs, stop=Event(), deadline=monotonic() + 25, local_lookup=failure, read=failure,
        )
        self.assertEqual([row["value"] for row in choices["frame_model"]], [ready["serverPath"]])
        self.assertTrue(warnings)

    def test_missing_matching_model_leaves_manual_path_available(self):
        choices, warnings = discover_baseline_model_choices(
            {}, INPUTS, stop=Event(), deadline=monotonic() + 25, read=hub_read({}),
        )
        self.assertEqual(choices["frame_model"], [])
        self.assertIn("可填写", warnings[0])
