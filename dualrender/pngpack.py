"""Repack the IDAT stream only. No image decode, conversion or color transforms."""
import os,struct,zlib,uuid
from pathlib import Path
def pack(path):
    if not 0<path.stat().st_size<=96*1024**2:return False
    data=path.read_bytes()
    if data[:8]!=b'\x89PNG\r\n\x1a\n':return False
    offset=8;start=None;end=None;blocks=[]
    while offset<len(data):
        n=int.from_bytes(data[offset:offset+4],'big')
        tag=data[offset+4:offset+8]
        pos=offset+n+12
        if pos>len(data) or zlib.crc32(data[offset+4:pos-4])!=int.from_bytes(data[pos-4:pos],'big'):return False
        if tag==b'IDAT':
            if end is not None and end!=offset:return False
            if start is None:start=offset
            blocks.append(data[offset+8:pos-4]);end=pos
        offset=pos
    if not blocks or tag!=b'IEND':return False
    source=zlib.decompressobj()
    scan=source.decompress(b''.join(blocks),96*1024**2)
    if not source.eof or source.unused_data:return False
    payload=zlib.compress(scan,1)
    if len(payload)+12>=end-start or zlib.decompress(payload)!=scan:return False
    chunk=b'IDAT'+payload
    draft=path.with_suffix('.'+uuid.uuid4().hex+'.tmp')
    try:
        with draft.open('xb') as f:
            f.write(data[:start]);f.write(struct.pack('>I',len(payload)))
            f.write(chunk);f.write(struct.pack('>I',zlib.crc32(chunk)));f.write(data[end:])
        os.replace(draft,path)
    finally:draft.unlink(missing_ok=True)
    return True

def maybe(task,path):
    if task and task.get('pack_png'):
        try:pack(path)
        except (OSError,ValueError,zlib.error,MemoryError):pass

