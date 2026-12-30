"""Double Render core: offline double rendering queue within a trusted local area network.

Design elements
- The mainframe is the only authoritative account book; the secondary (Worker) collects the frame of the lease through HTTP and transmits it back to PNG.
- Enduring in three pieces: Active.json (unchangeable task snapshot), Verified.ndjson (validation cache), journal.ndjson (additional log).
  The fragile state of heart beats, leases, etc., is stored only in memory, avoiding rewrite of the whole status document at each request.
- Three drivers: frames (general .blend dye), command (auto-defined command template), shot (film.py camera driver example).
"""
from __future__ import annotations
import hashlib, hmac, json, os, re, secrets, shutil, socket, subprocess, sys, tempfile, threading, time, urllib.error, urllib.request, uuid, zipfile
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from PIL import Image
from . import VERSION, outputs, resident
from . import telemetry
from . import delivery, portable, outbox
from .lan import Pairing
from .job_queue import JobQueue
from .workspace import Workspace
from .storage import worker_env
LEASE = 120
MAX_IMAGE = 96 * 1024 * 1024
NO_WINDOW = getattr(subprocess, 'CREATE_NO_WINDOW', 0)
KEY_ALPHABET = 'ABCDEFGHJKLMNPQRSTUVWXYZ23456789'
DRIVERS = {'frames': 'Frame rendering', 'command': 'Command template', 'shot': 'Shot-based (film.py)'}
ALLOWED_ASSETS = ('model.blend', 'film.py', 'config.json', 'shots.json', 'job.json')
SNAPSHOT_KEYS = ('output_root', 'repair_source', 'repair_reference', 'job', 'project', 'mode', 'profile', 'driver', 'layout', 'title', 'assets', 'size', 'fps', 'engine', 'engine_sha', 'total_frames_in_timeline', 'chunk', 'created', 'options', 'template')

def sha(p):
    with Path(p).open('rb') as f:
        return hashlib.file_digest(f, 'sha256').hexdigest()

def read(p):
    return json.loads(Path(p).read_text('utf-8-sig'))

def atomic_json(p, v):
    p = Path(p)
    tmp = p.with_suffix('.tmp')
    tmp.write_text(json.dumps(v, ensure_ascii=False, separators=(',', ':')), 'utf-8')
    os.replace(tmp, p)

def normalize_key(s):
    return re.sub('[^A-Za-z0-9]', '', str(s or '')).upper()

def fmt_token(token):
    t = str(token or '')
    return t[:4] + '-' + t[4:] if len(t) == 8 else t

def verify_image(p, digest, size):
    try:
        if digest and sha(p) != digest:
            return False
        with Image.open(p) as im:
            if im.format != 'PNG':
                return False
            if size and tuple(size) and (im.size != tuple(size)):
                return False
            if im.size[0] < 1 or im.size[1] < 1:
                return False
            im.verify()
        return True
    except Exception:
        return False

def version(exe):
    return subprocess.check_output([str(exe), '--version'], timeout=30, creationflags=NO_WINDOW, encoding='utf-8', errors='replace').splitlines()[0].strip()

def probe_blend(exe, model, options=None):
    """Read resolution / fps / frame range from a .blend without opening a UI."""
    pct = (options or {}).get('resolution_percent')
    expr = 'import bpy,json; s=bpy.context.scene; r=s.render; pct=int(' + (str(int(pct)) if pct else 'int(r.resolution_percentage)') + "); print('DRPROBE'+json.dumps({'w':int(r.resolution_x*pct/100),'h':int(r.resolution_y*pct/100),'fps':round(r.fps/r.fps_base,4),'start':int(s.frame_start),'end':int(s.frame_end),'engine':str(r.engine)}))"
    out = subprocess.run([str(exe), '-b', '--factory-startup', '--disable-autoexec', str(model), '--python-exit-code', '1', '--python-expr', expr], stdout=subprocess.PIPE, stderr=subprocess.STDOUT, timeout=240, creationflags=NO_WINDOW, encoding='utf-8', errors='replace').stdout or ''
    for line in out.splitlines():
        if line.startswith('DRPROBE'):
            return json.loads(line[7:].strip())
    tail = ' | '.join(out.strip().splitlines()[-4:])
    raise ValueError('Unable to read the render settings of .blend (file corrupted, occupied or not valid Blender Project):' + tail)

def frame_rows(rows, cfg, profile):
    rate = cfg['draft_fps'] if profile == 'draft' else cfg['fps']
    result = []
    for j, row in enumerate(rows, 1):
        n = 1 if profile == 'preview' else int(row['seconds'] * rate)
        if n < 1:
            raise ValueError("The camera doesn't have a valid frame.")
        for k in range(n):
            result.append((len(result) + 1, j, k, n))
    return result

def shot_repeat_ids(meta, rows, cfg, profile):
    """Map half-open time intervals within each shot, rounding outwards."""
    target = frame_rows(rows, cfg, profile)
    offsets = {j: (fid, n) for fid, j, k, n in target if k == 0}
    selected = set()
    for frame in meta['frames']:
        j, k, old_n = (int(frame[key]) for key in ('j', 'k', 'n'))
        if j not in offsets or not 0 <= k < old_n:
            raise ValueError('The original spectroscope or frame is invalid and cannot map to the new mode')
        start, new_n = offsets[j]
        first = k * new_n // old_n
        end = ((k + 1) * new_n + old_n - 1) // old_n
        selected.update(range(start + first, start + end))
    if not selected:
        raise ValueError('The original task has no mapable frame')
    return (selected, len(target))

def parse_range(s, total):
    if not s.strip():
        return set(range(1, total + 1))
    ans = set()
    for x in s.split(','):
        vals = x.strip().split('-')
        if len(vals) > 2:
            raise ValueError('Frame range format error')
        a = int(vals[0])
        b = int(vals[-1])
        if not 1 <= a <= b <= total:
            raise ValueError(f'The frame number should be 1 to {total}')
        ans.update(range(a, b + 1))
    if not ans:
        raise ValueError('No frames selected')
    return ans

def parse_frame_spec(s, start, total):
    """Global positions (1..total) -> actual scene frame numbers."""
    return [start + p - 1 for p in sorted(parse_range(s, total))]

def parse_free_range(s):
    if not str(s).strip():
        raise ValueError('Please fill in the frame range, e.g. 1-120 or 1,3,5-10.')
    ans = set()
    for x in str(s).split(','):
        vals = x.strip().split('-')
        if len(vals) not in (1, 2):
            raise ValueError('Frame range format error')
        a = int(vals[0])
        b = int(vals[-1])
        if a < 0 or b < 0 or a > b or (b > 999999):
            raise ValueError('The frame number should be 0 to 999999.')
        ans.update(range(a, b + 1))
    if not ans:
        raise ValueError('No frames selected')
    return sorted(ans)

def ids_to_spec(ids):
    """[1,2,3,5,9,10] -> '1-3,5,9-10'"""
    ids = sorted({int(x) for x in ids})
    if not ids:
        return ''
    parts = []
    a = b = ids[0]
    for x in ids[1:]:
        if x == b:
            continue
        if x == b + 1:
            b = x
        else:
            parts.append(f'{a}-{b}' if a != b else f'{a}')
            a = b = x
    parts.append(f'{a}-{b}' if a != b else f'{a}')
    return ','.join(parts)

class VerifyIndex:
    """Append-only (frame id, size, mtime_ns, digest) cache avoiding full re-hash on every host start."""

    def __init__(self, path):
        self.path = Path(path)
        self.map = {}
        try:
            with self.path.open('r', encoding='utf-8', errors='replace') as f:
                for line in f:
                    line = line.strip()
                    if not line:
                        continue
                    try:
                        d = json.loads(line)
                        self.map[int(d['i'])] = (int(d['s']), int(d['m']), str(d['h']))
                    except Exception:
                        pass
        except OSError:
            pass

    def matches(self, fid, p, digest):
        e = self.map.get(int(fid))
        if not e:
            return False
        try:
            st = Path(p).stat()
        except OSError:
            return False
        return e[0] == st.st_size and e[1] == st.st_mtime_ns and (e[2] == digest)

    def record(self, fid, p, digest):
        try:
            st = Path(p).stat()
        except OSError:
            return
        self.map[int(fid)] = (st.st_size, st.st_mtime_ns, digest)
        try:
            with self.path.open('a', encoding='utf-8') as f:
                f.write(json.dumps({'i': int(fid), 's': st.st_size, 'm': st.st_mtime_ns, 'h': digest}, separators=(',', ':')) + '\n')
        except OSError:
            pass

class Journal:
    """Append-only event log: tries changes, completed frames, retry resets."""

    def __init__(self, path):
        self.path = Path(path)

    def append(self, ev):
        try:
            with self.path.open('a', encoding='utf-8') as f:
                f.write(json.dumps(ev, ensure_ascii=False, separators=(',', ':')) + '\n')
        except OSError:
            pass

    def events(self):
        try:
            with self.path.open('r', encoding='utf-8', errors='replace') as f:
                for line in f:
                    line = line.strip()
                    if not line:
                        continue
                    try:
                        yield json.loads(line)
                    except Exception:
                        continue
        except OSError:
            return
