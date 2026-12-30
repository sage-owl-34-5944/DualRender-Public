"""Real Tk role picker, simulation and JSON export. No Blender or external adapter."""
import json
from pathlib import Path
import sys
import tempfile
import time
from unittest.mock import patch
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from dualrender import gui, core

def main():
    with tempfile.TemporaryDirectory() as tmp, patch.object(gui, 'list_local_ips', return_value=[]), patch.object(gui.checks, 'display_drivers', return_value='fixture'), patch.object(gui.messagebox, 'showerror', side_effect=AssertionError):
        d = Path(tmp)
        gui.DATA_DIR = d / 'settings'
        gui.SETTINGS = gui.DATA_DIR / 'settings.json'
        gui.LINK_STATE = gui.DATA_DIR / 'link.json'
        a = gui.App()
        a.withdraw()
        try:
            a.rehearsal_button.invoke()
            dialog = a._rehearsal
            dialog.dismiss()
            assert dialog.winfo_exists()
            end = time.monotonic() + 25
            while dialog.running and time.monotonic() < end:
                a.update()
                time.sleep(0.03)
            assert dialog.result and dialog.result['passed'], dialog.result
            assert dialog.count.get() == '6 / 6' and (not gui.SETTINGS.exists())
            with patch.object(gui.filedialog, 'asksaveasfilename', return_value=str(d / 'result.json')):
                dialog.save()
            assert json.loads((d / 'result.json').read_text('utf8')) == dialog.result
            dialog.dismiss()
            assert not a.c and (not a.worker) and (not a._role)
            a.choose_role(0)
            co = core.Coordinator(d / 'host')
            srv = core.start_server(co, '127.0.0.1', 0)
            try:
                a._host_ready((co, srv, None, '127.0.0.1', srv.server_port))
                control = a._control
                assert control and control.file.exists()
                gui.control.call('schedule', host=control.identity, smart=False)
                a.drain()
                assert not a.smart.get()
                assert gui.control.call('status', host=control.identity)['mode'] == 'none'
            finally:
                srv.shutdown()
                srv.server_close()
        finally:
            a.destroy()
        assert not control.file.exists()
        print('GUI_REHEARSAL_OK 6/6, report saved, local GUI control and cleanup')
if __name__ == '__main__':
    main()
