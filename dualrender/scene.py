"""Read-only scene inventory and conversion from timeline frames to queue positions."""
import re
import subprocess
import json
from pathlib import Path
from . import children
from . import core
from .delivery import tr, sha

INSPECT = r"""
import bpy, json, os
s=bpy.context.scene
r=s.render
external = sorted({p for p in bpy.utils.blend_paths(absolute=True, packed=False) if p})
brushes = os.path.join(bpy.utils.system_resource('DATAFILES'),'assets','brushes')
def stock_brush(p):
    # Saved projects may contain a relative reference to an unused factory brush.
    name = os.path.basename(p)
    return ("/datafiles/assets/brushes/essentials_brushes-" in p.replace(chr(92),"/")
            and name.endswith(".blend") and os.path.isfile(os.path.join(brushes,name)))
external = [p for p in external if not stock_brush(p)]
missing = [p for p in external if not os.path.exists(p)]
trees = list(bpy.data.node_groups) + [x.node_tree for x in list(bpy.data.materials)+list(bpy.data.worlds) if x.node_tree]
unknown = sorted({n.bl_idname for group in trees for n in group.nodes if n.type=='UNDEFINED' or n.bl_idname=='NodeUndefined'})
print('DRSCENE '+json.dumps(dict(
    objects=[(obj.type,obj.name[:80],not obj.hide_render) for obj in list(s.objects)[:256]],
    scene_name=s.name, object_count=len(s.objects),
    denoise=bool(s.cycles.use_denoising) if r.engine=="CYCLES" else False,
    depth="8" if r.image_settings.color_depth=="8" else "16",
    start=s.frame_start,end=s.frame_end,step=s.frame_step,percent=r.resolution_percentage,
    width=r.resolution_x,height=r.resolution_y,engine=r.engine,fps=r.fps/r.fps_base,
    samples=s.cycles.samples if r.engine=='CYCLES' else None,format=r.image_settings.file_format,
    camera=s.camera.name if s.camera else '',cameras=[x.name for x in s.objects if x.type=='CAMERA'],
    cuts=[(m.frame,m.camera.name) for m in s.timeline_markers if m.camera],
    missing=missing,external=external,unknown=unknown,
    drivers=sum(len(x.animation_data.drivers) for x in s.objects if x.animation_data),
    addons=list(bpy.context.preferences.addons.keys()))))
"""

def inspect(exe, model):
    if not Path(exe).is_file() or not Path(model).is_file() or Path(model).suffix.lower()!='.blend':
        raise ValueError(tr('Select blender.exe and a .blend file','请选择 blender.exe 和 .blend 文件'))
    digest = sha(model)
    p = children.run([str(exe),'-b','--factory-startup','--disable-autoexec',str(model),
                         '--python-exit-code','1','--python-expr',INSPECT],capture_output=True,
                       timeout=240,creationflags=core.NO_WINDOW,encoding='utf8',errors='replace')
    for line in p.stdout.splitlines():
        if not p.returncode and line.startswith('DRSCENE ') and sha(model)==digest:
            return dict(json.loads(line[8:]),digest=digest,engine_sha=sha(exe))
    raise ValueError((p.stderr+p.stdout)[-600:])

def validate(sc,single,camera):
    if (single and camera not in sc['cameras']) or (not single and not sc['camera']):
        raise ValueError(tr('Blender → Add → Camera. Set the active camera with Ctrl+Num 0 and save.',
                            '在 Blender 添加相机，选中后按 Ctrl+小键盘 0 设为活动相机，再保存。'))
    if sc['external']:
        raise ValueError(tr('Find Missing Files, then File → External Data → Pack Resources and save a copy. Unpacked dependencies:\n',
                            '先在“文件 → 外部数据”查找丢失文件，再打包资源并另存。以下依赖未打包\n')+
                         '\n'.join((sc['missing'] or sc['external'])[:12]))
    if sc['unknown']:
        raise ValueError(tr('Undefined nodes. Install required add-ons locally or bake the scene.','存在未定义节点，请在本地安装所需插件或烘焙场景。'))

def frames(sc,start,end,single=False,preview=False):
    start,end = int(start),int(end)
    if single:
        end = start
    if not sc['start']<=start<=end<=sc['end']:
        raise ValueError(tr('Use frame numbers inside the scene range','请选择场景范围内的实际帧号'))
    ids = list(range(start,end+1,sc.get('step',1)))
    if preview:
        ids = sorted({ids[0],ids[len(ids)//2],ids[-1]})
    return ids, core.ids_to_spec([i-sc['start']+1 for i in ids])

def drop_files(window, callback):
    # Handle shell drops on Tk's native wrapper, including paths with spaces.
    import ctypes as c
    from ctypes import wintypes as t
    if not hasattr(c,'windll'):
        return
    window.update_idletasks()
    shell,user,com = c.windll.shell32,c.windll.user32,c.windll.comctl32
    user.GetParent.restype = t.HWND
    hwnd = t.HWND(user.GetParent(t.HWND(window.winfo_id())))
    proc = c.WINFUNCTYPE(c.c_ssize_t,t.HWND,t.UINT,t.WPARAM,t.LPARAM,c.c_size_t,c.c_size_t)
    com.DefSubclassProc.restype = c.c_ssize_t
    com.DefSubclassProc.argtypes = [t.HWND,t.UINT,t.WPARAM,t.LPARAM]
    @proc
    def receive(h,msg,wp,lp,ident,data):
        if msg==0x233:
            handle = t.HANDLE(wp)
            try:
                buf = c.create_unicode_buffer(32768)
                shell.DragQueryFileW(handle,0,buf,len(buf))
                window.after_idle(callback,buf.value)
            finally:
                shell.DragFinish(handle)
            return 0
        if msg==0x82:
            com.RemoveWindowSubclass(t.HWND(h),receive,1)
        return com.DefSubclassProc(h,msg,wp,lp)
    window._drop = receive
    if com.SetWindowSubclass(hwnd,receive,1,0):
        shell.DragAcceptFiles(hwnd,True)
