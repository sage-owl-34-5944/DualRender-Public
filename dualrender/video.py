"""Exact PNG sequence order. Only publish an archive after decoded verification."""
import os, subprocess, hashlib, uuid, tempfile
from pathlib import Path
from tkinter import filedialog, messagebox
from . import outputs
from .delivery import tr,sha

def export(app,master):
    if not app.c or not app.c.state:
        return messagebox.showinfo('DualRender',tr('Start a host with a completed job.','请先启动主机并载入已完成的任务。'),parent=app)
    ff=Path(app.ffmpeg.get())
    if not ff.is_file():
        chosen=filedialog.askopenfilename(parent=app,title='FFmpeg',filetypes=[('FFmpeg','*.exe')])
        if not chosen:return
        ff=Path(chosen);app.ffmpeg.set(str(ff));app.save_settings()
    co=app.c
    with co.lock:
        s=co.state
        if s.get('mode')!='complete' or any(f['status']!='done' for f in s['frames']):
            return messagebox.showinfo('DualRender',tr('Repair missing or failed frames before exporting.','有缺帧或失败帧，请先补渲。'),parent=app)
        rows=sorted((f['id'],f['digest']) for f in s['frames'])
        folder=outputs.frames(co.root,s,check=True)
        fps=float(s.get('fps') or 24)
    if rows[-1][0]-rows[0][0]+1!=len(rows):
        if not messagebox.askyesno('DualRender',tr('Use one image per video frame in selection order?','这是间隔选帧任务。按选中帧顺序每图一帧合成？')+f'\n{len(rows)} / {fps:g} fps',parent=app):return
    def run():
        result=encode(ff,folder,rows,fps,master)
        app.report(tr('Video verified: ','合片已验证：')+str(result))
        app.events.put(('progress_text',str(result)))
    app.run_bg(run)

def encode(ff,folder,rows,fps,master):
    from .core import NO_WINDOW
    uid=uuid.uuid4().hex[:12]
    end='.mkv' if master else '.mp4'
    final=folder/('video-'+uid+end)
    part=folder/('video-'+uid+'.partial'+end)
    common=[str(ff),'-hide_banner','-v','error','-xerror','-nostdin','-n']
    src=['-framerate',str(fps),'-f','image2pipe','-c:v','png','-i','pipe:0']
    def pump(cmd,save=False):
        with tempfile.TemporaryFile(dir=folder) as log,tempfile.TemporaryFile(dir=folder) as hashes:
            with subprocess.Popen(common+src+cmd,stdin=subprocess.PIPE,stdout=hashes,stderr=log,creationflags=NO_WINDOW) as p:
                try:
                    for fid,digest in rows:
                        data=(folder/f'{fid:06d}.png').read_bytes()
                        if hashlib.sha256(data).hexdigest()!=digest:raise ValueError(tr('Changed frame ','帧已改变 ')+str(fid))
                        p.stdin.write(data)
                    p.stdin.close()
                except BaseException:
                    p.kill();p.wait();raise
                if p.wait():
                    log.seek(0);raise RuntimeError(log.read(800).decode('utf8','replace'))
            hashes.seek(0)
            return hashes.read() if save else None
    with (folder/f'{rows[0][0]:06d}.png').open('rb') as f:
        header=f.read(26)
    depth=header[24];alpha=header[25] in (4,6)
    fmt=('gbrap16le' if alpha else 'gbrp16le') if depth==16 else ('bgra' if alpha else 'bgr0')
    codec=['-c:v','ffv1','-level','3','-pix_fmt',fmt] if master else ['-c:v','libx264','-crf','14','-pix_fmt','yuv444p']
    try:
        pump(['-fps_mode','passthrough']+codec+[str(part)])
        verify=['-fps_mode','passthrough','-pix_fmt',fmt,'-f','framehash','-hash','sha256','-']
        def digests(buf):
            return [l.split(b',')[-1].strip() for l in buf.splitlines() if l and not l.startswith(b'#')]
        result=digests(subprocess.check_output(common+['-i',str(part)]+verify,creationflags=NO_WINDOW,stderr=subprocess.PIPE))
        if len(result)!=len(rows):raise ValueError(tr('Video frame count mismatch','视频帧数不一致'))
        if master and digests(pump(verify,True))!=result:
            raise ValueError(tr('Decoded pixel mismatch','母版逐帧像素校验失败'))
        os.rename(part,final)
        return final
    finally:part.unlink(missing_ok=True)

