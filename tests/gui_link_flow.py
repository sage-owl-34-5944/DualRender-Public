"""GUI Group Network process testing (not calling a real PowerShell instead of a web card, only checking interface status machines and results processing).

Coverage: Straight State Label, Host / Sub-Network Results Backfill (with IP / Sub-Mechanism Address), Recovery Results,
Select one (cancelled / restored and exited / do not resume direct exit) on exit, and the "not restored " alarm window is next activated.
Python that needs tkinter, like py-3.12.
"""
import json, sys, time, tempfile, shutil
from pathlib import Path
from unittest import mock
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
import dualrender.gui as gui

def write_state(path, role='Host', ip='192.168.50.1', peer='192.168.50.2', port=8765, alias='Ethernet'):
    path.write_text(json.dumps({'Version': 2, 'Role': role, 'IP': ip, 'PeerIp': peer, 'Port': port, 'Alias': alias, 'RuleName': f'DualRender-DirectCable-TCP{port}', 'RuleCreated': True, 'Added': True}, ensure_ascii=False), 'utf-8')

def kill(app):
    try:
        app.closing = True
        if app.server:
            app.server.shutdown()
            app.server.server_close()
        if app.hostlock:
            app.hostlock.close()
        app.destroy()
    except Exception:
        pass

def main():
    tmp = Path(tempfile.mkdtemp(prefix='dr-gui-link-'))
    gui.DATA_DIR = tmp / 'appdata'
    gui.CACHE = gui.DATA_DIR / 'cache'
    gui.SETTINGS = gui.DATA_DIR / 'settings.json'
    gui.LINK_STATE = gui.DATA_DIR / 'backup.json'
    gui.DATA_DIR.mkdir(parents=True, exist_ok=True)
    answers = {'yesno': True, 'yesnocancel': True}
    calls = []
    with mock.patch.object(gui.messagebox, 'askyesno', side_effect=lambda *a, **k: (calls.append(('ask', a[0] if a else '')), answers['yesno'])[1]), mock.patch.object(gui.messagebox, 'askyesnocancel', side_effect=lambda *a, **k: (calls.append(('ask3', a[0] if a else '')), answers['yesnocancel'])[1]), mock.patch.object(gui.messagebox, 'showwarning', side_effect=lambda *a, **k: calls.append(('warn', a))), mock.patch.object(gui.messagebox, 'showinfo', side_effect=lambda *a, **k: calls.append(('info', a))), mock.patch.object(gui.messagebox, 'showerror', side_effect=lambda *a, **k: calls.append(('error', a))):
        app = gui.App()
        app.withdraw()
        app.update_idletasks()
        assert 'not configured' in app.link_label.get(), app.link_label.get()
        write_state(gui.LINK_STATE)
        app._on_link_done(('Auto', 'Set up direct link', {'Status': 'ok', 'Action': 'setup', 'Role': 'Host', 'IP': '192.168.50.1', 'PeerIp': '192.168.50.2', 'Port': 8765, 'Alias': 'Ethernet'}))
        print('A1 host setup:', app.link_label.get(), '| host_ip:', app.host_ip.get(), '| leftover:', app.link_leftover)
        assert app.host_ip.get() == '192.168.50.1' and app.link_leftover is True
        assert 'Host 192.168.50.1' in app.link_label.get() and 'Multi-node' not in app.link_label.get()
        assert json.loads(gui.SETTINGS.read_text('utf-8'))['link_leftover'] is True
        write_state(gui.LINK_STATE, role='Worker', ip='192.168.50.3', peer='192.168.50.1', alias='Ethernet')
        app._on_link_done(('Auto', 'Set up direct link', {'Status': 'ok', 'Action': 'setup', 'Role': 'Worker', 'IP': '192.168.50.3', 'PeerIp': '192.168.50.1', 'Port': 8765, 'Alias': 'Ethernet'}))
        print('A2 worker setup:', app.link_label.get(), '| url:', app.url.get())
        assert app.url.get() == 'http://192.168.50.1:8765' and 'Worker 192.168.50.3' in app.link_label.get()
        n_before = len(calls)
        app._on_link_done(('Auto', 'Set up direct link', {'Status': 'cancelled', 'Message': 'Canceled'}))
        app._on_link_done(('Auto', 'Set up direct link', {'Status': 'error', 'Message': 'No connected physical Ethernet detected'}))
        assert any((c[0] == 'warn' for c in calls[n_before:]))
        gui.LINK_STATE.unlink()
        app._on_link_done(('Restore', 'Restore network', {'Status': 'ok', 'Action': 'restore'}))
        print('A3 restored:', app.link_label.get(), '| leftover:', app.link_leftover)
        assert app.link_leftover is False and 'not configured' in app.link_label.get()
        assert json.loads(gui.SETTINGS.read_text('utf-8'))['link_leftover'] is False
        app.link_leftover = False
        kill(app)
        write_state(gui.LINK_STATE)
        gui.SETTINGS.write_text(json.dumps({'link_leftover': True, 'host_root': str(tmp / 'h'), 'port': '18777'}, ensure_ascii=False), 'utf-8')
        fake = []

        def fake_restore(role, extra=None, timeout=0, remove=True):
            fake.append((role, tuple(extra or []), timeout))
            if remove and gui.LINK_STATE.exists():
                gui.LINK_STATE.unlink()
            return {'Status': 'ok', 'Action': 'restore', 'Message': 'Restored original network settings'}
        app2 = gui.App()
        app2.withdraw()
        app2.update_idletasks()
        app2._run_link_script = lambda role, extra=None, timeout=0: fake_restore(role, extra, timeout, remove=False)
        answers['yesnocancel'] = None
        app2.close()
        assert app2.closing is False and (not fake) and gui.LINK_STATE.exists()
        print('B1 cancel close: still open')
        answers['yesnocancel'] = False
        app2.close()
        assert app2.closing is True and (not fake) and gui.LINK_STATE.exists()
        assert json.loads(gui.SETTINGS.read_text('utf-8'))['link_leftover'] is True
        print('B2 close without restore: leftover kept True, state file kept')
        app3 = gui.App()
        app3.withdraw()
        app3.update_idletasks()
        app3._run_link_script = lambda role, extra=None, timeout=0: fake_restore(role, extra, timeout)
        answers['yesnocancel'] = True
        app3.close()
        print('B3 close with restore: fake calls:', fake)
        assert fake == [('Restore', ('-Yes',), 90)] and (not gui.LINK_STATE.exists())
        s = json.loads(gui.SETTINGS.read_text('utf-8'))
        assert s['link_leftover'] is False
        write_state(gui.LINK_STATE)
        gui.SETTINGS.write_text(json.dumps({'link_leftover': True, 'host_root': str(tmp / 'h')}, ensure_ascii=False), 'utf-8')
        app4 = gui.App()
        app4.withdraw()
        app4.update_idletasks()
        assert app4.link_leftover is True
        fake2 = []

        def fake_restore2(role, extra=None, timeout=0):
            fake2.append(role)
            if gui.LINK_STATE.exists():
                gui.LINK_STATE.unlink()
            return {'Status': 'ok', 'Action': 'restore', 'Message': 'Restored original network settings'}
        app4._run_link_script = fake_restore2
        answers['yesno'] = True
        app4._check_leftover_link()
        end = time.time() + 5
        while time.time() < end and app4.link_busy:
            app4.update()
            time.sleep(0.03)
        app4.update()
        print('C leftover prompt -> restore called:', fake2, '| label:', app4.link_label.get(), '| leftover:', app4.link_leftover)
        assert fake2 == ['Restore'] and app4.link_leftover is False and (not gui.LINK_STATE.exists())
        kill(app4)
        errors = [c for c in calls if c[0] == 'error']
        print('calls: ask=%d ask3=%d warn=%d error=%d' % (sum((c[0] == 'ask' for c in calls)), sum((c[0] == 'ask3' for c in calls)), sum((c[0] == 'warn' for c in calls)), len(errors)))
        assert not errors, errors
    try:
        shutil.rmtree(tmp)
    except OSError:
        pass
    print('GUI_LINK_FLOW_OK')
if __name__ == '__main__':
    main()
