"""Keep unacknowledged images outside the disposable rendering workspace."""
import os
from pathlib import Path
import re
import secrets
import time
from .delivery import sha, tr

def epoch(co):
    p = co.jobdir()/'generation'
    return p.read_text('ascii') if p.exists() else '0'

def rotate(co):
    path = co.jobdir()/'generation'
    tmp = path.with_suffix('.tmp')
    tmp.write_text(secrets.token_hex(8),'ascii')
    os.replace(tmp,path)

def reserve(co, node, data):
    from .core import LEASE
    with co.lock:
        co.reap()
        s = co.state
        if not s or s['job']!=data['job'] or data['epoch']!=epoch(co):
            return {}
        f = next((item for item in s['frames'] if item['id']==data['fid']),None)
        if not f:
            return {}
        if f['status']=='done':
            return {'committed': f['digest']==data['digest']}
        if f['status']=='leased':
            if f['lease']==data['lease'] and f['owner']==node:
                return {'lease':f['lease']}
            return {}
        if s['mode']!='running' or f['status']!='pending' or f['tries']>=5:
            return {}
        f.update(status='leased',lease=secrets.token_hex(16),owner=node,
                 until=time.time()+LEASE,started=time.time())
        from .flow import index
        index(co).mark(f)
        return {'lease':f['lease']}

def persist(w,fid,job,lease,p):
    from .core import verify_image
    if not w._batch_loop or not w.task or 'epoch' not in w.task:
        return p
    if not verify_image(p,'',w.task.get('size')):
        raise ValueError('Invalid PNG')
    generation = w.task['epoch']
    if not re.fullmatch('0|[0-9a-f]{16}',generation):
        raise ValueError('Invalid generation')
    folder = w.workspace.root/'Outbox'
    folder.mkdir(exist_ok=True)
    if folder.resolve()!=folder or not p.resolve().is_relative_to(w.workspace.path):
        raise ValueError('Invalid outbox')
    target = folder/f'{job}-{generation}-{fid}-{lease}-{sha(p)}.png'
    os.replace(p,target)
    return target

def replay(w):
    folder = w.workspace.root/'Outbox'
    if not folder.is_dir() or folder.resolve()!=folder:
        return
    for path in folder.glob('*.png'):
        m = re.fullmatch(r'([0-9a-f]{16})-(0|[0-9a-f]{16})-(-?\d+)-([0-9a-f]{32})-([0-9a-f]{64})\.png',path.name)
        if not m or path.resolve()!=path or w.stop.is_set():
            continue
        job, generation, fid, old, digest = m.groups()
        data = dict(node=w.node,job=job,fid=int(fid),lease=old,epoch=generation,digest=digest)
        if sha(path)!=digest:
            w.report(tr('Corrupt outbox frame: ','待回传帧损坏 ')+fid)
            continue
        ack = w.client.json('/api/resume',data)
        if ack.get('committed'):
            path.unlink(missing_ok=True)
        elif ack.get('lease'):
            w.detail = tr('Resuming frame ','续传帧 ')+fid
            result = w.client.put(int(fid),w.node,job,ack['lease'],path)
            if result.get('ok') is True:
                path.unlink(missing_ok=True)

