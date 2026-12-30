"""Double rendering automation test.

  Python-m effective discover-s tests-v # protocol/lease/cache/ template (Blender is not required)
  set DR_BLENDER=D:\\blender\\blender.exe
  Python -m effective energy -s test -v # Add real Blender rendering test (does it automatically when there is a blender.exe)
"""
import os, shutil, subprocess, sys, tempfile, time, unittest, urllib.error
from pathlib import Path
from unittest import mock
from PIL import Image
ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
from dualrender import core
from dualrender.core import Coordinator, Client, Worker, start_server, sha, atomic_json, read, NO_WINDOW
BLENDER = Path(os.environ.get('DR_BLENDER', 'D:\\blender\\blender.exe'))
PY = sys.executable
EXAMPLES = ROOT / 'examples' / 'shot-driver'

def make_png(p, size=(64, 48), color=(10, 20, 30)):
    p = Path(p)
    p.parent.mkdir(parents=True, exist_ok=True)
    Image.new('RGB', size, color).save(p)
    return p

def copy_template(img):
    return f'''"{PY}" -c "import shutil;shutil.copy(r'{img}', r'{{out}}')"'''

class CoreTests(unittest.TestCase):

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory(prefix='dr-test-', ignore_cleanup_errors=True)
        self.tmp = Path(self._tmp.name)

    def tearDown(self):
        self._tmp.cleanup()

    def _server(self, co):
        srv = start_server(co, '127.0.0.1', 0)
        return (srv, Client(f'http://127.0.0.1:{srv.server_port}', co.token))

    def test_protocol_lease_and_verify(self):
        t = self.tmp
        img = make_png(t / 'good.png')
        co = Coordinator(t / 'host')
        st = co.prepare(driver='command', template=copy_template(img), span='1-4', fps=3, size=[64, 48], chunk=2)
        self.assertEqual((st['mode'], st['total'], st['done']), ('paused', 4, 0))
        self.assertEqual((len(co.token), co.token[4]), (9, '-'))
        srv = start_server(co, '127.0.0.1', 0)
        url = f'http://127.0.0.1:{srv.server_port}'
        try:
            good = Client(url, co.token.replace('-', '').lower())
            self.assertEqual(good.json('/api/status')['total'], 4)
            with self.assertRaises(RuntimeError):
                Client(url, 'WRONG-CODE').json('/api/status')
            c = Client(url, co.token)
            self.assertEqual(c.json('/api/claim', {'node': 'A', 'name': 'A'})['mode'], 'paused')
            co.mode('running')
            a = c.json('/api/claim', {'node': 'A', 'name': 'A'})
            b = c.json('/api/claim', {'node': 'B', 'name': 'B'})
            self.assertEqual((a['mode'], b['mode']), ('work', 'work'))
            self.assertEqual((a['driver'], a['layout']), ('command', 'frame'))
            af = {r[0] for r in a['frames']}
            bf = {r[0] for r in b['frames']}
            self.assertEqual((len(af), len(bf)), (2, 2))
            self.assertFalse(af & bf)
            self.assertEqual(c.json('/api/claim', {'node': 'A', 'name': 'A'})['mode'], 'busy')
            c.download(f"/api/asset/{a['job']}/job.json", t / 'dl/job.json', a['assets']['job.json'])
            self.assertEqual(sha(t / 'dl/job.json'), a['assets']['job.json']['sha'])
            with self.assertRaises(urllib.error.HTTPError) as cm:
                c.put(min(af), 'A', a['job'], a['lease'], make_png(t / 'invalid.png', (1, 1)))
            self.assertEqual(cm.exception.code, 409)
            self.assertTrue(c.put(min(af), 'A', a['job'], a['lease'], img)['ok'])
            self.assertTrue(c.put(min(af), 'A', a['job'], a['lease'], img)['already'])
            self.assertEqual(c.json('/api/status')['done'], 1)
            with co.lock:
                for f in co.state['frames']:
                    if f['owner'] == 'B':
                        f['until'] = time.time() - 1
            self.assertEqual(c.json('/api/status')['leased'], 1)
            new = c.json('/api/claim', {'node': 'C', 'name': 'C'})
            self.assertEqual({r[0] for r in new['frames']}, bf)
            with self.assertRaises(urllib.error.HTTPError):
                c.put(min(bf), 'B', b['job'], b['lease'], img)
            for tk, node in ((a, 'A'), (new, 'C')):
                for row in tk['frames']:
                    self.assertTrue(c.put(row[0], node, tk['job'], tk['lease'], img)['ok'])
                c.json('/api/release', {'node': node, 'name': node, 'job': tk['job'], 'lease': tk['lease'], 'why': 'done'})
            s = co.status()
            self.assertEqual((s['done'], s['mode']), (4, 'complete'))
            self.assertIn('rate', s)
            self.assertIsNotNone(s['workers'])
            co2 = Coordinator(t / 'host')
            s2 = co2.status()
            self.assertEqual((s2['done'], s2['total'], s2['mode']), (4, 4, 'complete'))
            self.assertTrue(co2.archive())
            self.assertIsNone(co2.state)
        finally:
            srv.shutdown()
            srv.server_close()

    def test_verify_index_skips_rehash_and_detects_tamper(self):
        t = self.tmp
        img = make_png(t / 'i.png')
        co = Coordinator(t / 'h')
        co.prepare(driver='command', template=copy_template(img), span='1-2', fps=1, size=[64, 48], chunk=1)
        srv, c = self._server(co)
        co.mode('running')
        try:
            for node in ('A', 'B'):
                tk = c.json('/api/claim', {'node': node, 'name': node})
                Worker(c, t / ('cache-' + node), None, node=node, report=lambda m: None).run_task(tk)
        finally:
            srv.shutdown()
            srv.server_close()
        self.assertEqual(co.status()['done'], 2)
        self.assertTrue((co.jobdir() / 'verified.ndjson').is_file())
        calls = []
        real = core.verify_image

        def spy(*a, **k):
            calls.append(a[0])
            return real(*a, **k)
        with mock.patch.object(core, 'verify_image', side_effect=spy):
            co2 = Coordinator(t / 'h')
        self.assertEqual(calls, [], 'No re-Hashi should be re-checked when index hits.')
        self.assertEqual((co2.status()['done'], co2.status()['mode']), (2, 'complete'))
        p = co2.images(2)
        make_png(p, (64, 48), (200, 0, 0))
        os.utime(p, (time.time() + 5, time.time() + 5))
        co3 = Coordinator(t / 'h')
        self.assertEqual((co3.status()['done'], co3.status()['mode']), (1, 'paused'))

    def test_retry_failed_and_single_retry(self):
        t = self.tmp
        co = Coordinator(t / 'h')
        co.prepare(driver='command', template='echo noop', span='1', fps=1, size=[64, 48], chunk=1)
        srv, c = self._server(co)
        try:
            co.mode('running')
            for i in range(5):
                tk = c.json('/api/claim', {'node': f'N{i}', 'name': f'N{i}'})
                self.assertEqual(tk['mode'], 'work')
                with co.lock:
                    for f in co.state['frames']:
                        f['until'] = time.time() - 1
            s = co.status()
            self.assertEqual((s['failed'], s['done']), (1, 0))
            self.assertEqual([x['id'] for x in s['failed_frames']], [1])
            self.assertEqual(c.json('/api/claim', {'node': 'N9', 'name': 'N9'})['mode'], 'waiting')
            s2 = c.json('/api/retry', {'fid': 1})
            self.assertEqual((s2['failed'], s2['pending']), (0, 1))
            tk = c.json('/api/claim', {'node': 'N9', 'name': 'N9'})
            self.assertEqual(tk['mode'], 'work')
            img = make_png(t / 'ok.png')
            self.assertTrue(c.put(1, 'N9', tk['job'], tk['lease'], img)['ok'])
            self.assertEqual(co.status()['mode'], 'complete')
        finally:
            srv.shutdown()
            srv.server_close()

    def test_tries_survive_restart(self):
        t = self.tmp
        co = Coordinator(t / 'h')
        co.prepare(driver='command', template='echo noop', span='1', fps=1, chunk=1)
        srv, c = self._server(co)
        try:
            co.mode('running')
            c.json('/api/claim', {'node': 'A', 'name': 'A'})
            with co.lock:
                for f in co.state['frames']:
                    f['until'] = time.time() - 1
            c.json('/api/status')
        finally:
            srv.shutdown()
            srv.server_close()
        co2 = Coordinator(t / 'h')
        self.assertEqual(co2.state['frames'][0]['tries'], 1)
        self.assertEqual((co2.status()['mode'], co2.status()['pending']), ('paused', 1))

    def test_archive_then_new_job(self):
        t = self.tmp
        img = make_png(t / 'i.png')
        co = Coordinator(t / 'h')
        co.prepare(driver='command', template=copy_template(img), span='1-2', fps=1, size=[64, 48], chunk=1)
        co.mode('running')
        with self.assertRaises(ValueError):
            co.archive()
        co.mode('paused')
        old = co.state['job']
        co.archive()
        self.assertIsNone(co.state)
        self.assertEqual(co.status()['mode'], 'none')
        self.assertFalse((t / 'h' / 'active.json').exists())
        self.assertTrue((t / 'h' / 'jobs' / old / 'archived-active.json').exists())
        st = co.prepare(driver='command', template=copy_template(img), span='1', fps=1, size=[64, 48], chunk=1)
        self.assertEqual(st['total'], 1)
        self.assertNotEqual(co.state['job'], old)

    def test_command_worker_relocates_output(self):
        """Templates written to {outdir}/blender_<frame>.png {out}Worker should find and change his name back."""
        t = self.tmp
        img = make_png(t / 'i.png')
        tpl = f'''"{PY}" -c "import shutil;shutil.copy(r'{img}', r'{{outdir}}/blender_{{frame}}.png')"'''
        co = Coordinator(t / 'h')
        co.prepare(driver='command', template=tpl, span='3-4', fps=2, size=[64, 48], chunk=2)
        srv, c = self._server(co)
        co.mode('running')
        try:
            tk = c.json('/api/claim', {'node': 'W', 'name': 'W'})
            self.assertEqual([r[0] for r in tk['frames']], [3, 4])
            logs = []
            Worker(c, t / 'wc', None, node='W', report=logs.append).run_task(tk)
            s = co.status()
            self.assertEqual((s['done'], s['mode']), (2, 'complete'), logs)
            self.assertEqual(s['failed_frames'], [])
            for fid in (3, 4):
                self.assertTrue(co.images(fid).is_file())
        finally:
            srv.shutdown()
            srv.server_close()

    def test_three_workers_multi_node(self):
        """3 The secondary units were received at the same time: each took different batches and all three nodes were in the books of accounts."""
        t = self.tmp
        img = make_png(t / 'i.png')
        co = Coordinator(t / 'h')
        co.prepare(driver='command', template=copy_template(img), span='1-6', fps=1, size=[64, 48], chunk=2)
        srv, c = self._server(co)
        co.mode('running')
        try:
            claims = [c.json('/api/claim', {'node': n, 'name': n}) for n in ('A', 'B', 'C')]
            self.assertTrue(all((x['mode'] == 'work' for x in claims)))
            sets = [{r[0] for r in x['frames']} for x in claims]
            self.assertEqual(sorted((len(s) for s in sets)), [2, 2, 2])
            self.assertEqual(len(set().union(*sets)), 6)
            for x, n in zip(claims, ('A', 'B', 'C')):
                Worker(c, t / ('wc-' + n), None, node=n, report=lambda m: None).run_task(x)
            s = co.status()
            self.assertEqual((s['done'], s['mode'], len(s['workers'])), (6, 'complete', 3))
            self.assertTrue(all((w['done'] == 2 for w in s['workers'])))
        finally:
            srv.shutdown()
            srv.server_close()

    def test_requeue_selected_frames_and_restart(self):
        """Select the frame to re-render after completion: old diagram to record, replay events to restart the reservation."""
        t = self.tmp
        img = make_png(t / 'i.png')
        co = Coordinator(t / 'h')
        co.prepare(driver='command', template=copy_template(img), span='1-3', fps=1, size=[64, 48], chunk=1)
        srv, c = self._server(co)
        co.mode('running')
        try:
            for n in ('A', 'B', 'C'):
                Worker(c, t / ('wc' + n), None, node=n, report=lambda m: None).run_task(c.json('/api/claim', {'node': n, 'name': n}))
            self.assertEqual(co.status()['mode'], 'complete')
            with self.assertRaises(ValueError):
                co.requeue([99])
            self.assertEqual(co.requeue([2]), 1)
            s = co.status()
            self.assertEqual((s['mode'], s['done'], s['pending']), ('paused', 2, 1))
            self.assertEqual(len(list((co.jobdir() / 'history').glob('000002-*.png'))), 1)
            self.assertFalse(co.images(2).exists())
            srv.shutdown()
            srv.server_close()
            co2 = Coordinator(t / 'h')
            self.assertEqual((co2.status()['mode'], co2.status()['done'], co2.status()['pending']), ('paused', 2, 1))
            srv = start_server(co2, '127.0.0.1', 0)
            c2 = Client(f'http://127.0.0.1:{srv.server_port}', co2.token)
            co2.mode('running')
            tk = c2.json('/api/claim', {'node': 'D', 'name': 'D'})
            self.assertEqual([r[0] for r in tk['frames']], [2])
            Worker(c2, t / 'wcD', None, node='D', report=lambda m: None).run_task(tk)
            s2 = co2.status()
            self.assertEqual((s2['mode'], s2['done']), ('complete', 3))
            self.assertTrue(co2.images(2).is_file())
            self.assertEqual(co2.requeue(None), 3)
            self.assertEqual((co2.status()['pending'], co2.status()['mode']), (3, 'paused'))
        finally:
            srv.shutdown()
            srv.server_close()

    def test_prepare_repeat_command(self):
        """Rendering: Use frame/teams based on a newly created snapshot of a completed task; cover frame range and batch size."""
        t = self.tmp
        img = make_png(t / 'i.png')
        co = Coordinator(t / 'h')
        co.prepare(driver='command', template=copy_template(img), span='2-3', fps=2, size=[64, 48], chunk=1)
        srv, c = self._server(co)
        try:
            co.mode('running')
            for n in ('A', 'B'):
                Worker(c, t / ('r' + n), None, node=n, report=lambda m: None).run_task(c.json('/api/claim', {'node': n, 'name': n}))
            old = co.state['job']
            self.assertEqual(co.status()['mode'], 'complete')
            st = co.prepare_repeat(old, blender='')
            self.assertEqual((st['job'] != old, st['total'], st['mode'], st['fps']), (True, 2, 'paused', 2.0))
            self.assertEqual([f['id'] for f in co.state['frames']], [2, 3])
            self.assertTrue((t / 'h' / 'jobs' / old / 'archived-active.json').is_file())
            co.archive()
            st2 = co.prepare_repeat(old, span='1-4', chunk=2, blender='')
            self.assertEqual((st2['total'], co.state['chunk']), (4, 2))
            self.assertEqual([f['id'] for f in co.state['frames']], [1, 2, 3, 4])
        finally:
            srv.shutdown()
            srv.server_close()

    def _tiny_blend(self, p, w=96, h=64, start=1, end=3, fps=2):
        expr = f"import bpy; s=bpy.context.scene; r=s.render; r.engine='CYCLES'; s.cycles.device='CPU'; s.cycles.samples=1; r.resolution_x={w}; r.resolution_y={h}; r.resolution_percentage=100; r.fps={fps}; r.fps_base=1; s.frame_start={start}; s.frame_end={end}; bpy.ops.object.light_add(type='SUN'); bpy.context.object.name='\\u592a\\u9633'; bpy.ops.wm.save_as_mainfile(filepath=" + repr(str(p)) + ')'
        r = subprocess.run([str(BLENDER), '-b', '--factory-startup', '--disable-autoexec', '--python-exit-code', '1', '--python-expr', expr], stdout=subprocess.PIPE, stderr=subprocess.STDOUT, creationflags=NO_WINDOW, timeout=180)
        if r.returncode != 0 or not Path(p).is_file():
            self.skipTest('Blender environments are not available:' + r.stdout.decode('utf-8', 'replace')[-300:])

    def _drain(self, co, c, cache, blender, node='W'):
        logs = []
        while True:
            tk = c.json('/api/claim', {'node': node, 'name': node})
            if tk['mode'] != 'work':
                break
            Worker(c, cache, blender, node=node, report=logs.append).run_task(tk)
        return logs

    @unittest.skipUnless(BLENDER.is_file(), 'We need a machine, Blender.')
    def test_real_generic_frames_driver(self):
        t = self.tmp
        model = t / 'tiny.blend'
        self._tiny_blend(model)
        co = Coordinator(t / 'h')
        st = co.prepare(driver='frames', model=str(model), blender=str(BLENDER), span='2-3', chunk=1, options={'device': 'CPU', 'samples': 1})
        self.assertEqual((st['driver'], st['total'], st['fps']), ('frames', 2, 2.0))
        self.assertEqual(st['size'], [96, 64])
        srv, c = self._server(co)
        try:
            co.mode('running')
            logs = self._drain(co, c, t / 'wc', BLENDER)
            s = co.status()
            self.assertEqual((s['done'], s['mode']), (2, 'complete'), logs)
            for fid in (2, 3):
                p = co.images(fid)
                self.assertTrue(p.is_file())
                with Image.open(p) as im:
                    self.assertEqual(im.size, (96, 64))
            self.assertIsNotNone(s['workers'][0]['avg_sec'])
        finally:
            srv.shutdown()
            srv.server_close()

    @unittest.skipUnless(BLENDER.is_file(), 'We need a machine, Blender.')
    def test_real_shot_driver_example(self):
        t = self.tmp
        model = t / 'tiny.blend'
        self._tiny_blend(model, w=64, h=48)
        src = t / 'engine'
        shutil.copytree(EXAMPLES, src)
        cfg = read(src / 'config.json')
        cfg.update(device='CPU', reserve_gib=0, denoise=False, fps=2, draft_fps=2, profiles={'preview': [64, 48, 1], 'draft': [64, 48, 1], 'final': [64, 48, 1]})
        atomic_json(src / 'config.json', cfg)
        co = Coordinator(t / 'h')
        st = co.prepare(driver='shot', model=str(model), engine_dir=str(src), blender=str(BLENDER), profile='preview', span='1-2', chunk=1)
        self.assertEqual((st['driver'], st['total']), ('shot', 2))
        srv, c = self._server(co)
        try:
            co.mode('running')
            logs = self._drain(co, c, t / 'ws', BLENDER, node='S')
            s = co.status()
            self.assertEqual((s['done'], s['mode']), (2, 'complete'), logs)
            self.assertEqual(sorted((p.name for p in (co.jobdir() / 'frames').glob('*.png'))), ['000001.png', '000002.png'])
        finally:
            srv.shutdown()
            srv.server_close()

    @unittest.skipUnless(BLENDER.is_file(), 'We need a machine, Blender.')
    def test_real_command_template_blender(self):
        t = self.tmp
        model = t / 'tiny.blend'
        self._tiny_blend(model)
        tpl = '"{blender}" -b "{blend}" -o "{outdir}/bl_{frame}_" -F PNG -f {frame}'
        co = Coordinator(t / 'h')
        st = co.prepare(driver='command', model=str(model), blender=str(BLENDER), template=tpl, span='2-3', fps=2, chunk=2)
        self.assertEqual((st['driver'], st['total'], st['size']), ('command', 2, None))
        srv, c = self._server(co)
        try:
            co.mode('running')
            logs = self._drain(co, c, t / 'wc', BLENDER)
            s = co.status()
            self.assertEqual((s['done'], s['mode']), (2, 'complete'), logs)
            for fid in (2, 3):
                with Image.open(co.images(fid)) as im:
                    self.assertEqual(im.size, (96, 64))
        finally:
            srv.shutdown()
            srv.server_close()
if __name__ == '__main__':
    unittest.main(verbosity=2)
