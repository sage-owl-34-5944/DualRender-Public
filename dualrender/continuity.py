"""Workspace continuity and non-blocking UI actions."""
from pathlib import Path
import json, time, threading
from tkinter import messagebox
from . import VERSION
from .delivery import tr
from .tasks import background

def history_hint(root):
    try:
        data=json.loads((Path(root)/'active.json').read_text('utf-8-sig'))
        return tr('Last job  ','上次任务  ')+str(data.get('job',''))[:16]
    except FileNotFoundError:
        return tr('Open a project or start the host','导入工程或启动主机')
    except (ValueError,OSError,AttributeError):
        return tr('Check workspace','请检查工作目录')

def interrupt(w):
    if not w or getattr(w,'_stopping',False):return
    w._stopping=True
    def stop():
        try:w.interrupt()
        finally:w._stopping=False
    threading.Thread(target=stop,daemon=True).start()

def check_progress(c):
    from .audit import inspect_job
    with c.lock:
        s=c.state
        if not s:return None
        job=s['job']
        live=s['mode']=='running' or any(f['status']=='leased' for f in s['frames'])
    if live:return dict(live=True,**c.status())
    audit=inspect_job(c.root,job)
    with c.lock:
        if c.state is not s or s['mode']=='running' or any(f['status']=='leased' for f in s['frames']):
            raise ValueError(tr('Job changed. Refresh again.','任务状态已变化，请重新检查。'))
        if any(audit['counts'][k] for k in ('conflict','unreadable','corrupt')) or audit['bad_assets']:
            c.blocked_job=job
            raise ValueError(tr('Check files before resuming.','文件异常，处理后请重新检查。')+'\n'+
                str(audit['bad_assets'])+'\n'+str({k:v for k,v in audit['ranges'].items() if k in ('conflict','corrupt','unreadable')}))
        c.reconcile()
        c.blocked_job=None
        return dict(live=False,**c.status())

