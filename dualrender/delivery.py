"""Download and verify content before it is used. No shell extraction."""
import hashlib
import http.client
import urllib.error
import os
from pathlib import Path, PureWindowsPath
import re
import shutil
import stat
import time
import urllib.request
import zipfile
from . import APP

INTERRUPTED = (ConnectionError, TimeoutError, urllib.error.URLError, http.client.IncompleteRead)

def tr(en, zh):
    return en if APP == 'DualRender' else zh

def sha(path):
    with Path(path).open('rb') as f:
        return hashlib.file_digest(f, 'sha256').hexdigest()

def unpack(archive, folder, limit=6 << 30):
    folder = Path(folder).resolve()
    seen = set()
    total = 0
    with zipfile.ZipFile(archive) as z:
        if len(z.filelist) > 60000:
            raise ValueError('Too many files')
        for item in z.filelist:
            name = item.orig_filename.rstrip('/')
            key = name.casefold()
            parts = name.split('/')
            total += item.file_size
            if (total > limit or key in seen or stat.S_ISLNK(item.external_attr >> 16)
                    or re.search(r'[\\:*?"<>|\x00-\x1f]', name)
                    or any(not p or p.endswith((' ', '.')) or PureWindowsPath(p).is_reserved() for p in parts)):
                raise ValueError('Invalid archive entry: ' + name)
            seen.add(key)
            path = folder.joinpath(*parts)
            if path.resolve() != path or not path.resolve().is_relative_to(folder):
                raise ValueError('Invalid archive path')
            if item.is_dir():
                path.mkdir(parents=True, exist_ok=True)
            else:
                path.parent.mkdir(parents=True, exist_ok=True)
                with z.open(item) as src, path.open('xb') as dst:
                    shutil.copyfileobj(src, dst, 1 << 20)

def stream(handler, path):
    if not path.is_file():
        return handler.js({'error': 'Missing file'}, 404)
    with path.open('rb') as f:
        size = os.fstat(f.fileno()).st_size
        match = re.fullmatch(r'bytes=(\d{1,15})-', handler.headers.get('Range',''))
        offset = int(match[1]) if match else 0
        if offset and offset >= size:
            return handler.js({}, 416)
        handler.send_response(206 if offset else 200)
        handler.send_header('Content-Length', str(size-offset))
        handler.send_header('Content-Type', 'application/octet-stream')
        handler.send_header('Accept-Ranges','bytes')
        if offset:
            handler.send_header('Content-Range', f'bytes {offset}-{size-1}/{size}')
            f.seek(offset)
        handler.end_headers()
        shutil.copyfileobj(f, handler.wfile, 1 << 20)

def download(client, path, p, meta):
    p = Path(p)
    p.parent.mkdir(parents=True, exist_ok=True)
    size, digest = meta['size'], meta['sha']
    if not 0 <= size <= 1 << 40 or not re.fullmatch('[0-9a-f]{64}', digest):
        raise ValueError('Invalid file metadata')
    if p.is_symlink() or p.resolve()!=p.absolute():
        raise ValueError('Invalid download target')
    if p.is_file() and p.stat().st_size == size and sha(p) == digest:
        return
    tmp = p.with_suffix(p.suffix + '.part')
    if tmp.is_symlink() or tmp.resolve() != tmp.absolute():
        raise ValueError('Invalid partial file')
    start = tmp.stat().st_size if tmp.exists() else 0
    if start >= size:
        start = 0
    headers = {'X-DR-Key':client.key}
    if start:
        headers['Range'] = f'bytes={start}-'
    req = urllib.request.Request(client.url+path, headers=headers)
    client.transfer = f'↓ {start*100/max(1,size):.0f}%'
    client.transfer_at = time.monotonic()
    with client.net.open(req,timeout=30) as r:
        if r.status == 200:
            start = 0
        elif r.status != 206 or r.headers.get('Content-Range') != f'bytes {start}-{size-1}/{size}':
            raise ValueError('Invalid resume offset')
        tick, n = time.monotonic(), start
        with tmp.open('ab' if start else 'wb') as f:
            while block := r.read(512*1024):
                n += len(block)
                if n > size:
                    raise ValueError('Unexpected download size')
                f.write(block)
                client.transfer = f'↓ {n*100/max(1,size):.0f}%  {(n-start)/2**20/max(.001,time.monotonic()-tick):.1f} MiB/s'
                client.transfer_at = time.monotonic()
    if n != size:
        raise ConnectionError('Incomplete transfer')
    if sha(tmp) != digest:
        tmp.unlink()
        raise ValueError(tr('SHA-256 mismatch. Retry download.', 'SHA-256 不匹配，请重新下载。'))
    os.replace(tmp,p)
