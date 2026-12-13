import hashlib
import posixpath
import stat
import tempfile
import threading
import time
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from asset_reuse import AssetReuseError
from dataset_transfer import DatasetTransferError
from remote_assets import scan_remote_assets
from resource_cache import _file_key, stage_resolved_resources
from test_guided_dataset_preparation import FakeSFTP


class ResourceSFTP(FakeSFTP):
    def __init__(self, root):
        super().__init__(root)
        self.links = {}

    def normalize(self, name):
        if name == '.':
            name = '/home/researcher'
        while name in self.links:
            name = self.links[name]
        return super().normalize(name)

    def lstat(self, name):
        if name in self.links:
            return SimpleNamespace(st_mode=stat.S_IFLNK | 0o777, st_size=len(self.links[name]), st_uid=1000,
                                   filename=posixpath.basename(name))
        return super().lstat(name)

    def symlink(self, target, path):
        self.path(path).touch(exist_ok=False)
        self.links[path] = target

    def rename(self, source, target):
        super().rename(source, target)
        for path in tuple(self.links):
            if path.startswith(source + '/'):
                self.links[target + path[len(source):]] = self.links.pop(path)

    def remove(self, name):
        super().remove(name)
        self.links.pop(name, None)


class ResourceCacheTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory(prefix='.resource-cache-test-', dir=Path.cwd())
        self.addCleanup(temporary.cleanup)
        self.sftp = ResourceSFTP(Path(temporary.name))
        for path in ('/code/task-one', '/code/task-two', '/home/researcher', '/assets'):
            self.sftp.path(path).mkdir(parents=True)
        self.downloads = []
        self.payloads = {}

    def data(self, source, path, body, *, git=False):
        self.payloads[source] = body
        result = {'source': source, 'path': path, 'size': len(body)}
        if git:
            prefix = f'blob {len(body)}\0'.encode('ascii')
            result['gitSha'] = hashlib.sha1(prefix + body).hexdigest()
        else:
            result['sha256'] = hashlib.sha256(body).hexdigest()
        return result

    def stage(self, item, sftp, directory, _emit, _stop, _deadline):
        self.assertTrue(item['resourceFile'])
        self.downloads.append(item['path'])
        target = posixpath.join(directory, item['name'])
        try:
            payload = self.payloads[item['source']]
        except KeyError:
            raise DatasetTransferError('upstream failed') from None
        sftp.path(target).write_bytes(payload)
        return target

    def prepare(self, resource, task='task-one', **options):
        return self.prepare_batch([resource], task, **options)[0]

    def prepare_batch(self, resources, task='task-one', *, asset_root='/assets', project_dir=None,
                      emit=lambda _: None, **options):
        return stage_resolved_resources(self.sftp, resources, project_dir or '/code/' + task, stage_file=self.stage,
                                        emit=emit, stop=threading.Event(), deadline=time.monotonic() + 10,
                                        asset_root=asset_root, **options)

    def test_archive_log_reports_actual_cached_file_on_download_and_reuse(self):
        file = self.data('https://example.com/src_videos.tar.partac', 'src_videos.tar.partac', b'archive part')
        resource = {'id': 'videos', 'kind': 'video', 'provider': 'https', 'archive': 'tar', 'files': [file]}
        cache = '/assets/.research-resource-cache/files/'
        path = cache + _file_key(file)
        events = []

        self.prepare(resource, emit=events.append)
        self.prepare(resource, 'task-two', emit=events.append)

        messages = [event['message'] for event in events]
        self.assertIn(cache.rstrip('/'), messages[0])
        self.assertTrue(any(file['path'] in message and path in message and '已保存' in message for message in messages))
        self.assertTrue(any(file['path'] in message and path in message and '复用' in message for message in messages))
        self.assertTrue(any('归档文件已就绪' in message for message in messages))
        self.assertEqual(self.downloads, [file['path']])

    def test_verified_files_resume_after_failure_and_share_across_tasks(self):
        raw = 'https://raw.githubusercontent.com/owner/repo/' + 'a' * 40 + '/'
        initializer = self.data(raw + '__init__.py', '__init__.py', b'', git=True)
        score = self.data(raw + 'scripts/score.py', 'scripts/score.py', b'print(1)\n', git=True)
        config = self.data(raw + 'config.json', 'config.json', b'{"title":"source"}', git=True)
        payload = self.payloads.pop(config['source'])
        resource = {'id': 'scorer', 'kind': 'scorer', 'provider': 'github', 'revision': 'a' * 40,
                    'repoId': 'owner/repo', 'files': [initializer, score, config]}

        with self.assertRaisesRegex(AssetReuseError, 'upstream failed'):
            self.prepare(resource)
        self.assertEqual(self.downloads, ['scripts/score.py', 'config.json'])
        private = self.sftp.path('/assets/.research-resource-cache')
        self.assertFalse(any(path.name.startswith(('.incoming-', '.view-')) for path in private.rglob('*')))
        self.assertFalse(any(path.name.startswith('view-') for path in private.iterdir()))

        self.payloads[config['source']] = payload
        ready = self.prepare(resource, 'task-two')
        self.assertEqual(self.downloads, ['scripts/score.py', 'config.json', 'config.json'])
        self.assertEqual((ready['reusedFiles'], ready['downloadedFiles']), (2, 1))
        self.assertEqual(ready['revision'], 'a' * 40)
        for file, item in zip(ready['files'], resource['files']):
            canonical = self.sftp.normalize(file['serverPath'])
            self.assertEqual(canonical, file['serverPath'])
            self.assertEqual(self.sftp.path(canonical).read_bytes(), self.payloads[item['source']])
        self.assertEqual(self.prepare(resource)['path'], ready['path'])
        self.assertEqual(len(self.downloads), 3)

    def test_matches_exact_hf_video_and_labeled_asset_bytes(self):
        commit = 'c' * 40
        prefix = '/home/researcher/.cache/huggingface/hub/datasets--org--repo'
        file = self.data('https://huggingface.co/datasets/org/repo/resolve/' + commit + '/root/video.mp4',
                         'root/video.mp4', b'verified video')
        blob = prefix + '/blobs/' + file['sha256']
        self.sftp.path(blob).parent.mkdir(parents=True)
        self.sftp.path(blob).write_bytes(b'verified video')
        local = prefix + '/snapshots/' + commit + '/root/video.mp4'
        self.sftp.path(local).parent.mkdir(parents=True)
        self.sftp.symlink(blob, local)
        resource = {'id': 'source-video', 'kind': 'video', 'provider': 'huggingface', 'repoId': 'org/repo',
                    'revision': commit, 'files': [file]}
        with patch('resource_cache.scan_remote_assets', side_effect=AssertionError('HF cache was already complete')):
            item = self.prepare(resource)
        self.assertEqual(self.sftp.normalize(item['files'][0]['serverPath']), blob)
        self.assertEqual(item['reusedFiles'], 1)

        source = 'https://example.com/annotations.json'
        metadata = self.data(source, 'annotations.json', b'{"official":true}')
        self.sftp.path('/assets/annotations.json').write_bytes(b'{"different":123}')
        asset = {'id': 'annotations', 'kind': 'dataset', 'provider': 'https', 'files': [metadata]}
        downloaded = self.prepare(asset)
        self.assertEqual(downloaded['downloadedFiles'], 1)
        self.assertEqual(self.downloads, ['annotations.json'])
        self.assertEqual(self.sftp.path('/assets/annotations.json').read_bytes(), b'{"different":123}')

    def test_rejects_traversal_before_writing_and_preserves_modified_view(self):
        file = self.data('https://example.com/file.py', 'score.py', b'1\n')
        resource = {'id': 'score', 'kind': 'scorer', 'provider': 'https', 'files': [file]}
        with self.assertRaisesRegex(AssetReuseError, '相对路径'):
            self.prepare(dict(resource, files=[dict(file, path='../score.py')]))
        self.assertFalse(self.sftp.path('/assets/.research-resource-cache').exists())

        first = self.prepare(resource)
        extra = self.sftp.path(first['path']) / 'other.py'
        extra.write_bytes(b'old record')
        changed = self.prepare(resource)
        self.assertNotEqual(changed['path'], first['path'])
        self.assertTrue(extra.exists())
        self.assertEqual(changed['reusedFiles'], 1)
        self.assertEqual(self.downloads, ['score.py'])

    def test_large_scoped_file_uses_the_trusted_remote_hash_callback(self):
        file = self.data('https://example.com/official.mp4', 'official.mp4', b'existing video')
        local = self.sftp.path('/assets/official.mp4')
        local.write_bytes(b'existing video')
        resource = {'id': 'video', 'kind': 'video', 'provider': 'https', 'files': [file]}
        checked = []

        def verify(path, item, _stop, _deadline):
            checked.append(path)
            return hashlib.sha256(self.sftp.path(path).read_bytes()).hexdigest() == item['sha256']

        with (patch('resource_cache._MAX_REMOTE_HASH', 8),
              patch('resource_cache.scan_remote_assets', side_effect=AssertionError('direct match was already verified'))):
            ready = self.prepare(resource, verify_large=verify)
        self.assertEqual(checked, ['/assets/official.mp4'])
        self.assertEqual(ready['reusedFiles'], 1)
        self.assertEqual(self.downloads, [])

    def test_nested_models_and_datasets_share_one_scan_and_verify_before_reuse(self):
        source = 'https://example.com/'
        video = self.data(source + 'clips.tar.partaa', 'archive/clips.tar.partaa', b'correct archive part')
        shard = self.data(source + 'model.safetensors', 'weights/model.safetensors', b'correct weight shard')
        config = self.data(source + 'config.json', 'config.json', b'{"model": "correct"}', git=True)
        expected = {
            '/assets/imported/bench/december/archive/clips.tar.partaa': video,
            '/assets/quantized/december/outputs/weights/model.safetensors': shard,
            '/assets/quantized/december/outputs/config.json': config,
        }
        for path, entry in expected.items():
            target = self.sftp.path(path)
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(self.payloads[entry['source']])
        wrong = '/assets/archive/clips.tar.partaa'
        self.sftp.path(wrong).parent.mkdir()
        self.sftp.path(wrong).write_bytes(b'x' * video['size'])
        outside = '/home/researcher/model.safetensors'
        self.sftp.path(outside).write_bytes(self.payloads[shard['source']])
        self.sftp.symlink(outside, '/assets/model.safetensors')

        checked = []

        def verify(path, item, _stop, _deadline):
            checked.append(path)
            contents = self.sftp.path(path).read_bytes()
            self.assertEqual(len(contents), item['size'])
            if item.get('gitSha'):
                blob = f'blob {len(contents)}\0'.encode('ascii') + contents
                return hashlib.sha1(blob).hexdigest() == item['gitSha']
            return hashlib.sha256(contents).hexdigest() == item['sha256']

        resources = [{'id': 'clips', 'kind': 'video', 'provider': 'https', 'files': [video]},
                     {'id': 'backbone', 'kind': 'model', 'provider': 'https', 'files': [shard, config]}]
        with (patch('resource_cache._MAX_REMOTE_HASH', 8),
              patch('resource_cache.scan_remote_assets', wraps=scan_remote_assets) as scan):
            results = self.prepare_batch(resources, verify_large=verify)
            scan.assert_called_once()

        self.assertEqual(set(checked), {wrong, *expected})
        self.assertEqual([(row['reusedFiles'], row['downloadedFiles']) for row in results], [(1, 0), (2, 0)])
        self.assertEqual(self.downloads, [])
        resolved = {self.sftp.normalize(file['serverPath']) for row in results for file in row['files']}
        self.assertEqual(resolved, set(expected))
        self.assertEqual(self.sftp.path(wrong).read_bytes(), b'x' * video['size'])

    def test_filename_without_digest_does_not_authorize_asset_reuse(self):
        item = self.data('https://example.com/annotations.json', 'annotations.json', b'{}')
        del item['sha256']
        existing = self.sftp.path('/assets/backup/annotations.json')
        existing.parent.mkdir()
        existing.write_bytes(b'{}')
        asset = {'id': 'notes', 'kind': 'data', 'provider': 'https', 'files': [item]}
        with patch('resource_cache.scan_remote_assets', side_effect=AssertionError('no digest to verify')):
            ready = self.prepare(asset)
        self.assertEqual(ready['downloadedFiles'], 1)
        self.assertEqual(self.downloads, ['annotations.json'])

    def test_cancelled_asset_scan_does_not_start_download(self):
        item = self.data('https://example.com/annotations.json', 'annotations.json', b'{}')
        resource = {'id': 'notes', 'kind': 'data', 'provider': 'https', 'files': [item]}

        def cancel_scan(*args, **kwargs):
            kwargs['abort'].set()
            return scan_remote_assets(*args, **kwargs)

        with patch('resource_cache.scan_remote_assets', side_effect=cancel_scan):
            with self.assertRaises(InterruptedError):
                self.prepare(resource)
        self.assertEqual(self.downloads, [])

    def test_downloads_follow_asset_root_and_share_across_code_directories(self):
        annotation = self.data('https://example.com/annotation.json', 'annotation.json', b'{}')
        model = self.data('https://example.com/model.safetensors', 'model.safetensors', b'model weights')
        resources = [{'id': 'notes', 'kind': 'data', 'provider': 'https', 'files': [annotation]},
                     {'id': 'model', 'kind': 'model', 'provider': 'https', 'files': [model]}]
        self.sftp.path('/other-code/task').mkdir(parents=True)
        root = '/assets/public'
        cache = root + '/.research-resource-cache'
        first = self.prepare_batch(resources, asset_root=root)
        second = self.prepare_batch(resources, asset_root=root, project_dir='/other-code/task')
        self.assertEqual(self.downloads, ['annotation.json', 'model.safetensors'])
        self.assertEqual([record['path'] for record in first], [record['path'] for record in second])
        for entry, record in zip((annotation, model), second):
            self.assertTrue(record['path'].startswith(cache + '/'))
            self.assertEqual(record['reusedFiles'], 1)
            actual = self.sftp.normalize(record['files'][0]['serverPath'])
            self.assertEqual(actual, posixpath.join(cache, 'files', _file_key(entry)))
            self.assertEqual(self.sftp.path(actual).read_bytes(), self.payloads[entry['source']])
        self.assertFalse(self.sftp.path('/code/.research-resource-cache').exists())
        self.assertFalse(self.sftp.path('/other-code/.research-resource-cache').exists())

    def test_legacy_resource_caches_are_verified_read_only_sources(self):
        data = self.data('https://example.com/data.json', 'data.json', b'{}')
        model = self.data('https://example.com/model.safetensors', 'model.safetensors', b'correct weights')
        resources = [{'id': 'data', 'kind': 'data', 'provider': 'https', 'files': [data]},
                     {'id': 'weights', 'kind': 'model', 'provider': 'https', 'files': [model]}]
        legacy = self.prepare_batch(resources, asset_root=None)
        common_files = '/code/.research-resource-cache/files'
        task_files = '/code/task-one/.research-resource-cache/files'
        self.sftp.path(task_files).mkdir(parents=True)
        good = posixpath.join(task_files, _file_key(model) + '.verified')
        wrong = posixpath.join(common_files, _file_key(model))
        self.sftp.path(good).write_bytes(self.payloads[model['source']])
        self.sftp.path(wrong).write_bytes(b'x' * model['size'])
        self.downloads.clear()

        shared = self.prepare_batch(resources)
        self.assertEqual(self.downloads, [])
        self.assertEqual([row['reusedFiles'] for row in shared], [1, 1])
        self.assertTrue(all(row['path'].startswith('/assets/.research-resource-cache/') for row in shared))
        self.assertTrue(all(self.sftp.path(row['path']).is_dir() for row in legacy))
        self.assertEqual(self.sftp.normalize(shared[0]['files'][0]['serverPath']),
                         posixpath.join(common_files, _file_key(data)))
        self.assertEqual(self.sftp.normalize(shared[1]['files'][0]['serverPath']), good)
        self.assertEqual(self.sftp.path(wrong).read_bytes(), b'x' * model['size'])

    def test_unusable_shared_cache_does_not_write_into_code_directory(self):
        item = self.data('https://example.com/data.json', 'data.json', b'{}')
        resource = {'id': 'data', 'kind': 'data', 'provider': 'https', 'files': [item]}
        occupied = self.sftp.path('/assets/.research-resource-cache')
        occupied.write_bytes(b'preserve this file')
        with self.assertRaises(AssetReuseError):
            self.prepare(resource)
        self.assertEqual(self.downloads, [])
        self.assertEqual(occupied.read_bytes(), b'preserve this file')
        self.assertFalse(self.sftp.path('/code/.research-resource-cache').exists())


if __name__ == '__main__':
    unittest.main()
