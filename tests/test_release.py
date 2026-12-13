import hashlib
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
from zipfile import ZipFile

import build_release as release


class ReleaseTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.version = "2026.12.13-02"
        self.tag = "v" + self.version
        self.display = self.version + "（48）"
        self.entry = {"version": self.display, "changes": ["第一条", "第二条"]}
        (self.root / "VERSION").write_text(self.display + "\n", encoding="utf-8")
        self.history([self.entry])

    def history(self, entries):
        (self.root / "CHANGELOG.json").write_text(json.dumps(entries), encoding="utf-8")

    def test_release_only_accepts_exact_tag_and_current_history(self):
        expected = self.version, self.display, self.entry["changes"]
        self.assertEqual(release.release_info(self.root, self.tag), expected)
        self.assertEqual(release.release_info(self.root), expected)
        for tag in (self.version, "v2026.12.13-01", "v" + self.display, self.tag + "-rc", "v../main"):
            with self.subTest(tag=tag), self.assertRaises(ValueError):
                release.release_info(self.root, tag)
        for entries in ([], [self.entry, self.entry], [dict(self.entry, version="other"), self.entry],
                        [dict(self.entry, changes=[])], [dict(self.entry, changes=["  "])]):
            self.history(entries)
            with self.subTest(entries=entries), self.assertRaises(ValueError):
                release.release_info(self.root, self.tag)

    def test_mismatched_tag_cannot_start_a_build(self):
        output = self.root / "release"
        with patch.object(release.integration, "build_bundle") as pack:
            with self.assertRaises(ValueError):
                release.build("v0", self.root, output)
            pack.assert_not_called()
        self.assertFalse(output.exists())

    def test_two_editions_share_runtime_and_source_and_have_portable_checksums(self):
        runtime = self.root / "runtime"
        runtime.mkdir()
        (runtime / "python.exe").write_bytes(b"test runtime")
        marker = {"pythonVersion": release.runtime_builder.VERSION, "platform": release.runtime_builder.PLATFORM,
                  "archiveSha256": release.runtime_builder.ARCHIVE_SHA256}
        (runtime / "runtime-provenance.json").write_text(json.dumps(marker), encoding="utf-8")
        output = self.root / "out"
        version, display, changes = release.release_info()
        with patch.object(release.subprocess, "run") as smoke, patch("builtins.print"):
            release.build("v" + version, runtime, output)
            self.assertEqual(smoke.call_count, 2)
            with self.assertRaises(FileExistsError):
                release.build("v" + version, runtime, output)
        notes = (output / "RELEASE_NOTES.md").read_text(encoding="utf-8")
        self.assertIn(display, notes)
        for entry in changes:
            self.assertIn(entry.strip(), notes)
        names = {"RELEASE_NOTES.md"}
        for kind, prefix in (("development", ""), ("integration", "payload/")):
            name = f"research-platform-{kind}-{version}-offline-x64.zip"
            names.add(name)
            self.assertIn(name, notes)
            with ZipFile(output / name) as z:
                self.assertEqual(z.read(prefix + "VERSION").decode().strip(), display)
                self.assertEqual(z.read(prefix + "runtime/python.exe"), b"test runtime")
                self.assertNotIn(prefix + ".research-data/workspace.json", z.namelist())
        checksums = (output / "SHA256SUMS.txt").read_bytes()
        self.assertNotIn(b"\r", checksums)
        records = checksums.decode("ascii").splitlines()
        self.assertEqual(len(records), 3)
        for line in records:
            digest, name = line.split("  ")
            names.remove(name)
            self.assertEqual(digest, hashlib.sha256((output / name).read_bytes()).hexdigest())
        self.assertFalse(names)
