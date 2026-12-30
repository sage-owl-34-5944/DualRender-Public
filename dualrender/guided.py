"""Role-specific quick actions. All operations reuse the desktop controllers."""
import tkinter as tk
from tkinter import ttk, filedialog, messagebox
from pathlib import Path
from . import diagnostics

HELP = {
"常驻 Blender":"本机跨批复用同一任务的场景和 Cycles 缓存。下批生效，暂停或退出参与后释放。不支持的脚本自动沿用普通模式。",
"选择总目录":"只选一个非 C 盘文件夹，自动创建临时缓存、渲染成果和任务记录。换目录后可选回原目录查看旧任务。",
"打开总目录":"打开本机总目录。临时缓存会自动清理，渲染成果和任务记录会保留。",
"进入主机管理   →":"在保存模型和最终图片的电脑上选择这个角色。",
"自动查找主机   →":"在协助计算的电脑上选择这个角色，配对后只查看进度。",
"启动主机":"开放所选地址，等待副机连接。不会创建任务或渲染。",
"复制配对信息":"复制主机地址和配对码，供另一台电脑手动粘贴。",
"已配对设备":"查看已授权的副机。再次确认才会清除所有配对。",
"一键组网":"只在网线直连且未配置时使用。先主机后副机，需管理员确认。同一路由器可跳过。",
"恢复网络":"撤销一键组网的设置，恢复原网卡配置。可能中断直连。",
"返回角色选择":"返回首页重新选择主机或副机。已启动主机时需关闭重开。",
"设备与诊断":"查看显卡、参与状态、最近联调结果和错误记录，也可导出报告。",
"更多工具":"展开网络设置、内核、画质、帧范围、队列、修复、合成和日志。保留当前填写内容。",
"简洁模式":"收起详细参数和日志，保留设置、连接及任务。",
"按钮说明":"按功能查找按钮的作用。鼠标停留在按钮上也能看说明。快捷键 F1。",
"载入预设":"选择项目 JSON，填入模型、镜头和画质等设置。不会启动渲染。",
"保存预设":"把表单里的路径和参数保存为 JSON。模型和图片不随文件复制。",
"项目体检":"只读检查最后载入的镜头预设、模型、贴图、镜头和空间。临时改动请先保存。",
"选择模型":"选择普通 Blender 动画文件，按场景帧范围准备。自定义运镜请用载入预设。",
"智能分配":"根据最近帧耗时调节各机领帧数。关闭后使用固定批量。",
"开工检查":"只读检查当前表单里的模型、外部素材和剩余空间。不创建任务，不渲染。",
"创建快照（暂停）":"检查并复制模型和必要的脚本，固定本次设置。原文件不变，任务保持暂停。",
"检查并准备":"检查后单独保存本次模型和设置。以后修改原文件不影响这份任务。确认开始才渲染。",
"主机也参与":"让这台电脑也领取帧。任务正在运行时会立刻参与计算。",
"开始 / 继续":"确认后派发当前任务的待完成帧。仅已参与的电脑接任务。",
"暂停派发":"停止发新帧和自动切换任务，已开始的帧会先算完。",
"重试失败帧":"解除失败帧的重试限制。运行中的任务会重新派发这些帧。",
"加入队列":"保存一份独立任务，加入等待列表。不会自动启动队列。",
"任务列表与历史":"管理等待顺序、恢复历史、检查缺失或损坏的帧。",
"重渲帧…":"选出需要重做的帧。确认后备份旧图，等待你手动开始。",
"二次渲染…":"沿用已有模型快照，用新画质或帧范围另建暂停任务。",
"任务详情 / 运镜路线":"查看当前任务参数、保存位置和镜头路线概览。",
"失败帧详情":"查看具体失败帧及原因，可单独重试。",
"归档当前任务":"将暂停或完成的任务收进历史，保留已完成的帧。",
"打包便携内核":"打包主机的便携 Blender。没有本机内核的副机可在接任务时自动下载。",
"打开结果目录":"在资源管理器打开任务图片所在文件夹。",
"合成完整连续帧视频":"用 FFmpeg 将连续的完整图片序列合成视频。抽查或缺帧任务不适用。",
"重新发现":"再次搜索局域网内已启动的主机。",
"双机确认配对":"两边核对相同的六位数字后确认。配对后先查看进度。",
"连接诊断":"检查主机地址、端口和授权，不领取任务。",
"忘记主机":"清除本机保存的连接信息，下次需要重新配对。",
"粘贴配对信息":"读入从主机复制的地址和配对码。",
"双机联调":"用临时文件测双向速度、模拟断线重连并校验。结果同步到新版主机，不渲染。",
"参与渲染":"主机开工后接任务。图片逐张回传，主机确认后即删临时图。暂停或结束清理任务临时文件。",
"完成当前帧后停止":"只让本机停止领取新帧，不暂停其他电脑。",
"导出诊断报告":"保存设备、进度和联调数据，不含配对码、原始日志或工程路径。",
"查看本机日志":"打开本次会话的操作和错误记录。",
"刷新显卡":"重新读取这台电脑的显卡、显存和驱动。",
"启动队列":"确认后继续当前任务，完成后自动依次启动等待列表中的任务。",
"刷新列表":"重新读取当前队列和历史记录。",
"撤销编辑":"撤销本次会话最近的队列顺序修改或移出操作。",
"上移":"把选中的等待任务提前一位。","下移":"把选中的等待任务推后一位。",
"移出队列":"移出等待列表，保留快照和图片。",
"历史加入队列":"将选中的历史任务重新放到等待列表。",
"恢复所选（暂停）":"检查并恢复这份历史任务，保持暂停。",
"检查帧文件":"检查已完成帧的大小、格式和校验值，列出缺失或损坏的图片。",
"导出体检报告":"保存本次项目体检明细，包含模型版本、依赖和剩余空间。",
"导出完整报告":"将这次检查的完整明细保存为 JSON。",
"预览修复清单":"查看缺失或损坏的帧，确认后另建修复任务。",
"重试选中帧":"让选中失败帧可以再次被领取。","全部重试":"让全部失败帧可以再次被领取。",
"开始重渲":"备份选中的旧帧并转为待分配，之后仍需手动开始。",
"单机模拟双机 · 不渲染":"在本机临时模拟两台电脑。不会连接副机或领取真实任务。",
"重新演练":"重新运行一次本机模拟，不渲染。","导出演练报告":"把模拟检查的结果保存到本地。",
"关闭":"关闭这个窗口。","取消":"放弃本次操作并返回。","浏览":"选择左侧项目对应的文件或文件夹。"
}


