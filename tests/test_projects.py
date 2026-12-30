import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from PIL import Image
from dualrender import core, projects, audit, automation

class ProjectTests(unittest.TestCase):

    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.d = Path(temp.name)
        self.co = core.Coordinator(self.d / 'host')
        self.p = self.d / 'Engineering.json'
        core.atomic_json(self.p, dict(format='DualRender/1', fields=dict(task_type='Command template', template='test-only', span_cmd='1-7', cmd_size='4x4')))

    def test_insert_reorder_persist(self):
        first = projects.enqueue(self.co, self.p)
        second = projects.enqueue(self.co, self.p, 'B', 1)
        self.assertEqual(second['order'], [second['job'], first['job']])
        self.assertFalse(self.co.state or self.co.queue_running or self.co.workers)
        other = core.Coordinator(self.co.root)
        self.assertEqual(other.order, second['order'])
        self.assertFalse(other.queue_running)
        with self.assertRaises(ValueError):
            projects.enqueue(self.co, self.p, 'invalid', 10)

    def test_commit_failure(self):
        first = projects.enqueue(self.co, self.p)
        with patch.object(self.co, '_save_order', side_effect=OSError('disk')):
            with self.assertRaises(OSError):
                projects.enqueue(self.co, self.p)
        self.assertEqual(self.co.order, [first['job']])
        self.assertEqual(len(list((self.co.root / 'jobs').iterdir())), 1)

    def test_running_host_denied(self):
        self.co.prepare(driver='command', template='test-only', span='1')
        self.co.mode('running')
        with self.assertRaisesRegex(ValueError, 'Pause'):
            projects.enqueue(self.co, self.p)
        self.assertFalse(self.co.order)
        self.co.mode('paused')

    def test_preflight_changes(self):
        self.co.local_blender = str(self.d / 'blender.exe')
        model = self.d / 'm.blend'
        model.write_bytes(b'v1')
        core.atomic_json(self.p, dict(format='DualRender/1', fields=dict(task_type=projects.GENERIC, model=model.name, blender='blender.exe')))
        with patch.object(projects.checks, 'preflight', side_effect=lambda *a, **kw: model.write_bytes(b'v2')):
            with self.assertRaisesRegex(ValueError, '(?i)chang'):
                projects.enqueue(self.co, self.p)
        self.assertFalse(self.co.order)
        self.co.local_blender = 'other.exe'
        with self.assertRaisesRegex(ValueError, 'mismatch'):
            projects.enqueue(self.co, self.p)

    def test_audit_categories_and_no_writes(self):
        job = projects.enqueue(self.co, self.p)['job']
        root = self.co.root / 'jobs' / job
        frames = root / 'frames'
        p = lambda i: frames / f'{i:06}.png'
        journal = core.Journal(root / 'journal.ndjson')
        for i in [1, 2, 3, 4, 5]:
            Image.new('RGB', (4, 4), 'green').save(p(i))
            if i != 5:
                digest = core.sha(p(i))
                p(i).with_suffix('.sha256').write_text(digest, 'ascii')
                journal.append(dict(e='done', fid=i, digest=digest))
        p(2).unlink()
        p(3).write_bytes(b'broken')
        Image.new('RGB', (4, 4), 'red').save(p(4))
        (root / 'assets' / 'job.json').write_text('changed', 'utf8')

        def snapshot():
            return {s: (s.stat().st_mtime_ns, core.sha(s)) for s in root.rglob('*') if s.is_file()}
        before = snapshot()
        result = audit.inspect_job(self.co.root, job, [7])
        self.assertEqual(before, snapshot())
        self.assertEqual(result['counts'], dict(verified=1, recoverable=1, missing=1, corrupt=1, conflict=1, pending=1, in_flight=1, unreadable=0))
        self.assertEqual(result['usable_frames'], 2)
        self.assertEqual(result['bad_assets'], ['job.json'])
        self.assertEqual(result['ranges']['missing'], '2')
        self.assertEqual(automation.audit_frames(job, str(self.co.root))['ranges']['pending'], '6-7')
        with self.assertRaises(ValueError):
            audit.inspect_job(self.co.root, '../test')

    def test_version_sort_binding_and_create_only(self):
        old = self.d / 'Scene-R3.9.blend'
        new = self.d / 'Scene-R3.10.blend'
        old.write_bytes(b'old')
        new.write_bytes(b'new')
        (self.d/'Other-R99.blend').write_bytes(b'unrelated')
        (self.d / 'Scene-R10.blend1').touch()
        shots = self.d / 'R3.10 - Double camera'
        shots.mkdir()
        (shots / 'film.py').write_text("raise RuntimeError('never execute')", 'utf8')
        core.atomic_json(shots / 'shots.json', [dict(seconds=2)])
        config = dict(fps=45, draft_fps=45, model_sha256=core.sha(old), profiles=dict(preview=[2, 2, 2], final=[4, 4, 4]))
        core.atomic_json(shots / 'config.json', config)
        core.atomic_json(self.p, dict(format='DualRender/1', fields=dict(task_type=projects.SHOT, model=old.name, engine=shots.name)))
        dest = self.d / 'new.json'
        r = projects.find_latest(self.p, output=dest)
        self.assertEqual(r['version'], 'R3.10')
        self.assertFalse(r['matched'] or dest.exists())
        config['model_sha256'] = core.sha(new)
        core.atomic_json(shots / 'config.json', config)
        self.assertTrue(projects.find_latest(self.p, output=dest)['created'])
        self.assertEqual(automation.inspect_preset(str(dest))['profiles']['final']['frames'], 90)
        with self.assertRaises(ValueError):
            projects.find_latest(self.p, output=dest)