class Continuity:
    def quick_host(self):
        a=self.app
        if a.starting or a.busy or a.closing:return
        if a.c:return self.refresh_job()
        self.local.set(True)
        a.host_start(local_only=True)

    def quick_state(self,s):
        a=self.app
        busy=a.busy or a.closing or a.starting or self.loading
        self.start_host_btn.config(state='disabled' if busy or a.c else 'normal')
        self.audit_btn.config(state='normal' if not busy and a.c and s.get('job') else 'disabled')
        label=(tr('Checking…','正在检查…') if a.busy or a.starting else
            (f"{s['done']} / {s['total']}   ·   "+tr('Left ','剩余 ')+str(s['total']-s['done'])) if s.get('job') else
            tr('Host ready','主机已就绪') if a.c else self.last_hint)
        self.recent_label.config(text=label)
        paused=s.get('mode')=='paused'
        self.continue_btn.config(state='normal' if paused and not busy else 'disabled')
        self.main_button.config(text=tr('▶  Resume','▶  继续渲染') if paused else tr('▶  Start render','▶  开始渲染'))

    def refresh_job(self):
        a=self.app
        if not a.c:return self.quick_host()
        if a.busy or a.closing or a.starting:return
        co=a.c
        def done(s):
            if not s:
                self.note.set(tr('No active job. See history.','没有当前任务，请查看历史。'));return
            a.last_job=s['job'];a.save_settings()
            self._last_snapshot=0
            msg=(tr('Live progress','实时进度') if s['live'] else tr('Files verified','已核对磁盘文件'))
            msg+=f"   {s['done']} / {s['total']}   "+tr('Left ','剩余 ')+str(s['total']-s['done'])
            msg+=tr('   Failed ','   失败 ')+str(s.get('failed',0))
            self._audit_job=s['job'];self._audit_until=time.monotonic()+15;self._audit_result=msg
            self.note.set(msg);a.report(msg);a.show_status(s)
            self.quick_state(s)
            self.recent_label.config(text=msg.split('   ')[0]+f"   {s['done']} / {s['total']}")
        self.note.set(tr('Checking saved frames…','正在核对已有帧…'))
        self.work(lambda:check_progress(co),done)

    def full_worker(self):
        a=self.app
        if a.c or a.worker_active() or a.starting or a.busy or a._link_wait:
            return messagebox.showinfo('DualRender',tr('Use this on the second PC before starting a host.','请在副机上、未启动主机时使用此入口。'),parent=self)
        self.hide();a.choose_role(1)

    def stop_local(self):
        a=self.app
        if a.closing or not a.c:return
        status=a.c.status()
        peers=[w for w in status['workers'] if w['online'] and w['node'] not in status.get('viewers',[]) and getattr(a.c,'only_node',None) in (None,w['node']) and w['node']!=a.worker_node.get() and w.get('version')==VERSION]
        if not a.worker_active() and peers:return
        text=(tr('Stop this PC now? Other workers will keep rendering.','立即停止本机？其他副机继续接单。') if peers else
              tr('Stop local rendering and pause dispatch? Verified frames stay saved.','当前只有本机，将停止本机并暂停派发。保留已校验帧，确认停止？'))
        if not messagebox.askyesno('DualRender',text,parent=self,default='no'):return
        if not peers and a.c.state:a.c.mode('paused')
        if a.worker_active():interrupt(a.worker)
        if peers:self.local.set(False)
        self._last_snapshot=0

    def switch_host(self):
        a=self.app
        if a.busy or a.starting or a.closing or a.link_busy or a._link_wait or self.loading:return
        s=a.c.status()
        if s.get('mode')=='running' or s.get('queue_running') or s.get('leased') or (a.worker_active() and a.worker.task):
            return self.deploy_note.set(tr('Pause dispatch and wait for the current frame to finish, then deploy again.',
                '请先暂停派发，等本帧回传完成再部署副机。'))
        if not messagebox.askyesno('DualRender',tr('Switch to LAN? Verified frames stay saved.','切换到局域网主机？已校验帧会保留。'),parent=self):return
        if a.worker_active():a.worker.halt()
        end=time.monotonic()+20
        def wait():
            if a.closing:return
            if a.worker_active():
                if time.monotonic()>end:return self.deploy_note.set(tr('Worker is busy. Try again later.','仍在等待本机结束，请稍后重试。'))
                self.deploy_note.set(tr('Waiting for local tasks…','正在等待本机任务结束…'))
                self.after(200,wait);return
            if not a.host_release():return self.deploy_note.set(tr('Host busy. Try again.','主机忙，请稍后重试。'))
            self.deployment.start()
            self._last_snapshot=0
        wait()

    def remote_check(self,kind,s):
        a=self.app
        if not getattr(self,'network_requested',False) or kind=='enqueue':return True
        ready=[w for w in s.get('workers',[]) if w.get('online') and w.get('version')==VERSION and w['node']!=a.worker_node.get() and w['node'] not in s.get('viewers',[])]
        if not ready:
            self.network()
            self.deploy_note.set(tr('Pair a matching Worker and click Join, or select Local only.','请先配对同版本副机并接单，或点“仅用本机”。'))
            return False
        meta=a.c.runtime_info() or {}
        if self.sc and (meta.get('engine_sha')!=self.sc['engine_sha'] or not meta.get('components')):
            self.network();self.pack_engine();return False
        if kind=='start' and self.trial_ready():
            owner=self._selected().owner
            if owner not in [w['node'] for w in ready]:
                self.note.set(tr('Test a frame on the connected Worker first.','请先让已连接的副机试渲一帧。'))
                return self.remote_trial(ready[0]['node'])
        return True

    def remote_trial(self,node):
        a=self.app
        if not messagebox.askyesno('DualRender',tr('Run one verification frame on the worker first?','本机试帧不能代替副机验收。现在让副机单独试一帧？'),parent=self):return False
        self.target_worker=node
        self.run('trial')
        return False

    def local_only(self):
        a=self.app
        if a.busy or a.starting or a.closing:return
        if a.c and a.c.status().get('mode')=='running':return
        self.network_requested=False
        self.local.set(True)
        if a.c:a.c.only_node=a.worker_node.get()
        else:self.quick_host()
        self.note.set(tr('This PC only','仅用本机'))

