import hashlib
import json
import threading
import time
import unittest
from unittest.mock import patch

from dataset_inspection import _MAX_BYTES
from media_annotations import extract_media_requirements
from test_dataset_inspection import InspectionSFTP


def extract(sftp, *entries, trusted_units=None):
    datasets = [{"name": name, "source": source} for name, source in entries]
    return extract_media_requirements(sftp, datasets, stop=threading.Event(), deadline=time.monotonic() + 10,
                                      trusted_units=trusted_units)


class MediaAnnotationsTests(unittest.TestCase):
    def test_generic_annotation_receipt_requires_actual_complete_video_rows(self):
        data = b"video_path,start_time_s,end_time_s\ncam/first.mp4,1,2\ncam/first.mp4,8,11\n"
        def scan(content):
            sftp = InspectionSFTP({"/data/labels": content, "/data/other": b'[{"some":"text"}]'})
            return extract(sftp, ("labels.csv", "/data/labels"), ("other.json", "/data/other"))
        first = scan(data)
        self.assertEqual(first["parsed_sources"], ["labels.csv"])
        self.assertEqual(first["references"][0]["latest_start_seconds"], 8)
        self.assertFalse(first["trusted_inventory"])
        self.assertEqual(len(first["inventory_digest"]), 64)
        self.assertNotEqual(first["inventory_digest"], scan(data.replace(b",11", b",12"))["inventory_digest"])
        self.assertFalse(scan(data.replace(b"end_time_s", b"end_time"))["parsed_sources"])

    def test_uses_known_annotation_bytes_for_elapsed_time_and_forward_question_cutoffs(self):
        rows = [{"video": "subdir/clip.mp4", "realtime": 8.5, "answer": "hidden answer"},
                {"video": "subdir/clip.mp4", "start": 20, "end": 40, "test_info": [{"realtime": 12}]}]
        payload = json.dumps(rows).encode()
        sftp = InspectionSFTP({"/cache/annotation": payload})
        alias = "annotation.json"
        trusted_units = {alias: {"sha256": hashlib.sha256(payload).hexdigest(), "units": {"realtime": "seconds"}}}
        result = extract(sftp, (alias, "/cache/annotation"), trusted_units=trusted_units)
        self.assertTrue(result["complete"])
        self.assertTrue(result["trusted_inventory"])
        self.assertEqual(result["trusted_sources"], [alias])
        self.assertEqual(result["references"], [{"id": "subdir/clip.mp4", "path": "subdir/clip.mp4",
                                                 "max_seconds": 12, "start_seconds": None, "time_unit": "seconds"}])
        self.assertNotIn("hidden answer", json.dumps(result))
        self.assertNotIn("test_info", json.dumps(result))

        changed_sftp = InspectionSFTP({"/cache/annotation": payload + b"\n"})
        changed = extract(changed_sftp, (alias, "/cache/annotation"), trusted_units=trusted_units)
        self.assertFalse(changed["complete"])
        self.assertFalse(changed["trusted_inventory"])
        self.assertEqual(changed["trusted_sources"], [])
        self.assertIsNone(changed["references"][0]["max_seconds"])

    def test_complete_mixed_annotations_do_not_inherit_a_trusted_media_source(self):
        pinned = b'[{"video":"first.mp4","realtime":5}]'
        other = b'[{"video":"another.mp4","timestamp_seconds":3}]'
        sftp = InspectionSFTP({"/cache/authenticated": pinned, "/cache/other": other})
        trusted = {"annotation.json": {"sha256": hashlib.sha256(pinned).hexdigest(), "units": {"realtime": "seconds"}}}
        result = extract(sftp, ("annotation.json", "/cache/authenticated"), ("other.json", "/cache/other"),
                         trusted_units=trusted)
        self.assertTrue(result["complete"])
        self.assertEqual(result["trusted_sources"], ["annotation.json"])
        self.assertFalse(result["trusted_inventory"])

    def test_reads_split_maps_and_directory_config_without_external_links(self):
        config = {"timestamp_unit": "ms", "timestamp_field": "deadline", "video_field": "asset"}
        rows = {"splits": {"official-test": [{"asset": "clip-2.webm", "deadline": 1400, "start_time_ms": 500}],
                           "validation": {"sample-1": {"asset": "clip-3.webm", "deadline": 6000}}}}
        sftp = InspectionSFTP({"/bundle/dataset_config.json": json.dumps(config).encode(),
                               "/bundle/data/annotations.json": json.dumps(rows).encode(),
                               "/bundle/raw/clip-2.webm": b"raw bytes",
                               "/elsewhere/other.json": b'[{"video":"wrong.mp4","timestamp":0}]'},
                              links={"/bundle/data/link.json": "/elsewhere/other.json"})
        result = extract(sftp, ("bundle", "/bundle"))
        self.assertTrue(result["complete"], result["notes"])
        refs = {item["id"]: item for item in result["references"]}
        self.assertEqual(set(refs), {"clip-2.webm", "clip-3.webm"})
        self.assertAlmostEqual(refs["clip-2.webm"]["max_seconds"], 1.4)
        self.assertEqual(refs["clip-2.webm"]["start_seconds"], 0.5)
        self.assertEqual(refs["clip-3.webm"]["max_seconds"], 6.0)
        self.assertNotIn("/elsewhere/other.json", sftp.opened)
        self.assertNotIn("/bundle/raw/clip-2.webm", sftp.opened)

    def test_reads_csv_tsv_jsonl_and_clock_strings(self):
        sftp = InspectionSFTP({"/cache/csv": b"videoID,video_path,start_time_s,end_time_ms,answer\nabc,d/abc.mp4,1,2500,5\n",
                               "/cache/tabs": b"clip_id\ttimestamp\nopaque\t00:00:03.25\n",
                               "/cache/lines": b'{"video":"d/ghi.mp4","timestamp_seconds":5}\n'
                                                 b'{"video":"d/ghi.mp4","timestamp_seconds":7}\n'})
        result = extract(sftp, ("test.csv", "/cache/csv"), ("test.tsv", "/cache/tabs"),
                         ("another.jsonl", "/cache/lines"))
        self.assertTrue(result["complete"], result["notes"])
        refs = {item["id"]: item for item in result["references"]}
        self.assertEqual(refs["abc"]["path"], "d/abc.mp4")
        self.assertEqual(refs["abc"]["start_seconds"], 1)
        self.assertEqual(refs["abc"]["max_seconds"], 2.5)
        self.assertIsNone(refs["opaque"]["path"])
        self.assertEqual(refs["opaque"]["max_seconds"], 3.25)
        self.assertEqual(refs["d/ghi.mp4"]["max_seconds"], 7)

    def test_does_not_infer_time_from_other_standalone_files_in_a_shared_cache(self):
        sftp = InspectionSFTP({"/cache/config.json": b'{"timestamp_unit":"seconds"}',
                               "/cache/annotations.json": b'[{"video":"foo.mp4","timestamp":5}]'})
        result = extract(sftp, ("config.json", "/cache/config.json"), ("annotations.json", "/cache/annotations.json"))
        self.assertFalse(result["complete"])
        self.assertIsNone(result["references"][0]["max_seconds"])

    def test_does_not_accept_invalid_paths_or_incomplete_time_coverage(self):
        rows = [{"video": "../secret.mp4", "timestamp_seconds": 2},
                {"video": "remaining.mp4", "timestamp_seconds": 4},
                {"video": "remaining.mp4", "timestamp": 8},
                {"video": "clock.mp4", "timestamp_origin": "unix_epoch", "timestamp_seconds": 8},
                {"timestamp_seconds": 3, "question": "missing media"}]
        sftp = InspectionSFTP({"/cache/annotations.json": json.dumps(rows).encode()})
        result = extract(sftp, ("annotations.json", "/cache/annotations.json"))
        self.assertFalse(result["complete"])
        self.assertTrue(result["notes"])
        self.assertNotIn("secret.mp4", json.dumps(result))
        self.assertNotIn("missing media", json.dumps(result))

    def test_large_annotations_are_incomplete_even_after_other_files_verify(self):
        small = b'[{"video":"a.mp4","timestamp_seconds":1}]'
        sftp = InspectionSFTP({"/bundle/small.json": small, "/bundle/another.json": b" " * (_MAX_BYTES + 1)})
        with patch("media_annotations._FILE_LIMIT", _MAX_BYTES):
            result = extract(sftp, ("bundle", "/bundle"))
        self.assertFalse(result["complete"])
        self.assertEqual(len(result["references"]), 1)
        self.assertLessEqual(sum(sftp.read_sizes), _MAX_BYTES + 1 + len(small))


if __name__ == "__main__":
    unittest.main()
