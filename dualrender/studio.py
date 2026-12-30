"""Host review workbench. Original render controllers remain the source of truth."""
from pathlib import Path
import queue
import time
import tkinter as tk
from tkinter import ttk,messagebox
from PIL import ImageTk
from . import VERSION,timeline,studio_theme as theme
from .delivery import tr
COLORS={'done':theme.GREEN,'pending':'#555961','leased':theme.ACCENT,'failed':theme.RED}
LABELS={'idle':('Idle','空闲'),'setup':('Preparing / loading','准备 / 加载'),'render':('Rendering','渲染中'),'sampling':('Sampling','采样中'),'denoise':('Denoising','降噪'),'composite':('Compositing','合成'),'write':('Writing image','写入图片'),'transfer':('Returning image','回传图片')}
def phase(value):
    return tr(*LABELS.get(value,('No measured progress','没有可测进度')))
def duration(s):
    if s is None:return '—'
    try:
        x=max(0,int(s))
        return f'{x//3600:d}:{x//60%60:02d}:{x%60:02d}'
    except (ValueError,TypeError,OverflowError):return '—'
def label(parent,text='',var=None,**kw):
    options=dict(bg=theme.PANEL,fg=theme.TEXT,font=('Segoe UI',10),anchor='w')
    options.update(kw)
    if var is not None:options['textvariable']=var
    return tk.Label(parent,text=text,**options)
def frame(parent,bg=theme.PANEL,**kw):return tk.Frame(parent,bg=bg,**kw)
def btn(parent,en,zh,command,accent=False,side='left',**kw):
    b=ttk.Button(parent,text=tr(en,zh),command=command,style='DRAccent.TButton' if accent else 'DR.TButton',width=0,**kw)
    b.pack(side=side,padx=2,pady=2)
    return b
