"""Bounded work queues and transactional image handoff."""
from collections import OrderedDict
import os, time, uuid, hashlib, threading, shutil, secrets, contextlib, itertools
from pathlib import Path
from . import VERSION, outputs, outbox, telemetry
from .delivery import tr

class Index:
    """Rebuild after bulk changes, update in place for leases and commits."""
    def __init__(self,s):
        self.state=s
        self.rows={};self.pending=OrderedDict();self.active={};self.failed={};self.changes=set()
        self.owners={}
        self.positions={}
        self.preview=None
        for i,f in enumerate(s['frames']):
            k=f['id'];self.rows[k]=f;self.positions[k]=i
            self.mark(f)
        self.changes.clear()

    def mark(self,f,*,expired=False):
        k=f['id']
        retry=expired and k in self.active
        self.changes.add(k)
        for group in (self.pending,self.active,self.failed):group.pop(k,None)
        if f['status']=='pending':
            (self.failed if f['tries']>=5 else self.pending)[k]=f
            if retry and k in self.pending:self.pending.move_to_end(k,last=False)
        elif f['status']=='leased':self.active[k]=f
        elif f['status']=='done' and f.get('owner'):
            self.owners[f['owner']]=self.owners.get(f['owner'],0)+1

    @property
    def done(self):
        return len(self.rows)-len(self.active)-len(self.pending)-len(self.failed)

def index(c):
    x=getattr(c,'_index',None)
    if x is None or x.state is not c.state:
        x=c._index=Index(c.state)
    return x

