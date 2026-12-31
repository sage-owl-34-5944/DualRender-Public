"""Reproducible component archives from a stock Windows Blender tree."""
import os
from pathlib import Path
from . import children
import re
import shutil
import subprocess
import tempfile
import zipfile
from .delivery import sha, unpack, tr
from .storage import worker_env

ROOT_FILES = {'blender.exe','blender_cpu_check.dll','cycles_kernel_oneapi_aot.dll',
              'python3.dll','ucrtbase.dll','copyright.txt','readme.html','oculus.json'}
SITES = set('numpy numpy.libs requests urllib3 charset_normalizer certifi idna zstandard MaterialX OpenImageIO opentimelineio oslquery pxr PyOpenColorIO shapely shapely.libs Imath.py openvdb OpenEXR typing_extensions.py attr attrs cattr cattrs packaging tomli_w'.split())

def group(rel, ver):
    parts = rel.parts
    if any(x.startswith('.') or x.lower() in {'config','__pycache__','addons','addons_contrib','userpref','cache','portable'} for x in parts):
        return
    if rel.suffix.lower() in {'.pyc','.pdb','.lib','.blend1','.log','.pem','.key','.env','.ini','.pth','.bat','.cmd','.ps1'}:
        return
    if rel.suffix.lower() in ('.txt','.json','.cfg','.yaml','.xml','.csv','.md','') and re.search(r'(^|[_.-])(secret[s]?|passwd|password[s]?|credentials?|private|token[s]?|userpref)([_.-]|$)',rel.name,re.I):
        return
    if len(parts)==1:
        if rel.name in ROOT_FILES or re.fullmatch(r'python\d+\.dll',rel.name):
            return 'core'
        return
    if re.fullmatch(r'\.blend\d*',rel.suffix.lower()) and not (rel.name=='startup.blend' and 'bl_app_templates_system' in parts):
        return
    if any(x.lower() in {'credentials','tokens','secrets','private','user','userdata','backup','backups'} for x in parts):
        return
    if parts[0]=='blender.crt':
        return 'shared' if len(parts)==2 and rel.suffix.lower() in ('.dll','.manifest') else None
    if parts[0]=='blender.shared':
        if (len(parts)==2 and rel.suffix.lower() in ('.dll','.manifest')) or parts[1] in ('materialx','usd'):
            return 'shared'
        return
    if parts[0]=='license':
        return 'shared' if rel.suffix.lower() in ('.md','.json','.txt') else None
    if parts[0]!=ver or len(parts)<3:
        return
    if parts[1]=='scripts':
        if parts[2] in ('modules','startup','freestyle','presets') and rel.suffix.lower() in {'.py','.xml','.rst','.blend'}:
            return 'scripts'
        if len(parts)>4 and parts[2]=='addons_core' and parts[3] in ('cycles','bl_pkg','io_scene_gltf2','io_scene_fbx','pose_library','io_anim_bvh','io_curve_svg','io_mesh_uv_layout'):
            return 'scripts'
    if parts[1]=='python':
        if parts[2] not in ('bin','DLLs','lib'):
            return
        if 'site-packages' in parts and (len(parts)<=parts.index('site-packages')+1 or parts[parts.index('site-packages')+1].split('.cp')[0] not in SITES):
            return
        return 'python'
    if parts[1]=='datafiles' and parts[2] in {'colormanagement','fonts','icons','locale','studiolights'} and rel.suffix.lower() in {'','.dat','.mo','.exr','.woff2','.ttf','.spi1d','.cube','.icc','.sl','.txt','.ocio','.md','.spimtx'}:
        return 'data'

def check(exe, expected):
    with tempfile.TemporaryDirectory(dir=exe.parent.parent) as td:
        env = worker_env(td)
        for key in list(env):
            if key.startswith(('BLENDER_SYSTEM_', 'PYTHONPATH','PYTHONHOME')):
                env.pop(key)
        env.update(BLENDER_USER_SCRIPTS=td, BLENDER_USER_EXTENSIONS=td, PYTHONNOUSERSITE='1')
        expr = "import bpy; assert hasattr(bpy.context.scene, 'cycles'); import _cycles; print('DR_OK',bpy.app.version_string)"
        result = children.run([str(exe),'-b','--factory-startup','--disable-autoexec','--python-exit-code','1','--python-expr',expr],
                                cwd=td, env=env, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                                timeout=100, creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0))
        if result.returncode or b'Traceback' in result.stdout or b'DR_OK' not in result.stdout or sha(exe)!=expected:
            raise ValueError('Blender runtime preflight failed: '+result.stdout.decode('utf8','replace')[-600:])

