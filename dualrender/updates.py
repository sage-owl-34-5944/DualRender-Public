"""Optional release checks. Only exact official language assets with a digest."""
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile
import urllib.parse
import urllib.request
from . import APP, VERSION
from .delivery import unpack, tr

REPO = 'sage-owl-34-5944/DualRender-Public'
API = 'https://api.github.com/repos/'+REPO+'/releases/latest'
LANG = tr('English','Chinese')
GUI = tr('DualRender-GUI.exe','双机渲染台.exe')
ALLOWED = {'github.com','release-assets.githubusercontent.com','objects.githubusercontent.com','api.github.com'}

def trusted(url):
    u = urllib.parse.urlsplit(url)
    if u.scheme!='https' or u.netloc not in ALLOWED:
        raise ValueError('Unexpected release URL')
    return url

class Redirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        if req.full_url==API:
            raise ValueError('Unexpected API redirect')
        return super().redirect_request(req,fp,code,msg,headers,trusted(newurl))

def open_url(url, timeout):
    return urllib.request.build_opener(Redirect()).open(
        urllib.request.Request(trusted(url),headers={'User-Agent':'DualRender/'+VERSION}),timeout=timeout)

def select(data):
    tag = data.get('tag_name','')
    if not re.fullmatch(r'v\d+\.\d+\.\d+', tag) or data.get('draft') is not False or data.get('prerelease') is not False:
        return
    if tuple(map(int,tag[1:].split('.'))) <= tuple(map(int,VERSION.split('.'))):
        return
    name = f'DualRender-{tag}-{LANG}-Public-Windows.zip'
    url = f'https://github.com/{REPO}/releases/download/{tag}/{name}'
    for a in data.get('assets',[]):
        if a.get('name')!=name or a.get('browser_download_url')!=url or a.get('state')!='uploaded':
            continue
        if not re.fullmatch('sha256:[0-9a-f]{64}',a.get('digest') or '') or not 0<a['size']<=1<<30:
            raise ValueError('Missing release SHA-256 / size')
        return dict(tag=tag,url=url,size=a['size'],digest=a['digest'][7:],notes=data.get('body') or tag)
    raise ValueError('No matching release package')

def latest():
    with open_url(API,6) as r:
        return select(json.loads(r.read(2<<20)))

def stage(info, parent):
    from .storage import writable_path
    parent = writable_path(parent)
    if not re.fullmatch(r'v\d+\.\d+\.\d+',info['tag']):
        raise ValueError('Invalid release tag')
    target = parent/('DualRender-'+info['tag']+'-'+LANG)
    if target.exists():
        raise FileExistsError(target)
    with tempfile.TemporaryDirectory(dir=parent) as td:
        archive, folder = Path(td)/'package.zip', Path(td)/'app'
        h = hashlib.sha256()
        with open_url(info['url'],45) as r, archive.open('xb') as f:
            while block := r.read(1<<20):
                if f.tell()+len(block)>info['size']:
                    raise ValueError('Release size mismatch')
                h.update(block)
                f.write(block)
        if archive.stat().st_size!=info['size'] or h.hexdigest()!=info['digest']:
            raise ValueError('Release integrity check failed')
        unpack(archive,folder,2<<30)
        for name in (GUI,'dualrender.exe','DualRender-Worker.exe','_gui/python312.dll','_cli/python312.dll'):
            if not (folder/name).is_file():
                raise ValueError('Incomplete package: '+name)
        folder.rename(target)
    return target/GUI

def idle(app):
    if app.busy or app.starting or app.closing or app.link_busy or app.worker_active() or app._link_wait:
        return False
    if getattr(getattr(app,'_rehearsal',None),'running',False):
        return False
    # Do not race another controller or an incoming assignment.
    return not app.server and not app.c and not getattr(app,'_deploying',False)

def check(app, manual=False):
    from tkinter import Toplevel, Text, messagebox, ttk
    from .tasks import background
    if getattr(app,'_checking',False):
        return
    app._checking = True
    def finished(info, error):
        app._checking = False
        if error or not info:
            msg = str(error) if error else tr('Up to date','已是最新版本')
            app.report(msg)
            if manual:
                messagebox.showinfo(APP,msg,parent=app)
            return
        win = Toplevel(app)
        win.title(tr('Optional update','可选更新'))
        ttk.Label(win,text=f'{APP}   v{VERSION}   →   {info["tag"]}    ·    {info["size"]/2**20:.1f} MiB',
                  font=('Segoe UI',13,'bold')).pack(padx=20,pady=14)
        body = Text(win,width=60,height=13,wrap='word',padx=12,pady=10)
        body.pack(padx=15)
        body.insert('1.0',info['notes'])
        body.configure(state='disabled')
        note = ttk.Label(win,wraplength=430)
        note.pack(pady=8)
        def ready(path,err):
            app.busy = False
            if err:
                note.configure(text=str(err))
                win.protocol('WM_DELETE_WINDOW',win.destroy)
                return
            note.configure(text=str(path))
            if idle(app) and messagebox.askyesno(APP,tr('Switch now? Keep this folder for rollback.','现在切换？旧目录保留，可直接回退。'),parent=win) and idle(app):
                try:
                    if not app.save_settings():
                        raise OSError(tr('Could not save settings. Open the new folder manually.', '无法保存设置，请手动打开新版目录。'))
                    subprocess.Popen([str(path)],cwd=path.parent,env=dict(os.environ,PYINSTALLER_RESET_ENVIRONMENT='1'))
                    app.destroy()
                    return
                except OSError as exc:
                    note.configure(text=str(exc))
            win.protocol('WM_DELETE_WINDOW',win.destroy)
        def install():
            if not idle(app):
                return note.configure(text=explain)
            app.busy = True
            button.configure(state='disabled')
            win.protocol('WM_DELETE_WINDOW',lambda:None)
            note.configure(text=tr('Downloading and verifying…','正在下载并核验…'))
            background(app,lambda: stage(info,Path(sys.executable).resolve().parent.parent),ready)
        explain = tr('Update before starting a host or joining a job. Restart when idle.', '请在启动主机或接单前更新。任务结束后重启软件即可检查。')
        button = ttk.Button(win,text=tr('Update now','立即更新'),command=install)
        button.pack(pady=(0,14))
        if not idle(app) or not getattr(sys,'frozen',False):
            button.configure(state='disabled')
            note.configure(text=explain if getattr(sys,'frozen',False) else tr('Source build · manual update','源码运行，请手动更新'))
    background(app,latest,finished)
