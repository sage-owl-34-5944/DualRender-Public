"""Windows storage policy for DualRender-managed files."""
from pathlib import Path
import os
import tempfile
from . import APP

def legacy_dir():
    return Path(os.environ.get('LOCALAPPDATA', str(Path.home()))) / APP

def on_c(path):
    p = Path(path).expanduser()

    def drive(q):
        return str(q).replace('\\\\?\\', '').upper().startswith('C:')
    return drive(p) or drive(p.resolve())

def writable_path(value):
    if not str(value).strip():
        raise ValueError('Please select a non-C directory')
    p = Path(value).expanduser()
    if not p.is_absolute() or on_c(p):
        raise ValueError('The C drive is not allowed. Select an absolute path on another data drive.')
    p = p.resolve()
    if os.name == 'nt' and (not p.anchor.startswith('\\\\')) and (not Path(p.anchor).is_dir()):
        raise ValueError('The selected disk is not available. Please return the disk or select another non-C disk directory.')
    return p

def data_dir():
    old = legacy_dir()
    if os.name != 'nt' or not on_c(old):
        return old
    import ctypes
    choices = []
    for letter in 'DEFGHIJKLMNOPQRSTUVWXYZAB':
        root = Path(letter + ':/')
        if ctypes.windll.kernel32.GetDriveTypeW(str(root)) != 3:
            continue
        folder = root / (APP + ' Data') / os.environ.get('USERNAME', 'User')
        if not on_c(folder):
            choices.append(folder)
    if not choices:
        raise OSError('No non-C disk fixed disk is available. Please try again after accessing the data disk, and the application will not be changed to C disk.')
    return next((p for p in choices if p.is_dir()), choices[0])

def defaults(saved, cache, host):
    updated = dict(saved)
    for name, fallback in (('worker_cache', cache), ('host_root', host)):
        value = updated.get(name, '')
        if not value or not Path(value).is_absolute() or on_c(value):
            updated[name] = str(fallback)
    return updated

def configure():
    if os.name != 'nt':
        return
    root = writable_path(data_dir())
    tmp = writable_path(root / 'temp')
    tmp.mkdir(parents=True, exist_ok=True)
    for key in ('TMP', 'TEMP', 'TMPDIR'):
        os.environ[key] = str(tmp)
    tempfile.tempdir = str(tmp)
    os.environ['PYTHONDONTWRITEBYTECODE'] = '1'
    os.environ['PYTHONPYCACHEPREFIX'] = str(tmp / 'pycache')

def worker_env(folder):
    tmp = writable_path(folder)
    env = dict(os.environ, PYTHONUTF8='1', PYTHONIOENCODING='utf-8')
    for key in ('TMP', 'TEMP', 'TMPDIR', 'LOCALAPPDATA', 'APPDATA', 'XDG_CACHE_HOME', 'BLENDER_USER_CONFIG', 'CUDA_CACHE_PATH', 'OPTIX_CACHE_PATH'):
        env[key] = str(tmp)
    for name in ('BLENDER_USER_SCRIPTS','BLENDER_USER_EXTENSIONS','BLENDER_USER_DATAFILES'):
        env[name] = str(tmp/name)
    for name in list(env):
        if name.startswith('BLENDER_SYSTEM_'):
            env.pop(name)
    return env
from typing import NamedTuple

class Layout(NamedTuple):
    root: Path
    cache: Path
    results: Path
    records: Path

def default_root(settings_dir):
    base = Path(settings_dir)
    if base.parent.name == APP + ' Data':
        return Path(base.anchor) / APP
    return base / 'Workspace'

def layout(value):
    root = writable_path(value)
    children = []
    legacy_names = ('\u4e34\u65f6\u7f13\u5b58', '\u6e32\u67d3\u6210\u679c', '\u4efb\u52a1\u8bb0\u5f55')
    names = legacy_names if all((root / n).is_dir() for n in legacy_names) else ('Cache', 'Results', 'Task Records')
    for name in names:
        path = root / name
        if writable_path(path) != path or path.is_symlink() or getattr(path, 'is_junction', lambda: False)():
            raise ValueError(f'{name} cannot be a symbolic link or junction. Select another workspace.')
        if path.exists() and (not path.is_dir()):
            raise ValueError(f'{name} is occupied by a file. Select another workspace.')
        children.append(path)
    return Layout(root, *children)

def provision(value):
    paths = layout(value)
    for path in paths[1:]:
        path.mkdir(parents=True, exist_ok=True)
        if writable_path(path) != path:
            raise ValueError('subdirectories have been changed. Please re-select the general directory.')
        with tempfile.TemporaryFile(dir=path):
            pass
    return paths

def use_cache(cache):
    path = writable_path(cache)
    for key in ('TEMP', 'TMP', 'TMPDIR'):
        os.environ[key] = str(path)
    tempfile.tempdir = str(path)
    os.environ['PYTHONPYCACHEPREFIX'] = str(path / 'pycache')
