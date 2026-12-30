"""Host job list, paired link check, and hardware diagnostics."""
import json
import os
import time
import threading
import tkinter as tk
from tkinter import ttk, messagebox, filedialog
from pathlib import Path
from .storage import writable_path
from . import diagnostics


def duration(value):
    if value is None:
        return "—"
    if value < 60:
        return f"{value:.1f} 秒"
    if value < 3600:
        return f"{value/60:.1f} 分"
    return f"{value/3600:.1f} 小时"


class DeskUI:
    def init_desk(self):
        self._last_status = {}
        self._last_test = None
        self._gpu = {}
        self._hardware_pending = False
        self._read_after = time.monotonic() + 12
        self._jobs_window = None
        self._diagnostic_window = None

    def refresh_hardware(self):
        if self._hardware_pending:
            return
        self._hardware_pending = True
        self._read_after = time.monotonic() + 10
        driver = self.gpu_note.get()
        def probe():
            try:
                self.events.put(("hardware", diagnostics.hardware(driver)))
            except Exception:
                self.events.put(("hardware", {}))
        threading.Thread(target=probe,daemon=True).start()

    def desk_event(self, kind, value):
        if kind == "hardware":
            self._hardware_pending = False
            self._gpu = value
            if self.worker:
                self.worker.hardware = value
            if self.c:
                self.c.hardware = value
        elif kind == "transfer":
            self._last_test = value
            msg = self.test_text()
            self.report(msg)
            self.network_note.set(msg)
            if value.get("failed"):
                messagebox.showerror("双机联调失败",msg+"\n检查网络和缓存盘后再试。")
            else:
                messagebox.showinfo("双机联调通过",msg+"\n联调只使用临时文件，不领取任务。")
        elif kind == "project_health":
            self.health_result(value)
        elif kind == "frame_audit":
            self.audit_result(value)
        elif kind == "history":
            if self._jobs_window and self._jobs_window.winfo_exists():
                selected = self.jobs_table.selection()
                self.jobs_table.delete(*self.jobs_table.get_children())
                for job,kind,title,spec,n,total,created in value:
                    stamp = time.strftime("%m-%d %H:%M",time.localtime(created)) if created else "—"
                    self.jobs_table.insert("", "end", iid=job, values=(kind,title or job[:8],spec,
                        f"{n} / {total}",stamp,job[:8]))
                if selected and self.jobs_table.exists(selected[0]):
                    self.jobs_table.selection_set(*[j for j in selected if self.jobs_table.exists(j)])
                    self.jobs_table.see(selected[0])

    def check_project(self):
        if self.busy:
            return
        from .maintenance import health
        file=getattr(self,"_preset_file","")
        if not file or self.task_type.get()!="镜头驱动（film.py）":
            file=filedialog.askopenfilename(title="选择项目镜头预设",filetypes=[("镜头预设","*.json")])
        if not file:
            return
        host=self.c
        folder=self.host_root.get().strip()
        blender=self.blender.get().strip()
        self.report("正在检查已保存的预设文件 "+Path(file).name)
        output_root=self.output_root.get().strip()
        self.run_bg(lambda:self.events.put(("project_health",health(file,root=folder,co=host,blender=blender,output_root=output_root))))

    def health_result(self,data):
        from tkinter.scrolledtext import ScrolledText
        top=tk.Toplevel(self)
        top.transient(self)
        top.title("项目体检")
        panel=ttk.Frame(top,padding=16)
        panel.pack(fill="both",expand=True)
        ttk.Label(panel,text="项目体检 · "+("未发现阻断项" if data["passed"] else "需要处理"),
                  style="Title.TLabel").pack(anchor="w")
        ttk.Label(panel,text="检查已保存的文件  "+data["preset"]+"    ·    未创建任务或渲染").pack(anchor="w",pady=8)
        text=ScrolledText(panel,width=84,height=16,wrap="word",relief="flat",font=("Microsoft YaHei UI",10),padx=14,pady=12)
        text.pack(fill="both",expand=True)
        for key,color in (("ok","#087263"),("warn","#8c5a00"),("error","#aa3625"),("info","#476576")):
            text.tag_configure(key,foreground=color)
        labels={"ok":"通过","warn":"注意","error":"异常","info":"提示"}
        for item in data["items"]:
            state=item["state"]
            text.insert("end",f"{labels[state]}   {item['name']}\n",state)
            text.insert("end",item["detail"]+"\n\n")
        text.configure(state="disabled")
        def save():
            name=filedialog.asksaveasfilename(initialdir=self.host_root.get(),parent=top,initialfile="项目体检.json",defaultextension=".json")
            if name:
                try:
                    writable_path(name).write_text(json.dumps(data,ensure_ascii=False,indent=2),encoding="utf8")
                except (OSError,ValueError) as e:
                    messagebox.showerror("保存失败",str(e),parent=top)
        ttk.Button(panel,text="导出体检报告",command=save).pack(anchor="e",pady=(10,0))

    def audit_result(self,data):
        report=tk.Toplevel(self)
        report.title("帧文件检查 · "+data["job"][:8])
        report.transient(self)
        body=ttk.Frame(report,padding=18)
        body.pack(fill="both",expand=True)
        ttk.Label(body,text=f"可用 {data['usable_frames']} / {data['total']} 帧   ·   {data['usable_percent']}%",
                  style="Title.TLabel").pack(anchor="w")
        ttk.Label(body,text="仅核对文件，未修改进度或补渲。正在写入的帧请在暂停后复查。").pack(anchor="w",pady=6)
        rows=ttk.Treeview(body,columns=("result","count","frames"),show="headings",height=8)
        for col,title,width in (("result","检查结果",180),("count","数量",70),("frames","帧号（长列表请导出）",366)):
            rows.heading(col,text=title)
            rows.column(col,width=width)
        for key,title in (("verified","文件和记录一致"),("recoverable","可恢复，记录不全"),("missing","已完成但文件缺失"),
                          ("corrupt","PNG 损坏或尺寸错误"),("conflict","校验值冲突"),("pending","尚未完成"),
                          ("in_flight","正在处理"),("unreadable","临时文件或无法读取")):
            ids=data["ranges"].get(key,"")
            rows.insert("","end",values=(title,data["counts"][key],ids[:42]+("…" if len(ids)>42 else "")))
        rows.pack(fill="both",expand=True,pady=8)
        ttk.Label(body,text=("快照素材异常  "+"、".join(data["bad_assets"])) if data["bad_assets"] else "快照素材校验通过").pack(anchor="w")
        def save():
            name=filedialog.asksaveasfilename(initialdir=self.host_root.get(),parent=report,title="保存检查报告",initialfile="帧检查-"+data["job"]+".json",defaultextension=".json")
            if name:
                try:
                    writable_path(name).write_text(json.dumps(data,ensure_ascii=False,indent=2),encoding="utf8")
                except (OSError,ValueError) as exc:
                    messagebox.showerror("导出失败",str(exc),parent=report)
        from .maintenance import plan_from_audit,queue_repair
        plan=plan_from_audit(data)
        data["repair_plan"]=plan
        line=ttk.Frame(body)
        line.pack(fill="x",pady=(12,0))
        ttk.Button(line,text="导出完整报告",command=save).pack(side="left")
        def confirm():
            if self.busy:
                return
            summary="\n".join(f"{label}  {plan['selection'][key][:160] or '无'}" for label,key in
                              (("缺失","missing"),("损坏","corrupt"),("冲突","conflict")))
            if not messagebox.askyesno("核对修复清单",f"任务 {data['job'][:8]} · 共 {plan['count']} 帧\n\n{summary}\n\n过长的帧号已截断，可导出完整报告。\n将重新核对后创建独立暂停快照。原文件不变。确认加入等待队列？",parent=report,default="no"):
                return
            def execute():
                item=queue_repair(self.c,data["job"],plan["reference"])
                self.report(f"修复快照 {item['job'][:8]} 已加入等待队列，共 {item['count']} 帧，未启动。")
                self.events.put(("history",self.c.history()))
            report.destroy()
            self.run_bg(execute)
        button=ttk.Button(line,text=f"预览修复清单 · {plan['count']} 帧",command=confirm)
        button.pack(side="right")
        if not plan["can_queue"]:
            button.state(["disabled"])

    def test_text(self):
        if self._role=="host":
            items=self._last_status.get("link_tests",[])
            return "\n".join(t["node"]+"   "+t["time"]+"\n"+diagnostics.link_summary(t) for t in items) or "尚未收到副机联调结果"
        t=self._last_test
        if not t and self._last_status.get("link_test"):
            latest=self._last_status["link_test"]
            return "主机最近记录   "+latest["time"]+"   "+diagnostics.link_summary(latest)
        if not t:
            return diagnostics.link_summary(None)
        return t.get("time","")+"   "+diagnostics.link_summary(t)+("\n已同步到主机" if t.get("synced") else "\n结果未同步。请确认两端均已升级到 v1.3.5 并重新联调。")

    def test_connection(self):
        client = self.worker.client if self.worker_active() else self._paired_client
        if not client or client.url != self.url.get().strip().rstrip("/"):
            return messagebox.showinfo("双机联调","请先配对或用「连接诊断」确认手动配对码")
        if self.busy:
            return
        self._last_test = None
        self.network_note.set("正在联调 · 测试连接中断、重连和双向文件校验…")
        node=self.worker_node.get().strip()
        def execute():
            self.events.put(("transfer",diagnostics.submit_test(client,node)))
        self.run_bg(execute)

    def diagnose_text(self):
        s = self._last_status
        hw = self._gpu
        lines = ["本机   "+hw.get("gpu","检测中")+"   ·   显存 "+hw.get("vram","—"),
                 self.gpu_note.get(), self.machine_note.get(), self.test_text()]
        if self._role == "worker" and s.get("link_tests"):
            lines.append("主机最近收到的联调记录")
            lines.extend(t["node"]+"   "+t["time"]+"   "+diagnostics.link_summary(t) for t in s["link_tests"])
        if self._role == "worker" and s.get("host_hardware"):
            h = s["host_hardware"]
            lines.append("主机   "+h.get("gpu","—")+"   ·   显存 "+h.get("vram","—"))
        lines.extend(["", "已参与的电脑     ·     显存为已用 / 总量，无法读取时仅显示总量或未读到"])
        for w in s.get("workers",[]):
            h = w.get("hardware",{})
            lines.extend([f"\n{w['name']}    {'在线' if w['online'] else '离线 · 上次采样'}   {h.get('gpu','—')}    显存 {h.get('vram','—')}",
                          "驱动 "+h.get("driver","—"),
                          f"完成 {w['done']} 帧    平均 {duration(w.get('avg_sec'))}/帧    本批预计剩余 {duration(w.get('batch_eta'))}"])
        if not s.get("workers"):
            lines.append("暂无参与记录。点击「参与渲染」后才会上报节点性能。")
        lines.extend(["", "当前项目预计剩余 "+duration(s.get("eta"))+"    样本不足或暂停时显示 —"])
        return "\n".join(lines)

    def diagnostics_window(self):
        if self._diagnostic_window and self._diagnostic_window.winfo_exists():
            return self._diagnostic_window.lift()
        top = self._diagnostic_window = tk.Toplevel(self)
        top.title("设备与诊断")
        top.geometry("830x490")
        top.transient(self)
        bar = ttk.Frame(top,padding=12)
        bar.pack(fill="x")
        ttk.Label(bar,text="设备与诊断",style="Title.TLabel").pack(side="left")
        ttk.Button(bar,text="导出诊断报告",command=self.export_report).pack(side="right")
        ttk.Button(bar,text="查看本机日志",command=self.view_log).pack(side="right")
        ttk.Button(bar,text="刷新显卡",command=self.refresh_hardware).pack(side="right",padx=6)
        box = tk.Text(top,wrap="word",font=("Microsoft YaHei UI",10),padx=14,pady=12,relief="flat")
        sb = ttk.Scrollbar(top,orient="vertical",command=box.yview)
        sb.pack(side="right",fill="y")
        box.configure(yscrollcommand=sb.set)
        box.pack(fill="both",expand=True,padx=12,pady=(0,12))
        def update():
            pos = box.yview()[0]
            box.configure(state="normal")
            box.delete("1.0","end")
            box.insert("end",self.diagnose_text())
            box.configure(state="disabled")
            box.yview_moveto(pos)
            self.after(2000, tick)
        def tick():
            if not self.closing and top.winfo_exists():
                update()
        update()

    def view_log(self):
        from tkinter.scrolledtext import ScrolledText
        top = tk.Toplevel(self)
        top.title("本机日志 · 打开时的最近 300 行")
        top.transient(self)
        text = ScrolledText(top,wrap="word",width=96,height=25,padx=12,pady=8)
        text.pack(fill="both",expand=True)
        text.insert("end",self.log.get("end-301lines","end-1c"))
        text.see("end")
        text.configure(state="disabled")

    def export_report(self):
        filename = filedialog.asksaveasfilename(initialdir=self.host_root.get(),title="保存诊断报告",defaultextension=".json",
            initialfile=time.strftime("双机诊断-%Y%m%d-%H%M%S.json"),filetypes=[("JSON","*.json")])
        if not filename:
            return
        try:
            data = diagnostics.report(self._role,self._gpu,self._last_status,self._last_test,self.machine_note.get())
            if self._role == "worker":
                data["host_hardware"] = diagnostics.public_hardware(self._last_status.get("host_hardware"))
            writable_path(filename).write_text(json.dumps(data,ensure_ascii=False,indent=2),encoding="utf8")
            self.report("已保存诊断报告。未包含配对码、地址、路径或命令。")
            messagebox.showinfo("已导出","已保存到 "+filename)
        except (OSError,ValueError) as exc:
            messagebox.showerror("保存失败",str(exc))

    def show_queue(self):
        if not self.c:
            return messagebox.showinfo("任务列表","请先启动主机")
        if self._jobs_window and self._jobs_window.winfo_exists():
            self._jobs_window.lift()
            return self.load_history()
        top = self._jobs_window = tk.Toplevel(self)
        top.title("任务列表与历史")
        top.geometry(f"{min(980,self.winfo_screenwidth()-50)}x490")
        top.transient(self)
        header = ttk.Frame(top,padding=12)
        header.pack(fill="x")
        ttk.Label(header,text="任务列表与历史",style="Title.TLabel").pack(side="left")
        ttk.Button(header,text="启动队列",command=self.begin_queue,style="Accent.TButton").pack(side="right",padx=5)
        ttk.Button(header,text="暂停派发",command=lambda:self.host_mode("paused")).pack(side="right")
        ttk.Button(header,text="刷新列表",command=self.load_history).pack(side="right",padx=5)
        ttk.Button(header,text="撤销编辑",command=lambda:self.queue_batch("undo")).pack(side="right",padx=4)
        ttk.Label(top,text="拖动等待任务调整顺序，按 Ctrl 或 Shift 多选后可批量移出。移出后保留历史。启动队列会先继续当前任务。").pack(anchor="w",padx=15)
        body = ttk.Frame(top,padding=12)
        body.pack(fill="both",expand=True)
        cols = ("state","project","type","progress","time","id")
        tree = self.jobs_table = ttk.Treeview(body,columns=cols,show="headings")
        for col,label,width in zip(cols,("位置","项目","任务规格","记录完成帧","创建时间","任务号"),(75,205,235,104,112,80)):
            tree.heading(col,text=label)
            tree.column(col,width=width,anchor="w")
        scroll=ttk.Scrollbar(body,orient="vertical",command=tree.yview)
        tree.configure(yscrollcommand=scroll.set)
        scroll.pack(side="right",fill="y")
        tree.pack(fill="both",expand=True)
        self._drag_job=None
        tree.bind("<ButtonPress-1>",self.drag_begin,add="+")
        tree.bind("<ButtonRelease-1>",self.drag_end,add="+")
        foot = ttk.Frame(top,padding=12)
        foot.pack(fill="x")
        for title,cmd in [("上移","up"),("下移","down"),("移出队列","remove"),("历史加入队列","add"),
                          ("恢复所选（暂停）","restore"),("检查帧文件","audit"),("打开结果目录","open")]:
            ttk.Button(foot,text=title,command=lambda action=cmd:self.queue_action(action)).pack(side="left",padx=3)
        self.load_history()

    def load_history(self):
        if self.busy or not self._jobs_window or not self._jobs_window.winfo_exists():
            return
        self.run_bg(lambda:self.events.put(("history", self.c.history())))

    def drag_begin(self,event):
        self._drag_job=None
        if not self.busy and not (event.state & 5):
            row=self.jobs_table.identify_row(event.y)
            if row in self.c.order:
                self._drag_job=row

    def drag_end(self,event):
        start=self._drag_job
        self._drag_job=None
        target=self.jobs_table.identify_row(event.y)
        order=list(self.c.order)
        if start and start in order and target in order and start!=target:
            self.jobs_table.selection_set(start)
            self.queue_batch("move",[start],order.index(target)+1)

    def queue_batch(self,action,jobs=(),position=0):
        if self.busy:
            return
        def execute():
            self.c.batch_edit(action,jobs,position)
            self.events.put(("history",self.c.history()))
        self.run_bg(execute)

    def queue_action(self, action):
        selection = self.jobs_table.selection()
        if not selection or self.busy:
            return
        if action=="remove":
            if len(selection)>1 and not messagebox.askyesno("批量移出",f"移出所选 {len(selection)} 个等待任务？可撤销，保留快照和结果。",default="no"):
                return
            return self.queue_batch("remove",selection)
        if len(selection)>1:
            return messagebox.showinfo("任务列表","此操作请只选一项，批量移出可多选。")
        job = selection[0]
        if action == "audit":
            from .control import operation
            def inspect():
                result=operation(self.c,"audit",{"job":job},self.report)
                self.events.put(("frame_audit",result))
            return self.run_bg(inspect)
        if action == "open":
            try:
                from . import outputs
                os.startfile(str(outputs.frames(self.c.root,self.c._job_meta(job),check=True)))
            except (OSError,ValueError) as exc:
                messagebox.showerror("打开失败",str(exc))
            return
        if action == "restore" and not messagebox.askyesno("恢复任务","核对已完成帧并恢复此快照？恢复后暂停，不会自动派发。"):
            return
        def execute():
            if action == "restore":
                if self.c.queue_running:
                    raise ValueError("请先暂停队列")
                self.c.activate(job)
            else:
                self.c.edit_queue(job,action)
            self.events.put(("history",self.c.history()))
        self.run_bg(execute)

    def begin_queue(self):
        if self.busy or self.c.queue_running:
            return
        if not self.c.order and (not self.c.state or self.c.state["mode"]=="complete"):
            return messagebox.showinfo("任务列表","没有等待处理的任务")
        if messagebox.askyesno("启动队列",f"继续当前项目并依次派发 {len(self.c.order)} 个等待任务？\n只有已点参与的电脑会接任务。",default="no"):
            self.run_bg(lambda:self.next_job(True))

    def next_job(self,start=False):
        self.c.advance_queue(start)
        self.events.put(("reload_history", None))
        self.report("已按队列继续派发" if self.c.queue_running else "队列已完成")
