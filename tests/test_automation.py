import hashlib
import io
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
from PIL import Image
from dualrender import automation, control, core, rehearsal

class LocalAutomationTests(unittest.TestCase):

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)

    def test_late_upload_after_reassignment(self):
        c = core.Coordinator(self.root)
        c.prepare(driver='command', span='1', template='unused')
        c.mode('running')
        a = c.claim('A', 'test', '')
        c.release('A', a['job'], a['lease'], 'paused')
        b = c.claim('B', 'test', '')

        def put(node, task, color):
            buf = io.BytesIO()
            Image.new('RGB', (4, 4), color).save(buf, format='PNG')
            data = buf.getvalue()
            return c.upload(node, task['job'], task['lease'], 1, hashlib.sha256(data).hexdigest(), data, 1)
        put('B', b, 'blue')
        before = core.sha(c.images(1))
        with self.assertRaisesRegex(ValueError, 'Lease expired'):
            put('A', a, 'blue')
        with self.assertRaisesRegex(ValueError, 'mismatch'):
            put('B', b, 'red')
        self.assertTrue(put('B', b, 'blue')['already'])
        self.assertEqual(len(c.done_log), 1)
        self.assertEqual(core.sha(c.images(1)), before)

    def test_failed_rehearsal_cleans_up(self):
        with patch.object(tempfile, 'tempdir', str(self.root)), patch.object(rehearsal.lan, 'identify', side_effect=OSError('private')), patch.object(core, 'Worker', side_effect=AssertionError):
            st = rehearsal.run()
        self.assertFalse(st['passed'])
        self.assertNotIn('private', str(st))
        self.assertEqual(list(self.root.iterdir()), [])

    @unittest.skipUnless(os.name == 'nt', 'Windows credentials')
    def test_multiple_hosts_and_forbidden_calls(self):
        with patch.dict(os.environ, LOCALAPPDATA=str(self.root)):
            c = core.Coordinator(self.root / 'one')
            other = core.Coordinator(self.root / 'two')
            first = control.HostControl(c)
            self.addCleanup(first.close)
            second = control.HostControl(other)
            self.addCleanup(second.close)
            self.assertEqual(len(automation.hosts()['hosts']), 2)
            with self.assertRaisesRegex(ValueError, 'Multiple'):
                automation.schedule('fixed')
            self.assertTrue(c.smart and other.smart)
            automation.schedule('fixed', second.identity)
            self.assertTrue(c.smart and (not other.smart))
            for action in ('start', 'run', 'render', 'delete', 'exec', 'claim'):
                with self.assertRaises(ValueError):
                    control.call_one(first.identity, action)
            self.assertFalse(c.workers)

    def test_static_preset_does_not_execute_template(self):
        preset = self.root / 'test.json'
        core.atomic_json(preset, dict(format='DualRender/1', fields=dict(task_type='Command template', span_cmd='1-5', template='private-template')))
        with patch.object(core.subprocess, 'run', side_effect=AssertionError):
            data = automation.inspect_preset(str(preset))
        self.assertEqual(data['frames'], 5)
        self.assertNotIn('private-template', str(data))
