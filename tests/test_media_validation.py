import json
from pathlib import Path
import shutil
import struct
import subprocess
import sys
import unittest
from unittest.mock import patch
from uuid import uuid4

from media_validation import MEDIA_PROBE_CUTOFF, MEDIA_PROBE_RESULT, media_probe_source, validate_media


def reference(path, duration=4, identity=None):
    return {'id': identity or path, 'path': path, 'max_seconds': duration, 'time_unit': 'seconds'}


def _box(kind, payload):
    return struct.pack('>I4s', len(payload) + 8, kind) + payload


def _mp4(duration):
    clock = b'\0' * 12 + struct.pack('>II', 1000, duration * 1000)
    payload = _box(b'mdat', b'video sample')
    handler = _box(b'hdlr', b'\0' * 8 + b'vide')
    video = _box(b'avc1', b'\0' * 24 + struct.pack('>HH', 32, 32))
    description = _box(b'stsd', b'\0' * 4 + struct.pack('>I', 1) + video)
    sizes = _box(b'stsz', b'\0' * 4 + struct.pack('>II', 12, 1))
    offsets = _box(b'stco', b'\0' * 4 + struct.pack('>II', 1, 8))
    timing = _box(b'stts', b'\0' * 4 + struct.pack('>III', 1, 1, duration * 1000))
    table = _box(b'stbl', description + sizes + offsets + timing)
    media = _box(b'mdia', _box(b'mdhd', clock) + handler + _box(b'minf', table))
    return payload + _box(b'moov', _box(b'mvhd', clock) + _box(b'trak', media))


