"""Frame lifecycle over authenticated loopback using tiny synthetic PNGs only."""
import contextlib, hashlib, io, tempfile, unittest, zipfile
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch
from PIL import Image
from dualrender import core
from dualrender.workspace import Workspace


def command_child(fn):
    def start(*args, **kwargs):
        proc = fn(*args, **kwargs)
        proc.wait = lambda: proc.returncode
        proc.interrupt = lambda: None
        return contextlib.nullcontext(proc)
    return start

class DisposableTests(unittest.TestCase):

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.scratch = self.root / 'Subordinate temporary'
        self.logs = []
        buf = io.BytesIO()
        Image.new('RGB', (8, 8), 'red').save(buf, format='PNG')
        self.raw = buf.getvalue()
        self.co = core.Coordinator(self.root / 'Host')
        self.co.prepare(driver='command', template='INERT', span='1-2', fps=1, size=[8, 8], chunk=2)
        self.co.mode('running')
        server = core.start_server(self.co, '127.0.0.1', 0)
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        self.c = core.Client(f'http://127.0.0.1:{server.server_port}', self.co.token)
        self.w = core.Worker(self.c, self.scratch, None, node='node1', report=self.logs.append)
        self.addCleanup(self.w._clear_workspace)
        self.t = self.c.json('/api/claim', self.w.info())
        self.created = []

    def fake_command(self, cmd, cwd, **options):
        if self.created:
            self.assertFalse(self.created[0].exists())
            self.assertEqual(self.co.images(1).read_bytes(), self.raw)
        img = Path(cwd) / 'tmp.png'
        img.write_bytes(self.raw)
        self.created.append(img.with_name(f'{len(self.created) + 1:06d}.png'))
        return SimpleNamespace(returncode=0)

    def run_fake(self):
        with patch.object(core.children, 'Child', side_effect=command_child(self.fake_command)):
            self.w.run_task(self.t)
        self.assertEqual(list(self.scratch.iterdir()), [], self.logs)

    def test_ack_before_delete_and_immediate_delete(self):
        original = self.c.put

        def put(fid, node, job, lease, p, dur):
            self.assertTrue(p.exists())
            result = original(fid, node, job, lease, p, dur)
            self.assertTrue(p.exists())
            self.assertEqual(self.co.images(fid).read_bytes(), p.read_bytes())
            self.assertEqual(self.co.images(fid).with_suffix('.sha256').read_text(), core.sha(p))
            return result
        with patch.object(self.c, 'put', side_effect=put):
            self.run_fake()
        self.assertEqual(self.co.status()['done'], 2)

    def test_lost_ack_retries_existing_bytes(self):
        original = self.c.put
        calls = []

        def put(fid, node, job, lease, p, dur):
            calls.append(fid)
            self.assertEqual(p.read_bytes(), self.raw)
            result = original(fid, node, job, lease, p, dur)
            if len(calls) == 1:
                raise TimeoutError()
            if len(calls) == 2:
                self.assertTrue(result['already'])
            return result
        with patch.object(self.c, 'put', side_effect=put), patch.object(self.w._lease_lost, 'wait'):
            self.run_fake()
        self.assertEqual(calls, [1, 1, 2])
        self.assertEqual(self.co.status()['done'], 2)

    def test_rejection_releases_unconfirmed_frames(self):
        with patch.object(self.c, 'put', return_value={'ok': False}):
            self.run_fake()
        self.assertEqual(len(self.created), 1)
        self.assertEqual(self.co.status()['pending'], 2)
        self.assertEqual(self.co.status()['done'], 0)

    def test_partial_batch_pause(self):
        self.co.mode('paused')
        self.run_fake()
        self.assertEqual(self.co.status()['done'], 1)
        self.assertEqual(self.co.status()['pending'], 1)
        self.assertEqual(self.co.images(1).read_bytes(), self.raw)

    def test_fail_cleanup_does_not_delete_neighbor(self):
        sentinel = self.scratch / 'personal.png'
        sentinel.write_bytes(self.raw)

        def crash(*a, **kw):
            (Path(kw['cwd']) / 'part.png').write_bytes(self.raw)
            raise RuntimeError('synthetic')
        with patch.object(core.children, 'Child', side_effect=command_child(crash)), self.assertRaises(RuntimeError):
            self.w.run_task(self.t)
        self.assertEqual(list(self.scratch.iterdir()), [sentinel])
        self.assertEqual(self.co.status()['pending'], 2)

    def test_shot_and_generic_stream(self):
        for driver in ('shot', 'frames'):
            t = dict(self.t, driver=driver, layout=driver, profile='preview')
            if driver == 'shot':
                t.update(frames=[[1, 1, 0, 1], [2, 2, 0, 1]], assets={'model.blend': {'sha': '0' * 64, 'size': 5}})

            def emit():
                out = self.w.cache / 'project' / 'chunks' / t['lease']
                for i in (1, 2):
                    p = out / f'{i:02d}' / '00000.png' if driver == 'shot' else out / f'{i:06d}.png'
                    p.parent.mkdir(exist_ok=True)
                    p.write_bytes(self.raw)
                    yield f'IMAGE {p}\n'
                    self.assertFalse(p.exists())
                    if driver == 'frames':
                        self.assertTrue(p.with_suffix('.ack').exists())
            proc = SimpleNamespace(stdout=emit(), wait=lambda: 0)
            with patch.object(core.children, 'Child', return_value=contextlib.nullcontext(proc)), patch.object(self.w, 'fetch_asset'), patch.object(self.c, 'put', return_value={'ok': True}) as send:
                self.w.run_task(t)
                self.assertEqual(send.call_count, 2)
            self.assertEqual(list(self.scratch.iterdir()), [])

    def test_portable_engine_temporary_installed_untouched(self):
        existing = self.root / 'installed.exe'
        existing.write_bytes(b'keep')
        self.w.cache = self.w.workspace.begin('test')
        sha = hashlib.sha256(b'fake').hexdigest()

        def download(path, dest, meta):
            dest.parent.mkdir(parents=True, exist_ok=True)
            with zipfile.ZipFile(dest, 'w') as z:
                z.writestr('blender.exe', b'fake')
        with patch.object(self.c, 'download', side_effect=download), patch.object(self.c, 'json', return_value=dict(engine_sha=sha)), patch.object(core, 'version', return_value='inert'):
            exe = self.w.ensure_engine(dict(engine_sha=sha, engine='inert'))
            self.assertTrue(exe.is_file())
            self.assertFalse(list(self.scratch.rglob('*.zip')))
        self.w._clear_workspace()
        self.assertEqual(list(self.scratch.iterdir()), [])
        self.assertEqual(existing.read_bytes(), b'keep')

    def test_crash_sweep_keeps_live_and_unknown_files(self):
        a = self.w.workspace
        p = a.begin('test')
        (p / 'data').touch()
        b = Workspace(self.scratch, self.logs.append)
        other = self.scratch / ('dr-work-' + 'a' * 32)
        other.mkdir()
        other.with_suffix('.owner').write_bytes(b'not our marker')
        b.sweep()
        self.assertTrue(p.exists())
        a.guard.close()
        a.guard = a.path = None
        b.sweep()
        self.assertTrue(other.exists())
        self.assertFalse(p.exists())

    def test_loop_reuses_then_discards(self):
        self.w._batch_loop = True

        def partial(cmd, **kw):
            self.fake_command(cmd, **kw)
            return SimpleNamespace(returncode=0)
        self.co.release('node1', self.t['job'], self.t['lease'], 'paused')
        self.co.state['chunk'] = 1
        self.t = self.c.json('/api/claim', self.w.info())
        with patch.object(core.children, 'Child', side_effect=command_child(partial)):
            self.w.run_task(self.t)
            base = self.w.cache
            self.assertTrue((base / 'project' / 'job.json').exists())
            self.assertEqual(list(self.scratch.rglob('*.png')), [])
            self.t = self.c.json('/api/claim', self.w.info())
            self.w.run_task(self.t)
        self.assertEqual(self.co.status()['done'], 2)
        self.assertEqual(list(self.scratch.iterdir()), [])
