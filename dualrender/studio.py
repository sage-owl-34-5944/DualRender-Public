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
from . import scene, wizard, deploy, updates
from .tasks import background
from tkinter import filedialog
from collections import deque
from PIL import Image
import threading
import shutil
import math

BAR='#25262a'; PANEL='#202125'; DARK='#101113'; FIELD='#36383d'
EDGE='#101114'; FG='#dedfe2'; DIM='#adb0b6'; BLUE='#507499'
AMBER='#f0a233'; GREEN='#79bf81'; RED='#d77762'
FONT=('Microsoft YaHei UI',9); SMALL=('Microsoft YaHei UI',8); NUM=('Consolas',10)
GLYPH=('Segoe MDL2 Assets',11)
def fit_label(widget,value,width,font=SMALL):
    """Truncate only if the actual glyphs overflow this canvas column."""
    def pixels(s):
        return int(widget.tk.call('font','measure',font,'-displayof',widget._w,s))
    if pixels(value)<=width:return value
    lo,hi=0,len(value)
    while lo<hi:
        mid=(lo+hi+1)//2
        if pixels(value[:mid]+'…')<=width:lo=mid
        else:hi=mid-1
    return value[:lo]+'…'

def pane(parent,color=PANEL,**kw):
    return tk.Frame(parent,bg=color,bd=0,highlightthickness=0,**kw)
def txt(parent,value='',color=FG,font=FONT,**kw):
    options=dict(font=font,bg=parent['bg'],fg=color,bd=0,padx=0,pady=0,anchor='w')
    options.update(kw)
    if isinstance(value,tk.Variable):options['textvariable']=value
    else:options['text']=value
    return tk.Label(parent,**options)
def key(p,text,fn,side='left',bg=None,fg=FG,font=FONT,**kw):
    b=tk.Button(p,text=text,font=font,command=fn,bg=bg or p['bg'],fg=fg,bd=0,
        relief='flat',highlightthickness=0,activebackground='#47494f',activeforeground='white',
        disabledforeground='#75787c',padx=6,pady=2,takefocus=True,**kw)
    b.pack(side=side,padx=1,pady=1)
    b.bind('<Enter>',lambda e:b.configure(bg='#44474d'))
    b.bind('<Leave>',lambda e:b.configure(bg=bg or p['bg']))
    return b
def ico(p,glyph,fn,tip,side='left',color=FG):
    b=key(p,glyph,fn,side,fg=color,font=GLYPH)
    def show(e):
        if not b.winfo_exists():return
        t=b.tip=tk.Toplevel(b)
        t.overrideredirect(True);t.attributes('-topmost',True)
        tk.Label(t,text=tip,bg='#121315',fg=FG,font=FONT,padx=7,pady=4).pack()
        t.geometry('+%d+%d'%(b.winfo_rootx(),b.winfo_rooty()+b.winfo_height()+4))
    def hide(e):
        if getattr(b,'pending',None):b.after_cancel(b.pending);b.pending=None
        if getattr(b,'tip',None):b.tip.destroy();b.tip=None
    b.bind('<Enter>',lambda e:setattr(b,'pending',b.after(520,lambda:show(e))),add='+')
    for ev in ['<Leave>','<Button-1>','<Unmap>']:b.bind(ev,hide,add='+')
    return b
def row(p,bg=None,pad=0):
    r=pane(p,bg or p['bg']);r.pack(fill='x',padx=pad);return r
def section(p,title):
    line=row(p,'#303136')
    txt(line,title,font=('Microsoft YaHei UI',9,'bold')).pack(side='left',padx=8,pady=4)
    return line
def source_rows(data,local):
    # A gap stays a gap. Never paint one device's work on another device's track.
    return [tuple(f.state if f.owner and (f.owner==local)==host else
        ('failed' if not f.owner and f.state=='failed' else 'pending') for f in data.frames) for host in (True,False)]
