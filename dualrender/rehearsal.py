"""In-process rehearsal. Only loopback sockets, empty temporary queues and PNG fixtures."""
from contextlib import contextmanager
from pathlib import Path
import secrets
import tempfile
import time
from urllib.error import HTTPError
from PIL import Image
from . import VERSION, core, diagnostics, lan
STEPS = ('Temporary pairing and read-only connection', 'Test Connection Interrupted and File Verify', 'Two nodes distributed at speed', 'Disconnect and repeat.', 'Host restart and progress recovery', 'Toggle items and clean up temporary data')

def require(value, message):
    if not value:
        raise ValueError(message)

@contextmanager
def local_host(co):
    server = core.start_server(co, '127.0.0.1', 0)
    try:
        yield f'http://127.0.0.1:{server.server_port}'
    finally:
        server.shutdown()
        server.server_close()

def rejected(client, fid, owner, task, file):
    try:
        client.put(fid, owner, task['job'], task['lease'], file)
    except HTTPError as exc:
        with exc:
            require(exc.code == 409, 'Late documents did not receive the expected withdrawal request')
        return
    raise ValueError('Should not confirm lateness or return with different content')

def run(progress=None):
    """Never create a Worker, execute a command, open a project, or advertise a service."""
    start = time.monotonic()
    report = dict(version=VERSION, scope='loopback', passed=False, steps=[], time=time.strftime('%Y-%m-%d %H:%M:%S'))

    def begin():
        item = dict(title=STEPS[len(report['steps'])], state='running', detail='')
        report['steps'].append(item)
        if progress:
            progress(dict(item))

    def finish(detail):
        item = report['steps'][-1]
        item.update(state='passed', detail=detail)
        if progress:
            progress(dict(item))

    def claim(client, node):
        task = client.json('/api/claim', {'node': node, 'name': node})
        require(task.get('mode') == 'work', 'Node did not obtain a test batch')
        return task

    def send(client, owner, task, rows):
        for fid, _ in rows:
            response = client.put(fid, owner, task['job'], task['lease'], sample, 2 if owner == 'A' else 8)
            require(response.get('ok') and (not response.get('already')), 'The test documents were not recorded as intended')
    try:
        begin()
        with tempfile.TemporaryDirectory(prefix='dualrender-rehearsal-') as tmp:
            root = Path(tmp)
            sample, other = (root / 'sample.png', root / 'other.png')
            Image.new('RGB', (4, 4), (22, 111, 122)).save(sample)
            Image.new('RGB', (4, 4), (114, 51, 35)).save(other)
            co = core.Coordinator(root / 'isolated')
            with local_host(co) as url:
                peer = lan.identify(url)
                key = 'dr2-' + secrets.token_hex(32)
                code = lan.pair_code(peer['id'], lan.fingerprint(key))
                co.pairing.callback = lambda req: req[0].resolve(req[-1], req[-2] == code)
                _, client, state = lan.pair_device(peer, key)
                record = dict(id=peer['id'], secret=lan.protect(key))
                require(not state['workers'] and (not state['job']), 'Unexpected task after pairing')
                finish('Simulation confirmed by both parties that no tasks were taken after the connection')
                begin()
                test = diagnostics.transfer_test(client)
                require(test.get('sha256_ok') and (not co.workers), 'Joint correction failed')
                finish('Reconnection succeeded, 4 MiB files aligned in two directions')
                begin()
                opts = dict(driver='command', template='fixture-only', size=[4, 4], chunk=6, enqueue=True)
                first = co.prepare(**opts, project='A', span='1-16')
                second = co.prepare(**opts, project='B', span='1-2')
                co.advance_queue(start=True)
                a, b = (claim(client, 'A'), claim(client, 'B'))
                require(a['job'] == b['job'] == first and len(a['frames']) == len(b['frames']) == 2, 'First-time distribution abnormal.')
                send(client, 'A', a, a['frames'])
                send(client, 'B', b, b['frames'][:1])
                late = b['frames'][1][0]
                with co.lock:
                    for frame in co.state['frames']:
                        if frame['status'] == 'leased' and frame['owner'] == 'B':
                            frame['until'] = time.time() - 1
                fast, slow = (claim(client, 'A'), claim(client, 'B'))
                ids = {row[0] for row in fast['frames']}
                others = {row[0] for row in slow['frames']}
                require(late in ids and (not ids.intersection(others)) and (len(ids) > len(others)), 'No separate batch distribution at simulation speed')
                finish(f'Simulate 2 seconds and 8 seconds per frame, collect each {len(ids)} and {len(others)} frames')
                begin()
                rejected(client, late, 'B', b, other)
                send(client, 'A', fast, fast['frames'])
                send(client, 'B', slow, slow['frames'])
                rejected(client, late, 'B', b, other)
                rejected(client, late, 'A', fast, other)
                ack = client.put(late, 'A', first, fast['lease'], sample)
                before = co.status()['done']
                require(ack.get('already') and before == 3 + len(ids) + len(others) and (core.sha(co.images(late)) == core.sha(sample)), 'Repeating returns affect the file or progress')
                finish('Old batch and different content rejected, retrying the same document only once')
                begin()
                claim(client, 'A')
            recovered = core.Coordinator(root / 'isolated')
            with local_host(recovered) as url:
                _, client, state = lan.connect_saved(record, url)
                require(state['job'] == first and state['done'] == before and (not state['leased']) and (state['mode'] == 'paused') and (not state['queue_running']) and (recovered.order == [second]), 'Error in progress, pause or queue after restart')
                finish(f'Suspension after reaccreditation, retention {before}16 Frames and 1 Queue Item')
                begin()
                recovered.advance_queue(start=True)
                for _ in range(16):
                    if recovered.status()['mode'] == 'complete':
                        break
                    task = claim(client, 'A')
                    require(all((row[0] > before for row in task['frames'])), 'Completed frame is duplicated')
                    send(client, 'A', task, task['frames'])
                recovered.advance_queue()
                last = claim(client, 'B')
                require(last['job'] == second, 'Queue is not changed sequentially')
                send(client, 'B', last, last['frames'])
                recovered.advance_queue()
                require(not recovered.queue_running and (not recovered.order) and (recovered.status()['mode'] == 'complete'), 'Running after the queue')
                recovered.pairing.forget_all()
                require(not recovered.pairing.trusted(key), 'Provisional pair not released')
        require(not root.exists(), 'Provisional directory not cleared')
        finish('2 temporary items, 18 frames checked, queue stopped, temporary catalogue cleared')
        report['passed'] = True
    except Exception as exc:
        item = report['steps'][-1]
        detail = 'Please check the loop connection, temporary directory and available space.'
        if isinstance(exc, ValueError) and type(exc) is ValueError and all((c not in str(exc) for c in ('/', '\\', ':'))):
            detail = str(exc)[:90]
        item.update(state='failed', detail=f'{type(exc).__name__} · {detail}')
        if progress:
            progress(dict(item))
    report['seconds'] = round(time.monotonic() - start, 2)
    return report
