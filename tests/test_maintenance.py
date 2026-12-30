"""Synthetic files only. No worker, renderer, or real project is started."""
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
from PIL import Image
from dualrender import core, maintenance

class MaintenanceTests(unittest.TestCase):

    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.c = core.Coordinator(self.root)
        self.jobs = [self.c.prepare(driver='command', template='test', span='1-6', enqueue=True) for _ in range(4)]

    def damaged_job(self):
        job = self.jobs[0]
        root = self.root / 'jobs' / job
        log = core.Journal(root / 'journal.ndjson')
        for i in (1, 2, 3, 4, 5):
            p = root / 'frames' / f'{i:06}.png'
            Image.new('RGB', (3, 3), 'green').save(p)
            if i != 5:
                h = core.sha(p)
                p.with_suffix('.sha256').write_text(h, 'ascii')
                log.append(dict(e='done', fid=i, digest=h))
            if i == 2:
                p.unlink()
            if i == 3:
                p.write_bytes(b'damaged')
            if i == 4:
                Image.new('RGB', (3, 3), 'red').save(p)
        return job

    def test_repair_keeps_source_and_pauses(self):
        job = self.damaged_job()
        src = self.root / 'jobs' / job
        files = lambda: {p: core.sha(p) for p in src.rglob('*') if p.is_file()}
        before = files()
        plan = maintenance.plan_repair(self.c, job)
        self.assertEqual(plan['selection'], dict(missing='2', corrupt='3', conflict='4'))
        self.assertEqual(self.c.order, self.jobs)
        item = maintenance.queue_repair(self.c, job, plan['reference'])
        snap = self.c._job_meta(item['job'])
        self.assertEqual([r['id'] for r in snap['frames']], [2, 3, 4])
        self.assertEqual(snap['repair_source'], job)
        self.assertEqual(snap['mode'], 'paused')
        self.assertFalse(self.c.state or self.c.queue_running or self.c.workers)
        self.assertEqual(before, files())
        with self.assertRaisesRegex(ValueError, 'already queued'):
            maintenance.queue_repair(self.c, job, plan['reference'])
        self.assertEqual(core.Coordinator(self.root).order, self.jobs + [item['job']])

    def test_changed_report_blocks_add(self):
        job = self.damaged_job()
        plan = maintenance.plan_repair(self.c, job)
        p = self.root / 'jobs' / job / 'frames' / '000002.png'
        Image.new('RGB', (3, 3), 'green').save(p)
        with self.assertRaisesRegex(ValueError, 'changed'):
            maintenance.queue_repair(self.c, job, plan['reference'])
        self.assertEqual(self.c.order, self.jobs)

    def test_no_repair_for_pending_frames(self):
        plan = maintenance.plan_repair(self.c, self.jobs[0])
        self.assertEqual(plan['count'], 0)
        self.assertFalse(plan['can_queue'])

    def test_batch_undo_and_order(self):
        a, b, c, d = self.jobs
        self.assertEqual(self.c.batch_edit('move', [d, b], 1)['order'], [b, d, a, c])
        self.assertEqual(self.c.batch_edit('remove', [b, c])['order'], [d, a])
        self.assertEqual(self.c.batch_edit('undo')['order'], [b, d, a, c])
        self.assertEqual(self.c.batch_edit('undo')['order'], self.jobs)
        self.assertEqual(core.Coordinator(self.root).order, self.jobs)
        with self.assertRaises(ValueError):
            self.c.batch_edit('undo')
        with self.assertRaises(ValueError):
            self.c.batch_edit('remove', [a, a])
        self.assertEqual(self.c.order, self.jobs)

    def test_bad_assets_and_rollback(self):
        job = self.damaged_job()
        plan = maintenance.plan_repair(self.c, job)
        with patch.object(self.c, '_save_order', side_effect=OSError('disk')):
            with self.assertRaises(OSError):
                maintenance.queue_repair(self.c, job, plan['reference'])
        self.assertEqual(self.c.order, self.jobs)
        self.assertEqual(len(list((self.root / 'jobs').iterdir())), 4)
        (self.root / 'jobs' / job / 'assets' / 'job.json').write_text('altered', 'utf8')
        self.assertFalse(maintenance.plan_repair(self.c, job)['can_queue'])

    def test_fail_edit_does_not_break_undo(self):
        self.c.batch_edit('remove', self.jobs[:2])
        with patch.object(self.c, '_save_order', side_effect=OSError('disk')):
            with self.assertRaises(OSError):
                self.c.batch_edit('undo')
        self.assertEqual(self.c.order, self.jobs[2:])
        self.assertEqual(self.c.batch_edit('undo')['order'], self.jobs)
        self.c.batch_edit('move', [self.jobs[2]], 1)
        self.c.activate(self.jobs[0])
        with self.assertRaises(ValueError):
            self.c.batch_edit('undo')
