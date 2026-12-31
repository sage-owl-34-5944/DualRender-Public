"""Bounded paired LAN self-check and an allowlisted report without configuration files."""
import hashlib
import math
import re
import http.client
import json
import os
from pathlib import Path
import subprocess
import tempfile
import time
import urllib.request
from . import VERSION
SIZE = 4 * 1024 * 1024

def public_hardware(row):
    if not isinstance(row, dict):
        return {}
    clean = {k: ' '.join(str(row[k]).split())[:240] for k in ('gpu', 'vram', 'driver') if row.get(k)}
    value=row.get("util")
    if type(value) is int and 0<=value<=100:
        clean["util"]=value
    return clean


def hardware(driver=''):
    try:
        smi = Path(os.environ.get('SystemRoot', 'C:\\Windows')) / 'System32' / 'nvidia-smi.exe'
        if smi.is_file():
            p = subprocess.run([str(smi), '--query-gpu=name,memory.used,memory.total,driver_version,utilization.gpu', '--format=csv,noheader,nounits'], capture_output=True, text=True, encoding='utf8', errors='replace', timeout=4, check=True, creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))
            data = [r.split(', ') for r in p.stdout.splitlines() if r.strip()]
            if data:
                return public_hardware(dict(util=max((int(row[4]) for row in data if len(row)>4 and row[4].isdigit()),default=None),gpu=' / '.join((r[0] for r in data)), vram=' / '.join((f'{int(r[1]) / 1024:.1f}/{int(r[2]) / 1024:.1f} GiB' for r in data)), driver=' / '.join((r[3] for r in data))))
    except (OSError, subprocess.SubprocessError, IndexError, ValueError):
        pass
    names, totals = ([], [])
    if os.name == 'nt':
        import winreg
        try:
            with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, 'HARDWARE\\DEVICEMAP\\VIDEO') as devices:
                for i in range(winreg.QueryInfoKey(devices)[1]):
                    try:
                        name, path, _ = winreg.EnumValue(devices, i)
                        if not name.startswith('\\Device\\Video'):
                            continue
                        with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, path.split('\\', 3)[-1]) as key:
                            label = winreg.QueryValueEx(key, 'DriverDesc')[0]
                            total = winreg.QueryValueEx(key, 'HardwareInformation.qwMemorySize')[0]
                            if isinstance(total, bytes):
                                total = int.from_bytes(total, 'little')
                            if label not in names and 0 < total < 2 ** 50:
                                names.append(label)
                                totals.append(f'Total {total / 2 ** 30:.1f} GiB')
                    except (OSError, TypeError, ValueError):
                        continue
        except OSError:
            pass
    return public_hardware(dict(gpu=' / '.join(names) or driver.split(' · ')[0] or 'Unknown', vram=' / '.join(totals) or 'Unavailable', driver=driver))

def serve_test(handler):
    handler.connection.settimeout(15)
    cut = handler.path.endswith('/drop')
    payload = b'DR-check' if cut else os.urandom(SIZE)
    handler.send_response(200)
    handler.send_header('Content-Length', str(SIZE))
    handler.send_header('Connection', 'close')
    handler.send_header('X-DR-SHA256', hashlib.sha256(payload).hexdigest())
    handler.end_headers()
    handler.wfile.write(payload)
    handler.close_connection = True

def receive_test(handler):
    if int(handler.headers.get('Content-Length', '0')) != SIZE:
        raise ValueError('Convergence file size error')
    handler.connection.settimeout(15)
    data = handler.rfile.read(SIZE)
    if len(data) != SIZE:
        raise ValueError('Consistency data incomplete.')
    digest = hashlib.sha256(data).hexdigest()
    if digest != handler.headers.get('X-DR-SHA256'):
        raise ValueError('Up-to-date verification failed')
    return handler.js({'sha256': digest})

