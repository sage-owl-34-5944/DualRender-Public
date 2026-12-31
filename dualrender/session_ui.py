"""Explicit choices and visible shutdown for the host and standalone worker."""
import tkinter as tk
from tkinter import ttk
from .delivery import tr

def choose(parent,title,body,options):
    dialog=tk.Toplevel(parent)
    dialog.withdraw()
    dialog.transient(parent.winfo_toplevel())
    dialog.title(title)
    dialog.resizable(False,False)
    dialog.configure(bg='#24262a')
    result=[]
    def finish(key=None):
        result.append(key)
        dialog.destroy()
    dialog.protocol('WM_DELETE_WINDOW',finish)
    dialog.bind('<Escape>',lambda e:finish())
    tk.Label(dialog,text=body,fg='#e2e5ea',bg='#24262a',justify='left',wraplength=495,
             font=('Microsoft YaHei UI',10)).pack(padx=22,pady=20,anchor='w')
    line=tk.Frame(dialog,bg='#24262a')
    line.pack(padx=16,pady=(0,16),anchor='e')
    for key,label in options+[(None,tr('Cancel','取消'))]:
        b=ttk.Button(line,text=label,command=lambda k=key:finish(k))
        b.pack(side='left',padx=4)
    dialog.update_idletasks()
    host=parent.winfo_toplevel()
    dialog.geometry('+%d+%d'%(max(0,host.winfo_rootx()+(host.winfo_width()-dialog.winfo_reqwidth())//2),
        max(0,host.winfo_rooty()+(host.winfo_height()-dialog.winfo_reqheight())//2)))
    dialog.deiconify()
    dialog.grab_set()
    b.focus_set()
    dialog.wait_window()
    return result[0] if result else None

def exit_choice(parent):
    return choose(parent,tr('Exit DualRender','退出双机渲染台'),
        tr('Stop this computer’s render now or finish the current frame? Verified frames are kept. Other computers can finish their current frame.',
           '立即停止会中断本机正在渲染的帧，未完成的帧可重新领取。已校验的图片保留。其他电脑可以完成当前帧。'),
        [('stop',tr('Stop now and exit','立即停止并退出')),('drain',tr('Finish frame and exit','渲完本帧再退出'))])

def closing(parent,worker,immediate):
    panel=tk.Frame(parent,bg='#191b20')
    panel.place(x=0,y=0,relwidth=1,relheight=1)
    panel.lift()
    center=tk.Frame(panel,bg='#191b20')
    center.place(relx=.5,rely=.5,anchor='center')
    lab=tk.Label(center,bg='#191b20',fg='#f1f3f6',font=('Microsoft YaHei UI',12))
    lab.pack(pady=10)
    def stop():
        from .continuity import interrupt
        interrupt(worker)
        button.pack_forget()
        lab.config(text=tr('Stopping local render and releasing resources…','正在停止本机渲染并释放资源…'))
    button=ttk.Button(center,text=tr('Stop now','立即停止本机渲染'),command=stop)
    if immediate:stop()
    else:
        worker.halt()
        lab.config(text=tr('Finishing the current frame. DualRender will close automatically.','正在完成当前帧，结束后自动退出。'))
        button.pack(pady=8)
    parent.update_idletasks()

