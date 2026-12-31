"""A worker may keep a single verified, bounded blend in memory for the next job."""
import hashlib, json, os, re, urllib.request, uuid
from pathlib import Path
from .delivery import sha

BLOCK=1<<20
MIN=4*BLOCK
MAX=256*BLOCK

def remember(worker,p,meta):
    if getattr(worker,'local_host',None) or not worker.pipeline or not MIN<=meta['size']<=MAX:return
    if getattr(worker,'_previous_blend',(None,))[0]==meta['sha']:return
    worker._previous_blend=(None,b'',[])
    try:
        data=p.read_bytes()
        if hashlib.sha256(data).hexdigest()!=meta['sha']:return
        worker._previous_blend=(meta['sha'],data,hashes(data))
    except (OSError,MemoryError):pass

def hashes(data):
    return [hashlib.sha256(data[i:i+BLOCK]).hexdigest() for i in range(0,len(data),BLOCK)]

def serve(h,co,match):
    job,action=match.groups()
    with co.lock:
        if not co.state or co.state['job']!=job:return h.js({},404)
        file=co.jobdir()/'assets/model.blend'
        meta=co.state['assets'].get('model.blend',{})
        if not MIN<=meta.get('size',0)<=MAX:return h.js({},404)
    if action=='index':
        with file.open('rb') as f:
            return h.js([hashlib.sha256(block).hexdigest() for block in iter(lambda:f.read(BLOCK),b'')])
    pos=int(action)*BLOCK
    if pos>=meta['size']:return h.js({},404)
    with file.open('rb') as f:
        f.seek(pos);data=f.read(BLOCK)
    h.send_response(200)
    h.send_header('Content-Type','application/octet-stream')
    h.send_header('Content-Length',str(len(data)))
    h.end_headers();h.wfile.write(data)

def reuse(w,job,target,meta):
    from .delivery import tr
    from .flow import identity
    old,data,ids=getattr(w,'_previous_blend',(None,b'',[]))
    size=meta['size']
    if not old or not MIN<=size<=MAX:return False
    tmp=target.with_suffix('.'+uuid.uuid4().hex+'.part')
    try:
        if old==meta['sha']:
            index=ids
        else:
            index=w.client.json('/api/blocks/'+job+'/index',timeout=10)
        if not isinstance(index,list) or len(index)!=(size+BLOCK-1)//BLOCK:return False
        missing=[i for i,d in enumerate(index) if i>=len(ids) or ids[i]!=d]
        if len(missing)>min(24,len(index)//3):return False
        digest=hashlib.sha256()
        with tmp.open('xb') as f:
            for i,d in enumerate(index):
                if w.stop.is_set():return False
                if i in missing:
                    req=urllib.request.Request(w.client.url+f'/api/blocks/{job}/{i}',headers={'X-DR-Key':w.client.key})
                    with w.client.net.open(req,timeout=15) as r:block=r.read(BLOCK+1)
                    if hashlib.sha256(block).hexdigest()!=d:return False
                else:block=data[i*BLOCK:(i+1)*BLOCK]
                if len(block)!=min(BLOCK,size-i*BLOCK):return False
                digest.update(block);f.write(block)
        if digest.hexdigest()!=meta['sha']:return False
        os.replace(tmp,target)
        w.report(tr('Project blocks downloaded ','工程分块下载 ')+f'{len(missing)}/{len(index)}')
        return True
    except (OSError,ValueError,RuntimeError):return False
    finally:tmp.unlink(missing_ok=True)

