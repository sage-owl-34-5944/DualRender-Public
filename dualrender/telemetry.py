"""Optional, read-only render telemetry. Never synthesizes an overall frame percentage."""
import math
import re
import threading
import time
STAGES={'idle','setup','render','sampling','denoise','composite','write','transfer'}
SAMPLE=re.compile(r'(?i)\b(?:sample(?:s)?\s+(\d+)\s*/\s*(\d+)|rendering\s+(\d+)\s*/\s*(\d+)\s+samples?)\b')
TRANSFER=re.compile(r'^[↑↓](?:\s+#\d{1,9})?\s+\d{1,3}%(?:\s+\d{1,8}(?:\.\d{1,2})?\s+MiB/s)?$')
def parse_line(line):
    """Accept genuine Blender/Cycles progress and recognized phases, never ETA-derived percent."""
    line=str(line)[:600]
    # Restrict sample parsing to explicit sample count pairs, not batch progress.
    m=SAMPLE.search(line)
    if m:
        a,b=(m.group(1),m.group(2)) if m.group(1) is not None else (m.group(3),m.group(4))
        a,b=int(a),int(b)
        if 0<=a<=b<=10000000 and b:
            return ('sampling',a,b)
    lower=line.lower()
    if 'denoising' in lower or re.search(r'\bdenoise\b',lower):return ('denoise',None,None)
    if 'compositing' in lower:return ('composite',None,None)
    if 'saved:' in lower or 'saving' in lower:return ('write',None,None)
    if 'synchronizing' in lower or 'updating' in lower or 'loading' in lower or 'initializing' in lower:return ('setup',None,None)
    if 'rendering' in lower or 'path tracing' in lower or 'render...' in lower:return ('render',None,None)
    return None
class FrameProgress:
    def __init__(self):
        self.lock=threading.Lock()
        self.fid=None
        self.start=0.0
        self.state=('idle',None,None)
    def begin(self,fid,phase='render'):
        with self.lock:
            self.fid=fid
            self.start=time.monotonic()
            self.state=(phase,None,None)
    def clear(self):
        self.begin(None,'idle')
    def observe(self,event):
        if not event:return
        with self.lock:
            if self.fid is None:return
            # Some engines print general "rendering" between sample reports.
            # Preserve the last genuine sampling count unless a new phase is explicit.
            if event[0]=='render' and self.state[0]=='sampling':return
            self.state=event
    def read(self,client=None):
        with self.lock:
            fid=self.fid
            phase,n,total=self.state
            elapsed=max(0.0,time.monotonic()-self.start) if fid is not None else 0
        tx=''
        stamp=getattr(client,'transfer_at',None)
        if type(stamp) in (float,int) and 0<=time.monotonic()-stamp<8:
            candidate=' '.join(str(getattr(client,'transfer','')).split())
            if TRANSFER.fullmatch(candidate):tx=candidate
        return dict(fid=fid,phase=phase,sample=n,total=total,elapsed=round(min(elapsed,86400),1),transfer=tx)
def checked(data,allowed):
    """Only telemetry for a currently assigned frame from this lease is accepted."""
    if not isinstance(data,dict):return {}
    fid=data.get('fid'); phase=data.get('phase')
    if type(fid) is not int or fid not in allowed or not isinstance(phase,str) or phase not in STAGES:return {}
    elapsed=data.get('elapsed',0)
    if type(elapsed) not in (int,float) or not math.isfinite(elapsed) or not 0<=elapsed<=86400:elapsed=0
    n,t=data.get('sample'),data.get('total')
    if phase!='sampling' or type(n) is not int or type(t) is not int or not 0<=n<=t<=10000000 or not t:
        n=t=None
    tx=data.get('transfer','')
    if not isinstance(tx,str) or not TRANSFER.fullmatch(tx):tx=''
    return dict(fid=fid,phase=phase,sample=n,total=t,elapsed=round(elapsed,1),transfer=tx)
def visible(w,allowed,now):
    if now-w.get('seen',0)>=12:return {}
    return checked(w.get('progress'),allowed)