class Dispatch:
    only_node=None
    blocked_job=None
    def reap(self):
        if not self.state:return False
        x=index(self);now=time.time();changed=False
        for f in list(x.active.values()):
            if f['until']<now:
                f.update(status='pending',owner='',lease='',until=0)
                x.mark(f,expired=True);changed=True
        return changed

    def claim(self,node,name,detail,hardware=None,version=VERSION,*,trailing='',capacity=0,frames_only=False):
        from .core import LEASE
        with self.lock:
            self.seen(node,name,detail,hardware,version)
            self.reap()
            s=self.state
            if version!=VERSION:
                return {'mode':'upgrade','version':VERSION}
            if not s or s['mode']!='running':
                return {'mode':s['mode'] if s else 'none','job':s['job'] if s else ''}
            if self.blocked_job==s['job'] or (self.only_node and self.only_node!=node) or (frames_only and s['driver']!='frames'):
                return dict(mode='waiting',job=s['job'])
            try:outputs.frames(self.root,s,check=True)
            except ValueError:
                self.mode('paused');raise
            x=index(self)
            active=[f for f in x.active.values() if f['owner']==node]
            if active and not (len(active)==1 and trailing and active[0]['lease']==trailing and s['driver']=='frames'):
                return dict(mode='busy',job=s['job'])
            if not x.pending:return dict(mode='waiting',job=s['job'])
            count=self._batch_size(node,len(x.pending))
            if capacity:count=min(count,max(1,int(capacity)))
            batch=list(itertools.islice(x.pending.values(),count))
            lease=secrets.token_hex(16);now=time.time()
            for f in batch:
                f.update(status='leased',owner=node,lease=lease,until=now+LEASE,tries=f['tries']+1,started=now)
                x.mark(f)
            self._journal({'e':'tries','n':{str(f['id']):f['tries'] for f in batch}})
            keys=('id','j','k','n') if s['layout']=='shot' else ('id','frame')
            return dict(mode='work',pack_png=bool(s.get('options',{}).get('pack_png')),epoch=outbox.epoch(self),job=s['job'],lease=lease,driver=s['driver'],
                        layout=s['layout'],profile=s.get('profile',''),assets=s['assets'],size=s['size'],
                        engine=s['engine'],engine_sha=s['engine_sha'],frames=[[f[k] for k in keys] for f in batch])

    def heartbeat(self,node,name,detail,job='',lease='',hardware=None,progress=None,version=VERSION):
        from .core import LEASE
        with self.lock:
            self.seen(node,name,detail,hardware,version);self.reap()
            s=self.state
            if not s:return dict(mode='none',valid=False)
            rows=[f for f in index(self).active.values() if f['owner']==node and f['lease']==lease] if job==s['job'] else []
            if rows:
                self.workers[node]['progress']=telemetry.checked(progress,{f['id'] for f in rows})
                until=time.time()+LEASE
                for f in rows:f['until']=until
            return dict(mode=s['mode'],valid=bool(rows))

    def release(self,node,job,lease,why):
        with self.lock:
            if self.state and self.state['job']==job:
                x=index(self);changed={}
                for f in list(x.active.values()):
                    if f['owner']==node and f['lease']==lease:
                        if why=='paused':f['tries']=max(0,f['tries']-1)
                        f.update(status='pending',owner='',lease='',until=0)
                        x.mark(f);changed[str(f['id'])]=f['tries']
                if changed:self._journal({'e':'tries','n':changed})
            return {'ok':True}

    def _target(self,node,job,lease,fid,digest):
        self.reap();s=self.state
        if not s or job!=s['job']:raise ValueError(tr('Job changed','任务已变更'))
        f=index(self).rows.get(fid)
        if not f or not lease or f['owner']!=node or f['lease']!=lease or f['status'] not in ('leased','done'):
            raise ValueError(tr('Lease expired','租约失效'))
        if f['status']=='done' and f['digest']!=digest:raise ValueError(tr('Image mismatch','重复回传内容不符'))
        try:outputs.frames(self.root,s,check=True)
        except ValueError:
            self.mode('paused');raise
        return s,f,self.images(fid)

    def upload(self,node,job,lease,fid,digest,data,dur=None,*,length=None):
        from .core import MAX_IMAGE, verify_image
        try:
            with self.lock:
                s,f,p=self._target(node,job,lease,fid,digest)
                generation=outbox.epoch(self)
        except ValueError:
            if length is not None:
                # Drain a bounded rejected request before sending HTTP 409 on Windows.
                while length:
                    piece=data.read(min(524288,length))
                    if not piece:break
                    length-=len(piece)
            raise
        tmp=p.with_name(p.stem+'.'+uuid.uuid4().hex+'.partial.png')
        h=hashlib.sha256()
        local=isinstance(data,Path)
        n=data.stat().st_size if local else len(data) if length is None else length
        if not 0<n<=MAX_IMAGE:raise ValueError('PNG size')
        try:
            if local:
                # Keep the outbox entry recoverable through commit, including across volumes.
                try:os.link(data,tmp)
                except OSError:shutil.copyfile(data,tmp)
                with tmp.open('rb') as stream:h=hashlib.file_digest(stream,'sha256')
            else:
                with tmp.open('xb') as sink:
                    remaining=n
                    while remaining:
                        piece=data if length is None else data.read(min(524288,remaining))
                        if not piece:raise ValueError('Incomplete PNG')
                        h.update(piece);sink.write(piece);remaining-=len(piece)
            if h.hexdigest()!=digest:raise ValueError(tr('Transfer validation failed','传输校验失败'))
            if not verify_image(tmp,'',s.get('size')):raise ValueError(tr('Invalid PNG or dimensions','PNG 无效或分辨率错误'))
            with self.lock:
                current,row,path=self._target(node,job,lease,fid,digest)
                if current is not s or row is not f or path!=p or generation!=outbox.epoch(self):
                    raise ValueError(tr('Snapshot changed','快照已变更'))
                if f['status']=='done':return dict(ok=True,already=True,mode=s['mode'])
                now=time.time()
                try:duration=float(dur) if dur not in (None,'') else now-f.get('started',now)
                except (TypeError,ValueError):duration=0
                duration=max(0.,min(duration,86400.))
                side=p.with_suffix('.sha256')
                side_tmp=tmp.with_suffix('.digest')
                try:
                    side_tmp.write_text(digest,'ascii')
                    os.replace(tmp,p);os.replace(side_tmp,side)
                finally:side_tmp.unlink(missing_ok=True)
                self._journal(dict(e='done',fid=fid,owner=node,digest=digest,dur=round(duration,2),bytes=n))
                f.update(status='done',digest=digest,until=0,dur=duration,arrival=now,received_bytes=n)
                if self.verified:self.verified.record(fid,p,digest)
                self._preview_latest=(job,fid)
                self.done_log.append((now,duration,node))
                if duration>0:self._node_durs.setdefault(node,[]).append(duration)
                x=index(self);x.mark(f)
                if x.done==len(x.rows):
                    s['mode']='complete';self._close_run()
                return dict(ok=True,mode=s['mode'])
        finally:tmp.unlink(missing_ok=True)

def identity(p):
    stat=p.stat()
    return (stat.st_dev,stat.st_ino,stat.st_size,stat.st_mtime_ns,stat.st_ctime_ns)

def fetch(w,job,name,base,meta):
    from .core import sha
    target=base/name
    if target.is_symlink() or target.resolve().parent!=base:raise ValueError('Invalid asset path')
    stamp=base/(name+'.ok')
    if stamp.is_symlink() or stamp.resolve().parent!=base:raise ValueError('Invalid stamp path')
    cache=w.__dict__.setdefault('_asset_cache',{})
    if target.is_file() and stamp.is_file() and stamp.read_text('ascii').strip()==meta['sha']:
        key=identity(target)
        if key[2]==meta['size'] and (cache.get(name)==(target,meta['sha'],key) or sha(target)==meta['sha']):
            if identity(target)==key:
                cache[name]=(target,meta['sha'],key)
                return
    from . import delta
    host=getattr(w,'local_host',None)
    if host:
        with host.lock:
            if host.state['job']!=job:raise ValueError('Job changed')
            origin=host.jobdir()/'assets'/name
        tmp=target.with_suffix('.'+uuid.uuid4().hex+'.part')
        try:
            shutil.copyfile(origin,tmp)
            if sha(tmp)!=meta['sha']:raise ValueError('Asset mismatch')
            os.replace(tmp,target)
        finally:tmp.unlink(missing_ok=True)
    elif name!='model.blend' or not delta.reuse(w,job,target,meta):
        w.client.download(f'/api/asset/{job}/{name}',target,meta)
    if name=='model.blend':delta.remember(w,target,meta)
    stamp.write_text(meta['sha'],'ascii')
    cache[name]=(target,meta['sha'],identity(target))