GENERIC_DRIVER = r'''
import bpy, json, os, sys, time
from pathlib import Path
q = json.loads(Path(sys.argv[sys.argv.index("--") + 1]).read_text("utf-8-sig"))
root = Path(q["root"]).resolve()
opts = q.get("options") or {}
sc = bpy.context.scene
r = sc.render
if str(opts.get("device", "GPU")).upper() != "CPU":
    try:
        cp = bpy.context.preferences.addons["cycles"].preferences
        picked = False
        for typ in ("OPTIX", "CUDA", "HIP", "ONEAPI"):
            try:
                cp.compute_device_type = typ
                cp.get_devices()
                for d in cp.devices:
                    d.use = (d.type == typ)
                if any(d.use for d in cp.devices):
                    picked = True
                    break
            except Exception:
                pass
        sc.cycles.device = "GPU" if picked else "CPU"
    except Exception:
        pass
else:
    sc.cycles.device = "CPU"
if opts.get("samples"):
    sc.cycles.samples = int(opts["samples"])
if opts.get("resolution_percent"):
    r.resolution_percentage = int(opts["resolution_percent"])
depth = getattr(r.image_settings,"color_depth","8")
mode = getattr(r.image_settings,"color_mode","RGB")
r.image_settings.file_format = "PNG"
r.image_settings.color_mode = mode if mode in {"BW","RGBA","RGB"} else "RGB"
r.image_settings.color_depth = "8" if depth=="8" else "16"
r.image_settings.compression = 20
print("DR DEVICE", r.engine, r.resolution_x, r.resolution_y, r.resolution_percentage, getattr(getattr(sc, "cycles", None), "device", "?"), flush=True)
total = len(q["todo"])
for i, (fid, frame) in enumerate(q["todo"], 1):
    if (Path(__file__).resolve().parent / "STOP").exists():
        print("DR PAUSED", flush=True)
        break
    if opts.get("camera"):
        # Only a still override may detach cuts in this disposable scene.
        for marker in sc.timeline_markers:
            if marker.camera:
                marker.camera = None
    sc.frame_set(int(frame))
    if opts.get("camera"):
        cam = sc.objects.get(opts["camera"])
        if not cam or cam.type != "CAMERA":
            raise ValueError("Unknown camera")
        sc.camera = cam
    print("DR CURRENT", fid, flush=True)
    dest = root / ("%06d.png" % int(fid))
    tmp = root / ("%06d.partial.png" % int(fid))
    r.filepath = str(tmp)
    res = bpy.ops.render.render(write_still=True)
    if res != {"FINISHED"} or not tmp.is_file():
        raise RuntimeError("render failed at frame %s" % frame)
    os.replace(tmp, dest)
    print("IMAGE", str(dest), flush=True)
    print("DR PROGRESS %d / %d" % (i, total), flush=True)
    if i < total and q.get("wait_for_upload"):
        ack = root / ("%06d.ack" % int(fid))
        deadline = time.monotonic() + 780
        while not ack.exists() and not (Path(__file__).resolve().parent / "STOP").exists():
            if time.monotonic() >= deadline:
                raise RuntimeError("Worker acknowledgement timed out")
            time.sleep(.04)
else:
    print("DR COMPLETE", total, flush=True)
'''

