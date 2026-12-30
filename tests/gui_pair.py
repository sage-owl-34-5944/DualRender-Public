"""Two hidden Tk windows on loopback. Simulate only the user's dialog responses."""
import os, re, sys, json, tempfile, time
from pathlib import Path
from unittest import mock
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from dualrender import gui, core

def pump(app, condition, seconds=8):
    end = time.monotonic() + seconds
    while not condition() and time.monotonic() < end:
        app.update()
        time.sleep(0.02)
    assert condition(), 'GUI event timed out'

def main():
    with tempfile.TemporaryDirectory() as d:
        root = Path(d)
        gui.DATA_DIR = root / 'worker'
        gui.SETTINGS = gui.DATA_DIR / 'settings.json'
        gui.LINK_STATE = gui.DATA_DIR / 'link.json'
        gui.CACHE = gui.DATA_DIR / 'cache'
        prompts = []

        def answer(title, msg, **kw):
            prompts.append((title, re.search('\\d{6}', msg)[0]))
            return True
        with mock.patch.object(gui, 'list_local_ips', return_value=[]), mock.patch.object(gui.messagebox, 'askyesno', side_effect=answer):
            host = gui.App()
            host.withdraw()
            host.choose_role(0)
            preset = root / 'project.json'
            host.task_type.set('Shot-based (film.py)')
            host.engine.set(str(root / 'camera'))
            with mock.patch.object(gui.filedialog, 'asksaveasfilename', return_value=str(preset)):
                host.save_preset()
            assert 'key' not in json.loads(preset.read_text('utf8'))['fields']
            host.engine.set('')
            with mock.patch.object(gui.filedialog, 'askopenfilename', return_value=str(preset)):
                host.load_preset()
            assert host.engine.get() == str(root / 'camera') and host.c is None
            co = core.Coordinator(root / 'host')
            server = core.start_server(co, '127.0.0.1', 0)
            url = f'http://127.0.0.1:{server.server_port}'
            host._host_ready((co, server, None, '127.0.0.1', server.server_port))
            try:
                with mock.patch.object(gui.App, 'direct_url', return_value=url):
                    worker = gui.App()
                    worker.withdraw()
                    worker.choose_role(1)
                    pump(worker, lambda: worker._paired_client is not None)
                    assert [x[0] for x in prompts] == ["I'll confirm the match.", 'Host confirm pairing']
                    assert prompts[0][1] == prompts[1][1]
                    assert worker.worker is None and (not co.workers) and (not co.state)
                    saved = gui.SETTINGS.read_text('utf8')
                    assert worker._paired_client.key not in saved and co.token not in saved
                    assert json.loads(saved)['partner']['id'] == co.pairing.identity
                    with mock.patch.object(gui.messagebox, 'showinfo'), mock.patch.object(gui.messagebox, 'showerror', side_effect=AssertionError):
                        worker.test_connection()
                        pump(worker, lambda: not worker.busy)
                        assert worker._last_test['sha256_ok']
                        assert worker._last_test['synced']
                        pump(worker, lambda: bool(co.viewers))
                        assert not worker.worker and (not co.workers) and (not co.state)
                        pump(worker, lambda: bool(worker._last_status.get('link_test')))
                        host.show_status(co.status())
                        assert 'MiB/s' in host.sync_line.cget('text')
                        assert worker._last_status['link_test'] == host._last_status['link_test']
                        assert worker._last_status['link_test']['download_mib_s'] == worker._last_test['download_mib_s']
                        assert 'View only' in str(host.tree.item(host.tree.get_children()[0], 'values'))
                        assert 'MiB/s' in host.diagnose_text()
                        assert 'MiB/s' in worker.diagnose_text()
                        worker.diagnostics_window()
                        target = root / 'report.json'
                        with mock.patch.object(gui.filedialog, 'asksaveasfilename', return_value=str(target)):
                            worker.export_report()
                        report = target.read_text('utf8')
                        assert worker._paired_client.key not in report and co.token not in report
                        assert json.loads(report)['link_test']['sha256_ok']
                        assert not co.workers and worker.worker is None
                    worker.destroy()
                    next_app = gui.App()
                    next_app.withdraw()
                    next_app.choose_role(1)
                    pump(next_app, lambda: next_app._paired_client is not None)
                    assert not co.workers and next_app.worker is None and (len(prompts) == 2)
                    assert 'View only' in next_app.network_note.get()
                    next_app.forget_partner()
                    assert not next_app._saved_pair and next_app._paired_client is None
                    next_app.destroy()
            finally:
                server.shutdown()
                server.server_close()
                host.destroy()
            print('GUI_PAIR_OK dual confirmation, reconnect, zero claims, forget')
if __name__ == '__main__':
    main()
