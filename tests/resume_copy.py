"""Read-only import check against a copy of a paused station task."""
import hashlib, json, shutil, sys, tempfile
from pathlib import Path
from dualrender import core
source = Path(sys.argv[1])
snapshot = source / 'Task Records' / 'active.json'
snap = json.loads(snapshot.read_text('utf-8-sig'))
job = snap['job']
journal = snapshot.parent / 'jobs' / job / 'journal.ndjson'
frames = Path(snap['output_root']) / ('DualRender-' + job) / 'frames'
original = {p: core.sha(p) for p in (snapshot, journal)}
with tempfile.TemporaryDirectory() as tmp:
    root = Path(tmp)
    data = root / 'records'
    d = data / 'jobs' / job
    d.mkdir(parents=True)
    snap['output_root'] = str(root / 'results')
    shutil.copy2(journal, d / journal.name)
    (data / 'active.json').write_text(json.dumps(snap), 'utf8')
    copies = shutil.copytree(frames, root / 'results' / ('DualRender-' + job) / 'frames')
    expected = {int(p.stem) for p in copies.glob('*.png')}
    c = core.Coordinator(data)
    s = c.status()
    confirmed = {f['id'] for f in c.state['frames'] if f['status'] == 'done'}
    print(job, {k: s[k] for k in ('mode', 'done', 'total', 'pending', 'failed', 'leased')})
    assert confirmed == expected and (not s['failed']) and (not s['leased'])
    print('confirmed on copy', len(confirmed), 'first pending', min((f['id'] for f in c.state['frames'] if f['status'] == 'pending')))
    assert all((core.sha(p) == h for p, h in original.items()))
    print('live snapshot and journal SHA256 unchanged')
