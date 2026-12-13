import unittest
from time import monotonic
from unittest.mock import patch

import guided_research as research


class GuidedDataInspectionTests(unittest.TestCase):
    def setUp(self):
        self.route = {"id": "qa-route", "label": "Formal QA"}
        self.direction = {"id": "selected", "title": "Evaluate clip recall"}
        self.task = {
            "title": "Video evaluation",
            "guided": {
                "datasets": [{"name": "benchmark", "source": "/private/raw-dataset"}],
                "evaluationRoute": self.route,
                "datasetInspection": [{
                    "name": "benchmark", "source": "/private/raw-dataset", "kind": "directory", "status": "partial",
                    "structure": {"observedFiles": 8, "mediaFiles": 5, "extensions": [".mp4", ".json"]},
                    "message": "PRIVATE_LOG_VALUE",
                    "members": [{
                        "path": "checks/evaluation.json", "kind": "file", "format": "json", "status": "complete",
                        "structure": {"rootType": "object", "recordArray": "records", "recordCount": 13,
                                      "fields": [{"name": "question", "types": ["string"], "values": ["HELD_OUT_QUESTION"]},
                                                 {"name": "gt", "types": ["integer", "ANSWER_VALUE"]}],
                                      "examples": [{"answer": "EXAMPLE_ANSWER"}], "features": ["labels", "identifiers"]},
                    }, {
                        "path": "checks/settings.toml", "kind": "file", "format": "config", "status": "complete",
                        "structure": {"rootType": "config", "fields": [{"name": "sampling.fps", "types": [], "value": "PRIVATE_CONFIG_VALUE"}]},
                    }, {
                        "path": "checks/dataset_config.json", "kind": "file", "format": "json", "status": "complete",
                        "structure": {"rootType": "object", "config": {"fps": 2, "split": "TEST", "video_dir": "media/clips",
                                                                     "timestamp_unit": "ms", "id_field": "videoId",
                                                                     "labels_file": "../parent-value", "api_key": "PRIVATE_CONFIG_SECRET"}},
                    }, {
                        "path": "README.md", "kind": "file", "format": "markdown", "status": "partial",
                        "structure": {"sections": ["preparation", "evaluation", "PRIVATE_HEADING"], "text": "PRIVATE_README"},
                    }, {"path": "/private/other-path", "kind": "file"}, {"path": "../parent-value", "kind": "file"}],
                }],
            },
        }

    def assert_safe_inspection(self, evidence):
        row = evidence[0]
        self.assertEqual((row["name"], row["kind"], row["status"]), ("benchmark", "directory", "partial"))
        annotations, config, json_config, readme = row["members"]
        self.assertEqual(annotations["path"], "checks/evaluation.json")
        self.assertEqual(annotations["structure"]["recordArray"], "records")
        self.assertEqual(annotations["structure"]["fields"], [{"name": "question", "types": ["string"]},
                                                             {"name": "gt", "types": ["integer"]}])
        self.assertEqual(config["structure"]["fields"], [{"name": "sampling.fps", "types": []}])
        self.assertEqual(json_config["structure"]["config"], {"fps": 2, "split": "test", "video_dir": "media/clips",
                                                               "timestamp_unit": "ms", "id_field": "videoId"})
        self.assertEqual(readme["structure"]["sections"], ["preparation", "evaluation"])
        for value in ("PRIVATE_", "HELD_OUT_QUESTION", "ANSWER_VALUE", "EXAMPLE_ANSWER", "/private/", "parent-value"):
            self.assertNotIn(value, repr(evidence))

    def test_existing_asset_planning_receives_only_schema_evidence(self):
        with patch.object(research, "_ask", return_value={"requirements": []}) as ask:
            research.plan_experiment_resources(self.task, {}, self.direction, [], "", "", stop=None, deadline=monotonic() + 5)
        _, _, _, payload = ask.call_args.args
        self.assertEqual(payload["selectedRoute"], self.route)
        self.assert_safe_inspection(payload["datasetInspection"])

    def test_manifest_and_source_generation_receive_inspection_and_selected_route(self):
        manifest = {"summary": "Prepare and evaluate clips", "files": [
            {"path": "experiment.py", "role": "entry", "contract": "read inspected inputs"}], "requirements": []}
        file = {"path": "experiment.py", "content": "arguments = ('--data-dir', '--output-dir')\n"}
        with patch.object(research, "_ask", side_effect=[manifest, file]) as ask:
            result = research.generate_experiment(self.task, {}, self.direction, "", {})
        self.assertEqual(result["files"], [file])
        for call in ask.call_args_list:
            _, _, _, payload = call.args
            self.assertEqual(payload["selectedEvaluationRoute"], self.route)
            self.assert_safe_inspection(payload["datasetInspection"])
