"""Output locations are frozen per job. The host database and assets stay in the host root."""
import os
from pathlib import Path
import re
import shutil
from .storage import writable_path

def normalize(value):
    value = str(value or '').strip()
    if not value:
        return ''
    path = Path(value).expanduser()
    if not path.is_absolute():
        raise ValueError('Rendering results directory requires absolute path, click Browse.')
    path = writable_path(path)
    if path.exists() and (not path.is_dir()):
        raise ValueError('Rendering results directory cannot be a file')
    return str(path)

def base(root, meta):
    job = meta['job']
    if not re.fullmatch('[0-9a-f]{16}', job):
        raise ValueError('Invalid Task Number')
    folder = meta.get('output_root')
    if folder:
        if not Path(folder).is_absolute():
            raise ValueError('The rendering directory in the snapshot is invalid')
        return writable_path(folder) / ('DualRender-' + job)
    return Path(root) / 'jobs' / job

def frames(root, meta, check=False):
    path = base(root, meta) / 'frames'
    if check:
        writable_path(path)
    if check and meta.get('output_root') and (not path.is_dir()):
        raise ValueError(f'Results directory unavailable. Reconnect the original disk or restore the original path: {path}')
    return path

def reserve(root, meta):
    """Create a fresh task directory exclusively. Never reuse another job's output."""
    dest = base(root, meta)
    external = bool(meta.get('output_root'))
    if external:
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.mkdir()
    try:
        (dest / 'frames').mkdir()
    except Exception:
        if external:
            try:
                dest.rmdir()
            except OSError:
                pass
        raise
    return dest if external else None

def rollback(dest):
    if dest is not None:
        for part in (dest / 'frames', dest):
            try:
                part.rmdir()
            except OSError:
                pass

def volume(path):
    path = Path(path).resolve()
    while not path.exists() and path != path.parent:
        path = path.parent
    if not path.is_dir() or not os.access(path, os.W_OK):
        raise ValueError(f'Directory is not written or disk is not available:{path}')
    return (path.stat().st_dev, path)

def space(root, output_root, assets_bytes, images_bytes):
    host_dev, host = volume(root)
    out_dev, out = volume(output_root or root)
    host_free = shutil.disk_usage(host).free
    out_free = shutil.disk_usage(out).free
    if host_free < assets_bytes:
        raise ValueError('Insufficient host disk space for task snapshot')
    needed = images_bytes + (assets_bytes if host_dev == out_dev else 0)
    if out_free < needed:
        raise ValueError(f'Insufficient results disk space: required {needed / 2 ** 30:.2f} GiB, available {out_free / 2 ** 30:.2f} GiB')
    return out_free

def image_bytes(count, size):
    return int(count * (size[0] * size[1] * 3.02 + 2048 if size else 8 * 1024 * 1024))
