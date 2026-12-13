import ast
import bz2
import gzip
from io import BytesIO
import json
import lzma
from pathlib import Path
import shlex
import stat
import subprocess
import sys
import tarfile
import tempfile
import time
from types import SimpleNamespace
import unittest
from unittest.mock import patch
import zipfile

import resource_archives as archives


def member(path, *, kind=tarfile.REGTYPE, target=''):
    info = tarfile.TarInfo(path)
    info.type = kind
    info.linkname = target
    return info


def make_tar(*entries, format=tarfile.PAX_FORMAT):
    stream = BytesIO()
    with tarfile.open(fileobj=stream, mode='w', format=format) as tar:
        for info, body in entries:
            info.size = len(body)
            tar.addfile(info, BytesIO(body))
    return stream.getvalue()


class ResourceArchiveTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name).resolve()
        self.extracted = self.root / 'extracted'

    def parts(self, contents, cuts=(317, 2305)):
        sections = [0, *cuts, len(contents)]
        paths = []
        for index, (left, right) in enumerate(zip(sections, sections[1:]), start=1):
            path = self.root / f'videos.tar.{index:03d}'
            path.write_bytes(contents[left:right])
            paths.append(path)
        return paths

    def test_plain_split_tar_is_published_once_and_reused(self):
        data = b'v' * 4096
        parts = self.parts(make_tar((member('./chunked', kind=tarfile.DIRTYPE), b''),
                                    (member('./chunked/346.mp4'), data)))
        self.assertEqual(archives.expand_tar(parts, self.extracted), self.extracted)
        self.assertEqual((self.extracted / 'chunked' / '346.mp4').read_bytes(), data)
        with patch.object(archives, '_unpack', side_effect=AssertionError('unpacked again')):
            self.assertEqual(archives.expand_tar(parts, self.extracted), self.extracted)
        self.assertFalse(any(path.is_dir() for path in self.root.glob('.archive-*')))

    def test_compressed_stream_detection_crosses_part_boundaries(self):
        name = 'clips/录制.mp4'
        raw = make_tar((member(name), b'public video'))
        for compress in (gzip.compress, bz2.compress, lzma.compress):
            with self.subTest(compress=compress):
                parts = self.parts(compress(raw), cuts=(1, 2, 5))
                destination = self.root / compress.__module__
                archives.expand_tar(parts, destination)
                self.assertEqual(destination.joinpath(*name.split('/')).read_bytes(), b'public video')

    def test_traversal_links_devices_and_collisions_are_rejected(self):
        examples = [
            ((member('dir/../../escape'), b'x'),),
            ((member('/absolute'), b'x'),),
            ((member('dir\\outside'), b'x'),),
            ((member('link', kind=tarfile.SYMTYPE, target='../elsewhere'), b''),),
            ((member('link', kind=tarfile.LNKTYPE, target='existing'), b''),),
            ((member('device', kind=tarfile.CHRTYPE), b''),),
            ((member('dup'), b'1'), (member('./dup'), b'2')),
            ((member('file'), b'1'), (member('file/child'), b'2')),
        ]
        for entries in examples:
            with self.subTest(name=entries[0][0].name, kind=entries[0][0].type):
                parts = self.parts(make_tar(*entries))
                with self.assertRaises(archives.ArchiveError):
                    archives.expand_tar(parts, self.extracted)
                self.assertFalse(self.extracted.exists())
                self.assertFalse(any(path.is_dir() for path in self.root.glob('.archive-*')))

    def test_truncation_disk_limit_and_timeout_preserve_destination(self):
        raw = make_tar((member('large.bin'), b'v' * 4096))
        with self.assertRaises(archives.ArchiveError):
            archives.expand_tar(self.parts(raw[:3500]), self.extracted)
        with patch.object(archives.shutil, 'disk_usage', return_value=SimpleNamespace(free=4095)):
            with self.assertRaises(archives.ArchiveError):
                archives.expand_tar(self.parts(raw), self.extracted)
        with self.assertRaises(TimeoutError):
            archives.expand_tar(self.parts(raw), self.extracted, deadline=time.monotonic() - 0.1)
        self.assertFalse(self.extracted.exists())
        self.assertFalse(any(path.is_dir() for path in self.root.glob('.archive-*')))

    def test_shell_command_is_self_contained_and_reports_reuse(self):
        parts = self.parts(make_tar((member('file.mp4'), b'content')))
        destination = self.root / "a quote's cache"
        command = archives.archive_command(sys.executable, 'tar', list(map(str, parts)),
                                           str(destination), time.monotonic() + 20)
        argv = shlex.split(command)
        self.assertEqual(argv[0], 'exec')
        ast.parse(argv[-2], feature_version=(3, 8))
        for reuse in (False, True):
            completed = subprocess.run(argv[1:], capture_output=True, check=True, encoding='utf-8', timeout=15)
            result = next(line for line in completed.stdout.splitlines() if line.startswith(archives._RESULT))
            self.assertEqual(json.loads(result[len(archives._RESULT):]),
                             {'path': str(destination), 'reused': reuse})

    def test_single_zip_cache_and_defensive_member_checks(self):
        path = self.root / 'clips.zip'
        with zipfile.ZipFile(path, 'w', compression=zipfile.ZIP_DEFLATED) as archive:
            archive.writestr('nested/', b'')
            archive.writestr('nested/1.mp4', b'contents')
        destination, reused = archives._checked_expand_archive('zip', [path], self.extracted, None, None)
        self.assertFalse(reused)
        self.assertEqual((destination / 'nested' / '1.mp4').read_bytes(), b'contents')
        self.assertTrue(archives._checked_expand_archive('zip', [path], self.extracted, None, None)[1])

        other = self.root / 'other'
        unsafe_link = zipfile.ZipInfo('link')
        unsafe_link.create_system = 3
        unsafe_link.external_attr = (stat.S_IFLNK | 0o777) << 16
        for item in ('../traversal', unsafe_link):
            with self.subTest(item=item):
                with zipfile.ZipFile(path, 'w') as archive:
                    archive.writestr(item, b'content')
                with self.assertRaises(archives.ArchiveError):
                    archives._checked_expand_archive('zip', [path], other, None, None)
                self.assertFalse(other.exists())


if __name__ == '__main__':
    unittest.main()
