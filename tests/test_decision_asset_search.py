import unittest
from unittest.mock import Mock, patch

import guided_research


ASSETS = "/data/hubo/assets"
CACHE = ASSETS + "/.research-resource-cache"
PART = CACHE + "/files/" + "6" * 64
VIDEO_ROOT = CACHE + "/view-ovo-tar/src_videos"
VIDEO_RECEIPT = {
    "requirementId": "ovo-media",
    "alias": "ovo_media",
    "label": "OVO 视频根目录",
    "status": "mismatch",
    "path": VIDEO_ROOT,
    "shape": "directory",
    "matched": 643,
    "total": 644,
    "detail": "视频时长与标注时间点不符。",
}


class DecisionAssetSearchTests(unittest.TestCase):
    def test_archive_cache_file_cannot_be_an_explicit_or_proposed_search_root(self):
        conversation = [{"role": "user", "text": f"请在 `{PART}` 查找视频。"}]
        roots = guided_research.decision_file_search_roots(conversation, (ASSETS, PART + ".verified", VIDEO_ROOT))
        self.assertEqual(roots, (ASSETS, VIDEO_ROOT))
        for path in (PART, PART + ".verified", PART + "/missing"):
            with self.subTest(path=path):
                request = {"root": path, "targets": [{"kind": "file", "terms": ["source"]}]}
                self.assertIsNone(guided_research._decision_search_request(request, roots))

    def test_only_structured_directory_receipts_authorize_media_search(self):
        guided = {"mediaVerification": [VIDEO_RECEIPT, dict(VIDEO_RECEIPT, path=PART),
                                         dict(VIDEO_RECEIPT, path="/data/one.mp4", shape="file")]}
        self.assertEqual(guided_research.decision_media_search_roots(guided), (VIDEO_ROOT,))
        evidence = guided_research._decision_media_evidence(guided)
        self.assertEqual(evidence[0], VIDEO_RECEIPT)
        self.assertNotIn("path", evidence[1])
        self.assertEqual(evidence[2]["shape"], "file")

    def test_video_lookup_uses_the_known_unpacked_directory(self):
        context = {"datasetAliases": [], "mediaVerification": [VIDEO_RECEIPT]}
        conversation = [{"role": "user", "text": "请预览视频根目录。"}]
        wrong_guess = {"fileSearch": {"root": PART, "targets": [{"kind": "file", "terms": ["group"]}]}}
        lookup = Mock(return_value={"root": VIDEO_ROOT, "status": "complete", "paths": [],
                                    "message": "已读取目录概览。"})
        with patch.object(guided_research, "_decision_model_reply",
                          side_effect=[("", wrong_guess), ("已查看解包目录", {})]):
            reply, suggestions = guided_research.discuss_experiment_decision(
                {}, context, conversation, search_roots=(VIDEO_ROOT, ASSETS), search_files=lookup)

        self.assertEqual(reply, "已查看解包目录")
        self.assertEqual(suggestions, [])
        self.assertEqual(lookup.call_args.args[0], VIDEO_ROOT)
        self.assertEqual(lookup.call_args.args[1][0]["terms"], ["group"])

    def test_direct_video_lookup_preserves_a_different_explicit_search_scope(self):
        other = "/data/reference"
        conversation = [{"role": "user", "text": f"请从 `{other}` 查找视频。"}]
        root, _ = guided_research._direct_asset_search(conversation, (VIDEO_ROOT, other), (), media_roots=(VIDEO_ROOT,))
        self.assertEqual(root, other)

    def test_cache_file_fallback_does_not_override_unrelated_or_ambiguous_scopes(self):
        another_view = CACHE + "/view-other-tar/src_videos"
        outside_view = "/data/other/.research-resource-cache/view-outside-tar/src_videos"
        request = {"root": PART, "targets": [{"kind": "model"}]}
        self.assertIsNone(guided_research._decision_search_request(request, (VIDEO_ROOT, ASSETS),
                                                                  media_roots=(VIDEO_ROOT,)))
        request["targets"] = [{"kind": "file"}]
        self.assertIsNone(guided_research._decision_search_request(request, (VIDEO_ROOT, ASSETS, another_view),
                                                                  media_roots=(VIDEO_ROOT, another_view)))
        self.assertIsNone(guided_research._decision_search_request(request, (outside_view, ASSETS),
                                                                  media_roots=(outside_view,)))


if __name__ == "__main__":
    unittest.main()
