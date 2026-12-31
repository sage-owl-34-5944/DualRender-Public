"""Double rendering desktop interface (Tkinter, single file EXE entrance)."""
import ipaddress, json, os, queue, re, subprocess, sys, tempfile, threading, time
from pathlib import Path
import tkinter as tk
from tkinter import filedialog, messagebox, ttk
from . import APP, VERSION, checks, lan, control, outputs
from .link_ui import LinkUI
from .desk_ui import DeskUI, duration
from .core import Coordinator, Client, Worker, start_server, DRIVERS, NO_WINDOW, fmt_token, read, parse_free_range, parse_range, shot_repeat_ids
from . import storage, continuity
DATA_DIR = storage.data_dir()
CACHE = DATA_DIR / 'cache'
SETTINGS = DATA_DIR / 'workspace-settings-v180.json'
LINK_STATE = DATA_DIR / 'direct-link-backup.json'
MODE = {'none': 'No job', 'paused': 'Paused', 'running': 'Rendering', 'complete': 'Completed'}
TYPES = {'Frame rendering': 'frames', 'Command template': 'command', 'Shot-based (film.py)': 'shot'}
TYPE_NAMES = {v: k for k, v in TYPES.items()}

def default_host_root():
    return str(storage.default_root(DATA_DIR) / 'Task Records')