def sample_memory(w):
    from .resident import memory,pressure
    if getattr(w,'_mem_thread',None) and w._mem_thread.is_alive():return
    def sample():
        while not w._finished.is_set():
            session=w.session
            if session is not None:
                m=memory()
                if m and session is w.session:
                    session.memory=(session.memory+[m])[-3:]
                    if pressure(session.memory):session.reload_for_memory=True
            if w._finished.wait(3):break
    w._mem_thread=threading.Thread(target=sample,daemon=True)
    w._mem_thread.start()


def transfer(w,fid,job,lease,p,dur):
    host=getattr(w,'local_host',None)
    if host is None:return w.client.put(fid,w.node,job,lease,p,dur=dur)
    from .core import sha
    digest=p.stem.rsplit('-',1)[-1] if p.parent==w.workspace.root/'Outbox' else sha(p)
    return host.upload(w.node,job,lease,fid,digest,p,dur)

def tail_active(w):
    return getattr(w,'_tail',None) is not None and w._tail.thread.is_alive()

class Tail:
    """One durable last frame can overlap the next batch. Never owns the next workspace."""
    def __init__(self,w,task,fid,p,dur):
        self.job=task['job'];self.lease=task['lease']
        self.client=w.client
        self.path=p
        self.thread=threading.Thread(target=self.send,args=(w,fid,dur),daemon=True)
    def send(self,w,fid,dur):
        try:
            result=self.client.put(fid,w.node,self.job,self.lease,self.path,dur=dur)
            if result.get('ok') is True:
                self.path.unlink(missing_ok=True)
                w.report(tr('Verified frame ','已校验帧 ')+str(fid))
                return
        except Exception as e:
            w.report(tr('Saved in Outbox: ','已保留待回传帧：')+str(e)[:160])
        try:self.client.json('/api/release',{**w.info(),'job':self.job,'lease':self.lease,'why':'paused'},timeout=4)
        except Exception:pass

def send_last(w,task,fid,path,dur,done):
    if not w.pipeline or not w._batch_loop or w.stop.is_set() or getattr(w,'local_host',None) or 'epoch' not in task:
        return w._put_frame(fid,task['job'],task['lease'],path,dur,done)
    if tail_active(w):
        w._tail.thread.join()
    if w.stop.is_set() or w._lease_lost.is_set():
        outbox.persist(w,fid,task['job'],task['lease'],path)
        return False
    from .pngpack import maybe
    maybe(task,path)
    p=outbox.persist(w,fid,task['job'],task['lease'],path)
    tail=w._tail=Tail(w,task,fid,p,dur)
    tail.thread.start()
    # 'done' is batch-local output bookkeeping. Only the host can mark a frame verified.
    done.add(fid)
    return True

def renew_tail(w):
    if tail_active(w):
        t=w._tail
        try:t.client.json('/api/tail',{**w.info(),'job':t.job,'lease':t.lease},timeout=4)
        except Exception:pass

def extend(c,node,job,lease):
    from .core import LEASE
    with c.lock:
        c.reap()
        if c.state and c.state['job']==job:
            rows=[r for r in index(c).active.values() if r['lease']==lease and r['owner']==node]
            if len(rows)==1:
                rows[0]['until']=time.time()+LEASE
                return dict(valid=True)
    return dict(valid=False)

def request(w):
    data=w.info()
    data['frames_only']=w.frames_only
    tail=w._tail if tail_active(w) else None
    if tail:data['trailing']=tail.lease
    if w.pipeline:
        folder=w.workspace.root/'Outbox'
        count=size=0
        current=tail.job if tail else getattr(w.workspace,'job','')
        for p in folder.glob('*.png'):
            if p.is_symlink() or (current and not p.name.startswith(current+'-')):continue
            try:size+=p.stat().st_size
            except FileNotFoundError:continue
            count+=1
        free=shutil.disk_usage(w.workspace.root).free
        slots=min(12-count,(1536*2**20-size)//(96*2**20),max(0,free-128*2**20)//(96*2**20))
        if slots<1:
            w.detail=tr('Waiting for upload space. Check Outbox and disk.','等待回传空间，请检查待回传图片及可用磁盘。')
            w.stop.wait(1)
            return dict(mode='busy',job=w.workspace.job)
        data['capacity']=slots
    response=w.client.json('/api/claim',data,timeout=10)
    if response['mode']=='upgrade':
        w.stop.set()
        raise RuntimeError(tr('Version mismatch. Download the matching Worker.','版本不匹配，请下载同版本副机。'))
    return response

