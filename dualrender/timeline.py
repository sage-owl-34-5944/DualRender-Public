"""Read-only frame review. All filesystem image decoding stays off Tk's thread."""
from collections import OrderedDict
from dataclasses import dataclass
import hashlib
from pathlib import Path
import queue
import threading
from PIL import Image
from . import outputs
@dataclass(frozen=True)
class Frame:
    fid:int
    label:str
    state:str
    digest:str
    owner:str=""
    arrival:float=0
    size:int=0
@dataclass(frozen=True)
class Timeline:
    job:str
    folder:Path
    frames:tuple
    fps:float
    latest:int|None=None
    @staticmethod
    def empty():
        return Timeline('',Path('.'),(),24.)
def make_frame(f,shot):
    return Frame(int(f['id']),
        f"#{f['id']} / S{f.get('j','?')}.{f.get('k','?')}" if shot else f"#{f.get('frame',f['id'])}",
        'failed' if f['status']=='pending' and f.get('tries',0)>=5 else f['status'],
        str(f.get('digest','')),str(f.get('owner','')),float(f.get('arrival',0)),int(f.get('received_bytes',0)))

def snapshot(co):
    from .flow import index
    if co is None:return Timeline.empty()
    with co.lock:
        s=co.state
        if not s:return Timeline.empty()
        idx=index(co)
        previous=idx.preview
        if previous is not None and not idx.changes:return previous
        shot=s.get('layout')=='shot'
        changes=idx.changes
        idx.changes=set()
        if previous is not None:
            edits=[(idx.positions[k],dict(idx.rows[k])) for k in changes]
        else:
            initial=[dict(f) for f in s['frames']]
        fps=float(s.get('fps') or 24)
        recent=getattr(co,'_preview_latest',None)
        folder=outputs.frames(co.root,s)
    if previous is not None:
        rows=list(previous.frames)
        for pos,values in edits:rows[pos]=make_frame(values,shot)
    else:rows=[make_frame(f,shot) for f in initial]
    view=Timeline(s['job'],folder,tuple(rows),fps if 1<=fps<=240 else 24.,
                  recent[1] if recent and recent[0]==s['job'] else None)
    with co.lock:
        if idx.preview is previous:idx.preview=view
        else:idx.preview=None
    return view
def bins(rows,width):
    """At most one rectangle per horizontal pixel; preserve failures and gaps."""
    n=len(rows);width=max(1,int(width))
    if not n:return []
    rank={'done':0,'pending':1,'leased':2,'failed':3}
    count=min(n,width)
    out=[]
    for i in range(count):
        a=i*n//count;b=max(a+1,(i+1)*n//count)
        state=max((r.state for r in rows[a:b]),key=lambda x:rank.get(x,1))
        out.append((i*width/count,(i+1)*width/count,state))
    return out
def next_done(rows,index,step=1,loop=False):
    n=len(rows)
    if not n:return None
    for off in range(1,n+1):
        k=index+step*off
        if not loop and not 0<=k<n:return None
        k%=n
        if rows[k].state=='done':return k
    return None
def choose_index(rows,x,width):
    if not rows:return None
    return max(0,min(len(rows)-1,int(float(x)/max(1,width)*len(rows))))
@dataclass(frozen=True)
class Request:
    job:str
    fid:int
    path:Path
    digest:str
    viewport:tuple
    zoom:bool
    center:tuple
class Loader:
    """A single daemon decoding worker, latest-request wins; bounded image cache."""
    def __init__(self,max_bytes=24*1024*1024):
        self.pending=queue.Queue(maxsize=1)
        self.results=queue.Queue(maxsize=2)
        self.cache=OrderedDict()
        self.max_bytes=max_bytes
        self.bytes=0
        self.closed=False
        threading.Thread(target=self._run,daemon=True).start()
    def request(self,req):
        if self.closed:return
        try:self.pending.get_nowait()
        except queue.Empty:pass
        try:self.pending.put_nowait(req)
        except queue.Full:pass
    def clear(self):
        try:self.pending.get_nowait()
        except queue.Empty:pass
    def close(self):
        self.closed=True
        self.clear()
        try:self.pending.put_nowait(None)
        except queue.Full:pass
    def _run(self):
        while not self.closed:
            req=self.pending.get()
            if req is None:return
            try:value=self.load(req)
            except Exception as exc:value=(None,str(exc)[:180],None)
            if self.closed:return
            try:self.results.put_nowait((req,value))
            except queue.Full:
                try:self.results.get_nowait()
                except queue.Empty:pass
                try:self.results.put_nowait((req,value))
                except queue.Full:pass
    def load(self,req):
        path=req.path
        if path.is_symlink() or path.suffix.lower()!='.png' or path.name!=f'{req.fid:06d}.png':raise ValueError('Invalid verified frame path')
        state=path.stat()
        if not 0<state.st_size<=512*1024*1024:raise ValueError('Frame size outside preview limit')
        if not req.digest or len(req.digest)!=64:raise ValueError('Frame verification missing')
        key=(req,state.st_size,state.st_mtime_ns)
        cached=self.cache.pop(key,None)
        if cached:
            self.cache[key]=cached
            return cached[0]
        with path.open('rb') as f:
            if hashlib.file_digest(f,'sha256').hexdigest()!=req.digest:raise ValueError('Verified frame changed on disk')
            f.seek(0)
            with Image.open(f) as im:
                if im.format!='PNG' or im.width*im.height>80000000:raise ValueError('Unsupported preview image')
                original=im.size
                w,h=(max(32,min(1920,int(v))) for v in req.viewport)
                if req.zoom:
                    x=max(0,min(im.width-min(w,im.width),int(req.center[0]*im.width-w/2)))
                    y=max(0,min(im.height-min(h,im.height),int(req.center[1]*im.height-h/2)))
                    img=im.crop((x,y,min(x+w,im.width),min(y+h,im.height))).convert('RGB')
                else:
                    im.thumbnail((w,h),Image.Resampling.BILINEAR)
                    img=im.convert('RGB')
        final=path.stat()
        if (final.st_size,final.st_mtime_ns)!=(state.st_size,state.st_mtime_ns):raise ValueError('Frame changed while reading')
        result=(img,'',original)
        size=img.width*img.height*3
        if size<=self.max_bytes:
            while self.cache and self.bytes+size>self.max_bytes:
                _,(_,old)=self.cache.popitem(last=False);self.bytes-=old
            self.cache[key]=(result,size);self.bytes+=size
        return result