class Coordinator(JobQueue):

    def __init__(self, root, progress=None):
        from .storage import writable_path
        self.root = writable_path(root)
        self.root.mkdir(parents=True, exist_ok=True)
        self.lock = threading.RLock()
        self.default_output_root = ''
        self.workers = {}
        self.viewers = {}
        from .diagnostics import load_tests
        self.link_path = self.root / 'link-tests.json'
        self.link_tests = load_tests(self.link_path)
        self.hardware = {}
        self.pairing = Pairing(self.root)
        self.smart = True
        self.tokenfile = self.root / 'pairing.txt'
        if not self.tokenfile.exists():
            raw = ''.join((secrets.choice(KEY_ALPHABET) for _ in range(8)))
            self.tokenfile.write_text(raw[:4] + '-' + raw[4:], 'ascii')
        self.token = self.tokenfile.read_text('ascii').strip()
        self.snapshotfile = self.root / 'active.json'
        self.state = None
        self.journal = None
        self.verified = None
        self.done_log = []
        self._node_durs = {}
        self.run_since = None
        self.active_seconds = 0.0
        with self.lock:
            if self._load():
                self.reconcile(progress)
            self.init_queue()

    def _load(self):
        if not self.snapshotfile.exists():
            return False
        snap = read(self.snapshotfile)
        job = snap['job']
        d = self.root / 'jobs' / job
        frames = []
        for row in snap.get('frames', []):
            frames.append(dict(id=int(row['id']), j=int(row.get('j', 0)), k=int(row.get('k', 0)), n=int(row.get('n', 0)), frame=int(row.get('frame', 0)), status='pending', owner='', lease='', until=0, digest='', tries=0, dur=0.0, started=0.0))
        snap['frames'] = frames
        snap.setdefault('mode', 'paused')
        snap.setdefault('driver', 'shot' if snap.get('profile') else 'frames')
        snap.setdefault('layout', 'shot' if snap['driver'] == 'shot' else 'frame')
        snap.setdefault('title', DRIVERS.get(snap['driver'], snap['driver']))
        snap.setdefault('options', {})
        snap.setdefault('template', '')
        snap.setdefault('engine', '')
        snap.setdefault('engine_sha', '')
        snap.setdefault('size', None)
        snap.setdefault('fps', 24)
        self.state = snap
        self.journal = Journal(d / 'journal.ndjson')
        self.verified = VerifyIndex(d / 'verified.ndjson')
        byid = {f['id']: f for f in frames}
        done_ev = {}
        for ev in self.journal.events():
            try:
                e = ev.get('e')
                if e == 'tries':
                    for k, v in (ev.get('n') or {}).items():
                        f = byid.get(int(k))
                        if f is not None:
                            f['tries'] = max(0, int(v))
                elif e == 'done':
                    fid = int(ev['fid'])
                    f = byid.get(fid)
                    if f is not None:
                        f.update(status='done', digest=str(ev.get('digest', '')), owner=str(ev.get('owner', ''))[:80], until=0, tries=max(1, f['tries']))
                        f['dur'] = float(ev.get('dur', 0) or 0)
                        done_ev[fid] = ev
                elif e == 'reset':
                    fids = ev.get('fids')
                    for f in frames:
                        if f['status'] == 'done':
                            continue
                        if fids is None:
                            if f['tries'] >= 5:
                                f['tries'] = 0
                        elif f['id'] in fids:
                            f['tries'] = 0
                elif e == 'requeue':
                    for fid in ev.get('fids', []):
                        f = byid.get(int(fid))
                        if f is not None:
                            f.update(status='pending', owner='', lease='', until=0, digest='', tries=0)
            except Exception:
                continue
        self.done_log = []
        self._node_durs = {}
        for fid, ev in sorted(done_ev.items(), key=lambda kv: float(kv[1].get('ts', 0))):
            if byid.get(fid) and byid[fid]['status'] == 'done':
                dur = float(ev.get('dur', 0) or 0)
                owner = str(ev.get('owner', ''))
                self.done_log.append((float(ev.get('ts', 0)), dur, owner))
                self._preview_latest = (job, fid)
                if owner and dur > 0:
                    self._node_durs.setdefault(owner, []).append(dur)
        if frames and all((f['status'] == 'done' for f in frames)):
            self.state['mode'] = 'complete'
        else:
            self.state['mode'] = 'paused'
        return True

    def _snapshot_dict(self):
        s = self.state
        snap = {k: s[k] for k in SNAPSHOT_KEYS if k in s}
        if s.get('driver') == 'shot':
            snap['frames'] = [{k: f[k] for k in ('id', 'j', 'k', 'n')} for f in s['frames']]
        else:
            snap['frames'] = [{'id': f['id'], 'frame': f.get('frame', 0)} for f in s['frames']]
        snap['mode'] = 'paused'
        return snap

    def _write_snapshot(self):
        if self.state:
            atomic_json(self.snapshotfile, self._snapshot_dict())

    def _archive_current_snapshot(self):
        """Leave a copy of the current job snapshot inside its own job dir so it can be viewed / repeated later."""
        if not self.state:
            return
        atomic_json(self.jobdir() / 'archived-active.json', self._snapshot_dict())

    def _journal(self, ev):
        ev = dict(ev)
        ev['ts'] = round(time.time(), 3)
        if self.journal:
            self.journal.append(ev)

    def jobdir(self):
        return self.root / 'jobs' / self.state['job']

    def images(self, fid):
        return outputs.frames(self.root, self.state) / f'{int(fid):06}.png'

    def reconcile(self, progress=None):
        """Verify completed frames against sidecars; uses the verify index to skip re-hashing unchanged files."""
        if not self.state:
            return
        outputs.frames(self.root, self.state, check=True)
        frames = self.state['frames']
        size = self.state.get('size')
        idx = self.verified
        total = len(frames)
        for n, f in enumerate(frames, 1):
            p = self.images(f['id'])
            digest = ''
            try:
                digest = p.with_suffix('.sha256').read_text('ascii').strip()
            except OSError:
                pass
            ok = False
            if digest:
                if idx.matches(f['id'], p, digest):
                    ok = True
                elif verify_image(p, digest, size):
                    ok = True
                    idx.record(f['id'], p, digest)
            elif p.is_file():
                d = sha(p)
                if verify_image(p, d, size):
                    ok = True
                    digest = d
                    side = p.with_suffix('.sha256')
                    tmp = side.with_suffix('.tmp')
                    try:
                        tmp.write_text(digest, 'ascii')
                        os.replace(tmp, side)
                    except OSError:
                        pass
                    idx.record(f['id'], p, digest)
            if ok:
                if f['status'] != 'done' or f['digest'] != digest:
                    f.update(status='done', digest=digest, lease='', until=0)
            elif f['status'] != 'pending' or f['owner'] or f['lease'] or f['digest']:
                f.update(status='pending', owner='', lease='', until=0, digest='')
            if progress and (n % 25 == 0 or n == total):
                try:
                    progress(n, total)
                except Exception:
                    pass
        if frames:
            if all((f['status'] == 'done' for f in frames)):
                self.state['mode'] = 'complete'
            elif self.state.get('mode') == 'complete':
                self.state['mode'] = 'paused'

    def prepare(self, *, driver='frames', model='', engine_dir='', blender='', profile='draft', span='', chunk=6, template='', fps=None, size=None, options=None, progress=None, frame_ids=None, enqueue=False, project='', queue_position=0, expected_sources=None, output_root=None):
        with self._staging if enqueue else self.lock:
            if self.queue_running:
                raise ValueError('Please suspend the queue and then create or add a new task')
            if not enqueue and self.state and (self.state['mode'] != 'complete'):
                raise ValueError('The previous task has not yet been completed. Please continue with the original task or "archive the current task" before creating a new one.')
            if driver not in DRIVERS:
                raise ValueError('Unsupported task type')
            model = Path(model) if str(model).strip() else None
            blender = Path(blender) if str(blender).strip() else None
            options = dict(options or {})
            chunk = max(1, min(64, int(chunk)))
            title = ''
            if driver == 'shot':
                eng = Path(engine_dir) if str(engine_dir).strip() else None
                if not model or not model.is_file():
                    raise ValueError('Please select a valid.blend model file')
                if not eng or not eng.is_dir():
                    raise ValueError('Rendering script directory invalid (required to contain film.py, shoots.json, config.json)')
                for name in ('film.py', 'config.json', 'shots.json'):
                    if not (eng / name).is_file():
                        raise ValueError('Rendering script directory missing ' + name)
                if not blender or not blender.is_file():
                    raise ValueError('Please choose blender.exe')
                if profile not in ('preview', 'draft', 'final'):
                    raise ValueError('Unsupported Mode')
                if expected_sources is not None:

                    def checked_json(name):
                        raw = (eng / name).read_bytes()
                        if hashlib.sha256(raw).hexdigest() != expected_sources[name]:
                            raise ValueError('Camera configuration changes after precheck. Try again.')
                        return json.loads(raw.decode('utf-8-sig'))
                    cfg, rows = (checked_json('config.json'), checked_json('shots.json'))
                else:
                    cfg, rows = (read(eng / 'config.json'), read(eng / 'shots.json'))
                rows_f = frame_rows(rows, cfg, profile)
                ids = parse_range(span, len(rows_f))
                size = list(cfg['profiles'][profile][:2])
                fps_val = float(cfg['draft_fps'] if profile == 'draft' else cfg['fps'])
                frames = [dict(id=i, j=j, k=k, n=n, frame=0) for i, j, k, n in rows_f if i in ids]
                total = len(rows_f)
                title = f'Shot-based · {profile}（{len(frames)} Frame'
            elif driver == 'frames':
                if not model or not model.is_file():
                    raise ValueError('Please select a valid.blend model file')
                if not blender or not blender.is_file():
                    raise ValueError('Please choose blender.exe')
                probe = probe_blend(blender, model, options)
                start, end = (int(probe['start']), int(probe['end']))
                total = end - start + 1
                if total < 1:
                    raise ValueError('The frame range is invalid.')
                picks = parse_frame_spec(span, start, total)
                frames = [dict(id=f, frame=f, j=0, k=0, n=0) for f in picks]
                size = [int(probe['w']), int(probe['h'])]
                if size[0] < 1 or size[1] < 1:
                    raise ValueError('Scene Resolution Invalid')
                fps_val = float(probe['fps'] or 24)
                options.setdefault('device', 'GPU')
                title = f'Frame rendering · {size[0]}×{size[1]} · {len(frames)} frames'
            else:
                if not str(template).strip():
                    raise ValueError('Please fill in the command template.')
                picks = parse_free_range(span)
                frames = [dict(id=f, frame=f, j=0, k=0, n=0) for f in picks]
                total = len(frames)
                fps_val = float(fps or 24)
                if fps_val <= 0:
                    raise ValueError('Frame Rate Invalid')
                if size:
                    try:
                        size = [int(size[0]), int(size[1])]
                    except Exception:
                        raise ValueError('The desired resolution format should be x width, e.g. 1920x1080')
                    if size[0] < 1 or size[1] < 1:
                        raise ValueError('Expected Resolution Invalid')
                else:
                    size = None
                title = f'Command template · {len(frames)} frames'
            if frame_ids is not None:
                allow = {int(x) for x in frame_ids}
                frames = [f for f in frames if f['id'] in allow]
            if not frames:
                raise ValueError('No frame selected')
            per = size[0] * size[1] * 3.02 + 2048 if size else 8 * 1024 * 1024
            output_root = outputs.normalize(self.default_output_root if output_root is None else output_root)
            source_size = (model.stat().st_size if model else 0) + 2 * 1024 * 1024
            if driver == 'shot':
                source_size += sum(((eng / name).stat().st_size for name in ('shots.json', 'config.json', 'film.py')))
            outputs.space(self.root, output_root, source_size, len(frames) * per)
            job = uuid.uuid4().hex[:16]
            d = self.root / 'jobs' / job
            assets = d / 'assets'
            d.mkdir(parents=True)
            reserved = None
            try:
                assets.mkdir()
                reserved = outputs.reserve(self.root, dict(job=job, output_root=output_root))
                meta = {}
                before = ''
                if model:
                    before = sha(model)
                    if expected_sources is not None and expected_sources.get('model.blend') != before:
                        raise ValueError('Model changes after precheck. Try again.')
                    shutil.copyfile(model, assets / 'model.blend')
                    if sha(assets / 'model.blend') != before or sha(model) != before:
                        raise ValueError('Change in source model during copying, please try again after modeling has been saved')
                    meta['model.blend'] = {'sha': before, 'size': (assets / 'model.blend').stat().st_size}
                if driver == 'shot':
                    shutil.copyfile(eng / 'film.py', assets / 'film.py')
                    if sha(eng / 'film.py') != sha(assets / 'film.py'):
                        raise ValueError('Rendering script is changing. Please try again later.')
                    cfg.update(model='model.blend', output='.', baseline=before.upper(), auto=False, keep=True, repair=True)
                    for key in ('python', 'ffmpeg', 'sample', 'blender'):
                        cfg.pop(key, None)
                    atomic_json(assets / 'config.json', cfg)
                    atomic_json(assets / 'shots.json', rows)
                    for name in ('model.blend', 'film.py', 'config.json', 'shots.json'):
                        f = assets / name
                        meta[name] = {'sha': sha(f), 'size': f.stat().st_size}
                else:
                    spec = {'driver': driver, 'frames': [[f['id'], f['frame']] for f in frames]}
                    spec.update({'options': options} if driver == 'frames' else {'template': template})
                    atomic_json(assets / 'job.json', spec)
                    f = assets / 'job.json'
                    meta['job.json'] = {'sha': sha(f), 'size': f.stat().st_size}
                engine_ver = version(blender) if blender else ''
                engine_sha = sha(blender) if blender else ''
                new_state = dict(job=job, output_root=output_root, mode='paused', driver=driver, layout='shot' if driver == 'shot' else 'frame', profile=profile if driver == 'shot' else '', title=title, assets=meta, size=size, fps=fps_val, engine=engine_ver, engine_sha=engine_sha, total_frames_in_timeline=total, chunk=chunk, created=time.time(), options=options if driver == 'frames' else {}, template=template if driver == 'command' else '', frames=[dict(f, status='pending', owner='', lease='', until=0, digest='', tries=0, dur=0.0, started=0.0) for f in frames])
                new_state['project'] = (str(project).strip() or (model.stem if model else 'Command job'))[:96]
                if enqueue:
                    if expected_sources is not None and driver == 'shot' and (meta['film.py']['sha'] != expected_sources['film.py']):
                        raise ValueError('Script change after precheck. Try again.')
                    return self._stage_job(new_state, d, queue_position, expected_sources is not None)
                journal = Journal(d / 'journal.ndjson')
                verified = VerifyIndex(d / 'verified.ndjson')
                self._archive_current_snapshot()
                old_state, self.state = (self.state, new_state)
                try:
                    self._write_snapshot()
                except Exception:
                    self.state = old_state
                    raise
                self.journal, self.verified = (journal, verified)
                self.done_log = []
                self._node_durs = {}
                self.run_since = None
                self.active_seconds = 0.0
            except Exception:
                outputs.rollback(reserved)
                shutil.rmtree(d, ignore_errors=True)
                raise
            return self.status()

    def reap(self):
        if not self.state:
            return False
        now = time.time()
        changed = False
        for f in self.state['frames']:
            if f['status'] == 'leased' and f['until'] < now:
                f.update(status='pending', owner='', lease='', until=0)
                changed = True
        return changed

    def seen(self, node, name, detail, hardware=None):
        from .diagnostics import public_hardware
        hw = public_hardware(hardware) if hardware else self.workers.get(node, {}).get('hardware', {})
        self.viewers.pop(node, None)
        self.workers[node] = dict(name=str(name)[:80], detail=str(detail)[:180], seen=time.time(), hardware=hw)

    def _batch_size(self, node, available):
        limit = self.state['chunk']
        if not self.smart or limit == 1:
            return min(available, limit)
        now = time.time()
        active = [n for n, info in self.workers.items() if now - info['seen'] < 25 and n not in self.viewers]
        recent = {n: [v for v in self._node_durs.get(n, [])[-8:] if 0 < v < 86400] for n in active}
        if not recent.get(node):
            return min(2, available, limit)
        times = {n: resident.steady(values) for n, values in recent.items() if values}
        typical = sum(times.values()) / len(times)
        rates = {n: 1 / max(0.05, times.get(n, typical)) for n in active}
        share = rates[node] / sum(rates.values())
        leased = sum((f['status'] == 'leased' and f['owner'] in rates for f in self.state['frames']))
        fair = max(1, round((available + leased) * share))
        quota = max(1, round(limit * rates[node] / max(rates.values())))
        return min(available, limit, fair, quota)

    def claim(self, node, name, detail, hardware=None):
        with self.lock:
            self.seen(node, name, detail, hardware)
            self.reap()
            s = self.state
            if not s or s['mode'] != 'running':
                return {'mode': s['mode'] if s else 'none', 'job': s['job'] if s else ''}
            try:
                outputs.frames(self.root, s, check=True)
            except ValueError:
                self.mode('paused')
                raise
            if any((f['status'] == 'leased' and f['owner'] == node for f in s['frames'])):
                return {'mode': 'busy', 'job': s['job']}
            available = [f for f in s['frames'] if f['status'] == 'pending' and f['tries'] < 5]
            if not available:
                return {'mode': 'waiting', 'job': s['job']}
            lease = secrets.token_hex(16)
            now = time.time()
            batch = available[:self._batch_size(node, len(available))]
            changed = {}
            for f in batch:
                f.update(status='leased', owner=node, lease=lease, until=now + LEASE, tries=f['tries'] + 1, started=now)
                changed[str(f['id'])] = f['tries']
            self._journal({'e': 'tries', 'n': changed})
            keys = ('id', 'j', 'k', 'n') if s['layout'] == 'shot' else ('id', 'frame')
            return {'mode': 'work', 'epoch': outbox.epoch(self), 'job': s['job'], 'lease': lease, 'driver': s['driver'], 'layout': s['layout'], 'profile': s.get('profile', ''), 'assets': s['assets'], 'size': s['size'], 'engine': s['engine'], 'engine_sha': s['engine_sha'], 'frames': [[f[k] for k in keys] for f in batch]}

    def heartbeat(self, node, name, detail, job='', lease='', hardware=None, progress=None):
        with self.lock:
            self.seen(node, name, detail, hardware)
            self.reap()
            self.workers[node]['progress'] = {}
            if not self.state:
                return {'mode': 'none', 'valid': False}
            active = job == self.state['job'] and any((f['status'] == 'leased' and f['owner'] == node and (f['lease'] == lease) for f in self.state['frames']))
            if active:
                valid_fids = {f['id'] for f in self.state['frames'] if f['status']=='leased' and f['owner']==node and f['lease']==lease}
                self.workers[node]['progress'] = telemetry.checked(progress,valid_fids)
                until = time.time() + LEASE
                for f in self.state['frames']:
                    if f['status'] == 'leased' and f['owner'] == node and (f['lease'] == lease):
                        f['until'] = until
            return {'mode': self.state['mode'], 'valid': active}

    def release(self, node, job, lease, why):
        with self.lock:
            s = self.state
            if s and s['job'] == job:
                changed = {}
                for f in s['frames']:
                    if f['status'] == 'leased' and f['owner'] == node and (f['lease'] == lease):
                        if why == 'paused':
                            f['tries'] = max(0, f['tries'] - 1)
                        f.update(status='pending', owner='', lease='', until=0)
                        changed[str(f['id'])] = f['tries']
                if changed:
                    self._journal({'e': 'tries', 'n': changed})
            return {'ok': True}

    def upload(self, node, job, lease, fid, digest, data, dur=None):
        with self.lock:
            self.reap()
            s = self.state
            if not s or job != s['job']:
                raise ValueError('Job version mismatch')
            f = next((x for x in s['frames'] if x['id'] == fid), None)
            if not f:
                raise ValueError('Frame does not belong to this job')
            if f['status'] == 'done':
                if not lease or f['lease'] != lease or f['owner'] != node:
                    raise ValueError('Lease expired: frame completed by another batch')
                if digest != f['digest'] or hashlib.sha256(data).hexdigest() != digest:
                    raise ValueError('Upload content mismatch with completed frame')
                return {'ok': True, 'already': True, 'mode': s['mode']}
            if f['status'] != 'leased' or f['lease'] != lease or f['owner'] != node:
                raise ValueError('Lease expired: this frame has been reassigned')
            if hashlib.sha256(data).hexdigest() != digest:
                raise ValueError('Transfer Validation Failed')
            try:
                outputs.frames(self.root, s, check=True)
            except ValueError:
                self.mode('paused')
                raise
            p = self.images(fid)
            tmp = p.with_suffix('.partial.png')
            tmp.write_bytes(data)
            if not verify_image(tmp, digest, s.get('size')):
                tmp.unlink(missing_ok=True)
                raise ValueError('PNG invalid or resolution error')
            os.replace(tmp, p)
            side = p.with_suffix('.sha256')
            st = side.with_suffix('.tmp')
            st.write_text(digest, 'ascii')
            os.replace(st, side)
            now = time.time()
            try:
                dval = float(dur) if dur not in (None, '') else max(0.0, now - float(f.get('started') or now))
            except (TypeError, ValueError):
                dval = max(0.0, now - float(f.get('started') or now))
            dval = max(0.0, min(dval, 24 * 3600.0))
            f.update(status='done', digest=digest, until=0, dur=dval)
            if self.verified:
                self.verified.record(fid, p, digest)
            self._journal({'e': 'done', 'fid': fid, 'owner': node, 'digest': digest, 'dur': round(dval, 2)})
            self._preview_latest = (s["job"], fid)
            self.done_log.append((now, dval, node))
            if dval > 0:
                self._node_durs.setdefault(node, []).append(dval)
            if all((x['status'] == 'done' for x in s['frames'])):
                s['mode'] = 'complete'
                self._close_run()
            return {'ok': True, 'mode': s['mode']}

    def _close_run(self):
        if self.run_since:
            self.active_seconds += max(0.0, time.time() - self.run_since)
            self.run_since = None

    def mode(self, m):
        with self.lock:
            if m == 'paused':
                self.queue_running = False
            if not self.state:
                raise ValueError('No mission.')
            if self.state['mode'] == 'complete':
                return self.status()
            if m not in ('running', 'paused'):
                raise ValueError('Mode invalid')
            if m == 'running' and self.state['mode'] != 'running':
                outputs.frames(self.root, self.state, check=True)
                self.run_since = time.time()
            if m == 'paused' and self.state['mode'] == 'running':
                self._close_run()
            self.state['mode'] = m
            return self.status()

    def retry_failed(self, fid=None):
        with self.lock:
            if not self.state:
                return
            frames = self.state['frames']
            if fid is not None:
                fid = int(fid)
                f = next((x for x in frames if x['id'] == fid), None)
                if not f:
                    raise ValueError('Frame does not belong to this job')
                if f['status'] == 'done':
                    raise ValueError('The frame is complete, no retrying.')
                if f['status'] == 'leased':
                    raise ValueError('The frame is being rendered and cannot be reset.')
                f['tries'] = 0
                self._journal({'e': 'reset', 'fids': [fid]})
            else:
                changed = False
                for f in frames:
                    if f['status'] == 'pending' and f['tries'] >= 5:
                        f['tries'] = 0
                        changed = True
                if changed:
                    self._journal({'e': 'reset'})

    def archive(self):
        """Abandon the current job (its files stay under jobs/<id>/), allowing a new job to start."""
        with self.lock:
            if not self.state:
                raise ValueError('No Archiveable Tasks')
            if self.state['mode'] == 'running':
                raise ValueError('Please click Pause Distribution, and then archive after the status has been suspended')
            self.reap()
            if self.queue_running or any((f['status'] == 'leased' for f in self.state['frames'])):
                raise ValueError('Please suspend the queue and wait for the current batch to be returned and filed.')
            s = self.state
            d = self.jobdir()
            if not self.snapshotfile.is_file():
                raise FileNotFoundError('Activity snapshot does not exist and the current mandate remains')
            atomic_json(d / 'archived-job.json', {k: s.get(k) for k in ('job', 'driver', 'title', 'profile', 'size', 'created', 'total_frames_in_timeline')})
            os.replace(self.snapshotfile, d / 'archived-active.json')
            self.state = None
            self.journal = None
            self.verified = None
            self.done_log = []
            self._node_durs = {}
            self.run_since = None
            self.active_seconds = 0.0
            return True

    def requeue(self, fids=None):
        """Completed frame (designated or fully) back to distribution: old PNG/worker file filed at jobs/<id>/history/, then re-retrieved."""
        with self.lock:
            s = self.state
            if not s:
                raise ValueError('No mission.')
            frames = s['frames']
            if fids is None:
                targets = [f for f in frames if f['status'] == 'done']
            else:
                allow = {int(x) for x in fids}
                targets = [f for f in frames if f['id'] in allow]
                if not targets:
                    raise ValueError('No matching frame.')
                busy = [f['id'] for f in targets if f['status'] == 'leased']
                if busy:
                    raise ValueError('The following frames are being rendered and cannot be re-repeated:' + ', '.join(map(str, busy[:10])))
            if not targets:
                raise ValueError('No frame completed to render')
            outputs.frames(self.root, s, check=True)
            hist = outputs.base(self.root, s) / 'history'
            hist.mkdir(parents=True, exist_ok=True)
            ts = time.strftime('%Y%m%d-%H%M%S') + '-' + uuid.uuid4().hex[:6]
            outbox.rotate(self)
            for f in targets:
                if f['status'] == 'done':
                    p = self.images(f['id'])
                    if p.is_file():
                        os.replace(p, hist / f"{f['id']:06}-{ts}.png")
                        side = p.with_suffix('.sha256')
                        if side.is_file():
                            os.replace(side, hist / f"{f['id']:06}-{ts}.sha256")
                f.update(status='pending', owner='', lease='', until=0, digest='', tries=0)
            self._journal({'e': 'requeue', 'fids': [f['id'] for f in targets]})
            if s['mode'] == 'complete':
                self.queue_running = False
                s['mode'] = 'paused'
                self.run_since = None
            return len(targets)

    def _job_meta(self, job):
        if self.state and self.state['job'] == job:
            return self.state
        d = self.root / 'jobs' / str(job)
        for name in ('archived-active.json', 'active.json'):
            p = d / name
            if p.is_file():
                return read(p)
        raise ValueError('Can not get message: %s %s:' + str(job))

    def prepare_repeat(self, src_job, *, profile=None, span='', chunk=None, options=None, blender='', output_root=None):
        """Creates a new task based on a frozen snapshot of an existing task (currently completed/archived): e.g. draft-> final secondary rendering."""
        with self.lock:
            meta = self._job_meta(src_job)
            if output_root is None:
                output_root = meta.get('output_root', self.default_output_root)
            assets = self.root / 'jobs' / str(src_job) / 'assets'
            if not assets.is_dir():
                raise ValueError('Source job snapshot directory not found.')
            driver = meta.get('driver', 'shot')
            old_ids = [int(r['id']) for r in meta.get('frames', [])]
            old_chunk = int(meta.get('chunk', 6))
            engine_sha = meta.get('engine_sha', '')
            if engine_sha:
                if not blender or not Path(blender).is_file():
                    raise ValueError('Please select blender.exe.')
                if sha(blender) != engine_sha:
                    raise ValueError('The selected blender.exe does not match the core of the source mission; please use the same kernel to ensure that the image is consistent')
            span = span.strip()
            if driver == 'shot':
                target = profile or meta.get('profile') or 'final'
                selected = None
                if not span:
                    selected, _ = shot_repeat_ids(meta, read(assets / 'shots.json'), read(assets / 'config.json'), target)
                return self.prepare(output_root=output_root, driver='shot', model=str(assets / 'model.blend'), engine_dir=str(assets), blender=blender, profile=target, span=span, chunk=chunk or old_chunk, frame_ids=selected)
            if driver == 'frames':
                opts = dict(meta.get('options') or {})
                opts.update(options or {})
                return self.prepare(output_root=output_root, driver='frames', model=str(assets / 'model.blend'), blender=blender, span=span, chunk=chunk or old_chunk, options=opts, frame_ids=None if span else old_ids)
            model_path = str(assets / 'model.blend') if (assets / 'model.blend').is_file() else ''
            return self.prepare(output_root=output_root, driver='command', model=model_path, blender=blender, template=str(meta.get('template') or ''), fps=meta.get('fps'), size=meta.get('size'), span=span or ids_to_spec(old_ids), chunk=chunk or old_chunk)

    def shot_progress(self):
        """The lens drive task-by-scope progress (for interfaces to show the lens table and the path of the mirror)."""
        with self.lock:
            s = self.state
            if not s or s.get('driver') != 'shot':
                return []
            try:
                rows = read(self.jobdir() / 'assets' / 'shots.json')
            except Exception:
                return []
            frames = s['frames']
            out = []
            for j, row in enumerate(rows, 1):
                fs = [f for f in frames if f.get('j') == j]
                out.append(dict(j=j, name=str(row.get('name', f'Shot{j}')), seconds=row.get('seconds', 0), frames=len(fs), done=sum((1 for f in fs if f['status'] == 'done')), leased=sum((1 for f in fs if f['status'] == 'leased')), failed=sum((1 for f in fs if f['status'] == 'pending' and f['tries'] >= 5))))
            return out

    def save_test(self, node, result):
        from .diagnostics import checked_result
        if not re.fullmatch('[a-zA-Z0-9_.-]{1,80}', node):
            raise ValueError('Node ID invalid')
        result = checked_result(result)
        with self.lock:
            recent = dict([(k, v) for k, v in self.link_tests.items() if k != node][-31:])
            recent[node] = dict(result, time=time.strftime('%Y-%m-%d %H:%M:%S'))
            atomic_json(self.link_path, recent)
            self.link_tests = recent

    def status(self, *, viewer=None):
        with self.lock:
            self.reap()
            s = self.state
            frames = s['frames'] if s else []
            now = time.time()
            done = sum((1 for f in frames if f['status'] == 'done'))
            leased = sum((1 for f in frames if f['status'] == 'leased'))
            failed = sum((1 for f in frames if f['status'] == 'pending' and f['tries'] >= 5))
            pending = len(frames) - done - leased - failed
            allnodes = set(self.workers) | {f['owner'] for f in frames if f['owner']}
            nodes = []
            for node in sorted(allnodes):
                w = self.workers.get(node, {'name': node, 'seen': 0, 'detail': ''})
                cur = [f['id'] for f in frames if f['owner'] == node and f['status'] == 'leased']
                durs = [d for d in self._node_durs.get(node, []) if 0 < d < 6 * 3600]
                nodes.append(dict(node=node, name=w['name'], online=now - w['seen'] < 25, detail=w['detail'], assigned_count=len(cur), batch_eta=round(len(cur) * resident.steady(durs), 1) if cur and durs and (now - w['seen'] < 25) else None, hardware=w.get('hardware', {}), done=sum((1 for f in frames if f['owner'] == node and f['status'] == 'done')), assigned=f'{min(cur)}–{max(cur)}（{len(cur)}）' if cur else '—', avg_sec=round(sum(durs) / len(durs), 1) if durs else None))
            for public in nodes:
                node = public['node']
                w = self.workers.get(node,{})
                public['progress'] = telemetry.visible(w,{f['id'] for f in frames if f['status']=='leased' and f['owner']==node},now)
            mode = s['mode'] if s else 'none'
            running = mode == 'running'
            active = self.active_seconds + (now - self.run_since if running and self.run_since else 0.0)
            rate = 0.0
            if running:
                base = max(now - 300.0, self.run_since or now)
                recent = [x for x in self.done_log if x[0] >= base]
                win = now - base
                if len(recent) >= 2 and win >= 8:
                    rate = len(recent) / win
                elif active > 1 and done > 0:
                    rate = len(recent) / max(1, win)
            if running and leased and (rate > 0):
                live = [self._node_durs.get(n, []) for n, w in self.workers.items() if now - w['seen'] < 25 and n not in self.viewers and any((f['owner'] == n and f['status'] == 'leased' for f in frames))]
                if live and all((len(d) >= 5 and resident.steady(d) > 0 for d in live)):
                    target = sum((1 / resident.steady(d) for d in live))
                    rate = 0.7 * target + 0.3 * rate
            eta = None
            if running and rate > 1e-09 and (len(frames) - done > 0):
                eta = (len(frames) - done) / rate
            failed_list = [dict(id=f['id'], j=f.get('j', 0), k=f.get('k', 0), frame=f.get('frame', 0), tries=f['tries']) for f in frames if f['status'] == 'pending' and f['tries'] >= 5][:300]
            if viewer:
                self.viewers.pop(viewer, None)
                self.viewers[viewer] = now
            self.viewers = {k: v for k, v in list(self.viewers.items())[-32:] if now - v < 10}
            tests = [dict(t, node=k) for k, t in reversed(self.link_tests.items())]
            return dict(viewers=list(self.viewers), link_tests=tests, link_test=tests[0] if tests else None, smart=self.smart, host_hardware=self.hardware, queued=len(self.order), queue_running=self.queue_running, job=s['job'] if s else '', mode=mode, driver=s['driver'] if s else '', title=s.get('title', '') if s else '', profile=s.get('profile', '') if s else '', total=len(frames), done=done, pending=pending, leased=leased, failed=failed, workers=nodes, failed_frames=failed_list, results=str(outputs.frames(self.root, s)) if s else '', runtime=(self.root / 'runtime.json').is_file(), fps=s.get('fps', 0) if s else 0, size=s.get('size') if s else None, rate=round(rate, 4), eta=round(eta, 1) if eta else None, active_seconds=round(active, 1))

    def runtime_pack(self, exe):
        return portable.pack(self, exe)

    def runtime_info(self):
        try:
            return read(self.root / 'runtime.json')
        except OSError:
            return None

