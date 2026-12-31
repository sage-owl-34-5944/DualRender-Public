"""Worker-only desktop. Explicit pairing and participation, built-in frames only."""
import os
from pathlib import Path
import queue
import re
import secrets
import socket
import sys
import threading
import tkinter as tk
from tkinter import ttk, messagebox, filedialog, simpledialog
from . import VERSION, lan, checks, diagnostics, storage, core
from .delivery import tr
from . import studio_theme as theme
from .studio import phase,duration
from .tasks import background

def suggested(name):
    m = re.search(r'Worker_([\d.]+)_(\d+)',name)
    return lan.service_url(m[1],m[2]) if m and lan.local_address(m[1]) and len(m[2])<=5 and 1<=int(m[2])<=65535 else ''

def addresses():
    try:
        import ifaddr
        ips = [ip.ip for a in ifaddr.get_adapters() for ip in a.ips if isinstance(ip.ip,str)]
    except Exception:
        try:
            ips = socket.gethostbyname_ex(socket.gethostname())[2]
        except OSError:
            ips = []
    return list(dict.fromkeys(ip for ip in ips if lan.local_address(ip) and not ip.startswith('127.')))

class Desktop(tk.Tk):
    def __init__(self):
        super().__init__()
        self.title('DualRender Worker   /   '+VERSION)
        self.configure(bg=theme.BG)
        ttk.Style(self).theme_use('clam')
        theme.configure(self)
        theme.dark_title(self)
        self.resizable(False,False)
        self.client = self.worker = self.thread = None
        self.busy = self.quitting = self.leaving = False
        self.events = queue.SimpleQueue()
        self.hardware = {}
        self.settings = storage.data_dir()/'worker-150.json'
        self.settings.parent.mkdir(parents=True,exist_ok=True)
        try:
            self.saved = core.read(self.settings)
            if not isinstance(self.saved,dict):
                self.saved = {}
        except (OSError,ValueError):
            self.saved = {}
        self.address = tk.StringVar(self,value=suggested(Path(sys.executable).name) or self.saved.get('url',''))
        self.path = tk.StringVar(self,value=self.saved.get('root',str(storage.default_root(storage.data_dir()))))
        self.status = tk.StringVar(self,value=tr('Enter the host address or discover it on the LAN.','填入主机地址，或在局域网中查找。'))
        self.device = tk.StringVar(self,value=tr('Checking graphics driver…','检查显卡驱动中…'))
        self.frame = tk.StringVar(self,value='—')
        self.speed = tk.StringVar(self,value='↓ —     ↑ —')
        tk.Label(self,text='DUALRENDER     /     WORKER      '+VERSION,bg=theme.BG,fg=theme.TEXT,
                 font=('Segoe UI',11,'bold')).pack(anchor='w',padx=22,pady=16)
        pane = ttk.Frame(self,padding=20,style="DR.TFrame")
        pane.pack(fill='both')
        def line():
            row = ttk.Frame(pane,style="DR.TFrame")
            row.pack(fill='x',pady=5)
            return row
        def btn(row,en,zh,fn):
            ttk.Button(row,text=tr(en,zh),command=fn,style="DR.TButton").pack(side='left',padx=3)
        r = line()
        ttk.Entry(r,textvariable=self.address,width=34,style="DR.TEntry").pack(side='left')
        btn(r,'Find host','查找主机',self.find)
        btn(r,'Pair / connect','配对或连接',self.pair)
        r = line()
        ttk.Entry(r,textvariable=self.path,width=45,state='readonly',style='DR.TEntry').pack(side='left')
        btn(r,'Workspace','工作目录',self.folder)
        for var in (self.device,self.status):
            ttk.Label(line(),textvariable=var,style="DR.TLabel",wraplength=490,justify='left').pack(anchor='w')
        ttk.Separator(pane,style="DR.TSeparator").pack(fill='x',pady=9)
        ttk.Label(line(),textvariable=self.frame,font=('Segoe UI',14,'bold'),foreground=theme.ACCENT,style='DR.TLabel').pack(anchor='w')
        ttk.Label(line(),textvariable=self.speed,style="DR.TLabel").pack(anchor='w')
        self.phase=tk.StringVar(value="—")
        ttk.Label(line(),textvariable=self.phase,style="DR.TLabel").pack(anchor="w")
        self.samplebar=ttk.Progressbar(line(),maximum=100,style="DR.Horizontal.TProgressbar")
        self.samplebar.pack(fill="x")
        r = line()
        btn(r,'Join / resume','接单或继续',self.join)
        btn(r,'Pause after frame','本帧后暂停',self.pause)
        btn(r,'Disconnect','断开',self.disconnect)
        btn(r,'Forget host','忘记主机',self.forget)
        btn(r,'Exit','退出',self.exit)
        self.protocol('WM_DELETE_WINDOW',self.exit)
        background(self,lambda:diagnostics.hardware(checks.display_drivers()),self.gpu)
        self.after(200,self.tick)
        if '--self-test' not in sys.argv:
            self.after(350,self.startup_discovery)

    def startup_discovery(self):
        # Restore only a previously approved device identity. Never auto-join rendering.
        if self.saved.get('id') and self.saved.get('secret') and self.address.get() in ('',self.saved.get('url','')):
            self.run(lambda:lan.reconnect(self.saved,addresses(),self.address.get()),self.connected)
        elif not self.address.get():
            self.find()

    def gpu(self,result,error):
        self.hardware = result or {}
        if self.worker:
            self.worker.hardware = self.hardware
        self.device.set('   ·   '.join(str(v) for v in self.hardware.values()) or str(error))

    def active(self):
        return self.thread and self.thread.is_alive()

    def folder(self):
        if self.active() or self.busy:
            return
        path = filedialog.askdirectory(parent=self)
        if path:
            try:
                self.path.set(str(storage.provision(path).root))
            except Exception as exc:
                self.status.set(str(exc))

    def run(self,fn,callback):
        if self.busy or self.active() or self.client:
            return
        self.busy = True
        def done(value,error):
            self.busy = False
            if error:
                self.status.set(lan.diagnose(error))
            else:
                callback(value)
        background(self,fn,done)

    def find(self):
        def pick(result):
            peers,warnings = result
            if not peers:
                self.status.set(tr('Check Ethernet, firewall and IPv4 subnet. Enter the host URL manually.','检查网线、防火墙和 IPv4 网段，可手填主机地址。'))
            else:
                idx = 1
                if len(peers)>1:
                    idx = simpledialog.askinteger('DualRender',tr('Choose a host by number:','请选择主机编号：')+'\n'+'\n'.join(
                        f"{i}. {p['name']} · {p['url']}" for i,p in enumerate(peers,1)),
                        minvalue=1,maxvalue=len(peers),parent=self)
                if idx:
                    self.address.set(peers[idx-1]['url'])
                    self.status.set(tr('Host found. Confirm pairing.','已找到主机，请确认配对。'))
        self.run(lambda:lan.discover(addresses()),pick)

    def forget(self):
        if self.active() or self.busy:
            return self.status.set(tr('Pause and finish the current frame first.', '请先暂停并完成当前帧。'))
        if messagebox.askyesno('DualRender',tr('Remove the saved pairing on this PC?', '清除此电脑保存的配对记录？'),parent=self):
            self.saved = {'root':self.path.get()}
            core.atomic_json(self.settings,self.saved)
            self.client = None
            self.status.set(tr('Pair again to reconnect.', '请重新申请配对。'))

    def pair(self):
        if self.active() or self.busy or self.client:
            return
        url = self.address.get().strip().rstrip('/')
        if not url.startswith('http://'):
            url = 'http://'+url
        if ':' not in url[7:]:
            url += ':8765'
        if not lan.local_address(url[7:].split(':')[0]):
            return self.status.set(tr('Use a local IPv4 address','请使用局域网 IPv4 地址'))
        self.status.set(tr('Connecting…','连接中…'))
        def confirm(info):
            if info['id']==self.saved.get('id'):
                def reconnect():
                    try:
                        return lan.connect_saved(self.saved,url)
                    except (RuntimeError, ValueError):
                        return None
                self.run(reconnect,lambda result:self.connected(result) if result else request(info))
                return
            request(info)
        def request(info):
            key = 'dr2-'+secrets.token_hex(32)
            code = lan.pair_code(info['id'],lan.fingerprint(key))
            if not messagebox.askyesno('DualRender',info['name']+'\n'+url+'\n'+tr('Request pairing?','向此主机申请配对？'),parent=self):
                return
            self.status.set(tr('Check this code on the host   ','请在主机核对   ')+code)
            self.run(lambda:lan.pair_device(info,key),self.connected)
        self.run(lambda:lan.identify(url),confirm)

    def connected(self,result):
        info,self.client,status = result
        self.saved = dict(id=info['id'],secret=lan.protect(self.client.key),url=info['url'],root=self.path.get())
        core.atomic_json(self.settings,self.saved)
        self.address.set(info['url'])
        if lan.version_mismatch(info.get('version')):
            self.client = None
            msg = tr(f'The host is v{info.get("version")}, this Worker is v{VERSION}. On the host click Deploy worker and download Worker again.',
                     f'主机是 {info.get("version")}，这台副机是 {VERSION}。请在主机再点“部署副机”，重新下载 Worker。')
            self.status.set(msg)
            messagebox.showinfo('DualRender', msg, parent=self)
            return
        self.status.set(tr('Paired · click Join to accept frame jobs.','已配对，点击接单后才会领取逐帧任务。')+'  '+info['url'])

    def join(self):
        if not self.client:
            return self.status.set(tr('Pair with a host first.', '请先与主机配对。'))
        if self.active() or self.busy or self.leaving:
            return
        try:
            cache = storage.provision(self.path.get()).cache
            self.saved['root'] = self.path.get()
            core.atomic_json(self.settings,self.saved)
            w = self.worker = core.Worker(self.client,cache,None,report=self.events.put)
            w.frames_only = w.pipeline = True
            w.hardware = self.hardware
            def reconnect():
                info,client,_=lan.reconnect(self.saved,addresses())
                if lan.version_mismatch(info.get('version')):
                    w.stop.set()
                    raise RuntimeError(tr('Update Worker before reconnecting.','请更新副机再重连。'))
                return client
            w.reconnect=reconnect
            self.thread = threading.Thread(target=w.loop,daemon=True)
            self.thread.start()
            self.status.set(tr('Ready for frame jobs','已接单，等待主机派帧'))
        except Exception as exc:
            self.status.set(str(exc))

    def pause(self):
        if self.active():
            self.worker.halt()
            self.status.set(tr('Finishing current frame…','正在完成当前帧…'))

    def disconnect(self):
        if self.busy:
            return
        self.leaving = True
        self.pause()

    def exit(self):
        if self.quitting:return
        from . import session_ui
        choice='stop'
        if self.active() and (self.worker.task or self.worker.proc):
            choice=session_ui.exit_choice(self)
            if not choice:return
        self.quitting=True
        if self.active():session_ui.closing(self,self.worker,choice=='stop')

    def destroy(self):
        if self.worker:
            self.worker.interrupt()
        super().destroy()

    def tick(self):
        while not self.events.empty():
            event = str(self.events.get())
            if not (event in ('Worker stopped','工作机已停止','工作机停止') and self.worker and not self.active()):
                self.status.set(event[:240])
        if self.active():
            w = self.worker
            fid = str(w.current_frame) if w.current_frame is not None else '—'
            self.frame.set(tr('Frame  ','当前帧  ')+fid+'    ·    '+w.detail)
            p=w.render_progress.read(w.client)
            self.speed.set(p.get('transfer') or '↓ —     ↑ —')
            n,t=p.get('sample'),p.get('total')
            measured=type(n) is int and type(t) is int and t>0
            self.samplebar['value']=100*n/t if measured else 0
            self.phase.set(phase(p.get('phase'))+'  '+duration(p.get('elapsed'))+(f'  {n}/{t} '+tr('samples','采样') if measured else ''))
        else:
            self.samplebar['value']=0
            self.phase.set('—')
            if self.quitting:
                return self.destroy()
            if self.worker:
                self.frame.set(tr('Paused · resources released','已暂停，资源已释放'))
                self.worker = None
            if self.leaving:
                self.leaving = False
                self.client = None
                self.status.set(tr('Disconnected','已断开'))
        self.after(300,self.tick)

def main():
    if getattr(sys,'frozen',False):
        import ctypes
        ctypes.windll.kernel32.SetDllDirectoryW(None)
    root = Desktop()
    if '--self-test' in sys.argv:
        root.withdraw()
        root.update()
        root.destroy()
    else:
        root.mainloop()

