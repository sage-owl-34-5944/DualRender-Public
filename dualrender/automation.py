"""Structured operations shared by the CLI and the stdio MCP server."""
import argparse
import json
from pathlib import Path
import sys
from typing import Literal
from . import VERSION, checks, control, core, diagnostics, rehearsal

def doctor() -> dict[str, object]:
    """Read the local GPU, driver, Blender availability and free disk space without rendering."""
    folder = control.location().parent
    blender = checks.find_blender()
    driver = checks.display_drivers()
    return dict(version=VERSION, blender_found=bool(blender), driver=driver, hardware=diagnostics.hardware(driver), local_free_gib=round(checks.folder_info(folder) / 2 ** 30, 2))

def inspect_preset(path: str) -> dict[str, object]:
    """Inspect a local DualRender/1 JSON preset, model hash and shot counts. No script or Blender is executed."""
    p = Path(path).resolve()
    if p.suffix.lower() != '.json' or not p.is_file() or p.stat().st_size > 1024 * 1024:
        raise ValueError('Please select a valid preset JSON file')
    data = core.read(p)
    if not isinstance(data, dict) or data.get('format') != 'DualRender/1' or (not isinstance(data.get('fields'), dict)):
        raise ValueError('DualRender/1 preset required')
    fields = data['fields']

    def file(key):
        value = fields.get(key)
        if not isinstance(value, str) or not value.strip():
            raise ValueError('Preset Missing ' + key)
        return (p.parent / value).resolve()
    from .projects import normalize_kind
    task = normalize_kind(fields.get('task_type'))
    if task not in ('Frame rendering', 'Shot-based (film.py)', 'Command template'):
        raise ValueError('Invalid task type')
    result = dict(type=task, smart=bool(data.get('smart', True)), check='static', rendered=False)
    if task == 'Command template':
        result['frames'] = len(core.parse_free_range(fields.get('span_cmd', '')))
        result['has_template'] = bool(fields.get('template', '').strip())
        return result
    model = file('model')
    if not model.is_file() or model.suffix.lower() != '.blend':
        raise ValueError('Pre-connected.blend model does not exist')
    result.update(model=model.name, model_bytes=model.stat().st_size, blender_found=bool(fields.get('blender') and file('blender').is_file()))
    if task == 'Frame rendering':
        result['range'] = fields.get('span_frames', '')
        return result
    driver = file('engine')
    cfg = core.read(driver / 'config.json')
    shots = core.read(driver / 'shots.json')
    compile((driver / 'film.py').read_text('utf-8-sig'), 'film.py', 'exec')
    expected = cfg.get('model_sha256')
    if expected and core.sha(model).lower() != expected.lower():
        raise ValueError('The model is not consistent with the SHA-256 that the camera bound.')
    result.update(hash_verified=bool(expected), shots=len(shots), profile=fields.get('profile', 'draft'), profiles={})
    for key in ('preview', 'draft', 'final'):
        if key not in cfg['profiles']:
            continue
        fps = cfg['draft_fps'] if key == 'draft' else cfg['fps']
        counts = [1 if key == 'preview' else int(row['seconds'] * fps) for row in shots]
        if not counts or min(counts) < 1:
            raise ValueError('The lens is invalid.')
        w, h = cfg['profiles'][key][:2]
        n = sum(counts)
        result['profiles'][key] = dict(frames=n, width=w, height=h, estimate_gib=round((n * (w * h * 3.02 + 2048) + result['model_bytes'] + 2097152) / 2 ** 30, 3))
    selected = result['profiles'].get(result['profile'])
    if not selected:
        raise ValueError('No valid output specification specified')
    span = fields.get('span_shot', '')
    result['selected_frames'] = len(core.parse_range(span, selected['frames'])) if span.strip() else selected['frames']
    return result

def rehearse() -> dict[str, object]:
    """Run a six-stage two-node simulation on loopback using temporary fixtures. No real work is claimed."""
    return rehearsal.run()

def hosts() -> dict[str, object]:
    """List running local GUI hosts and their session IDs."""
    return control.hosts()

def status(host: str='') -> dict[str, object]:
    """Read queue progress, GPU and per-node performance of a local GUI host."""
    return control.call('status', host)

def history(host: str='') -> dict[str, object]:
    """List current, waiting and archived projects with full job IDs."""
    return control.call('history', host)

def report(host: str='') -> dict[str, object]:
    """Return a diagnostic JSON summary without paths, computer names, keys or templates."""
    return control.call('report', host)

def pause(host: str='') -> dict[str, object]:
    """Pause new assignments and automatic queue switching. In-flight frames finish normally."""
    return control.call('pause', host)

def move(job: str, direction: Literal['up', 'down'], host: str='') -> dict[str, object]:
    """Move one waiting job up or down by one place. The queue must be paused."""
    return control.call('move', host, job=job, direction=direction)

def schedule(mode: Literal['smart', 'fixed'], host: str='') -> dict[str, object]:
    """Select performance-based or fixed batches for future claims on the local host."""
    if mode not in ('smart', 'fixed'):
        raise ValueError('Only support smart or fixed')
    return control.call('schedule', host, smart=mode == 'smart')

