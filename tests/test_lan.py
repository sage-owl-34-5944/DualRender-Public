"""Local-only checks. No Blender, physical interfaces, or render commands."""
import json
from pathlib import Path
import os
import secrets
import tempfile
import unittest
from unittest import mock
from dualrender import core, lan, checks

class LanTests(unittest.TestCase):

    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.path = Path(temp.name)
        self.co = core.Coordinator(self.path)

    def host(self):
        server = core.start_server(self.co, '127.0.0.1', 0)
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        return lan.service_url('127.0.0.1', server.server_port)

    def test_remember_reconnect_and_revoke(self):
        info = lan.identify(self.host())
        self.assertNotIn(self.co.token, str(info))
        key = 'dr2-' + secrets.token_hex(32)
        codes = []

        def accept(req):
            pairing, name, ip, code, digest = req
            codes.append(code)
            pairing.resolve(digest, True)
        self.co.pairing.callback = accept
        _, cl, st = lan.pair_device(info, key)
        self.assertEqual(codes, [lan.pair_code(info['id'], lan.fingerprint(key))])
        self.assertEqual(st['mode'], 'none')
        self.assertTrue(lan.Pairing(self.path).trusted(key))
        self.assertNotIn(key, self.co.pairing.path.read_text('utf8'))
        if os.name == 'nt':
            saved = {'id': info['id'], 'secret': lan.protect(key)}
            self.assertNotIn(key, str(saved))
            self.assertEqual(lan.connect_saved(saved, info['url'])[2]['workers'], [])
            with self.assertRaises(ValueError):
                lan.connect_saved({**saved, 'id': 'f' * 32}, info['url'])
        self.co.pairing.forget_all()
        with self.assertRaises(RuntimeError):
            cl.json('/api/status')

    def test_denied_pair_cannot_read_status(self):
        info = lan.identify(self.host())
        self.co.pairing.callback = lambda req: req[0].resolve(req[-1], False)
        key = 'dr2-' + secrets.token_hex(32)
        with self.assertRaisesRegex(RuntimeError, 'Pairing declined'):
            lan.pair_device(info, key)
        self.assertFalse(self.co.pairing.trusted(key))
        with self.assertRaises(RuntimeError):
            core.Client(info['url'], key).json('/api/status')

    def test_expired_request(self):
        h = self.co.pairing
        h.callback = lambda req: None
        with self.assertRaisesRegex(ValueError, '(?i)timeout'):
            h.request({'host': h.identity, 'digest': 'a' * 64}, '127.0.0.1', timeout=0.01)
        self.assertFalse(h.resolve('a' * 64, True))
        self.assertFalse(h.pending)

    def test_version_mismatch_detects_different_host(self):
        self.assertFalse(lan.version_mismatch('1.7.1', '1.7.1'))
        self.assertTrue(lan.version_mismatch('', '1.7.1'))
        self.assertTrue(lan.version_mismatch('1.7.2', '1.7.1'))

    def test_hello_and_heartbeat_report_version(self):
        info = lan.identify(self.host())
        self.assertEqual(info.get('version'), core.VERSION)
        key = 'dr2-' + secrets.token_hex(32)
        self.co.pairing.callback = lambda req: req[0].resolve(req[-1], True)
        _, cl, _ = lan.pair_device(info, key)
        cl.json('/api/heartbeat', {'node': 'W1', 'name': 'Worker', 'detail': '', 'version': '1.7.0'})
        workers = cl.json('/api/status')['workers']
        self.assertEqual(workers[0]['version'], '1.7.0')

    def test_service_loopback(self):
        url = self.host()
        ad = lan.Announcement('127.0.0.1', int(url.rsplit(':', 1)[1]), self.co.pairing.identity)
        try:
            peers, warnings = lan.discover(['127.0.0.1'])
            self.assertIn(url, [p['url'] for p in peers], warnings)
        finally:
            ad.close()

    def test_direct_without_multicast(self):
        url = self.host()
        peers, _ = lan.discover([], url)
        self.assertEqual(peers[0]['url'], url)

    def test_same_subnet_diagnostics(self):
        self.assertIn('Connection refused', lan.diagnose(ConnectionRefusedError()))
        self.assertIn('timeout', lan.diagnose(TimeoutError()))
        self.assertIn('Pairing', lan.diagnose(RuntimeError('Pair Error')))
        with self.assertRaises(ValueError):
            lan.service_url('0.0.0.0', 0)

    def test_smart_balance_and_fixed(self):
        self.co.prepare(driver='command', template='none', span='1-12', chunk=12)
        self.co.mode('running')
        for name, dur in (('fast', 10), ('slow', 30)):
            self.co.seen(name, name, '')
            self.co._node_durs[name] = [dur] * 8
        self.assertEqual(self.co._batch_size('fast', 12), 9)
        self.assertEqual(self.co._batch_size('slow', 12), 3)
        self.co.smart = False
        self.assertEqual(self.co._batch_size('slow', 12), 12)
        self.co.smart = True
        a = self.co.claim('slow', 'slow', '')
        b = self.co.claim('fast', 'fast', '')
        self.assertEqual([len(x['frames']) for x in (a, b)], [3, 9])
        self.assertFalse({r[0] for r in a['frames']} & {r[0] for r in b['frames']})

    def test_preflight_checks_dependencies_and_space(self):
        model = self.path / 'a.blend'
        model.touch()
        sc = dict(images=1, external=['missing.png'], libraries=[], start=1, end=5, width=1920, height=1080, percent=100, engine='mock', camera='cam')
        with mock.patch.object(core, 'version', return_value='dummy'), mock.patch.object(checks, 'inspect_scene', return_value=sc):
            with self.assertRaisesRegex(ValueError, 'missing.png'):
                checks.preflight(self.path, driver='frames', model=model, blender=model)
            sc['external'] = []
            with mock.patch.object(checks, 'folder_info', return_value=1):
                with self.assertRaisesRegex(ValueError, 'Insufficient disk space'):
                    checks.preflight(self.path, driver='frames', model=model, blender=model)
            report = checks.preflight(self.path, driver='frames', model=model, blender=model)
            self.assertIn('1920', str(report))

    @unittest.skipUnless(os.name == 'nt', 'Windows driver probe')
    def test_display_driver_status(self):
        rows = [{'Name': 'GPU A', 'DriverVersion': '23.7', 'ConfigManagerErrorCode': 0}, {'Name': 'GPU B', 'DriverVersion': None, 'ConfigManagerErrorCode': 43}]
        with mock.patch.object(checks.subprocess, 'run') as run:
            run.return_value.stdout = json.dumps(rows)
            text = checks.display_drivers()
            self.assertIn('23.7 · OK', text)
            self.assertIn('Device error code 43', text)
            run.return_value.stdout = json.dumps(rows[0])
            self.assertIn('GPU A', checks.display_drivers())
            run.side_effect = OSError()
            self.assertIn('unavailable', checks.display_drivers())

    def test_invalid_film_rejected_without_execution(self):
        for k in ('config.json', 'shots.json'):
            (self.path / k).write_text('{}', encoding='utf8')
        (self.path / 'film.py').write_text('x =', encoding='utf8')
        with self.assertRaises(SyntaxError):
            checks.preflight(self.path, driver='shot', engine_dir=self.path)

    def test_host_change_only_follows_paired_id(self):
        old = {'id': 'abc', 'url': 'http://127.0.0.1:10'}
        peers = [dict(id='other', url='http://127.0.0.1:11'), dict(id='abc', url='http://127.0.0.1:12')]
        with mock.patch.object(lan, 'discover', return_value=(peers, [])), mock.patch.object(lan, 'connect_saved', side_effect=[ConnectionRefusedError(), 'connected']) as probe:
            self.assertEqual(lan.reconnect(old, []), 'connected')
            self.assertEqual([call.args[1] for call in probe.call_args_list], [old['url'], peers[1]['url']])

    def test_worker_reconnect_without_new_claim_on_stop(self):
        bad = mock.Mock()
        bad.json.side_effect = TimeoutError()
        w = core.Worker(bad, self.path / 'cache', None, report=lambda _: None)
        restored = mock.Mock()

        def reconnect():
            w.halt()
            return restored
        w.reconnect = reconnect
        w._claim_loop()
        self.assertIs(w.client, restored)
        restored.json.assert_not_called()

    def test_transient_upload_failure_retains_same_lease(self):
        cl = mock.Mock()
        cl.put.side_effect = [TimeoutError(), {'ok': True}]
        w = core.Worker(cl, self.path / 'cache', None, report=lambda _: None)
        done = set()
        with mock.patch.object(w._lease_lost, 'wait'):
            self.assertTrue(w._put_frame(12, 'job', 'lease', self.path / 'file', 1, done))
        self.assertEqual(done, {12})
        self.assertEqual(cl.put.call_args_list[0], cl.put.call_args_list[1])
