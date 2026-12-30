"""Disposable workspace for a single active project. Never sweep legacy caches."""
import os
from pathlib import Path
import re
import shutil
import time
import uuid

def _lock(handle):
    handle.seek(0)
    if os.name == 'nt':
        import msvcrt
        msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)
    else:
        import fcntl
        fcntl.flock(handle.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)

class Workspace:

    def __init__(self, folder, report):
        from .storage import writable_path
        self.root = writable_path(folder)
        self.root.mkdir(parents=True, exist_ok=True)
        self.report = report
        self.path = self.guard = None
        self.job = None

    def _remove(self, path, guard):
        marker = Path(guard.name)
        try:
            if path.parent != self.root or path.resolve() != path or marker.resolve() != marker or (not re.fullmatch('dr-work-[0-9a-f]{32}', path.name)) or (marker != path.with_suffix('.owner')):
                return
            guard.seek(1)
            if guard.read(128) != ('DualRender/1 ' + path.name).encode('ascii'):
                return
            for delay in (0, 0.12, 0.35, 0.7):
                time.sleep(delay)
                try:
                    if path.exists():
                        shutil.rmtree(path)
                    break
                except OSError:
                    if delay == 0.7:
                        self.report('Temporary file is busy; cleanup will retry when you join next: ' + str(path))
                        return
        except OSError as exc:
            self.report('The host name cannot be resolved. Check its IPv4 address.:' + str(exc))
            return
        finally:
            guard.close()
        try:
            marker.unlink(missing_ok=True)
        except OSError:
            pass

    def sweep(self):
        for marker in self.root.glob('dr-work-*.owner'):
            if not re.fullmatch('dr-work-[0-9a-f]{32}', marker.stem):
                continue
            try:
                if marker.resolve() != marker or not marker.is_file():
                    continue
                with marker.open('r+b') as guard:
                    _lock(guard)
                    self._remove(marker.with_suffix(''), guard)
            except OSError:
                continue

    def begin(self, job):
        if self.job == job and self.path:
            return self.path
        self.close()
        path = self.root / ('dr-work-' + uuid.uuid4().hex)
        guard = path.with_suffix('.owner').open('x+b')
        try:
            _lock(guard)
            guard.write(('!DualRender/1 ' + path.name).encode('ascii'))
            guard.flush()
            os.fsync(guard.fileno())
            path.mkdir()
        except BaseException:
            guard.close()
            raise
        self.path, self.guard, self.job = (path, guard, job)
        return path

    def close(self):
        if self.path is not None:
            self._remove(self.path, self.guard)
            self.path = self.guard = self.job = None
