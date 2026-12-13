from base64 import b64encode
import unittest
from unittest.mock import Mock
from urllib.parse import quote

from github_datasets import (_CallFailure, _file_score, _tree_files, github_documentation_media,
                             is_github_explanatory_media_source, is_github_non_dataset_source)


def raw_source(path):
    return f"https://raw.githubusercontent.com/lab/results/{'1' * 40}/{quote(path, safe='/')}"


class GitHubDatasetDiscoveryTests(unittest.TestCase):
    def test_repository_figures_are_excluded_from_new_and_stored_recommendations(self):
        for path in (
            "images/camera_ready_examples.png", "images/data_duration.jpg", "images/data_num.jpg",
            "images/leaderboard.png", "images/model.png", "Docs/images/main.webp",
            "data/paper/illustration.tif", "videos/demo-video.webm", "images/Figure 2.jpg",
            "images/实验示意图.png", "images/VideoCoT.png", "results/Model/benchmark.json",
        ):
            with self.subTest(path=path):
                self.assertEqual(_file_score(path, "ExampleBench", True), (0, ""))
                self.assertTrue(is_github_non_dataset_source(raw_source(path)))

    def test_images_videos_audio_and_annotations_remain_eligible(self):
        for path, suffix in (
            ("data/train/images/000123.jpg", ".jpg"),
            ("data/train/images/VideoCoT.png", ".png"),
            ("data/train/images/logo_001.png", ".png"),
            ("images/animals/figure_001.png", ".png"),
            ("images/animals/fox.png", ".png"),
            ("videos/scene-0008.mp4", ".mp4"),
            ("data/audio/track-12.wav", ".wav"),
            ("data/ovo_bench_new.json", ".json"),
            ("data/train_annotations.parquet", ".parquet"),
            ("data/validation-images.tar.gz", ".tar.gz"),
        ):
            with self.subTest(path=path):
                score, actual_suffix = _file_score(path, "ExampleBench", True)
                self.assertGreater(score, 0)
                self.assertEqual(actual_suffix, suffix)
                self.assertFalse(is_github_non_dataset_source(raw_source(path)))

    def test_github_release_assets_use_the_same_exclusions(self):
        release = "https://github.com/lab/dataset/releases/download/v1/"
        self.assertTrue(is_github_non_dataset_source(release + "leaderboard.png"))
        self.assertFalse(is_github_non_dataset_source(release + "train-images.zip"))

    def test_explanatory_filter_for_old_sources_preserves_score_artifacts(self):
        self.assertTrue(is_github_explanatory_media_source(raw_source("images/VideoCoT.png")))
        self.assertFalse(is_github_explanatory_media_source(raw_source("data/test/images/VideoCoT.png")))
        artifact = raw_source("results/LLaVA_Video/LLaVA_Video_ASI_HLD_offline.json")
        self.assertTrue(is_github_non_dataset_source(artifact))
        self.assertFalse(is_github_explanatory_media_source(artifact))

    def test_readme_classifies_explanatory_embeds_and_preserves_samples(self):
        readme = '''
### Architecture
<img src="images/flow7.png" alt="" width="100%">
![sample from the training set](images/input.png)
![Illustration](https://outside.example/images/screenshot.png)
![Illustration](https://raw.githubusercontent.com/lab/other/main/images/external.png)
![Benchmark flowchart](https://github.com/lab/results/blob/main/images/diagram.png?raw=true)
![Test decision diagram](data/test/images/x.png)

### Dataset files
![Cat](images/animals/cat.png)
Download the [example image](images/one.png).
![Performance comparison](<images/Chart%201.png>)
<!-- ![Teaser](images/hidden.png) -->
```markdown
![Diagram](images/in-code-example.png)
```
'''
        figures = github_documentation_media(readme, repository="lab/results")
        self.assertEqual(figures, {"images/flow7.png", "images/diagram.png", "images/Chart 1.png"})
        self.assertTrue(is_github_non_dataset_source(raw_source("images/flow7.png"), documentation_media=figures))
        self.assertFalse(is_github_non_dataset_source(raw_source("images/Flow7.png"), documentation_media=figures))
        self.assertFalse(is_github_non_dataset_source(raw_source("images/input.png"), documentation_media=figures))

    def test_tree_uses_commit_pinned_readme_without_discarding_data_on_failed_lookup(self):
        repo = {"repository": "lab/results", "title": "Dataset", "branch": "main", "dataSignals": True}
        path = "/repos/lab/results"
        sha = "c" * 40
        commit = [{"sha": sha, "commit": {"tree": {"sha": "e" * 40}}}]
        tree = {"tree": [{"path": name, "mode": "100644", "type": "blob", "size": 5000}
                         for name in ("images/display.png", "data/train/images/display.png", "data/train/labels.csv")]}
        readme = b'<img src="images/display.png" alt="Dataset statistics">'
        readme_reply = {"path": "README.md", "encoding": "base64", "size": len(readme),
                        "content": b64encode(readme).decode("ascii")}
        for documentation in (readme_reply, _CallFailure("Unavailable")):
            with self.subTest(documentation=documentation):
                lookup = Mock()
                lookup.get.side_effect = [commit, tree, documentation]
                rows, complete = _tree_files(lookup, repo)
                sources = {item[2] for item in rows}
                self.assertTrue(complete)
                self.assertEqual(lookup.get.call_args.args[0], path + "/readme?ref=" + sha)
                raw = "https://raw.githubusercontent.com/lab/results/" + sha + "/"
                self.assertIn(raw + "data/train/labels.csv", sources)
                self.assertIn(raw + "data/train/images/display.png", sources)
                self.assertEqual(raw + "images/display.png" in sources, isinstance(documentation, Exception))


if __name__ == "__main__":
    unittest.main()