def transfer_test(client):
    """Deliberately truncate just one diagnostic connection, then authenticate again."""
    header = {'X-DR-Key': client.key}
    endpoint = client.url + '/api/check/'
    ident = client.json('/api/hello', timeout=4)['id']
    try:
        with client.net.open(urllib.request.Request(endpoint + 'drop', headers=header), timeout=6) as resp:
            if resp.length != SIZE:
                raise ValueError('Convergence response does not match length')
            resp.read()
    except http.client.IncompleteRead as e:
        if e.partial != b'DR-check':
            raise ValueError('No expected contact break mark received') from e
    else:
        raise ValueError('No interconnection interruption detected')
    resume = time.perf_counter()
    from .core import Client
    new = Client(client.url, client.key)
    if new.json('/api/hello', timeout=4)['id'] != ident:
        raise ValueError('Host ID change on reconnect')
    new.json('/api/status', timeout=5)
    elapsed = time.perf_counter() - resume
    with tempfile.TemporaryDirectory(prefix='dr-link-') as tmp:
        path = Path(tmp) / 'check.bin'
        start = time.perf_counter()
        with new.net.open(urllib.request.Request(endpoint + 'file', headers=header), timeout=15) as resp:
            if resp.length != SIZE:
                raise ValueError('The length of the next line does not match')
            digest = resp.headers.get('X-DR-SHA256')
            payload = resp.read()
        down = time.perf_counter() - start
        path.write_bytes(payload)
        data = path.read_bytes()
        if hashlib.sha256(data).hexdigest() != digest:
            raise ValueError('Failed to verify downline file')
        req = urllib.request.Request(endpoint + 'file', data=data, method='PUT', headers={**header, 'X-DR-SHA256': digest})
        start_up = time.perf_counter()
        with new.net.open(req, timeout=15) as result:
            if json.loads(result.read(1024)).get('sha256') != digest:
                raise ValueError('Failed to verify the return file')
        up = time.perf_counter() - start_up
    return dict(download_mib_s=round(SIZE / 2 ** 20 / max(down, 1e-06), 2), upload_mib_s=round(SIZE / 2 ** 20 / max(up, 1e-06), 2), size_bytes=SIZE, reconnect_ms=round(elapsed * 1000, 1), sha256_ok=True, time=time.strftime('%Y-%m-%d %H:%M:%S'))
ERRORS = {'timeout': 'Connection timed out', 'connection': 'Host Connection Interrupted', 'check': 'Transfer or integrity check not passed', 'storage': 'Local reading and writing failed', 'other': 'Convergence not completed'}

def checked_result(data):
    if not isinstance(data, dict):
        raise ValueError('Lack of alignment results')
    if data.get('failed') in ERRORS:
        return {'failed': data['failed']}
    if data.get('sha256_ok') is not True or data.get('size_bytes') != SIZE:
        raise ValueError("There's been an error in connection with the size or verification of the mark.")
    result = dict(sha256_ok=True, size_bytes=SIZE)
    for k in ('download_mib_s', 'upload_mib_s', 'reconnect_ms'):
        val = data.get(k)
        if type(val) not in (float, int) or not 0 <= val <= 100000000.0 or (not math.isfinite(val)):
            raise ValueError('Convergence indicator invalid')
        result[k] = round(val, 2)
    return result

def submit_test(client, node):
    try:
        data = transfer_test(client)
    except Exception as exc:
        category = 'timeout' if isinstance(exc, TimeoutError) else 'connection' if isinstance(exc, (ConnectionError, urllib.error.URLError, RuntimeError)) else 'storage' if isinstance(exc, OSError) else 'check' if isinstance(exc, (ValueError, http.client.HTTPException)) else 'other'
        data = dict(failed=category, time=time.strftime('%Y-%m-%d %H:%M:%S'))
    try:
        ack = client.json('/api/check/result', dict(node=node, result=checked_result(data)), timeout=4)
        data['synced'] = ack.get('saved') is True
    except Exception:
        data['synced'] = False
    return data

def load_tests(path):
    try:
        if not path.exists() or path.stat().st_size > 32768:
            return {}
        items = json.loads(path.read_text('utf8'))
        if not isinstance(items, dict):
            return {}
        out = {}
        for node, t in list(items.items())[-32:]:
            if re.fullmatch('[a-zA-Z0-9_.-]{1,80}', node):
                stamp = t['time']
                time.strptime(stamp, '%Y-%m-%d %H:%M:%S')
                out[node] = dict(checked_result(t), time=stamp)
        return out
    except (OSError, ValueError, KeyError, TypeError):
        return {}

def link_summary(t):
    if not t:
        return 'This session has not been coordinated'
    if t.get('failed'):
        return 'Convergence failed · ' + ERRORS.get(t['failed'], 'Please check the connection.')
    return f"Download {t['download_mib_s']} MiB/s Upload {t['upload_mib_s']} MiB/s Reconnect {t['reconnect_ms']} * Reissued for technical reasons."

def report(role, info, status, test, health=''):
    metrics = ('online', 'assigned_count', 'done', 'avg_sec', 'batch_eta')
    stats = ('mode', 'driver', 'profile', 'total', 'done', 'pending', 'leased', 'failed', 'rate', 'eta', 'smart', 'queued', 'queue_running')
    tests = []
    if role == 'host':
        for i, item in enumerate(status.get('link_tests', []), 1):
            tests.append(dict(checked_result(item), time=item['time'], index=i))
        if tests:
            test = tests[0]
    return dict(version=VERSION, time=time.strftime('%Y-%m-%d %H:%M:%S'), role=role, hardware=public_hardware(info), local_check=health, task={k: status.get(k) for k in stats}, computers=[dict(index=i, hardware=public_hardware(w.get('hardware')), **{k: w.get(k) for k in metrics}) for i, w in enumerate(status.get('workers', []), 1)], link_test=test, link_tests=tests)

