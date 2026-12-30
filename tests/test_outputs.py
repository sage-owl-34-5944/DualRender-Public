"""No real renders. Inject a 4x4 PNG directly into isolated job fixtures."""
import tempfile
import hashlib
from pathlib import Path
import unittest
from unittest.mock import patch
from types import SimpleNamespace
from PIL import Image
from dualrender import core, outputs, projects, audit, maintenance, checks

class OutputTests(unittest.TestCase):

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.home = Path(tmp.name)
        self.base = self.home / 'Independent results' / 'Sample project'
        self.co = core.Coordinator(self.home / 'db')
        self.kw = dict(driver='command', span='1', template='unused', size=(4, 4))
        self.sample = self.home / 'dummy.png'
        Image.new('RGB', (4, 4), 'blue').save(self.sample)

    def send(self):
        c = self.co
        c.mode('running')
        task = c.claim('A', 'A', '')
        data = self.sample.read_bytes()
        c.upload('A', task['job'], task['lease'], 1, hashlib.sha256(data).hexdigest(), data, 1)

    def test_custom_upload_restart_requeue_archive_and_repeat(self):
        c = self.co
        status = c.prepare(**self.kw, output_root=self.base)
        job = status['job']
        path = self.base / ('DualRender-' + job) / 'frames' / '000001.png'
        self.assertEqual(c.images(1), path)
        self.send()
        self.assertEqual(path.read_bytes(), self.sample.read_bytes())
        self.assertTrue(path.with_suffix('.sha256').is_file())
        self.assertFalse((c.jobdir() / 'frames').exists())
        self.assertEqual(audit.inspect_job(c.root)['counts']['verified'], 1)
        c = self.co = core.Coordinator(c.root)
        self.assertEqual(c.status()['done'], 1)
        c.default_output_root = str(self.home / 'elsewhere')
        self.assertEqual(c.images(1), path)
        c.requeue([1])
        self.assertTrue(list((path.parent.parent / 'history').glob('*.png')))
        self.send()
        c.archive()
        self.assertEqual(audit.inspect_job(c.root, job)['counts']['verified'], 1)
        other = c.prepare_repeat(job)
        self.assertNotEqual(other['job'], job)
        self.assertEqual(c.images(1).parent.parent.parent, self.base)
        self.assertTrue(path.is_file())

    def test_custom_queue_repair_and_cleanup(self):
        c = self.co
        job = c.prepare(**self.kw, output_root=self.base, enqueue=True)
        c = core.Coordinator(c.root)
        c.activate(job)
        c.images(1).write_bytes(b'broken')
        plan = maintenance.plan_repair(c, job)
        new = maintenance.queue_repair(c, job, plan['reference'])['job']
        self.assertTrue((self.base / ('DualRender-' + new) / 'frames').is_dir())
        self.assertNotEqual(c.images(1).parent, outputs.frames(c.root, c._job_meta(new)))
        self.assertEqual(c.images(1).read_bytes(), b'broken')

    def test_default_old_snapshot(self):
        c = self.co
        c.prepare(**self.kw)
        snap = core.read(c.snapshotfile)
        del snap['output_root']
        core.atomic_json(c.snapshotfile, snap)
        c = core.Coordinator(c.root)
        self.assertEqual(c.images(1), c.jobdir() / 'frames' / '000001.png')

    def test_missing_disk_no_fallback(self):
        c = self.co
        c.prepare(**self.kw, output_root=self.base)
        c.mode('running')
        path = c.images(1).parent
        path.rename(path.with_name('disconnected'))
        with self.assertRaisesRegex(ValueError, 'Results directory unavailable'):
            c.claim('A', 'A', '')
        self.assertEqual(c.status()['mode'], 'paused')
        self.assertFalse((c.jobdir() / 'frames').exists())
        with self.assertRaisesRegex(ValueError, 'Results directory unavailable'):
            audit.inspect_job(c.root)
        with self.assertRaisesRegex(ValueError, 'Results directory unavailable'):
            core.Coordinator(c.root)

    def test_rollback_never_removes_existing_files(self):
        c = self.co
        self.base.mkdir(parents=True)
        other = self.base / 'User file. txt'
        other.write_text('original')
        with patch.object(c, '_write_snapshot', side_effect=OSError('mock')):
            with self.assertRaises(OSError):
                c.prepare(**self.kw, output_root=self.base)
        self.assertEqual(list(self.base.iterdir()), [other])
        self.assertEqual(other.read_text(), 'original')
        self.assertFalse(c.state)
        with self.assertRaises(ValueError):
            c.prepare(**self.kw, output_root=str(other))
        with self.assertRaises(ValueError):
            c.prepare(**self.kw, output_root='relative')
        self.assertFalse(c.state)

    def test_space_split_and_shared(self):
        free = SimpleNamespace(free=150)
        with patch.object(outputs.shutil, 'disk_usage', return_value=free):
            with patch.object(outputs, 'volume', side_effect=[(1, self.home), (2, self.base)]):
                self.assertEqual(outputs.space(self.home, self.base, 100, 100), 150)
            with patch.object(outputs, 'volume', side_effect=[(1, self.home), (1, self.base)]):
                with self.assertRaisesRegex(ValueError, 'Insufficient results disk space'):
                    outputs.space(self.home, self.base, 100, 100)
            with patch.object(outputs, 'volume', side_effect=[(1, self.home), (2, self.base)]):
                with self.assertRaisesRegex(ValueError, 'Insufficient results disk space'):
                    outputs.space(self.home, self.base, 50, 200)

    def test_preset_and_override(self):
        c = self.co
        c.default_output_root = str(self.home / 'Host Default')
        preset = self.home / 'Mission .json'
        fields = dict(task_type='Command template', template='unused', span_cmd='1')
        core.atomic_json(preset, dict(format='DualRender/1', fields=fields))
        host = projects.enqueue(c, preset)
        self.assertEqual(Path(host['result_directory']).parent.parent, self.home / 'Host Default')
        fields['output_root'] = 'Relative Contents'
        core.atomic_json(preset, dict(format='DualRender/1', fields=fields))
        supplied = projects.enqueue(c, preset)
        self.assertEqual(Path(supplied['result_directory']).parent.parent, self.home / 'Relative Contents')
        other = projects.enqueue(c, preset, output_root=self.base)
        self.assertEqual(Path(other['result_directory']).parent.parent, self.base)
        self.assertFalse(c.state or c.workers)
