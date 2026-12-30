"""Role selection and pairing UI. All network work runs outside Tk's event loop."""
import secrets
import socket
import threading
import time
import tkinter as tk
from tkinter import ttk, messagebox
from . import VERSION, lan, checks
from .core import Client


class LinkUI:
    def init_link_ui(self, stored):
        self._role = ""
        saved = stored.get("partner")
        self._saved_pair = saved if isinstance(saved,dict) and all(
            isinstance(saved.get(k),str) and saved.get(k) for k in ("id","secret","url")) else {}
        self._paired_client = None
        self._known_hosts = []
        self._link_wait = False
        self._network_epoch = 0
        self._net_retry = 0
        self._auto_offer = True
        self._announce = None
        self._interfaces = []
        self.smart = tk.BooleanVar(value=stored.get("smart", True))
        self.network_note = tk.StringVar(value="选择副机后会自动查找主机。配对成功后，点「参与渲染」才领取任务。")
        self.machine_note = tk.StringVar(value="正在核对本机磁盘和内核…")
        self.gpu_note = tk.StringVar(value='正在读取显卡驱动…')
        self.adapter_note = tk.StringVar(value="正在检查网卡…")

    def role_page(self):
        bg = "#eef3f7"
        self.entry_page = page = tk.Frame(self, bg=bg)
        page.place(x=0, y=0, relwidth=1, relheight=1)
        page.lift()
        center = tk.Frame(page, bg=bg)
        center.place(relx=.5, rely=.49, anchor="center")
        def text(parent, msg, size=11, color="#405367", weight="normal", **kw):
            return tk.Label(parent, text=msg, bg=parent["bg"], fg=color, font=("Microsoft YaHei UI", size, weight), **kw)
        text(center, "DUALRENDER    /    "+VERSION, 11, "#007568", "bold").pack(anchor="w")
        text(center, "这台电脑负责什么？", 27, "#132b41", "bold").pack(anchor="w", pady=(6, 2))
        text(center, "主机管理项目，副机协助计算。两台电脑各选一个角色。").pack(anchor="w")
        cards = tk.Frame(center, bg=bg)
        cards.pack(fill="x", pady=23)
        for i,(title, desc, fill) in enumerate([
            ("我是主机", "选择工程、分配任务、收集成片", "#125a70"),
            ("我是副机", "查找主机、确认配对、参与计算", "#087263")]):
            card = tk.Frame(cards, bg="white", padx=25, pady=22, highlightthickness=1, highlightbackground="#dae4ec")
            card.grid(row=0, column=i, padx=(0, 10) if not i else (10, 0), sticky="nsew")
            icon = tk.Canvas(card, width=295, height=62, bg="white", highlightthickness=0)
            icon.pack(anchor="w")
            for x in [3,65]:
                line = fill if (x == 3) == (i == 0) else "#afbecb"
                icon.create_rectangle(x,9,x+41,37,outline=line,width=2)
                icon.create_rectangle(x+5,14,x+36,32,fill=line,outline="")
                icon.create_line(x+20,37,x+20,44,fill=line,width=2)
                icon.create_line(x+10,45,x+30,45,fill=line,width=2)
            icon.create_line(45,23,63,23,width=2,dash=(3,2),fill=fill)
            text(card,title,19,"#142e42","bold").pack(anchor="w")
            text(card,desc,10).pack(anchor="w",pady=(4,20))
            tk.Button(card, text="进入主机管理   →" if not i else "自动查找主机   →", bg=fill, fg="white",
                      activebackground="#143d53", activeforeground="white", font=("Microsoft YaHei UI",11,"bold"),
                      bd=0, pady=10, cursor="hand2", command=lambda n=i: self.open_wizard() if not n and hasattr(self,'open_wizard') else self.choose_role(n)).pack(fill="x")
        audit_bar = tk.Frame(center,bg=bg)
        audit_bar.pack(fill="x")
        text(audit_bar,"本机自检    /    "+socket.gethostname(),11,"#142e42","bold").pack(side="left")
        self.rehearsal_button = ttk.Button(audit_bar,text="单机模拟双机 · 不渲染",command=self.rehearse)
        self.rehearsal_button.pack(side="right")
        text(center,"",10,textvariable=self.machine_note).pack(anchor="w",pady=(6,0))
        storage_row=tk.Frame(center,bg=bg)
        storage_row.pack(fill="x",pady=(4,2))
        ttk.Button(storage_row,text="选择总目录",command=self.choose_workspace).pack(side="right")
        ttk.Button(storage_row,text="打开总目录",command=self.open_workspace).pack(side="right",padx=5)
        text(storage_row,"总目录   ",10,"#142e42","bold").pack(side="left")
        text(storage_row,"",10,textvariable=self.workspace_root,anchor="w",width=1).pack(side="left",fill="x",expand=True)
        text(center,"自动分成「临时缓存」「渲染成果」「任务记录」。换目录不移动旧任务。",9).pack(anchor="w",pady=2)
        text(center,"",10,textvariable=self.gpu_note,wraplength=690,justify="left").pack(anchor="w")
        text(center,"",10,textvariable=self.adapter_note,wraplength=690,justify="left").pack(anchor="w")
        text(center,"网线直连可在进入后点「一键组网」。已在同一局域网可直接连接。",10).pack(anchor="w",pady=(12,0))
        info = self.host_root.get(), self.worker_cache.get(), self.blender.get() or self.worker_engine.get()
        def audit():
            self.events.put(("machine", checks.startup(*info)))
            self.events.put(("gpu", checks.display_drivers()))
        threading.Thread(target=audit,daemon=True).start()

    def rehearse(self):
        from .rehearsal_ui import RehearsalDialog
        if self._role or self.busy or self.starting or self.link_busy or self.worker_active() or self.server:
            return messagebox.showinfo("单机模拟双机","当前操作结束后，请在角色选择页启动演练。")
        dialog = getattr(self,"_rehearsal",None)
        if dialog and dialog.winfo_exists():
            return dialog.lift()
        self._rehearsal = RehearsalDialog(self)

    def choose_role(self, index):
        self.entry_page.place_forget()
        self._worker_down=False
        self._worker_fail=0
        self.tree.delete(*self.tree.get_children())
        self.progress["value"]=0
        self._last_status = {}
        self._last_test = None
        self._role = "worker" if index else "host"
        self._auto_offer=True
        self.tabs.select(index)
        self.display_mode(False)
        self.tabs.configure(height=(self.worker_panel if index else self.host_panel).winfo_reqheight())
        if index:
            self.status.set("正在查找主机，配对后仅查看进度。")
            self.find_hosts()
        else:
            self.status.set("核对绑定网卡，点「启动主机」等待副机连接。")

    def tab_changed(self, event=None):
        if not self._role or self.closing:
            return
        index=self.tabs.index("current")
        panel=self.worker_panel if index else self.host_panel
        self.tabs.configure(height=panel.winfo_reqheight())
        if (index==1) != (self._role=="worker"):
            if self._link_wait or self.worker_active() or self.server or self.starting:
                self.tabs.select(1 if self._role=="worker" else 0)
                return
            self.choose_role(index)

    def role_home(self):
        if self.busy:
            return messagebox.showinfo("角色选择","请等待当前操作结束")
        if self.server or self.starting or self.worker_active() or self._link_wait:
            return messagebox.showinfo("角色选择", "当前连接仍在工作。要切换角色，请先停止工作机或关闭后重新打开程序。")
        self._role = ""
        self._network_epoch += 1
        self._paired_client = None
        self.entry_page.place(x=0, y=0, relwidth=1, relheight=1)
        self.entry_page.lift()

    def worker_active(self):
        return bool(self.wthread and self.wthread.is_alive())

    def schedule_mode(self):
        if self.c:
            self.c.smart = self.smart.get()
        self.save_settings()
        self.report("智能分配已启用，按节点近期耗时调节批量" if self.smart.get() else "已切换为固定批量，下次领取生效")

    def network_panel(self, parent):
        line = ttk.Frame(parent)
        line.grid(row=0,column=0,columnspan=3,sticky="ew",pady=(0,8))
        self.host_choices = ttk.Combobox(line,width=39,state="readonly")
        self.host_choices.pack(side="left",padx=(0,7))
        self.host_choices.bind("<<ComboboxSelected>>", self.select_discovered)
        ttk.Button(line,text="重新发现",command=self.find_hosts).pack(side="left",padx=3)
        ttk.Button(line,text="双机确认配对",command=self.request_pair,style="Accent.TButton").pack(side="left",padx=3)
        ttk.Button(line,text="连接诊断",command=self.check_link).pack(side="left",padx=3)
        ttk.Button(line,text="忘记主机",command=self.forget_partner).pack(side="left",padx=3)
        ttk.Label(parent,textvariable=self.network_note,foreground="#126554",wraplength=890,justify="left").grid(
            row=1,column=0,columnspan=3,sticky="w",pady=(3,9))

    def announce_host(self, ip, port):
        c = self.c
        c.smart = self.smart.get()
        c.pairing.callback = lambda data:self.events.put(("pair_prompt",data))
        if ip == "127.0.0.1":
            self.report("本机测试地址仅供本机使用。双机请选物理网卡 IP。")
            return
        def start():
            try:
                service = lan.Announcement(ip,port,c.pairing.identity)
                if self.closing:
                    service.close()
                else:
                    self._announce=service
                    self.report("主机已可被局域网副机发现，等待配对。")
            except Exception as e:
                self.report("自动发现发布失败，可手动填入主机地址。"+str(e))
        threading.Thread(target=start,daemon=True).start()

    def host_prompt(self, request):
        pairs,name,ip,code,digest=request
        allow=False
        try:
            if not self.closing and self.c and self.c.pairing is pairs:
                allow=messagebox.askyesno("主机确认配对",
                    f"副机 {name}（{ip}）申请配对。\n\n核对副机显示的数字    {code}\n\n数字一致且是你的电脑时，点「是」记住这台副机。",parent=self)
            if pairs.resolve(digest,allow):
                self.report(f"{name}  "+("已配对，等待副机手动参与" if allow else "已拒绝配对"))
            else:
                self.report("配对已过期，请副机再试一次。")
        except Exception as e:
            self.report("保存配对失败："+str(e))

    def forget_all(self):
        if not self.c:
            return messagebox.showinfo("已配对设备","请先启动主机")
        devices = list(self.c.pairing.devices.values())
        if not devices:
            return messagebox.showinfo("已配对设备","尚未通过弹窗配对副机")
        if messagebox.askyesno("已配对设备", "\n".join(f"{x['name']}   {x['ip']}" for x in devices)+
                                "\n\n清除以上全部弹窗授权？已参与的副机也会失去授权。手动配对码保持不变。", default="no"):
            self.c.pairing.forget_all()
            self.report("已清除全部弹窗配对记录")

    def forget_partner(self):
        if self.worker_active():
            return messagebox.showinfo("忘记主机","先停止工作机再忘记主机。")
        self._network_epoch+=1
        self._link_wait=False
        self._saved_pair={}
        self._last_test=None
        self._last_status={}
        self._paired_client=None
        self._auto_offer=False
        self._known_hosts=[]
        self.host_choices.set("")
        self.host_choices.configure(values=[])
        self.key.set("")
        self.save_settings()
        self.network_note.set("已清除本机保存的配对。主机可在「已配对设备」中撤销授权。")

    def net_job(self, label, fn, automatic=False):
        if self._link_wait or self.closing:
            return
        self._link_wait=True
        self._network_epoch+=1
        epoch=self._network_epoch
        if not automatic or not self._paired_client:
            self.network_note.set(label)
        def work():
            try:
                event,payload=fn()
            except Exception as e:
                event,payload="failed",lan.diagnose(e)
            self.events.put(("network",(epoch,event,payload,automatic)))
        threading.Thread(target=work,daemon=True).start()

    def find_hosts(self, automatic=False):
        if self.worker_active() or self.server or self._link_wait:
            return
        if not automatic:
            self._auto_offer=True
        ips=list(self._interfaces)
        saved=dict(self._saved_pair)
        try:
            direct=self.direct_url()
        except (TypeError,ValueError):
            direct=""
            self.report("直连备份中的对端地址无效，改用局域网发现。")
        def find():
            prior=""
            if saved:
                try:
                    return "connected",lan.connect_saved(saved,saved["url"])
                except Exception as e:
                    prior=lan.diagnose(e)
            peers,notes=lan.discover(ips,direct)
            if saved:
                for peer in peers:
                    if peer["id"]==saved.get("id"):
                        return "connected",lan.connect_saved(saved,peer["url"])
            return "hosts",(peers,[prior]+notes if prior else notes)
        self.net_job("正在检查已配对主机和局域网服务…",find,automatic)

    def select_discovered(self,event=None):
        idx=self.host_choices.current()
        if 0<=idx<len(self._known_hosts):
            url=self._known_hosts[idx]["url"]
            if self.url.get()!=url:
                self.key.set("")
                self._paired_client=None
            self.url.set(url)
            self.network_note.set("选中 "+url+"，可发起双机确认或手动输入配对码。")

    def request_pair(self):
        if self.worker_active() or self.server:
            return messagebox.showinfo("双机配对","请先停止当前节点，主机请使用另一台电脑配对。")
        url=self.url.get().strip()
        self.net_job("正在确认对端身份…",lambda:("offer",lan.identify(url)))

    def offer_pair(self,peer):
        key="dr2-"+secrets.token_hex(32)
        code=lan.pair_code(peer["id"],lan.fingerprint(key))
        self._auto_offer=False
        if not messagebox.askyesno("副机确认配对",
                f"连接 {peer['name']}  ·  {peer['url']} ？\n\n本次核对数字    {code}\n\n点「是」后到主机核对并确认。配对不会领取任务。",parent=self):
            self.status.set("配对已取消。")
            self.network_note.set("已取消。可选择其他主机或稍后再配对。")
            return
        self.net_job(f"等待主机确认    {code}    ·    请在主机上核对这六位数字。",lambda:("paired",lan.pair_device(peer,key)))

    def network_result(self,data):
        epoch,kind,payload,auto=data
        if self.closing or epoch!=self._network_epoch:
            return
        self._link_wait=False
        self._net_retry=time.monotonic()+10
        if kind=="failed":
            self.network_note.set(payload)
            self.status.set("连接未完成，请检查上方诊断提示。")
            if not auto:
                self.report(payload)
            if not self.worker_active():
                self._paired_client=None
            return
        if kind=="hosts":
            peers,notes=payload
            self.status.set("已发现主机，请确认配对。" if peers else "尚未连接，等待主机上线。")
            self._known_hosts=peers
            self._paired_client=None
            self.host_choices.configure(values=[f"{p['name']}  ·  {p['url'][7:]}" for p in peers])
            self.host_choices.set("")
            if not peers:
                self.network_note.set((notes[0] if notes else "未发现主机。请先在另一台电脑点「启动主机」。")+" 也可手填主机地址后点「连接诊断」。")
            elif len(peers)==1 and not self._saved_pair:
                self.host_choices.current(0)
                self.select_discovered()
                if self._auto_offer and not self.link_busy:
                    self.offer_pair(peers[0])
            else:
                self.network_note.set(f"发现 {len(peers)} 台主机，请在列表中选择后配对。")
        elif kind=="offer":
            self.offer_pair(payload)
        elif kind in ("connected","paired","manual","participate"):
            info,client,st=payload
            if self._paired_client and self._paired_client.url != client.url:
                self._last_test = None
            if kind in ("connected","paired"):
                if kind=="paired":
                    try:
                        self._saved_pair={"id":info["id"],"name":info["name"],"url":client.url,"secret":lan.protect(client.key)}
                    except Exception:
                        self._saved_pair={}
                        self.report("系统凭据存储不可用，本次配对仅当前会话有效。")
                elif self._saved_pair:
                    self._saved_pair["url"]=client.url
                self.key.set("")
                self.url.set(client.url)
                self._paired_client=client
                self.save_settings()
            elif kind=="manual":
                self._paired_client=client
            if kind=="connected":
                self._known_hosts=[info]
                self.host_choices.configure(values=[f"{info['name']}  ·  {client.url[7:]}"])
                self.host_choices.current(0)
            self._paired_client=client
            self._on_worker_status(st)
            self.network_note.set(f"已连接  {info['name']}  ·  {client.url}  ·  "+("正在参与队列" if self.worker_active() or kind=="participate" else "仅查看，点「参与渲染」才领任务"))
            self._net_retry=time.monotonic()+5
            if kind=="participate":
                self.start_worker(client,self.worker_engine.get().strip())

    def check_link(self, join=False):
        url=self.url.get().strip().rstrip("/")
        code=self.key.get().strip()
        paired=self._paired_client
        saved=dict(self._saved_pair)
        if not url:
            return self.network_note.set("请先选择主机或填写地址")
        def check():
            if code:
                client=Client(url,code)
                status=client.json("/api/status",timeout=4)
                return ("participate" if join else "manual"),({"name":"手动配对"},client,status)
            if saved and saved.get("url")==url:
                return ("participate" if join else "connected"),lan.connect_saved(saved,url)
            if paired and paired.url==url:
                return ("participate" if join else "manual"),({"name":"已配对主机"},paired,paired.json("/api/status",timeout=3))
            info=lan.identify(url)
            raise ValueError(f"{info['name']} v{info['version']} 可达，请点「双机确认配对」或手动输入配对码。")
        self.net_job("正在检查地址、主机服务和配对状态…",check)

    def idle_connection(self):
        if (self._role!="worker" or self.link_busy or self._link_wait or self.worker_active() or self.server or self.busy
                or time.monotonic()<self._net_retry):
            return
        if self._paired_client and self._paired_client.url==self.url.get().strip().rstrip("/"):
            return
        if self._saved_pair and not self.key.get().strip() and self.url.get().rstrip("/")==self._saved_pair.get("url"):
            self.find_hosts(automatic=True)
        elif not self._known_hosts and self._auto_offer and not self.key.get().strip() and not self._paired_client:
            self.find_hosts(automatic=True)
