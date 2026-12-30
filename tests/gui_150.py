"""Create the new windows with isolated settings and an offline update service."""
from pathlib import Path
from unittest.mock import patch
import sys
import tempfile
import time
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from dualrender import gui, lite, wizard, updates, storage
from tkinter import messagebox

with tempfile.TemporaryDirectory() as temp, patch.object(gui,'list_local_ips',return_value=[]), patch.object(gui.App,'_check_leftover_link'), patch.object(storage,'data_dir',return_value=Path(temp)):
    gui.DATA_DIR = Path(temp)
    gui.SETTINGS = gui.DATA_DIR/'settings.json'
    gui.LINK_STATE = gui.DATA_DIR/'link.json'
    a=gui.App()
    a.withdraw()
    errors=[]
    a.report_callback_exception=lambda *args: errors.append(args)
    try:
        wizard.attach(a)
        a.open_wizard()
        w=a._wizard
        w.withdraw()
        a.update()
        assert w.go.instate(['disabled'])
        w.single.set(True)
        w.toggle()
        assert w.last.instate(['disabled']) and w.cameras.instate(['readonly'])
        with patch.object(updates,'latest',side_effect=TimeoutError('offline')):
            updates.check(a)
            until=time.monotonic()+4
            while a._checking and time.monotonic()<until:
                a.update()
                time.sleep(.02)
            assert not a._checking and not a.busy and not a.server and not a.worker
        assert not errors,errors
        w.pro()
        assert a.advanced
    finally:
        a.destroy()
    with patch.object(lite.checks,'display_drivers',return_value='mock'):
        b=lite.Desktop()
        b.withdraw()
        b.update()
        assert not b.worker and not b.client
        b.destroy()
print('GUI_150_OK · 向导 / Offline / Worker')