def fmt_dur(sec):
    sec = max(0, int(round(sec)))
    h, m = divmod(sec // 60, 60)
    return f'{h} h {m} min' if h else f'{m} min {sec % 60} s'

def parse_ip(text):
    m = re.search('\\d{1,3}(?:\\.\\d{1,3}){3}', str(text))
    return m.group(0) if m else ''

def list_local_ips():
    """[(ip, webcard name, whether or not the physical card]: an IPv4 of a connected card, a physical card fronted, a virtual card back-listed; failed to return hostname resolution."""
    out = []
    try:
        ps = "[Console]::OutputEncoding=[Text.Encoding]::UTF8; Get-NetAdapter -ErrorAction SilentlyContinue | Where-Object { $_.Status -eq 'Up' } | ForEach-Object { $a=$_; $p=if($a.HardwareInterface){'1'}else{'0'}; Get-NetIPAddress -InterfaceIndex $a.ifIndex -AddressFamily IPv4 -ErrorAction SilentlyContinue | Where-Object { $_.IPAddress -notlike '127.*' } | ForEach-Object { '{0}|{1}|{2}' -f $_.IPAddress,$a.Name,$p } }"
        r = subprocess.run(['powershell.exe', '-NoProfile', '-Command', ps], stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, creationflags=NO_WINDOW, timeout=8, encoding='utf-8', errors='replace')
        for line in (r.stdout or '').splitlines():
            parts = line.strip().split('|')
            if len(parts) >= 3 and re.fullmatch('\\d+(\\.\\d+){3}', parts[0]):
                out.append((parts[0], parts[1], parts[2] == '1'))
    except Exception:
        pass
    if not out:
        import socket
        try:
            for x in socket.getaddrinfo(socket.gethostname(), None, socket.AF_INET):
                ip = x[4][0]
                if not ip.startswith('127.'):
                    out.append((ip, '', True))
        except OSError:
            pass
    seen = set()
    uniq = []
    for item in sorted(out, key=lambda t: not t[2]):
        if item[0] not in seen:
            seen.add(item[0])
            uniq.append(item)
    return uniq

def read_link_state():
    try:
        link = LINK_STATE
        if link == storage.data_dir() / link.name and (not link.exists()):
            link = storage.legacy_dir() / link.name
        state = json.loads(link.read_text('utf-8-sig'))
        if not isinstance(state, dict) or not state.get('Role'):
            return {'Phase': 'Unreadable', 'Role': 'Unknown'}
        return state
    except FileNotFoundError:
        return {}
    except Exception:
        return {'Phase': 'Unreadable', 'Role': 'Unknown'}

def directlink_path():
    """Position DirectLink.ps1: _EXE in _MEIPASS/cripts) Source package scripts/ EXE with directory."""
    base = getattr(sys, '_MEIPASS', None)
    cands = []
    if base:
        cands.append(Path(base) / 'scripts' / 'DirectLink.ps1')
    cands += [Path(__file__).resolve().parents[1] / 'scripts' / 'DirectLink.ps1', Path(sys.executable).resolve().parent / 'scripts' / 'DirectLink.ps1', Path(sys.executable).resolve().parent / 'DirectLink.ps1']
    for c in cands:
        if c.is_file():
            return c
    raise FileNotFoundError('DirectLink.ps1: Please use a complete web-based compression package or place DirectLink.ps1 in a directory')

def pick_bind_ip(ips):
    st = read_link_state()
    if st.get('Role') == 'Host' and st.get('IP') and any((ip == st['IP'] for ip, _, _ in ips)):
        return st['IP']
    physical = [t for t in ips if t[2]]
    for pool in (physical, list(ips)):
        for ip, _, _ in pool:
            if re.fullmatch('192\\.168\\.(50|51|52)\\.1', ip):
                return ip
        for ip, _, _ in pool:
            try:
                if ipaddress.IPv4Address(ip).is_private:
                    return ip
            except Exception:
                pass
    return '127.0.0.1'

class FailedDialog(tk.Toplevel):

    def __init__(self, app):
        super().__init__(app)
        self.app = app
        self.title('Failed frames (5 attempts)')
        self.geometry('460x360')
        self.transient(app)
        ttk.Label(self, text='The following frame has reached the maximum number of attempts. You can try again or all of them separately after excluding the reason; you can try again only zero and not delete the record.').pack(anchor='w', padx=12, pady=(10, 6))
        self.tree = ttk.Treeview(self, columns=('id', 'pos', 'tries'), show='headings', height=10)
        for c, t, w in (('id', 'Frame ID', 100), ('pos', 'Position', 200), ('tries', 'Number of attempts', 90)):
            self.tree.heading(c, text=t)
            self.tree.column(c, width=w, anchor='center')
        self.tree.pack(fill='both', expand=True, padx=12)
        bar = ttk.Frame(self, padding=10)
        bar.pack(fill='x')
        ttk.Button(bar, text='Retry selected frames', command=self.retry_sel).pack(side='left')
        ttk.Button(bar, text='Retry all', command=self.retry_all).pack(side='left', padx=6)
        ttk.Button(bar, text='Close', command=self.destroy).pack(side='right')
        self.refresh()

    def refresh(self):
        self.tree.delete(*self.tree.get_children())
        if not self.app.c:
            return
        s = self.app.c.status()
        drv = s.get('driver')
        for f in s.get('failed_frames', []):
            pos = f"Shot {f['j']} :: Frames {f['k'] + 1}" if drv == 'shot' else f"frames {f.get('frame', f['id'])}"
            self.tree.insert('', 'end', iid=str(f['id']), values=(f['id'], pos, f['tries']))

    def retry_sel(self):
        if not self.app.c:
            return
        sel = self.tree.selection()
        if not sel:
            return messagebox.showinfo('Retry', 'Please select a frame first.', parent=self)
        try:
            self.app.c.retry_failed(int(sel[0]))
            self.app.report(f'frames {sel[0]} Queued')
        except Exception as e:
            messagebox.showerror('Failed to retry', str(e), parent=self)
        self.refresh()

    def retry_all(self):
        if not self.app.c:
            return
        self.app.c.retry_failed()
        self.app.report('All failed frames have been queued')
        self.refresh()

def pose_xy(row, t, target=False):
    """The same slow motion and three Bézier plugs as film.py post() returns (x, y) (shots.json original coordinates)."""
    t = t + 0.12 * t * (1 - t) * (2 * t - 1)
    k0, k1, kc = ('aim1', 'aim2', 'look') if target else ('from', 'to', 'path')
    a, b = (row[k0], row[k1])
    if kc in row and len(row[kc]) == 2:
        m, n = row[kc]
        u = 1.0 - t
        return (a[0] * u ** 3 + m[0] * 3 * t * u * u + n[0] * 3 * t * t * u + b[0] * t ** 3, a[1] * u ** 3 + m[1] * 3 * t * u * u + n[1] * 3 * t * t * u + b[1] * t ** 3)
    return (a[0] + (b[0] - a[0]) * t, a[1] + (b[1] - a[1]) * t)

class RequeueDialog(tk.Toplevel):
    """Move completed frame back to distribution (backup of original diagram to history)\\) is used to select frames and retrofit them."""

    def __init__(self, app):
        super().__init__(app)
        self.app = app
        self.title('Re-render frames (current job)')
        self.geometry('520x240')
        self.transient(app)
        drv = app.c.state.get('driver', '')
        hint = 'Frame = global frame (photo driven by full continuous frame; generic / command mode by actual frame)' if drv == 'shot' else 'Frame = actual frame (common / command mode)'
        ttk.Label(self, text='Move completed frames back to distribution, backup old maps to task directory\\history\\, which is then recast by the machine.\n' + hint, justify='left').pack(anchor='w', padx=12, pady=(10, 8))
        line = ttk.Frame(self)
        line.pack(fill='x', padx=12)
        ttk.Label(line, text='Frame').pack(side='left')
        self.spec = tk.StringVar(value='')
        ttk.Entry(line, textvariable=self.spec, width=30).pack(side='left', padx=6)
        ttk.Label(line, text='Example: 1-5,9,12', foreground='#666').pack(side='left')
        self.all_var = tk.BooleanVar(value=False)
        ttk.Checkbutton(self, text='Render all completed frames (overlooking the upper frame)', variable=self.all_var).pack(anchor='w', padx=12, pady=8)
        ttk.Label(self, text='Choose Start / Resume to render again. Use Render new version for archived jobs or new quality settings.', foreground='#666').pack(anchor='w', padx=12)
        bar = ttk.Frame(self, padding=10)
        bar.pack(fill='x', side='bottom')
        ttk.Button(bar, text='Start re-render', command=self.go).pack(side='left')
        ttk.Button(bar, text='Cancel', command=self.destroy).pack(side='right')

    def go(self):
        c = self.app.c
        if not c or not c.state:
            return self.destroy()
        try:
            if self.all_var.get():
                n = c.requeue(None)
            else:
                n = c.requeue(parse_free_range(self.spec.get()))
        except Exception as e:
            return messagebox.showerror('Rendering failed', str(e), parent=self)
        self.app.report(f'{n} Frames moved back to distribution (old image backup in task directory history)\\); dots "start / continue" re-simulating')
        self.destroy()

class JobDetailDialog(tk.Toplevel):
    """Task details: Overview + (photo-driven) mirror-by-scenario schedule + mirror path view."""

    def __init__(self, app, job):
        super().__init__(app)
        self.app = app
        self.job = job
        self.rows = []
        self.sel = 0
        self.title(f'Mission details / Mirror route · {job[:8]}')
        self.geometry('980x720')
        self.minsize(840, 620)
        self.transient(app)
        try:
            st = app.c.status() if app.c else {}
            meta = app.c._job_meta(job) if app.c else {}
        except Exception:
            st = {}
            meta = {}
        self.meta = meta or {}
        self.cur = bool(app.c and app.c.state and (app.c.state.get('job') == job))
        drv = self.meta.get('driver', 'shot')
        parts = [f'Tasks {job[:8]}', f'Type {DRIVERS.get(drv, drv)}', f"Title {self.meta.get('title', '—')}"]
        size = self.meta.get('size')
        parts.append(f'Resolution {size[0]}×{size[1]}' if size else 'Resolution Unlimited (command output)')
        parts.append(f"FPS {self.meta.get('fps', '—')}")
        if self.cur and st:
            parts.append(f"{MODE.get(st.get('mode'), st.get('mode'))} • Completed {st.get('done', 0)}/{st.get('total', 0)} • Running {st.get('leased', 0)} • Failure {st.get('failed', 0)}")
        else:
            parts.append('Archived jobs')
        ttk.Label(self, text='  ·  '.join(parts), font=('Segoe UI', 10, 'bold')).pack(anchor='w', padx=14, pady=(10, 2))
        ttk.Label(self, text=f"Engine {self.meta.get('engine') or '—'}     Data {(app.c.root if app.c else '')}\\jobs\\{job}", foreground='#555').pack(anchor='w', padx=14)
        if self.meta and app.c:
            ttk.Label(self, text='Rendering Results  ' + str(outputs.frames(app.c.root, self.meta)), wraplength=900, foreground='#087263').pack(anchor='w', padx=14)
        if drv == 'shot':
            try:
                self.rows = read(app.c.root / 'jobs' / job / 'assets' / 'shots.json')
            except Exception:
                self.rows = []
            box = ttk.Frame(self)
            box.pack(fill='both', expand=True, padx=14, pady=8)
            cols = ('j', 'name', 'sec', 'frames', 'done', 'lens', 'light')
            self.tree = ttk.Treeview(box, columns=cols, show='headings', height=8)
            for c, t, w in (('j', 'Shot', 40), ('name', 'Name', 250), ('sec', 's', 55), ('frames', 'Frame count', 60), ('done', 'Completed', 95), ('lens', 'Focal length (mm)', 65), ('light', 'Lighting', 70)):
                self.tree.heading(c, text=t)
                self.tree.column(c, width=w, anchor='w' if c == 'name' else 'center')
            self.tree.pack(side='left', fill='both', expand=True)
            sb = ttk.Scrollbar(box, orient='vertical', command=self.tree.yview)
            sb.pack(side='right', fill='y')
            self.tree.configure(yscrollcommand=sb.set)
            self.info = tk.StringVar(value='Select a shot to view the PV course')
            ttk.Label(self, textvariable=self.info, foreground='#333').pack(anchor='w', padx=14)
            self.canvas = tk.Canvas(self, height=300, bg='#fbfbfb', highlightthickness=0)
            self.canvas.pack(fill='both', expand=True, padx=14, pady=(4, 12))
            self.canvas.bind('<Configure>', lambda e: self.draw())
            self.tree.bind('<<TreeviewSelect>>', self.on_select)
            self._fill_shots()
        else:
            self.tree = None
            self.canvas = None
            ttk.Label(self, text='Mirror route is available only for the "fim.py + shots.json" mission.\nCurrent tasks are distributed by frame: progress of the generic frame/command template, failure frame, see the host status bar and the " Failure frame details " .', foreground='#555', justify='left').pack(anchor='w', padx=14, pady=24)

    def _fill_shots(self):
        if not self.tree:
            return
        if not self.rows:
            return
        prog = {}
        if self.cur and self.app.c:
            for p in self.app.c.shot_progress():
                prog[p['j']] = p
        if not prog:
            from collections import Counter
            cnt = Counter((int(r.get('j', 0)) for r in self.meta.get('frames', [])))
            prog = {j: dict(frames=n, done=None, leased=0, failed=0) for j, n in cnt.items()}
        for j, row in enumerate(self.rows, 1):
            p = prog.get(j, dict(frames=0, done=None, leased=0, failed=0))
            done_txt = '—' if p.get('done') is None else f"{p['done']}/{p['frames']}"
            if p.get('leased'):
                done_txt += f"Run!{p['leased']}）"
            if p.get('failed'):
                done_txt += f" Fail{p['failed']}"
            self.tree.insert('', 'end', iid=str(j), values=(j, row.get('name', f'Shot{j}'), row.get('seconds', ''), p.get('frames', 0), done_txt, row.get('lens', ''), row.get('light', '')))
        self.tree.selection_set('1')
        self.on_select()

    def on_select(self, event=None):
        if not self.tree:
            return
        sel = self.tree.selection()
        if not sel:
            return
        self.sel = int(sel[0]) - 1
        row = self.rows[self.sel]
        d = self.tree.item(sel[0], 'values')
        mode_txt = 'Bézier three times (with path/ look control points)' if 'path' in row or 'look' in row else 'Line interpolation value (no path/ look control point)'
        self.info.set(f"Shot {sel[0]} · {row.get('name', '')} · {row.get('seconds', '')} sec · {d[3]} Frame . {d[4]} :: Focal length {row.get('lens', '')}mm . Light {row.get('light', '')} · {mode_txt}")
        self.draw()

    def draw(self):
        cv = self.canvas
        if cv is None or not self.rows:
            return
        row = self.rows[self.sel]
        cv.delete('all')
        w = max(cv.winfo_width(), 320)
        h = max(cv.winfo_height(), 180)
        cam = [pose_xy(row, i / 60.0, False) for i in range(61)]
        tgt = [pose_xy(row, i / 60.0, True) for i in range(61)]
        xs = [p[0] for p in cam + tgt]
        ys = [p[1] for p in cam + tgt]
        minx, maxx, miny, maxy = (min(xs), max(xs), min(ys), max(ys))
        spanx, spany = (max(maxx - minx, 1.0), max(maxy - miny, 1.0))
        m = 54
        scale = min((w - 2 * m) / spanx, (h - 2 * m) / spany)
        ox = (w - spanx * scale) / 2.0
        oy = (h - spany * scale) / 2.0

        def px(p):
            return (ox + (p[0] - minx) * scale, h - (oy + (p[1] - miny) * scale))
        cv.create_rectangle(m - 12, m - 12, w - m + 12, h - m + 12, outline='#d0d0d0')
        cv.create_text(14, 14, text=f"Overlooking. {row.get('name', '')} • Coordinated from photots.json", anchor='w', fill='#555')
        cv.create_line(w - 250, 16, w - 210, 16, fill='#0a7d84', width=3)
        cv.create_text(w - 204, 16, text='Camera position', anchor='w', fill='#0a7d84')
        cv.create_line(w - 130, 16, w - 90, 16, fill='#c06b00', width=2, dash=(5, 4))
        cv.create_text(w - 84, 16, text='Look target', anchor='w', fill='#c06b00')
        cv.create_line([c for pt in (px(p) for p in cam) for c in pt], fill='#0a7d84', width=3, smooth=True)
        cv.create_line([c for pt in (px(p) for p in tgt) for c in pt], fill='#c06b00', width=2, dash=(5, 4), smooth=True)
        for t in (0.0, 0.5, 1.0):
            a = px(pose_xy(row, t, False))
            b = px(pose_xy(row, t, True))
            cv.create_line(a[0], a[1], b[0], b[1], fill='#9a9a9a', dash=(2, 3))
        for t, lab in ((0.0, 'Camera start'), (1.0, 'Camera end')):
            x, y = px(pose_xy(row, t, False))
            cv.create_oval(x - 5, y - 5, x + 5, y + 5, fill='#0a5c8a', outline='white')
            cv.create_text(x + 9, y - 10, text=lab, anchor='w', fill='#0a5c8a')
        for t, lab in ((0.0, 'Look start'), (1.0, 'Look end')):
            x, y = px(pose_xy(row, t, True))
            cv.create_rectangle(x - 4, y - 4, x + 4, y + 4, fill='#c06b00', outline='white')
            cv.create_text(x + 9, y + 10, text=lab, anchor='w', fill='#c06b00')
        cv.create_text(14, h - 12, text='Grey-fry lines: point of departure / midpoint / end point camera viewing target direction; curved by three Bézier sampling points 61 by slow motion of film.py', anchor='w', fill='#777')
from .guided import GuidedUI

class App(GuidedUI, DeskUI, LinkUI, tk.Tk):

    def __init__(self):
        super().__init__()
        self.title(f'{APP} V{VERSION} :: Local network rendering')
        height = min(940, self.winfo_screenheight() - 78)
        width = min(1400, self.winfo_screenwidth() - 35)
        self.geometry(f'{width}x{height}')
        self.minsize(min(980, width), min(650, height))
        self.configure(bg='#eef3f7')
        style = ttk.Style(self)
        style.theme_use('clam')
        style.configure('.', font=('Segoe UI', 9), background='#eef3f7', foreground='#183047')
        style.configure('TButton', padding=(9, 4), background='#ffffff', bordercolor='#c8d6e2')
        style.map('TButton', background=[('active', '#d9e9ef')])
        style.configure('Accent.TButton', background='#087263', foreground='white', bordercolor='#087263')
        style.map('Accent.TButton', background=[('active', '#125a70')], foreground=[('active', 'white')])
        style.configure('TNotebook.Tab', padding=(14, 5))
        style.map('TNotebook.Tab', background=[('selected', '#125a70')], foreground=[('selected', 'white')])
        style.configure('Treeview', rowheight=25, fieldbackground='white', background='white')
        style.configure('Treeview.Heading', background='#dbe5ec', font=('Segoe UI', 9, 'bold'))
        style.configure('Horizontal.TProgressbar', background='#087263', troughcolor='#dae5ec')
        self._host_url = ''
        self._control = None
        self.c = None
        self.server = None
        self.hostlock = None
        self.worker = None
        self.wthread = None
        self.events = queue.Queue()
        self.busy = False
        self.closing = False
        self.starting = False
        self._polling = False
        self._worker_fail = 0
        self._worker_down = False
        self._last_ok = ''
        self.protocol('WM_DELETE_WINDOW', self.close)
        ttk.Style(self).configure('Title.TLabel', font=('Segoe UI', 17, 'bold'))
        stored = self._load_settings()
        requested = stored.get('workspace_root') or str(storage.default_root(DATA_DIR))
        self.storage_error = ''
        try:
            paths = storage.provision(requested)
            if getattr(sys, 'frozen', False):
                storage.use_cache(paths.cache)
        except (OSError, ValueError) as exc:
            self.storage_error = str(exc)
            root = Path(requested)
            paths = storage.Layout(root, root / 'Cache', root / 'Results', root / 'Task Records')
        stored.update(workspace_root=str(paths.root), host_root=str(paths.records), worker_cache=str(paths.cache), output_root=str(paths.results))
        custom=stored.get('custom_output','')
        if custom and stored.get('output_workspace')==str(paths.root) and Path(custom).is_dir() and not storage.on_c(custom):
            stored['output_root']=custom
        self.init_link_ui(stored)
        self.init_desk()

        def sv(key, default):
            v = tk.StringVar(value=str(stored.get(key, default)))
            self._sv[key] = v
            return v
        self._sv = {}
        self.resident = sv('resident', '1')
        self.workspace_root = sv('workspace_root', str(paths.root))
        self.host_root = sv('host_root', str(paths.records))
        self.output_root = sv('output_root', '')
        self.output_root.trace_add('write', self._sync_output)
        self.host_ip = sv('host_ip', '127.0.0.1')
        self.port = sv('port', '8765')
        self.task_type = sv('task_type', 'Frame rendering')
        self.model = sv('model', '')
        self.engine = sv('engine', '')
        self.blender = sv('blender', checks.find_blender())
        if not Path(self.blender.get()).is_file():
            self.blender.set(checks.find_blender())
        self.blender.trace_add('write', self._sync_blender)
        self.ffmpeg = sv('ffmpeg', '')
        self.profile = sv('profile', 'draft')
        self.chunk = sv('chunk', '6')
        self.device = sv('device', 'GPU')
        self.samples = sv('samples', '')
        self.res_pct = sv('res_pct', '')
        self.template = sv('template', '')
        self.cmd_fps = sv('cmd_fps', '24')
        self.cmd_size = sv('cmd_size', '')
        self.url = sv('url', '')
        self.key = tk.StringVar(value='')
        self.worker_engine = sv('worker_engine', '')
        self.worker_cache = sv('worker_cache', str(CACHE))
        self.span_vars = {'frames': sv('span_frames', ''), 'shot': sv('span_shot', ''), 'command': sv('span_cmd', '1-24')}
        import socket as _socket, uuid as _uuid
        default_node = re.sub('[^a-zA-Z0-9_.-]', '_', _socket.gethostname())[:50] + '-' + _uuid.uuid4().hex[:6]
        self.worker_node = sv('worker_node', default_node)
        self.last_job = str(stored.get('last_job', '') or '')
        self.link_leftover = bool(stored.get('link_leftover', False))
        self.link_busy = False
        if not self.url.get().strip():
            st = read_link_state()
            peer = st.get('PeerIp') if st.get('Role') == 'Worker' else ''
            self.url.set(f"http://{peer}:{st.get('Port', 8765)}" if peer else 'http://192.168.50.1:8765')
        if isinstance(self._saved_pair, dict) and self._saved_pair.get('url'):
            self.url.set(self._saved_pair['url'])
        self.pair = tk.StringVar(value='Host not started')
        heading = ttk.Frame(self)
        heading.pack(fill='x', padx=18, pady=(10, 0))
        ttk.Label(heading, text=APP, style='Title.TLabel').pack(side='left')
        ttk.Label(heading, text=f'   /   v{VERSION}    ', foreground='#476576').pack(side='left')
        self.header_role = ttk.Label(heading, text='Host', foreground='#126554', font=('Segoe UI', 10, 'bold'))
        self.header_role.pack(side='left')
        ttk.Button(heading, text='Back to role selection', command=self.role_home).pack(side='right')
        linkbar = ttk.Frame(self)
        linkbar.pack(fill='x', padx=18, pady=(6, 0))
        self.link_label = tk.StringVar(value='Direct network: not configured')
        ttk.Label(linkbar, textvariable=self.link_label, foreground='#0a5d84').pack(side='left')
        ttk.Button(linkbar, text='Devices and diagnostics', command=self.diagnostics_window).pack(side='right', padx=6)
        self.btn_restore_net = ttk.Button(linkbar, text='Restore network', command=self.restore_network, width=19)
        self.btn_restore_net.pack(side='right')
        self.btn_setup_net = ttk.Button(linkbar, text='Set up direct link', command=self.setup_network, width=19)
        self.btn_setup_net.pack(side='right', padx=(0, 6))
        self.tabs = ttk.Notebook(self)
        self.tabs.pack(fill='x', padx=18, pady=8)
        host = ttk.Frame(self.tabs, padding=10)
        self.tabs.add(host, text='  Host controls  ')
        host.columnconfigure(1, weight=1)

        def hrow(r, label, var, kind=None):
            l = ttk.Label(host, text=label)
            l.grid(row=r, column=0, sticky='w', padx=(0, 8), pady=2)
            e = ttk.Entry(host, textvariable=var)
            e.grid(row=r, column=1, sticky='ew', pady=2)
            w = {'label': l, 'entry': e}
            if kind:

                def choose():
                    v = filedialog.askdirectory() if kind == 'dir' else filedialog.askopenfilename(filetypes=[('Blender project', '*.blend'), ('Executable files', '*.exe'), ('All files', '*.*')])
                    if v:
                        var.set(v)
                b = ttk.Button(host, text='Browse', command=choose, width=9)
                b.grid(row=r, column=2, sticky='w', padx=(6, 0), pady=2)
                b.help_text = 'Select' + label + '。'
                w['button'] = b
            return w

        def storage_row(panel, r):
            ttk.Label(panel, text='Workspace').grid(row=r, column=0, sticky='w', pady=3)
            line = ttk.Frame(panel)
            line.grid(row=r, column=1, columnspan=2, sticky='ew', pady=3)
            ttk.Entry(line, textvariable=self.workspace_root, state='readonly').pack(side='left', fill='x', expand=True)
            ttk.Button(line, text='Choose workspace', command=self.choose_workspace).pack(side='left', padx=5)
            ttk.Button(line, text='Open workspace', command=self.open_workspace).pack(side='left')
        storage_row(host, 0)
        ttk.Label(host, text='Bind adapter IPv4 / port').grid(row=1, column=0, sticky='w', pady=2)
        line = ttk.Frame(host)
        line.grid(row=1, column=1, columnspan=2, sticky='w', pady=2)
        self.ip_box = ttk.Combobox(line, textvariable=self.host_ip, values=['127.0.0.1'], width=30)
        self.ip_box.pack(side='left')
        ttk.Label(line, text='Port').pack(side='left', padx=(10, 4))
        ttk.Entry(line, textvariable=self.port, width=7).pack(side='left')
        self.btn_host = ttk.Button(line, text='Start host', command=self.host_start)
        self.btn_host.pack(side='left', padx=(10, 4))
        ttk.Button(line, text='Copy pairing details', command=self.copy_pair).pack(side='left')
        ttk.Button(line, text='Paired devices', command=self.forget_all).pack(side='left', padx=4)
        self.pair_label = ttk.Label(host, textvariable=self.pair, foreground='#0a7d84')
        self.pair_label.grid(row=2, column=0, columnspan=3, sticky='w', pady=(2, 4))
        ttk.Label(host, text='Job type').grid(row=3, column=0, sticky='w', pady=2)
        line = ttk.Frame(host)
        line.grid(row=3, column=1, columnspan=2, sticky='w', pady=2)
        tp = ttk.Combobox(line, textvariable=self.task_type, values=list(TYPES.keys()), state='readonly', width=27)
        tp.pack(side='left')
        tp.bind('<<ComboboxSelected>>', lambda e: self.apply_task_type())
        ttk.Button(line, text='Load preset', command=self.load_preset).pack(side='left', padx=(12, 4))
        ttk.Button(line, text='Save preset', command=self.save_preset).pack(side='left')
        ttk.Button(line, text='Project preflight', command=self.check_project).pack(side='left', padx=(5, 0))
        self.preset_note = tk.StringVar(value='Preset only fill tables, do not create jobs')
        ttk.Label(line, textvariable=self.preset_note, foreground='#476576').pack(side='left', padx=9)
        self.w_model = hrow(4, 'Model (.blend)', self.model, 'file')
        self.w_blender = hrow(5, 'Blender executable (blender.exe)', self.blender, 'file')
        self.w_engine = hrow(6, 'Shot script folder (film.py)', self.engine, 'dir')
        ttk.Label(host, text='Render settings').grid(row=7, column=0, sticky='w', pady=2)
        self.opt_cell = ttk.Frame(host)
        self.opt_cell.grid(row=7, column=1, columnspan=2, sticky='w', pady=2)
        self.opt_frames = ttk.Frame(self.opt_cell)
        ttk.Label(self.opt_frames, text='Device').pack(side='left')
        ttk.Combobox(self.opt_frames, textvariable=self.device, values=['GPU', 'CPU'], state='readonly', width=9).pack(side='left', padx=(4, 10))
        ttk.Label(self.opt_frames, text='Sample override').pack(side='left')
        ttk.Entry(self.opt_frames, textvariable=self.samples, width=6).pack(side='left', padx=(4, 10))
        ttk.Label(self.opt_frames, text='Resolution scale %').pack(side='left')
        ttk.Entry(self.opt_frames, textvariable=self.res_pct, width=5).pack(side='left', padx=(4, 10))
        ttk.Label(self.opt_frames, text='Empty = With the .blend file setting itself', foreground='#666').pack(side='left')
        self.opt_cmd = ttk.Frame(self.opt_cell)
        ttk.Label(self.opt_cmd, text='FPS').pack(side='left')
        ttk.Entry(self.opt_cmd, textvariable=self.cmd_fps, width=6).pack(side='left', padx=(4, 10))
        ttk.Label(self.opt_cmd, text='Expected resolution (optional, e.g. 1920x1080)').pack(side='left')
        ttk.Entry(self.opt_cmd, textvariable=self.cmd_size, width=12).pack(side='left', padx=(4, 10))
        self.opt_shot = ttk.Frame(self.opt_cell)
        ttk.Label(self.opt_shot, text='Mode').pack(side='left')
        ttk.Combobox(self.opt_shot, textvariable=self.profile, values=['preview', 'draft', 'final'], state='readonly', width=8).pack(side='left', padx=(4, 10))
        ttk.Label(self.opt_shot, text='Preview = one per mirror; Draft = low-clean dynamic; final = official', foreground='#666').pack(side='left')
        ttk.Label(host, text='Frame range / batch size').grid(row=8, column=0, sticky='w', pady=2)
        line = ttk.Frame(host)
        line.grid(row=8, column=1, columnspan=2, sticky='w', pady=2)
        self.span_entry = ttk.Entry(line, textvariable=self.span_vars['frames'], width=22)
        self.span_entry.pack(side='left')
        ttk.Label(line, text='Batch limit').pack(side='left', padx=(10, 4))
        ttk.Entry(line, textvariable=self.chunk, width=5).pack(side='left')
        ttk.Checkbutton(line, text='Adaptive batching', variable=self.smart, command=self.schedule_mode).pack(side='left', padx=5)
        ttk.Checkbutton(line, text='Keep Blender running', variable=self.resident, onvalue='1', offvalue='0', command=self.resident_changed).pack(side='left', padx=4)
        self.span_hint = ttk.Label(line, text='', foreground='#666')
        self.span_hint.pack(side='left', padx=10)
        ttk.Label(host, text='New job pictures and videos').grid(row=9, column=0, sticky='w', pady=2)
        self.output_entry = ttk.Entry(host, textvariable=self.output_root, state='readonly')
        self.output_entry.grid(row=9, column=1, columnspan=2, sticky='ew', pady=2)
        self.lbl_tpl = ttk.Label(host, text='Command template')
        self.lbl_tpl.grid(row=10, column=0, sticky='w', pady=2)
        self.tpl_entry = ttk.Entry(host, textvariable=self.template)
        self.tpl_entry.grid(row=10, column=1, columnspan=2, sticky='ew', pady=2)
        self.tpl_hint = ttk.Label(host, text='Placeholder:{blender} {blend} {frame} {fid} {out} {outdir} {stem}Example:{blender}" -b "{blend}" -o "{outdir}/f_" -F PNG -f {frame}', foreground='#666')
        self.tpl_hint.grid(row=11, column=0, columnspan=3, sticky='w')
        bar = ttk.Frame(host)
        bar.grid(row=12, column=0, columnspan=3, sticky='w', pady=(8, 3))
        for title, fun in [('Preflight', lambda: self.prepare(True)), ('Validate and prepare', self.prepare), ('Start / Resume', lambda: self.host_mode('running')), ('Pause dispatch', lambda: self.host_mode('paused')), ('Render on host', self.local_worker), ('Retry failed frames', self.retry)]:
            ttk.Button(bar, text=title, command=fun, style='Accent.TButton' if title in ('Preflight', 'Start / Resume') else 'TButton').pack(side='left', padx=(0, 4))
        bar = ttk.Frame(host)
        bar.grid(row=13, column=0, columnspan=3, sticky='w', pady=3)
        for title, fun in [('Add to queue', lambda: self.prepare(enqueue=True)), ('Queue and history', self.show_queue), ('Re-render frames...', self.requeue_frames), ('Render new version...', self.repeat_job), ('Job details / camera path', self.show_job_detail)]:
            ttk.Button(bar, text=title, command=fun).pack(side='left', padx=(0, 4))
        bar = ttk.Frame(host)
        bar.grid(row=14, column=0, columnspan=3, sticky='w', pady=3)
        for title, fun in [('Failed frame details', self.show_failures), ('Archive current job', self.archive_job), ('Package portable Blender', self.pack_runtime), ('Open output folder', self.open_results), ('Assemble complete frame sequence', self.encode)]:
            ttk.Button(bar, text=title, command=fun).pack(side='left', padx=(0, 4))
        self.w_ffmpeg = hrow(15, 'Host FFmpeg (optional, video output)', self.ffmpeg, 'file')
        work = ttk.Frame(self.tabs, padding=10)
        self.tabs.add(work, text='  Worker / Subplane  ')
        self.worker_panel = work
        self.host_panel = host
        work.columnconfigure(1, weight=1)

        def wrow(r, label, var, kind=None, button=None):
            ttk.Label(work, text=label).grid(row=r, column=0, sticky='w', padx=(0, 8), pady=3)
            ttk.Entry(work, textvariable=var, show='●' if var is self.key else '').grid(row=r, column=1, sticky='ew', pady=3)
            if kind:

                def choose():
                    v = filedialog.askdirectory() if kind == 'dir' else filedialog.askopenfilename(filetypes=[('Blender project', '*.blend'), ('Executable files', '*.exe'), ('All files', '*.*')])
                    if v:
                        var.set(v)
                browse = ttk.Button(work, text='Browse', command=choose, width=6)
                browse.help_text = 'Select' + label + '。' + ('When left empty, use the kernel packaged by the host.' if r == 4 else 'The material is temporarily stored at the time of calculation, and the host collection is confirmed and cleaned up on a case-by-case basis.')
                browse.grid(row=r, column=2, padx=(6, 0))
            elif button:
                ttk.Button(work, text=button[0], command=button[1], width=24).grid(row=r, column=2, padx=(6, 0))
        self.network_panel(work)
        wrow(2, 'Host address', self.url, button=('Paste pairing details', self.paste_pair))
        wrow(3, 'Manual pairing code (optional)', self.key)
        wrow(4, 'Local Blender (optional)', self.worker_engine, 'file')
        storage_row(work, 5)
        line = ttk.Frame(work)
        line.grid(row=6, column=0, columnspan=3, sticky='w', pady=10)
        ttk.Button(line, text='Test connection', command=self.test_connection).pack(side='left', padx=(0, 6))
        ttk.Button(line, text='Join rendering', style='Accent.TButton', command=self.remote_worker).pack(side='left', padx=(0, 6))
        ttk.Button(line, text='Stop after current frame', command=self.stop_worker).pack(side='left', padx=(0, 8))
        ttk.Checkbutton(line, text='Keep Blender running', variable=self.resident, onvalue='1', offvalue='0', command=self.resident_changed).pack(side='left', padx=4)
        ttk.Label(line, text='The kernel remains can be downloaded automatically.', foreground='#476576').pack(side='left')
        bar = ttk.Frame(self, padding=(18, 2))
        bar.pack(fill='x')
        self.status = tk.StringVar(value='The host is not connected to the work machine.')
        ttk.Label(bar, textvariable=self.status, font=('Segoe UI', 10, 'bold'), wraplength=width - 60, justify='left').pack(anchor='w')
        self.progress = ttk.Progressbar(bar, maximum=100)
        self.progress.pack(fill='x', pady=3)
        table = ttk.Frame(self)
        table.pack(fill='x', padx=18, pady=(0, 5))
        self.tree = ttk.Treeview(table, columns=('name', 'link', 'gpu', 'vram', 'task', 'done', 'avg', 'eta', 'detail'), show='headings', height=3 if height < 830 else 4)
        for col, name, w in [('name', 'Computer', 102), ('link', 'Connection', 48), ('gpu', 'GPU', 154), ('vram', 'VRAM', 105), ('task', 'Current frame', 94), ('done', 'Completed / General Frame', 98), ('avg', 'Avg. time', 66), ('eta', 'Batch ETA', 77), ('detail', 'Worker status', 168)]:
            self.tree.heading(col, text=name)
            self.tree.column(col, width=w, anchor='center' if col != 'detail' else 'w')
        self.tree.tag_configure('offline', foreground='#798794')
        self.tree.tag_configure('online', foreground='#086953')
        scroll = ttk.Scrollbar(table, orient='vertical', command=self.tree.yview)
        self.tree.configure(yscrollcommand=scroll.set)
        scroll.pack(side='right', fill='y')
        self.tree.pack(side='left', fill='x', expand=True)
        self.log = tk.Text(self, height=8, state='disabled', font=('Consolas', 9), wrap='word')
        self.log.pack(fill='both', expand=True, padx=18, pady=(0, 10))
        self.init_guided(heading, linkbar, bar)
        self.apply_task_type()
        self.refresh_link_label()
        self.role_page()
        self.tabs.bind('<<NotebookTabChanged>>', self.tab_changed)
        self.after(200, self.drain)
        self.after(1200, self.poll)
        self.after(700, self._check_leftover_link)
        self._refresh_ips_async()

    def destroy(self):
        self.closing = True
        if getattr(self,'worker',None) and (self.worker_active() or getattr(self.worker,'proc',None)):
            self.worker.interrupt()
        if hasattr(getattr(self,'firewall_session',None),'close'):
            self.firewall_session.close()
            self.firewall_session=None
        if hasattr(self, "_studio"): self._studio.close()
        if self.c:
            from .bootstrap import revoke
            revoke(self.c)
        if self._control:
            self._control.close()
            self._control = None
        if self._announce:
            self._announce.close()
            self._announce = None
        for timer in self.tk.splitlist(self.tk.call('after', 'info')):
            self.tk.call('after', 'cancel', timer)
        super().destroy()

    def _load_settings(self):
        try:
            path=SETTINGS
            if path.name=='workspace-settings-v180.json' and not path.exists():
                path=DATA_DIR/'workspace-settings.json'
            if path == storage.data_dir() / path.name and (not path.exists()):
                path = DATA_DIR / 'settings.json'
                if not path.exists():
                    path = storage.legacy_dir() / 'settings.json'
            if not path.exists() and SETTINGS.name=='workspace-settings-v180.json' and DATA_DIR.parent.name=='DualRender Data':
                other=DATA_DIR.parent.parent/'\u53cc\u673a\u6e32\u67d3\u53f0\u6570\u636e'/DATA_DIR.name
                for name in ('workspace-settings-v180.json','workspace-settings.json'):
                    if not (other/name).is_file():continue
                    prefs=json.loads((other/name).read_text('utf-8-sig'))
                    if prefs.get('workspace_root') and Path(prefs['workspace_root']).is_dir():
                        return {k:prefs[k] for k in ('workspace_root','blender','ffmpeg','last_job','custom_output','output_workspace') if k in prefs}
            return json.loads(path.read_text('utf-8-sig'))
        except Exception:
            return {}

    def save_settings(self):
        try:
            DATA_DIR.mkdir(parents=True, exist_ok=True)
            data = {k: v.get() for k, v in self._sv.items() if k not in ('host_root', 'worker_cache', 'output_root')}
            data['smart'] = self.smart.get()
            data['partner'] = self._saved_pair
            data['last_job'] = getattr(self, 'last_job', '')
            data['link_leftover'] = bool(getattr(self, 'link_leftover', False))
            data['custom_output']=self.output_root.get()
            data['output_workspace']=self.workspace_root.get()
            lan.write_json(storage.writable_path(SETTINGS), data)
            return True
        except (OSError, ValueError) as e:
            self.report('Set save failed:' + str(e))
            return False

    def workspace_ready(self):
        try:
            paths = storage.layout(self.workspace_root.get())
            if self.storage_error or not all((p.is_dir() for p in paths[1:])):
                raise ValueError(self.storage_error or 'Data disc or subdirectories are not available. Please return the disk or re-select the general directory.')
            return True
        except (OSError, ValueError) as exc:
            messagebox.showerror('Total directory not available', str(exc))
            return False

    def open_workspace(self):
        if self.workspace_ready():
            try:
                os.startfile(self.workspace_root.get())
            except OSError as exc:
                messagebox.showerror('Open failed', str(exc))

    def choose_workspace(self):
        if self.c or self.server or self.worker_active() or self.starting or self.busy or self._link_wait or self.link_busy:
            return messagebox.showinfo('Choose workspace', 'A host is running. Close and reopen the application to select a workspace. Stop worker participation and wait for current work first.')
        current = self.workspace_root.get()
        selected = filedialog.askdirectory(title='Select General Directory . Automatically create temporary caches, renderings and task logs', initialdir=current if Path(current).is_dir() else None)
        if not selected:
            return
        try:
            paths = storage.provision(selected)
            if self.c or self.server or self.worker_active() or self.starting or self.busy:
                raise ValueError('The machine has begun its work and cannot be replaced for the time being.')
            old_output=self.output_root.get()
            self.workspace_root.set(str(paths.root))
            self.output_root.set(str(paths.results))
            if not self.save_settings():
                self.workspace_root.set(current)
                self.output_root.set(old_output)
                raise OSError('Cannot remember settings. Original master directory is kept.')
            self.host_root.set(str(paths.records))
            self.worker_cache.set(str(paths.cache))
            view=getattr(self,'_studio',None)
            if view:
                from .continuity import history_hint
                view.last_hint=history_hint(paths.records)
            self.storage_error = ''
            if getattr(sys, 'frozen', False):
                storage.use_cache(paths.cache)
            self.machine_note.set(checks.startup(str(paths.records), str(paths.cache), self.blender.get() or self.worker_engine.get()))
            self.report('Workspace changed. Original jobs and frames remain in the old workspace. Select it again to resume.')
            self.refresh_guide()
        except (ValueError, OSError) as exc:
            messagebox.showerror('Total directory not available', str(exc))

    def _sync_output(self, *args):
        if self.c:
            self.c.default_output_root = self.output_root.get().strip()
    PROJECT_FIELDS = ('task_type', 'model', 'engine', 'blender', 'ffmpeg', 'profile', 'chunk', 'device', 'samples', 'res_pct', 'template', 'cmd_fps', 'cmd_size', 'span_shot', 'span_frames', 'span_cmd')

    def save_preset(self):
        filename = filedialog.asksaveasfilename(initialdir=self.host_root.get(), title='Save project preset', defaultextension='.json', filetypes=[('DualRender Project', '*.json')])
        if not filename:
            return
        try:
            data = {k: self._sv[k].get() for k in self.PROJECT_FIELDS}
            lan.write_json(storage.writable_path(filename), {'format': 'DualRender/1', 'fields': data, 'smart': self.smart.get()})
            self.preset_note.set('Saved  ' + Path(filename).stem[:24])
        except Exception as e:
            messagebox.showerror('Save preset failed', str(e))

    def load_preset(self):
        if self.busy or self.starting:
            return messagebox.showinfo('Load preset', 'Please wait for the current operation to be completed.')
        filename = filedialog.askopenfilename(title='Load project preset', filetypes=[('DualRender Project', '*.json')])
        if not filename:
            return
        try:
            path = Path(filename)
            data = read(path)
            fields = data.get('fields', {})
            from .projects import normalize_kind
            if isinstance(fields, dict):
                fields['task_type'] = normalize_kind(fields.get('task_type'))
            if data.get('format') != 'DualRender/1' or fields.get('task_type') not in TYPES or (not all((isinstance(x, str) for x in fields.values()))) or (fields.get('profile', 'draft') not in ('preview', 'draft', 'final')):
                raise ValueError('Invalid pre-format or version of the project')
            if fields['task_type'] == 'Command template' and (not messagebox.askyesno('Validate command template', 'This preset contains commands, which are checked and then loaded.\n\n' + fields.get('template', ''), default='no')):
                return
            for k in ('model', 'engine', 'blender', 'ffmpeg'):
                if fields.get(k) and (not Path(fields[k]).is_absolute()):
                    fields[k] = str((path.parent / fields[k]).resolve())
            for k in self.PROJECT_FIELDS:
                if k in fields:
                    self._sv[k].set(fields[k])
            self.apply_task_type()
            if not self.c or not self.c.state:
                self.smart.set(bool(data.get('smart', True)))
                if self.c:
                    self.c.smart = self.smart.get()
            self._preset_file = str(path)
            self.preset_note.set('Loaded  ' + path.stem[:24])
            self.report('Presets to be filled in. Please check "start work" and have the same task.')
        except Exception as e:
            messagebox.showerror('Loading preset failed', str(e))

    def apply_task_type(self):
        d = TYPES.get(self.task_type.get(), 'frames')
        self.opt_frames.pack_forget()
        self.opt_cmd.pack_forget()
        self.opt_shot.pack_forget()
        show_engine = d == 'shot'
        show_tpl = d == 'command'
        for w in self.w_engine.values():
            if show_engine:
                w.grid()
            else:
                w.grid_remove()
        if show_tpl:
            self.lbl_tpl.grid()
            self.tpl_entry.grid()
            self.tpl_hint.grid()
        else:
            self.lbl_tpl.grid_remove()
            self.tpl_entry.grid_remove()
            self.tpl_hint.grid_remove()
        if d == 'frames':
            self.opt_frames.pack(anchor='w')
            self.span_entry.configure(textvariable=self.span_vars['frames'])
            self.span_hint.configure(text='Blank = all frames; Example: 1-120 or 1,3,5-10')
            self.w_model['label'].configure(text='Model (.blend)')
            self.w_blender['label'].configure(text='Blender executable (blender.exe)')
        elif d == 'command':
            self.opt_cmd.pack(anchor='w')
            self.span_entry.configure(textvariable=self.span_vars['command'])
            self.span_hint.configure(text='Required: 1-24 or 1,3-5-10 ({frame}= frame number.{fid}= Frame id')
            self.w_model['label'].configure(text='Model (.blend, optional)')
            self.w_blender['label'].configure(text='Blender executable (optional)')
        else:
            self.opt_shot.pack(anchor='w')
            self.span_entry.configure(textvariable=self.span_vars['shot'])
            self.span_hint.configure(text='Global frame number, blank = all; preview one per mirror')
            self.w_model['label'].configure(text='Model (.blend)')
            self.w_blender['label'].configure(text='Blender executable (blender.exe)')
        if hasattr(self, 'host_panel') and self._role == 'host':
            self.tabs.configure(height=0)
            self.update_idletasks()
            self.tabs.configure(height=self.host_panel.winfo_reqheight())

    def _detect_ips(self):
        ips = list_local_ips()
        self.events.put(('ips', ips))

    def direct_url(self):
        st = read_link_state()
        if st.get('Role') == 'Worker' and st.get('PeerIp') and (st.get('Phase', 'Active') == 'Active'):
            return lan.service_url(st['PeerIp'], st.get('Port', 8765))
        return ''

    def _update_ips(self, ips):
        self._interfaces = [ip for ip, name, physical in ips if physical and lan.local_address(ip)]
        if self._role == 'worker' and (not self._link_wait) and (not self._known_hosts) and (not self._paired_client):
            self._net_retry = 0
        self.adapter_note.set('   ·   '.join((f'{name}  {ip}' for ip, name, physical in ips if physical)) or 'No local area network (LAN) addresses have been detected. Check the network line or Wi-Fi.')
        mapping = {ip: (f'{ip}  [{name}]' if name else ip) + ('' if phys else ' :: Virtual') for ip, name, phys in ips}
        self.ip_box.configure(values=list(mapping.values()) or ['127.0.0.1'])
        if not (self.server or self.starting):
            cur = parse_ip(self.host_ip.get())
            if cur in mapping:
                self.host_ip.set(mapping[cur])
            elif not cur or cur == '127.0.0.1' or (self._interfaces and cur not in mapping and (not self.starting)):
                best = pick_bind_ip(ips)
                self.host_ip.set(mapping.get(best, best))
        st = read_link_state()
        if st.get('Role') == 'Worker' and st.get('PeerIp') and (self.url.get().strip() in ('', 'http://192.168.50.1:8765')):
            self.url.set(f"http://{st['PeerIp']}:{st.get('Port', 8765)}")

    def _refresh_ips_async(self):
        threading.Thread(target=self._detect_ips, daemon=True).start()

    def refresh_link_label(self):
        st = read_link_state()
        if not st:
            self.link_label.set('Direct network: not configured. Set up only for a new Ethernet link; skip on an existing LAN.')
            return
        role = 'Host' if st.get('Role') == 'Host' else 'Worker'
        if st.get('Phase') == 'Unreadable':
            self.link_label.set('Direct-link backup cannot be read. Check the backup before changing network settings.')
            return
        if st.get('Phase') in ('Preparing', 'Restoring'):
            self.link_label.set(f"Direct-link setup incomplete · {st.get('Alias', '')} • Please try again to restore the network.")
            return
        alias = f"（{st.get('Alias')}）" if st.get('Alias') else ''
        extra = ' • Multi-node /24 rules' if st.get('Multi') else ''
        self.link_label.set(f"Direct network:{role} {st.get('IP')}{alias} to peer {st.get('PeerIp', '—')} Port {st.get('Port', 8765)}{extra} • Recover when exiting")

    def _set_bind_ip(self, ip):
        self.host_ip.set(str(ip))

    def _check_leftover_link(self):
        if self.closing:
            return
        dialog = getattr(self, '_rehearsal', None)
        if dialog and dialog.winfo_exists():
            self.after(1000, self._check_leftover_link)
            return
        st = read_link_state()
        if not st or not (self.link_leftover or st.get('ManagedByApp') or st.get('Phase') in ('Preparing', 'Restoring')):
            return
        role = 'Host' if st.get('Role') == 'Host' else 'Worker'
        if messagebox.askyesno('Last direct network not resumed', f"""The network setup was not restored after the last site was detected:\n\n{role}  {st.get('IP')}（{st.get('Alias', '')}& Opposite {st.get('PeerIp', '')}\n\nRestore the original network setup now?\nSelect "No " to keep the direct-link configuration in use, which will still be recalled next time you start."""):
            self.restore_network(confirm=False)

    def _run_link_script(self, role, extra_args=None, timeout=240):
        """Starts the group web script (self-requesting UAC within the script; Auto will interact in the new administrator window) and turns on the ResultFile to get results."""
        script = directlink_path()
        fd, res = tempfile.mkstemp(prefix='dr-link-', suffix='.json')
        os.close(fd)
        try:
            os.unlink(res)
        except OSError:
            pass
        args = ['powershell.exe', '-NoProfile', '-ExecutionPolicy', 'Bypass', '-File', str(script), '-Role', role, '-Port', '8765' if role == 'Restore' else str(self.port.get().strip() or 8765)]
        if extra_args:
            args += list(extra_args)
        args += ['-ResultFile', res]
        flags = getattr(subprocess, 'CREATE_NEW_CONSOLE', 0)
        subprocess.Popen(args, creationflags=flags)
        end = time.time() + timeout
        data = None
        while time.time() < end:
            time.sleep(0.25)
            if os.path.exists(res):
                try:
                    data = read(res)
                    break
                except Exception:
                    continue
        try:
            os.unlink(res)
        except OSError:
            pass
        return data

    def _launch_link_job(self, role, extra, title):
        if self.link_busy:
            return
        if role != 'Restore':
            try:
                if not 1 <= int(self.port.get().strip() or 8765) <= 65535:
                    raise ValueError
            except ValueError:
                return messagebox.showerror('Network failed', 'The port must have 1-65535 integers')
        self.link_busy = True
        self.btn_setup_net.state(['disabled'])
        self.btn_restore_net.state(['disabled'])
        self.status.set(f'{title}: Confirm in the popup PowerShell window (will request administrator permission)...')
        self.report(f'Action!{title}: Group web script window opened, please use the hint (netcard/ input)')

        def work():
            try:
                data = self._run_link_script(role, extra, 300)
            except Exception as e:
                data = {'Status': 'error', 'Message': str(e)}
            self.events.put(('link_done', (role, title, data)))
        threading.Thread(target=work, daemon=True).start()

    def setup_network(self):
        if self.link_busy:
            return
        st = read_link_state()
        if st:
            self.refresh_link_label()
            return messagebox.showinfo('Set up direct link', f"""This computer has an existing direct-link configuration: {st.get('Role')} {st.get('IP')}。\nIf you need to reconfigure the network, please click "Restore network" before regrouping the network.""")
        self.save_settings()
        role = 'Worker' if self.tabs.index('current') == 1 else 'Host'
        if self.server or self.starting or self.worker_active():
            return messagebox.showinfo('Set up direct link', 'Stop the work machine or exit the host and configure the direct-link card.')
        self._launch_link_job(role, [], 'Set up direct link')

    def restore_network(self, confirm=True):
        if self.link_busy:
            return
        st = read_link_state()
        if not st:
            self.link_leftover = False
            self.refresh_link_label()
            return messagebox.showinfo('Restore network', 'There are no direct-link settings that need to be restored.')
        if confirm and (not messagebox.askyesno('Restore network', f"Restore original network settings?\n\nRemove direct connection IP {st.get('IP')} And the firewall rules.{st.get('RuleName', '')}) and restore the original DHCP/ static configuration of the card.")):
            return
        self._launch_link_job('Restore', ['-Yes'], 'Restore network')

    def _on_link_done(self, v):
        role, title, data = v
        self.link_busy = False
        self.btn_setup_net.state(['!disabled'])
        self.btn_restore_net.state(['!disabled'])
        self.refresh_link_label()
        if LINK_STATE.exists():
            self.link_leftover = True
            if data and data.get('Action') == 'restore' and (data.get('Status') in ('ok', 'none')):
                data = {'Status': 'error', 'Message': 'Please check the net card and try again.'}
        if not data:
            self.report(f'{title}: Script result not received (windows may be closed directly or administrator authorization not completed)')
            self.save_settings()
            self.refresh_link_label()
            return
        status = str(data.get('Status', ''))
        msg = str(data.get('Message', ''))
        if status in ('error', 'denied'):
            self.report(f'{title}Failed:{msg}')
            self.save_settings()
            self.refresh_link_label()
            return messagebox.showwarning(title, msg or 'Group web script execution failed')
        if status == 'ok' and data.get('Action') == 'setup':
            self.link_leftover = True
            r, ip, peer, port = (data.get('Role'), data.get('IP'), data.get('PeerIp'), data.get('Port', 8765))
            if r == 'Host':
                self._set_bind_ip(ip)
                self.report(f"""Network complete: this is host {ip}（{data.get('Alias', '')}. Please "start the host" at the "host management" point and copy the paired information to the side.""")
                self.status.set(f'Grouping network completed: host {ip}; dot "start the host" and the side-to-side is automatically discovered after selecting "I am the side-to-side"')
            else:
                self.url.set(f'http://{peer}:{port}')
                self.report(f'Network complete: This is the second-in-command. {ip}Host Address {self.url.get()}. Please confirm two computer paired confirmation dialogs.')
                self.status.set(f'Grouping complete: this is the second-in-command {ip} Host {peer}; manual participation once pairing is confirmed.')
            self._refresh_ips_async()
            if r == 'Worker' and self._role == 'worker':
                self._net_retry = 0
                self._auto_offer = True
                self._known_hosts = []
                self.find_hosts()
        elif status == 'ok' and data.get('Action') == 'restore':
            self.link_leftover = False
            self.report('The original network setup has been restored (the direct IP and firewall rules have been removed).')
            self.status.set('The original network setup has been restored.')
            self._refresh_ips_async()
        elif status == 'none':
            self.link_leftover = False
            self.report('There are no direct-link settings that need to be restored.')
        elif status == 'cancelled':
            self.report(f'{title}Canceled, no network settings changed.')
        elif status == 'exists':
            self.report('This computer has an existing direct-link configuration: ' + msg)
            messagebox.showinfo(title, msg + '\nIf you need to reconfigure, please start with "restoring the network".' if msg else 'Direct Ethernet connection ready.')
        else:
            self.report(f'{title}：{msg or status}')
        self.save_settings()
        self.refresh_link_label()

    def report(self, msg):
        self.events.put(('log', str(msg)))

    def drain(self):
        while True:
            try:
                k, v = self.events.get_nowait()
            except queue.Empty:
                break
            if k == 'log':
                self._log(v)
            elif k == 'control' and self.c:
                self.smart.set(self.c.smart)
                self.show_status(self.c.status())
                self.report(v)
                self.load_history()
            elif k == 'status':
                self.show_status(v)
            elif k == 'view_status':
                self._polling = False
                client, st, err = v
                if self._role == 'worker' and client is self._paired_client and (not self.worker_active()) and (not self._link_wait):
                    if err:
                        self._on_worker_fail(err)
                        if self._worker_down:
                            self._paired_client = None
                            self._net_retry = 0
                    else:
                        self._on_worker_status(st)
            elif k == 'worker_status':
                self._on_worker_status(v)
            elif k == 'worker_fail':
                self._on_worker_fail(v)
            elif k == 'done':
                self.busy = False
            elif k == 'error':
                self.status.set('Operation failed, see log')
                messagebox.showerror('Operation failed', v)
            elif k == 'host_ready':
                self._host_ready(v)
            elif k == 'host_error':
                self._host_error(v)
            elif k == 'progress_text':
                self.status.set(v)
            elif k == 'ips':
                self._update_ips(v)
            elif k in ('hardware', 'transfer', 'history', 'frame_audit', 'project_health'):
                self.desk_event(k, v)
            elif k == 'reload_history':
                self.after(100, self.load_history)
            elif k == 'gpu':
                self.gpu_note.set(v)
                self.refresh_hardware()
                self.report(v)
            elif k == 'machine':
                if self.storage_error:
                    self.machine_note.set('The master directory is not available, re-select a non-C directory')
                else:
                    self.machine_note.set(checks.startup(self.host_root.get(), self.worker_cache.get(), self.blender.get() or self.worker_engine.get()))
            elif k == 'reconnected':
                info, client = v
                if self._saved_pair.get('id') == info['id']:
                    self._paired_client = client
                    self._saved_pair['url'] = client.url
                    self.url.set(client.url)
                    self.report('Reconnected to original host ' + client.url)
                    self.save_settings()
            elif k == 'network':
                self.network_result(v)
            elif k == 'pair_prompt':
                self.host_prompt(v)
            elif k == 'preflight':
                messagebox.showinfo('Check.', '\n'.join(v) + '\n\nNo tasks created, no rendering started.')
            elif k == 'link_done':
                self._on_link_done(v)
        self.after(200, self.drain)
        self.refresh_guide()

    def _log(self, msg):
        self.log.configure(state='normal')
        self.log.insert('end', time.strftime('%H:%M:%S ') + msg + '\n')
        self.log.see('end')
        self.log.configure(state='disabled')

    def run_bg(self, fn):
        if self.busy:
            messagebox.showinfo('Please wait.', 'Another host operation is not finished')
            return
        self.busy = True

        def f():
            try:
                fn()
            except Exception as e:
                self.report(str(e))
                self.events.put(('error', str(e)))
            finally:
                self.events.put(('done', None))
        threading.Thread(target=f, daemon=True).start()

    def need_host(self):
        if not self.c:
            raise ValueError('Please start the host first.')

    def host_release(self):
        if self.starting or self.link_busy or self.busy or self._link_wait:
            return False
        if self.c and self.c.state and self.c.state.get('mode')=='running':
            return False
        if self.worker_active() or (self.c and (self.c.queue_running or self.c.status()['leased'])):
            return False
        try:
            if self._control:
                self._control.close(); self._control=None
            if self._announce:
                self._announce.close(); self._announce=None
            if self.server:
                self.server.shutdown(); self.server.server_close(); self.server=None
            if self.hostlock:
                self.hostlock.close(); self.hostlock=None
        except Exception:
            return False
        self.c=None
        self._host_url=''
        try:
            self.btn_host.state(['!disabled'])
        except Exception:
            pass
        return True

    def host_start(self,local_only=False):
        if not self.workspace_ready():
            return
        if self.worker_active() or self._link_wait:
            return messagebox.showinfo('Host', 'Stop the worker or wait for the connection operation to finish.')
        if self.server:
            return messagebox.showinfo('Host', 'Host is already running')
        if self.starting:
            return
        try:
            ip = '127.0.0.1' if local_only else parse_ip(self.host_ip.get())
            port = 0 if local_only else int(self.port.get())
            addr = ipaddress.IPv4Address(ip)
            if not local_only and not 1 <= port <= 65535:
                raise ValueError('Port Expire')
            if not (addr.is_private or addr.is_link_local or addr.is_loopback) or addr.is_unspecified:
                raise ValueError('Only private IPv4 addresses or home rings are allowed to return to the address.')
            root = storage.writable_path(self.host_root.get().strip() or default_host_root())
        except Exception as e:
            return messagebox.showerror('Start failed', str(e))
        self.starting = True
        self.btn_host.state(['disabled'])
        self.status.set('Starting host and checking completed frame...')
        self.save_settings()

        def work():
            lock = None
            try:
                root.mkdir(parents=True, exist_ok=True)
                lock = (root / 'host.lock').open('a+b')
                if lock.tell() == 0:
                    lock.write(b'0')
                    lock.flush()
                lock.seek(0)
                import msvcrt
                try:
                    msvcrt.locking(lock.fileno(), msvcrt.LK_NBLCK, 1)
                except OSError:
                    raise ValueError('This data directory has a host process running')

                def prog(n, total):
                    self.events.put(('progress_text', f'Checking completed frames {n}/{total}... (the first upgrade will be fully verified, and the index will be applied in seconds)'))
                c = Coordinator(root, progress=prog)
                server = start_server(c, ip, port)
                self.events.put(('host_ready', (c, server, lock, ip, server.server_port)))
            except Exception as e:
                try:
                    if lock:
                        lock.close()
                except Exception:
                    pass
                self.events.put(('host_error', str(e)))
        threading.Thread(target=work, daemon=True).start()

    def _sync_blender(self, *args):
        if self.c:
            self.c.local_blender = self.blender.get().strip()

    def _host_ready(self, v):
        c, server, lock, ip, port = v
        self.starting = False
        self.btn_host.state(['!disabled'])
        self.c, self.server, self.hostlock = (c, server, lock)
        if c.state:
            self.last_job = c.state['job']
        self._host_url = f'http://{ip}:{port}'
        self._role = 'host'
        self.tabs.select(0)
        self.tabs.tab(1, state='disabled')
        if not self.advanced:
            self.display_mode(False)
        self.c.hardware = self._gpu
        self._sync_blender()
        self._sync_output()
        self.c.workspace_root = self.workspace_root.get()
        self.announce_host(ip, port)
        try:
            self._control = control.HostControl(c, lambda msg: self.events.put(('control', msg)))
            self.report('CLI / MCP Ready for Session ' + self._control.identity)
        except Exception as exc:
            self.report('Launching CLI/ MCP failed:' + str(exc))
        self.btn_host.state(['disabled'])
        self.url.set(f'http://{ip}:{port}')
        self.key.set(c.token)
        self.pair.set(f'Host address {self.url.get()}    Pairing code {fmt_token(c.token)}')
        self.report(f'Host started: {self.url.get()}Waiting for confirmation.')
        self.show_status(c.status())
        if hasattr(self,'_studio'):
            view=self._studio
            view._last_snapshot=0
            if c.state and c.state.get('mode')=='paused' and ip=='127.0.0.1':view.local.set(True)
            view.last_hint=continuity.history_hint(self.host_root.get())
        self.save_settings()

    def _host_error(self, msg):
        self.starting = False
        self.btn_host.state(['!disabled'])
        self.status.set('Host not started')
        self.report('Host startup failed:' + msg)
        messagebox.showerror('Start failed', msg)

    def copy_pair(self):
        if not self.c:
            return messagebox.showinfo('Host', 'Please start the host first.')
        self.clipboard_clear()
        self.clipboard_append(self._host_url + '\n' + self.c.token)
        self.report('Copied host address and pairing code (two rows), which can be filled once on the worker by Paste pairing information')

    def prepare(self, check_only=False, enqueue=False):
        if not self.workspace_ready():
            return
        if not self.c and (not check_only):
            return messagebox.showerror('Error', 'Please start the host first.')
        d = TYPES.get(self.task_type.get(), 'frames')
        try:
            chunk = int(self.chunk.get() or 6)
            if d == 'frames':
                opts = {'device': self.device.get() or 'GPU'}
                if self.samples.get().strip():
                    opts['samples'] = int(self.samples.get())
                if self.res_pct.get().strip():
                    pct = int(self.res_pct.get())
                    if not 1 <= pct <= 1000:
                        raise ValueError('Resolution ratio is 1 to 1000.')
                    opts['resolution_percent'] = pct
                kw = dict(driver='frames', model=self.model.get().strip(), blender=self.blender.get().strip(), span=self.span_vars['frames'].get(), chunk=chunk, options=opts)
                summary = f"Type: General filament\nModels:{kw['model']}\nkernel:{kw['blender']}\nFrame:{kw['span'] or 'All'}  Each batch:{chunk}\nEquipment:{opts['device']}  Sample overlay:{opts.get('samples', 'File settings')}  Resolution ratio:{opts.get('resolution_percent', 'File settings')}%"
            elif d == 'command':
                size = None
                if self.cmd_size.get().strip():
                    m = re.fullmatch('\\s*(\\d+)\\s*[xX×*]\\s*(\\d+)\\s*', self.cmd_size.get())
                    if not m:
                        raise ValueError('The desired resolution format should be x width, e.g. 1920x1080')
                    size = [int(m.group(1)), int(m.group(2))]
                kw = dict(driver='command', model=self.model.get().strip(), blender=self.blender.get().strip(), template=self.template.get().strip(), span=self.span_vars['command'].get(), chunk=chunk, fps=float(self.cmd_fps.get() or 24), size=size)
                summary = f"Type: Command template\nTemplate:{kw['template']}\nFrame:{kw['span']}  Each batch:{chunk}  Frame rate:{kw['fps']}\nExpected resolution:{size or 'Unvalidation (Accept any size PNG)'}"
            else:
                kw = dict(driver='shot', model=self.model.get().strip(), engine_dir=self.engine.get().strip(), blender=self.blender.get().strip(), profile=self.profile.get(), span=self.span_vars['shot'].get(), chunk=chunk)
                summary = f"Type: Camera driver\nModels:{kw['model']}\nScript directory:{kw['engine_dir']}\nkernel:{kw['blender']}\nMode:{kw['profile']}  frames: {kw['span'] or 'All'}  Each batch:{chunk}"
        except Exception as e:
            return messagebox.showerror('Parameter error', str(e))
        root = self.c.root if self.c else self.host_root.get().strip() or default_host_root()
        kw['output_root'] = self.output_root.get().strip()
        summary += '\n\nRendering Results Directory  ' + (kw['output_root'] or str(Path(root) / 'jobs')) + '\nEach job contains separate images and synthetic videos.'
        if check_only:
            self.status.set('Starting the check, checking only the model and task configuration...')

            def check():
                notes = checks.preflight(root, **kw)
                self.report('Checking through · ' + ' · '.join(notes))
                self.events.put(('progress_text', 'Check passed, task not created'))
                self.events.put(('preflight', notes + [checks.display_drivers()]))
            return self.run_bg(check)
        if enqueue:
            from tkinter import simpledialog
            title = simpledialog.askstring('Add to queue', 'Project name', initialvalue=Path(kw['model']).stem or 'Command job')
            if title is None:
                return
            kw.update(enqueue=True, project=title)
        prompt = 'After the check, the models, scripts and settings used in this event are stored separately into the host. The change of the original file will not change this task.'
        prompt += '\nThis task will be added to the waiting list and the queue will not be processed sequentially until it is started.' if enqueue else '\nWhen you are ready, pause. Dots "start" and "continue" will only be rendered.'
        if not messagebox.askyesno('Add to waiting queue' if enqueue else 'Prepare job (no rendering)', prompt + '\n\n' + summary + "\n\nMake sure you're ready for this mission?", default='no'):
            return

        def f():
            self.report('Checking models, scripts and rendering settings...')
            notes = checks.preflight(root, **kw)
            self.report('Checked through · ' + ' · '.join(notes))
            created = self.c.prepare(**kw)
            job = created if enqueue else created['job']
            self.report('Task Outcome Position  ' + str(outputs.frames(self.c.root, self.c._job_meta(job))))
            self.events.put(('reload_history', None))
            self.report("Please reorder the order in `List of tasks and history'." if enqueue else 'The task is ready and not yet replayed. Check the participating computer and then click "start/ continue".')
        self.save_settings()
        self.run_bg(f)

    def host_mode(self, mode):
        try:
            self.need_host()
            if mode == 'running' and (not self.c.state):
                raise ValueError('Select Validate and prepare first.')
            if mode == 'running' and (not messagebox.askyesno('Start rendering', f'''About to send the current task"{self.c.state.get('title', '')}"\nOnly participating computers will claim frames.\n\nConfirm starting rendering?''', default='no')):
                return
            self.c.mode(mode)
            self.show_status(self.c.status())
            self.report('Start dispatching pending frame completion' if mode == 'running' else 'Distribution has been suspended; jobs already allocated are suspended after the end of the current frame')
        except Exception as e:
            messagebox.showerror('Operation failed', str(e))

    def retry(self):
        if not self.c:
            return messagebox.showerror('Error', 'Please start the host first.')
        self.c.retry_failed()
        self.report('Failed frame has been queued')

    def show_failures(self):
        if not self.c:
            return messagebox.showinfo('Failed frame details', 'Please start the host first.')
        FailedDialog(self)

    def archive_job(self):
        if not self.c:
            return messagebox.showerror('Error', 'Please start the host first.')
        if not self.c.state:
            return messagebox.showinfo('Archive', 'No current task')
        s = self.c.status()
        if s['mode'] == 'running':
            return messagebox.showinfo('Archive', 'Please click Pause Distribution, and then archive after the status has been suspended')
        if not messagebox.askyesno('Archive current job', f"Archive Tasks {s['job'][:8]}（{s.get('title', '')}, complete {s['done']}/{s['total']} The frame?\n\nCreate a new task after archiving; the frame is left in {s['results']}, the log is still hosting the data directory. Continue?"):
            return
        try:
            self.c.archive()
            self.load_history()
            self.last_job = s['job']
            self.save_settings()
            self.report(f"""Tasks {s['job'][:8]} Archived to create a new task, or to click "Second Render..." based on this snapshot change specification""")
        except Exception as e:
            messagebox.showerror('Archive failed', str(e))

    def _src_job(self):
        if self.c and self.c.state:
            return self.c.state['job']
        return getattr(self, 'last_job', '')

    def requeue_frames(self):
        if not self.c:
            return messagebox.showerror('Error', 'Please start the host first.')
        if not self.c.state:
            return messagebox.showinfo('Heave', 'No task currently available; archive jobs please render...')
        if not self.c.status().get('done', 0):
            return messagebox.showinfo('Heave', 'The current task has not yet been retrofitted.')
        RequeueDialog(self)

    def repeat_job(self):
        if not self.c:
            return messagebox.showerror('Error', 'Please start the host first.')
        job = self._src_job()
        if not job:
            return messagebox.showinfo('Re-render', 'Task snapshot not yet available for secondary rendering (completed or archived a task first)')
        try:
            meta = self.c._job_meta(job)
        except Exception as e:
            return messagebox.showerror('Re-render', str(e))
        drv = meta.get('driver', 'shot')
        try:
            chunk = int(self.chunk.get() or 6)
            span = self.span_vars[drv].get().strip() if drv in self.span_vars else ''
            kw = dict(profile=None, span=span, chunk=chunk, options=None, blender=self.blender.get().strip(), output_root=self.output_root.get().strip())
            if drv == 'shot':
                kw['profile'] = self.profile.get()
                assets = self.c.root / 'jobs' / job / 'assets'
                mapped, total = shot_repeat_ids(meta, read(assets / 'shots.json'), read(assets / 'config.json'), kw['profile'])
                before = meta.get('profile', '')
                if span and before != kw['profile']:
                    choice = messagebox.askyesnocancel('Frame after Switch Mode', f"{before} → {kw['profile']},select {len(meta['frames'])} The frame, the new axis. {total} Frame.\nYes: Conversion by original lens and time period, obtained {len(mapped)} Frame.\nNo: Use the new frame number in the form {span}。\nCancel: return change.")
                    if choice is None:
                        return
                    if choice:
                        span = kw['span'] = ''
                count = len(parse_range(span, total)) if span else len(mapped)
                scope = 'All shots' if count == total else span or 'Map frames to original shots and time ranges'
                desc = f"Continue Tasks {job[:8]} Frozen models and spectroscopes, each batch {chunk} Frame.\n{before} Original Selection {len(meta['frames'])} Frame {kw['profile']} Rendering {count}/{total} Frame.\nScope:{scope}"
            elif drv == 'frames':
                opts = {'device': self.device.get() or 'GPU'}
                if self.samples.get().strip():
                    opts['samples'] = int(self.samples.get())
                if self.res_pct.get().strip():
                    pct = int(self.res_pct.get())
                    if not 1 <= pct <= 1000:
                        raise ValueError('Resolution ratio is 1 to 1000.')
                    opts['resolution_percent'] = pct
                kw['options'] = opts
                desc = f"Continue Tasks {job[:8]} freeze model; equipment {opts['device']},Samp cover {opts.get('samples', 'Unchanged')}resolution ratio {opts.get('resolution_percent', 'Unchanged')}%;frame range:{span or 'Same as before'};per instalment {chunk}"
            else:
                desc = f"Continue Tasks {job[:8]} and command templates; frame range:{span or 'Same as before'};per instalment {chunk}"
        except Exception as e:
            return messagebox.showerror('Parameter error', str(e))
        if not messagebox.askyesno('Re-render (new job)', 'New tasks will be created based on the parameter and source snapshots in the current form (retain the original task results, keep the new task suspended, confirm the later point "start/ continue " ):\n\n' + desc + '\nOutput folder  ' + (kw['output_root'] or str(self.c.root / 'jobs')) + '\n\nIs it going on?'):
            return
        self.save_settings()

        def f():
            self.report('Creating a secondary rendering task based on an existing snapshot...')
            self.c.prepare_repeat(job, **kw)
            self.report('A secondary rendering job has been created (suspended) to check the frame after "start/ continue".')
        self.run_bg(f)

    def show_job_detail(self):
        if not self.c:
            return messagebox.showerror('Error', 'Please start the host first.')
        job = self._src_job()
        if not job:
            return messagebox.showinfo('Job details', 'No job available to inspect.')
        JobDetailDialog(self, job)

    def pack_runtime(self):
        if not self.c:
            return messagebox.showerror('Error', 'Please start the host first.')
        exe = self.blender.get().strip()
        if not exe or not Path(exe).is_file():
            return messagebox.showerror('Error', 'Please select the portable Blender.exe')
        if not messagebox.askyesno('Package portable Blender', 'Confirm this is a stock Blender installation with no custom changes. Package and verify the runtime for paired workers?'):
            return
        self.run_bg(lambda: self.report('Generated ' + str(self.c.runtime_pack(exe))))

    def open_results(self):
        if self.c and self.c.state:
            try:
                os.startfile(str(outputs.frames(self.c.root, self.c.state, check=True)))
            except (OSError, ValueError) as exc:
                messagebox.showerror('Open failed', str(exc))
        elif self.output_root.get().strip():
            try:
                os.startfile(outputs.normalize(self.output_root.get()))
            except (OSError, ValueError) as exc:
                messagebox.showerror('Open failed', str(exc))
        else:
            messagebox.showinfo('Output folder', 'There are no current jobs. New jobs are saved by default in the jobs folder of the host data directory.')

    def encode(self):
        if not self.c or not self.c.state:
            return
        c = self.c
        ff = Path(self.ffmpeg.get().strip())

        def f():
            with c.lock:
                s = c.state
                if s['mode'] != 'complete':
                    raise ValueError('The frame is not all finished')
                ids = sorted((x['id'] for x in s['frames']))
                if not ids:
                    raise ValueError('There is no frame to synthesize.')
                if ids != list(range(ids[0], ids[-1] + 1)):
                    raise ValueError('Please get a continuous frame first and not directly synthesize the non-continuing selection.')
                if not ff.is_file():
                    raise ValueError('Please select host FFmpeg')
                frames = outputs.frames(c.root, s, check=True)
                target = (frames if s.get('output_root') else c.jobdir()) / ('video-' + uuid_tag() + '.mp4')
                source = frames / '%06d.png'
                fps = s.get('fps') or 24
            cmd = [str(ff), '-hide_banner', '-loglevel', 'error', '-n', '-framerate', str(fps), '-start_number', str(ids[0]), '-i', str(source), '-frames:v', str(len(ids)), '-c:v', 'libx264', '-pix_fmt', 'yuv420p', '-crf', '16', str(target)]
            subprocess.run(cmd, check=True, creationflags=NO_WINDOW)
            subprocess.run([str(ff), '-v', 'error', '-i', str(target), '-f', 'null', '-'], check=True, creationflags=NO_WINDOW)
            self.report('Synthetic and decoding check successful:' + str(target))
        self.run_bg(f)

    def paste_pair(self):
        try:
            txt = self.clipboard_get()
        except tk.TclError:
            return messagebox.showinfo('Paste pairing details', 'The clipboard is empty.')
        url = re.search('https?://[A-Za-z0-9.\\-]+:\\d{1,5}', txt)
        key = re.search('\\b[A-Za-z0-9]{4}-[A-Za-z0-9]{4}\\b|\\b[a-fA-F0-9]{16,64}\\b', txt)
        if url:
            self.url.set(url.group(0).replace('https://', 'http://'))
        if key:
            self.key.set(key.group(0))
        elif not url:
            t = re.sub('\\s+', '', txt)
            if re.fullmatch('[A-Za-z0-9\\-]{6,64}', t):
                self.key.set(t)
            else:
                return messagebox.showinfo('Paste pairing details', 'No host address or pairing identified in clipboard')
        self.report('Filled from clipboard' + ('Host address ' if url else '') + ('Pairing code' if key or not url else ''))

    def remote_worker(self):
        if self.worker_active():
            return messagebox.showinfo('Worker', 'Queue already.')
        if self._link_wait:
            return messagebox.showinfo('Worker', 'The current connection check is not finished, please try again later')
        if self.server:
            return messagebox.showinfo('Host started', 'Please be present at the host management point.')
        self.check_link(join=True)

    def local_worker(self):
        if not self.c:
            return messagebox.showerror('Error', 'Please start the host first.')
        self.worker_engine.set(self.blender.get().strip())
        try:
            self.start_worker(Client(self._host_url, self.c.token), self.blender.get().strip())
        except Exception as e:
            messagebox.showerror('Failed to activate the machine.', str(e))

    def start_worker(self, client, exe):
        if not self.workspace_ready():
            return
        if self.wthread and self.wthread.is_alive():
            return messagebox.showinfo('Worker', 'Worker thread is running')
        try:
            cache = storage.writable_path(self.worker_cache.get().strip() or str(CACHE))
            checks.folder_info(cache)
        except (ValueError, OSError) as e:
            return messagebox.showerror('Temporary work directory not available', str(e))
        self.save_settings()
        node = self.worker_node.get().strip() or None
        try:
            self.worker = Worker(client, cache, exe, node=node, report=self.report)
        except (OSError, ValueError) as e:
            return messagebox.showerror('The host name cannot be resolved. Check its IPv4 address.', str(e))
        if not self.c and self._saved_pair and client.key.startswith('dr2-'):
            saved = dict(self._saved_pair)

            def reconnect():
                info, candidate, _ = lan.reconnect(saved, list(self._interfaces), self.direct_url())
                if candidate.key != client.key:
                    raise ValueError('Matching has changed. Please stop the worker and reconnect.')
                saved['url'] = candidate.url
                self.events.put(('reconnected', (info, candidate)))
                return candidate
            self.worker.reconnect = reconnect
        if self.c and client.url==self._host_url:
            self.worker.local_host=self.c
        self.worker.pipeline=True
        self.worker.resident_enabled = self.resident.get() == '1'
        self.worker.hardware = self._gpu
        self.wthread = threading.Thread(target=self.worker.loop, daemon=True)
        self.wthread.start()
        self._worker_fail = 0
        self._worker_down = False
        self._last_ok = ''
        self.report('Worker started. Connecting to host...')

    def resident_changed(self):
        if self.worker:
            self.worker.resident_enabled = self.resident.get() == '1'
        self.save_settings()
        self.report("This is where you're staying." + ('Enabled' if self.resident.get() == '1' else 'Close') + ', the next batch is effective.')

    def stop_worker(self):
        if self.worker:
            self.network_note.set('This has been requested to stop and no more tasks will be taken after the current frame is processed.')
            self.worker.halt()
            self.report('Requested to stop working at the end of the current frame')

    def _on_worker_status(self, st):
        self._polling = False
        self._worker_fail = 0
        self._last_ok = time.strftime('%H:%M:%S')
        if self._worker_down:
            self._worker_down = False
            self.report('Connection with host restored')
        if self.worker_active():
            self.network_note.set('Connected · Joined rendering; waiting for host assignments')
        self.show_status(st)

    def _on_worker_fail(self, msg):
        self._polling = False
        self._worker_fail += 1
        if self._worker_fail >= 2:
            self._worker_down = True
            self.network_note.set('The secondary connection has been broken and is being retried. The frame returned will be retained.')
            tail = f'"Final success." {self._last_ok}）' if self._last_ok else ''
            self.status.set(f'Disconnected from host, reconnecting...{tail}  {msg}')

    def poll(self):
        if not self.closing:
            self.idle_connection()
            if time.monotonic() >= self._read_after and (self.worker_active() or (self._diagnostic_window and self._diagnostic_window.winfo_exists())):
                self.refresh_hardware()
            if self.c and (not self.busy) and (not self.starting):
                try:
                    st = self.c.status()
                    self.show_status(st)
                    if st['queue_running'] and st['mode'] == 'complete':
                        self.run_bg(self.next_job)
                    elif st['queue_running'] and st['failed'] and (not st['pending']) and (not st['leased']):
                        self.c.mode('paused')
                        self.report('The queue has been suspended and the frame has failed several times. Check the failure frame details and try again before starting the queue.')
                except Exception as exc:
                    self.report('The host name cannot be resolved. Check its IPv4 address.:' + str(exc))
            elif self.worker and self.wthread and self.wthread.is_alive() and (not self._polling) and (not self.busy):
                self._polling = True

                def f():
                    try:
                        self.events.put(('worker_status', self.worker.client.json('/api/status', timeout=2)))
                    except Exception as e:
                        self.events.put(('worker_fail', str(e)))
                threading.Thread(target=f, daemon=True).start()
            elif self._role == 'worker' and self._paired_client and (not self.busy) and (not self._polling) and (not self._link_wait) and (self.url.get().strip().rstrip('/') == self._paired_client.url):
                self._polling = True
                client = self._paired_client
                node = self.worker_node.get()
                supports_view = 'viewers' in self._last_status

                def view():
                    try:
                        state = client.json('/api/view', {'node': node}, timeout=3) if supports_view else client.json('/api/status', timeout=3)
                        self.events.put(('view_status', (client, state, None)))
                    except Exception as exc:
                        self.events.put(('view_status', (client, None, str(exc))))
                threading.Thread(target=view, daemon=True).start()
        self.after(2000, self.poll)

    def show_status(self, s):
        self._last_status = s
        self.refresh_guide()
        total = s.get('total', 0)
        done = s.get('done', 0)
        pct = 100 * done / max(1, total)
        parts = [MODE.get(s.get('mode'), s.get('mode'))]
        if self._jobs_window and self._jobs_window.winfo_exists() and s.get('job') and self.jobs_table.exists(s['job']):
            self.jobs_table.set(s['job'], 'progress', f'{done} / {total}')
        if s.get('queue_running') or s.get('queued'):
            parts.append(('Queue running' if s.get('queue_running') else 'Queue idle') + f" • Waiting {s.get('queued', 0)}")
        if s.get('job'):
            parts.append('Job ' + s['job'][:8] + (f" · {s.get('title')}" if s.get('title') else ''))
        parts += [f'{done}/{total} frames ({pct:.1f}%)', f"Pending {s.get('pending', 0)}", f"In progress {s.get('leased', 0)}", f"Failed {s.get('failed', 0)}"]
        if s.get('mode') == 'running' and s.get('rate'):
            parts.append(f"Rate {s['rate'] * 60:.2f} frames/min")
            if s.get('eta'):
                parts.append('Estimated remaining ' + fmt_dur(s['eta']))
        if not s.get('job') and (not s.get('queued')):
            self.status.set('Devices · No job prepared' if not s.get('workers') else 'Devices · Waiting for host to prepare a job')
        else:
            self.status.set('  ·  '.join(parts))
        self.progress['value'] = pct
        previous = self.tree.yview()[0]
        self.tree.delete(*self.tree.get_children())
        for w in s.get('workers', []):
            if w.get('node') in s.get('viewers', []) and (not w.get('assigned_count')):
                w = dict(w, online=True, detail='View only . . . . . . . . . . . . . . . . . . . . . . . . . . . . . . . . . . . . . . . . . . . . . . . . . . . .')
            avg = w.get('avg_sec')
            avg_txt = '—' if avg is None else f'{avg:.1f} s' if avg < 60 else f'{avg / 60:.1f} min'
            hw = w.get('hardware', {})
            gpu = hw.get('gpu', '—').replace('NVIDIA GeForce ', '').replace(' Laptop GPU', '')
            self.tree.insert('', 'end', tags=('online' if w['online'] else 'offline',), values=(w['name'], 'Online' if w['online'] else 'Offline', gpu, hw.get('vram', '—'), w['assigned'], f"{w['done']} / {total}", avg_txt, duration(w.get('batch_eta')), w['detail']))
        for node in s.get('viewers', []):
            if not any((w.get('node') == node for w in s.get('workers', []))):
                self.tree.insert('', 'end', tags=('online',), values=(node.rsplit('-', 1)[0], 'Online', '—', '—', '—', '—', '—', '—', 'View only . . . . . . . . . . . . . . . . . . . . . . . . . . . . . . . . . . . . . . . . . . . . . . . . . . . .'))
        if previous:
            self.tree.yview_moveto(previous)

    def close(self):
        dialog = getattr(self, '_rehearsal', None)
        if dialog and dialog.winfo_exists() and dialog.running:
            return dialog.lift()
        if self.busy:
            return messagebox.showinfo('Please wait.', 'Copying, packing, verifying or synthesizing before closing')
        if self.starting:
            return messagebox.showinfo('Please wait.', 'Host is being started. Please wait until the status bar is restored')
        if self.closing:
            return
        if self.link_busy:
            return messagebox.showinfo('Please wait.', 'The network or restoration is not yet over. Please wait for script to return')
        st = read_link_state()
        restore_link = False
        if st:
            role = 'Host' if st.get('Role') == 'Host' else 'Worker'
            ans = messagebox.askyesnocancel('Exit', f"Restore the original network settings before exiting?\n\nThis is still a direct network:{role} {st.get('IP')}（{st.get('Alias', '')}）\n\nYes: restore original network settings and exit\nNo: Do not resume direct exit (Face window alarm next startup)\nCancel: Return program")
            if ans is None:
                return
            restore_link = bool(ans)
        from . import session_ui
        from .delivery import tr
        active = self.worker_active()
        choice='stop'
        if active and (self.worker.task or self.worker.proc):
            choice=session_ui.exit_choice(self)
            if not choice:return
        elif self.c and self.c.state and self.c.state.get('mode')=='running':
            if not messagebox.askyesno('DualRender',tr('Pause dispatch and exit?','暂停派发并退出？'),parent=self,default='no'):return
        self.closing = True
        self._close_deadline = time.monotonic()+20
        self.save_settings()
        try:
            if self.c and self.c.state and (self.c.state['mode'] != 'complete'):
                self.c.mode('paused')
        except Exception:
            pass
        if active:
            session_ui.closing(self,self.worker,choice=='stop')
        self.status.set(tr('Closing…','正在退出…'))

        def finish():
            proc = getattr(self.worker,'proc',None) if self.worker else None
            alive = bool(self.wthread and self.wthread.is_alive()) or bool(proc is not None and proc.poll() is None)
            if alive:
                self.after(200,finish)
                return
            if restore_link:
                self.status.set('Restoring network settings. Approve the Windows prompt if requested.')
                try:
                    self.update_idletasks()
                except Exception:
                    pass
                try:
                    data = self._run_link_script('Restore', ['-Yes'], 90)
                except Exception as e:
                    data = {'Status': 'error', 'Message': str(e)}
                if data and data.get('Status') in ('ok', 'none') and (not LINK_STATE.exists()):
                    self.link_leftover = False
                else:
                    self.link_leftover = True
                    msg = (data or {}).get('Message') or 'No recovery results received (perhaps delegation of administrator authority was cancelled)'
                    try:
                        messagebox.showwarning('Restore network', 'Network settings could not be automatically restored:' + msg + '\nPlease run later to restore the original network settings.cmd, or resume by hint at the next startup.')
                    except Exception:
                        pass
                try:
                    self.save_settings()
                except Exception:
                    pass
            try:
                if self.server:
                    self.server.shutdown()
                    self.server.server_close()
                if self.hostlock:
                    self.hostlock.close()
            except Exception:
                pass
            self.destroy()
        finish()

def uuid_tag():
    import uuid
    return uuid.uuid4().hex[:8]

def main():
    app = App()
    if getattr(sys, 'frozen', False) and os.name == 'nt':
        import ctypes
        ctypes.windll.kernel32.SetDllDirectoryW(None)
    if '--self-test' in sys.argv:
        app.withdraw()
        if '--studio-test' in sys.argv or '--wizard-test' in sys.argv:
            from . import wizard, studio
            wizard.attach(app)
            studio.attach(app)
            app.open_wizard()
            assert app._studio._shown and not app._studio.can_dispatch()
            assert not hasattr(app,'_wizard')
        app.update_idletasks()
        app.update()
        try:
            if '--resident-test' in sys.argv:
                from . import resident_check
                resident_check.run(sys.argv[sys.argv.index('--resident-test') + 1])
            if '--network-test' in sys.argv:
                lan.self_test()
            if '--rehearsal' in sys.argv:
                from .rehearsal import run
                if not run()['passed']:
                    raise SystemExit(1)
        finally:
            app.destroy()
        return
    from . import wizard, updates, studio
    wizard.attach(app)
    studio.attach(app)
    app.choose_role(0)
    app._studio.show()
    app.after(650, lambda: updates.check(app))
    app.mainloop()
if __name__ == '__main__':
    main()
