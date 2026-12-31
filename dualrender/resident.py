"""One Blender child per worker, tied to the active scene and its driver state."""
import collections
import json
import os
import queue
import statistics
import subprocess
import threading
import time
from . import telemetry
from pathlib import Path
from . import children
from .storage import worker_env
NO_WINDOW = getattr(subprocess, 'CREATE_NO_WINDOW', 0)

def scene_key(task):
    # Built-in frame driver is verified; third-party scripts use separate batches.
    if task.get("driver") != "frames":
        return None
    return (task["job"], "frames", task.get("profile"), task.get("engine_sha"),
            tuple(sorted((name, meta["sha"]) for name, meta in task["assets"].items())))


def steady(samples):
    """Typical seconds per frame without one-off cold starts."""
    return statistics.median(samples[-13:]) if samples else None

def memory():
    if os.name != 'nt':
        return None
    exe = Path(os.environ.get('SystemRoot', 'C:\\Windows')) / 'System32' / 'nvidia-smi.exe'
    if not exe.is_file():
        return None
    try:
        out = subprocess.check_output([str(exe), '--query-gpu=memory.used,memory.total', '--format=csv,noheader,nounits'], timeout=3, creationflags=NO_WINDOW, stderr=subprocess.DEVNULL)
        lines = out.decode('ascii').strip().splitlines()
        if len(lines) == 1:
            used, total = map(int, lines[0].split(','))
            if total > 0:
                return (used, total)
    except (ValueError, OSError, subprocess.SubprocessError):
        pass
    return None

def pressure(samples):
    if len(samples) < 3:
        return False
    a, b, c = samples[-3:]
    return a[1] == b[1] == c[1] and c[0] >= 0.94 * c[1] and (b[0] >= 0.89 * b[1]) and (a[0] + 64 < b[0] < c[0] - 64) and (c[0] - a[0] >= 384)

