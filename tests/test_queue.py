"""Queue, diagnostics and hardware tests. No external render commands are executed."""
import hashlib
import io
import json
from pathlib import Path
import tempfile
import unittest
import urllib.error
from unittest import mock
from PIL import Image
from dualrender import core, diagnostics

class QueueTests(unittest.TestCase):

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.c = core.Coordinator(self.root)

    def add(self, label, span='1-2'):
        return self.c.prepare(driver='command', template='never execute', span=span, project=label, enqueue=True)

    def complete(self, count):
        task = self.c.claim('node', 'pc', 'ok', dict(gpu='GPU', vram='1/8 GiB'))
        image = io.BytesIO()
        Image.new('RGB', (8, 8), 'green').save(image, format='PNG')
        data = image.getvalue()
        for fid, _ in task['frames'][:count]:
            self.c.upload('node', task['job'], task['lease'], fid, hashlib.sha256(data).hexdigest(), data, 3)
        return task

    def test_reorder_restart_and_resume(self):
        a, b, c = (self.add('A'), self.add('B'), self.add('C'))
        self.c.edit_queue(b, 'up')
        self.c.edit_queue(c, 'remove')
        self.assertEqual([r[2] for r in self.c.history()], ['B', 'A', 'C'])
        self.c = core.Coordinator(self.root)
        self.assertEqual(self.c.order, [b, a])
        self.assertIsNone(self.c.state)
        self.c.advance_queue(True)
        self.assertEqual(self.c.state['job'], b)
        first = self.complete(1)
        row = self.c.status()['workers'][0]
        self.assertEqual(row['hardware']['gpu'], 'GPU')
        self.assertEqual(row['batch_eta'], 3)
        self.c = core.Coordinator(self.root)
        self.assertEqual(self.c.status()['mode'], 'paused')
        self.assertFalse(self.c.queue_running)
        self.assertEqual(self.c.status()['done'], 1)
        self.assertEqual(self.c.order, [a])
        self.c.advance_queue(True)
        task = self.complete(1)
        self.assertEqual(task['frames'][0][0], 2)
        self.c.advance_queue()
        self.assertEqual(self.c.state['job'], a)
        self.assertEqual(self.c.status()['mode'], 'running')
        self.complete(2)
        self.c.advance_queue()
        self.assertFalse(self.c.queue_running)
        self.assertEqual(self.c.status()['mode'], 'complete')
        self.c.activate(b)
        self.assertEqual(self.c.status()['done'], 2)
        self.c.edit_queue(c, 'add')
        self.assertEqual(self.c.order, [c])

    def test_resume_archived_missing_frame(self):
        job = self.add('Archived')
        self.c.activate(job)
        self.c.mode('running')
        task = self.complete(1)
        self.c.mode('paused')
        with self.assertRaises(ValueError):
            self.c.archive()
        self.c.release('node', job, task['lease'], 'paused')
        self.c.archive()
        self.c.activate(job)
        self.assertEqual(self.c.status()['done'], 1)
        self.c.images(1).unlink()
        self.c.archive()
        self.c.activate(job)
        self.assertEqual(self.c.status()['done'], 0)
        self.assertEqual(self.c.status()['mode'], 'paused')

    def test_corruption_does_not_overwrite(self):
        a, b = (self.add('OK'), self.add('Broken'))
        self.c.advance_queue(True)
        self.complete(2)
        (self.root / 'jobs' / b / 'assets' / 'job.json').write_text('changed')
        with self.assertRaisesRegex(ValueError, 'assets verification failed'):
            self.c.advance_queue()
        self.assertFalse(self.c.queue_running)
        self.assertEqual(self.c.state['job'], a)
        self.assertEqual(self.c.order, [b])
        self.assertEqual(core.read(self.c.snapshotfile)['job'], a)

    def test_atomic_order_error(self):
        a = self.add('one')
        with mock.patch.object(core, 'atomic_json', side_effect=OSError('disk')):
            with self.assertRaises(OSError):
                self.c.edit_queue(a, 'remove')
        self.assertEqual(self.c.order, [a])
        self.assertEqual(core.Coordinator(self.root).order, [a])
        with self.assertRaises(ValueError):
            self.c.activate('../invalid')

    def test_pause_prevents_auto_next(self):
        a, b = (self.add('first'), self.add('second'))
        self.c.advance_queue(True)
        self.complete(2)
        self.c.mode('paused')
        self.c.advance_queue()
        self.assertEqual(self.c.state['job'], a)
        self.assertEqual(self.c.order, [b])
        self.assertFalse(self.c.queue_running)

    def test_transfer_and_report(self):
        srv = core.start_server(self.c, '127.0.0.1', 0)
        self.addCleanup(srv.server_close)
        self.addCleanup(srv.shutdown)
        client = core.Client(f'http://127.0.0.1:{srv.server_port}', self.c.token)
        self.add('private project')
        previous = self.c.status()
        test = diagnostics.transfer_test(client)
        self.assertEqual(previous, self.c.status())
        self.assertTrue(test['sha256_ok'])
        self.assertGreater(test['download_mib_s'], 0)
        self.assertGreater(test['upload_mib_s'], 0)
        with self.assertRaises(urllib.error.HTTPError):
            diagnostics.transfer_test(core.Client(client.url, 'invalid'))
        req = urllib.request.Request(client.url + '/api/check/file', method='PUT', data=b'x' * diagnostics.SIZE, headers={'X-DR-Key': self.c.token, 'X-DR-SHA256': 'bad'})
        with self.assertRaises(urllib.error.HTTPError) as ctx:
            client.net.open(req, timeout=4)
        self.assertEqual(ctx.exception.code, 409)
        st = self.c.status()
        st.update(template='private', results=str(self.root), workers=[dict(node='private', name='private', detail=self.c.token, hardware=dict(gpu='RX', key=self.c.token))])
        report = json.dumps(diagnostics.report('worker', dict(gpu='RTX', key=self.c.token), st, test))
        self.assertIn('RTX', report)
        self.assertIn('RX', report)
        for item in (self.c.token, 'private', self.root.name, client.url):
            self.assertNotIn(item, report)