class GuidedUI:
    def init_guided(self,heading,linkbar,statusbar):
        self.advanced=False
        self._preset_file=""
        self._linkbar,self._statusbar=linkbar,statusbar
        self._tip=self._tip_timer=None
        self.bind_all("<F1>",lambda e:self.button_help(),add="+")
        for cls in ("TButton","TCheckbutton","Button"):
            for seq in ("<Enter>","<FocusIn>"):
                self.bind_class(cls,seq,self._hint_enter,add="+")
            for seq in ("<Leave>","<FocusOut>","<ButtonPress-1>","<Unmap>"):
                self.bind_class(cls,seq,self._hint_off,add="+")
        self.more=ttk.Button(heading,text="更多工具",command=lambda:self.display_mode(not self.advanced))
        self.more.pack(side="right",padx=6)
        ttk.Button(heading,text="按钮说明",command=self.button_help).pack(side="right")
        self.diag=ttk.Button(heading,text="设备与诊断",command=self.diagnostics_window)
        self.diag.pack(side="right",padx=6)
        self.guide=tk.Frame(self,bg="#eef3f7")
        head=tk.Frame(self.guide,bg="#15394e",padx=17,pady=10)
        head.pack(fill="x")
        self.lead=tk.Label(head,bg="#15394e",fg="white",font=("Microsoft YaHei UI",13,"bold"),anchor="w")
        self.lead.pack(side="left")
        self.badge=tk.Label(head,bg="#15394e",fg="#9ce8d3",font=("Microsoft YaHei UI",10,"bold"))
        self.badge.pack(side="right")
        self.pages={}
        self.notes={}
        self.buttons={}
        for role in ("host","worker"):
            self.pages[role]=tk.Frame(self.guide,bg="#dce5ed")
        def row(role,num,key,title,actions):
            area=tk.Frame(self.pages[role],bg="white",padx=16,pady=10)
            area.pack(fill="x",pady=(0,1))
            tk.Label(area,text=f"0{num}",font=("Segoe UI",12,"bold"),fg="#087263",bg="white").pack(side="left",padx=(0,14))
            c=tk.Frame(area,bg="white")
            c.pack(side="left",fill="x",expand=True)
            tk.Label(c,text=title,font=("Microsoft YaHei UI",11,"bold"),bg="white",fg="#14354b").pack(anchor="w")
            self.notes[key]=tk.Label(c,text="",font=("Microsoft YaHei UI",9),bg="white",fg="#476176",anchor="w",width=1)
            self.notes[key].pack(fill="x")
            for label,command in reversed(actions):
                b=ttk.Button(area,text=label,command=command,cursor="hand2")
                b.pack(side="right",padx=(7,0))
                self.buttons[role,label]=b
            return area
        row("host",1,"net","连接两台电脑",[("一键组网",self.setup_network),("启动主机",self.host_start)])
        row("host",2,"model","选择项目",[("选择模型",self.pick_blend),("载入预设",self.load_preset)])
        row("host",3,"output","检查并准备任务",[("打开总目录",self.open_workspace),("检查并准备",self.prepare)])
        row("host",4,"run","参与和渲染",[("主机也参与",self.local_worker),("开始 / 继续",lambda:self.host_mode("running")),("暂停派发",lambda:self.host_mode("paused"))])
        first=row("worker",1,"connect","连接主机",[("一键组网",self.setup_network),("重新发现",self.find_hosts),("双机确认配对",self.request_pair)])
        self.quick_hosts=ttk.Combobox(first,width=25,state="readonly")
        self.quick_hosts.bind("<<ComboboxSelected>>",self.choose_quick_host)
        row("worker",2,"check","测试连接",[("双机联调",self.test_connection)])
        row("worker",3,"join","这台电脑是否接任务",[("参与渲染",self.remote_worker),("完成当前帧后停止",self.stop_worker)])
        self.sync_line=tk.Label(self.guide,bg="#dbedea",fg="#125a54",font=("Microsoft YaHei UI",9),anchor="w",padx=12,pady=7)
        self.sync_line.pack(fill="x",pady=(6,0))
        self.quick_tail=ttk.Frame(self.guide)
        for title,cmd in [("打开结果目录",self.open_results),("任务列表与历史",self.show_queue)]:
            b=ttk.Button(self.quick_tail,text=title,command=cmd)
            b.pack(side="right",padx=(5,0))
            self.buttons["host",title]=b
        ttk.Label(self.quick_tail,text="按钮上停留可看说明    /    F1 查看全部",foreground="#476176").pack(side="left")
        self._host_names=()

    def display_mode(self,advanced):
        self.advanced=advanced
        self.header_role.configure(text="主机" if self._role=="host" else "副机")
        self.more.configure(text="简洁模式" if advanced else "更多工具")
        for w in (self.guide,self.tabs,self._linkbar,self.log,self.diag,*self.pages.values(),self.quick_tail):
            w.pack_forget()
        if advanced:
            self._linkbar.pack(before=self._statusbar,fill="x",padx=18,pady=(6,0))
            self.tabs.pack(before=self._statusbar,fill="x",padx=18,pady=8)
            self.log.pack(fill="both",expand=True,padx=18,pady=(0,10))
        else:
            self.diag.pack(side="right",padx=6)
            self.guide.pack(before=self._statusbar,fill="x",padx=18,pady=(10,4))
            self.pages[self._role].pack(before=self.sync_line,fill="x")
            if self._role=="host":
                self.quick_tail.pack(fill="x",pady=(5,0))
            self.refresh_guide()

    def choose_quick_host(self,event):
        self.host_choices.current(self.quick_hosts.current())
        self.select_discovered()

    def pick_blend(self):
        file=filedialog.askopenfilename(title="选择带相机的 Blender 工程",filetypes=[("Blender 工程","*.blend")])
        if file:
            self.task_type.set("通用帧渲染")
            self.model.set(file)
            self.span_vars["frames"].set("")
            self.samples.set("")
            self.res_pct.set("")
            self._preset_file=""
            self.preset_note.set("普通模型 · 使用场景设置")
            self.apply_task_type()
            self.refresh_guide()

    def refresh_guide(self):
        if not self._role or self.advanced or self.closing:
            return
        s=self._last_status
        active=self.worker_active()
        busy=self.busy or self.starting or self.link_busy
        role=self._role
        def note(key,text):
            if self.notes[key].cget("text")!=text:
                self.notes[key].configure(text=text)
        def action(label,enabled=True,highlight=False):
            b=self.buttons[role,label]
            style="Accent.TButton" if enabled and highlight else "TButton"
            if str(b.cget("style"))!=style:
                b.configure(style=style)
            if b.instate(["disabled"])==bool(enabled):
                b.state(["!disabled" if enabled else "disabled"])
        mode=s.get("mode","none")
        run=mode=="running"
        t=s.get("link_test")
        if role=="host":
            ready=bool(self.c)
            ip=self.host_ip.get().strip()
            allowed=not busy and (mode in ("none","complete") and not s.get("queue_running"))
            command=self.task_type.get()=="命令模板"
            source=bool(self.template.get().strip() if command else self.model.get().strip())
            nodes=[w for w in s.get("workers",[]) if w["online"] and w.get("node") not in s.get("viewers",[])]
            canstart=mode=="paused" and bool(nodes) and not busy
            net=("主机已启动    "+self._host_url+"    ·    副机选「我是副机」即可连接" if ready else
                 ip+"    ·    同一路由器直接启动，网线直连首次使用先组网")
            if ready and "127.0.0.1" in self._host_url:
                net="当前为本机测试。双机使用时请重启程序，在「更多工具」选择物理网卡。"
            if "127.0.0.1" in ip and not ready:
                net="当前地址仅本机可用。网线直连先组网，或到「更多工具」选网卡。"
            note("net",net)
            path=Path(self.model.get()).name
            quality={"preview":"每镜一张","draft":"低清动态","final":"正式画质"}.get(self.profile.get(),"")
            if self.task_type.get().startswith("镜头"):
                span=self.span_vars["shot"].get().strip()
                label="指定帧" if span else "全部"
                if span and all(v.strip().isdigit() for v in span.split(",")):
                    label=f"抽查 {len(set(span.split(',')))} 帧"
                path=path+"   ·   "+quality+"   ·   "+label
            elif self.span_vars["frames"].get().strip():
                path+="   ·   指定帧"
            if command:
                path="命令模板 · 请到「更多工具」核对命令"
            note("model",("下次任务    " if mode in ("running","paused") else "")+path if source else "自定义运镜选「载入预设」，普通动画选「选择模型」。")
            folder=self.output_root.get().strip() or str(Path(self.host_root.get())/"jobs")
            note("output","自动保存到    "+(folder if len(folder)<47 else "…"+folder[-46:])+"    ·    准备后保持暂停")
            note("run",("本机已参与" if active else "主机也可帮忙计算")+"    ·    "+("暂停后会先算完当前帧" if run else "确认开始后，只有参与的电脑会接任务"))
            action("启动主机",not ready and not busy,True)
            action("一键组网",not ready and not busy and not self.btn_setup_net.instate(["disabled"]))
            action("载入预设",allowed,ready and not source)
            action("选择模型",allowed)
            action("打开总目录",True)
            action("检查并准备",ready and allowed and source,True)
            action("主机也参与",ready and not busy and not active,mode=="paused" and not nodes)
            action("开始 / 继续",canstart,True)
            if mode=="paused" and s.get("failed") and not s.get("pending"):
                note("run","有失败帧，请到「更多工具」查看失败帧详情并重试。")
            action("暂停派发",run or bool(s.get("queue_running")),True)
            action("打开结果目录",ready and bool(s.get("job")))
            action("任务列表与历史",ready and not busy)
            title=("正在启动主机…" if self.starting else "先启动主机，等副机连接" if not ready else
                   "正在派发任务" if run else "正在处理，请稍候…" if busy else
                   "当前任务已暂停，确认后可继续" if canstart else "请先让至少一台电脑参与" if mode=="paused" else
                   "任务完成，可以查看结果或准备下一个项目" if mode=="complete" else
                   "核对项目后，点「检查并准备」" if source else "选择要渲染的项目")
            badge=f"{len(nodes)} 台参与    ·    {len(s.get('viewers',[]))} 台仅查看" if ready else "尚未启动"
        else:
            paired=bool(active or (self._paired_client and self._paired_client.url==self.url.get().strip().rstrip("/")))
            free=not busy and not self._link_wait
            names=tuple(self.host_choices.cget("values"))
            if len(names)>1 and not paired:
                if names!=self._host_names:
                    self.quick_hosts.configure(values=names)
                    self._host_names=names
                if not self.quick_hosts.winfo_manager():
                    self.quick_hosts.pack(side="right")
            else:
                self.quick_hosts.pack_forget()
            action("双机确认配对",free and not paired,True)
            action("重新发现",free and not active)
            action("一键组网",free and not paired and not self.btn_setup_net.instate(["disabled"]))
            action("双机联调",paired and free,not self._last_test and not t)
            action("参与渲染",paired and free and not active,bool(self._last_test or t))
            action("完成当前帧后停止",active)
            text=self.network_note.get()
            if paired and not self._worker_down:
                text="已连接   "+self.url.get()+"    ·    "+("已参与" if active else "仅查看")
            note("connect",text.splitlines()[0] if text else "请先在另一台电脑启动主机")
            note("check","只传临时文件，测速度和重连。结果会同步给主机，不会渲染。")
            note("join","逐张回传，主机确认后即删临时图。任务结束自动清理。" if active else "主机开工后接任务。图片只留主机，副机计算时临时占用磁盘。")
            title=("连接中断，正在重试" if self._worker_down else "正在检查，请稍候…" if busy else
                   "已参与，等待或执行主机任务" if active else "连接成功，可以先测试再参与" if paired else
                   "正在查找主机…" if self._link_wait else "等待主机连接，配对时核对六位数字")
            badge="已参与" if active else "仅查看" if paired else "等待配对"
            if self._last_test and (not self._last_test.get("synced") or not t):
                t=self._last_test
        if self.lead.cget("text")!=title: self.lead.configure(text=title)
        if self.badge.cget("text")!=badge: self.badge.configure(text=badge)
        summary=((t.get("node","本机")+"   "+t.get("time","")+"    "+diagnostics.link_summary(t)+("   ·   未同步" if t.get("synced") is False else "")) if t else
            "连接测试    ·    在副机点击「双机联调」，两边都能看到测试结果。")
        if self.sync_line.cget("text")!=summary: self.sync_line.configure(text=summary)

    def _hint_off(self,event=None):
        if self._tip_timer:
            self.after_cancel(self._tip_timer)
            self._tip_timer=None
        if self._tip:
            if self._tip.winfo_exists(): self._tip.destroy()
            self._tip=None

    def _hint_enter(self,event):
        self._hint_off()
        widget=event.widget
        label=str(widget.cget("text")).strip()
        if label.startswith("预览修复清单"):
            label="预览修复清单"
        msg=getattr(widget,"help_text",HELP.get(label))
        if not msg:
            return
        def show():
            self._tip_timer=None
            if not widget.winfo_exists() or not widget.winfo_viewable():
                return
            top=self._tip=tk.Toplevel(widget)
            top.overrideredirect(True)
            top.attributes("-topmost",True)
            tk.Label(top,text=msg,justify="left",wraplength=300,padx=12,pady=8,bg="#14354b",fg="white",
                     font=("Microsoft YaHei UI",10)).pack()
            top.update_idletasks()
            if not top.winfo_exists():
                return
            x=max(0,min(widget.winfo_rootx(),self.winfo_screenwidth()-top.winfo_reqwidth()-8))
            y=widget.winfo_rooty()+widget.winfo_height()+4
            if y+top.winfo_reqheight()>self.winfo_screenheight()-42:
                y=widget.winfo_rooty()-top.winfo_reqheight()-4
            top.geometry(f"+{x}+{max(0,y)}")
        self._tip_timer=self.after(450,show)

    def button_help(self):
        top=tk.Toplevel(self)
        top.title("按钮说明")
        top.geometry("770x560")
        query=tk.StringVar(master=top)
        ttk.Label(top,text="查找按钮或功能",font=("Microsoft YaHei UI",13,"bold")).pack(anchor="w",padx=18,pady=10)
        search=ttk.Entry(top,textvariable=query)
        search.pack(fill="x",padx=18,pady=(0,10))
        search.focus_set()
        box=tk.Text(top,wrap="word",font=("Microsoft YaHei UI",10),bg="white",fg="#354f65",bd=0,padx=16,pady=10)
        bar=ttk.Scrollbar(top,command=box.yview)
        bar.pack(side="right",fill="y",padx=(0,14))
        box.configure(yscrollcommand=bar.set)
        box.pack(fill="both",expand=True,padx=(18,0),pady=(0,12))
        box.tag_configure("name",foreground="#087263",font=("Microsoft YaHei UI",11,"bold"),spacing1=8)
        def find(*args):
            box.configure(state="normal")
            box.delete("1.0","end")
            key=query.get().strip().lower()
            for name,msg in HELP.items():
                if key in (name+msg).lower():
                    box.insert("end",name+"\n","name")
                    box.insert("end",msg+"\n")
            if not box.get("1.0","end").strip():
                box.insert("end","没找到相关按钮，试试「配对」「暂停」或「结果」。")
            box.configure(state="disabled")
        query.trace_add("write",find)
        find()
        top.bind("<Escape>",lambda e:top.destroy())