class Session:

    def __init__(self, key, cmd, base, report):
        self.key = key
        self.report = report
        self.frames = 0
        self.batches = 0
        self.times = []
        self.memory = []
        self.lines = queue.Queue()
        self.tail = collections.deque(maxlen=8)
        self.began = time.monotonic()
        tmp = base / 'resident-tmp'
        tmp.mkdir(exist_ok=True)
        self.proc = children.Child(cmd, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, creationflags=NO_WINDOW, cwd=base, env=worker_env(tmp))
        self.reader = threading.Thread(target=self._read, daemon=True)
        self.reader.start()

    def _read(self):
        progress_at=0.0
        prior_phase=None
        try:
            for raw in self.proc.stdout:
                line = raw.decode('utf8', 'replace').strip()
                if line.startswith('DR140 '):
                    self.lines.put(line[6:])
                else:
                    self.tail.append(line[:260])
                    progress = telemetry.parse_line(line)
                    if progress and (progress[0]!=prior_phase or time.monotonic()-progress_at>=.25):
                        self.lines.put(('progress',progress))
                        progress_at=time.monotonic()
                        prior_phase=progress[0]
                    if line.startswith(('DR BACKEND','DR DEVICE', 'Traceback', 'Error:', 'RuntimeError:', 'ValueError:')):
                        self.lines.put(('log', line[:350]))
        finally:
            self.lines.put(None)

    def write(self, s):
        self.proc.stdin.write((s + '\n').encode('ascii'))
        self.proc.stdin.flush()

    def close(self):
        if self.proc.poll() is None:
            try:
                self.write('quit')
                self.proc.wait(timeout=12)
            except (OSError, ValueError, subprocess.TimeoutExpired):
                if self.proc.poll() is None:
                    self.proc.terminate()
                    try:
                        self.proc.wait(timeout=5)
                    except subprocess.TimeoutExpired:
                        self.proc.kill()
                        self.proc.wait()
        self.proc.release()
        self.reader.join(timeout=2)
        for stream in (self.proc.stdin, self.proc.stdout):
            try:
                stream.close()
            except OSError:
                pass
        self.report(f'Released resident Blender PID {self.proc.pid} · {self.batches} batches / {self.frames} frames')

    def run(self, w, task, out, expected):
        from concurrent.futures import ThreadPoolExecutor
        with ThreadPoolExecutor(max_workers=1) as pool:
            return self._drive(w, task, out, expected, pool)

    def _drive(self, w, task, out, expected, pool):
        sending = None
        issued = set()
        done = set()
        lease = task['lease']
        warm = self.frames > 0
        pid = self.proc.pid
        n = len(expected)
        w.detail = f'Resident PID {pid} · ' + ('Reusing scene' if warm else 'Loading scene and preparing first frame')
        self.report(f'{w.detail} :: Batch {self.batches + 1} · {n} frames')
        begin = last = time.monotonic()
        ready = False
        self.write(lease)
        while True:
            try:
                event = self.lines.get(timeout=1)
            except queue.Empty:
                if w._lease_lost.is_set():
                    # Finish the in-flight frame into the outbox, but do not start another.
                    w.stopfile.touch()
                if time.monotonic() - last > 3600:
                    raise RuntimeError('Resident Blender has produced no frame for one hour.')
                continue
            if event is None:
                raise RuntimeError('Blender exited early: ' + ' | '.join(self.tail)[-480:])
            if isinstance(event, tuple):
                if event[0]=="progress":
                    w.render_progress.observe(event[1])
                else:
                    if event[1].startswith('DR BACKEND'):w.backend=event[1][11:][:100]
                    if event[1].startswith('DR DEVICE') and 'CPU' in event[1]:w.backend='CPU'
                    self.report(event[1])
                continue
            token, tag, *values = json.loads(event)
            if token != lease:
                raise RuntimeError('Batch responses do not match')
            if tag == 'ready' and values == [pid] and (not ready):
                ready = True
                if not warm:
                    self.report(f'Model and script initialization {time.monotonic() - self.began:.1f} s; starting first frame.')
                    w.detail = f'Resident PID {pid} • Preheat of the front frame'
                continue
            if not ready:
                raise RuntimeError('kernel not ready')
            if tag == 'current':
                w.current_frame = values[0]
                w.render_progress.begin(w.current_frame)
                continue
            if tag == 'end':
                if sending and not sending.result():
                    return 'paused' if w._lease_lost.is_set() else 'error' 
                self.batches += 1
                if len(done) == n:
                    return 'done'
                if w.stopfile.exists() or w.stop.is_set():
                    return 'paused'
                raise RuntimeError('Not all frames in this batch were output.')
            if tag != 'image' or len(values) != 1 or values[0] not in expected:
                raise RuntimeError('Blender returned an unknown frame ID.')
            rel = values[0]
            fid = expected[rel]
            w.render_progress.observe(('write',None,None))
            path = out / rel
            if fid in issued or path.resolve() != path or (not path.is_file()):
                raise RuntimeError('Invalid frame path or serial number')
            dur = time.monotonic() - last
            issued.add(fid)
            if w.pipeline and not w.stop.is_set() and len(issued)<n:
                if sending and not sending.result():
                    from .outbox import persist
                    persist(w,fid,task['job'],lease,path)
                    w.stopfile.touch()
                    self.write('stop '+lease)
                    return 'error'
                sending = pool.submit(w._put_frame,fid,task['job'],lease,path,dur,done)
                success = True
            else:
                previous = sending is None or sending.result()
                sending = None
                from .flow import send_last
                if not previous:
                    from .outbox import persist
                    persist(w,fid,task['job'],lease,path)
                    return 'error'
                success=send_last(w,task,fid,path,dur,done)
            if not success:
                w.stopfile.touch()
                self.write('stop ' + lease)
                return 'paused' if w._lease_lost.is_set() else 'error'
            if self.frames:
                self.times = (self.times + [dur])[-13:]
            else:
                self.report(f'First frame {fid} including initialization {time.monotonic() - begin:.1f} s; following batches reuse the scene.')
            self.frames += 1
            w.detail = f'Resident PID {pid} • Batch {len(done)}/{n}'
            if self.times:
                w.detail += f' • ETA {(n - len(done)) * steady(self.times) / 60:.1f} min'
            if w.stop.is_set() or w._lease_lost.is_set():
                w.stopfile.touch()
            last = time.monotonic()
            self.write('ack ' + lease)
