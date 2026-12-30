"""Read-only frame audit. No Coordinator construction, writes or reconciliation."""
from pathlib import Path
import re
from PIL import Image
from . import core, outputs

def inspect_job(directory, job='', in_flight=()):
    root = Path(directory).resolve()
    if job and (not re.fullmatch('[a-f0-9]{16}', job)):
        raise ValueError('Invalid Task Number')
    active = root / 'active.json'
    snap = core.read(active) if active.is_file() else {}
    if not job:
        job = snap.get('job', '')
    if not re.fullmatch('[a-f0-9]{16}', job):
        raise ValueError('No current task, please specify a task number')
    folder = root / 'jobs' / job
    if snap.get('job') != job:
        snap = core.read(folder / 'archived-active.json')
    if snap.get('job') != job or not snap.get('frames'):
        raise ValueError('Job snapshot missing or not matched')
    image_folder = outputs.frames(root, snap, check=True)
    assets = []
    for name, metadata in snap.get('assets', {}).items():
        if name not in core.ALLOWED_ASSETS:
            raise ValueError('An abnormal file name exists in the snapshot list')
        path = folder / 'assets' / name
        if not path.is_file() or core.sha(path) != metadata.get('sha'):
            assets.append(name)
    recorded = {}
    for event in core.Journal(folder / 'journal.ndjson').events():
        if event.get('e') == 'done':
            recorded[int(event['fid'])] = event.get('digest', '')
        elif event.get('e') == 'requeue':
            for fid in event.get('fids', []):
                recorded.pop(int(fid), None)
    groups = {key: [] for key in ('verified', 'recoverable', 'missing', 'corrupt', 'conflict', 'pending', 'in_flight', 'unreadable')}
    busy = set(in_flight)
    for row in snap['frames']:
        fid = int(row['id'])
        image = image_folder / f'{fid:06}.png'
        side = image.with_suffix('.sha256')
        if fid in busy or image.with_suffix('.partial.png').exists():
            kind = 'in_flight' if fid in busy else 'unreadable'
        else:
            try:
                if not image.is_file():
                    kind = 'missing' if fid in recorded or side.is_file() else 'pending'
                else:
                    tag = side.read_text('ascii').strip() if side.is_file() else ''
                    if not core.verify_image(image, '', snap.get('size')):
                        kind = 'corrupt'
                    else:
                        try:
                            with Image.open(image) as decoded:
                                decoded.load()
                        except (OSError, ValueError):
                            groups['corrupt'].append(fid)
                            continue
                        digest = core.sha(image)
                        if tag and tag != digest or (recorded.get(fid) and recorded[fid] != digest):
                            kind = 'conflict'
                        elif not tag or fid not in recorded:
                            kind = 'recoverable'
                        else:
                            kind = 'verified'
            except (OSError, UnicodeError):
                kind = 'unreadable'
        groups[kind].append(fid)
    good = len(groups['verified']) + len(groups['recoverable'])
    return dict(job=job, read_only=True, total=len(snap['frames']), usable_frames=good, usable_percent=round(good * 100 / len(snap['frames']), 2), bad_assets=assets, counts={key: len(values) for key, values in groups.items()}, ranges={k: core.ids_to_spec(v) for k, v in groups.items() if v and k != 'verified'})
