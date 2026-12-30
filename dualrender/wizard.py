"""Guided host path. All renders use the regular coordinator and verified results."""
import os
from pathlib import Path
import time
import tkinter as tk
from tkinter import ttk, filedialog, messagebox
from PIL import Image, ImageTk
from . import VERSION, scene, core, updates, storage, deploy
from .delivery import tr, sha
from . import studio_theme as theme
from .tasks import background

def attach(app):
    theme.configure(app)
    def show(path=''):
        if app._role=='worker':
            return
        if not app._role:
            app.choose_role(0)
        win = getattr(app,'_wizard',None)
        if not win or not win.winfo_exists():
            win = app._wizard = Wizard(app, path)
            return
        win.lift()
        if path:
            win.load(path)
    app.open_wizard = show
    ttk.Button(app.entry_page,text=tr('Check updates','检查更新'),command=lambda:updates.check(app,True)).place(relx=.98,y=14,anchor='ne')
    ttk.Button(app.quick_tail,text=tr('Project wizard · Deploy worker','项目向导 · 部署副机'),
               style='Accent.TButton',command=show).pack(side='right')
    scene.drop_files(app,show)

class Wizard(tk.Toplevel):
    def __init__(self,app,path=""):
        super().__init__(app)
        self.app = a = app
        self.title(tr('Project wizard','项目向导')+'   /   '+VERSION)
        self.resizable(True,False)
        self.sc = self.verified = self.pending = None
        self.loading = False
        self.path = tk.StringVar(value=path or a.model.get())
        self.start,self.end,self.camera,self.percent = [tk.StringVar() for _ in range(4)]
        self.single = tk.BooleanVar()
        self.local = tk.BooleanVar(value=False)
        self.summary = tk.StringVar(value=tr('Drop a .blend file here or browse.','拖入 .blend 文件，或点击浏览。'))
        self.note = tk.StringVar(value=tr('Plug in Ethernet and click Deploy worker.','插好网线，点击一键部署副机。'))
        self.nodes = tk.StringVar()
        self.url = tk.StringVar()
        self.backup = tk.StringVar()
        self.join_code = tk.StringVar()
        self.deploy_note = tk.StringVar()
        self.deployment = deploy.Deployment(self)
        self.trace = tk.StringVar()
        head = tk.Frame(self,bg=theme.BG,padx=20,pady=13)
        head.pack(fill='x')
        tk.Label(head,text=tr('Render a Blender project','渲染 Blender 项目'),font=('Segoe UI',15,'bold'),
                 bg=theme.BG,fg=theme.TEXT).pack(side='left')
        ttk.Button(head,text=tr('Professional mode','专业模式'),command=self.pro,style='DR.TButton').pack(side='right')
        pane = ttk.Frame(self,padding=(20,10),style="DR.TFrame")
        pane.pack(fill='both',expand=True)
        def row():
            r = ttk.Frame(pane,style="DR.TFrame")
            r.pack(fill='x',pady=4)
            return r
        def label(r,text):
            ttk.Label(r,text=text,style="DR.TLabel").pack(side='left',padx=(0,6))
        def entry(r,var,w=9):
            ttk.Entry(r,style="DR.TEntry",textvariable=var,width=w).pack(side='left',padx=(0,8))
        def button(r,en,zh,fn,main=False):
            b = ttk.Button(r,text=tr(en,zh),command=fn,style='DRAccent.TButton' if main else 'DR.TButton')
            b.pack(side='left',padx=3)
            return b
        def line(var):
            ttk.Label(row(),style="DR.TLabel",textvariable=var,wraplength=790,justify='left').pack(anchor='w')
        r = row()
        label(r,tr('01   Project','01   工程'))
        entry(r,self.path,54)
        button(r,'Browse','浏览',self.browse)
        button(r,'Read settings','读取设置',lambda:self.load(self.path.get()))
        r = row()
        label(r,'Blender')
        entry(r,a.blender,54)
        button(r,'Locate','定位',self.locate)
        ttk.Combobox(r,style="DR.TCombobox",textvariable=a.device,values=['GPU','CPU'],width=6,state='readonly').pack(side='left',padx=6)
        line(self.summary)
        r = row()
        for val,en,zh in [(False,'Timeline','沿用时间轴'),(True,'Still','单图')]:
            ttk.Radiobutton(r,style="DR.TRadiobutton",text=tr(en,zh),variable=self.single,value=val,command=self.toggle).pack(side='left',padx=4)
        label(r,tr('Frame','帧号'))
        entry(r,self.start)
        label(r,'—')
        self.last = ttk.Entry(r,style="DR.TEntry",textvariable=self.end,width=9)
        self.last.pack(side='left')
        label(r,tr('   Scale %','   比例 %'))
        entry(r,self.percent,6)
        self.cameras = ttk.Combobox(r,style="DR.TCombobox",textvariable=self.camera,width=18,state='disabled')
        self.cameras.pack(side='left')
        r = row()
        label(r,tr('Output','输出位置'))
        entry(r,a.output_root,58)
        button(r,'Folder','更改目录',self.output)
        ttk.Separator(pane,style="DR.TSeparator").pack(fill='x',pady=7)
        r = row()
        label(r,tr('02   Network','02   网卡'))
        self.ips = ttk.Combobox(r,style="DR.TCombobox",textvariable=a.host_ip,width=29,values=a.ip_box.cget('values'),state='readonly')
        self.ips.pack(side='left')
        button(r,'Refresh','刷新',a._refresh_ips_async)
        button(r,'Start host','启动主机',a.host_start)
        button(r,'Cable help','直连帮助',self.help)
        r = row()
        button(r,'Deploy worker','一键部署副机',self.offer,True)
        ttk.Entry(r,style="DR.TEntry",textvariable=self.url,width=38,state='readonly').pack(side='left',padx=5)
        button(r,'Copy','复制',lambda:self.deployment.copy(self.url))
        button(r,'Revoke','撤销',self.revoke)
        r = row()
        label(r,tr('Backup address','备用地址'))
        ttk.Entry(r,style="DR.TEntry",textvariable=self.backup,width=31,state='readonly').pack(side='left')
        button(r,'Copy','复制',lambda:self.deployment.copy(self.backup))
        label(r,tr('Join code','加入码'))
        ttk.Entry(r,style="DR.TEntry",textvariable=self.join_code,width=19,state='readonly').pack(side='left')
        r = row()
        button(r,'Prepare Blender','准备 Blender',self.pack_engine)
        line(self.deploy_note)
        line(self.nodes)
        ttk.Separator(pane,style="DR.TSeparator").pack(fill='x',pady=7)
        r = row()
        label(r,tr('03   Verify','03   验收'))
        button(r,'Preview frames','首中尾预览',lambda:self.create('preview'))
        button(r,'Test one frame','试一帧',lambda:self.create('trial'))
        self.go = button(r,'Start render','正式开始',lambda:self.create('final'),True)
        self.go.state(['disabled'])
        button(r,'Pause / resume','暂停或继续',self.pause_resume)
        button(r,'Results','查看成品',a.open_results)
        ttk.Checkbutton(row(),style="DR.TCheckbutton",variable=self.local,text=tr('Also render on this host (leave off to verify a worker)','主机也接单（验收副机回传时请保持关闭）')).pack(anchor='w')
        line(self.note)
        line(self.trace)
        self.protocol('WM_DELETE_WINDOW',self.close)
        scene.drop_files(self,self.load)
        self.tick()
        if self.path.get() and Path(self.path.get()).is_file():
            self.load(self.path.get())

    def pause_resume(self):
        if self.app.c and not self.loading and not self.app.busy:
            st = self.app.c.status()
            if st['mode'] in ('running','paused'):
                self.app.host_mode('paused' if st['mode']=='running' else 'running')

    def close(self):
        if not self.loading:
            self.deployment.cancel()
            self.destroy()

    def pro(self):
        if not self.loading:
            self.deployment.cancel()
            if hasattr(self.app,"show_legacy"): self.app.show_legacy()
            else: self.app.display_mode(True)
            self.destroy()

    def toggle(self):
        self.cameras.configure(state='readonly' if self.single.get() else 'disabled')
        self.last.configure(state='disabled' if self.single.get() else 'normal')

    def browse(self):
        path = filedialog.askopenfilename(parent=self,filetypes=[('Blender','*.blend')])
        if path:
            self.load(path)

    def locate(self):
        path = filedialog.askopenfilename(parent=self,filetypes=[('Blender','blender.exe')])
        if path:
            self.app.blender.set(path)
            self.load(self.path.get())

    def output(self):
        dest = filedialog.askdirectory(parent=self)
        if dest:
            try:
                self.app.output_root.set(str(storage.writable_path(dest)))
            except Exception as exc:
                self.note.set(str(exc))

    def work(self,action,callback):
        if self.loading or self.app.busy:
            return
        self.loading = self.app.busy = True
        def done(result,error):
            self.loading = self.app.busy = False
            if error:
                self.note.set(str(error)[:300])
                messagebox.showerror('DualRender',str(error),parent=self)
            else:
                callback(result)
        background(self.app,action,done)

    def load(self,path):
        if self.loading or self.app.busy or not path:
            return
        self.verified = self.sc = None
        self.go.state(['disabled'])
        self.path.set(path)
        exe = self.app.blender.get()
        self.summary.set(tr('Inspecting scene…','正在读取工程…'))
        def ready(sc):
            self.sc = sc
            self.loaded = (path,exe)
            self.app.model.set(path)
            self.start.set(sc['start'])
            self.end.set(sc['end'])
            self.percent.set(sc['percent'])
            self.cameras.configure(values=sc['cameras'])
            self.camera.set(sc['camera'] or next(iter(sc['cameras']),''))
            self.summary.set(f"{sc['engine']}   ·   {sc['width']} × {sc['height']}   ·   {sc['fps']:.2f} fps   ·   {sc['camera'] or '—'}   ·   "+
                             tr('Camera cuts','镜头标记')+f" {len(sc['cuts'])}   ·   PNG   ·   "+tr('Unpacked','未打包')+f" {len(sc['external'])}")
            self.note.set(tr('Timeline keeps camera cuts. Bake add-on effects and scripted drivers before sharing.','动画沿用相机关键帧和镜头标记。请预先烘焙插件效果及脚本驱动。'))
            try:
                scene.validate(sc,self.single.get(),self.camera.get())
            except ValueError as exc:
                self.note.set(str(exc)[:280])
        self.work(lambda:scene.inspect(exe,path),ready)

    def help(self):
        messagebox.showinfo('Ethernet',tr(
            'Connect both Ethernet ports and click Deploy worker. Automatic addressing normally works without changes. If no address appears, check IPv4 automatic addressing and allow the host port on this trusted link. On a router, turn off guest isolation. If needed, record the current IPv4 values in Windows before choosing two unused addresses in the same subnet. Restore those values after use. Professional mode offers adapter setup and restore.',
            '插好网线，点击一键部署副机。通常自动寻址即可，不用修改 IP。若一直没有可用地址，检查两端以太网 IPv4 自动获取以及主机端口的防火墙放行。同路由器请检查访客隔离。若需手动指定，先记下两端原设置，再为该网卡设置同网段两个空闲地址，用完恢复。专业模式可配置与还原主机网卡。'),parent=self)

    def offer(self):
        self.deployment.start()

    def revoke(self):
        self.deployment.cancel()

    def pack_engine(self):
        a = self.app
        if not a.c or self.loading or a.busy or a.c.status()['mode']=='running' or a.c.status()['leased']:
            return self.note.set(tr('Start the host and wait for it to be idle.','请先启动主机并等待空闲。'))
        exe = a.blender.get()
        if not messagebox.askyesno('Blender',tr('Package stock Blender only? Confirm this installation has no custom changes to built-in files.','仅分发原厂 Blender。请确认该安装目录的内置文件未经个人定制。')+'\n'+exe,parent=self):
            return
        self.note.set(tr('Packaging and testing Blender…','正在打包并验证 Blender…'))
        self.work(lambda:a.c.runtime_pack(exe),lambda _:self.note.set(tr('Blender ready. Workers fetch missing components at first claim.','Blender 已就绪，副机首次接单时自动获取缺少的组件。')))

    def signature(self):
        return tuple(v.get() for v in (self.path,self.app.blender,self.start,self.end,self.percent,self.single,self.camera,self.app.device,self.local,self.app.output_root))

    def create(self,kind):
        a,sc = self.app,self.sc
        if not a.c or self.loading or a.busy:
            return self.note.set(tr('Start the host and wait until ready.','请先启动主机并等待就绪。'))
        try:
            sig = self.signature()
            if not sc or self.loaded!=sig[:2]:
                raise ValueError(tr('Read project settings first','请先读取项目设置'))
            scene.validate(sc,self.single.get(),self.camera.get())
            ids,span = scene.frames(sc,self.start.get(),self.end.get(),self.single.get(),kind=='preview')
            pct = int(self.percent.get())
            if not 1<=pct<=100:
                raise ValueError('1–100%')
            if kind=='trial':
                span = str(ids[0]-sc['start']+1)
            if kind=='final' and self.verified!=sig:
                raise ValueError(tr('Settings changed. Verify a new frame.','设置已变更，请重新试帧。'))
            if not self.local.get() and a.worker_active():
                raise ValueError(tr('Stop the local worker in professional mode first.','请先在专业模式停止本机接单。'))
            if a.c.status().get('queue_running'):
                raise ValueError(tr('Pause the queue first.', '请先暂停队列。'))
            if not self.local.get() and not any(w['online'] for w in a.c.status()['workers']):
                raise ValueError(tr('Pair a worker and click Join, or enable host rendering.','请先配对副机并接单，或勾选主机接单。'))
            if kind=='final' and not messagebox.askyesno('DualRender',tr('Start full render?','开始正式渲染？')+f'\n{len(ids)} × {pct}%\n'+sig[-1],parent=self):
                return
            options = dict(resolution_percent=min(25,pct) if kind=='preview' else pct,device=a.device.get() or 'GPU')
            if self.single.get():
                options.update(camera=self.camera.get())
            if kind=='preview' and sc['engine']=='CYCLES':
                options.update(samples=min(4,sc['samples']))
            args = dict(driver='frames',blender=sig[1],model=sig[0],span=span,options=options,
                        chunk=int(a.chunk.get()),output_root=sig[-1],expected_sources={'model.blend':sc['digest']})
            def prepare():
                if sha(sig[1])!=sc['engine_sha']:
                    raise ValueError('Blender changed')
                runtime = a.c.runtime_info() or {}
                if not sig[-2] and (runtime.get('engine_sha')!=sc['engine_sha'] or not runtime.get('components')):
                    raise ValueError(tr('Prepare Blender first.','请先点“准备 Blender”。'))
                return a.c.prepare(**args)
            def dispatch(st):
                if sig!=self.signature():
                    return self.note.set(tr('Settings changed. Snapshot paused.','设置已变化，快照已暂停。'))
                self.pending = (st['job'],kind,sig)
                a.last_job = st['job']
                if sig[-2] and not a.worker_active():
                    a.local_worker()
                a.c.mode('running')
                self.note.set(tr('Waiting for verified PNGs…','正在等待回传并核验 PNG…'))
            self.work(prepare,dispatch)
        except Exception as exc:
            messagebox.showerror('DualRender',str(exc),parent=self)

    def review(self,kind,sig):
        c = self.app.c
        win = tk.Toplevel(self)
        win.title(tr('Received on host','主机已收到'))
        win.photos = []
        for i,f in enumerate(c.state['frames']):
            path = c.images(f['id'])
            if not core.verify_image(path,f['digest'],c.state['size']):
                win.destroy()
                return self.note.set(tr('Image verification failed','图像校验失败'))
            with Image.open(path) as im:
                im.thumbnail((325,300) if kind=='preview' else (780,460))
                win.photos.append(ImageTk.PhotoImage(im.copy()))
            ttk.Label(win,image=win.photos[-1],compound='top',text=f"#{f['id']}  ·  {f['owner']}").grid(row=0,column=i,padx=8,pady=12)
        if kind=='trial':
            def accept():
                self.verified = sig
                self.go.state(['!disabled'])
                self.note.set(tr('Trial approved. Start when ready.','试帧已确认，可正式开始。'))
                win.destroy()
            ttk.Button(win,text=tr('Image is correct','确认画面正确'),command=accept,style='Accent.TButton').grid(row=1,column=0,pady=10)

    def tick(self):
        a = self.app
        self.ips.configure(values=a.ip_box.cget('values'),state='disabled' if a.server else 'readonly')
        if not a.c:
            self.nodes.set(a.adapter_note.get()[:140])
        self.go.state(['!disabled' if self.verified==self.signature() else 'disabled'])
        if a.c and not self.loading:
            st = a.c.status()
            active = [w['name']+' · '+w.get('hardware',{}).get('gpu','—') for w in st['workers'] if w['online']]
            self.nodes.set(a._host_url+'   /   '+('   |   '.join(active) or tr('Waiting for workers','等待副机接单')))
            state = {'none':tr('Idle','空闲'),'running':tr('Rendering','渲染中'),'paused':tr('Paused','暂停'),'complete':tr('Complete','已完成')}.get(st['mode'],st['mode'])
            self.trace.set(f"{state}   {st['done']}/{st['total']}   ·   "+a.gpu_note.get()[:100])
            if self.pending and st['job']==self.pending[0] and st['mode']=='complete':
                _,kind,sig = self.pending
                self.pending = None
                self.note.set(st['results'])
                if kind!='final':
                    self.review(kind,sig)
            if st['failed']:
                self.note.set(tr('Failed frames. Open Professional mode for diagnostics and retry.', '存在失败帧，请在专业模式查看详情并重试。'))
        self.deployment.tick()
        self.after(750,self.tick)