class Studio(tk.Frame):
    def __init__(self,a):
        super().__init__(a,bg=theme.BG)
        self.app=a
        theme.configure(a)
        theme.dark_title(a)
        self.data=timeline.Timeline.empty()
        self.index=None;self.pin=None;self.compare=False
        self.follow=True;self.playing=False;self.loop=tk.BooleanVar(value=True)
        self.zoom=False;self.pan=(.5,.5);self.drag=None
        self.loader=timeline.Loader()
        self.requested=None;self.settled=True;self.photo=None;self.last_size=(0,0)
        self._update_timer=None;self._play_timer=None;self._shown=False;self._last_snapshot=0;self._last_device=None;self._job=''
        self.header=tk.StringVar(value=tr('No active job','无活动任务'))
        self.note=tk.StringVar(value=tr('Connect or prepare a project in the wizard.','在项目向导中连接设备并准备工程。'))
        self.frametext=tk.StringVar(value='—')
        self.inspect=tk.StringVar(value=tr('No device selected','未选择设备'))
        self.logtext=''
        # Compact transport/header, no marketing cards.
        bar=frame(self,theme.BG,height=38);bar.pack(fill='x')
        label(bar,'DUALRENDER   /   '+VERSION,bg=theme.BG,font=('Segoe UI',11,'bold')).pack(side='left',padx=10)
        btn(bar,'Project wizard','项目向导',self.wizard,True)
        btn(bar,'Classic controls','专业控制',self.legacy)
        btn(bar,'Queue','队列',a.show_queue)
        btn(bar,'Results','成品',a.open_results)
        btn(bar,'Roles','角色',self.home,side='right')
        self.stats=label(self,var=self.header,bg=theme.DARK,font=('Segoe UI',11,'bold'),padx=10,pady=7)
        self.stats.pack(fill='x')
        self.panes=tk.PanedWindow(self,orient='horizontal',bg=theme.LINE,bd=0,sashwidth=5,sashrelief='flat',showhandle=False)
        self.panes.pack(fill='both',expand=True,padx=3,pady=(3,0))
        self.left=frame(self.panes);self.center=frame(self.panes,theme.DARK);self.right=frame(self.panes)
        self.panes.add(self.left,width=216,minsize=155,stretch='never')
        self.panes.add(self.center,width=650,minsize=300,stretch='always')
        self.panes.add(self.right,width=310,minsize=205,stretch='never')
        self.left_on=self.right_on=True
        heading=frame(self.left);heading.pack(fill='x')
        label(heading,tr('PROJECT','工程'),font=('Segoe UI',11,'bold')).pack(side='left',padx=8,pady=7)
        btn(heading,'Hide','收起',self.toggle_left,side='right')
        for en,zh,var in [('Workspace','工作目录',a.workspace_root),('Blender file','Blender 工程',a.model),('Blender engine','渲染内核',a.blender),('Output','输出目录',a.output_root)]:
            label(self.left,tr(en,zh),fg=theme.MUTED).pack(fill='x',padx=9,pady=(11,2))
            ttk.Entry(self.left,textvariable=var,state='readonly',style='DR.TEntry').pack(fill='x',padx=8)
        actions=frame(self.left);actions.pack(fill='x',pady=8,padx=5)
        btn(actions,'Workspace','目录',a.choose_workspace)
        btn(actions,'Open','打开',a.open_workspace)
        def left_action(en,zh,fn,accent=False):
            b=ttk.Button(self.left,text=tr(en,zh),command=fn,style='DRAccent.TButton' if accent else 'DR.TButton')
            b.pack(fill='x',padx=8,pady=3)
        left_action('Import and setup','导入 / 项目向导',self.wizard,True)
        left_action('Deploy worker','部署副机 / 试帧',self.wizard)
        left_action('Host also renders','主机也参与',a.local_worker)
        left_action('Start / resume','开始 / 继续',lambda:a.host_mode('running'),True)
        left_action('Pause dispatch','暂停派发',lambda:a.host_mode('paused'))
        left_action('Advanced project settings','高级参数',self.legacy)
        left_action('Diagnostics','设备诊断',a.diagnostics_window)
        # Center image/view transport
        top=frame(self.center);top.pack(fill='x')
        self.left_btn=btn(top,'Project','工程',self.toggle_left)
        self.right_btn=btn(top,'Devices','设备',self.toggle_right)
        label(top,var=self.frametext,font=('Segoe UI',10,'bold')).pack(side='left',fill='x',expand=True,padx=6)
        btn(top,'Follow','跟随最新',self.follow_latest,side='right')
        self.canvas=tk.Canvas(self.center,bg=theme.DARK,bd=0,highlightthickness=0)
        self.canvas.pack(fill='both',expand=True)
        self.canvas.bind('<Configure>',self.resize)
        self.canvas.bind('<ButtonPress-1>',self.pan_start)
        self.canvas.bind('<B1-Motion>',self.pan_move)
        controls=frame(self.center);controls.pack(fill='x')
        self.playbtn=btn(controls,'Play','播放',self.toggle_play,True)
        btn(controls,'‹','‹',lambda:self.step(-1))
        btn(controls,'›','›',lambda:self.step(1))
        ttk.Checkbutton(controls,text=tr('Loop','循环'),variable=self.loop,style='DR.TCheckbutton').pack(side='left',padx=3)
        btn(controls,'Mark A','标记 A',self.mark_a)
        btn(controls,'A/B','A/B',self.toggle_ab)
        self.zoombtn=btn(controls,'1:1','1:1',self.toggle_zoom)
        btn(controls,'Fit','适应',self.fit)
        self.jump=tk.StringVar()
        self.legend=label(self.center,tr('Progress · green complete  |  blue assigned  |  gray pending  |  red failed','总进度 · 绿色完成  |  蓝色已派发  |  灰色待处理  |  红色失败'),fg=theme.MUTED,font=('Segoe UI',9))
        self.legend.pack(fill='x',padx=5,pady=(3,0))
        self.total=tk.Canvas(self.center,height=17,bg=theme.BG,highlightthickness=0)
        self.total.pack(fill='x',padx=5)
        review=frame(self.center);review.pack(fill='x')
        label(review,tr('Frame review · drag to scrub   /   plays completed PNGs only','审片时间轴 · 拖动跳转  /  仅播放已完成 PNG'),fg=theme.MUTED,font=('Segoe UI',9)).pack(side='left',fill='x',expand=True,padx=5,pady=(4,0))
        ttk.Entry(review,textvariable=self.jump,width=7,style='DR.TEntry').pack(side='right',padx=3)
        btn(review,'Frame ID','跳帧',self.jump_to,side='right')
        self.scrub=tk.Canvas(self.center,height=30,bg=theme.BG,highlightthickness=0,cursor='crosshair')
        self.scrub.pack(fill='x',padx=5,pady=(0,4))
        for c in (self.total,self.scrub):c.bind('<Configure>',lambda e:self.draw_tracks())
        self.scrub.bind('<Button-1>',self.scrub_to);self.scrub.bind('<B1-Motion>',self.scrub_to)
        # Right equipment pane
        h=frame(self.right);h.pack(fill='x')
        label(h,tr('DEVICES','设备监控'),font=('Segoe UI',11,'bold')).pack(side='left',padx=8,pady=7)
        btn(h,'Hide','收起',self.toggle_right,side='right')
        self.devices=ttk.Treeview(self.right,columns=('node','state','frame'),show='headings',height=7,style='DR.Treeview',selectmode='browse')
        for key,en,zh,width in [('node','Computer','计算机',118),('state','Link','连接',67),('frame','Frame','当前帧',80)]:
            self.devices.heading(key,text=tr(en,zh));self.devices.column(key,width=width,minwidth=55,stretch=True)
        self.devices.pack(fill='x',padx=5,pady=3)
        self.devices.bind('<<TreeviewSelect>>',lambda e:self.device_detail())
        self.device_info=label(self.right,var=self.inspect,wraplength=275,justify='left',anchor='nw',padx=8,pady=8)
        self.device_info.pack(fill='x')
        self.samplebar=ttk.Progressbar(self.right,maximum=100,style='DR.Horizontal.TProgressbar')
        self.samplebar.pack(fill='x',padx=9,pady=5)
        self.sample_label=label(self.right,tr('Only measured sample progress is shown.','仅显示可测的真实采样进度。'),fg=theme.MUTED,wraplength=275,font=('Segoe UI',9))
        self.sample_label.pack(fill='x',padx=8)
        self.right.bind('<Configure>',lambda e:self.device_info.configure(wraplength=max(120,e.width-18)))
        # Bottom: compact, collapsible live queue and errors
        strip=frame(self,theme.BG);strip.pack(fill='x')
        btn(strip,'Queue / log','队列 / 日志',self.toggle_bottom)
        label(strip,var=self.note,bg=theme.BG,fg=theme.MUTED).pack(side='left',fill='x',expand=True,padx=8)
        self.bottom=frame(self);self.bottom.pack(fill='x',padx=3,pady=(0,3))
        self.errors=tk.Listbox(self.bottom,height=4,bg=theme.DARK,fg=theme.TEXT,selectbackground=theme.RED,bd=0,highlightthickness=1,highlightbackground=theme.LINE,font=('Segoe UI',9))
        self.errors.pack(side='left',fill='y',padx=(4,0),pady=3)
        self.errors.bind('<<ListboxSelect>>',self.error_select)
        self.errorids=[]
        eb=frame(self.bottom);eb.pack(side='left',fill='y',padx=3)
        ttk.Button(eb,text=tr('Retry selected','重试选中'),command=self.retry,style='DR.TButton').pack(fill='x',pady=2)
        ttk.Button(eb,text=tr('Details','失败详情'),command=a.show_failures,style='DR.TButton').pack(fill='x',pady=2)
        self.log=tk.Text(self.bottom,height=4,bg=theme.DARK,fg=theme.MUTED,bd=0,highlightthickness=1,highlightbackground=theme.LINE,wrap='none',font=('Consolas',9),state='disabled')
        self.log.pack(side='left',fill='both',expand=True,padx=(3,4),pady=3)
        self.bottom_on=True
        self.device_rows={}
    def show(self):
        if self.app._role!='host':return
        self.place(x=0,y=0,relwidth=1,relheight=1);self.lift()
        if not self._shown:
            self._shown=True
            self.update_tick()
    def hide(self):
        for timer in (self._update_timer,self._play_timer):
            if timer is not None:self.after_cancel(timer)
        self._update_timer=self._play_timer=None
        self.playing=False;self._shown=False
        self.place_forget()
    def close(self):
        self.hide();self.loader.close()
    def wizard(self):self.app.open_wizard()
    def legacy(self):
        self.hide();self.app.display_mode(True)
    def home(self):
        self.app.role_home()
        if not self.app._role:self.hide()
    def toggle_left(self):
        if self.left_on:self.panes.forget(self.left)
        else:self.panes.add(self.left,before=self.center,width=216,minsize=155,stretch='never')
        self.left_on=not self.left_on
    def toggle_right(self):
        if self.right_on:self.panes.forget(self.right)
        else:self.panes.add(self.right,width=310,minsize=205,stretch='never')
        self.right_on=not self.right_on
    def toggle_bottom(self):
        if self.bottom_on:self.bottom.pack_forget()
        else:self.bottom.pack(fill='x',padx=3,pady=(0,3))
        self.bottom_on=not self.bottom_on
    def draw_tracks(self):
        rows=self.data.frames
        for c in (self.total,self.scrub):
            c.delete('all');w=max(1,c.winfo_width());h=max(1,c.winfo_height())
            band=h if c is self.total else max(8,h-12)
            for x,y,state in timeline.bins(rows,w):
                c.create_rectangle(x,0,y,band,fill=COLORS.get(state,COLORS['pending']),outline='')
            if rows and c is self.scrub and w>180:
                ticks=min(5,max(2,w//130),len(rows))
                for j in range(ticks):
                    i=round(j*(len(rows)-1)/max(1,ticks-1));x=(i+.5)*w/len(rows)
                    c.create_line(x,band,x,band+3,fill=theme.MUTED)
                    c.create_text(max(14,min(w-14,x)),band+7,text=rows[i].label.split(' / ')[0],fill=theme.MUTED,font=('Segoe UI',8))
            if not rows:c.create_text(w/2,h/2,text=tr('No frames','无帧'),fill=theme.MUTED)
        if rows and self.index is not None:
            w=max(1,self.scrub.winfo_width());h=self.scrub.winfo_height();x=(self.index+.5)*w/len(rows)
            self.scrub.create_line(x,0,x,h,fill='white',width=2)
            self.scrub.create_polygon(x-5,0,x+5,0,x,7,fill='white',outline='')
    def update_data(self,new):
        changed_job=new.job!=self.data.job
        old=self.data
        fid=old.frames[self.index].fid if self.index is not None and self.index<len(old.frames) else None
        self.data=new
        if changed_job:
            self.pin=None;self.compare=False;self.follow=True;self.playing=False;self.zoom=False;self.pan=(.5,.5)
            self.requested=None;self.photo=None;self.loader.clear();self.index=None
        if new.frames:
            done=[i for i,r in enumerate(new.frames) if r.state=='done']
            if self.follow:
                latest=getattr(new,'latest',None)
                if latest is not None:
                    idx=next((i for i,r in enumerate(new.frames) if r.fid==latest and r.state=='done'),None)
                else:idx=None
                if idx is None:idx=done[-1] if done else 0
            else:
                idx=next((i for i,r in enumerate(new.frames) if r.fid==fid),min(self.index or 0,len(new.frames)-1))
            self.index=idx
        else:self.index=None
        if new!=old:self.draw_tracks()
        self.request_frame()
    def _selected(self):
        i=self.pin if self.compare else self.index
        if i is None or not 0<=i<len(self.data.frames):return None
        return self.data.frames[i]
    def _blank(self,message):
        self.photo=None;self.canvas.delete('all')
        w=max(1,self.canvas.winfo_width());h=max(1,self.canvas.winfo_height())
        self.canvas.create_text(w/2,h/2,text=message,fill=theme.MUTED,width=max(120,w-20),justify='center',font=('Segoe UI',12))
    def request_frame(self):
        row=self._selected()
        if row is None:
            if self.requested is not None:self.loader.clear()
            self.requested=None;self.settled=True
            self.frametext.set(tr('No frame','无画面'))
            self._blank(tr('Import a project and render a test frame.','导入工程并试渲染一帧。'));return
        labeltext=f'{row.label} · ID {row.fid}'+('  [A]' if self.compare else '')
        if row.state!='done':
            self.loader.clear();self.requested=None;self.settled=True
            self.frametext.set(labeltext)
            self._blank(tr('Frame not received / verified','此帧尚未回传并校验')+' · '+tr(*{'failed':('Failed','失败'),'leased':('Assigned','已派发'),'pending':('Pending','待分配')}.get(row.state,('Pending','待分配'))))
            return
        viewport=(max(32,self.canvas.winfo_width()),max(32,self.canvas.winfo_height()))
        req=timeline.Request(self.data.job,row.fid,self.data.folder/f'{row.fid:06d}.png',row.digest,viewport,self.zoom,self.pan)
        if req==self.requested:return
        self.requested=req;self.settled=False;self.frametext.set(labeltext)
        self._blank(tr('Loading verified frame…','读取已校验图片…'))
        self.loader.request(req)
    def load_results(self):
        while True:
            try:req,value=self.loader.results.get_nowait()
            except queue.Empty:break
            if req!=self.requested:continue
            self.settled=True
            im,error,original=value
            if error:
                self._blank(tr('Preview unavailable','预览不可用')+'\n'+error);continue
            self.photo=ImageTk.PhotoImage(im,master=self.canvas)
            self.canvas.delete('all')
            self.canvas.create_image(self.canvas.winfo_width()/2,self.canvas.winfo_height()/2,image=self.photo)
            row=self._selected()
            if row:self.frametext.set(f'{row.label} · {original[0]} × {original[1]}'+('  [A]' if self.compare else '')+('  1:1' if self.zoom else ''))
    def resize(self,e):
        self.request_frame()
    def scrub_to(self,e):
        i=timeline.choose_index(self.data.frames,e.x,self.scrub.winfo_width())
        if i is not None:self.select(i)
    def select(self,i):
        if 0<=i<len(self.data.frames):
            self.follow=False;self.playing=False;self.compare=False;self.index=i;self.pan=(.5,.5)
            self.draw_tracks();self.request_frame()
    def step(self,delta):
        if self.index is not None:self.select(max(0,min(len(self.data.frames)-1,self.index+delta)))
    def jump_to(self):
        try:fid=int(self.jump.get().strip().lstrip('#'))
        except ValueError:return
        idx=next((i for i,r in enumerate(self.data.frames) if r.fid==fid),None)
        if idx is not None:self.select(idx)
    def follow_latest(self):
        self.follow=True;self.playing=False;self.compare=False;self.update_data(timeline.snapshot(self.app.c))
    def toggle_play(self):
        if self.playing:
            self.playing=False
            if self._play_timer is not None:self.after_cancel(self._play_timer);self._play_timer=None
            return
        if self._play_timer is not None:self.after_cancel(self._play_timer);self._play_timer=None
        if not any(r.state=='done' for r in self.data.frames):return
        self.follow=False;self.compare=False;self.playing=True
        if self.index is None or self.data.frames[self.index].state!='done':
            self.index=next(i for i,r in enumerate(self.data.frames) if r.state=='done')
        self.draw_tracks();self.request_frame()
        self._play_tick()
    def _play_tick(self):
        self._play_timer=None
        if not self._shown or not self.playing:return
        if self.settled:
            nxt=timeline.next_done(self.data.frames,self.index or 0,loop=self.loop.get())
            if nxt is None:self.playing=False;return
            self.index=nxt;self.draw_tracks();self.request_frame()
        self._play_timer=self.after(max(20,int(1000/max(1,self.data.fps))),self._play_tick)
    def mark_a(self):
        row=self._selected()
        if row and row.state=='done':
            self.pin=self.index
            self.note.set(tr('Reference A pinned. Select another frame and toggle A/B.','已标记参考 A，选择另一帧后点击 A/B。'))
    def toggle_ab(self):
        if self.pin is not None:self.playing=False;self.compare=not self.compare;self.request_frame()
    def toggle_zoom(self):
        self.zoom=not self.zoom;self.pan=(.5,.5);self.request_frame()
    def fit(self):
        self.zoom=False;self.pan=(.5,.5);self.request_frame()
    def pan_start(self,e):
        self.drag=(e.x,e.y,self.pan)
    def pan_move(self,e):
        if not self.zoom or not self.drag:return
        x,y,old=self.drag
        w=max(1,self.canvas.winfo_width());h=max(1,self.canvas.winfo_height())
        self.pan=(max(0,min(1,old[0]+(x-e.x)/w*.5)),max(0,min(1,old[1]+(y-e.y)/h*.5)))
        self.request_frame()
    def update_devices(self,s):
        rows={w['node']:w for w in s.get('workers',[])}
        for node in s.get('viewers',[]):
            if node not in rows:rows[node]=dict(node=node,name=node,online=True,detail=tr('View only','仅查看'))
        selected=self.devices.selection()
        self.device_rows=rows
        for iid in self.devices.get_children():
            if iid not in rows:self.devices.delete(iid)
        for node,w in rows.items():
            p=w.get('progress') or {}
            values=(w.get('name',node),tr('On','在线') if w.get('online') else tr('Off','离线'),p.get('fid','—'))
            if self.devices.exists(node):self.devices.item(node,values=values)
            else:self.devices.insert('','end',iid=node,values=values)
        if not selected and rows:self.devices.selection_set(next(iter(rows)))
        self.device_detail()
    def device_detail(self):
        selected=self.devices.selection()
        w=self.device_rows.get(selected[0],{}) if selected else {}
        p=w.get('progress') or {};hw=w.get('hardware') or {}
        self.samplebar['value']=0
        if not w:self.inspect.set(tr('No connected devices','暂无连接设备'));return
        n,t=p.get('sample'),p.get('total')
        sampling=bool(type(n) is int and type(t) is int and t>0 and 0<=n<=t)
        if sampling:self.samplebar['value']=n/t*100
        self.sample_label.configure(text=tr('Sample progress (not frame percentage)','采样进度（非整帧百分比）') if sampling else tr('No measured sample percentage','暂无可测采样百分比'))
        self.inspect.set(f"{w.get('name','—')}\n{hw.get('gpu','—')}\nVRAM  {hw.get('vram','—')}\n"+
                         tr('Frame  ','当前帧  ')+str(p.get('fid','—'))+'  '+phase(p.get('phase'))+
                         ((f'  {n}/{t}') if sampling else '')+'\n'+tr('Elapsed  ','单帧耗时  ')+duration(p.get('elapsed'))+
                         '\n'+tr('Batch  ','本批  ')+str(w.get('assigned','—'))+'  '+tr('Average  ','平均  ')+(f"{w['avg_sec']:.1f}s" if w.get('avg_sec') is not None else '—')+
                         '\n'+tr('Transfer  ','传输  ')+(p.get('transfer') or '—')+'\n'+str(w.get('detail',''))[:160])
    def update_errors(self,s):
        errors=s.get('failed_frames',[])
        ids=[f['id'] for f in errors]
        if ids!=self.errorids:
            self.errorids=ids;self.errors.delete(0,'end')
            for f in errors:self.errors.insert('end',f"#{f['id']} · "+tr('failed attempts','失败次数')+f" {f['tries']}")
    def error_select(self,e=None):
        sel=self.errors.curselection()
        if sel:
            fid=self.errorids[sel[0]]
            i=next((i for i,r in enumerate(self.data.frames) if r.fid==fid),None)
            if i is not None:self.select(i)
    def retry(self):
        sel=self.errors.curselection()
        if not sel or not self.app.c:return
        fid=self.errorids[sel[0]]
        co=self.app.c
        if not co.state or co.state.get('job')!=self.data.job:return
        if not messagebox.askyesno('DualRender',tr(f'Requeue failed frame {fid}?',f'重新派发失败帧 {fid}？'),parent=self,default='no'):return
        co.retry_failed(fid)
        self.app.report(tr(f'Frame {fid} returned to queue',f'帧 {fid} 已返回队列'))
    def update_tick(self):
        self._update_timer=None
        if not self._shown or self.app.closing:return
        self.load_results()
        now=time.monotonic()
        if now-self._last_snapshot>=1.3:
            self._last_snapshot=now
            try:self.update_data(timeline.snapshot(self.app.c))
            except (OSError,ValueError):pass
            s=self.app._last_status or {}
            total=s.get('total',0);done=s.get('done',0)
            rate=s.get('rate',0)
            self.header.set(f"{s.get('title') or tr('No active job','无活动任务')}    |    {done}/{total}  ({100*done/max(1,total):.1f}%)    |    "+tr('Rate ','速度 ')+(f'{rate*60:.2f} '+tr('frames/min','帧/分') if rate else '—')+'    |    '+tr('ETA ','预计剩余 ')+duration(s.get('eta'))+'    |    '+tr('Failed ','失败 ')+str(s.get('failed',0)))
            self.note.set(tr('Queue ','队列 ')+str(s.get('queued',0))+'    '+self.app.status.get()[:165])
            if s!=self._last_device:
                self._last_device=s;self.update_devices(s);self.update_errors(s)
            log=self.app.log.get('end-5l','end-1c')
            if log!=self.logtext:
                self.logtext=log;self.log.configure(state='normal');self.log.delete('1.0','end');self.log.insert('end',log);self.log.configure(state='disabled');self.log.see('end')
        self.playbtn.configure(text=tr('Pause','暂停') if self.playing else tr('Play','播放'))
        self._update_timer=self.after(30 if self.playing else 120,self.update_tick)
def attach(app):
    theme.configure(app)
    view=app._studio=Studio(app)
    app.show_studio=view.show
    app.show_legacy=view.legacy
    # Use the original role state machine, with a restrained dark entry display.
    welcome=frame(app.entry_page,theme.BG)
    welcome.place(x=0,y=0,relwidth=1,relheight=1);welcome.lift()
    group=frame(welcome,theme.PANEL,padx=28,pady=20)
    group.place(relx=.5,rely=.45,anchor='center')
    label(group,'DUALRENDER  /  '+VERSION,font=('Segoe UI',20,'bold')).pack(anchor='w')
    label(group,tr('Local Blender rendering workstation','Blender 局域网渲染工作台'),fg=theme.MUTED,font=('Segoe UI',11)).pack(anchor='w',pady=(4,16))
    label(group,tr('Workspace on a data drive','非系统盘工作目录'),fg=theme.MUTED).pack(anchor='w')
    ttk.Entry(group,textvariable=app.workspace_root,width=54,state='readonly',style='DR.TEntry').pack(fill='x',pady=5)
    row=frame(group);row.pack(fill='x')
    btn(row,'Workspace','选择目录',app.choose_workspace);btn(row,'Open','打开',app.open_workspace)
    def host():
        app.choose_role(0);view.show()
    ttk.Button(group,text=tr('Host workstation','主机工作台'),command=host,style='DRAccent.TButton').pack(fill='x',pady=(16,4))
    ttk.Button(group,text=tr('Full worker controls','完整副机控制'),command=lambda:app.choose_role(1),style='DR.TButton').pack(fill='x',pady=3)
    row=frame(group);row.pack(fill='x',pady=(8,0))
    btn(row,'Check updates','检查更新',lambda:__import__('dualrender.updates',fromlist=['check']).check(app,True))
    btn(row,'Local rehearsal','本地模拟',app.rehearse)
    ttk.Button(app.header_role.master,text=tr('Workstation','工作台'),command=view.show,style='DR.TButton').pack(side='right',padx=3)