def latest_preset(template: str, directory: str='', output: str='', engine: str='') -> dict[str, object]:
    """Find the latest version in the same named model series. Check exact shot binding. Optional output creates a new preview preset without overwriting files."""
    from .projects import find_latest
    return find_latest(template, directory, output, engine)

def enqueue_preset(path: str, project: str='', position: int=0, host: str='', output_root: str | None=None) -> dict[str, object]:
    """Freeze a trusted preset on the local paused host. Optional output_root specifies an absolute results folder for this job. Insert at one-based position or append (0). Never start work. Check history before retrying."""
    return control.call('enqueue', host, path=str(Path(path).resolve()), project=project, position=position, output_root=output_root)

def audit_frames(job: str='', directory: str='', host: str='') -> dict[str, object]:
    """Read-only frame and asset verification. Defaults to the active job. Specify a host data directory for offline inspection, or a local host session ID."""
    from .audit import inspect_job
    if directory:
        if host:
            raise ValueError('Please select one of the offline directories or main event messages')
        return inspect_job(directory, job)
    return control.call('audit', host, job=job)

def project_health(path: str, host: str='', offline: bool=False) -> dict[str, object]:
    """Read-only project checks with local Blender (no render). Includes the queue when connected. Use offline for a preset-only check."""
    from .maintenance import health
    preset = str(Path(path).resolve())
    if not offline and (host or hosts()['hosts']):
        return control.call('health', host, path=preset)
    return health(preset)

def repair_plan(job: str, host: str='') -> dict[str, object]:
    """Preview missing, damaged and conflicting frames only. Confirmation and paused insertion are available in the GUI frame report."""
    return control.call('repair_plan', host, job=job)

def batch_queue(edit: Literal['move', 'remove', 'undo'], jobs: list[str] | None=None, position: int=0, host: str='') -> dict[str, object]:
    """Edit waiting jobs only. Move a group to a one-based start position, remove without deletion, or undo the last edit."""
    return control.call('batch', host, edit=edit, jobs=jobs or [], position=position)
TOOLS = (doctor, inspect_preset, rehearse, hosts, status, history, report, pause, move, schedule, latest_preset, enqueue_preset, audit_frames, project_health, repair_plan, batch_queue)

def mcp_server():
    from mcp.server.mcpserver import MCPServer
    from mcp.types import ToolAnnotations
    server = MCPServer('dualrender', version=VERSION, log_level='ERROR', instructions='Use hosts to select the local session. Rehearsal is isolated. No tool starts rendering.')
    for func in TOOLS:
        server.tool(name='dualrender_' + func.__name__, structured_output=True, annotations=ToolAnnotations(readOnlyHint=func not in (move, pause, schedule, rehearse, enqueue_preset, latest_preset, batch_queue), destructiveHint=False, idempotentHint=func not in (move, enqueue_preset, latest_preset, batch_queue), openWorldHint=False))(func)
    return server

def main():
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, 'reconfigure'):
            stream.reconfigure(encoding='utf-8')
    parser = argparse.ArgumentParser(prog='dualrender', description='Double replicating the machine interface. No retrofitting.')
    parser.add_argument('--version', action='version', version=VERSION)
    sub = parser.add_subparsers(dest='command', required=True)
    sub.add_parser('mcp', help='Start stdio MCP service')
    for func in TOOLS:
        cmd = sub.add_parser(func.__name__.replace('_', '-'), help=func.__doc__)
        cmd.set_defaults(func=func)
        if func in (status, history, report, pause, move, schedule, audit_frames, enqueue_preset, project_health, repair_plan, batch_queue):
            cmd.add_argument('--host', default='', help='Host number, default selection of only session')
        if func == move:
            cmd.add_argument('job')
            cmd.add_argument('direction', choices=('up', 'down'))
        if func == schedule:
            cmd.add_argument('mode', choices=('smart', 'fixed'))
        if func == project_health:
            cmd.add_argument('path')
            cmd.add_argument('--offline', action='store_true')
        if func == repair_plan:
            cmd.add_argument('job')
        if func == batch_queue:
            cmd.add_argument('edit', choices=('move', 'remove', 'undo'))
            cmd.add_argument('jobs', nargs='*')
            cmd.add_argument('--position', type=int, default=0)
        if func == latest_preset:
            cmd.add_argument('template')
            for key in ('directory', 'engine', 'output'):
                cmd.add_argument('--' + key, default='')
        if func == enqueue_preset:
            cmd.add_argument('path')
            cmd.add_argument('--project', default='')
            cmd.add_argument('--output-root', default=None, help='Render output directory (absolute path)')
            cmd.add_argument('--position', default=0, type=int)
        if func == audit_frames:
            cmd.add_argument('--directory', default='')
            cmd.add_argument('--job', default='')
        if func == inspect_preset:
            cmd.add_argument('path')
    args = vars(parser.parse_args())
    if args.pop('command') == 'mcp':
        mcp_server().run(transport='stdio')
        return 0
    try:
        func = args.pop('func')
        result = func(**args)
        print(json.dumps(result, ensure_ascii=False))
        return 1 if result.get('passed') is False or result.get('matched') is False else 0
    except Exception as exc:
        print(json.dumps(dict(error=str(exc), type=type(exc).__name__), ensure_ascii=False))
        return 1
