"""Compact, neutral editing-workstation palette; no changes to the classic controls."""
from tkinter import ttk
BG='#202124'; PANEL='#292b2f'; DARK='#151619'; LINE='#3d4146'
TEXT='#e6e7e8'; MUTED='#acb0b4'; ACCENT='#589ac1'; GREEN='#61a78a'; WARN='#d0a15a'; RED='#d47770'
def configure(root):
    s=ttk.Style(root)
    for name in ('Frame','Label','Checkbutton','Radiobutton','Separator'):
        s.configure('DR.T'+name,background=PANEL,foreground=TEXT,font=('Segoe UI',10))
    s.configure('DR.TButton',background=LINE,foreground=TEXT,bordercolor=LINE,lightcolor=LINE,darkcolor=LINE,focuscolor=ACCENT,padding=(7,3),font=('Segoe UI',10))
    s.map('DR.TButton',background=[('active','#4a4e54'),('disabled',PANEL)],foreground=[('disabled','#929598')])
    s.configure('DRAccent.TButton',background='#315b73',foreground=TEXT,bordercolor=ACCENT,lightcolor=ACCENT,darkcolor=ACCENT,focuscolor=TEXT,padding=(7,3),font=('Segoe UI',10))
    s.map('DRAccent.TButton',background=[('active','#487f9d'),('disabled',PANEL)],foreground=[('disabled',MUTED)])
    for widget in ('Entry','Combobox'):
        s.configure('DR.T'+widget,fieldbackground=DARK,background=LINE,foreground=TEXT,bordercolor=LINE,lightcolor=LINE,darkcolor=LINE,insertcolor=TEXT)
        s.map('DR.T'+widget,fieldbackground=[('readonly',DARK),('disabled',PANEL)],foreground=[('readonly',TEXT),('disabled',MUTED)])
    for widget in ('Checkbutton','Radiobutton'):
        s.map('DR.T'+widget,background=[('active',PANEL)],foreground=[('active',TEXT)])
    s.configure('DR.Treeview',background=BG,fieldbackground=BG,foreground=TEXT,rowheight=25,bordercolor=LINE,font=('Segoe UI',9))
    s.configure('DR.Treeview.Heading',background=LINE,foreground=TEXT,lightcolor=LINE,darkcolor=LINE,bordercolor=LINE,font=('Segoe UI',9))
    s.map('DR.Treeview',background=[('selected','#354d60')],foreground=[('selected',TEXT)])
    s.configure('DR.Horizontal.TProgressbar',background=ACCENT,troughcolor=DARK,bordercolor=LINE,lightcolor=ACCENT,darkcolor=ACCENT)

def dark_title(window):
    # Per-window caption only (Windows 11); unsupported platforms keep their native title.
    import sys
    if sys.platform!='win32':return
    try:
        import ctypes
        window.update_idletasks()
        hwnd=ctypes.windll.user32.GetAncestor(window.winfo_id(),2)
        for attr,color in ((35,0x242120),(36,0xe8e7e6)):
            value=ctypes.c_int(color)
            ctypes.windll.dwmapi.DwmSetWindowAttribute(hwnd,attr,ctypes.byref(value),ctypes.sizeof(value))
    except Exception:pass
