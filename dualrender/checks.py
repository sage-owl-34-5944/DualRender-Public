"""Read-only startup and job checks. Never execute a project driver or render a frame."""
import json
import os
from pathlib import Path
from . import children
import shutil
import subprocess
import sys
from . import core, outputs
INSPECT = "\nimport bpy, json, os\ns=bpy.context.scene\nr=s.render\nexternal=[i.name for i in bpy.data.images if i.users and i.source in {'FILE','SEQUENCE','MOVIE','TILED'} and not i.packed_file]\nlibraries=[x.name for x in bpy.data.libraries if not x.packed_file]\nprint('DRCHECK '+json.dumps(dict(images=len(bpy.data.images),external=external,libraries=libraries,\n start=s.frame_start,end=s.frame_end,width=r.resolution_x,height=r.resolution_y,\n percent=r.resolution_percentage,camera=s.camera.name if s.camera else '',engine=r.engine)))\n"

def folder_info(folder):
    path = Path(folder).resolve()
    while not path.exists() and path != path.parent:
        path = path.parent
    if not path.is_dir() or not os.access(path, os.W_OK):
        raise ValueError(f'Directory is not written or disk is not available. Check {folder}')
    return shutil.disk_usage(path).free

def display_drivers():
    """Read Windows device status. A healthy device does not prove Cycles support."""
    if os.name != 'nt':
        return 'The card driver is only available in Windows'
    powershell = Path(os.environ.get('SystemRoot', 'C:\\Windows')) / 'System32/WindowsPowerShell/v1.0/powershell.exe'
    script = '[Console]::OutputEncoding=[Text.Encoding]::UTF8; Get-CimInstance Win32_VideoController -ErrorAction Stop | Select-Object Name,DriverVersion,ConfigManagerErrorCode | ConvertTo-Json -Compress'
    try:
        res = subprocess.run([str(powershell), '-NoProfile', '-NonInteractive', '-Command', script], encoding='utf-8-sig', errors='replace', capture_output=True, timeout=8, check=True, creationflags=core.NO_WINDOW)
        rows = json.loads(res.stdout)
        devices = []
        for row in rows if isinstance(rows, list) else [rows]:
            code = row.get('ConfigManagerErrorCode')
            status = 'OK' if code == 0 else 'Status unknown' if code is None else f'Device error code {code}'
            version = row.get('DriverVersion') or 'Unknown'
            devices.append(f"{row.get('Name') or 'GPU'} · Driver {version} · {status}")
        if devices:
            return '  /  '.join(devices)
    except (OSError, subprocess.SubprocessError, ValueError, AttributeError):
        pass
    return 'GPU driver unavailable. Check Windows Device Manager.'

def startup(root, cache, blender):
    lines = []
    for name, folder in (('Data Disk', root),) if Path(root).drive == Path(cache).drive else (('Host Disk', root), ('Cache Disk', cache)):
        try:
            lines.append(f'{name} {Path(folder).drive} Available {folder_info(folder) / 2 ** 30:.1f} GiB')
        except Exception:
            lines.append(f'{name}Subject to inspection')
    lines.append('Found Blender' if blender and Path(blender).is_file() else 'No Blender specified, distributed by host')
    return '   ·   '.join(lines)

def find_blender():
    from glob import glob
    paths = [shutil.which('blender.exe'),Path(sys.executable).parent/'blender.exe']
    for root in (os.getenv('ProgramFiles','C:/Program Files'), 'D:/Program Files', 'D:/', 'E:/'):
        paths.extend(sorted(glob(str(Path(root)/'Blender Foundation'/'Blender *'/'blender.exe')),reverse=True))
        paths.append(Path(root)/'Blender'/'blender.exe')
    return next((str(p) for p in paths if p and Path(p).is_file()),'')

def inspect_scene(exe, model):
    result = children.run([str(exe), '-b', '--factory-startup', '--disable-autoexec', str(model), '--python-exit-code', '1', '--python-expr', INSPECT], stdout=subprocess.PIPE, stderr=subprocess.STDOUT, timeout=240, encoding='utf8', errors='replace', creationflags=core.NO_WINDOW)
    for line in result.stdout.splitlines():
        if result.returncode == 0 and line.startswith('DRCHECK '):
            return json.loads(line[8:])
    raise ValueError('The model has failed to read only. Please check the file with the Blunder version.')

