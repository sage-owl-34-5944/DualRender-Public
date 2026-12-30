from pathlib import Path
def change(name,*pairs):
 p=Path(name);s=p.read_text('utf8')
 for a,b in pairs:
  assert s.count(a)==1,(name,a,s.count(a))
  s=s.replace(a,b)
 p.write_text(s,'utf8')
change('dualrender/__init__.py',('VERSION = "1.3.8"','VERSION = "1.4.0"'))
for name in ['双机渲染台.spec','dualrender-cli.spec']:
 change(name,('datas=[','datas=[(str(ROOT / "dualrender" / "bridge.py"),"dualrender"),'))
change('dualrender/gui.py',('self._sv = {}\n        self.workspace_root','self._sv = {}\n        self.resident = sv("resident", "1")\n        self.workspace_root'),
('        self.span_hint = ttk.Label','''        ttk.Checkbutton(line,text="常驻 Blender",variable=self.resident,onvalue="1",offvalue="0",command=self.resident_changed).pack(side="left",padx=4)
        self.span_hint = ttk.Label'''),
('        ttk.Label(line, text="图片逐张回传。未选 Blender 时会临时下载主机打包的内核。"','''        ttk.Checkbutton(line,text="常驻 Blender",variable=self.resident,onvalue="1",offvalue="0",command=self.resident_changed).pack(side="left",padx=4)
        ttk.Label(line, text="内核留空可自动下载。"'''),
('    def stop_worker(self):','''    def resident_changed(self):
        if self.worker:
            self.worker.resident_enabled = self.resident.get()=="1"
        self.save_settings()
        self.report("本机常驻 Blender 已"+("启用" if self.resident.get()=="1" else "关闭")+"，下批生效。暂停或停止参与时释放资源。")

    def stop_worker(self):'''),
('        self.worker.hardware = self._gpu','''        self.worker.resident_enabled = self.resident.get()=="1"
        self.worker.hardware = self._gpu'''))
change('dualrender/core.py',
('from . import VERSION, outputs','from . import VERSION, outputs, resident'),
('self._batch_loop = False','''self._batch_loop = False
        self.resident_enabled = True
        self.session = None
        self._legacy_jobs = set()
        self._idle_since = 0.0'''),
('wait_for_upload=True, options=spec','wait_for_upload=not use_session, options=spec'),
('        jobfile = out / "queue.json"', '''        key=resident.scene_key(task) if self._batch_loop and self.resident_enabled else None
        use_session = bool(key and job not in self._legacy_jobs)
        if self.session and (not use_session or self.session.key != key or self.session.proc.poll() is not None):
            self._end_session()
        jobfile = out / "queue.json"'''),
('        done = set(); rc = -1; upload_failed=False','''        if use_session:
            try:
                if not self.session:
                    if sha(base/script_name) != (task["assets"]["film.py"]["sha"] if driver=="shot" else hashlib.sha256(GENERIC_DRIVER.encode()).hexdigest()):
                        if driver=="shot" or (base/script_name).read_text("utf8")!=GENERIC_DRIVER:
                            raise ValueError("镜头驱动校验失败")
                    cmd[-3:]=[str(Path(__file__).with_name("bridge.py").resolve()),"--",driver]
                    self.session=resident.Session(key,cmd,base,self.report)
                    self.proc=self.session.proc
                self._idle_since=0.0
                expected={("%02d/%05d.png"%(r[1],r[2]) if driver=="shot" else "%06d.png"%r[0]):r[0]
                          for r in task["frames"]}
                result=self.session.run(self,task,out,expected)
                if result=="done" and not self._discard:
                    memory=resident.memory()
                    if memory:
                        s=self.session
                        s.memory=(s.memory+[memory])[-3:]
                        if resident.pressure(s.memory):
                            self.report("显存持续升高，已回传本批，下一批重新加载场景")
                            self._end_session()
                return result
            except Exception as exc:
                self.report("常驻内核异常，保留已确认帧并交回剩余帧："+str(exc))
                if self.session is None or not self.session.frames:
                    self._legacy_jobs.add(job)
                    self.report("此任务在本机回退普通逐批模式")
                self._end_session()
                return "paused" if self.stopfile.exists() else "error"
        done = set(); rc = -1; upload_failed=False'''),
('    def _clear_workspace(self):\n        self.workspace.close()', '''    def _end_session(self):
        session,self.session=self.session,None
        if session:
            session.close()
            self.proc=None

    def _clear_workspace(self):
        self._end_session()
        self.workspace.close()'''),
('                if t["mode"] not in ("waiting","busy"):\n                    self._clear_workspace()', '''                if t["mode"] not in ("waiting","busy") or (self.session and self.session.key[0]!=t.get("job")):
                    self._clear_workspace()
                elif self.session:
                    self._idle_since = self._idle_since or time.monotonic()
                    if time.monotonic()-self._idle_since>=90 or not self.resident_enabled:
                        self._end_session()'''),
('self.task = None; self.stopfile = None; self.detail = "等待任务"', '''self.task = None; self.stopfile = None
                self.detail = "常驻待命" if self.session else "等待任务"'''),
('sum(durs[-8:]) / len(durs[-8:])','resident.steady(durs)'),
('times = {n: sum(values)/len(values) for n, values in recent.items() if values}', 'times = {n: resident.steady(values) for n, values in recent.items() if values}'),
('            eta = None\n            if running and rate','''            # Once each active worker has warmed up, reject one-off startup outliers.
            if running and leased and rate>0:
                live=[self._node_durs.get(n,[]) for n,w in self.workers.items()
                      if now-w["seen"]<25 and n not in self.viewers
                      and any(f["owner"]==n and f["status"]=="leased" for f in frames)]
                if live and all(len(d)>=5 and resident.steady(d)>0 for d in live):
                    target=sum(1/resident.steady(d) for d in live)
                    rate=0.7*target+0.3*rate
            eta = None
            if running and rate'''))
