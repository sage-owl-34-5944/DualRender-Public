"""Confirm and cancel a pause-only repair in a temporary queue. No render process."""
import sys, time, tempfile
from pathlib import Path
from unittest.mock import patch
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from dualrender import core, gui, audit

def find(root, prefix):
    for w in root.winfo_children():
        if isinstance(w, gui.ttk.Button) and w.cget('text').startswith(prefix):
            return w
        found = find(w, prefix)
        if found:
            return found

def main():
    with tempfile.TemporaryDirectory() as temp, patch.object(gui, 'list_local_ips', return_value=[]), patch.object(gui.messagebox, 'showerror', side_effect=AssertionError):
        d = Path(temp)
        gui.DATA_DIR = d / 'settings'
        gui.SETTINGS = gui.DATA_DIR / 'settings.json'
        gui.LINK_STATE = gui.DATA_DIR / 'link.json'
        app = gui.App()
        app.withdraw()
        try:
            app.choose_role(0)
            co = app.c = core.Coordinator(d / 'host')
            j = co.prepare(driver='command', span='1-5', template='inert', enqueue=True)
            broken = d / 'host' / 'jobs' / j / 'frames' / '000003.png'
            broken.write_bytes(b'damaged png')
            app.audit_result(audit.inspect_job(co.root, j))
            btn = find(app, 'Preview repair plan')
            assert btn and '1 frames' in btn.cget('text')
            with patch.object(gui.messagebox, 'askyesno', return_value=False):
                btn.invoke()
                assert co.order == [j] and (not app.busy)
            with patch.object(gui.messagebox, 'askyesno', return_value=True):
                btn.invoke()
            end = time.monotonic() + 8
            while app.busy and time.monotonic() < end:
                app.update()
                time.sleep(0.02)
            assert len(co.order) == 2 and co.order[0] == j
            meta = co._job_meta(co.order[1])
            assert meta['mode'] == 'paused' and meta['frames'] == [{'id': 3, 'frame': 3}]
            assert broken.read_bytes() == b'damaged png' and (not co.state) and (not co.workers)
            app.health_result({'preset': 'Example.json', 'passed': True, 'items': [dict(name='Disk', state='ok', detail='Passed')]})
            assert find(app, 'Export audit report')
            print('GUI_MAINTENANCE_OK cancel, confirm, independent snapshot, health export UI')
        finally:
            app.destroy()
if __name__ == '__main__':
    main()
