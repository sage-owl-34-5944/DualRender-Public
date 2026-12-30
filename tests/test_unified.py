import unittest, tempfile
from pathlib import Path
from unittest.mock import patch
from dualrender import storage, core, projects, outputs

class WorkspaceTests(unittest.TestCase):

    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name) / 'Double test'

    def test_three_paths(self):
        w = storage.provision(self.root)
        self.assertEqual(set(self.root.iterdir()), {w.results, w.cache, w.records})
        self.assertEqual(w, storage.provision(w.root))
        self.assertTrue(all((d.parent == self.root for d in w[1:])))

    def test_single_default_preserves_siblings(self):
        w = storage.provision(self.root)
        for d in w[1:]:
            (d / 'keep').write_text('original')
        worker = core.Worker(None, w.cache, None, report=lambda _: None)
        worker.workspace.begin('example')
        worker._clear_workspace()
        self.assertTrue(all(((d / 'keep').read_text() == 'original' for d in w[1:])))

    def test_refuse_file_collision(self):
        self.root.mkdir()
        p = self.root / 'Results'
        p.write_text('mine')
        with self.assertRaises(ValueError):
            storage.provision(self.root)
        self.assertEqual(p.read_text(), 'mine')
        self.assertEqual(list(self.root.iterdir()), [p])

    def test_no_c_subfolder(self):
        from os import name
        if name == 'nt':
            with self.assertRaisesRegex(ValueError, 'C drive'):
                storage.provision('c:/')
        with patch.object(storage, 'on_c', side_effect=lambda p: Path(p).name == 'Cache'):
            with self.assertRaises(ValueError):
                storage.provision(self.root)
        self.assertFalse(self.root.exists())

    def test_preset_and_cli_cannot_move_output(self):
        w = storage.provision(self.root)
        co = core.Coordinator(w.records)
        co.workspace_root = str(w.root)
        co.default_output_root = str(w.results)
        preset = w.records / 'old.json'
        core.atomic_json(preset, dict(format='DualRender/1', fields=dict(task_type='Command template', template='INERT', span_cmd='1-2', cmd_size='4x4', output_root='C:/stale')))
        r = projects.enqueue(co, preset)
        self.assertEqual(Path(r['result_directory']).parent.parent, w.results)
        with self.assertRaisesRegex(ValueError, 'Workspace'):
            projects.enqueue(co, preset, output_root=str(w.cache))
        self.assertEqual(co.order, [r['job']])
        self.assertFalse(co.queue_running or co.workers or co.state)

    def test_existing_data_never_moved(self):
        w = storage.provision(self.root)
        old = w.results / 'sample.png'
        old.write_bytes(b'test')
        other = storage.provision(self.root.parent / 'other')
        self.assertTrue(old.exists())
        self.assertFalse(list(other.results.iterdir()))