def clip_indices(data,index,count):
    n=len(data.frames)
    if not n:return []
    center=min(n-1,max(0,index or 0))
    start=max(0,min(n-count,center-count//2))
    return list(range(start,min(start+count,n)))
def state_bins(items,width):
    if not items:return []
    n=len(items);count=min(n,max(1,width));priority={'failed':4,'leased':3,'pending':2,'done':1}
    out=[]
    for i in range(count):
        state=max(items[i*n//count:(i+1)*n//count],key=priority.get)
        x=round(i*width/count);y=round((i+1)*width/count)
        if out and out[-1][2]==state:out[-1]=(out[-1][0],y,state)
        else:out.append((x,y,state))
    return out

class Thumbnails:
    """One low-priority serial reader with at most one visible strip pending."""
    def __init__(self):
        self.queue=queue.Queue(1);self.out=queue.Queue(32)
        self.loader=timeline.Loader(max_bytes=8<<20)
        self.generation=0;self.closed=False
        threading.Thread(target=self.run,daemon=True).start()
    def request(self,items):
        self.generation+=1
        try:self.queue.get_nowait()
        except queue.Empty:pass
        self.queue.put_nowait((self.generation,items))
    def run(self):
        while not self.closed:
            g,items=self.queue.get()
            for req in items:
                if self.closed or g!=self.generation:break
                try:im=self.loader.load(req)[0]
                except Exception:im=None
                if g==self.generation and not self.closed:
                    try:self.out.put_nowait((g,req,im))
                    except queue.Full:break
    def close(self):
        self.closed=True;self.request([]);self.loader.close()

class Meter:
    def __init__(self,parent,host):
        self.host=host;self.color=GREEN if host else '#6da8df'
        self.widget=pane(parent)
        h=row(self.widget,BAR)
        txt(h,'\ue7f4',font=GLYPH).pack(side='left',padx=(10,5),pady=5)
        self.title=txt(h,tr('Host','主机') if host else tr('Worker','副机'))
        self.state=txt(h,color=DIM)
        self.state.pack(side='right',padx=7)
        self.title.pack(side='left',fill='x',expand=True)
        main=pane(self.widget);main.pack(fill='both',expand=True,padx=9,pady=(3,4))
        main.columnconfigure(0,weight=46,uniform='x');main.columnconfigure(1,weight=54,uniform='x')
        main.rowconfigure(0,weight=1)
        stats=pane(main);stats.grid(row=0,column=0,sticky='nsew',padx=(0,8))
        self.values=[]
        for i,name in enumerate([tr('Frame','当前帧'),tr('Samples','采样'),tr('VRAM','显存'),tr('Elapsed','单帧耗时'),tr('Transfer','传输')]):
            stats.rowconfigure(i,weight=1,uniform='stat')
            txt(stats,name,DIM,SMALL).grid(row=i,column=0,sticky='w')
            v=txt(stats,'—',FG,NUM,anchor='e',width=1)
            stats.columnconfigure(1,weight=1);v.grid(row=i,column=1,sticky='ew')
            self.values.append(v)
        self.main=main;self.stats=stats
        self.chart=pane(main);self.chart.grid(row=0,column=1,sticky='nsew')
        h=row(self.chart)
        txt(h,tr('GPU utilization','GPU 利用率'),font=SMALL).pack(side='left')
        self.value=txt(h,'—',self.color,NUM);self.value.pack(side='right')
        self.canvas=tk.Canvas(self.chart,bg='#17191b',bd=0,highlightthickness=0)
        self.canvas.pack(fill='both',expand=True,pady=(3,0))
        self.history=deque(maxlen=70);self.last=None;self.chart_on=True
        self.canvas.bind('<Configure>',lambda e:self.draw())
        self.update({},None)
    def show_chart(self,show):
        show=bool(show)
        if show==self.chart_on and (self.chart.winfo_ismapped() if show else not self.chart.winfo_ismapped()):
            return
        self.chart_on=show
        if show:
            self.main.columnconfigure(0,weight=46,uniform='x')
            self.main.columnconfigure(1,weight=54,uniform='x')
            self.chart.grid(row=0,column=1,sticky='nsew')
        else:
            self.chart.grid_remove()
            self.main.columnconfigure(0,weight=1,uniform='')
            self.main.columnconfigure(1,weight=0,uniform='')
    def update(self,w,device):
        hw=w.get('hardware') or device or {}
        gpu=hw.get('gpu','').replace('NVIDIA GeForce ','').replace(' Laptop GPU','')
        self.title.config(text=((tr('Host','主机') if self.host else tr('Worker','副机'))+'   '+(gpu or w.get('name',''))))
        active=w.get('online',False)
        self.state.config(text='●  '+(tr('Online','在线') if active else tr('Idle','未接单') if self.host else tr('Offline','离线')),fg=GREEN if active else DIM)
        p=w.get('progress',{}) if active else {}
        p=p or {};t=p.get('total');n=p.get('sample')
        vals=[str(p.get('fid') or '—'),str(n)+' / '+str(t) if t and n is not None else phase(p['phase']) if p.get('phase') else '—',
              hw.get('vram','—').replace(' GiB','G'), duration(p.get('elapsed')) if p else '—',p.get('transfer') or '—']
        for lbl,val in zip(self.values,vals):lbl.config(text=val)
        name=w.get('node')
        if self.last!=name:self.history.clear();self.last=name
        u=hw.get('util') if active else None
        reading=type(u)==int and 0<=u<=100
        now=time.monotonic()
        if not self.history or now-self.history[-1][0]>=.8:
            self.history.append((now,u if reading else None))
        self.value.config(text=f'{u}%' if reading else '—')
        self.show_chart(reading)
        if reading:self.draw()
    def draw(self):
        if not self.chart_on:return
        c=self.canvas;w=c.winfo_width();h=c.winfo_height()-16
        if min(w,h)<12:return
        c.delete('all')
        for j in range(5):
            y=1+(h-2)*j/4
            c.create_line(0,y,w,y,fill='#303437')
        for j in range(7):
            x=(w-1)*j/6;c.create_line(x,0,x,h,fill='#303437')
            if j%2==0:c.create_text(x,h+9,anchor='w' if j==0 else 'e' if j==6 else 'center',text=str(-60+j*10)+'s',fill=DIM,font=('Consolas',8))
        prev=None;now=time.monotonic()
        for ts,val in self.history:
            if val is None or now-ts>60:prev=None;continue
            x=w-2-(now-ts)*(w-2)/60;y=2+(h-4)*(1-val/100)
            if prev and ts-prev[2]<6:c.create_line(prev[0],prev[1],x,y,fill=self.color,width=1.5)
            c.create_oval(x-1,y-1,x+1,y+1,outline=self.color)
            prev=(x,y,ts)
        if not self.history or self.history[-1][1] is None:
            c.create_text(w/2,h/2,text=tr('No reading','暂无读数'),font=SMALL,fill=DIM)


from . import continuity
class Studio(continuity.Continuity,tk.Frame):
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
        self.configure(bg=EDGE)
        self.sc=self.pending=self.verified=None
        self.local=tk.BooleanVar(value=False);self.single=tk.BooleanVar(value=False)
        self.denoise=tk.BooleanVar(value=False)
        self.pack_png=tk.BooleanVar(value=False)
        self.path=a.model;self.percent=a.res_pct
        self.loading=False;self.trial=None
        self.page='render';self._seen_devices=();self._last_state={};self._disk='';self._last_disk=0
        self._strip_key=self._queue_key=None
        self._history=[];self._thumbs={};self._slots={}
        self.thumbs=Thumbnails()
        self.history_loader=timeline.Loader(max_bytes=2<<20);self._fetching=False;self._job_photos={}
        self.follow_var=tk.BooleanVar(value=True)
        for name in 'start end summary url backup join_code deploy_note trace nodes camera engine_name format step_text timecode workname subtitle'.split():
            setattr(self,name,tk.StringVar(value=''))
        self.deployment=deploy.Deployment(self)
        self.note.set('')
        self.note.trace_add('write',self.mark_note);self.note_time=0
        self.columnconfigure(0,weight=1)
        self.rowconfigure(1,weight=1)
        self.bar=pane(self,BAR);self.bar.grid(row=0,column=0,sticky='ew',pady=(0,2))
        self.middle=pane(self,EDGE);self.middle.grid(row=1,column=0,sticky='nsew')
        self.middle.rowconfigure(0,weight=1)
        self.middle.columnconfigure(1,weight=1)
        self.left=pane(self.middle);self.center=pane(self.middle,DARK);self.right=pane(self.middle)
        for j,p in enumerate((self.left,self.center,self.right)):
            p.grid(row=0,column=j,sticky='nsew');p.grid_propagate(False)
        self.left_on=self.right_on=self.bottom_on=self.strip_on=True
        self.left.columnconfigure(0,weight=1);self.left.rowconfigure(1,weight=1)
        self.right.columnconfigure(0,weight=1);self.right.rowconfigure(0,weight=1)
        self.center.columnconfigure(0,weight=1);self.center.rowconfigure(1,weight=1)
        self.build_header()
        self.build_left()
        self.build_viewer()
        self.build_inspector()
        self.strip=tk.Canvas(self,bg=BAR,height=88,bd=0,highlightthickness=0,cursor='hand2')
        self.strip.grid(row=2,column=0,sticky='ew',pady=(2,0));self.strip.grid_remove()
        self.strip.bind('<Configure>',lambda e:self.refresh_strip())
        self.strip.bind('<Button-1>',self.choose_thumb)
        self.strip.bind('<MouseWheel>',lambda e:self.step(-1 if e.delta>0 else 1))
        self.scrub=tk.Canvas(self,bg=PANEL,height=68,highlightthickness=0,bd=0,cursor='crosshair')
        self.scrub.grid(row=3,column=0,sticky='ew',pady=(1,2));self.scrub.grid_remove()
        self.scrub.bind('<Configure>',lambda e:self.draw_tracks())
        for event in ('<Button-1>','<B1-Motion>'):self.scrub.bind(event,self.scrub_to)
        self.bottom=pane(self,EDGE,height=165)
        self.bottom.grid(row=4,column=0,sticky='ew')
        self.bottom.grid_propagate(False);self.bottom.rowconfigure(0,weight=1)
        self.meters=[]
        for j in range(3):
            self.bottom.columnconfigure(j,weight=[35,35,30][j],uniform='m')
            if j<2:
                unit=Meter(self.bottom,j==0);self.meters.append(unit)
                unit.widget.grid(row=0,column=j,sticky='nsew',padx=(0,2))
        self.samplebar=ttk.Progressbar(self.bottom,maximum=100,style='DR.Horizontal.TProgressbar')
        self.build_records()
        foot=pane(self,BAR);foot.grid(row=5,column=0,sticky='ew',pady=(1,0))
        ico(foot,'\ue968',self.network,tr('Network','网络'))
        self.link=txt(foot,'',font=SMALL);self.link.pack(side='left',padx=(3,9))
        self.footer=txt(foot,'',DIM,SMALL);self.footer.pack(side='right',padx=9)
        self.message=txt(foot,'',DIM,SMALL,width=1);self.message.pack(side='left',fill='x',expand=True)
        self.message.bind('<Button-1>',lambda e:self.notes())
        self.bind('<Configure>',self.resize_ui)
        for k,fn in [('space',self.toggle_play),('Left',lambda:self.step(-1)),('Right',lambda:self.step(1)),('Control-o',self.browse),('F11',self.focus_mode),('F1',self.notes)]:
            a.bind('<'+k+'>',lambda e,fn=fn:self.hotkey(e,fn),add='+')
        self.sync_controls()
    def hotkey(self,event,fn):
        if self._shown and event.widget.winfo_toplevel()==self.app and event.widget.winfo_class() not in ('Entry','TEntry','TCombobox','Text','Button','TButton','TCheckbutton','Spinbox','Treeview'):
            fn();return 'break'
    def resize_ui(self,e):
        if e.widget!=self:return
        self.left.config(width=max(184,min(380,round(e.width*.195))))
        self.right.config(width=max(230,min(408,round(e.width*.204))))
        self.bottom.config(height=max(125,min(201,round(e.height*.194))))
        self.strip.config(height=max(60,min(112,round(e.height*.096))))
        self.scrub.config(height=max(55,min(77,round(e.height*.075))))
        self.tree_scene.config(height=3 if e.height<780 else 5 if e.height<960 else 7)
    def mark_note(self,*args):
        self.note_time=time.monotonic()
        if self.note.get():self.app.report(self.note.get())
    def notes(self):
        msg='\n\n'.join(str(m) for m in (self.note.get(),self.deploy_note.get(),self.summary.get(),self.nodes.get(),self.app.status.get()) if m)
        messagebox.showinfo('DualRender',msg or tr('Open a Blender project with Ctrl+O.','按 Ctrl+O 打开 Blender 工程。'),parent=self)
    def menu(self,name,items):
        b=tk.Menubutton(self.bar,text=name,font=FONT,fg=FG,bg=BAR,activebackground=FIELD,activeforeground='white',bd=0,padx=7,pady=3,relief='flat')
        m=tk.Menu(b,tearoff=0,font=FONT,bg=BAR,fg=FG,bd=1,activebackground=BLUE,activeforeground='white')
        for item in items:
            if not item:m.add_separator()
            else:m.add_command(label=tr(*item[:2]),command=item[2])
        b.configure(menu=m);b.pack(side='left')
    def export_frames(self,master):
        from .video import export
        export(self.app,master)

    def build_header(self):
        a=self.app;bar=self.bar
        txt(bar,'\ue7f4',font=GLYPH).pack(side='left',padx=(9,5))
        txt(bar,tr('DualRender','双机渲染台'),font=('Microsoft YaHei UI',10,'bold')).pack(side='left',padx=(0,9))
        self.menu(tr('File','文件'),[
            ('Open .blend…    Ctrl+O','打开工程…    Ctrl+O',self.browse),('Reload project','重新读取工程',lambda:self.load(self.path.get())),
            ('Workspace…','选择工作目录…',a.choose_workspace),('Show workspace','打开工作目录',a.open_workspace),
            ('Output folder…','设置输出目录…',self.output),('Show results','查看成品',a.open_results),None,
            ('Import preset','载入预设',self.preset),('Save preset','保存预设',a.save_preset),
            ('Exit','退出',a.close)])
        self.menu(tr('Edit','编辑'),[
            ('Render settings','渲染设置',lambda:self.panel('render')),('Advanced options','高级参数',self.advanced_panel),
            ('Locate Blender','定位 Blender',self.locate),('Project check','检查工程',a.check_project),('Job details','任务详情与运镜路线',a.show_job_detail)])
        self.menu(tr('Render','渲染'),[
            ('Preview three frames','首中尾预览',lambda:self.begin('preview')),('Test frame','试一帧',lambda:self.begin('trial')),
            ('Start render','开始渲染',self.begin),('Resume pending frames','继续当前任务',self.resume_saved),('Pause dispatch','暂停派发',lambda:a.host_mode('paused')),
            None,('Enqueue project','加入队列',lambda:self.run('enqueue')),('Queue and history','队列与历史',a.show_queue),
            ('Requeue frames','重渲指定帧',a.requeue_frames),('Repeat job','二次渲染',a.repeat_job),('Failures','失败详情与重试',a.show_failures),
            ('Archive','归档当前任务',a.archive_job),('Export HQ MP4','导出高画质 MP4',lambda:self.export_frames(False)),('Lossless FFV1 master','导出无损母版 FFV1',lambda:self.export_frames(True))])
        self.menu(tr('Devices','设备'),[
            ('Deploy worker','一键部署副机',self.deploy_worker),('Connection settings','连接设置',self.network),
            ('Start host','启动主机',a.host_start),('Check progress    F5','检查进度    F5',self.refresh_job),('This PC only','仅用本机',self.local_only),('Full worker (scripts)','完整副机（脚本任务）',self.full_worker),('Prepare Blender','准备 Blender',self.pack_engine),
            ('Join on this host','主机参与接单',a.local_worker),('Stop after frame','主机本帧后停止接单',a.stop_worker),
            None,('Pairing information','复制配对信息',a.copy_pair),('Paired devices','已配对设备',a.forget_all),
            ('Diagnostics','设备与诊断',a.diagnostics_window),('Cable setup…','直连配置…',a.setup_network),('Restore network…','恢复网络…',a.restore_network)])
        self.menu(tr('View','视图'),[('Task list','任务列表',self.toggle_left),('Inspector','属性栏',self.toggle_right),('Filmstrip','缩略图带',self.toggle_strip),('Monitors','设备监控',self.toggle_bottom),('Viewer only    F11','专注审片    F11',self.focus_mode),('Check updates','检查更新',lambda:updates.check(a,True)),('Status    F1','详情    F1',self.notes)])
        self.main_button=tk.Button(bar,text=tr('▶  Start render','▶  开始渲染'),command=self.begin,
            font=('Microsoft YaHei UI',10,'bold'),bg='#277954',activebackground='#34885f',fg='white',
            activeforeground='white',disabledforeground='#a7beb3',padx=18,pady=5,relief='flat',bd=0,cursor='hand2')
        self.main_button.pack(side='right',padx=(5,8),pady=3)
        self.stop_btn=key(bar,tr('■  Stop this PC','■  停止本机'),self.stop_now,'right',fg='#ffaca5')
        self.pause_btn=key(bar,tr('Ⅱ  Pause dispatch','Ⅱ  暂停派发'),self.pause_now,'right')
        self.stop_btn.config(state='disabled');self.pause_btn.config(state='disabled')
        self.running=txt(bar,'',FG,SMALL);self.running.pack(side='right',padx=8)
        txt(bar,self.workname,FG,FONT,anchor='center',width=1).pack(side='left',fill='x',expand=True)
    def build_left(self):
        header=pane(self.left,BAR);header.grid(row=0,column=0,sticky='ew')
        txt(header,tr('Render queue','任务队列'),font=('Microsoft YaHei UI',9,'bold')).pack(side='left',padx=8,pady=5)
        ico(header,'\ue8fd',self.app.show_queue,tr('Queue and history','队列与历史'),'right')
        ico(header,'\ue710',self.add_job,tr('Add to queue','加入队列'),'right')
        self.jobs=tk.Canvas(self.left,bg=PANEL,highlightthickness=0,bd=0,width=1,height=1)
        self.jobs.grid(row=1,column=0,sticky='nsew')
        self.jobs.bind('<Configure>',lambda e:self.draw_queue())
        self.jobs.bind('<Button-1>',self.click_job)
        self.jobs.bind('<MouseWheel>',lambda e:self.jobs.yview_scroll(-1 if e.delta>0 else 1,'units'))
        info=pane(self.left);info.grid(row=2,column=0,sticky='ew')
        self.last_hint=continuity.history_hint(self.app.host_root.get())
        recent=row(info,BAR)
        self.recent_label=txt(recent,self.last_hint,DIM,SMALL,anchor='w',width=1)
        self.recent_label.pack(side='left',fill='x',expand=True,padx=6,pady=4)
        commands=row(info,FIELD)
        self.start_host_btn=key(commands,tr('Host','启动主机'),self.quick_host,fg='#9fd4ff',font=SMALL)
        self.audit_btn=key(commands,tr('Check','检查进度'),self.refresh_job,fg='#9fd4ff',font=SMALL)
        self.continue_btn=key(commands,tr('Resume','继续'),self.begin,'right',fg='#9de0b2',font=SMALL)
        self.app.bind('<F5>',lambda e:self.refresh_job() if self._shown else None)
        section(info,tr('Project','工程信息'))
        self.labels=[]
        for glyph,name in [('\ue7f4',tr('Engine','渲染引擎')),('\ue7f9',tr('Size','分辨率')),('\ue916',tr('Rate','帧率')),('\ue91b',tr('Format','输出格式')),('\ue8b7',tr('Output','输出目录'))]:
            r=row(info,pad=7)
            txt(r,glyph,DIM,('Segoe MDL2 Assets',10)).pack(side='left',padx=(0,8),pady=4)
            txt(r,name,DIM,SMALL,width=9).pack(side='left')
            lab=txt(r,'—',font=SMALL,width=1);lab.pack(side='left',fill='x',expand=True);self.labels.append(lab)
        self.labels[-1].bind('<Button-1>',lambda e:self.output());self.labels[-1].config(cursor='hand2')
        r=row(info,BAR)
        key(r,tr('Open…','导入工程'),self.browse)
        key(r,tr('Deploy worker','部署副机'),self.deploy_worker,'right')
    def build_viewer(self):
        h=pane(self.center,BAR);h.grid(row=0,column=0,sticky='ew')
        txt(h,tr('Render Result','渲染结果'),font=('Microsoft YaHei UI',9,'bold')).pack(side='left',padx=(9,6))
        self.cameras=ttk.Combobox(h,textvariable=self.camera,width=12,state='disabled',style='DR.TCombobox')
        self.cameras.pack(side='left',padx=4)
        self.focus_btn=ico(h,'\ue740',self.focus_mode,tr('Focus F11','专注审片 F11'),'right')
        self.review_tools=pane(h,BAR);self.review_tools.pack(side='right')
        key(self.review_tools,tr('Fit','适配'),self.fit,'right')
        key(self.review_tools,'1:1',self.toggle_zoom,'right')
        key(self.review_tools,'A/B',self.toggle_ab,'right')
        self.marker=key(self.review_tools,'A',self.mark_a,'right')
        txt(h,self.frametext,DIM,SMALL,anchor='center',width=1).pack(side='left',fill='x',expand=True)
        self.canvas=tk.Canvas(self.center,bg=DARK,bd=0,highlightthickness=0)
        self.canvas.grid(row=1,column=0,sticky='nsew')
        self.canvas.bind('<Configure>',self.resize)
        self.canvas.bind('<ButtonPress-1>',self.pan_start)
        self.canvas.bind('<B1-Motion>',self.pan_move)
        self.canvas.bind('<Double-Button-1>',lambda e:self.browse() if not self.data.frames else self.focus_mode())
        self.runtime=pane(self.center,DARK)
        title=row(self.runtime,FIELD)
        txt(title,tr('Live details','运行详情'),font=FONT).pack(side='left',padx=7)
        key(title,tr('Back to preview','返回画面'),self.show_runtime,'right')
        self.detail_text=tk.Text(self.runtime,bg=DARK,fg=FG,font=FONT,bd=0,wrap='word',padx=12,pady=10,
                                 width=1,height=1,selectbackground=BLUE,state='disabled')
        scroller=ttk.Scrollbar(self.runtime,orient='vertical',command=self.detail_text.yview)
        scroller.pack(side='right',fill='y')
        self.detail_text.config(yscrollcommand=scroller.set)
        self.detail_text.pack(fill='both',expand=True)
        live=pane(self.center,'#262c31');live.grid(row=2,column=0,sticky='ew')
        self.details_btn=key(live,tr('Live details  ›','运行详情  ›'),self.show_runtime,'right',fg='#a2ccfa')
        self.hint=txt(live,'',FG,FONT,width=1)
        self.hint.pack(side='left',padx=8,fill='x',expand=True)
        self.controls=pane(self.center,BAR);self.controls.grid(row=3,column=0,sticky='ew')
        self.jump=tk.StringVar();txt(self.controls,tr('Frame','帧'),font=SMALL).pack(side='left',padx=5)
        self.number=ttk.Entry(self.controls,width=6,textvariable=self.jump,style='DR.TEntry',font=NUM,justify='center')
        self.number.pack(side='left');self.number.bind('<Return>',lambda e:self.jump_to())
        ttk.Checkbutton(self.controls,text=tr('Follow','跟随最新'),variable=self.follow_var,command=self.set_follow,style='DR.TCheckbutton').pack(side='right',padx=4)
        self.timecode_label=txt(self.controls,self.timecode,DIM,NUM);self.timecode_label.pack(side='left',padx=6)
        bar=pane(self.controls,BAR);bar.pack(expand=True)
        ico(bar,'\ue892',lambda:self.select(0),tr('First','首帧'))
        ico(bar,'\ue76b',lambda:self.step(-1),tr('Previous','上一帧'))
        self.playbtn=ico(bar,'\ue768',self.toggle_play,tr('Play / pause','播放 / 暂停'))
        ico(bar,'\ue76c',lambda:self.step(1),tr('Next','下一帧'))
        ico(bar,'\ue893',lambda:self.select(len(self.data.frames)-1),tr('Last','尾帧'))
        self.loopbtn=ico(bar,'\ue8ee',lambda:self.loop.set(not self.loop.get()),tr('Loop','循环'))
        self.sync_review_chrome()
    def set_follow(self):
        if self.follow_var.get():self.follow_latest()
        else:self.follow=False
    def mark_a(self):
        if self._selected() and self._selected().state=='done':
            self.pin=self.index;self.marker.config(text='A '+str(self._selected().fid),fg=AMBER)
    def empty(self):
        self._blank(tr('Drop a .blend file here','将 .blend 工程拖到这里') if not self.path.get() else tr('Waiting for a verified frame','等待已校验画面'))
    def build_records(self):
        p=pane(self.bottom);p.grid(row=0,column=2,sticky='nsew')
        r=row(p,BAR);self.record_tabs=[]
        for i,caption in enumerate([tr('Returns','回传记录'),tr('Log','日志'),tr('Failures','失败帧')]):
            self.record_tabs.append(key(r,caption,lambda i=i:self.records_page(i)))
        self.records=pane(p);self.records.pack(fill='both',expand=True)
        self.returns=ttk.Treeview(self.records,show='headings',height=4,columns=('time','frame','source','size','ok'),style='DR.Treeview')
        for k,n,size in zip(self.returns['columns'],[tr('Time','时间'),tr('Frame','帧号'),tr('Source','来源'),tr('Size','大小'),tr('State','状态')],[63,42,51,60,58]):
            self.returns.column(k,width=size,minwidth=30,anchor='center');self.returns.heading(k,text=n)
        self.returns.bind('<Double-Button-1>',lambda e:self.select(int(self.returns.focus())) if self.returns.focus() else None)
        self.log=tk.Text(self.records,bg=DARK,fg=DIM,font=SMALL,bd=0,wrap='word',state='disabled')
        self.fails=pane(self.records)
        key(self.fails,tr('Retry','重试'),self.retry,'right')
        key(self.fails,tr('Details','详情'),self.app.show_failures,'right')
        self.errors=tk.Listbox(self.fails,bg=DARK,fg=FG,height=4,bd=0,highlightthickness=0,exportselection=False)
        self.errors.pack(fill='both',expand=True)
        self.errors.bind('<<ListboxSelect>>',self.error_select);self.errorids=[]
        self.records_page(0)
    def records_page(self,i):
        for j,p in enumerate([self.returns,self.log,self.fails]):
            p.pack_forget();self.record_tabs[j].configure(fg='white' if i==j else DIM)
            if i==j:p.pack(fill='both',expand=True)

    def build_inspector(self):
        a=self.app
        self.viewport=tk.Canvas(self.right,highlightthickness=0,bd=0,bg=PANEL,width=1,height=1)
        self.viewport.grid(row=0,column=0,sticky='nsew')
        self.inner=pane(self.viewport);item=self.viewport.create_window(0,0,window=self.inner,anchor='nw')
        self.inner.bind('<Configure>',lambda e:self.viewport.configure(scrollregion=self.viewport.bbox('all')))
        def adjust(e):
            self.viewport.itemconfig(item,width=e.width)
            self.net_hint.config(wraplength=max(155,e.width-18))
        self.viewport.bind('<Configure>',adjust)
        def scroll(e):
            if self._shown and str(e.widget).startswith(str(self.inner)) and e.widget!=self.tree_scene and self.inner.winfo_height()>self.viewport.winfo_height():
                self.viewport.yview_scroll(-1 if e.delta>0 else 1,'units')
        a.bind_all('<MouseWheel>',scroll,add='+')
        self.pages={};self.switches={}
        for page in ['render','advanced','network','tools']:
            self.pages[page]=pane(self.inner)
        self.pages['render'].pack(fill='x')
        p=self.pages['render']
        h=section(p,tr('Scene collection','场景集合'))
        ico(h,'\ue72c',lambda:self.load(self.path.get()),tr('Reload','刷新工程'),'right')
        self.tree_scene=ttk.Treeview(p,show='tree',selectmode='browse',style='DR.Treeview',height=5)
        self.tree_scene.column('#0',width=125,stretch=True);self.tree_scene.pack(fill='x',pady=(0,3))
        self.tree_scene.tag_configure('muted',foreground='#82868d')
        self.tree_scene.bind('<Double-Button-1>',self.camera_pick)
        self.scene_rows()
        h=section(p,tr('Render settings','渲染设置'))
        ico(h,'\ue713',self.advanced_panel,tr('Advanced','高级参数'),'right')
        def field(p,title):
            line=row(p,pad=7)
            txt(line,title,DIM,SMALL,width=10).pack(side='left',pady=4)
            return line
        def edit(p,v):
            e=ttk.Entry(p,textvariable=v,width=5,style='DR.TEntry',font=NUM);e.pack(side='left',fill='x',expand=True,pady=2);return e
        def combo(p,v,items):
            e=ttk.Combobox(p,textvariable=v,values=items,state='readonly',width=6,style='DR.TCombobox',font=FONT)
            e.pack(fill='x',expand=True,pady=2)
            e.bind('<MouseWheel>',lambda e:'break')
            return e
        def check(p,title,v,cmd=None,on=True,off=False):
            b=ttk.Checkbutton(p,text=title,variable=v,style='DR.TCheckbutton',command=cmd,onvalue=on,offvalue=off)
            b.pack(side='left',padx=(0,4));return b
        txt(field(p,tr('Engine','渲染引擎')),self.engine_name).pack(side='left')
        combo(field(p,tr('Device','设备')),a.device,['GPU','CPU'])
        self.sampling=edit(field(p,tr('Samples','采样')),a.samples)
        r=field(p,tr('Denoise','降噪'));self.denoise_ctl=check(r,'',self.denoise)
        check(r,tr('Still','单图'),self.single,self.toggle)
        r=field(p,tr('Range','帧范围'));edit(r,self.start);txt(r,' — ',DIM).pack(side='left');self.last=edit(r,self.end)
        txt(field(p,tr('Step','步长')),self.step_text).pack(side='left')
        edit(field(p,tr('Scale %','比例 %')),self.percent)
        txt(field(p,tr('Output','输出')),self.format).pack(side='left')
        r=row(p,FIELD)
        key(r,tr('›   Advanced','›   高级参数'),self.advanced_panel)
        key(r,tr('Devices','连接设备'),self.network,'right')
        r=row(p,pad=5);check(r,tr('Host also renders','主机也接单'),self.local)
        r=row(p,pad=5)
        key(r,tr('Preview','首中尾预览'),lambda:self.begin('preview'))
        key(r,tr('Test frame','试一帧'),lambda:self.begin('trial'),'right')
        p=self.pages['advanced'];self.panel_header(p,tr('Advanced','高级参数'))
        edit(field(p,tr('Batch limit','每批上限')),a.chunk)
        check(row(p,pad=8),tr('Dynamic batches','智能分配'),a.smart,a.schedule_mode)
        check(row(p,pad=8),tr('Resident Blender','常驻 Blender'),a.resident,a.resident_changed,'1','0')
        check(row(p,pad=8),tr('Async PNG (trial)','后台无损压缩 PNG（试用）'),self.pack_png)
        r=section(p,'Blender')
        ico(r,'\ue8e5',self.locate,tr('Locate','定位'),'right')
        edit(row(p,pad=6),a.blender)
        section(p,tr('Output folder','输出目录'))
        edit(row(p,pad=6),a.output_root)
        key(row(p),tr('Browse…','更改目录…'),self.output)
        section(p,tr('FFmpeg executable','FFmpeg 程序'))
        edit(row(p,pad=6),a.ffmpeg)
        key(row(p),tr('Browse…','定位 FFmpeg…'),lambda:self.locate_aux(a.ffmpeg))
        key(row(p,FIELD),tr('Templates and scripts  ›','命令模板与脚本  ›'),lambda:self.panel('tools'))
        key(row(p),tr('Connection settings','连接设置'),self.network)
        p=self.pages['tools'];self.panel_header(p,tr('Task type','任务类型'))
        from .gui import TYPES
        cb=combo(row(p,pad=6),a.task_type,list(TYPES))
        def change(e=None):
            a.apply_task_type();self.span.configure(textvariable=a.span_vars[TYPES.get(a.task_type.get(),'frames')])
        cb.bind('<<ComboboxSelected>>',change)
        self.span=edit(field(p,tr('Frame spec','帧号范围')),a.span_vars[TYPES.get(a.task_type.get(),'frames')])
        section(p,tr('Command','命令模板'))
        edit(row(p,pad=6),a.template)
        edit(field(p,'FPS'),a.cmd_fps)
        edit(field(p,tr('Image size','分辨率')),a.cmd_size)
        h=section(p,'film.py')
        ico(h,'\ue8e5',lambda:self.locate_aux(a.engine,True),tr('Directory','脚本目录'),'right')
        edit(row(p,pad=6),a.engine)
        combo(field(p,tr('Profile','质量')),a.profile,['preview','draft','final'])
        r=row(p);key(r,tr('Check','开工检查'),lambda:a.prepare(True));key(r,tr('Prepare','检查并准备'),a.prepare)
        key(row(p),tr('Enqueue snapshot','快照加入队列'),lambda:a.prepare(enqueue=True))
        txt(row(p,pad=7),tr('Use trusted scripts only. Full clients required.','仅使用可信脚本。脚本和命令任务需完整客户端。'),DIM,SMALL,wraplength=185,justify='left').pack(pady=4)
        p=self.pages['network'];self.panel_header(p,tr('Connections','连接设备'))
        self.ips=combo(row(p,pad=6),a.host_ip,a.ip_box.cget('values'))
        self.port_entry=edit(field(p,tr('Port','端口')),a.port)
        r=row(p);key(r,tr('Refresh','刷新'),a._refresh_ips_async)
        key(r,tr('Start host','启动主机'),a.host_start)
        key(r,tr('Local only','仅用本机'),self.local_only)
        r=section(p,tr('Worker download','副机下载'))
        key(r,tr('Revoke','撤销'),self.deployment.cancel,'right')
        key(row(p),tr('Deploy worker','一键部署副机'),self.deploy_worker,bg='#37516a')
        for cap,v in [(tr('Address','短地址'),self.url),(tr('Fallback','备用地址'),self.backup),(tr('Join code','加入码'),self.join_code)]:
            h=row(p,pad=6)
            txt(h,cap,DIM,SMALL).pack(side='left')
            ico(h,'\ue8c8',lambda v=v:self.deployment.copy(v),tr('Copy','复制'),'right')
            ttk.Entry(row(p,pad=6),textvariable=v,state='readonly',style='DR.TEntry',font=NUM).pack(fill='x')
        self.net_hint=txt(row(p,pad=7),self.deploy_note,DIM,SMALL,wraplength=206,justify='left');self.deploy_note.trace_add('write',self.refresh_hint)
        self.refresh_hint()
        r=row(p);key(r,tr('Prepare Blender','准备 Blender'),self.pack_engine)
        key(r,tr('Diagnostics','诊断'),a.diagnostics_window,'right')
        self.actions=pane(self.right,BAR);self.actions.grid(row=1,column=0,sticky='ew')
        key(self.actions,tr('Render','渲染设置'),lambda:self.panel('render'))
        key(self.actions,tr('Output','成品'),a.open_results,'right')
        ico(self.actions,'\ue70e',lambda:self.viewport.yview_scroll(-2,'units'),tr('Scroll up','向上'))
        ico(self.actions,'\ue70d',lambda:self.viewport.yview_scroll(2,'units'),tr('Scroll down','向下'))
    def refresh_hint(self,*_):
        if self.deploy_note.get():
            self.net_hint.pack(fill='x',pady=4)
        else:
            self.net_hint.pack_forget()
    def panel_header(self,p,title):
        r=row(p,FIELD)
        key(r,'‹   '+title,lambda:self.panel('render'))
    def panel(self,name):
        if not self.right_on:self.toggle_right()
        self.pages[self.page].pack_forget();self.page=name
        self.pages[name].pack(fill='x');self.viewport.yview_moveto(0)
    def advanced_panel(self):self.panel('advanced')
    def network(self):self.panel('network')
    def deploy_worker(self):
        self.network()
        a=self.app
        if a.server and str(a._host_url).startswith('http://127.'):
            return self.switch_host()
        self.deployment.start()
    def locate_aux(self,var,folder=False):
        path=filedialog.askdirectory(parent=self) if folder else filedialog.askopenfilename(parent=self,filetypes=[('EXE','*.exe')])
        if path:var.set(path)
    def preset(self):
        self.app.load_preset()
        self.verified=None;self.trial=None
        self.panel('tools')
    def scene_rows(self):
        t=self.tree_scene;t.delete(*t.get_children());self.camera_map={}
        if not self.sc:
            t.insert('','end',text=tr('No project','尚未打开工程'),tags=('muted',));return
        sc=self.sc
        root=t.insert('','end',text=sc.get('scene_name','Scene'),open=True)
        icons={'CAMERA':'◉','MESH':'▽','LIGHT':'☼','EMPTY':'◇'}
        for typ,name,visible in sorted(sc.get('objects',[]),key=lambda r:r[0]!='CAMERA'):
            node=t.insert(root,'end',text=icons.get(typ,'·')+'   '+name,tags=() if visible else ('muted',))
            if typ=='CAMERA':self.camera_map[node]=name
        if sc.get('object_count',0)>256:t.insert(root,'end',text='…  '+str(sc['object_count'])+tr(' objects',' 个对象'))
    def camera_pick(self,e):
        cam=self.camera_map.get(self.tree_scene.identify_row(e.y))
        if cam and self.single.get():self.camera.set(cam)
    def on_scene(self,sc):
        self.trial=None;self.scene_rows()
        self.engine_name.set(sc['engine'].replace('CYCLES','Cycles'));self.step_text.set(sc.get('step',1))
        self.format.set('PNG  '+sc.get('depth','8')+' bit')
        self.app.samples.set(sc.get('samples') or '')
        self.denoise.set(sc.get('denoise',False))
        self.denoise_ctl.state(['!disabled' if sc['engine']=='CYCLES' else 'disabled'])
        self.sampling.state(['!disabled' if sc['engine']=='CYCLES' else 'disabled'])
        self.panel('render')
    def sync_controls(self):
        a=self.app
        self.ips.configure(values=a.ip_box.cget('values'),state='disabled' if a.server else 'readonly')
        self.port_entry.state(['disabled' if a.server else '!disabled'])
    def can_dispatch(self):
        return bool(self.verified and self.verified==self.signature() and not self.loading and not self.app.busy and self._last_state.get('mode') not in ('running','paused'))
    def signature(self):
        sig=wizard.Project.signature(self)
        return sig[:-2]+(self.app.samples.get(),self.denoise.get(),self.app.chunk.get(),self.pack_png.get())+sig[-2:]
    def extra_options(self,kind):
        opts={}
        if self.pack_png.get():opts['pack_png']=True
        if self.sc['engine']=='CYCLES':
            n=int(self.app.samples.get() or self.sc['samples'])
            if not 1<=n<=1000000:raise ValueError(tr('Samples outside range','采样范围 1–1000000'))
            opts.update(samples=n,denoise=bool(self.denoise.get()))
        return opts
    toggle=wizard.Project.toggle
    browse=wizard.Project.browse
    locate=wizard.Project.locate
    output=wizard.Project.output
    work=wizard.Project.work
    help=wizard.Project.help
    pack_engine=wizard.Project.pack_engine
    def load(self,path):
        if not path or self.loading or self.app.busy:return
        self.trial=None;self.verified=None
        self.sc=None;self.scene_rows()
        self.engine_name.set('');self.format.set('');self.step_text.set('')
        self.note.set(tr('Reading project…','正在读取工程…'))
        wizard.Project.load(self,path)
    def add_job(self):
        if not self.sc:self.browse()
        else:self.run('enqueue')
    def run(self,kind):
        a=self.app
        if self.loading or a.busy:return
        if not a.c:
            self.network();self.note.set(tr('Start the host or deploy a worker first.','请先启动主机或部署副机。'));return
        if not self.sc:return self.browse()
        if kind=='enqueue' and not messagebox.askyesno('DualRender',tr('Add the current settings to the queue?','将当前工程和设置加入队列？'),parent=self,default='no'):return
        if kind not in ('enqueue','final'):
            self.trial=None;self.verified=None
        wizard.Project.create(self,kind)
    def trial_ready(self):
        if not self.trial or self.signature()!=self.trial[1]:return False
        r=self._selected()
        return bool(r and r.state=='done' and self.data.job==self.trial[0] and self.photo and self.settled)
    def approve(self):
        if self.trial_ready():
            self.verified=self.signature();self.trial=None
            self.note.set(tr('Test frame approved.','已确认试帧。'))
            self.sync_controls()
    def begin(self,kind='start'):
        a=self.app
        if a.closing or self.loading or a.busy or a.starting:return
        if a.worker_active() and a.worker.stop.is_set():
            self.note.set(tr('Stopping local render; please wait.','正在停止本机渲染，请稍候。'));return
        s=a.c.status() if a.c else {}
        if s.get('mode')=='running':return
        if s.get('mode')=='paused':
            if kind!='start':
                return messagebox.showinfo('DualRender',tr('Resume or archive the paused job first.','有暂停的任务，请先继续或归档。'),parent=self)
            return self.resume(s)
        if not self.sc:
            if kind=='start' and not a.c and (Path(a.host_root.get())/'active.json').is_file():
                return self.quick_host()
            path=filedialog.askopenfilename(parent=self,filetypes=[('Blender','*.blend')])
            if path:
                self.load(path)
                self.after(150,lambda:self.after_ready(kind,path))
            return
        if not a.c:
            from .session_ui import choose
            choice=choose(self,tr('Render devices','选择渲染电脑'),
                tr('This PC will test one frame first. If you have a second PC, choose Connect worker.',
                   '先在这台电脑试一帧。如果还有另一台电脑，请选“连接副机”。'),
                [('local',tr('This PC only','仅用本机')),('network',tr('Connect worker','连接副机'))])
            if choice=='network':
                self.local.set(False)
                return self.deploy_worker()
            if choice!='local':return
            self.local.set(True)
            a.host_start(local_only=True)
            if a.starting or a.c:self.after(120,lambda:self.after_ready(kind,self.path.get(),True))
            return
        if getattr(self,'network_requested',False) and kind=='start' and not self.trial_ready() and not self.verified:
            self.target_worker=next((w['node'] for w in s.get('workers',[]) if w.get('online') and w.get('version')==VERSION and w['node']!=a.worker_node.get() and w['node'] not in s.get('viewers',[])),None)
        if not self.remote_check(kind,s):return
        if kind=='start' and self.trial_ready():
            if self.compare:self.toggle_ab()
            # Only approve the tested frame after explicit visual confirmation.
            return self.confirm_and_start()
        if kind=='start' and self.verified==self.signature():return self.run('final')
        if not self.local.get():
            if not any(w['online'] and w['node']!=a.worker_node.get() and w['node'] not in s.get('viewers',[]) for w in s.get('workers',[])):
                self.network()
                self.note.set(tr('Waiting for a worker. Pair it and click Join, or enable host rendering.','等待副机接单。请在副机配对并点接单，或勾选“主机也接单”。'))
                return
            if not s.get('runtime'):
                self.network()
                return self.pack_engine()
        if kind=='start':kind='trial'
        self.run(kind)

    def after_ready(self,kind,path,host=False):
        a=self.app
        if a.closing or not self._shown or path!=self.path.get():return
        if a.starting or self.loading:
            self.after(150,lambda:self.after_ready(kind,path,host))
        elif self.sc and (not host or a.c):
            self.begin(kind)

    def confirm_and_start(self):
        if not self.trial_ready():return
        # Project.create asks for explicit confirmation before any dispatch.
        self.approving=True
        try:
            self.run('final')
        finally:
            self.approving=False

    def resume_saved(self):
        a=self.app
        if not a.c:return self.quick_host()
        if a.c.status().get('mode')=='paused':return self.begin()
        self.note.set(tr('No paused job. Check Queue and history.','没有暂停的任务，请查看队列与历史。'))

    def resume(self,s):
        a=self.app
        if getattr(a.c,'blocked_job',None)==s.get('job'):
            return self.refresh_job()
        if not self.remote_check('resume',s):return
        if getattr(self,'network_requested',False):a.c.only_node=None
        if not self.local.get() and not any(w.get('online') and w.get('version')==VERSION and w['node']!=a.worker_node.get() for w in s.get('workers',[])):
            self.local.set(True)
        if self.local.get() and not a.worker_active():
            if not messagebox.askyesno('DualRender',tr('Resume this paused job on this PC?','继续上次暂停的任务并让本机参与渲染？')+'\n'+str(s.get('title',''))+f"   {s.get('done',0)} / {s.get('total',0)}",parent=self,default='no'):return
            if not a.c or a.c.status().get('job')!=s.get('job'):return
            a.local_worker()
            if a.worker_active():a.c.mode('running')
        else:a.host_mode('running')
        self._last_snapshot=0

    def pause_now(self):
        if self.app.c and self.app.c.status()['mode']=='running':
            self.app.host_mode('paused')
            self._last_snapshot=0

    def stop_now(self):
        self.stop_local()

    def show_runtime(self):
        if self.runtime.winfo_manager():
            self.runtime.grid_remove()
        else:
            self.runtime.grid(row=1,column=0,sticky='nsew')
            self.runtime.lift()
            self.refresh_runtime(self.app.c.status() if self.app.c else {})
            self._last_snapshot=0

    def refresh_runtime(self,s):
        a=self.app
        mode=s.get('mode')
        running=mode=='running'
        paused=mode=='paused'
        stopping=a.worker_active() and a.worker.stop.is_set()
        busy=self.loading or a.busy or a.starting or a.closing or stopping
        self.main_button.config(state='disabled' if busy or running else 'normal')
        self.pause_btn.config(state='normal' if running and not busy else 'disabled')
        self.quick_state(s)
        self.stop_btn.config(state='normal' if not busy and a.worker_active() and (running or a.worker.task) else 'disabled')
        lines=[]
        workers=[w for w in s.get('workers',[]) if w['node'] not in s.get('viewers',[])]
        if s.get('job'):
            lines.append(f"{s.get('title','')}    #{s['job']}    "+tr('Elapsed ','累计 ')+duration(s.get('active_seconds')))
            lines.append('    '.join(tr(en,zh)+' '+str(s.get(k,'—')) for k,en,zh in [
                ('done','Verified','已校验'),('leased','Assigned','已派发'),('pending','Pending','待派发'),('failed','Failed','失败')]))
        brief=[]
        for w in workers:
            home=w['node']==a.worker_node.get()
            name=tr('Host','主机') if home else tr('Worker','副机')
            state=tr('Online','在线') if w.get('online') else tr('Offline','离线')
            p=w.get('progress') or {}
            local=home and a.worker_active()
            pid=''
            if local:
                proc=a.worker.proc
                if proc is not None and proc.poll() is None:pid='   PID '+str(proc.pid)
                live=a.worker.render_progress.read(a.worker.client)
                if live.get('fid') is not None:p=live
            info=name+'   '+str(w.get('name',w['node']))+'   '+state+pid
            if w.get('version') and w.get('version')!=VERSION:
                info+='   '+tr('Update Worker','请更新副机')+' v'+str(w.get('version'))
            detail=(getattr(a.worker,'backend','')+' '+a.worker.detail).strip() if local else str(w.get('detail',''))
            if p.get('fid') is not None:
                action='#'+str(p['fid'])+'  '+phase(p.get('phase'))
                if p.get('total'):action+=f" {p.get('sample')} / {p['total']}"
                action+='  '+duration(p.get('elapsed'))+'  '+str(p.get('transfer',''))
                brief.append(name+' '+action)
                info+='   '+action
            lines.append(info+'   '+str(detail))
        if stopping:msg=tr('Stopping local render; waiting for the owned process to exit…','正在停止本机渲染，等待所属进程退出…')
        elif a.starting:msg=tr('Starting host and checking existing frames…','正在启动主机并核对历史帧…')
        elif self.loading:msg=self.note.get() or tr('Preparing…','正在准备…')
        elif a.busy:msg=a.status.get()
        elif running:
            if s.get('failed') and not s.get('pending') and not s.get('leased'):msg=tr('Failed frames. See Failures to retry.','有失败帧，请在右下角“失败帧”中查看并重试。')
            elif brief:msg='    ·    '.join(brief[:2])
            elif s.get('leased'):msg=tr('Assigned. Waiting for device progress…','已派帧，等待设备报告进度…')
            elif not any(w.get('online') for w in workers):msg=tr('Waiting for a worker to join…','等待电脑接单，请检查副机连接或主机接单状态。')
            else:msg=tr('Waiting for the next assignment…','等待领取下一批帧…')
        elif paused and self.page=='network' and self.deploy_note.get():msg=self.deploy_note.get()
        elif paused and getattr(a.c,'blocked_job',None)==s.get('job') and s.get('job'):
            msg=tr('Saved files differ. Press F5 to see affected frames before resuming.','已有文件异常。按 F5 查看涉及帧，处理后再继续。')
        elif paused and getattr(self,'_audit_job',None)==s.get('job') and time.monotonic()<getattr(self,'_audit_until',0):
            msg=self._audit_result
        elif paused:msg=tr('Paused. F5 checks saved files. Resume renders unfinished frames.','已暂停。按 F5 核对已有帧，点“继续”只渲未完成的帧。')
        elif self.page=='network' and self.deploy_note.get():msg=self.deploy_note.get()
        elif self.trial_ready():msg=tr('Check the test frame. Click Start render to confirm and continue.','试帧已收到。检查画面后，点“开始渲染”确认并渲染整段。')
        elif self.page=='network' and self.deploy_note.get():msg=self.deploy_note.get()
        elif self.note.get() and time.monotonic()-self.note_time<18:msg=self.note.get()
        elif self.sc and self.verified!=self.signature():msg=tr('Click Start render to test one frame first.','点“开始渲染”先试一帧，确认后再渲染整段。')
        elif mode=='complete':msg=tr('Render complete. Open Output to see verified files.','渲染完成，点击“成品”查看图片。')
        elif not a.c and self.last_hint.startswith(tr('Last job','上次任务')):msg=tr('Start host to restore your last job. F5 checks saved frames.','点击左侧“启动主机”找回上次进度，F5 核对磁盘帧。')
        else:msg=tr('Drop a .blend or click Start render to select a project.','拖入 .blend，或直接点“开始渲染”选择工程。')
        self.hint.config(text=' '.join(str(msg).split()),fg=AMBER if self.trial_ready() or paused else FG)
        lines.insert(0,str(msg))
        lines.append(tr('Output   ','输出   ')+str(s.get('results') or a.output_root.get()))
        if self.note.get() and self.note.get()!=msg:lines.append(self.note.get())
        if self.deploy_note.get() and self.page=='network':lines.append(self.deploy_note.get())
        if a.status.get():lines.append(a.status.get())
        if self.runtime.winfo_manager():
            text='\n'.join(lines)+'\n\n'+tr('Event log','事件日志')+'\n'+a.log.get('end-500l','end-1c')
            if self.detail_text.get('1.0','end-1c')!=text:
                box=self.detail_text
                pos=box.yview()[0]
                box.configure(state='normal');box.delete('1.0','end');box.insert('1.0',text);box.config(state='disabled')
                box.yview_moveto(pos)


    def draw_queue(self):
        c=self.jobs;c.delete('all');w=max(30,c.winfo_width())
        x=12;self.job_targets=[]
        title=Path(self.path.get()).name or tr('Project','工程')
        c.create_text(x,15,text=fit_label(c,'⌄   '+title,w-23,FONT),anchor='w',font=FONT,fill=FG)
        rows=self._history
        s=self._last_state
        if self.data.job and (not rows or rows[0][0]!=self.data.job):
            rows=[(self.data.job,'',s.get('title') or title,'',s.get('done',0),len(self.data.frames),0)]
        if not rows:
            c.create_text(x+15,45,text='+   '+tr('Open .blend','打开 .blend 工程'),fill='#a5c3df',font=FONT,anchor='w')
            if self.sc:
                c.create_text(x+16,73,text=tr('Ready for a test frame','已读取工程，等待试帧'),font=SMALL,anchor='w',fill=DIM)
        c.create_line(16,28,16,33+len(rows)*54,fill='#46484c')
        for i,(job,kind,project,name,done,total,created) in enumerate(rows):
            active=job==self.data.job
            if active:done=s.get('done',done)
            y=32+54*i
            self.job_targets.append((y,y+52,job))
            c.create_line(16,y+23,24,y+23,fill='#46484c')
            if active:c.create_rectangle(24,y,w-5,y+51,fill='#334259',outline='#495768')
            thumb=self.job_photo(job)
            if thumb:c.create_image(58,y+24,image=thumb)
            else:
                c.create_rectangle(29,y+6,87,y+42,fill='#14161a',outline='#414347')
                c.create_text(58,y+24,text='\ue91b',font=GLYPH,fill='#878a92')
            cap=project or name or job[:8]
            c.create_text(94,y+12,text=fit_label(c,f'{i+1:02d}  '+cap,w-106),anchor='w',font=SMALL,fill=FG)
            pct=100*done/max(1,total)
            c.create_text(94,y+29,text=f'{done} / {total}',font=('Consolas',9),anchor='w',fill=DIM)
            if w>=207:c.create_text(w-12,y+29,text=f'{pct:.0f}%',font=SMALL,fill=FG,anchor='e')
            c.create_rectangle(94,y+40,w-12,y+43,outline='',fill='#464951')
            if done:c.create_rectangle(94,y+40,94+(w-106)*pct/100,y+43,fill=GREEN if done==total else '#819fbe',outline='')
        c.configure(scrollregion=(0,0,w,max(c.winfo_height(),86+len(rows)*54)))
    def click_job(self,e):
        y=self.jobs.canvasy(e.y)
        if not self.job_targets:return self.browse()
        for lo,hi,job in self.job_targets:
            if lo<=y<=hi:
                if job==self.data.job:return self.app.show_job_detail()
                self.app.show_queue()
                def select_job():
                    t=getattr(self.app,'jobs_table',None)
                    if t and t.winfo_exists() and t.exists(job):t.selection_set(job);t.see(job)
                self.after(450,select_job)
                return
    def job_photo(self,job):
        if job==self.data.job:
            for q,v in self._thumbs.items():
                if q.job==job and v:return v[1]
        return self._job_photos.get(job)
    def history(self,co):
        if not co or not hasattr(co,'history') or self._fetching:return
        stamp=(self.data.job,tuple(getattr(co,'order',[])))
        if self._queue_key==stamp:return
        self._fetching=True
        def read():
            from .core import Journal
            from .outputs import frames
            result=co.history()[:60]
            pics={}
            for job,*_ in result[:12]:
                if not co.valid_job(job) or job==stamp[0]:continue
                try:
                    meta=co._job_meta(job)
                    folder=frames(co.root,meta)
                    done={}
                    for ev in Journal(co.root/'jobs'/job/'journal.ndjson').events():
                        if ev.get('e')=='done':done[ev['fid']]=ev.get('digest','')
                        if ev.get('e')=='requeue':
                            for fid in ev.get('fids',[]):done.pop(fid,None)
                    if done:
                        fid=next(iter(done))
                        req=timeline.Request(job,fid,folder/f'{fid:06d}.png',done[fid],(58,38),False,(.5,.5))
                        pics[job]=self.history_loader.load(req)[0]
                except (OSError,KeyError,TypeError,ValueError):continue
            return result,pics
        def done(value,err):
            self._fetching=False
            if err or self.app.c!=co:return
            self._queue_key=stamp;self._history,pics=value
            self._job_photos={job:ImageTk.PhotoImage(im,master=self.jobs) for job,im in pics.items()}
            self.draw_queue()
        background(self,read,done)
    def refresh_strip(self):
        if not self.strip_on:return
        c=self.strip;w=max(1,c.winfo_width());h=max(1,c.winfo_height())
        if w<90 or h<30:return
        count=min(16,max(3,round(w/(h*1.47))))
        ids=clip_indices(self.data,self.index,count)
        cell=int((w-16)/count)
        key=(self.data.job,w,h,tuple((i,self.data.frames[i]) for i in ids))
        if self._strip_key!=key:
            self._strip_key=key;self._slots={}
            for pos,i in enumerate(ids):
                f=self.data.frames[i]
                req=timeline.Request(self.data.job,f.fid,self.data.folder/f'{f.fid:06d}.png',f.digest,(max(34,cell-8),max(32,h-24)),False,(.5,.5)) if f.state=='done' else None
                self._slots[i]=(8+pos*cell,cell,req)
            keep={r for _,_,r in self._slots.values() if r}
            self._thumbs={r:v for r,v in self._thumbs.items() if r in keep}
            self.thumbs.request([r for _,_,r in self._slots.values() if r and r not in self._thumbs])
        c.delete('all')
        for i,(x,cw,req) in self._slots.items():
            f=self.data.frames[i];selected=i==(self.pin if self.compare else self.index)
            c.create_rectangle(x+2,4,x+cw-3,h-19,fill=DARK,outline=AMBER if selected else '#37393c',width=2 if selected else 1)
            photo=self._thumbs.get(req)
            if photo:c.create_image(x+cw/2,(h-15)/2,image=photo[0])
            else:c.create_text(x+cw/2,(h-15)/2,text={ 'failed':'!', 'leased':'…','pending':'—'}.get(f.state,'×' if req in self._thumbs else '…'),font=NUM,fill=RED if f.state=='failed' else DIM)
            c.create_text(x+cw/2,h-9,text=f.label.split(' / ')[0].strip('#').zfill(4),font=NUM,fill=AMBER if selected else FG)
    def pump_strip(self):
        refresh=False
        while True:
            try:g,req,im=self.thumbs.out.get_nowait()
            except queue.Empty:break
            if g!=self.thumbs.generation:continue
            if im:
                mini=im.copy();mini.thumbnail((58,37))
                self._thumbs[req]=(ImageTk.PhotoImage(im,master=self.strip),ImageTk.PhotoImage(mini,master=self.jobs))
            else:self._thumbs[req]=None
            refresh=True
        if refresh:self.refresh_strip();self.draw_queue()
    def choose_thumb(self,e):
        for i,(x,cw,req) in self._slots.items():
            if x<=e.x<x+cw:return self.select(i)
    def has_verified_frame(self):
        return any(f.state=='done' for f in self.data.frames)
    def sync_review_chrome(self):
        ready=self.has_verified_frame()
        if ready:
            if not self.review_tools.winfo_ismapped():
                self.review_tools.pack(side='right')
            if not self.controls.winfo_ismapped():self.controls.grid()
        else:
            self.review_tools.pack_forget();self.controls.grid_remove()
            if self.playing:
                self.playing=False
                if self._play_timer is not None:self.after_cancel(self._play_timer);self._play_timer=None
    def receipts(self):
        rows=self.data.frames
        if self.has_verified_frame():
            if self.strip_on:self.strip.grid()
            self.scrub.grid()
        else:
            self.scrub.grid_remove();self.strip.grid_remove()
        self.sync_review_chrome()
        self.returns.delete(*self.returns.get_children())
        for i in sorted((j for j,f in enumerate(rows) if f.state=='done' and f.arrival),key=lambda j:rows[j].arrival,reverse=True)[:60]:
            f=rows[i]
            role=tr('Host','主机') if f.owner==self.app.worker_node.get() else tr('Worker','副机')
            kb=f.size/1024
            size='—' if not kb else f'{kb:.1f} K' if kb<1024 else f'{kb/1024:.1f} M'
            self.returns.insert('','end',iid=str(i),values=(time.strftime('%H:%M:%S',time.localtime(f.arrival)),f.label.strip('#').split(' / ')[0],role,size,tr('Verified','已校验')))
        self.draw_queue()
    def draw_tracks(self):
        c=self.scrub;w=c.winfo_width();h=c.winfo_height();c.delete('all')
        if w<90:return
        frames=self.data.frames;n=len(frames);self.track_x=min(220,max(170,int(w*.13)))
        self.track_w=w-self.track_x-132
        for j,m in enumerate(self.meters):
            title=m.title.cget('text')
            c.create_text(10,round(h*(.54+j*.29)),text='\ue7f4',font=GLYPH,fill=FG,anchor='w')
            c.create_text(34,round(h*(.54+j*.29)),text=fit_label(c,title,self.track_x-40),font=SMALL,fill=FG,anchor='w')
        if not n or self.track_w<=0:return
        x0=self.track_x;span=self.track_w
        cache=(self.data.job,id(frames),span,self.app.worker_node.get())
        if cache!=getattr(self,'_bands_key',None):
            self._bands_key=cache
            self._bands=[state_bins(line,span) for line in source_rows(self.data,cache[-1])]
            self._complete=sum(f.state=='done' for f in frames)
        for j,line in enumerate(self._bands):
            y=round(h*(.54+j*.29))
            for x,b,state in line:
                c.create_rectangle(x0+x,y-4,x0+b,y+4,fill={'done':GREEN,'failed':RED,'leased':'#518fe1','pending':'#44474e'}[state],outline='')
        ticks=min(max(2,span//85),n)
        for i in range(ticks):
            k=round(i*(n-1)/max(1,ticks-1));x=x0+span*(k+.5)/n
            c.create_text(x,10,text=frames[k].label.strip('#').split(' / ')[0],font=('Consolas',9),fill=FG)
            c.create_line(x,18,x,23,fill='#8d929a')
        c.create_line(x0,23,x0+span,23,fill='#707378')
        i=self.pin if self.compare else self.index
        if i is not None:
            x=x0+span*(i+.5)/n
            c.create_line(x,18,x,h-2,fill=AMBER,width=2);c.create_polygon(x-5,16,x+5,16,x,24,fill=AMBER)
            if self.focus_get()!=self.number:self.jump.set(frames[i].label.strip('#').split(' / ')[0].zfill(4))
            fps=max(1,round(self.data.fps));frame=frames[i].fid-1
            self.timecode.set(f'{frame//fps//3600:02d}:{frame//fps//60%60:02d}:{frame//fps%60:02d}:{frame%fps:02d}')
        c.create_text(w-10,h*.63,text=f'{self._complete}/{n}   {100*self._complete/n:.0f}%',anchor='e',fill=FG,font=NUM)
        self.refresh_strip()
    def scrub_to(self,e):
        if not self.data.frames or not getattr(self,'track_w',0):return
        i=timeline.choose_index(self.data.frames,e.x-self.track_x,self.track_w)
        if i is not None:self.select(i)
    def update_devices(self,s):
        local=self.app.worker_node.get()
        viewers=s.get('viewers',[])
        rows=[r for r in s.get('workers',[]) if r.get('node') not in viewers]
        h=next((r for r in rows if r.get('node')==local),{})
        remote=sorted((r for r in rows if r.get('node')!=local),key=lambda r:(r.get('online',False),bool(r.get('assigned_count'))),reverse=True)
        self.meters[0].update(h,s.get('host_hardware') or getattr(self.app,'_gpu',{}))
        self.meters[1].update(remote[0] if remote else {},None)
        if len(remote)>1:self.meters[1].title.config(text=self.meters[1].title.cget('text')+' +'+str(len(remote)-1))
        p=next((r['progress'] for r in rows if r.get('progress',{}).get('total')),None)
        self.samplebar['value']=100*p['sample']/p['total'] if p and isinstance(p.get('sample'),int) else 0
        self.link.config(text=(self.app._host_url+'    '+str(sum(1 for r in rows if r.get('online')))+tr(' active',' 台接单')) if self.app.server else tr('Host stopped','主机未启动'))
    def update_errors(self,s):
        ids=[item['id'] for item in s.get('failed_frames',[])]
        if self.errorids==ids:return
        self.errorids=ids;self.errors.delete(0,'end')
        for i in ids:self.errors.insert('end','#'+str(i))
        self.record_tabs[-1].configure(text=tr('Failures','失败帧')+(f' ({len(ids)})' if ids else ''))
    def error_select(self,e):
        sel=self.errors.curselection()
        if sel:
            idx=next((i for i,r in enumerate(self.data.frames) if r.fid==self.errorids[sel[0]]),None)
            if idx is not None:self.select(idx)
    def retry(self):
        sel=self.errors.curselection();co=self.app.c
        if not sel or not co or not co.state or co.state['job']!=self.data.job:return
        fid=self.errorids[sel[0]]
        if messagebox.askyesno('DualRender',tr('Retry frame ','重试此帧 ')+str(fid)+'?',default='no',parent=self):
            co.retry_failed(fid)
    def toggle_left(self):
        self.left_on=not self.left_on
        if self.left_on:self.left.grid()
        else:self.left.grid_remove()
    def toggle_right(self):
        self.right_on=not self.right_on
        if self.right_on:self.right.grid()
        else:self.right.grid_remove()
    def toggle_bottom(self):
        self.bottom_on=not self.bottom_on
        if self.bottom_on:self.bottom.grid()
        else:self.bottom.grid_remove()
    def toggle_strip(self):
        self.strip_on=not self.strip_on
        if self.strip_on and self.has_verified_frame():self.strip.grid();self.refresh_strip()
        else:self.strip.grid_remove()
    def focus_mode(self):
        restore=getattr(self,'restore_layout',None)
        self.restore_layout=None if restore else [self.left_on,self.right_on,self.strip_on,self.bottom_on]
        for want,now,fn in zip(restore or [False]*4,[self.left_on,self.right_on,self.strip_on,self.bottom_on],[self.toggle_left,self.toggle_right,self.toggle_strip,self.toggle_bottom]):
            if want!=now:fn()
    def show(self):
        if self.app._role!='host':return
        self.place(x=0,y=0,relwidth=1,relheight=1);self.lift()
        if not self._shown:
            self._shown=True
            self.update_tick()
    def hide(self):
        for t in (self._update_timer,self._play_timer):
            if t:self.after_cancel(t)
        self._update_timer=self._play_timer=None
        self.playing=False;self._shown=False
        self.deployment.cancel();self.place_forget()
    def home(self):
        self.app.role_home()
        if not self.app._role:self.hide()
    def close(self):
        self.hide();self.loader.close();self.thumbs.close();self.history_loader.close()
    def update_data(self,new):
        if new is self.data:return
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
        if new!=old:
            self.draw_tracks();self.receipts();self.refresh_strip()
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
            self.empty();return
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
        if not self.playing:self._blank(tr('Loading…','读取中…'))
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
            self.image_size=original
            self.canvas.delete('all')
            self.canvas.create_image(self.canvas.winfo_width()/2,self.canvas.winfo_height()/2,image=self.photo)
            row=self._selected()
            if row:self.frametext.set(f'{row.label} · {original[0]} × {original[1]}'+('  [A]' if self.compare else '')+('  1:1' if self.zoom else ''))
    def resize(self,e):
        self.request_frame()
    def select(self,i):
        if 0<=i<len(self.data.frames):
            self.follow=False;self.playing=False;self.compare=False;self.index=i;self.pan=(.5,.5)
            self.draw_tracks();self.request_frame()
    def step(self,delta):
        if self.index is not None:self.select(max(0,min(len(self.data.frames)-1,self.index+delta)))
    def jump_to(self):
        try:fid=int(self.jump.get().strip().lstrip('#'))
        except ValueError:return
        idx=next((i for i,r in enumerate(self.data.frames) if r.label.split(' / ')[0].lstrip('#')==str(fid)),None)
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
    def toggle_ab(self):
        if self.pin is not None:self.playing=False;self.compare=not self.compare;self.draw_tracks();self.request_frame()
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

    def update_tick(self):
        if not self._shown or self.app.closing:return
        self._update_timer=self.after(34 if self.playing else 110,self.update_tick)
        self.load_results();self.pump_strip()
        now=time.monotonic()
        a=self.app
        self.playbtn.config(text='\ue769' if self.playing else '\ue768')
        self.loopbtn.config(fg=AMBER if self.loop.get() else FG)
        self.follow_var.set(self.follow)
        if now-self._last_snapshot<.85:return
        self._last_snapshot=now
        self.deployment.tick()
        if not self._shown or a.closing:return
        co=a.c
        if not a.busy and (not co or hasattr(co,'status')):
            s=co.status() if co else {}
            self._last_state=s
            if self.pending and self.pending[0]==s.get('job') and s.get('mode')=='complete':
                job,kind,sig=self.pending;self.pending=None
                if kind=='trial':
                    self.trial=(job,sig);self.compare=False;self.follow=True;self.runtime.grid_remove()
                    self.note.set(tr('Check the test frame, then click Start render.','试帧已校验，请检查画面后点击开始渲染。'))
                else:
                    self.verified=None;self.note.set(s.get('results',''))
            old=self.data.job
            self.update_data(timeline.snapshot(co))
            if old!=self.data.job:
                self.marker.configure(text='A',fg=FG)
                if not self.data.job:self.timecode.set('');self.jump.set('')
            self.update_devices(s);self.update_errors(s);self.history(co)
            self.nodes.set(a._host_url+'  '+', '.join(r['name'] for r in s.get('workers',[]) if r.get('online')))
            self.draw_queue()
        s=self._last_state
        self.sync_controls()
        devnames=tuple(m.title.cget('text') for m in self.meters)
        if self._seen_devices!=devnames:
            self._seen_devices=devnames;self.draw_tracks()
        self.workname.set(Path(self.path.get()).name or s.get('title') or 'DualRender   '+VERSION)
        self.refresh_runtime(s)
        states={'running':tr('Rendering','渲染中'),'paused':tr('Paused','已暂停'),'complete':tr('Complete','已完成')}
        self.running.config(text='●  '+states[s['mode']]+f"  ({s['done']} / {s['total']})" if s.get('mode') in states else '',fg=GREEN if s.get('mode')=='running' else DIM)
        sc=self.sc or {};size=s.get('size') or ([sc['width'],sc['height']] if sc else None)
        fps=s.get('fps') or sc.get('fps')
        for lab,val in zip(self.labels,[self.engine_name.get() or '—',f'{size[0]} × {size[1]}' if size else '—',
                f'{fps:g} fps' if fps else '—',self.format.get() or 'PNG',a.output_root.get()]):
            lab.config(text=val if len(val)<22 else '…'+val[-20:])
        if now-self._last_disk>30:
            self._last_disk=now
            try:self._disk=f"{shutil.disk_usage(a.workspace_root.get()).free/2**30:.1f} GiB"
            except OSError:self._disk='—'
        self.footer.config(text=(f'{fps:g} fps    ' if fps else '')+tr('ETA ','预计剩余 ')+duration(s.get('eta'))+'      '+tr('Free ','磁盘可用 ')+self._disk)
        self.message.config(text=(self.note.get() if now-self.note_time<12 else '') or (tr('Press F1 for details','F1 查看详情') if not s.get('job') else s.get('title','')))
        log=a.log.get('end-40l','end-1c')
        if log!=self.logtext:
            self.logtext=log;self.log.config(state='normal');self.log.delete('1.0','end');self.log.insert('1.0',log);self.log.config(state='disabled');self.log.see('end')

def attach(app):
    theme.configure(app)
    st=ttk.Style(app)
    st.configure('DR.Treeview',background=PANEL,fieldbackground=PANEL,foreground=FG,rowheight=21,font=SMALL,borderwidth=0,relief='flat',bordercolor=PANEL,lightcolor=PANEL,darkcolor=PANEL)
    st.configure('DR.Treeview.Heading',font=SMALL,background=FIELD,foreground=FG,borderwidth=0)
    st.configure('DR.TCheckbutton',font=SMALL,background=PANEL)
    st.configure('DR.TEntry',font=FONT,fieldbackground=FIELD,foreground=FG,borderwidth=0)
    st.configure('DR.TCombobox',arrowcolor=FG,arrowsize=12,padding=(3,1))
    st.map('DR.TCombobox',fieldbackground=[('readonly',FIELD),('disabled',BAR)],foreground=[('readonly',FG),('disabled',DIM)])
    st.configure('DR.TEntry',fieldbackground='#303236',bordercolor='#17181b',lightcolor='#303236',darkcolor='#303236',padding=(4,2))
    st.map('DR.TCheckbutton',indicatorbackground=[('selected','#477fc5'),('!selected','#53555b')],indicatorforeground=[('selected','white')])
    app.title(tr('DualRender','双机渲染台')+'   '+VERSION)
    view=app._studio=Studio(app);app.show_studio=view.show
    # Full worker and maintenance remain available through the role selector.
    app.geometry(f'{min(1640,app.winfo_screenwidth()-36)}x{min(940,app.winfo_screenheight()-86)}')
    app.after_idle(lambda:app.state('zoomed') if app.state()=='normal' else None)


