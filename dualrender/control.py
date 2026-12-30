"""Local automation bridge for an already-running GUI host. No LAN control routes."""
import hmac
import json
import os
from pathlib import Path
import re
import secrets
import threading
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from . import APP, VERSION, core, diagnostics, lan

def location():
    from .storage import data_dir, writable_path
    return writable_path(data_dir() / 'control')

def operation(co, action, args, notice):
    if action == 'health':
        from .maintenance import health
        return health(args['path'], co=co)
    if action == 'repair_plan':
        from .maintenance import plan_repair
        return plan_repair(co, args['job'])
    if action == 'batch':
        result = co.batch_edit(args['edit'], args.get('jobs', []), args.get('position', 0))
        notice('HAB AI interface updated pending queue')
        return result
    if action == 'enqueue':
        from .projects import enqueue
        result = enqueue(co, args['path'], args.get('project', ''), args.get('position', 0), args.get('output_root'))
        notice('This machine, AI, has put a pause on the snapshot. ' + result['job'])
        return result
    if action == 'audit':
        from .audit import inspect_job
        with co.lock:
            state = co.state or {}
            job = args.get('job') or state.get('job', '')
            busy = [f['id'] for f in state.get('frames', []) if job == state['job'] and f['status'] == 'leased']
        return inspect_job(co.root, job, busy)
    if action == 'history':
        return {'jobs': [dict(id=j, position=pos, name=name, description=title, done=n, total=total, created=ts) for j, pos, name, title, n, total, ts in co.history()]}
    with co.lock:
        if action == 'pause':
            if co.state:
                co.mode('paused')
                notice('Sending has been paused for HAI interface')
        elif action == 'move':
            direction = args.get('direction')
            if direction not in ('up', 'down'):
                raise ValueError('Directing only supports up or down')
            co.edit_queue(args.get('job'), direction)
            notice('The current AI interface has been reordered for waiting order')
            return {'order': list(co.order)}
        elif action == 'schedule':
            if not isinstance(args.get('smart'), bool):
                raise ValueError('Smart must be a boolean value')
            co.smart = args['smart']
            notice('This AI interface has been switched to' + ('Adaptive batching' if co.smart else 'Fixed batch size'))
        elif action not in ('status', 'report'):
            raise ValueError('Unsupported Operations')
        state = co.status()
        if action == 'report':
            return diagnostics.report('host', co.hardware, state, None)
        state.pop('results', None)
        state['order'] = list(co.order)
        state['version'] = VERSION
        return state

class HostControl:

    def __init__(self, co, notice=lambda text: None):
        self.co = co
        co.control_closing = False
        self.identity = secrets.token_hex(8)
        secret = secrets.token_hex(32)
        self.file = location() / (self.identity + '.json')
        self.file.parent.mkdir(parents=True, exist_ok=True)
        self.closing = threading.Event()
        stopped = self.closing

        class Handler(BaseHTTPRequestHandler):

            def log_message(self, *args):
                pass

            def do_POST(self):
                self.connection.settimeout(6)
                provided = self.headers.get('X-Local-Control', '')
                if self.path != '/local' or not hmac.compare_digest(provided.encode(), secret.encode()):
                    return self.send_error(403)
                try:
                    n = int(self.headers.get('Content-Length', '0'))
                    if not 1 <= n <= 16384:
                        raise ValueError('Request size invalid')
                    body = json.loads(self.rfile.read(n))
                    if stopped.is_set():
                        raise ValueError('Host is exiting')
                    data = operation(co, body['action'], body, notice)
                    result = dict(ok=True, result=data)
                except ValueError as exc:
                    result = dict(ok=False, error=str(exc))
                except Exception as exc:
                    result = dict(ok=False, error='Request Failed ' + type(exc).__name__)
                raw = json.dumps(result, ensure_ascii=False).encode()
                self.send_response(200)
                self.send_header('Content-Type', 'application/json; charset=utf-8')
                self.send_header('Content-Length', str(len(raw)))
                self.end_headers()
                self.wfile.write(raw)
        self.server = ThreadingHTTPServer(('127.0.0.1', 0), Handler)
        try:
            lan.write_json(self.file, dict(port=self.server.server_port, secret=lan.protect(secret)))
            threading.Thread(target=self.server.serve_forever, args=(0.1,), daemon=True).start()
        except Exception:
            self.server.server_close()
            self.file.unlink(missing_ok=True)
            raise

    def close(self):
        self.closing.set()
        with self.co.lock:
            self.co.control_closing = True
        self.server.shutdown()
        self.server.server_close()
        self.file.unlink(missing_ok=True)

def call_one(identity, action, timeout=15, **args):
    if not re.fullmatch('[0-9a-f]{16}', identity):
        raise ValueError('Invalid Host Number')
    try:
        info = core.read(location() / (identity + '.json'))
        key = lan.unprotect(info['secret'])
        endpoint = f"http://127.0.0.1:{int(info['port'])}/local"
        request = urllib.request.Request(endpoint, data=json.dumps(dict(action=action, **args)).encode(), headers={'X-Local-Control': key, 'Content-Type': 'application/json'})
        opener = urllib.request.build_opener(urllib.request.ProxyHandler({}), core._NoRedirect())
        with opener.open(request, timeout=timeout) as response:
            body = json.load(response)
    except Exception as exc:
        if action == 'enqueue':
            raise RuntimeError('If you have no confirmation of your entry, please check history and decide whether to try again.') from exc
        raise RuntimeError('Host not available. Run hosts re-select') from exc
    if not body.get('ok'):
        raise ValueError(body.get('error', 'Host operation failed'))
    return body['result']

def hosts():
    result = []
    for file in sorted(location().glob('*.json')):
        if not re.fullmatch('[0-9a-f]{16}', file.stem):
            continue
        try:
            st = call_one(file.stem, 'status', timeout=2)
            result.append({'host': file.stem, **{k: st[k] for k in ('version', 'job', 'mode', 'queued')}})
        except (ValueError, RuntimeError, KeyError):
            continue
    return {'hosts': result}

def call(action, host='', **args):
    if not host:
        found = hosts()['hosts']
        if len(found) != 1:
            raise ValueError('Host not found, start host at v1.3.5 host point "start host"' if not found else 'Multiple hosts are available; select the host ID from the hosts command.')
        host = found[0]['host']
    return call_one(host, action, timeout=900 if action in ('audit', 'enqueue', 'health', 'repair_plan') else 15, **args)
