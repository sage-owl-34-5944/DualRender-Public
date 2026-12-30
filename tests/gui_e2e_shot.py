"""GUI camera driver end-to-end test: Real Blender render example lens opening task details/ mirror path dialogue ⁇ Validating lens and route canvas.

Python 3.12 requiring tkinter with the machine Blender (DR_BLENDER or D:)\\blender\\blender.exe）。
"""
import os, sys, time, tempfile, shutil, subprocess
from pathlib import Path
from unittest import mock
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
import dualrender.gui as gui
from dualrender.core import atomic_json, read, NO_WINDOW
BLENDER = Path(os.environ.get('DR_BLENDER', 'D:\\blender\\blender.exe'))

def pump(app, seconds, until=None):
    end = time.time() + seconds
    while time.time() < end:
        app.update()
        time.sleep(0.03)
        if until and until():
            return True
    return bool(until and until())

def main():
    if not BLENDER.is_file():
        print('SKIP: Not available Blender')
        return
    tmp = Path(tempfile.mkdtemp(prefix='dr-gui-shot-'))
    gui.DATA_DIR = tmp / 'appdata'
    gui.CACHE = gui.DATA_DIR / 'cache'
    gui.SETTINGS = gui.DATA_DIR / 'settings.json'
    gui.LINK_STATE = gui.DATA_DIR / 'direct-link-backup.json'
    model = tmp / 'tiny.blend'
    expr = "import bpy; s=bpy.context.scene; r=s.render; r.engine='CYCLES'; s.cycles.device='CPU'; s.cycles.samples=1; r.resolution_x=64; r.resolution_y=48; r.resolution_percentage=100; r.fps=2; r.fps_base=1; s.frame_start=1; s.frame_end=3; bpy.ops.object.light_add(type='SUN'); bpy.context.object.name='\\u592a\\u9633'; bpy.ops.wm.save_as_mainfile(filepath=" + repr(str(model)) + ')'
    rc = subprocess.run([str(BLENDER), '-b', '--factory-startup', '--disable-autoexec', '--python-exit-code', '1', '--python-expr', expr], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, creationflags=NO_WINDOW, timeout=180).returncode
    if rc != 0 or not model.is_file():
        print('SKIP: Blender cannot create test scene')
        return
    eng = tmp / 'engine'
    shutil.copytree(ROOT / 'examples' / 'shot-driver', eng)
    cfg = read(eng / 'config.json')
    cfg.update(device='CPU', reserve_gib=0, denoise=False, fps=2, draft_fps=2, profiles={'preview': [64, 48, 1], 'draft': [64, 48, 1], 'final': [64, 48, 1]})
    atomic_json(eng / 'config.json', cfg)
    calls = []
    with mock.patch.object(gui.messagebox, 'askyesno', side_effect=lambda *a, **k: True), mock.patch.object(gui.messagebox, 'showerror', side_effect=lambda *a, **k: calls.append(('error', a))), mock.patch.object(gui.messagebox, 'showinfo', side_effect=lambda *a, **k: calls.append(('info', a))):
        app = gui.App()
        app.withdraw()
        app.update()
        app.host_root.set(str(tmp / 'host'))
        app.host_ip.set('127.0.0.1')
        app.port.set('18766')
        app.task_type.set('Shot-based (film.py)')
        app.apply_task_type()
        app.model.set(str(model))
        app.blender.set(str(BLENDER))
        app.engine.set(str(eng))
        app.profile.set('preview')
        app.span_vars['shot'].set('1-2')
        app.chunk.set('1')
        app.worker_cache.set(str(tmp / 'cache'))
        app.worker_engine.set(str(BLENDER))
        app.host_start()
        assert pump(app, 15, lambda: app.c is not None), calls
        app.prepare()
        assert pump(app, 30, lambda: not app.busy and app.c.state is not None), calls
        st = app.c.status()
        print('prepared:', st['driver'], st['title'], 'total', st['total'])
        assert st['driver'] == 'shot' and st['total'] == 2
        app.local_worker()
        app.host_mode('running')
        assert pump(app, 120, lambda: app.c.status()['mode'] == 'complete'), app.c.status()
        job = app.c.state['job']
        prog = app.c.shot_progress()
        print('shot progress:', [(p['j'], p['frames'], p['done']) for p in prog])
        assert [(p['j'], p['frames'], p['done']) for p in prog] == [(1, 1, 1), (2, 1, 1), (3, 0, 0)]
        dlg = gui.JobDetailDialog(app, job)
        dlg.geometry('980x720')
        dlg.deiconify()
        pump(app, 0.5)
        rows = [dlg.tree.item(i, 'values') for i in dlg.tree.get_children()]
        print('detail rows:', rows)
        assert len(rows) == 3 and rows[0][1] == 'Example A: Approach' and (rows[0][4] == '1/1')
        dlg.tree.selection_set('3')
        dlg.on_select()
        app.update()
        items = dlg.canvas.find_all()
        print('canvas items for shot 3:', len(items), '| info:', dlg.info.get())
        assert len(items) >= 10
        row3 = dlg.rows[2]
        mid = gui.pose_xy(row3, 0.5, False)
        straight = ((row3['from'][0] + row3['to'][0]) / 2, (row3['from'][1] + row3['to'][1]) / 2)
        assert abs(mid[0] - straight[0]) + abs(mid[1] - straight[1]) > 0.05, (mid, straight)
        dlg.destroy()
        app.update()
        app.stop_worker()
        pump(app, 10, lambda: not app.wthread.is_alive())
        app.closing = True
        app.server.shutdown()
        app.server.server_close()
        app.hostlock.close()
        app.destroy()
        assert not [c for c in calls if c[0] == 'error'], calls
    try:
        shutil.rmtree(tmp)
    except OSError:
        pass
    print('GUI_E2E_SHOT_OK')
if __name__ == '__main__':
    main()