def handler_for(c):

    class Handler(BaseHTTPRequestHandler):

        def log_message(self, *a):
            pass

        def js(self, x, status=200):
            b = json.dumps(x, ensure_ascii=False).encode()
            self.send_response(status)
            self.send_header('Content-Type', 'application/json; charset=utf-8')
            self.send_header('Content-Length', str(len(b)))
            self.end_headers()
            self.wfile.write(b)

        def auth(self):
            key = self.headers.get('X-DR-Key', '')
            if c.pairing.trusted(key):
                return True
            if not c.token or not hmac.compare_digest(normalize_key(key).encode(), normalize_key(c.token).encode()):
                self.js({'error': 'Pair Error'}, 403)
                return False
            return True

        def stream(self, p):
            return delivery.stream(self, p)

        def do_GET(self):
            if self.path == '/' or self.path.startswith('/w/'):
                from .bootstrap import serve
                return serve(self,c)
            if self.path == '/api/hello':
                return self.js(c.pairing.hello())
            if not self.auth():
                return
            try:
                if self.path in ('/api/check/file', '/api/check/drop'):
                    from .diagnostics import serve_test
                    return serve_test(self)
                if self.path == '/api/status':
                    return self.js(c.status())
                if self.path == '/api/runtime':
                    return self.js(c.runtime_info() or {})
                match = re.fullmatch('/api/component/([0-9a-f]{64})',self.path)
                if match and any(x['sha']==match[1] for x in (c.runtime_info() or {}).get('components',[])):
                    return self.stream(c.root/'components'/(match[1]+'.zip'))
                m = re.fullmatch('/api/asset/([a-f0-9]{16})/(model\\.blend|film\\.py|config\\.json|shots\\.json|job\\.json)', self.path)
                if m and c.state and (m[1] == c.state['job']):
                    return self.stream(c.jobdir() / 'assets' / m[2])
                self.js({'error': 'Unknown path'}, 404)
            except (BrokenPipeError, ConnectionResetError):
                pass
            except Exception as e:
                self.js({'error': str(e)}, 400)

        def do_POST(self):
            if self.path == '/join':
                from .bootstrap import serve
                return serve(self,c)
            if self.path == '/api/pair':
                try:
                    n = int(self.headers.get('Content-Length', '0'))
                    if not 1 <= n <= 1024:
                        raise ValueError('Message length error in pair')
                    self.connection.settimeout(5)
                    data = json.loads(self.rfile.read(n))
                    return self.js(c.pairing.request(data, self.client_address[0]))
                except Exception as e:
                    return self.js({'error': str(e)}, 400)
            if not self.auth():
                return
            try:
                n = int(self.headers.get('Content-Length', '0'))
                if not 0 <= n <= 32768:
                    raise ValueError("It's too much.")
                d = json.loads(self.rfile.read(n) or b'{}')
                if self.path == '/api/retry':
                    fid = d.get('fid')
                    c.retry_failed(int(fid) if fid not in (None, '') else None)
                    return self.js(c.status())
                node, name, detail = (d.get('node', ''), d.get('name', ''), d.get('detail', ''))
                if not re.fullmatch('[a-zA-Z0-9_.-]{1,80}', node):
                    raise ValueError('Node ID invalid')
                if self.path == '/api/view':
                    return self.js(c.status(viewer=node))
                if self.path == '/api/check/result':
                    c.save_test(node, d.get('result'))
                    return self.js({'saved': True})
                if self.path == '/api/resume':
                    return self.js(outbox.reserve(c,node,d))
                if self.path == '/api/claim':
                    return self.js(c.claim(node, name, detail, d.get('hardware')))
                if self.path == '/api/heartbeat':
                    return self.js(c.heartbeat(node, name, detail, d.get('job', ''), d.get('lease', ''), d.get('hardware'), d.get('progress')))
                if self.path == '/api/release':
                    return self.js(c.release(node, d.get('job', ''), d.get('lease', ''), d.get('why', 'error')))
                self.js({'error': 'Unknown path'}, 404)
            except Exception as e:
                self.js({'error': str(e)}, 400)

        def do_PUT(self):
            if not self.auth():
                return
            try:
                if self.path == '/api/check/file':
                    from .diagnostics import receive_test
                    return receive_test(self)
                m = re.fullmatch('/api/frame/(-?[0-9]+)', self.path)
                if not m:
                    return self.js({'error': 'Unknown path'}, 404)
                n = int(self.headers.get('Content-Length', '0'))
                if not 0 < n <= MAX_IMAGE:
                    raise ValueError('Image size invalid')
                data = self.rfile.read(n)
                if len(data) != n:
                    raise ValueError('Transfer aborted.')
                self.js(c.upload(self.headers.get('X-DR-Node', ''), self.headers.get('X-DR-Job', ''), self.headers.get('X-DR-Lease', ''), int(m[1]), self.headers.get('X-DR-SHA256', ''), data, self.headers.get('X-DR-Dur', '')))
            except Exception as e:
                self.js({'error': str(e)}, 409)
    return Handler

