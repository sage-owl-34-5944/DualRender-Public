import sys, tempfile, time, tkinter as tk
from tkinter import ttk
from pathlib import Path
from unittest.mock import patch
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from dualrender import gui, core
from dualrender.guided import HELP

def children(parent):
    for child in parent.winfo_children():
        yield child
        yield from children(child)

def wait(root, duration):
    stop = time.monotonic() + duration
    while time.monotonic() < stop:
        root.update()
        time.sleep(0.025)
with tempfile.TemporaryDirectory() as temp, patch.object(gui, 'list_local_ips', return_value=[]), patch.object(gui.App, 'find_hosts'), patch.object(gui.App, '_check_leftover_link'):
    root = Path(temp)
    gui.SETTINGS = root / 'app.json'
    gui.LINK_STATE = root / 'link.json'
    gui.CACHE = root / 'cache'
    gui.DATA_DIR = root
    errors = []
    a = gui.App()
    a.report_callback_exception = lambda *args: errors.append(args)
    a.attributes('-alpha', 0.0)
    a.geometry('980x650+10+10')
    try:
        a.choose_role(0)
        a.update()
        assert not a.advanced and a.guide.winfo_ismapped() and (not a.tabs.winfo_ismapped())
        assert a.buttons['host', 'Start / Resume'].instate(['disabled'])
        btn = a.buttons['host', 'Validate and prepare']
        a._hint_enter(type('Event', (), dict(widget=btn)))
        wait(a, 0.55)
        assert a._tip and a._tip.winfo_exists()
        a._hint_off()
        all_labels = {str(w.cget('text')).strip() for w in children(a) if isinstance(w, (tk.Button, ttk.Button, ttk.Checkbutton))}
        assert all_labels <= set(HELP), all_labels - set(HELP)
        a.button_help()
        a.update()
        top = next((w for w in a.winfo_children() if isinstance(w, tk.Toplevel)))
        search = next((w for w in children(top) if isinstance(w, ttk.Entry)))
        search.insert(0, 'Test connection')
        box = next((w for w in children(top) if isinstance(w, tk.Text)))
        assert 'Test connection' in box.get('1.0', 'end') and 'Archive current job' not in box.get('1.0', 'end')
        top.destroy()
        a.output_root.set(str(root / 'test'))
        a.model.set(str(root / 'test.blend'))
        a.c = core.Coordinator(root / 'host')
        a.show_status(a.c.status())
        a.more.invoke()
        a.update()
        assert a.advanced and a.tabs.winfo_ismapped()
        a.more.invoke()
        a.update()
        assert a.output_root.get() == str(root / 'test')
        assert not btn.instate(['disabled'])
        with patch.object(gui.messagebox, 'askyesno', return_value=False):
            btn.invoke()
        assert not a.c.state and (not a.worker) and (not a.busy)
        st = a.c.status()
        st.update(mode='paused', job='abcdef', total=100, pending=100)
        a.show_status(st)
        assert a.buttons['host', 'Start / Resume'].instate(['disabled'])
        a.c = None
        a.choose_role(1)
        a.update()
        assert a.buttons['worker', 'Join rendering'].instate(['disabled'])
        assert not a.worker and (not a.worker_active())
        assert not errors, errors
        print('GUIDED_OK', len(all_labels), 'main window labels, disabled hints, search, mode switch, cancel, no claims')
    finally:
        a.destroy()
