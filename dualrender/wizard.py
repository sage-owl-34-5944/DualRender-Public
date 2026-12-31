"""Shared project commands for the docked desktop inspector."""
from pathlib import Path
from tkinter import filedialog,messagebox
from . import scene,core,storage
from .delivery import tr,sha
from .tasks import background

def attach(app):
    def show(path=''):
        if app._role=='worker':return
        if not app._role:app.choose_role(0)
        app._studio.show()
        if path:app._studio.load(path)
    app.open_wizard=show
    scene.drop_files(app,show)

class Project:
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
        self.path.set(path)
        exe = self.app.blender.get()
        self.summary.set(tr('Inspecting scene…','正在读取工程…'))
        def ready(sc):
            self.sc = sc
            self.loaded = (path,exe)
            if hasattr(self,"on_scene"):self.on_scene(sc)
            self.app.model.set(path)
            self.start.set(sc['start'])
            self.end.set(sc['end'])
            self.percent.set(sc['percent'])
            self.cameras.configure(values=sc['cameras'])
            self.camera.set(sc['camera'] or next(iter(sc['cameras']),''))
            self.summary.set(f"{sc['engine']}   ·   {sc['width']} × {sc['height']}   ·   {sc['fps']:.2f} fps   ·   {sc['camera'] or '—'}   ·   "+
                             tr('Camera cuts','镜头标记')+f" {len(sc['cuts'])}   ·   PNG   ·   "+tr('Unpacked','未打包')+f" {len(sc['external'])}")
            self.note.set(tr('Project ready. Click Start render to test one frame.','工程已读取。点“开始渲染”先试一帧。'))
            try:
                scene.validate(sc,self.single.get(),self.camera.get())
            except ValueError as exc:
                self.note.set(str(exc)[:280])
        self.work(lambda:scene.inspect(exe,path),ready)

    def help(self):
        messagebox.showinfo('Ethernet',tr(
            'Connect both Ethernet ports and click Deploy worker. Automatic addressing normally works without changes. If no address appears, check IPv4 automatic addressing and allow the host port on this trusted link. On a router, turn off guest isolation. If needed, record the current IPv4 values in Windows before choosing two unused addresses in the same subnet. Restore those values after use. Devices offers adapter setup and restore.',
            '插好网线，点击一键部署副机。通常自动寻址即可，不用修改 IP。若一直没有可用地址，检查两端以太网 IPv4 自动获取以及主机端口的防火墙放行。同路由器请检查访客隔离。若需手动指定，先记下两端原设置，再为该网卡设置同网段两个空闲地址，用完恢复。设备菜单可配置与还原主机网卡。'),parent=self)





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
            if kind=='final' and self.verified!=sig and not (getattr(self,'approving',False) and self.trial_ready()):
                raise ValueError(tr('Settings changed. Verify a new frame.','设置已变更，请重新试帧。'))
            if kind!='enqueue' and not self.local.get() and a.worker_active():
                raise ValueError(tr('Stop the local worker in Devices first.','请先在设备菜单停止主机接单。'))
            current=a.c.status()
            if current.get('queue_running'):
                raise ValueError(tr('Pause the queue first.', '请先暂停队列。'))
            if kind!='enqueue' and not self.local.get() and not any(w['online'] and w.get('node')!=a.worker_node.get() and w.get('node') not in current.get('viewers',[]) for w in current['workers']):
                raise ValueError(tr('Pair a worker and click Join, or enable host rendering.','请先配对副机并接单，或勾选主机接单。'))
            if kind=='final' and not messagebox.askyesno('DualRender',tr('Is the test frame correct? Start the full render?','试帧画面正确，开始正式渲染？')+f'\n{len(ids)} × {pct}%\n'+sig[-1],parent=self):
                return
            if kind=='final':
                if self.signature()!=sig:return
                self.verified=sig;self.trial=None
            options = dict(resolution_percent=min(25,pct) if kind=='preview' else pct,device=a.device.get() or 'GPU')
            if hasattr(self,"extra_options"):
                options.update(self.extra_options(kind))
            if self.single.get():
                options.update(camera=self.camera.get())
            if kind=='preview' and sc['engine']=='CYCLES':
                options.update(samples=min(4,sc['samples']))
            args = dict(driver='frames',blender=sig[1],model=sig[0],span=span,options=options,
                        chunk=int(a.chunk.get()),output_root=sig[-1],expected_sources={'model.blend':sc['digest']})
            if kind=="enqueue":
                args.update(enqueue=True,project=Path(sig[0]).stem)
            target=getattr(self,'target_worker',None) if kind=='trial' else None
            self.target_worker=None
            def prepare():
                if sha(sig[1])!=sc['engine_sha']:
                    raise ValueError('Blender changed')
                runtime = a.c.runtime_info() or {}
                if kind!='enqueue' and not sig[-2] and (runtime.get('engine_sha')!=sc['engine_sha'] or not runtime.get('components')):
                    raise ValueError(tr('Prepare Blender first.','请先点“准备 Blender”。'))
                a.c.inspected=sc
                try:return a.c.prepare(**args)
                finally:a.c.inspected=None
            def dispatch(st):
                if kind=="enqueue":
                    self.note.set(tr("Added to queue","已加入队列"))
                    return
                if sig!=self.signature():
                    return self.note.set(tr('Settings changed. Snapshot paused.','设置已变化，快照已暂停。'))
                self.pending = (st['job'],kind,sig)
                a.last_job = st['job']
                if sig[-2] and not a.worker_active():
                    a.local_worker()
                if sig[-2] and not a.worker_active():
                    self.note.set(tr('Local worker failed to start. Snapshot paused.','本机工作机启动失败，快照已暂停。'))
                    return
                if getattr(self,'network_requested',False):
                    a.c.only_node=target
                a.save_settings()
                a.c.mode('running')
                self.note.set(tr('Waiting for verified PNGs…','正在等待回传并核验 PNG…'))
            self.note.set(tr('Checking project and preparing the snapshot…','正在校验工程并准备渲染快照…'))
            self.work(prepare,dispatch)
        except Exception as exc:
            messagebox.showerror('DualRender',str(exc),parent=self)