def start_server(coordinator, bind, port):
    server = ThreadingHTTPServer((bind, int(port)), handler_for(coordinator))
    threading.Thread(target=server.serve_forever, daemon=True).start()
    return server

class _NoRedirect(urllib.request.HTTPRedirectHandler):

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None

class Client:

    def __init__(self, url, key):
        self.url = url.rstrip('/')
        self.key = key
        if not re.fullmatch('http://[a-zA-Z0-9.\\-]+:[0-9]{1,5}', self.url):
            raise ValueError('Address format: http://192.168.50.1:8765')
        if not 1 <= int(self.url.rsplit(':', 1)[1]) <= 65535:
            raise ValueError('Port must be between 1-65535')
        self.net = urllib.request.build_opener(urllib.request.ProxyHandler({}), _NoRedirect())

    def json(self, path, data=None, timeout=10):
        req = urllib.request.Request(self.url + path, headers={'X-DR-Key': self.key})
        if data is not None:
            req.data = json.dumps(data).encode()
            req.add_header('Content-Type', 'application/json')
        try:
            with self.net.open(req, timeout=timeout) as r:
                return json.load(r)
        except urllib.error.HTTPError as e:
            try:
                msg = json.load(e).get('error', str(e))
            except Exception:
                msg = str(e)
            raise RuntimeError(msg) from e

    def download(self, path, p, meta):
        return delivery.download(self, path, p, meta)

    def put(self, fid, node, job, lease, p, dur=0):
        size = p.stat().st_size
        if not 0 < size <= MAX_IMAGE:
            raise ValueError(delivery.tr('PNG exceeds the transfer limit','PNG 超过传输上限'))
        digest = sha(p)
        started = time.monotonic()
        self.transfer = f'↑ #{fid}  0%'
        self.transfer_at = time.monotonic()
        def chunks():
            n = 0
            with p.open('rb') as stream:
                while block := stream.read(512*1024):
                    n += len(block)
                    yield block
                    self.transfer = f'↑ #{fid}  {n*100/size:.0f}%  {n/2**20/max(.001,time.monotonic()-started):.1f} MiB/s'
                    self.transfer_at = time.monotonic()
        req = urllib.request.Request(self.url + f'/api/frame/{fid}',method='PUT',data=chunks(),headers={
            'Content-Length':str(size),'X-DR-Key':self.key,'X-DR-Node':node,'X-DR-Job':job,
            'X-DR-Lease':lease,'X-DR-SHA256':digest,'X-DR-Dur':str(round(float(dur or 0),2))})
        with self.net.open(req,timeout=120) as r:
            self.transfer = f'↑ #{fid}  100%  {size/2**20/max(.001,time.monotonic()-started):.1f} MiB/s'
            self.transfer_at = time.monotonic()
            return json.load(r)

