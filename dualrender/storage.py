"""Windows storage policy for DualRender-managed files."""
from pathlib import Path
import os
import tempfile
from . import APP


def legacy_dir():
    return Path(os.environ.get("LOCALAPPDATA",str(Path.home())))/APP


def on_c(path):
    p=Path(path).expanduser()
    def drive(q):
        return str(q).replace("\\\\?\\","").upper().startswith("C:")
    return drive(p) or drive(p.resolve())


def writable_path(value):
    if not str(value).strip():
        raise ValueError("请选择非 C 盘目录")
    p=Path(value).expanduser()
    if not p.is_absolute() or on_c(p):
        raise ValueError("不向 C 盘写入，请选择 D、E 或其他数据盘的绝对路径。")
    p=p.resolve()
    if os.name=="nt" and not p.anchor.startswith("\\\\") and not Path(p.anchor).is_dir():
        raise ValueError("所选磁盘不可用，请接回原盘或选择其他非 C 盘目录。")
    return p


def data_dir():
    old=legacy_dir()
    if os.name!="nt" or not on_c(old):
        return old
    import ctypes
    choices=[]
    for letter in "DEFGHIJKLMNOPQRSTUVWXYZAB":
        root=Path(letter+":/")
        if ctypes.windll.kernel32.GetDriveTypeW(str(root))!=3:
            continue
        folder=root/(APP+"数据")/os.environ.get("USERNAME","User")
        if not on_c(folder):
            choices.append(folder)
    if not choices:
        raise OSError("没有可用的非 C 盘固定磁盘。请接入数据盘后重试，程序不会改用 C 盘。")
    return next((p for p in choices if p.is_dir()),choices[0])


def defaults(saved,cache,host):
    updated=dict(saved)
    for name,fallback in (("worker_cache",cache),("host_root",host)):
        value=updated.get(name,"")
        if not value or not Path(value).is_absolute() or on_c(value):
            updated[name]=str(fallback)
    # A saved output is a deliberate choice. Never redirect results silently:
    # the normal output validation asks for another drive before creating a job.
    return updated


def configure():
    if os.name!="nt":
        return
    root=writable_path(data_dir())
    tmp=writable_path(root/"temp")
    tmp.mkdir(parents=True,exist_ok=True)
    for key in ("TMP","TEMP","TMPDIR"):
        os.environ[key]=str(tmp)
    tempfile.tempdir=str(tmp)
    os.environ["PYTHONDONTWRITEBYTECODE"]="1"
    os.environ["PYTHONPYCACHEPREFIX"]=str(tmp/"pycache")


def worker_env(folder):
    tmp=writable_path(folder)
    env=dict(os.environ,PYTHONUTF8="1",PYTHONIOENCODING="utf-8")
    for key in ("TMP","TEMP","TMPDIR","LOCALAPPDATA","APPDATA","XDG_CACHE_HOME",
                "BLENDER_USER_CONFIG","CUDA_CACHE_PATH","OPTIX_CACHE_PATH"):
        env[key]=str(tmp)
    for name in ('BLENDER_USER_SCRIPTS','BLENDER_USER_EXTENSIONS','BLENDER_USER_DATAFILES'):
        env[name] = str(tmp/name)
    for name in list(env):
        if name.startswith('BLENDER_SYSTEM_'):
            env.pop(name)
    return env

# One selector per computer. Only the cache subtree is managed by cleanup.
from typing import NamedTuple

class Layout(NamedTuple):
    root: Path
    cache: Path
    results: Path
    records: Path


def default_root(settings_dir):
    base=Path(settings_dir)
    if base.parent.name==APP+"数据":
        return Path(base.anchor)/APP
    return base/"工作区"


def layout(value):
    root=writable_path(value)
    children=[]
    zh=("临时缓存","渲染成果","任务记录")
    en=("Cache","Results","Task Records")
    names=en if (root/en[2]).is_dir() and not (root/zh[2]).is_dir() else zh
    for name in names:
        path=root/name
        if writable_path(path)!=path or path.is_symlink() or getattr(path,"is_junction",lambda:False)():
            raise ValueError(f"{name} 不能是目录链接，请更换总目录。")
        if path.exists() and not path.is_dir():
            raise ValueError(f"{name} 已被同名文件占用，请更换总目录。")
        children.append(path)
    return Layout(root,*children)


def provision(value):
    paths=layout(value)
    for path in paths[1:]:
        path.mkdir(parents=True,exist_ok=True)
        if writable_path(path)!=path:
            raise ValueError("子目录已改变，请重新选择总目录。")
        with tempfile.TemporaryFile(dir=path):
            pass
    return paths


def use_cache(cache):
    path=writable_path(cache)
    for key in ("TEMP","TMP","TMPDIR"):
        os.environ[key]=str(path)
    tempfile.tempdir=str(path)
    os.environ["PYTHONPYCACHEPREFIX"]=str(path/"pycache")
