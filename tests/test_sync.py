import json, tempfile, unittest, os
from pathlib import Path
from unittest.mock import patch
from dualrender import core, diagnostics, control, automation

class SyncTests(unittest.TestCase):

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.co = core.Coordinator(Path(tmp.name))
        server = core.start_server(self.co, '127.0.0.1', 0)
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        self.client = core.Client('http://127.0.0.1:' + str(server.server_port), self.co.token)
        self.node = 'WORK-STATION-9afa60'

    def test_loopback_and_mcp(self):
        r = diagnostics.submit_test(self.client, self.node)
        self.assertTrue(r['synced'] and r['sha256_ok'])
        st = self.client.json('/api/view', dict(node=self.node))
        self.assertEqual(st['viewers'], [self.node])
        self.assertFalse(st['workers'] or self.co.state or self.co.order)
        with patch.dict(os.environ, LOCALAPPDATA=str(self.co.root)):
            host = control.HostControl(self.co)
            try:
                status = automation.status(host.identity)
                report = automation.report(host.identity)
                self.assertEqual(status['link_test'], st['link_test'])
                self.assertNotIn(self.node, json.dumps(report))
                for k in ('download_mib_s', 'upload_mib_s', 'reconnect_ms', 'sha256_ok'):
                    self.assertEqual(report['link_test'][k], r[k])
            finally:
                host.close()
        self.assertEqual(core.Coordinator(self.co.root).status()['link_test'], st['link_test'])

    def test_reject_bad_messages(self):
        denied = core.Client(self.client.url, 'bad')
        for client, data in [(denied, dict(failed='timeout')), (self.client, dict(failed='secret')), (self.client, dict(sha256_ok=True, size_bytes=diagnostics.SIZE, reconnect_ms=0, upload_mib_s=-1, download_mib_s=1))]:
            # Windows can reset a denied POST before reading its payload; it must still be rejected.
            expected = (RuntimeError, ConnectionAbortedError, ConnectionResetError) if client is denied else RuntimeError
            with self.assertRaises(expected):
                client.json('/api/check/result', dict(node=self.node, result=data))
        self.assertFalse(self.co.link_tests)

    def test_failure_and_old_host(self):
        with patch.object(diagnostics, 'transfer_test', side_effect=TimeoutError('PRIVATE')):
            t = diagnostics.submit_test(self.client, self.node)
            self.assertTrue(t['synced'])
            self.assertEqual(self.co.status()['link_test']['failed'], 'timeout')
            self.assertNotIn('PRIVATE', self.co.link_path.read_text())
        with patch.object(self.client, 'json', side_effect=RuntimeError('unknown path')), patch.object(diagnostics, 'transfer_test', return_value=dict(sha256_ok=True, size_bytes=diagnostics.SIZE, download_mib_s=10, upload_mib_s=15, reconnect_ms=1)):
            t = diagnostics.submit_test(self.client, self.node)
            self.assertTrue(t['sha256_ok'])
            self.assertFalse(t['synced'])

    def test_viewer_expiry_and_latest_per_node(self):
        for n in ('a', 'b', 'a'):
            self.co.save_test(n, dict(failed='connection', extra='IGNORE'))
        self.assertNotIn('IGNORE', self.co.link_path.read_text())
        self.assertEqual([r['node'] for r in self.co.status()['link_tests']], ['a', 'b'])
        self.client.json('/api/view', dict(node='a'))
        self.co.viewers['a'] -= 11
        self.assertEqual(self.co.status()['viewers'], [])
        self.assertEqual(self.co.workers, {})