def pack(co, exe):
    from .core import version, atomic_json
    exe = Path(exe).resolve()
    if exe.name.lower()!='blender.exe' or not exe.is_file() or co.root.resolve().is_relative_to(exe.parent):
        raise ValueError('Select stock blender.exe outside the workspace')
    engine = version(exe)
    ver = re.search(r'\d+\.\d+',engine)[0]
    base = exe.parent
    store = co.root/'components'
    store.mkdir(exist_ok=True)
    if store.resolve()!=store:
        raise ValueError('Invalid component directory')
    files = {}
    for f in sorted(base.rglob('*')):
        rel = f.relative_to(base)
        name = group(rel,ver) if f.is_file() else None
        if name and f.is_file() and not f.is_symlink() and f.resolve()==f:
            files.setdefault(name, []).append(rel)
    if not {'core','shared','scripts','python','data'} <= files.keys():
        raise ValueError('Incomplete Blender distribution')
    meta = dict(engine=engine,engine_sha=sha(exe),components=[])
    raw_size = sum((base/rel).stat().st_size for group_paths in files.values() for rel in group_paths)
    if shutil.disk_usage(store).free < 2*raw_size:
        raise ValueError(tr('Free space for packaging and test extraction is insufficient.', '打包和独立解包测试所需磁盘空间不足。'))
    with tempfile.TemporaryDirectory(dir=store) as work:
        folder = Path(work)/'test'
        for name, paths in sorted(files.items()):
            archive = Path(work)/(name+'.zip')
            with zipfile.ZipFile(archive,'w',zipfile.ZIP_DEFLATED,compresslevel=1,strict_timestamps=False) as z:
                for rel in paths:
                    z.write(base/rel,rel.as_posix())
            digest = sha(archive)
            meta['components'].append(dict(name=name,sha=digest,size=archive.stat().st_size,expanded=sum((base/rel).stat().st_size for rel in paths)))
            unpack(archive,folder)
            os.replace(archive,store/(digest+'.zip'))
        check(folder/'blender.exe',meta['engine_sha'])
    meta['size'] = sum(m['size'] for m in meta['components'])
    atomic_json(co.root/'runtime.json',meta)
    return co.root/'runtime.json'

def receive(w, meta):
    parts = meta['components']
    if not 1 <= len(parts) <= 16:
        raise ValueError('Invalid component count')
    store = w.workspace.root/'Blender-parts'
    store.mkdir(exist_ok=True)
    if store.resolve()!=store:
        raise ValueError('Invalid cache path')
    required = sum(int(m.get('expanded',3*m['size']))+int(m['size']) for m in parts)
    for m in parts:
        if re.fullmatch('[0-9a-f]{64}',m['sha']):
            cached = store/(m['sha']+'.zip')
            if cached.is_file() and cached.stat().st_size==m['size']:
                required -= m['size']
    if shutil.disk_usage(store).free < required:
        raise ValueError(tr('Insufficient space for the Blender components.', '副机磁盘空间不足，无法解包 Blender 组件。'))
    folder = w.cache/'runtime'/meta['engine_sha'][:16]
    for i,m in enumerate(parts,1):
        digest = m['sha']
        if not re.fullmatch('[0-9a-f]{64}',digest) or not 0<m['size']<=6<<30:
            raise ValueError('Invalid component')
        w.detail = tr('Preparing Blender','准备 Blender')+f' {i}/{len(parts)}'
        p = store/(digest+'.zip')
        if w.stop.is_set():
            raise InterruptedError()
        w.client.download('/api/component/'+digest,p,m)
        if sha(p)!=digest:
            raise ValueError('Component integrity check failed')
        unpack(p,folder)
    exe = folder/'blender.exe'
    if sha(exe)!=meta['engine_sha']:
        raise ValueError('Engine hash mismatch')
    check(exe,meta['engine_sha'])
    return exe