def preflight(root, *, driver, blender='', model='', engine_dir='', profile='draft', span='', options=None, template='', size=None, output_root='', **unused):
    from .storage import writable_path
    writable_path(root)
    if output_root:
        writable_path(output_root)
    report = []
    if driver not in core.DRIVERS:
        raise ValueError('Invalid task type')
    count = 0
    source_size = 0
    cfg = {}
    if driver == 'command':
        if not template.strip():
            raise ValueError('Command template is empty')
        if '{blender}' in template and (not blender):
            raise ValueError('The command needs to be specified Blender')
        if '{blend}' in template and (not model):
            raise ValueError('The command needs to specify a model')
        count = len(core.parse_free_range(span))
        report.append('Command template only check placeholder and range, not executed')
    if driver == 'shot':
        directory = Path(engine_dir)
        for name in ('film.py', 'config.json', 'shots.json'):
            if not (directory / name).is_file():
                raise ValueError(f'Script directory missing {name}')
        compile((directory / 'film.py').read_text('utf-8-sig'), 'film.py', 'exec')
        cfg = core.read(directory / 'config.json')
        rows = core.read(directory / 'shots.json')
        frames = core.frame_rows(rows, cfg, profile)
        count = len(core.parse_range(span, len(frames)))
        size = cfg['profiles'][profile][:2]
        if not count or len(size) != 2 or min(size) <= 0:
            raise ValueError('The number or resolution of the lens is invalid')
        report.append(f"The driver's grammar is passed.{len(rows)} The mirror,{profile} Select {count}/{len(frames)} frames")
    if driver != 'command' or blender:
        if not Path(blender).is_file():
            raise ValueError('Blender kernel not found')
        report.append(core.version(blender))
    if driver != 'command' or model:
        if not Path(model).is_file():
            raise ValueError('Please select a valid model file')
        source_size = Path(model).stat().st_size
        if cfg.get('model_sha256') and core.sha(model).lower() != cfg['model_sha256'].lower():
            raise ValueError('The model does not match the camera-driven bound version, select the corresponding version')
        if blender and Path(model).suffix.lower() == '.blend':
            sc = inspect_scene(blender, model)
            missing = sc['external'] + sc['libraries']
            if missing:
                raise ValueError(f'Found {len(missing)} Please save a copy after packing the resources.\n' + '、'.join(missing[:8]))
            report.append(f"Models readable. Together. {sc['images']} Image, unpackaged image or link library not found")
            if driver == 'frames':
                if not sc['camera']:
                    raise ValueError("There's no live camera on the scene.")
                count = len(core.parse_range(span, sc['end'] - sc['start'] + 1))
                percent = (options or {}).get('resolution_percent') or sc['percent']
                size = [int(sc[k] * percent / 100) for k in ('width', 'height')]
                report.append(f"{sc['engine']} · {sc['camera']} · {sc['start']}–{sc['end']}, selected {count} frames")
        elif driver == 'frames':
            raise ValueError('Generic frame model requires.blend model')
    output_root = outputs.normalize(output_root)
    free = folder_info(root)
    if driver == 'shot':
        source_size += sum(((directory / name).stat().st_size for name in ('shots.json', 'config.json', 'film.py')))
    images = outputs.image_bytes(count, size)
    estimate = source_size + 2097152 + (0 if output_root else images)
    if output_root:
        available = outputs.space(root, output_root, source_size + 2097152, images)
        report.append(f'Output folder {output_root} • Available {available / 2 ** 30:.2f} GiB . Frame document estimates {images / 2 ** 30:.2f} GiB')
    if free < estimate:
        raise ValueError(f'Insufficient disk space: required {estimate / 2 ** 30:.2f} GiB, available {free / 2 ** 30:.2f} GiB')
    if size:
        report.append(f'Output {size[0]} × {size[1]}')
    report.append(f'Host Disk Available {free / 2 ** 30:.1f} GiB, this disk estimates {estimate / 2 ** 30:.2f} GiB')
    return report
