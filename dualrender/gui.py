# -*- coding: utf-8 -*-
"""双机渲染台桌面界面（Tkinter，单文件 EXE 入口）。"""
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
CACHE = DATA_DIR / "cache"
SETTINGS = DATA_DIR / "workspace-settings-v180.json"
LINK_STATE = DATA_DIR / "direct-link-backup.json"
MODE = {"none": "无任务", "paused": "已暂停", "running": "渲染中", "complete": "已完成"}
TYPES = {"通用帧渲染": "frames", "命令模板": "command", "镜头驱动（film.py）": "shot"}
TYPE_NAMES = {v: k for k, v in TYPES.items()}


def default_host_root():
    return str(storage.default_root(DATA_DIR)/"任务记录")


def fmt_dur(sec):
    sec = max(0, int(round(sec)))
    h, m = divmod(sec // 60, 60)
    return f"{h} 小时 {m} 分" if h else f"{m} 分 {sec % 60} 秒"


def parse_ip(text):
    m = re.search(r"\d{1,3}(?:\.\d{1,3}){3}", str(text))
    return m.group(0) if m else ""


def list_local_ips():
    """[(ip, 网卡名, 是否物理网卡)]：枚举已连接网卡的 IPv4，物理网卡排前、虚拟网卡排后；失败退回 hostname 解析。"""
    out = []
    try:
        ps = ("[Console]::OutputEncoding=[Text.Encoding]::UTF8; Get-NetAdapter -ErrorAction SilentlyContinue | Where-Object { $_.Status -eq 'Up' } | ForEach-Object { "
              "$a=$_; $p=if($a.HardwareInterface){'1'}else{'0'}; "
              "Get-NetIPAddress -InterfaceIndex $a.ifIndex -AddressFamily IPv4 -ErrorAction SilentlyContinue | "
              "Where-Object { $_.IPAddress -notlike '127.*' } | "
              "ForEach-Object { '{0}|{1}|{2}' -f $_.IPAddress,$a.Name,$p } }")
        r = subprocess.run(["powershell.exe", "-NoProfile", "-Command", ps], stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                           creationflags=NO_WINDOW, timeout=8, encoding="utf-8", errors="replace")
        for line in (r.stdout or "").splitlines():
            parts = line.strip().split("|")
            if len(parts) >= 3 and re.fullmatch(r"\d+(\.\d+){3}", parts[0]):
                out.append((parts[0], parts[1], parts[2] == "1"))
    except Exception:
        pass
    if not out:
        import socket
        try:
            for x in socket.getaddrinfo(socket.gethostname(), None, socket.AF_INET):
                ip = x[4][0]
                if not ip.startswith("127."):
                    out.append((ip, "", True))
        except OSError:
            pass
    seen = set(); uniq = []
    for item in sorted(out, key=lambda t: not t[2]):
        if item[0] not in seen:
            seen.add(item[0]); uniq.append(item)
    return uniq


def read_link_state():
    try:
        link=LINK_STATE
        if link==storage.data_dir()/link.name and not link.exists():
            link=storage.legacy_dir()/link.name
        state = json.loads(link.read_text("utf-8-sig"))
        if not isinstance(state, dict) or not state.get("Role"):
            return {"Phase": "Unreadable", "Role": "未知"}
        return state
    except FileNotFoundError:
        return {}
    except Exception:
        return {"Phase": "Unreadable", "Role": "未知"}


def directlink_path():
    """定位 DirectLink.ps1：EXE 内置（_MEIPASS/scripts）→ 源码包 scripts/ → EXE 同目录。"""
    base = getattr(sys, "_MEIPASS", None)
    cands = []
    if base:
        cands.append(Path(base) / "scripts" / "DirectLink.ps1")
    cands += [Path(__file__).resolve().parents[1] / "scripts" / "DirectLink.ps1",
              Path(sys.executable).resolve().parent / "scripts" / "DirectLink.ps1",
              Path(sys.executable).resolve().parent / "DirectLink.ps1"]
    for c in cands:
        if c.is_file():
            return c
    raise FileNotFoundError("找不到 DirectLink.ps1：请使用完整的一键组网版压缩包，或把 DirectLink.ps1 放到程序同目录")


def pick_bind_ip(ips):
    st = read_link_state()
    if st.get("Role") == "Host" and st.get("IP") and any(ip == st["IP"] for ip, _, _ in ips):
        return st["IP"]
    physical = [t for t in ips if t[2]]
    for pool in (physical, list(ips)):
        for ip, _, _ in pool:
            if re.fullmatch(r"192\.168\.(50|51|52)\.1", ip):
                return ip
        for ip, _, _ in pool:
            try:
                if ipaddress.IPv4Address(ip).is_private:
                    return ip
            except Exception:
                pass
    return "127.0.0.1"


class FailedDialog(tk.Toplevel):
    def __init__(self, app):
        super().__init__(app)
        self.app = app
        self.title("失败帧详情（已尝试 5 次）")
        self.geometry("460x360"); self.transient(app)
        ttk.Label(self, text="以下帧已达到最大尝试次数。排除原因后可单独重试或全部重试；重试只清零尝试计数，不删除记录。").pack(anchor="w", padx=12, pady=(10, 6))
        self.tree = ttk.Treeview(self, columns=("id", "pos", "tries"), show="headings", height=10)
        for c, t, w in (("id", "帧 id", 100), ("pos", "位置", 200), ("tries", "尝试次数", 90)):
            self.tree.heading(c, text=t); self.tree.column(c, width=w, anchor="center")
        self.tree.pack(fill="both", expand=True, padx=12)
        bar = ttk.Frame(self, padding=10); bar.pack(fill="x")
        ttk.Button(bar, text="重试选中帧", command=self.retry_sel).pack(side="left")
        ttk.Button(bar, text="全部重试", command=self.retry_all).pack(side="left", padx=6)
        ttk.Button(bar, text="关闭", command=self.destroy).pack(side="right")
        self.refresh()

    def refresh(self):
        self.tree.delete(*self.tree.get_children())
        if not self.app.c:
            return
        s = self.app.c.status()
        drv = s.get("driver")
        for f in s.get("failed_frames", []):
            pos = f"镜 {f['j']} · 帧 {f['k'] + 1}" if drv == "shot" else f"帧 {f.get('frame', f['id'])}"
            self.tree.insert("", "end", iid=str(f["id"]), values=(f["id"], pos, f["tries"]))

    def retry_sel(self):
        if not self.app.c:
            return
        sel = self.tree.selection()
        if not sel:
            return messagebox.showinfo("重试", "请先选中一帧", parent=self)
        try:
            self.app.c.retry_failed(int(sel[0]))
            self.app.report(f"帧 {sel[0]} 已重新排队")
        except Exception as e:
            messagebox.showerror("重试失败", str(e), parent=self)
        self.refresh()

    def retry_all(self):
        if not self.app.c:
            return
        self.app.c.retry_failed()
        self.app.report("全部失败帧已重新排队")
        self.refresh()


def pose_xy(row, t, target=False):
    """与 film.py pose() 相同的缓动与三次贝塞尔插值，返回 (x, y)（shots.json 原始坐标）。"""
    t = t + 0.12 * t * (1 - t) * (2 * t - 1)
    k0, k1, kc = ("aim1", "aim2", "look") if target else ("from", "to", "path")
    a, b = row[k0], row[k1]
    if kc in row and len(row[kc]) == 2:
        m, n = row[kc]
        u = 1.0 - t
        return (a[0] * u ** 3 + m[0] * 3 * t * u * u + n[0] * 3 * t * t * u + b[0] * t ** 3,
                a[1] * u ** 3 + m[1] * 3 * t * u * u + n[1] * 3 * t * t * u + b[1] * t ** 3)
    return (a[0] + (b[0] - a[0]) * t, a[1] + (b[1] - a[1]) * t)


class RequeueDialog(tk.Toplevel):
    """把已完成帧移回待分配（原图备份到 history\\），用于挑帧重渲。"""

    def __init__(self, app):
        super().__init__(app)
        self.app = app
        self.title("重渲帧（当前任务）")
        self.geometry("520x240"); self.transient(app)
        drv = app.c.state.get("driver", "")
        hint = "帧号 = 全局帧号（镜头驱动为全片连续帧号；通用 / 命令模式为实际帧号）" if drv == "shot" else "帧号 = 实际帧号（通用 / 命令模式）"
        ttk.Label(self, text="把已完成的帧移回待分配，旧图备份到 任务目录\\history\\，随后由工作机重新渲染。\n" + hint,
                  justify="left").pack(anchor="w", padx=12, pady=(10, 8))
        line = ttk.Frame(self); line.pack(fill="x", padx=12)
        ttk.Label(line, text="帧号").pack(side="left")
        self.spec = tk.StringVar(value="")
        ttk.Entry(line, textvariable=self.spec, width=30).pack(side="left", padx=6)
        ttk.Label(line, text="例：1-5,9,12", foreground="#666").pack(side="left")
        self.all_var = tk.BooleanVar(value=False)
        ttk.Checkbutton(self, text="全部已完成帧都重渲（忽略上方帧号）", variable=self.all_var).pack(anchor="w", padx=12, pady=8)
        ttk.Label(self, text="重渲完成后点“开始 / 继续”；已归档任务或想换更高规格请用“二次渲染…”。", foreground="#666").pack(anchor="w", padx=12)
        bar = ttk.Frame(self, padding=10); bar.pack(fill="x", side="bottom")
        ttk.Button(bar, text="开始重渲", command=self.go).pack(side="left")
        ttk.Button(bar, text="取消", command=self.destroy).pack(side="right")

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
            return messagebox.showerror("重渲失败", str(e), parent=self)
        self.app.report(f"{n} 帧已移回待分配（旧图备份在任务目录 history\\）；点“开始 / 继续”重新渲染")
        self.destroy()


class JobDetailDialog(tk.Toplevel):
    """任务详情：概览 +（镜头驱动）逐镜进度表 + 运镜路线俯视图。"""

    def __init__(self, app, job):
        super().__init__(app)
        self.app = app; self.job = job; self.rows = []; self.sel = 0
        self.title(f"任务详情 / 运镜路线 · {job[:8]}")
        self.geometry("980x720"); self.minsize(840, 620); self.transient(app)
        try:
            st = app.c.status() if app.c else {}
            meta = app.c._job_meta(job) if app.c else {}
        except Exception:
            st = {}; meta = {}
        self.meta = meta or {}
        self.cur = bool(app.c and app.c.state and app.c.state.get("job") == job)
        drv = self.meta.get("driver", "shot")
        parts = [f"任务 {job[:8]}", f"类型 {DRIVERS.get(drv, drv)}", f"标题 {self.meta.get('title', '—')}"]
        size = self.meta.get("size")
        parts.append(f"分辨率 {size[0]}×{size[1]}" if size else "分辨率 不限制（命令输出）")
        parts.append(f"帧率 {self.meta.get('fps', '—')}")
        if self.cur and st:
            parts.append(f"{MODE.get(st.get('mode'), st.get('mode'))} · 完成 {st.get('done', 0)}/{st.get('total', 0)} · 在跑 {st.get('leased', 0)} · 失败 {st.get('failed', 0)}")
        else:
            parts.append("历史任务（已归档）")
        ttk.Label(self, text="  ·  ".join(parts), font=("Microsoft YaHei UI", 10, "bold")).pack(anchor="w", padx=14, pady=(10, 2))
        ttk.Label(self, text=f"引擎 {self.meta.get('engine') or '—'}    数据 {app.c.root if app.c else ''}\\jobs\\{job}", foreground="#555").pack(anchor="w", padx=14)
        if self.meta and app.c:
            ttk.Label(self,text="渲染结果  "+str(outputs.frames(app.c.root,self.meta)),wraplength=900,
                      foreground="#087263").pack(anchor="w",padx=14)
        if drv == "shot":
            try:
                self.rows = read(app.c.root / "jobs" / job / "assets" / "shots.json")
            except Exception:
                self.rows = []
            box = ttk.Frame(self); box.pack(fill="both", expand=True, padx=14, pady=8)
            cols = ("j", "name", "sec", "frames", "done", "lens", "light")
            self.tree = ttk.Treeview(box, columns=cols, show="headings", height=8)
            for c, t, w in (("j", "镜", 40), ("name", "名称", 250), ("sec", "秒", 55), ("frames", "帧数", 60),
                            ("done", "完成", 95), ("lens", "焦距mm", 65), ("light", "光照", 70)):
                self.tree.heading(c, text=t)
                self.tree.column(c, width=w, anchor="w" if c == "name" else "center")
            self.tree.pack(side="left", fill="both", expand=True)
            sb = ttk.Scrollbar(box, orient="vertical", command=self.tree.yview); sb.pack(side="right", fill="y")
            self.tree.configure(yscrollcommand=sb.set)
            self.info = tk.StringVar(value="选中一个镜头查看俯视运镜路线")
            ttk.Label(self, textvariable=self.info, foreground="#333").pack(anchor="w", padx=14)
            self.canvas = tk.Canvas(self, height=300, bg="#fbfbfb", highlightthickness=0)
            self.canvas.pack(fill="both", expand=True, padx=14, pady=(4, 12))
            self.canvas.bind("<Configure>", lambda e: self.draw())
            self.tree.bind("<<TreeviewSelect>>", self.on_select)
            self._fill_shots()
        else:
            self.tree = None; self.canvas = None
            ttk.Label(self, text="运镜路线仅对“镜头驱动（film.py + shots.json）”任务可用。\n"
                                 "当前任务按帧分发：通用帧/命令模板的进度、失败帧请查看主机状态栏与“失败帧详情”。",
                      foreground="#555", justify="left").pack(anchor="w", padx=14, pady=24)

    def _fill_shots(self):
        if not self.tree:
            return
        if not self.rows:
            return
        prog = {}
        if self.cur and self.app.c:
            for p in self.app.c.shot_progress():
                prog[p["j"]] = p
        if not prog:
            from collections import Counter
            cnt = Counter(int(r.get("j", 0)) for r in self.meta.get("frames", []))
            prog = {j: dict(frames=n, done=None, leased=0, failed=0) for j, n in cnt.items()}
        for j, row in enumerate(self.rows, 1):
            p = prog.get(j, dict(frames=0, done=None, leased=0, failed=0))
            done_txt = "—" if p.get("done") is None else f"{p['done']}/{p['frames']}"
            if p.get("leased"):
                done_txt += f"（跑{p['leased']}）"
            if p.get("failed"):
                done_txt += f" 败{p['failed']}"
            self.tree.insert("", "end", iid=str(j), values=(j, row.get("name", f"镜{j}"), row.get("seconds", ""),
                                                            p.get("frames", 0), done_txt, row.get("lens", ""), row.get("light", "")))
        self.tree.selection_set("1")
        self.on_select()

    def on_select(self, event=None):
        if not self.tree:
            return
        sel = self.tree.selection()
        if not sel:
            return
        self.sel = int(sel[0]) - 1
        row = self.rows[self.sel]; d = self.tree.item(sel[0], "values")
        mode_txt = "三次贝塞尔（含 path/look 控制点）" if ("path" in row or "look" in row) else "直线插值（无 path/look 控制点）"
        self.info.set(f"镜 {sel[0]} · {row.get('name', '')} · {row.get('seconds', '')} 秒 · {d[3]} 帧 · 完成 {d[4]} · "
                      f"焦距 {row.get('lens', '')}mm · 光照 {row.get('light', '')} · {mode_txt}")
        self.draw()

    def draw(self):
        cv = self.canvas
        if cv is None or not self.rows:
            return
        row = self.rows[self.sel]
        cv.delete("all")
        w = max(cv.winfo_width(), 320); h = max(cv.winfo_height(), 180)
        cam = [pose_xy(row, i / 60.0, False) for i in range(61)]
        tgt = [pose_xy(row, i / 60.0, True) for i in range(61)]
        xs = [p[0] for p in cam + tgt]; ys = [p[1] for p in cam + tgt]
        minx, maxx, miny, maxy = min(xs), max(xs), min(ys), max(ys)
        spanx, spany = max(maxx - minx, 1.0), max(maxy - miny, 1.0)
        m = 54
        scale = min((w - 2 * m) / spanx, (h - 2 * m) / spany)
        ox = (w - spanx * scale) / 2.0; oy = (h - spany * scale) / 2.0

        def px(p):
            return (ox + (p[0] - minx) * scale, h - (oy + (p[1] - miny) * scale))

        cv.create_rectangle(m - 12, m - 12, w - m + 12, h - m + 12, outline="#d0d0d0")
        cv.create_text(14, 14, text=f"俯视示意（X → 右，Y ↑ 上）· {row.get('name', '')} · 坐标取自 shots.json", anchor="w", fill="#555")
        cv.create_line(w - 250, 16, w - 210, 16, fill="#0a7d84", width=3)
        cv.create_text(w - 204, 16, text="相机位置", anchor="w", fill="#0a7d84")
        cv.create_line(w - 130, 16, w - 90, 16, fill="#c06b00", width=2, dash=(5, 4))
        cv.create_text(w - 84, 16, text="注视目标", anchor="w", fill="#c06b00")
        cv.create_line([c for pt in (px(p) for p in cam) for c in pt], fill="#0a7d84", width=3, smooth=True)
        cv.create_line([c for pt in (px(p) for p in tgt) for c in pt], fill="#c06b00", width=2, dash=(5, 4), smooth=True)
        for t in (0.0, 0.5, 1.0):
            a = px(pose_xy(row, t, False)); b = px(pose_xy(row, t, True))
            cv.create_line(a[0], a[1], b[0], b[1], fill="#9a9a9a", dash=(2, 3))
        for t, lab in ((0.0, "相机起点"), (1.0, "相机终点")):
            x, y = px(pose_xy(row, t, False))
            cv.create_oval(x - 5, y - 5, x + 5, y + 5, fill="#0a5c8a", outline="white")
            cv.create_text(x + 9, y - 10, text=lab, anchor="w", fill="#0a5c8a")
        for t, lab in ((0.0, "注视起点"), (1.0, "注视终点")):
            x, y = px(pose_xy(row, t, True))
            cv.create_rectangle(x - 4, y - 4, x + 4, y + 4, fill="#c06b00", outline="white")
            cv.create_text(x + 9, y + 10, text=lab, anchor="w", fill="#c06b00")
        cv.create_text(14, h - 12, text="灰虚线：起点 / 中点 / 终点处相机→注视目标的视线方向；曲线按 film.py 的缓动与三次贝塞尔采样 61 点绘制",
                       anchor="w", fill="#777")


from .guided import GuidedUI

class App(GuidedUI, DeskUI, LinkUI, tk.Tk):
    def __init__(self):
        super().__init__()
        self.title(f"{APP} V{VERSION} · 离线双机渲染")
        height = min(940, self.winfo_screenheight()-78)
        width = min(1200, self.winfo_screenwidth()-35)
        self.geometry(f"{width}x{height}")
        self.minsize(min(980,width),min(650,height))
        self.configure(bg="#eef3f7")
        style = ttk.Style(self)
        style.theme_use("clam")
        style.configure(".", font=("Microsoft YaHei UI", 9), background="#eef3f7", foreground="#183047")
        style.configure("TButton", padding=(9,4), background="#ffffff", bordercolor="#c8d6e2")
        style.map("TButton", background=[("active","#d9e9ef")])
        style.configure("Accent.TButton", background="#087263", foreground="white", bordercolor="#087263")
        style.map("Accent.TButton",background=[("active","#125a70")],foreground=[("active","white")])
        style.configure("TNotebook.Tab", padding=(14,5))
        style.map("TNotebook.Tab",background=[("selected","#125a70")],foreground=[("selected","white")])
        style.configure("Treeview", rowheight=25, fieldbackground="white", background="white")
        style.configure("Treeview.Heading", background="#dbe5ec", font=("Microsoft YaHei UI",9,"bold"))
        style.configure("Horizontal.TProgressbar", background="#087263", troughcolor="#dae5ec")
        self._host_url = ""
        self._control = None
        self.c = None; self.server = None; self.hostlock = None
        self.worker = None; self.wthread = None
        self.events = queue.Queue(); self.busy = False; self.closing = False; self.starting = False
        self._polling = False; self._worker_fail = 0; self._worker_down = False; self._last_ok = ""
        self.protocol("WM_DELETE_WINDOW", self.close)
        ttk.Style(self).configure("Title.TLabel", font=("Microsoft YaHei UI", 17, "bold"))
        stored = self._load_settings()
        requested=stored.get("workspace_root") or str(storage.default_root(DATA_DIR))
        self.storage_error=""
        try:
            paths=storage.provision(requested)
            if getattr(sys,"frozen",False):
                storage.use_cache(paths.cache)
        except (OSError,ValueError) as exc:
            self.storage_error=str(exc)
            root=Path(requested)
            paths=storage.Layout(root,root/"临时缓存",root/"渲染成果",root/"任务记录")
        stored.update(workspace_root=str(paths.root),host_root=str(paths.records),
                      worker_cache=str(paths.cache),output_root=str(paths.results))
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
        self.resident = sv("resident", "1")
        self.workspace_root = sv("workspace_root",str(paths.root))
        self.host_root = sv("host_root",str(paths.records))
        self.output_root = sv("output_root","")
        self.output_root.trace_add("write",self._sync_output)
        self.host_ip = sv("host_ip", "127.0.0.1")
        self.port = sv("port", "8765")
        self.task_type = sv("task_type", "通用帧渲染")
        self.model = sv("model", "")
        self.engine = sv("engine", "")
        self.blender = sv("blender", checks.find_blender())
        if not Path(self.blender.get()).is_file():
            self.blender.set(checks.find_blender())
        self.blender.trace_add("write",self._sync_blender)
        self.ffmpeg = sv("ffmpeg", "")
        self.profile = sv("profile", "draft")
        self.chunk = sv("chunk", "6")
        self.device = sv("device", "GPU")
        self.samples = sv("samples", "")
        self.res_pct = sv("res_pct", "")
        self.template = sv("template", "")
        self.cmd_fps = sv("cmd_fps", "24")
        self.cmd_size = sv("cmd_size", "")
        self.url = sv("url", "")
        self.key = tk.StringVar(value="")
        self.worker_engine = sv("worker_engine", "")
        self.worker_cache = sv("worker_cache", str(CACHE))
        self.span_vars = {"frames": sv("span_frames", ""), "shot": sv("span_shot", ""), "command": sv("span_cmd", "1-24")}
        import socket as _socket, uuid as _uuid
        default_node = re.sub(r"[^a-zA-Z0-9_.-]", "_", _socket.gethostname())[:50] + "-" + _uuid.uuid4().hex[:6]
        self.worker_node = sv("worker_node", default_node)
        self.last_job = str(stored.get("last_job", "") or "")
        self.link_leftover = bool(stored.get("link_leftover", False))
        self.link_busy = False
        if not self.url.get().strip():
            st = read_link_state()
            peer = st.get("PeerIp") if st.get("Role") == "Worker" else ""
            self.url.set(f"http://{peer}:{st.get('Port', 8765)}" if peer else "http://192.168.50.1:8765")
        if isinstance(self._saved_pair,dict) and self._saved_pair.get("url"):
            self.url.set(self._saved_pair["url"])
        self.pair = tk.StringVar(value="未启动主机")

        # ---------- 顶部 ----------
        heading=ttk.Frame(self)
        heading.pack(fill="x",padx=18,pady=(10,0))
        ttk.Label(heading,text=APP,style="Title.TLabel").pack(side="left")
        ttk.Label(heading,text=f"   /   v{VERSION}    ", foreground="#476576").pack(side="left")
        self.header_role=ttk.Label(heading,text="主机",foreground="#126554",font=("Microsoft YaHei UI",10,"bold"))
        self.header_role.pack(side="left")
        ttk.Button(heading,text="返回角色选择",command=self.role_home).pack(side="right")
        linkbar = ttk.Frame(self); linkbar.pack(fill="x", padx=18, pady=(6, 0))
        self.link_label = tk.StringVar(value="直连网络：未配置")
        ttk.Label(linkbar, textvariable=self.link_label, foreground="#0a5d84").pack(side="left")
        ttk.Button(linkbar,text="设备与诊断",command=self.diagnostics_window).pack(side="right",padx=6)
        self.btn_restore_net = ttk.Button(linkbar, text="恢复网络", command=self.restore_network, width=10)
        self.btn_restore_net.pack(side="right")
        self.btn_setup_net = ttk.Button(linkbar, text="一键组网", command=self.setup_network, width=10)
        self.btn_setup_net.pack(side="right", padx=(0, 6))
        self.tabs = ttk.Notebook(self); self.tabs.pack(fill="x", padx=18, pady=8)

        # ---------- 主机管理 ----------
        host = ttk.Frame(self.tabs, padding=10)
        self.tabs.add(host, text="  主机管理  ")
        host.columnconfigure(1, weight=1)

        def hrow(r, label, var, kind=None):
            l = ttk.Label(host, text=label); l.grid(row=r, column=0, sticky="w", padx=(0, 8), pady=2)
            e = ttk.Entry(host, textvariable=var); e.grid(row=r, column=1, sticky="ew", pady=2)
            w = {"label": l, "entry": e}
            if kind:
                def choose():
                    v = filedialog.askdirectory() if kind == "dir" else filedialog.askopenfilename(
                        filetypes=[("Blender 工程", "*.blend"), ("可执行文件", "*.exe"), ("所有文件", "*.*")])
                    if v:
                        var.set(v)
                b = ttk.Button(host, text="浏览", command=choose, width=6)
                b.grid(row=r, column=2, sticky="w", padx=(6, 0), pady=2)
                b.help_text="选择"+label+"。"
                w["button"] = b
            return w

        def storage_row(panel,r):
            ttk.Label(panel,text="总目录").grid(row=r,column=0,sticky="w",pady=3)
            line=ttk.Frame(panel)
            line.grid(row=r,column=1,columnspan=2,sticky="ew",pady=3)
            ttk.Entry(line,textvariable=self.workspace_root,state="readonly").pack(side="left",fill="x",expand=True)
            ttk.Button(line,text="选择总目录",command=self.choose_workspace).pack(side="left",padx=5)
            ttk.Button(line,text="打开总目录",command=self.open_workspace).pack(side="left")
        storage_row(host,0)
        ttk.Label(host, text="绑定网卡 IPv4 / 端口").grid(row=1, column=0, sticky="w", pady=2)
        line = ttk.Frame(host); line.grid(row=1, column=1, columnspan=2, sticky="w", pady=2)
        self.ip_box = ttk.Combobox(line, textvariable=self.host_ip, values=["127.0.0.1"], width=30)
        self.ip_box.pack(side="left")
        ttk.Label(line, text="端口").pack(side="left", padx=(10, 4))
        ttk.Entry(line, textvariable=self.port, width=7).pack(side="left")
        self.btn_host = ttk.Button(line, text="启动主机", command=self.host_start); self.btn_host.pack(side="left", padx=(10, 4))
        ttk.Button(line, text="复制配对信息", command=self.copy_pair).pack(side="left")
        ttk.Button(line, text="已配对设备", command=self.forget_all).pack(side="left", padx=4)
        self.pair_label = ttk.Label(host, textvariable=self.pair, foreground="#0a7d84")
        self.pair_label.grid(row=2, column=0, columnspan=3, sticky="w", pady=(2, 4))

        ttk.Label(host, text="任务类型").grid(row=3, column=0, sticky="w", pady=2)
        line = ttk.Frame(host); line.grid(row=3, column=1, columnspan=2, sticky="w", pady=2)
        tp = ttk.Combobox(line, textvariable=self.task_type, values=list(TYPES.keys()), state="readonly", width=20)
        tp.pack(side="left"); tp.bind("<<ComboboxSelected>>", lambda e: self.apply_task_type())
        ttk.Button(line, text="载入预设", command=self.load_preset).pack(side="left", padx=(12,4))
        ttk.Button(line, text="保存预设", command=self.save_preset).pack(side="left")
        ttk.Button(line,text="项目体检",command=self.check_project).pack(side="left",padx=(5,0))
        self.preset_note = tk.StringVar(value="预设只填表，不创建任务")
        ttk.Label(line, textvariable=self.preset_note, foreground="#476576").pack(side="left", padx=9)

        self.w_model = hrow(4, "模型 .blend", self.model, "file")
        self.w_blender = hrow(5, "渲染内核 blender.exe", self.blender, "file")
        self.w_engine = hrow(6, "镜头脚本目录（film.py）", self.engine, "dir")

        ttk.Label(host, text="渲染选项").grid(row=7, column=0, sticky="w", pady=2)
        self.opt_cell = ttk.Frame(host); self.opt_cell.grid(row=7, column=1, columnspan=2, sticky="w", pady=2)
        self.opt_frames = ttk.Frame(self.opt_cell)
        ttk.Label(self.opt_frames, text="设备").pack(side="left")
        ttk.Combobox(self.opt_frames, textvariable=self.device, values=["GPU", "CPU"], state="readonly", width=6).pack(side="left", padx=(4, 10))
        ttk.Label(self.opt_frames, text="采样覆盖").pack(side="left")
        ttk.Entry(self.opt_frames, textvariable=self.samples, width=6).pack(side="left", padx=(4, 10))
        ttk.Label(self.opt_frames, text="分辨率比例%").pack(side="left")
        ttk.Entry(self.opt_frames, textvariable=self.res_pct, width=5).pack(side="left", padx=(4, 10))
        ttk.Label(self.opt_frames, text="留空 = 用 .blend 文件自身设置", foreground="#666").pack(side="left")
        self.opt_cmd = ttk.Frame(self.opt_cell)
        ttk.Label(self.opt_cmd, text="帧率").pack(side="left")
        ttk.Entry(self.opt_cmd, textvariable=self.cmd_fps, width=6).pack(side="left", padx=(4, 10))
        ttk.Label(self.opt_cmd, text="期望分辨率（可空，如 1920x1080）").pack(side="left")
        ttk.Entry(self.opt_cmd, textvariable=self.cmd_size, width=12).pack(side="left", padx=(4, 10))
        self.opt_shot = ttk.Frame(self.opt_cell)
        ttk.Label(self.opt_shot, text="模式").pack(side="left")
        ttk.Combobox(self.opt_shot, textvariable=self.profile, values=["preview", "draft", "final"], state="readonly", width=8).pack(side="left", padx=(4, 10))
        ttk.Label(self.opt_shot, text="preview = 每镜一张；draft = 低清动态；final = 正式", foreground="#666").pack(side="left")

        ttk.Label(host, text="帧号范围 / 每批帧").grid(row=8, column=0, sticky="w", pady=2)
        line = ttk.Frame(host); line.grid(row=8, column=1, columnspan=2, sticky="w", pady=2)
        self.span_entry = ttk.Entry(line, textvariable=self.span_vars["frames"], width=22); self.span_entry.pack(side="left")
        ttk.Label(line, text="每批上限").pack(side="left", padx=(10, 4))
        ttk.Entry(line, textvariable=self.chunk, width=5).pack(side="left")
        ttk.Checkbutton(line, text="智能分配",variable=self.smart,command=self.schedule_mode).pack(side="left",padx=5)
        ttk.Checkbutton(line,text="常驻 Blender",variable=self.resident,onvalue="1",offvalue="0",command=self.resident_changed).pack(side="left",padx=4)
        self.span_hint = ttk.Label(line, text="", foreground="#666"); self.span_hint.pack(side="left", padx=10)

        ttk.Label(host,text="新任务图片和视频").grid(row=9,column=0,sticky="w",pady=2)
        self.output_entry=ttk.Entry(host,textvariable=self.output_root,state="readonly")
        self.output_entry.grid(row=9,column=1,columnspan=2,sticky="ew",pady=2)

        self.lbl_tpl = ttk.Label(host, text="命令模板")
        self.lbl_tpl.grid(row=10, column=0, sticky="w", pady=2)
        self.tpl_entry = ttk.Entry(host, textvariable=self.template)
        self.tpl_entry.grid(row=10, column=1, columnspan=2, sticky="ew", pady=2)
        self.tpl_hint = ttk.Label(host, text='占位符：{blender} {blend} {frame} {fid} {out} {outdir} {stem}。示例："{blender}" -b "{blend}" -o "{outdir}/f_" -F PNG -f {frame}',
                                  foreground="#666")
        self.tpl_hint.grid(row=11, column=0, columnspan=3, sticky="w")

        bar = ttk.Frame(host); bar.grid(row=12, column=0, columnspan=3, sticky="w", pady=(8, 3))
        for title, fun in [("开工检查", lambda: self.prepare(True)), ("检查并准备", self.prepare), ("开始 / 继续", lambda: self.host_mode("running")),
                           ("暂停派发", lambda: self.host_mode("paused")), ("主机也参与", self.local_worker), ("重试失败帧", self.retry)]:
            ttk.Button(bar, text=title, command=fun,style="Accent.TButton" if title in ("开工检查","开始 / 继续") else "TButton").pack(side="left", padx=(0, 4))
        bar = ttk.Frame(host); bar.grid(row=13, column=0, columnspan=3, sticky="w", pady=3)
        for title, fun in [("加入队列",lambda:self.prepare(enqueue=True)), ("任务列表与历史",self.show_queue), ("重渲帧…", self.requeue_frames), ("二次渲染…", self.repeat_job), ("任务详情 / 运镜路线", self.show_job_detail)]:
            ttk.Button(bar, text=title, command=fun).pack(side="left", padx=(0, 4))
        bar = ttk.Frame(host); bar.grid(row=14, column=0, columnspan=3, sticky="w", pady=3)
        for title, fun in [("失败帧详情", self.show_failures), ("归档当前任务", self.archive_job), ("打包便携内核", self.pack_runtime),
                           ("打开结果目录", self.open_results), ("合成完整连续帧视频", self.encode)]:
            ttk.Button(bar, text=title, command=fun).pack(side="left", padx=(0, 4))
        self.w_ffmpeg = hrow(15, "主机 FFmpeg（合成可选）", self.ffmpeg, "file")

        # ---------- 工作机 / 副机 ----------
        work = ttk.Frame(self.tabs, padding=10)
        self.tabs.add(work, text="  工作机 / 副机  ")
        self.worker_panel=work
        self.host_panel=host
        work.columnconfigure(1, weight=1)

        def wrow(r, label, var, kind=None, button=None):
            ttk.Label(work, text=label).grid(row=r, column=0, sticky="w", padx=(0, 8), pady=3)
            ttk.Entry(work, textvariable=var, show="●" if var is self.key else "").grid(row=r, column=1, sticky="ew", pady=3)
            if kind:
                def choose():
                    v = filedialog.askdirectory() if kind == "dir" else filedialog.askopenfilename(
                        filetypes=[("Blender 工程", "*.blend"), ("可执行文件", "*.exe"), ("所有文件", "*.*")])
                    if v:
                        var.set(v)
                browse=ttk.Button(work, text="浏览", command=choose, width=6)
                browse.help_text="选择"+label+"。"+("留空时使用主机打包的内核。" if r==4 else "计算时临时存放素材，主机收图确认后逐张清理。")
                browse.grid(row=r, column=2, padx=(6, 0))
            elif button:
                ttk.Button(work, text=button[0], command=button[1], width=14).grid(row=r, column=2, padx=(6, 0))

        self.network_panel(work)
        wrow(2, "主机地址", self.url, button=("粘贴配对信息", self.paste_pair))
        wrow(3, "手动配对码（可选）", self.key)
        wrow(4, "本机 Blender（可留空）", self.worker_engine, "file")
        storage_row(work,5)
        line = ttk.Frame(work); line.grid(row=6, column=0, columnspan=3, sticky="w", pady=10)
        ttk.Button(line,text="双机联调",command=self.test_connection).pack(side="left",padx=(0,6))
        ttk.Button(line, text="参与渲染", style="Accent.TButton",command=self.remote_worker).pack(side="left", padx=(0, 6))
        ttk.Button(line, text="完成当前帧后停止", command=self.stop_worker).pack(side="left", padx=(0, 8))
        ttk.Checkbutton(line,text="常驻 Blender",variable=self.resident,onvalue="1",offvalue="0",command=self.resident_changed).pack(side="left",padx=4)
        ttk.Label(line, text="内核留空可自动下载。",foreground="#476576").pack(side="left")

        # ---------- 状态区 ----------
        bar = ttk.Frame(self, padding=(18, 2)); bar.pack(fill="x")
        self.status = tk.StringVar(value="主机与工作机均未连接")
        ttk.Label(bar, textvariable=self.status, font=("Microsoft YaHei UI", 10, "bold"),wraplength=width-60,justify="left").pack(anchor="w")
        self.progress = ttk.Progressbar(bar, maximum=100); self.progress.pack(fill="x", pady=3)
        table = ttk.Frame(self)
        table.pack(fill="x",padx=18,pady=(0,5))
        self.tree = ttk.Treeview(table, columns=("name", "link", "gpu", "vram", "task", "done", "avg", "eta", "detail"), show="headings", height=3 if height<830 else 4)
        for col, name, w in [("name", "电脑", 102), ("link", "连接", 48), ("gpu","显卡",154), ("vram","显存",105),
                             ("task", "当前帧", 94), ("done", "完成 / 总帧", 98), ("avg", "均耗时", 66),
                             ("eta","本批剩余",77), ("detail", "工作状态", 168)]:
            self.tree.heading(col, text=name)
            self.tree.column(col, width=w, anchor="center" if col != "detail" else "w")
        self.tree.tag_configure("offline",foreground="#798794")
        self.tree.tag_configure("online",foreground="#086953")
        scroll = ttk.Scrollbar(table, orient="vertical", command=self.tree.yview)
        self.tree.configure(yscrollcommand=scroll.set)
        scroll.pack(side="right",fill="y")
        self.tree.pack(side="left",fill="x",expand=True)
        self.log = tk.Text(self, height=8, state="disabled", font=("Consolas", 9), wrap="word")
        self.log.pack(fill="both", expand=True, padx=18, pady=(0, 10))

        self.init_guided(heading,linkbar,bar)
        self.apply_task_type()
        self.refresh_link_label()
        self.role_page()
        self.tabs.bind("<<NotebookTabChanged>>", self.tab_changed)
        self.after(200, self.drain); self.after(1200, self.poll)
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
        # Each App owns its Tcl interpreter. Release scheduled callbacks first.
        for timer in self.tk.splitlist(self.tk.call("after", "info")):
            # Leave command deletion to the widget that registered it.
            self.tk.call("after", "cancel", timer)
        super().destroy()

    # ---------- settings ----------
    def _load_settings(self):
        try:
            path=SETTINGS
            if path.name=='workspace-settings-v180.json' and not path.exists():
                path=DATA_DIR/'workspace-settings.json'
            if path==storage.data_dir()/path.name and not path.exists():
                path=DATA_DIR/"settings.json"
                if not path.exists():
                    path=storage.legacy_dir()/"settings.json"
            if not path.exists() and SETTINGS.name=='workspace-settings-v180.json' and DATA_DIR.parent.name=='双机渲染台数据':
                other=DATA_DIR.parent.parent/'DualRender Data'/DATA_DIR.name
                for name in ('workspace-settings-v180.json','workspace-settings.json'):
                    if not (other/name).is_file():continue
                    prefs=json.loads((other/name).read_text('utf-8-sig'))
                    if prefs.get('workspace_root') and Path(prefs['workspace_root']).is_dir():
                        return {k:prefs[k] for k in ('workspace_root','blender','ffmpeg','last_job','custom_output','output_workspace') if k in prefs}
            return json.loads(path.read_text("utf-8-sig"))
        except Exception:
            return {}

    def save_settings(self):
        try:
            DATA_DIR.mkdir(parents=True, exist_ok=True)
            data = {k: v.get() for k, v in self._sv.items()
                    if k not in ("host_root","worker_cache","output_root")}
            data["smart"] = self.smart.get()
            data["partner"] = self._saved_pair
            data["last_job"] = getattr(self, "last_job", "")
            data["link_leftover"] = bool(getattr(self, "link_leftover", False))
            data['custom_output']=self.output_root.get()
            data['output_workspace']=self.workspace_root.get()
            lan.write_json(storage.writable_path(SETTINGS), data)
            return True
        except (OSError,ValueError) as e:
            self.report("设置保存失败：" + str(e))
            return False

    def workspace_ready(self):
        try:
            paths=storage.layout(self.workspace_root.get())
            if self.storage_error or not all(p.is_dir() for p in paths[1:]):
                raise ValueError(self.storage_error or "数据盘或子目录不可用。请接回原盘或重新选择总目录。")
            return True
        except (OSError,ValueError) as exc:
            messagebox.showerror("总目录不可用",str(exc))
            return False

    def open_workspace(self):
        if self.workspace_ready():
            try:
                os.startfile(self.workspace_root.get())
            except OSError as exc:
                messagebox.showerror("打开失败",str(exc))

    def choose_workspace(self):
        if self.c or self.server or self.worker_active() or self.starting or self.busy or self._link_wait or self.link_busy:
            return messagebox.showinfo("选择总目录","主机已启动时请重开程序，在首页更换。副机请先停止参与并等待当前操作结束。")
        current=self.workspace_root.get()
        selected=filedialog.askdirectory(title="选择总目录 · 自动创建临时缓存、渲染成果和任务记录",
                                         initialdir=current if Path(current).is_dir() else None)
        if not selected:
            return
        try:
            paths=storage.provision(selected)
            if self.c or self.server or self.worker_active() or self.starting or self.busy:
                raise ValueError("本机已开始工作，暂时不能更换总目录。")
            old_output=self.output_root.get()
            self.workspace_root.set(str(paths.root))
            self.output_root.set(str(paths.results))
            if not self.save_settings():
                self.workspace_root.set(current)
                self.output_root.set(old_output)
                raise OSError("无法记住设置，已保留原总目录。")
            self.host_root.set(str(paths.records))
            self.worker_cache.set(str(paths.cache))
            view=getattr(self,'_studio',None)
            if view:
                from .continuity import history_hint
                view.last_hint=history_hint(paths.records)
            self.storage_error=""
            if getattr(sys,"frozen",False):
                storage.use_cache(paths.cache)
            self.machine_note.set(checks.startup(str(paths.records),str(paths.cache),self.blender.get() or self.worker_engine.get()))
            self.report("已切换总目录。原任务和图片保留在旧目录，选回原目录即可继续使用。")
            self.refresh_guide()
        except (ValueError,OSError) as exc:
            messagebox.showerror("总目录不可用",str(exc))

    def _sync_output(self,*args):
        if self.c:
            self.c.default_output_root=self.output_root.get().strip()

    PROJECT_FIELDS = ("task_type","model","engine","blender","ffmpeg","profile","chunk","device",
                      "samples","res_pct","template","cmd_fps","cmd_size","span_shot","span_frames","span_cmd")

    def save_preset(self):
        filename = filedialog.asksaveasfilename(initialdir=self.host_root.get(),title="保存项目预设", defaultextension=".json",
                                              filetypes=[("DualRender 项目","*.json")])
        if not filename:
            return
        try:
            data = {k:self._sv[k].get() for k in self.PROJECT_FIELDS}
            lan.write_json(storage.writable_path(filename), {"format":"DualRender/1","fields":data,"smart":self.smart.get()})
            self.preset_note.set("已保存  "+Path(filename).stem[:24])
        except Exception as e:
            messagebox.showerror("保存预设失败",str(e))

    def load_preset(self):
        if self.busy or self.starting:
            return messagebox.showinfo("载入预设","请等待当前操作结束")
        filename = filedialog.askopenfilename(title="载入项目预设", filetypes=[("DualRender 项目","*.json")])
        if not filename:
            return
        try:
            path=Path(filename)
            data=read(path)
            fields=data.get("fields",{})
            if (data.get("format")!="DualRender/1" or fields.get("task_type") not in TYPES
                    or not all(isinstance(x,str) for x in fields.values())
                    or fields.get("profile","draft") not in ("preview","draft","final")):
                raise ValueError("项目预设格式或版本无效")
            if fields["task_type"]=="命令模板" and not messagebox.askyesno(
                    "核对命令模板","此预设包含命令，请检查后再载入。\n\n"+fields.get("template",""),default="no"):
                return
            for k in ("model","engine","blender","ffmpeg"):
                if fields.get(k) and not Path(fields[k]).is_absolute():
                    fields[k]=str((path.parent/fields[k]).resolve())
            for k in self.PROJECT_FIELDS:
                if k in fields:
                    self._sv[k].set(fields[k])
            self.apply_task_type()
            if not self.c or not self.c.state:
                self.smart.set(bool(data.get("smart",True)))
                if self.c:
                    self.c.smart=self.smart.get()
            self._preset_file=str(path)
            self.preset_note.set("已载入  "+path.stem[:24])
            self.report("预设已填入表单。请点「开工检查」核对，已有任务不变。")
        except Exception as e:
            messagebox.showerror("载入预设失败",str(e))

    # ---------- task type / rows ----------
    def apply_task_type(self):
        d = TYPES.get(self.task_type.get(), "frames")
        self.opt_frames.pack_forget(); self.opt_cmd.pack_forget(); self.opt_shot.pack_forget()
        show_engine = (d == "shot"); show_tpl = (d == "command")
        for w in self.w_engine.values():
            if show_engine: w.grid()
            else: w.grid_remove()
        if show_tpl:
            self.lbl_tpl.grid(); self.tpl_entry.grid(); self.tpl_hint.grid()
        else:
            self.lbl_tpl.grid_remove(); self.tpl_entry.grid_remove(); self.tpl_hint.grid_remove()
        if d == "frames":
            self.opt_frames.pack(anchor="w")
            self.span_entry.configure(textvariable=self.span_vars["frames"])
            self.span_hint.configure(text="空白 = 全部帧；例：1-120 或 1,3,5-10")
            self.w_model["label"].configure(text="模型 .blend"); self.w_blender["label"].configure(text="渲染内核 blender.exe")
        elif d == "command":
            self.opt_cmd.pack(anchor="w")
            self.span_entry.configure(textvariable=self.span_vars["command"])
            self.span_hint.configure(text="必填：1-24 或 1,3,5-10（{frame}=帧号，{fid}=帧 id）")
            self.w_model["label"].configure(text="模型 .blend（可留空）"); self.w_blender["label"].configure(text="渲染内核（可留空）")
        else:
            self.opt_shot.pack(anchor="w")
            self.span_entry.configure(textvariable=self.span_vars["shot"])
            self.span_hint.configure(text="全局帧号，空白 = 全部；preview 每镜一张")
            self.w_model["label"].configure(text="模型 .blend"); self.w_blender["label"].configure(text="渲染内核 blender.exe")

        if hasattr(self,"host_panel") and self._role=="host":
            self.tabs.configure(height=0)
            self.update_idletasks()
            self.tabs.configure(height=self.host_panel.winfo_reqheight())

    def _detect_ips(self):
        ips = list_local_ips()
        self.events.put(("ips", ips))

    def direct_url(self):
        st=read_link_state()
        if st.get("Role")=="Worker" and st.get("PeerIp") and st.get("Phase","Active")=="Active":
            return lan.service_url(st["PeerIp"],st.get("Port",8765))
        return ""

    def _update_ips(self, ips):
        self._interfaces = [ip for ip,name,physical in ips if physical and lan.local_address(ip)]
        if self._role == "worker" and not self._link_wait and not self._known_hosts and not self._paired_client:
            self._net_retry = 0
        self.adapter_note.set("   ·   ".join(f"{name}  {ip}" for ip,name,physical in ips if physical)
                              or "未检测到局域网地址，请检查网线或 Wi-Fi。")

        mapping = {ip: (f"{ip}  [{name}]" if name else ip) + ("" if phys else " · 虚拟") for ip, name, phys in ips}
        self.ip_box.configure(values=list(mapping.values()) or ["127.0.0.1"])
        if not (self.server or self.starting):
            cur = parse_ip(self.host_ip.get())
            if cur in mapping:
                self.host_ip.set(mapping[cur])
            elif not cur or cur == "127.0.0.1" or (self._interfaces and cur not in mapping and not self.starting):
                best = pick_bind_ip(ips)
                self.host_ip.set(mapping.get(best, best))
        st = read_link_state()
        if st.get("Role") == "Worker" and st.get("PeerIp") and self.url.get().strip() in ("", "http://192.168.50.1:8765"):
            self.url.set(f"http://{st['PeerIp']}:{st.get('Port', 8765)}")

    # ---------- 一键组网 / 恢复网络 ----------
    def _refresh_ips_async(self):
        threading.Thread(target=self._detect_ips, daemon=True).start()

    def refresh_link_label(self):
        st = read_link_state()
        if not st:
            self.link_label.set("直连网络：未配置（需要网线直连时点右侧「一键组网」；已有局域网可跳过）")
            return
        role = "主机" if st.get("Role") == "Host" else "副机"
        if st.get("Phase") == "Unreadable":
            self.link_label.set("直连备份无法读取，请检查备份文件，切勿重新组网")
            return
        if st.get("Phase") in ("Preparing", "Restoring"):
            self.link_label.set(f"直连设置未完成 · {st.get('Alias', '')} · 请点「恢复网络」重试")
            return
        alias = f"（{st.get('Alias')}）" if st.get("Alias") else ""
        extra = " · 多机 /24 规则" if st.get("Multi") else ""
        self.link_label.set(f"直连网络：{role} {st.get('IP')}{alias} → 对端 {st.get('PeerIp', '—')} · 端口 {st.get('Port', 8765)}{extra} · 退出时会提示恢复")

    def _set_bind_ip(self, ip):
        self.host_ip.set(str(ip))

    def _check_leftover_link(self):
        if self.closing:
            return
        dialog = getattr(self,"_rehearsal",None)
        if dialog and dialog.winfo_exists():
            self.after(1000,self._check_leftover_link)
            return
        st = read_link_state()
        if not st or not (self.link_leftover or st.get("ManagedByApp") or st.get("Phase") in ("Preparing", "Restoring")):
            return
        role = "主机" if st.get("Role") == "Host" else "副机"
        if messagebox.askyesno("上次直连网络未恢复",
                               f"检测到本机上次组网后没有恢复网络设置：\n\n{role}  {st.get('IP')}（{st.get('Alias', '')}）→ 对端 {st.get('PeerIp', '')}\n\n"
                               "现在恢复原网络设置吗？\n选「否」保留直连配置继续使用，下次启动仍会提醒。"):
            self.restore_network(confirm=False)

    def _run_link_script(self, role, extra_args=None, timeout=240):
        """启动组网脚本（脚本内部自行请求 UAC；Auto 会在新的管理员窗口里交互），轮询 ResultFile 拿结果。"""
        script = directlink_path()
        fd, res = tempfile.mkstemp(prefix="dr-link-", suffix=".json")
        os.close(fd)
        try:
            os.unlink(res)
        except OSError:
            pass
        args = ["powershell.exe", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", str(script),
                "-Role", role, "-Port", "8765" if role == "Restore" else str(self.port.get().strip() or 8765)]
        if extra_args:
            args += list(extra_args)
        args += ["-ResultFile", res]
        flags = getattr(subprocess, "CREATE_NEW_CONSOLE", 0)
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
        if role != "Restore":
            try:
                if not 1 <= int(self.port.get().strip() or 8765) <= 65535:
                    raise ValueError
            except ValueError:
                return messagebox.showerror("组网失败", "端口必须为 1–65535 的整数")
        self.link_busy = True
        self.btn_setup_net.state(["disabled"]); self.btn_restore_net.state(["disabled"])
        self.status.set(f"{title}：请在弹出的 PowerShell 窗口里确认（会请求管理员许可）…")
        self.report(f"开始{title}：已打开组网脚本窗口，请按提示操作（选网卡 / 输入 Y）")

        def work():
            try:
                data = self._run_link_script(role, extra, 300)
            except Exception as e:
                data = {"Status": "error", "Message": str(e)}
            self.events.put(("link_done", (role, title, data)))
        threading.Thread(target=work, daemon=True).start()

    def setup_network(self):
        if self.link_busy:
            return
        st = read_link_state()
        if st:
            self.refresh_link_label()
            return messagebox.showinfo("一键组网", f"本机已有直连配置：{st.get('Role')} {st.get('IP')}。\n如需重新配置，请先点「恢复网络」，再重新组网。")
        self.save_settings()
        role = "Worker" if self.tabs.index("current")==1 else "Host"
        if self.server or self.starting or self.worker_active():
            return messagebox.showinfo("一键组网", "先停止工作机或退出主机，再配置直连网卡。")
        self._launch_link_job(role, [], "一键组网")

    def restore_network(self, confirm=True):
        if self.link_busy:
            return
        st = read_link_state()
        if not st:
            self.link_leftover = False
            self.refresh_link_label()
            return messagebox.showinfo("恢复网络", "没有需要恢复的直连设置。")
        if confirm and not messagebox.askyesno("恢复网络", f"恢复原网络设置？\n\n将移除直连 IP {st.get('IP')} 与防火墙规则（{st.get('RuleName', '')}），并恢复该网卡原来的 DHCP / 静态配置。"):
            return
        self._launch_link_job("Restore", ["-Yes"], "恢复网络")

    def _on_link_done(self, v):
        role, title, data = v
        self.link_busy = False
        self.btn_setup_net.state(["!disabled"]); self.btn_restore_net.state(["!disabled"])
        self.refresh_link_label()
        if LINK_STATE.exists():
            self.link_leftover = True
            if data and data.get("Action") == "restore" and data.get("Status") in ("ok", "none"):
                data = {"Status": "error", "Message": "直连备份仍在，未能确认恢复。请检查网卡后重试。"}
        if not data:
            self.report(f"{title}：未收到脚本结果（窗口可能被直接关闭，或未完成管理员授权）")
            self.save_settings(); self.refresh_link_label()
            return
        status = str(data.get("Status", "")); msg = str(data.get("Message", ""))
        if status in ("error", "denied"):
            self.report(f"{title}失败：{msg}")
            self.save_settings(); self.refresh_link_label()
            return messagebox.showwarning(title, msg or "组网脚本执行失败")
        if status == "ok" and data.get("Action") == "setup":
            self.link_leftover = True
            r, ip, peer, port = data.get("Role"), data.get("IP"), data.get("PeerIp"), data.get("Port", 8765)
            if r == "Host":
                self._set_bind_ip(ip)
                self.report(f"组网完成：本机是主机 {ip}（{data.get('Alias', '')}）。请在“主机管理”点“启动主机”，再复制配对信息给副机。")
                self.status.set(f"组网完成：本机主机 {ip}；点“启动主机”，副机选择「我是副机」后可自动发现。")
            else:
                self.url.set(f"http://{peer}:{port}")
                self.report(f"组网完成：本机是副机 {ip}，主机地址 {self.url.get()}。请确认两台电脑的配对弹窗。")
                self.status.set(f"组网完成：本机副机 {ip} → 主机 {peer}；确认配对后可手动参与。")
            self._refresh_ips_async()
            if r == "Worker" and self._role=="worker":
                self._net_retry=0
                self._auto_offer=True
                self._known_hosts=[]
                self.find_hosts()
        elif status == "ok" and data.get("Action") == "restore":
            self.link_leftover = False
            self.report("原网络设置已恢复（直连 IP 与防火墙规则已移除）。")
            self.status.set("已恢复原网络设置。")
            self._refresh_ips_async()
        elif status == "none":
            self.link_leftover = False
            self.report("没有需要恢复的直连设置。")
        elif status == "cancelled":
            self.report(f"{title}已取消，未更改网络设置。")
        elif status == "exists":
            self.report("本机已有直连配置：" + msg)
            messagebox.showinfo(title, (msg + "\n如需重新配置，请先点「恢复网络」。") if msg else "本机已有直连配置。")
        else:
            self.report(f"{title}：{msg or status}")
        self.save_settings()
        self.refresh_link_label()

    # ---------- events ----------
    def report(self, msg):
        self.events.put(("log", str(msg)))

    def drain(self):
        while True:
            try:
                k, v = self.events.get_nowait()
            except queue.Empty:
                break
            if k == "log":
                self._log(v)
            elif k == "control" and self.c:
                self.smart.set(self.c.smart)
                self.show_status(self.c.status())
                self.report(v)
                self.load_history()
            elif k == "status":
                self.show_status(v)
            elif k == "view_status":
                self._polling=False
                client,st,err=v
                if self._role=="worker" and client is self._paired_client and not self.worker_active() and not self._link_wait:
                    if err:
                        self._on_worker_fail(err)
                        if self._worker_down:
                            self._paired_client=None
                            self._net_retry=0
                    else:
                        self._on_worker_status(st)
            elif k == "worker_status":
                self._on_worker_status(v)
            elif k == "worker_fail":
                self._on_worker_fail(v)
            elif k == "done":
                self.busy = False
            elif k == "error":
                self.status.set("操作失败，请查看日志")
                messagebox.showerror("操作失败", v)
            elif k == "host_ready":
                self._host_ready(v)
            elif k == "host_error":
                self._host_error(v)
            elif k == "progress_text":
                self.status.set(v)
            elif k == "ips":
                self._update_ips(v)
            elif k in ("hardware", "transfer", "history", "frame_audit", "project_health"):
                self.desk_event(k,v)
            elif k == "reload_history":
                self.after(100, self.load_history)
            elif k == "gpu":
                self.gpu_note.set(v)
                self.refresh_hardware()
                self.report(v)
            elif k == "machine":
                if self.storage_error:
                    self.machine_note.set("总目录不可用，请重新选择非 C 盘目录")
                else:
                    self.machine_note.set(checks.startup(self.host_root.get(),self.worker_cache.get(),self.blender.get() or self.worker_engine.get()))
            elif k == "reconnected":
                info, client = v
                if self._saved_pair.get("id")==info["id"]:
                    self._paired_client=client
                    self._saved_pair["url"]=client.url
                    self.url.set(client.url)
                    self.report("已重新连接到原主机 "+client.url)
                    self.save_settings()
            elif k == "network":
                self.network_result(v)
            elif k == "pair_prompt":
                self.host_prompt(v)
            elif k == "preflight":
                messagebox.showinfo("开工检查通过", "\n".join(v)+"\n\n未创建任务，未启动渲染。")
            elif k == "link_done":
                self._on_link_done(v)
        self.after(200, self.drain)
        self.refresh_guide()

    def _log(self, msg):
        self.log.configure(state="normal")
        self.log.insert("end", time.strftime("%H:%M:%S ") + msg + "\n")
        self.log.see("end")
        self.log.configure(state="disabled")

    def run_bg(self, fn):
        if self.busy:
            messagebox.showinfo("请稍候", "另一项主机操作尚未结束"); return
        self.busy = True
        def f():
            try:
                fn()
            except Exception as e:
                self.report(str(e)); self.events.put(("error", str(e)))
            finally:
                self.events.put(("done", None))
        threading.Thread(target=f, daemon=True).start()

    # ---------- host ----------
    def need_host(self):
        if not self.c:
            raise ValueError("请先启动主机")

    def host_release(self):
        if self.starting or self.link_busy or self.busy or self._link_wait:
            return False
        if self.c and self.c.state and self.c.state.get("mode")=="running":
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
        self._host_url=""
        try:
            self.btn_host.state(["!disabled"])
        except Exception:
            pass
        return True

    def host_start(self,local_only=False):
        if not self.workspace_ready(): return
        if self.worker_active() or self._link_wait:
            return messagebox.showinfo("主机", "请先停止副机或等待连接操作结束")
        if self.server:
            return messagebox.showinfo("主机", "主机已经在运行")
        if self.starting:
            return
        try:
            ip = '127.0.0.1' if local_only else parse_ip(self.host_ip.get()); port = 0 if local_only else int(self.port.get())
            addr = ipaddress.IPv4Address(ip)
            if not local_only and not 1 <= port <= 65535: raise ValueError("端口超出范围")
            if not (addr.is_private or addr.is_link_local or addr.is_loopback) or addr.is_unspecified:
                raise ValueError("只允许绑定私有 IPv4 地址或本机环回地址")
            root = storage.writable_path(self.host_root.get().strip() or default_host_root())
        except Exception as e:
            return messagebox.showerror("启动失败", str(e))
        self.starting = True; self.btn_host.state(["disabled"])
        self.status.set("正在启动主机并核对已完成帧…")
        self.save_settings()

        def work():
            lock = None
            try:
                root.mkdir(parents=True, exist_ok=True)
                lock = (root / "host.lock").open("a+b")
                if lock.tell() == 0:
                    lock.write(b"0"); lock.flush()
                lock.seek(0)
                import msvcrt
                try:
                    msvcrt.locking(lock.fileno(), msvcrt.LK_NBLCK, 1)
                except OSError:
                    raise ValueError("该数据目录已有主机进程在运行")
                def prog(n, total):
                    self.events.put(("progress_text", f"正在核对已完成帧 {n}/{total}…（首次升级会全量校验一次，之后命中索引秒开）"))
                c = Coordinator(root, progress=prog)
                server = start_server(c, ip, port)
                self.events.put(("host_ready", (c, server, lock, ip, server.server_port)))
            except Exception as e:
                try:
                    if lock: lock.close()
                except Exception:
                    pass
                self.events.put(("host_error", str(e)))
        threading.Thread(target=work, daemon=True).start()

    def _sync_blender(self,*args):
        if self.c:
            self.c.local_blender=self.blender.get().strip()

    def _host_ready(self, v):
        c, server, lock, ip, port = v
        self.starting = False; self.btn_host.state(["!disabled"])
        self.c, self.server, self.hostlock = c, server, lock
        if c.state:
            self.last_job = c.state["job"]
        self._host_url=f"http://{ip}:{port}"
        self._role="host"
        self.tabs.select(0)
        self.tabs.tab(1,state="disabled")
        if not self.advanced:
            self.display_mode(False)
        self.c.hardware = self._gpu
        self._sync_blender()
        self._sync_output()
        self.c.workspace_root=self.workspace_root.get()
        self.announce_host(ip, port)
        try:
            self._control = control.HostControl(c, lambda msg:self.events.put(("control",msg)))
            self.report("本机 CLI / MCP 已就绪 · 会话 "+self._control.identity)
        except Exception as exc:
            self.report("本机 CLI / MCP 启动失败："+str(exc))
        self.btn_host.state(["disabled"])
        self.url.set(f"http://{ip}:{port}"); self.key.set(c.token)
        self.pair.set(f"主机地址 {self.url.get()}    配对码 {fmt_token(c.token)}")
        self.report(f"主机已启动：{self.url.get()}，等待副机确认。")
        self.show_status(c.status())
        if hasattr(self,'_studio'):
            view=self._studio
            view._last_snapshot=0
            if c.state and c.state.get('mode')=='paused' and ip=='127.0.0.1':view.local.set(True)
            view.last_hint=continuity.history_hint(self.host_root.get())
        self.save_settings()

    def _host_error(self, msg):
        self.starting = False; self.btn_host.state(["!disabled"])
        self.status.set("主机未启动"); self.report("主机启动失败：" + msg)
        messagebox.showerror("启动失败", msg)

    def copy_pair(self):
        if not self.c:
            return messagebox.showinfo("主机", "请先启动主机")
        self.clipboard_clear(); self.clipboard_append(self._host_url + "\n" + self.c.token)
        self.report("已复制主机地址与配对码（两行），可在副机点击“粘贴配对信息”一次填入")

    def prepare(self, check_only=False, enqueue=False):
        if not self.workspace_ready(): return
        if not self.c and not check_only:
            return messagebox.showerror("错误", "请先启动主机")
        d = TYPES.get(self.task_type.get(), "frames")
        try:
            chunk = int(self.chunk.get() or 6)
            if d == "frames":
                opts = {"device": self.device.get() or "GPU"}
                if self.samples.get().strip(): opts["samples"] = int(self.samples.get())
                if self.res_pct.get().strip():
                    pct = int(self.res_pct.get())
                    if not 1 <= pct <= 1000: raise ValueError("分辨率比例应在 1–1000")
                    opts["resolution_percent"] = pct
                kw = dict(driver="frames", model=self.model.get().strip(), blender=self.blender.get().strip(),
                          span=self.span_vars["frames"].get(), chunk=chunk, options=opts)
                summary = f"类型：通用帧渲染\n模型：{kw['model']}\n内核：{kw['blender']}\n帧：{kw['span'] or '全部'}  每批：{chunk}\n设备：{opts['device']}  采样覆盖：{opts.get('samples', '文件设置')}  分辨率比例：{opts.get('resolution_percent', '文件设置')}%"
            elif d == "command":
                size = None
                if self.cmd_size.get().strip():
                    m = re.fullmatch(r"\s*(\d+)\s*[xX×*]\s*(\d+)\s*", self.cmd_size.get())
                    if not m: raise ValueError("期望分辨率格式应为 宽x高，例如 1920x1080")
                    size = [int(m.group(1)), int(m.group(2))]
                kw = dict(driver="command", model=self.model.get().strip(), blender=self.blender.get().strip(),
                          template=self.template.get().strip(), span=self.span_vars["command"].get(), chunk=chunk,
                          fps=float(self.cmd_fps.get() or 24), size=size)
                summary = f"类型：命令模板\n模板：{kw['template']}\n帧：{kw['span']}  每批：{chunk}  帧率：{kw['fps']}\n期望分辨率：{size or '不校验（接受任意尺寸 PNG）'}"
            else:
                kw = dict(driver="shot", model=self.model.get().strip(), engine_dir=self.engine.get().strip(),
                          blender=self.blender.get().strip(), profile=self.profile.get(), span=self.span_vars["shot"].get(), chunk=chunk)
                summary = f"类型：镜头驱动\n模型：{kw['model']}\n脚本目录：{kw['engine_dir']}\n内核：{kw['blender']}\n模式：{kw['profile']}  帧：{kw['span'] or '全部'}  每批：{chunk}"
        except Exception as e:
            return messagebox.showerror("参数有误", str(e))
        root = self.c.root if self.c else self.host_root.get().strip() or default_host_root()
        kw["output_root"]=self.output_root.get().strip()
        summary+="\n\n渲染结果目录  "+(kw["output_root"] or str(Path(root)/"jobs"))+"\n每个任务单独存放图片和合成视频。"
        if check_only:
            self.status.set("开工检查中，正在只读核对模型与任务配置…")
            def check():
                notes = checks.preflight(root, **kw)
                self.report("开工检查通过 · "+" · ".join(notes))
                self.events.put(("progress_text","开工检查通过，尚未创建任务"))
                self.events.put(("preflight", notes + [checks.display_drivers()]))
            return self.run_bg(check)
        if enqueue:
            from tkinter import simpledialog
            title = simpledialog.askstring("加入队列","项目名称",initialvalue=Path(kw["model"]).stem or "命令任务")
            if title is None:
                return
            kw.update(enqueue=True,project=title)
        prompt=("检查通过后，程序会把本次所用的模型、脚本和设置单独存到主机。" 
                "以后修改原文件也不会改变这份任务。")
        prompt+=("\n这份任务会加入等待列表，启动队列后才会按顺序处理。" if enqueue else
                 "\n准备好后先暂停。点「开始 / 继续」并确认，才会渲染。")
        if not messagebox.askyesno("加入等待队列" if enqueue else "准备任务 · 不渲染",
                                  prompt+"\n\n"+summary+"\n\n确认准备这份任务？",default="no"):
            return

        def f():
            self.report("正在核对模型、脚本与渲染设置…")
            notes = checks.preflight(root, **kw)
            self.report("检查通过 · "+" · ".join(notes))
            created=self.c.prepare(**kw)
            job=created if enqueue else created["job"]
            self.report("任务结果位置  "+str(outputs.frames(self.c.root,self.c._job_meta(job))))
            self.events.put(("reload_history", None))
            self.report("已加入等待队列，请在「任务列表与历史」中调整顺序。" if enqueue else "任务已准备好，尚未渲染。核对参与的电脑后再点「开始 / 继续」。")
        self.save_settings()
        self.run_bg(f)

    def host_mode(self, mode):
        try:
            self.need_host()
            if mode == "running" and not self.c.state:
                raise ValueError("请先点「检查并准备」")
            if mode == "running" and not messagebox.askyesno("开始渲染", f"即将派发当前任务「{self.c.state.get('title','')}」的待完成帧。\n只有已点参与的电脑会接任务。\n\n确认开始渲染？", default="no"):
                return
            self.c.mode(mode)
            self.show_status(self.c.status())
            self.report("开始派发待完成帧" if mode == "running" else "已暂停派发；已分到的工作机会在当前帧结束后暂停")
        except Exception as e:
            messagebox.showerror("操作失败", str(e))

    def retry(self):
        if not self.c:
            return messagebox.showerror("错误", "请先启动主机")
        self.c.retry_failed()
        self.report("失败帧已重新排队")

    def show_failures(self):
        if not self.c:
            return messagebox.showinfo("失败帧详情", "请先启动主机")
        FailedDialog(self)

    def archive_job(self):
        if not self.c:
            return messagebox.showerror("错误", "请先启动主机")
        if not self.c.state:
            return messagebox.showinfo("归档", "当前没有任务")
        s = self.c.status()
        if s["mode"] == "running":
            return messagebox.showinfo("归档", "请先点击“暂停派发”，等状态变为已暂停后再归档")
        if not messagebox.askyesno("归档当前任务", f"归档任务 {s['job'][:8]}（{s.get('title', '')}，已完成 {s['done']}/{s['total']} 帧）？\n\n归档后可创建新任务；原帧保留在 {s['results']}，日志仍在主机数据目录。是否继续？"):
            return
        try:
            self.c.archive()
            self.load_history()
            self.last_job = s["job"]
            self.save_settings()
            self.report(f"任务 {s['job'][:8]} 已归档，可创建新任务，也可点“二次渲染…”基于该快照换规格重渲")
        except Exception as e:
            messagebox.showerror("归档失败", str(e))

    # ---------- 重渲 / 二次渲染 / 任务详情 ----------
    def _src_job(self):
        if self.c and self.c.state:
            return self.c.state["job"]
        return getattr(self, "last_job", "")

    def requeue_frames(self):
        if not self.c:
            return messagebox.showerror("错误", "请先启动主机")
        if not self.c.state:
            return messagebox.showinfo("重渲帧", "当前没有任务；已归档任务请用“二次渲染…”")
        if not self.c.status().get("done", 0):
            return messagebox.showinfo("重渲帧", "当前任务还没有已完成帧可重渲")
        RequeueDialog(self)

    def repeat_job(self):
        if not self.c:
            return messagebox.showerror("错误", "请先启动主机")
        job = self._src_job()
        if not job:
            return messagebox.showinfo("二次渲染", "还没有可用于二次渲染的任务快照（先完成或归档一个任务）")
        try:
            meta = self.c._job_meta(job)
        except Exception as e:
            return messagebox.showerror("二次渲染", str(e))
        drv = meta.get("driver", "shot")
        try:
            chunk = int(self.chunk.get() or 6)
            span = self.span_vars[drv].get().strip() if drv in self.span_vars else ""
            kw = dict(profile=None, span=span, chunk=chunk, options=None, blender=self.blender.get().strip(), output_root=self.output_root.get().strip())
            if drv == "shot":
                kw["profile"] = self.profile.get()
                assets = self.c.root / "jobs" / job / "assets"
                mapped, total = shot_repeat_ids(meta, read(assets / "shots.json"), read(assets / "config.json"), kw["profile"])
                before = meta.get("profile", "")
                if span and before != kw["profile"]:
                    choice = messagebox.askyesnocancel(
                        "切换模式后的选帧",
                        f"{before} → {kw['profile']}，原选 {len(meta['frames'])} 帧，新时间轴共 {total} 帧。\n"
                        f"是：按原镜头和时间段转换，得到 {len(mapped)} 帧。\n"
                        f"否：使用表单中的新帧号 {span}。\n取消：返回修改。")
                    if choice is None:
                        return
                    if choice:
                        span = kw["span"] = ""
                count = len(parse_range(span, total)) if span else len(mapped)
                scope = "全片" if count == total else (span or "按原镜头和时间段转换")
                desc = (f"沿用任务 {job[:8]} 的冻结模型与分镜，每批 {chunk} 帧。\n"
                        f"{before} 原选 {len(meta['frames'])} 帧 → {kw['profile']} 将渲染 {count}/{total} 帧。\n范围：{scope}")
            elif drv == "frames":
                opts = {"device": self.device.get() or "GPU"}
                if self.samples.get().strip():
                    opts["samples"] = int(self.samples.get())
                if self.res_pct.get().strip():
                    pct = int(self.res_pct.get())
                    if not 1 <= pct <= 1000:
                        raise ValueError("分辨率比例应在 1–1000")
                    opts["resolution_percent"] = pct
                kw["options"] = opts
                desc = f"沿用任务 {job[:8]} 的冻结模型；设备 {opts['device']}，采样覆盖 {opts.get('samples', '不变')}，分辨率比例 {opts.get('resolution_percent', '不变')}%；帧范围：{span or '与上次相同'}；每批 {chunk}"
            else:
                desc = f"沿用任务 {job[:8]} 的冻结模型与命令模板；帧范围：{span or '与上次相同'}；每批 {chunk}"
        except Exception as e:
            return messagebox.showerror("参数有误", str(e))
        if not messagebox.askyesno("二次渲染（新任务）", "将基于当前表单里的参数与源任务快照创建新任务（原任务结果保留，新任务保持暂停，确认后点“开始 / 继续”）：\n\n" + desc + "\n结果目录  "+(kw["output_root"] or str(self.c.root/"jobs"))+"\n\n是否继续？"):
            return
        self.save_settings()

        def f():
            self.report("正在基于已有快照创建二次渲染任务…")
            self.c.prepare_repeat(job, **kw)
            self.report("二次渲染任务已创建（暂停），请核对帧数后点“开始 / 继续”。")
        self.run_bg(f)

    def show_job_detail(self):
        if not self.c:
            return messagebox.showerror("错误", "请先启动主机")
        job = self._src_job()
        if not job:
            return messagebox.showinfo("任务详情", "还没有可查看的任务")
        JobDetailDialog(self, job)

    def pack_runtime(self):
        if not self.c:
            return messagebox.showerror("错误", "请先启动主机")
        exe = self.blender.get().strip()
        if not exe or not Path(exe).is_file():
            return messagebox.showerror("错误", "请先选择便携 Blender 的 blender.exe")
        if not messagebox.askyesno("打包便携内核", "请确认所选 Blender 是未定制的原厂安装。打包并验证后，配对副机会自动下载缺少的组件。继续？"):
            return
        self.run_bg(lambda: self.report("已生成 " + str(self.c.runtime_pack(exe))))

    def open_results(self):
        if self.c and self.c.state:
            try:
                os.startfile(str(outputs.frames(self.c.root,self.c.state,check=True)))
            except (OSError,ValueError) as exc:
                messagebox.showerror("打开失败",str(exc))
        elif self.output_root.get().strip():
            try:
                os.startfile(outputs.normalize(self.output_root.get()))
            except (OSError,ValueError) as exc:
                messagebox.showerror("打开失败",str(exc))
        else:
            messagebox.showinfo("结果目录","当前没有任务。新任务默认保存在主机数据目录的 jobs 文件夹中。")

    def encode(self):
        if not self.c or not self.c.state:
            return
        c = self.c; ff = Path(self.ffmpeg.get().strip())

        def f():
            with c.lock:
                s = c.state
                if s["mode"] != "complete":
                    raise ValueError("帧尚未全部完成")
                ids = sorted(x["id"] for x in s["frames"])
                if not ids:
                    raise ValueError("没有可合成的帧")
                if ids != list(range(ids[0], ids[-1] + 1)):
                    raise ValueError("请先取得连续帧，不能直接合成不连续选段")
                if not ff.is_file():
                    raise ValueError("请选择主机 FFmpeg")
                frames = outputs.frames(c.root,s,check=True)
                target = (frames if s.get("output_root") else c.jobdir()) / ("video-" + uuid_tag() + ".mp4")
                source = frames / "%06d.png"
                fps = s.get("fps") or 24
            cmd = [str(ff), "-hide_banner", "-loglevel", "error", "-n", "-framerate", str(fps), "-start_number", str(ids[0]),
                   "-i", str(source), "-frames:v", str(len(ids)), "-c:v", "libx264", "-pix_fmt", "yuv420p", "-crf", "16", str(target)]
            subprocess.run(cmd, check=True, creationflags=NO_WINDOW)
            subprocess.run([str(ff), "-v", "error", "-i", str(target), "-f", "null", "-"], check=True, creationflags=NO_WINDOW)
            self.report("合成及解码检查成功：" + str(target))
        self.run_bg(f)

    # ---------- worker ----------
    def paste_pair(self):
        try:
            txt = self.clipboard_get()
        except tk.TclError:
            return messagebox.showinfo("粘贴配对信息", "剪贴板是空的")
        url = re.search(r"https?://[A-Za-z0-9.\-]+:\d{1,5}", txt)
        key = re.search(r"\b[A-Za-z0-9]{4}-[A-Za-z0-9]{4}\b|\b[a-fA-F0-9]{16,64}\b", txt)
        if url:
            self.url.set(url.group(0).replace("https://", "http://"))
        if key:
            self.key.set(key.group(0))
        elif not url:
            t = re.sub(r"\s+", "", txt)
            if re.fullmatch(r"[A-Za-z0-9\-]{6,64}", t):
                self.key.set(t)
            else:
                return messagebox.showinfo("粘贴配对信息", "没有在剪贴板中识别到主机地址或配对码")
        self.report("已从剪贴板填入" + ("主机地址 " if url else "") + ("配对码" if (key or not url) else ""))

    def remote_worker(self):
        if self.worker_active():
            return messagebox.showinfo("工作机","已经参与队列")
        if self._link_wait:
            return messagebox.showinfo("工作机","当前连接检查尚未结束，请稍后再试")
        if self.server:
            return messagebox.showinfo("主机已启动","请在主机管理点「主机也参与」。")
        self.check_link(join=True)

    def local_worker(self):
        if not self.c:
            return messagebox.showerror("错误", "请先启动主机")
        self.worker_engine.set(self.blender.get().strip())
        try:
            self.start_worker(Client(self._host_url, self.c.token), self.blender.get().strip())
        except Exception as e:
            messagebox.showerror("启动本机工作机失败", str(e))

    def start_worker(self, client, exe):
        if not self.workspace_ready(): return
        if self.wthread and self.wthread.is_alive():
            return messagebox.showinfo("工作机", "已有工作机线程在运行")
        try:
            cache=storage.writable_path(self.worker_cache.get().strip() or str(CACHE))
            checks.folder_info(cache)
        except (ValueError,OSError) as e:
            return messagebox.showerror("临时工作目录不可用",str(e))
        self.save_settings()
        node = self.worker_node.get().strip() or None
        try:
            self.worker = Worker(client, cache, exe, node=node, report=self.report)
        except (OSError,ValueError) as e:
            return messagebox.showerror("无法创建临时工作目录",str(e))
        if not self.c and self._saved_pair and client.key.startswith("dr2-"):
            saved = dict(self._saved_pair)
            def reconnect():
                info, candidate, _ = lan.reconnect(saved, list(self._interfaces), self.direct_url())
                if candidate.key != client.key:
                    raise ValueError("配对已变化，请停止副机并重新连接")
                saved["url"] = candidate.url
                self.events.put(("reconnected", (info, candidate)))
                return candidate
            self.worker.reconnect = reconnect
        if self.c and client.url==self._host_url:
            self.worker.local_host=self.c
        self.worker.pipeline=True
        self.worker.resident_enabled = self.resident.get()=="1"
        self.worker.hardware = self._gpu
        self.wthread = threading.Thread(target=self.worker.loop, daemon=True)
        self.wthread.start()
        self._worker_fail = 0; self._worker_down = False; self._last_ok = ""
        self.report("工作机已启动，正在连接主机…")

    def resident_changed(self):
        if self.worker:
            self.worker.resident_enabled = self.resident.get()=="1"
        self.save_settings()
        self.report("本机常驻 Blender 已"+("启用" if self.resident.get()=="1" else "关闭")+"，下批生效。暂停或停止参与时释放资源。")

    def stop_worker(self):
        if self.worker:
            self.network_note.set("已请求停止，当前帧处理完后不再领任务。")
            self.worker.halt(); self.report("已请求在当前帧结束后停止工作机")

    def _on_worker_status(self, st):
        self._polling = False; self._worker_fail = 0; self._last_ok = time.strftime("%H:%M:%S")
        if self._worker_down:
            self._worker_down = False
            self.report("与主机的连接已恢复")
        if self.worker_active():
            self.network_note.set("已连接  ·  正在参与队列，等待或执行主机派发的任务")
        self.show_status(st)

    def _on_worker_fail(self, msg):
        self._polling = False; self._worker_fail += 1
        if self._worker_fail >= 2:
            self._worker_down = True
            self.network_note.set("副机连接已中断，正在重试。已交回的帧会保留。")
            tail = f"（最后成功 {self._last_ok}）" if self._last_ok else ""
            self.status.set(f"与主机断开，正在重连…{tail}  {msg}")

    def poll(self):
        if not self.closing:
            self.idle_connection()
            if time.monotonic() >= self._read_after and (self.worker_active() or
                    (self._diagnostic_window and self._diagnostic_window.winfo_exists())):
                self.refresh_hardware()
            if self.c and not self.busy and not self.starting:
                try:
                    st = self.c.status()
                    self.show_status(st)
                    if st["queue_running"] and st["mode"] == "complete":
                        self.run_bg(self.next_job)
                    elif st["queue_running"] and st["failed"] and not st["pending"] and not st["leased"]:
                        self.c.mode("paused")
                        self.report("队列已暂停，有帧多次失败。检查失败帧详情并重试后再启动队列。")
                except Exception as exc:
                    self.report("更新队列状态失败："+str(exc))
            elif self.worker and self.wthread and self.wthread.is_alive() and not self._polling and not self.busy:
                self._polling = True

                def f():
                    try:
                        self.events.put(("worker_status", self.worker.client.json("/api/status", timeout=2)))
                    except Exception as e:
                        self.events.put(("worker_fail", str(e)))
                threading.Thread(target=f, daemon=True).start()
            elif (self._role=="worker" and self._paired_client and not self.busy and not self._polling
                  and not self._link_wait and self.url.get().strip().rstrip("/")==self._paired_client.url):
                self._polling=True
                client=self._paired_client
                node=self.worker_node.get()
                supports_view="viewers" in self._last_status
                def view():
                    try:
                        state=(client.json("/api/view",{"node":node},timeout=3) if supports_view
                               else client.json("/api/status",timeout=3))
                        self.events.put(("view_status",(client,state,None)))
                    except Exception as exc:
                        self.events.put(("view_status",(client,None,str(exc))))
                threading.Thread(target=view,daemon=True).start()
        self.after(2000, self.poll)

    def show_status(self, s):
        self._last_status = s
        self.refresh_guide()
        total = s.get("total", 0); done = s.get("done", 0); pct = 100 * done / max(1, total)
        parts = [MODE.get(s.get("mode"), s.get("mode"))]
        if self._jobs_window and self._jobs_window.winfo_exists() and s.get("job") and self.jobs_table.exists(s["job"]):
            self.jobs_table.set(s["job"],"progress",f"{done} / {total}")
        if s.get("queue_running") or s.get("queued"):
            parts.append(("队列运行中" if s.get("queue_running") else "队列待命")+f" · 等待 {s.get('queued',0)}")
        if s.get("job"):
            parts.append("任务 " + s["job"][:8] + (f" · {s.get('title')}" if s.get("title") else ""))
        parts += [f"{done}/{total} 帧 ({pct:.1f}%)", f"待分配 {s.get('pending', 0)}", f"在跑 {s.get('leased', 0)}", f"失败 {s.get('failed', 0)}"]
        if s.get("mode") == "running" and s.get("rate"):
            parts.append(f"速率 {s['rate'] * 60:.2f} 帧/分")
            if s.get("eta"):
                parts.append("预计剩余 " + fmt_dur(s["eta"]))
        if not s.get("job") and not s.get("queued"):
            self.status.set("设备状态    ·    尚未创建任务" if not s.get("workers") else "设备状态    ·    等待主机准备任务")
        else:
            self.status.set("  ·  ".join(parts))
        self.progress["value"] = pct
        previous = self.tree.yview()[0]
        self.tree.delete(*self.tree.get_children())
        for w in s.get("workers", []):
            if w.get("node") in s.get("viewers",[]) and not w.get("assigned_count"):
                w=dict(w,online=True,detail="仅查看 · 未接任务")
            avg = w.get("avg_sec")
            avg_txt = "—" if avg is None else (f"{avg:.1f} 秒" if avg < 60 else f"{avg / 60:.1f} 分")
            hw = w.get("hardware",{})
            gpu = hw.get("gpu","—").replace("NVIDIA GeForce ","").replace(" Laptop GPU","")
            self.tree.insert("", "end", tags=("online" if w["online"] else "offline",),
                             values=(w["name"], "在线" if w["online"] else "离线", gpu, hw.get("vram","—"), w["assigned"],
                                     f"{w['done']} / {total}", avg_txt, duration(w.get("batch_eta")),w["detail"]))

        for node in s.get("viewers",[]):
            if not any(w.get("node")==node for w in s.get("workers",[])):
                self.tree.insert("", "end", tags=("online",),values=(node.rsplit("-",1)[0],"在线","—","—","—","—","—","—","仅查看 · 未接任务"))
        if previous:
            self.tree.yview_moveto(previous)

    # ---------- close ----------
    def close(self):
        dialog = getattr(self,"_rehearsal",None)
        if dialog and dialog.winfo_exists() and dialog.running:
            return dialog.lift()
        if self.busy:
            return messagebox.showinfo("请稍候", "正在复制、打包、校验或合成，结束后再关闭")
        if self.starting:
            return messagebox.showinfo("请稍候", "主机正在启动，请等状态栏恢复后再关闭")
        if self.closing:
            return
        if self.link_busy:
            return messagebox.showinfo("请稍候", "组网或恢复尚未结束，请等待脚本返回")
        st = read_link_state()
        restore_link = False
        if st:
            role = "主机" if st.get("Role") == "Host" else "副机"
            ans = messagebox.askyesnocancel("退出", f"退出前是否恢复原网络设置？\n\n本机当前仍是直连网络：{role} {st.get('IP')}（{st.get('Alias', '')}）\n\n"
                                                    "「是」：恢复原网络设置并退出\n「否」：不恢复直接退出（下次启动会弹窗提醒）\n「取消」：返回程序")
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
            if self.c and self.c.state and self.c.state["mode"] != "complete":
                self.c.mode("paused")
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
                self.status.set("正在恢复原网络设置（如弹出管理员许可请确认）…")
                try:
                    self.update_idletasks()
                except Exception:
                    pass
                try:
                    data = self._run_link_script("Restore", ["-Yes"], 90)
                except Exception as e:
                    data = {"Status": "error", "Message": str(e)}
                if data and data.get("Status") in ("ok", "none") and not LINK_STATE.exists():
                    self.link_leftover = False
                else:
                    self.link_leftover = True
                    msg = (data or {}).get("Message") or "未收到恢复结果（可能取消了管理员授权）"
                    try:
                        messagebox.showwarning("恢复网络", "网络设置未能自动恢复：" + msg + "\n请稍后运行 恢复原网络设置.cmd，或下次启动时按提示恢复。")
                    except Exception:
                        pass
                try:
                    self.save_settings()
                except Exception:
                    pass
            try:
                if self.server:
                    self.server.shutdown(); self.server.server_close()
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
    if getattr(sys, "frozen", False) and os.name == "nt":
        # PyInstaller 的 DLL 目录不能泄漏给便携 Blender / FFmpeg 子进程
        import ctypes
        ctypes.windll.kernel32.SetDllDirectoryW(None)
    if "--self-test" in sys.argv:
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
            if "--resident-test" in sys.argv:
                from . import resident_check
                resident_check.run(sys.argv[sys.argv.index("--resident-test")+1])
            if "--network-test" in sys.argv:
                lan.self_test()
            if "--rehearsal" in sys.argv:
                from .rehearsal import run
                if not run()["passed"]:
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


if __name__ == "__main__":
    main()