class Worker:

    def __init__(self, client, cache, blender, node=None, report=print):
        self.client = client
        self.workspace = Workspace(cache, report)
        self.cache = self.workspace.root
        self._batch_loop = False
        self.pipeline = False
        self.frames_only = False
        self.current_frame = None
        self.render_progress = telemetry.FrameProgress()
        self.resident_enabled = True
        self.session = None
        self._legacy_jobs = set()
        self._idle_since = 0.0
        self._discard = False
        self.blender = Path(blender) if blender else None
        self._installed_blender = self.blender
        self.name = socket.gethostname()
        self.node = node or re.sub('[^a-zA-Z0-9_.-]', '_', self.name)[:60] + '-' + uuid.uuid4().hex[:8]
        self.report = report
        self.stop = threading.Event()
        self.task = None
        self.stopfile = None
        self.hardware = {}
        self.reconnect = None
        self._finished = threading.Event()
        self._lease_lost = threading.Event()
        self._renewed = time.monotonic()
        self._task_lock = threading.Lock()
        self.detail = 'Ready'
        self.proc = None
        self._checked_engine = None
        self._t_batch = time.time()

    def info(self, detail=None):
        if detail is not None:
            self.detail = detail
        return dict(node=self.node, name=self.name, detail=self.detail, hardware=self.hardware)

    def _heartbeat(self):
        task = self.task
        info = task or {}
        r = self.client.json('/api/heartbeat', {**self.info(), 'job': info.get('job', ''), 'lease': info.get('lease', ''), 'progress': self.render_progress.read(self.client)}, timeout=8)
        with self._task_lock:
            if not task or self.task is not task:
                return
            if r.get('valid'):
                self._renewed = time.monotonic()
            else:
                self._lease_lost.set()
            if self._lease_lost.is_set() or r.get('mode') == 'paused':
                self.stopfile.touch()

    def hardware_loop(self):
        from .diagnostics import hardware
        while not self._finished.wait(10):
            if self.task:
                try:self.hardware=hardware(self.hardware.get("driver",""))
                except Exception:pass

    def heartbeat_loop(self):
        while not self._finished.wait(2):
            try:
                self._heartbeat()
            except Exception:
                with self._task_lock:
                    if self.task and time.monotonic() - self._renewed >= LEASE:
                        self._lease_lost.set()
                        self.stopfile.touch()

    def fetch_asset(self, job, name, base, meta):
        target = base / name
        if target.is_symlink() or target.resolve().parent != base:
            raise ValueError('Temporary file location anomaly')
        stamp = base / (name + '.ok')
        if target.is_file() and sha(target)==meta['sha'] and target.stat().st_size == meta['size'] and stamp.is_file() and (stamp.read_text('ascii').strip() == meta['sha']):
            return
        self.client.download(f'/api/asset/{job}/{name}', target, meta)
        stamp.write_text(meta['sha'], 'ascii')

    def ensure_engine(self, task):
        if not task.get('engine_sha'):
            return None
        exe = self.blender
        if not exe or not exe.is_file():
            meta = self.client.json('/api/runtime')
            if not meta or meta.get('engine_sha') != task['engine_sha']:
                raise RuntimeError('No match for this machine, Blender; please click " Pack up and carry the kernel" first, or select the existing blender.exe on this machine')
            if not re.fullmatch('[a-fA-F0-9]{64}', str(meta['engine_sha'])):
                raise ValueError('kernel marking invalid.')
            if meta.get('components'):
                exe = portable.receive(self, meta)
            else:
                # Legacy host with one verified archive.
                archive = self.cache/'legacy.zip'
                self.client.download('/api/runtime/file',archive,meta)
                base = self.cache/'runtime'/meta['engine_sha'][:16]
                delivery.unpack(archive,base)
                archive.unlink()
                exe = base/'blender.exe'
            self.blender = exe
        if self._checked_engine != task['engine_sha']:
            self.detail = 'Verify Render kernel Version'
            if sha(exe) != task['engine_sha'] or version(exe) != task['engine']:
                raise RuntimeError("Two machines. Blender kernel versions are not consistent. Use the host's own portable version.")
            self._checked_engine = task['engine_sha']
        return exe

    def _put_frame(self, fid, job, lease, p, dur, done):
        p = outbox.persist(self, fid, job, lease, p)
        deadline = time.monotonic() + LEASE
        while time.monotonic() < deadline:
            if self._lease_lost.is_set():
                return False
            try:
                result = self.client.put(fid, self.node, job, lease, p, dur=dur)
                if not isinstance(result, dict) or result.get('ok') is not True:
                    self.report(f'frames {fid} Not confirmed by host, stop this shipment and return the schedule')
                    return False
                if result.get('mode') in ('complete', 'paused'):
                    self._discard = True
                if result.get('mode') == 'paused' and self.stopfile:
                    self.stopfile.touch()
                done.add(fid)
                try:
                    if self.workspace.path and (p.resolve().is_relative_to(self.workspace.path) or p.parent == self.workspace.root/'Outbox'):
                        p.unlink(missing_ok=True)
                        if p.parent==self.workspace.root/'Outbox':
                            try:
                                p.parent.rmdir()
                            except OSError:
                                pass
                        self.report(f'frames {fid} verified by host; removed local temporary image')
                    else:
                        self.report(f'frames {fid} Replyed')
                except OSError:
                    self.report(f'frames {fid} Host saved, retry cleaning at the end of this batch')
                return True
            except Exception as e:
                if isinstance(e, urllib.error.HTTPError) and e.code == 409:
                    try:
                        message = json.load(e).get('error', str(e))
                    except Exception:
                        message = str(e)
                    self.report(f'Host rejected frame {fid}：{message}')
                    try:
                        self._heartbeat()
                    except Exception:
                        pass
                    return False
                if isinstance(e, (FileNotFoundError, PermissionError, urllib.error.HTTPError)):
                    self.report(f'frames {fid} Synchronising "%s":{e}')
                    return False
                self.report(f'Back to {fid} Waiting for retrying:{e}')
                if self.stop.is_set():
                    return False
                self._lease_lost.wait(3)
        return False

    def _run_blender(self, task, base, out, exe, layout, driver, script_name):
        job, lease = (task['job'], task['lease'])
        key = resident.scene_key(task) if self._batch_loop and self.resident_enabled else None
        use_session = bool(key and job not in self._legacy_jobs)
        if self.session and (not use_session or self.session.key != key or self.session.proc.poll() is not None):
            self._end_session()
        jobfile = out / 'queue.json'
        if driver == 'shot':
            atomic_json(jobfile, dict(mode='render', sha=task['assets']['model.blend']['sha'], root=str(out.resolve()), profile=task['profile'], todo=[row[1:] for row in task['frames']]))
            ids = {(row[1], row[2]): row[0] for row in task['frames']}
        else:
            spec = read(base / 'job.json') if (base / 'job.json').exists() else {}
            atomic_json(jobfile, dict(mode='render', root=str(out.resolve()), wait_for_upload=not use_session, options=spec.get('options') or {}, todo=[[row[0], row[1]] for row in task['frames']]))
            ids = {row[0]: row[0] for row in task['frames']}
        preflight = "import bpy,os; missing=[i.name for i in bpy.data.images if i.source=='FILE' and i.users and not i.packed_file and not os.path.isfile(bpy.path.abspath(i.filepath,library=i.library))]; assert not missing, 'Missing external textures: '+str(missing); missinglibs=[i.filepath for i in bpy.data.libraries if not os.path.isfile(bpy.path.abspath(i.filepath))]; assert not missinglibs, 'Missing libraries: '+str(missinglibs)"
        cmd = [str(exe), '-b', '--factory-startup', '--disable-autoexec', str(base / 'model.blend'), '--python-exit-code', '1', '--python-expr', preflight, '-P', str(base / script_name), '--', str(jobfile)]
        label = f"{task['frames'][0][0]}–{task['frames'][-1][0]}"
        self.detail = 'Render ' + label
        self.report(f"Batch {len(task['frames'])} frames: {label}")
        if use_session:
            try:
                if not self.session:
                    if sha(base / script_name) != (task['assets']['film.py']['sha'] if driver == 'shot' else hashlib.sha256(GENERIC_DRIVER.encode()).hexdigest()):
                        if driver == 'shot' or (base / script_name).read_text('utf8') != GENERIC_DRIVER:
                            raise ValueError('Shot driver verification failed')
                    cmd[-3:] = [str(Path(__file__).with_name('bridge.py').resolve()), '--', driver]
                    self.session = resident.Session(key, cmd, base, self.report)
                    self.proc = self.session.proc
                self._idle_since = 0.0
                expected = {'%02d/%05d.png' % (r[1], r[2]) if driver == 'shot' else '%06d.png' % r[0]: r[0] for r in task['frames']}
                result = self.session.run(self, task, out, expected)
                if result == 'done' and (not self._discard):
                    memory = resident.memory()
                    if memory:
                        s = self.session
                        s.memory = (s.memory + [memory])[-3:]
                        if resident.pressure(s.memory):
                            self.report('The display continues to rise, and has been sent back to reload the scene.')
                            self._end_session()
                return result
            except Exception as exc:
                self.report('Resident Blender failed. Confirmed frames preserved; remaining frames returned: ' + str(exc))
                if self.session is None or not self.session.frames:
                    self._legacy_jobs.add(job)
                    self.report('This task returns normal batch-by-line mode at this time')
                self._end_session()
                return 'paused' if self.stopfile.exists() else 'error'
        done = set()
        rc = -1
        upload_failed = False
        self._t_batch = time.time()
        with subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, encoding='utf-8', errors='replace', creationflags=NO_WINDOW, cwd=base, env=worker_env(out)) as proc:
            self.proc = proc
            t_last = time.time()
            for line in proc.stdout:
                self.render_progress.observe(telemetry.parse_line(line))
                if line.startswith('DR CURRENT '):
                    self.current_frame = int(line.split()[-1])
                    self.render_progress.begin(self.current_frame)
                    continue
                if line.startswith('IMAGE '):
                    self.render_progress.observe(('transfer',None,None))
                    p = Path(line[6:].strip())
                    now = time.time()
                    dur = now - t_last
                    t_last = now
                    try:
                        if not p.resolve().is_relative_to(out.resolve()) or p.suffix != '.png':
                            raise ValueError('Invalid output file')
                        fid = ids[int(p.parent.name), int(p.stem)] if layout == 'shot' else ids[int(p.stem)]
                    except (ValueError, KeyError):
                        self.report('Ignore invalid output:' + str(p))
                        continue
                    if not self._put_frame(fid, job, lease, p, dur, done):
                        self.stopfile.touch()
                        upload_failed = True
                    elif driver == 'frames':
                        (out / f'{fid:06d}.ack').touch()
                elif line.startswith(('DR FRAME ',)):
                    m = re.search('DR FRAME \\d+ .*? (\\d+) / (\\d+)\\s+queue (\\d+) / (\\d+) ETA\\(min\\) ([0-9.]+)', line)
                    if m:
                        k, n, q, qt, eta = m.groups()
                        self.detail = f'Rendering {q}/{qt} Frame .. In the mirror. {k}/{n} • ETA {eta} min'
                elif line.startswith(('DR PROGRESS ',)):
                    m = re.search('DR PROGRESS (\\d+) / (\\d+)', line)
                    if m:
                        q, qt = (int(m.group(1)), int(m.group(2)))
                        avg = (time.time() - self._t_batch) / max(1, q)
                        self.detail = f'Rendering {q}/{qt} The frame... the balance of this instalment. {max(0, qt - q) * avg / 60:.1f} min'
                elif re.match('^(DR |Error\\b|Traceback|  File |RuntimeError:|AssertionError:|TypeError:|ValueError:|KeyError:|AttributeError:|ModuleNotFoundError:|FileNotFoundError:|OSError:|Exception\\b)', line):
                    self.report(line.rstrip())
                if self.stop.is_set():
                    self.stopfile.touch()
            rc = proc.wait()
            self.proc = None
        if upload_failed:
            self.report('Unrecognized frame return host redistribution')
            return 'error'
        why = 'done' if rc == 0 and len(done) == len(task['frames']) else 'paused' if self.stopfile.exists() else 'error'
        if why == 'error':
            self.report(f"Incomplete batch ({len(done)}/{len(task['frames'])}, exit code {rc}); unfinished frames returned to the queue.")
        return why

    def _run_command(self, task, base, out, exe):
        job, lease = (task['job'], task['lease'])
        spec = read(base / 'job.json')
        template = spec.get('template', '')
        rows = task['frames']
        total = len(rows)
        done = set()
        rc = 0
        t_last = time.time()
        self._t_batch = t_last
        for i, (fid, frame) in enumerate(rows, 1):
            if self.stop.is_set() or self.stopfile.exists():
                return 'paused'
            self.current_frame = fid
            self.render_progress.begin(fid)
            frame_dir = Path(tempfile.mkdtemp(prefix=f'{int(fid):06d}-', dir=out)).resolve()
            target = frame_dir / f'{int(fid):06d}.png'
            cmd = template.replace('{blender}', str(exe) if exe else '').replace('{blend}', str(base / 'model.blend') if (base / 'model.blend').exists() else '').replace('{frame}', str(frame)).replace('{fid}', str(fid)).replace('{outdir}', str(frame_dir)).replace('{out}', str(target)).replace('{stem}', f'{int(fid):06d}')
            self.detail = f'Command rendering {i}/{total} Frame (Framework) {frame}）'
            self.report(f'Enforcement {i}/{total} frames: {cmd}')
            r = subprocess.run(cmd, shell=True, cwd=str(frame_dir), creationflags=NO_WINDOW, env=worker_env(out))
            if r.returncode != 0:
                self.report(f'frames {fid} Command exit code {r.returncode}')
                rc = r.returncode
                continue
            if not target.is_file():
                cand = [p for p in frame_dir.glob('*.png') if p.is_file() and (not p.name.lower().endswith('.partial.png'))]
                if len(cand) != 1:
                    self.report(f'frames {fid} Found it. {len(cand)} Candidate PNG, cannot only confirm output. Write {{out}}')
                    rc = 1
                    continue
                os.replace(cand[0], target)
            dur = time.time() - t_last
            t_last = time.time()
            if not self._put_frame(fid, job, lease, target, dur, done):
                return 'error'
            if i < total and (self.stop.is_set() or self.stopfile.exists()):
                return 'paused'
        return 'done' if rc == 0 and len(done) == total else 'error'

    def _end_session(self):
        session, self.session = (self.session, None)
        if session:
            session.close()
            self.proc = None
            self.detail = 'Waiting for work'

    def _clear_workspace(self):
        self._end_session()
        self.workspace.close()
        self.cache = self.workspace.root
        self.blender = self._installed_blender
        self._checked_engine = None

    def run_task(self, task):
        job, lease = (task['job'], task['lease'])
        if not re.fullmatch('[0-9a-f]{16}', job) or not re.fullmatch('[0-9a-f]{32}', lease):
            raise ValueError('Task or batch numbering format abnormal')
        if self.workspace.job != job:
            self._clear_workspace()
        self._discard = False
        keep = False
        try:
            self.cache = self.workspace.begin(job)
            complete = self._run_batch(task)
            keep = complete and self._batch_loop and (not self.stop.is_set()) and (not self._discard)
        finally:
            if not keep:
                self._clear_workspace()

    def _run_batch(self, task):
        why = 'error'
        job, lease = (task['job'], task['lease'])
        driver = task.get('driver', 'shot')
        layout = task.get('layout', 'shot')
        base = self.cache / 'project'
        if base.resolve() != base:
            raise ValueError('Temporary directory location anomaly')
        base.mkdir(exist_ok=True)
        out = base / 'chunks' / lease
        if out.resolve() != out:
            raise ValueError('Batch directory location abnormal')
        out.mkdir(parents=True, exist_ok=False)
        with self._task_lock:
            self.stopfile = base / 'STOP'
            self.stopfile.unlink(missing_ok=True)
            self._lease_lost.clear()
            self._renewed = time.monotonic()
            self.task = task
        try:
            self.detail = 'Synchronize Snapshot'
            if not set(task['assets']).issubset(ALLOWED_ASSETS):
                raise ValueError('Abnormal File Name')
            if self.frames_only and driver != 'frames':
                why = 'paused'
                self.stop.set()
                raise ValueError(delivery.tr('Custom jobs require the full app', '自定义任务需使用完整客户端'))
            self.current_frame = task['frames'][0][0]
            self.render_progress.begin(self.current_frame,'setup')
            needed = sum((m['size'] for name, m in task['assets'].items() if not (base / name).is_file()))
            size = task.get('size')
            per_frame = size[0] * size[1] * 3.02 + 2048 if size else 8388608
            if shutil.disk_usage(base).free < needed + per_frame * len(task['frames']):
                why = 'paused'
                self.stop.set()
                raise RuntimeError('Insufficient worker cache space, please change directory or release space before participating')
            for name, meta in task['assets'].items():
                if self.stop.is_set() or self.stopfile.exists():
                    why = 'paused'
                    return
                try:
                    self.fetch_asset(job, name, base, meta)
                except delivery.INTERRUPTED:
                    why = 'paused'
                    raise
            try:
                exe = self.ensure_engine(task)
            except delivery.INTERRUPTED:
                # Keep partial components in the shared cache. Rejoin via the normal claim loop.
                why = 'paused'
                raise
            except Exception:
                why = 'paused'
                self.stop.set()
                raise
            if self.stop.is_set() or self.stopfile.exists():
                why = 'paused'
                return
            if driver == 'shot':
                why = self._run_blender(task, base, out, exe, layout, driver, 'film.py')
            elif driver == 'frames':
                (base / 'generic_driver.py').write_text(GENERIC_DRIVER, 'utf-8')
                why = self._run_blender(task, base, out, exe, layout, driver, 'generic_driver.py')
            elif driver == 'command':
                why = self._run_command(task, base, out, exe)
            else:
                raise ValueError('Unsupported task type:' + str(driver))
            if why == 'done' and out.resolve() == out and out.is_relative_to(self.cache):
                try:
                    shutil.rmtree(out)
                except OSError:
                    self._discard = True
            return why == 'done'
        finally:
            try:
                self.client.json('/api/release', {**self.info(), 'job': job, 'lease': lease, 'why': why})
            except Exception:
                pass
            with self._task_lock:
                self.current_frame = None
                self.render_progress.clear()
                self.task = None
                self.stopfile = None
                self.detail = 'Blender ready' if self.session else 'Waiting for work'

    def loop(self):
        self.workspace.sweep()
        self._batch_loop = True
        threading.Thread(target=self.heartbeat_loop, daemon=True).start()
        threading.Thread(target=self.hardware_loop, daemon=True).start()
        try:
            self._claim_loop()
        finally:
            self._finished.set()
            self._batch_loop = False
            self._clear_workspace()

    def _claim_loop(self):
        last_err = ''
        last_at = 0.0
        while not self.stop.is_set():
            try:
                outbox.replay(self)
                if self.stop.is_set():
                    break
                t = self.client.json('/api/claim', self.info(), timeout=10)
                last_err = ''
                if t['mode'] == 'work':
                    self.run_task(t)
                    continue
                if t['mode'] not in ('waiting', 'busy') or (self.session and self.session.key[0] != t.get('job')):
                    self._clear_workspace()
                elif self.session:
                    self._idle_since = self._idle_since or time.monotonic()
                    if time.monotonic() - self._idle_since >= 90 or not self.resident_enabled:
                        self._end_session()
                self.stop.wait(2)
            except Exception as e:
                self._clear_workspace()
                if self.reconnect and (not self.stop.is_set()) and (isinstance(e, (urllib.error.URLError, ConnectionError, TimeoutError)) or 'Pair Error' in str(e)):
                    try:
                        self.client = self.reconnect()
                        self.stop.wait(1)
                        last_err = ''
                        continue
                    except Exception as error:
                        e = error
                msg = 'Waiting / error: ' + str(e)
                now = time.time()
                if msg != last_err or now - last_at > 30:
                    self.report(msg)
                    last_err = msg
                    last_at = now
                self.stop.wait(6)
        self.report('Worker stopped')

    def halt(self):
        with self._task_lock:
            self.stop.set()
            if self.stopfile:
                self.stopfile.touch()