class MediaValidationTests(unittest.TestCase):
    def setUp(self):
        self.workspace = Path.cwd().resolve() / f'.media-validation-test-{uuid4().hex}'
        self.workspace.mkdir()
        self.addCleanup(shutil.rmtree, self.workspace)
        self.assets = self.workspace / 'assets'
        self.assets.mkdir()

    def write_media(self, path, duration=5):
        output = self.workspace / path
        output.parent.mkdir(parents=True, exist_ok=True)
        output.write_bytes(_mp4(duration))
        return output

    @patch('media_validation.shutil.which', return_value=None)
    def test_reuses_nested_directory_only_with_all_exact_annotation_paths(self, _probe):
        self.write_media('assets/benchmark/src_videos/Clips/id1.mp4')
        self.write_media('assets/benchmark/src_videos/Example/id2.mp4')
        self.write_media('assets/wrong_split/id1.mp4')
        rows = [reference('Clips/id1.mp4'), reference('Example/id2.mp4')]
        result = validate_media(str(self.assets), rows)
        self.assertEqual(result['status'], 'verified')
        self.assertEqual(result['path'], str(self.assets / 'benchmark' / 'src_videos'))
        self.assertEqual(result['matched'], 2)
        rows[1]['path'] = 'example/id2.mp4'
        self.assertEqual(validate_media(str(self.assets), rows)['status'], 'missing')

    @patch('media_validation.shutil.which', return_value=None)
    def test_time_coverage_and_unknown_units_are_checked(self, _probe):
        self.write_media('assets/collection/a.mp4', duration=3)
        result = validate_media(str(self.assets), [reference('a.mp4', duration=4)])
        self.assertEqual(result['status'], 'mismatch')
        self.assertIn('a.mp4', result['detail'])
        row = {**reference('a.mp4'), 'time_unit': None}
        self.assertEqual(validate_media(str(self.assets), [row])['status'], 'incomplete')

    @patch('media_validation.shutil.which', return_value=None)
    def test_end_clip_policy_requires_a_readable_video_and_covered_start(self, _probe):
        self.write_media('assets/star/VUOQF.mp4', duration=31)
        row = reference('star/VUOQF.mp4', duration=33)
        strict = validate_media(str(self.assets), [row])
        self.assertEqual((strict['status'], strict['matchedPaths'], strict['timeMismatchVideos']), ('mismatch', 1, 1))
        self.assertEqual(strict['cutoffLimits'], {})
        clipped = validate_media(str(self.assets), [row], time_policy='clip-at-video-end')
        self.assertEqual((clipped['status'], clipped['matched'], clipped['clampedVideos']), ('verified', 1, 1))
        self.assertEqual(clipped['cutoffLimits'], {'star/VUOQF.mp4': 31})
        outside = validate_media(str(self.assets), [{**row, 'start_seconds': 32}], time_policy='clip-at-video-end')
        self.assertEqual((outside['status'], outside['timeMismatchVideos'], outside['clampedVideos']), ('mismatch', 1, 0))
        with patch('media_validation._probe_video', return_value=(0.5, 31)):
            late_start = validate_media(str(self.assets), [row], time_policy='clip-at-video-end')
        self.assertEqual((late_start['status'], late_start['timeMismatchVideos'], late_start['clampedVideos']),
                         ('mismatch', 1, 0))

    @patch('media_validation.shutil.which', return_value=None)
    def test_generic_end_decision_is_bound_to_the_verified_annotations_and_media(self, _probe):
        video = self.write_media('assets/camera/clip.mp4', duration=7)
        rows = [reference('camera/clip.mp4', duration=9)]
        digest = 'a' * 64
        def inspect(approved='', inventory=digest):
            return validate_media(str(self.assets), rows, inventory_digest=inventory, approved_key=approved)
        strict = inspect()
        key = strict['timingReviewKey']
        self.assertEqual(strict['status'], 'mismatch')
        self.assertEqual(inspect('f' * 64)['status'], 'mismatch')
        self.assertEqual(inspect(key, 'b' * 64)['status'], 'mismatch')
        approved = inspect(key)
        self.assertEqual(approved['status'], 'verified')
        self.assertEqual(approved['cutoffLimits'], {'camera/clip.mp4': 7})
        rows[0]['latest_start_seconds'] = 8
        self.assertNotIn('timingReviewKey', inspect(key))
        rows[0].pop('latest_start_seconds')
        video.write_bytes(_mp4(6))
        self.assertEqual(inspect(key)['status'], 'mismatch')
        video.write_bytes(b'invalid media')
        self.assertNotIn('timingReviewKey', inspect(key))

    @patch('media_validation.shutil.which', return_value=None)
    def test_multiple_mismatches_show_the_affected_paths_and_block_late_starts(self, _probe):
        names = ['star/VUOQF.mp4', 'test/b.mp4', 'test/c.mp4']
        for name in names:
            self.write_media('assets/' + name, duration=31)
        rows = [reference(name, duration=33) for name in names]
        result = validate_media(str(self.assets), rows)
        self.assertEqual(result['timeMismatchVideos'], 3)
        for name in names:
            self.assertIn(name, result['detail'])
        rows[-1]['start_seconds'] = 32
        checked = validate_media(str(self.assets), rows, time_policy='clip-at-video-end')
        self.assertEqual((checked['status'], checked['uncoveredStarts'], checked['clampedVideos']), ('mismatch', 1, 2))

    @patch('media_validation.shutil.which', return_value=None)
    def test_matched_paths_are_distinguished_from_unreadable_and_short_videos(self, _probe):
        self.write_media('assets/collection/short.mp4', duration=3)
        self.write_media('assets/collection/valid.mp4')
        bad = self.write_media('assets/collection/bad.mp4')
        bad.write_bytes(b'not a video')
        rows = [reference('collection/valid.mp4'), reference('collection/short.mp4'), reference('collection/bad.mp4')]
        strict = validate_media(str(self.assets), rows)
        self.assertEqual((strict['status'], strict['matchedPaths'], strict['matched'],
                          strict['unreadableVideos'], strict['timeMismatchVideos']), ('mismatch', 3, 1, 1, 1))
        self.assertIn('bad.mp4', strict['detail'])
        self.assertIn('short.mp4', strict['detail'])
        clipped = validate_media(str(self.assets), rows, time_policy='clip-at-video-end')
        self.assertEqual((clipped['status'], clipped['matchedPaths'], clipped['matched'],
                          clipped['unreadableVideos'], clipped['timeMismatchVideos'], clipped['clampedVideos']),
                         ('incomplete', 3, 2, 1, 0, 1))
        missing = validate_media(str(self.assets), [*rows, reference('collection/missing.mp4')], time_policy='clip-at-video-end')
        self.assertEqual((missing['status'], missing['matchedPaths'], missing['matched'], missing['clampedVideos']),
                         ('missing', 3, 0, 0))

    @patch('media_validation.shutil.which', return_value=None)
    def test_two_complete_paths_are_ambiguous_and_id_only_split_is_rejected(self, _probe):
        self.write_media('assets/first/a.mp4')
        self.write_media('assets/second/a.mp4')
        self.write_media('assets/third/b.mp4')
        self.assertEqual(validate_media(str(self.assets), [reference('a.mp4')])['status'], 'ambiguous')
        rows = [reference(None, identity='a'), reference(None, identity='b')]
        self.assertEqual(validate_media(str(self.assets), rows)['status'], 'missing')

    @patch('media_validation.shutil.which', return_value=None)
    def test_managed_resource_view_cannot_follow_file_outside_assets(self, _probe):
        outside = self.write_media('outside/a.mp4')
        allowed = self.write_media('assets/.research-resource-cache/files/opaque')
        view = self.assets / '.research-resource-cache' / 'view-fixture'
        view.mkdir()
        try:
            (view / 'a.mp4').symlink_to(outside)
            (view / 'b.mp4').symlink_to(allowed)
        except OSError as error:
            self.skipTest(f'Symbolic links unavailable: {error}')
        self.assertEqual(validate_media(str(self.assets), [reference('a.mp4')])['status'], 'missing')
        self.assertEqual(validate_media(str(view), [reference('b.mp4')], exact_root=True,
                                        scope=str(self.assets))['status'], 'verified')

    def test_broken_media_never_becomes_a_binding(self):
        bad = self.write_media('assets/a.mp4')
        bad.write_bytes(b'not a video')
        self.assertEqual(validate_media(str(self.assets), [reference('a.mp4')])['status'], 'incomplete')

    @patch('media_validation.shutil.which', return_value=None)
    def test_single_video_binding_preserves_the_file_and_checks_case_and_folder(self, _probe):
        path = self.write_media('assets/collection/a.mp4')
        result = validate_media(str(path), [reference('collection/a.mp4')], exact_root=True, scope=str(self.assets))
        self.assertEqual((result['status'], result['shape'], result['path']), ('verified', 'file', str(path)))
        self.assertEqual(validate_media(str(path), [reference('other/a.mp4')], exact_root=True,
                                        scope=str(self.assets))['status'], 'missing')

    def test_explicit_file_must_stay_in_configured_scope(self):
        outside = self.write_media('outside/a.mp4')
        result = validate_media(str(outside), [reference('a.mp4')], exact_root=True, scope=str(self.assets))
        self.assertEqual(result['status'], 'incomplete')

    def test_remote_helper_emits_machine_readable_result(self):
        helper = self.workspace / 'trusted-helper.py'
        helper.write_text(media_probe_source(), encoding='utf-8')
        request = self.workspace / 'request.json'
        request.write_text(json.dumps({'root': str(self.assets), 'references': [reference('missing.mp4')],
                                       'timeout': 5}), encoding='utf-8')
        process = subprocess.run([sys.executable, '-I', '-B', str(helper), str(request)],
                                 capture_output=True, encoding='utf-8', check=True)
        self.assertTrue(process.stdout.startswith(MEDIA_PROBE_RESULT))
        self.assertEqual(json.loads(process.stdout[len(MEDIA_PROBE_RESULT):])['status'], 'missing')

    def test_remote_helper_transmits_cutoff_limits_as_individual_lines(self):
        self.write_media('assets/star/VUOQF.mp4', duration=31)
        helper = self.workspace / 'trusted-helper.py'
        helper.write_text(media_probe_source(), encoding='utf-8')
        request = self.workspace / 'request.json'
        request.write_text(json.dumps({'root': str(self.assets), 'references': [reference('star/VUOQF.mp4', duration=33)],
                                       'timeout': 5, 'time_policy': 'clip-at-video-end'}), encoding='utf-8')
        process = subprocess.run([sys.executable, '-I', '-B', str(helper), str(request)],
                                 capture_output=True, encoding='utf-8', check=True)
        cutoff, summary = process.stdout.splitlines()
        self.assertTrue(cutoff.startswith(MEDIA_PROBE_CUTOFF))
        self.assertEqual(json.loads(cutoff[len(MEDIA_PROBE_CUTOFF):]), ['star/VUOQF.mp4', 31])
        self.assertTrue(summary.startswith(MEDIA_PROBE_RESULT))
        fields = json.loads(summary[len(MEDIA_PROBE_RESULT):])
        self.assertEqual((fields['status'], fields['clampedVideos']), ('verified', 1))
        self.assertNotIn('cutoffLimits', fields)


if __name__ == '__main__':
    unittest.main()
