"""Blender main-thread loop. Private stdin, built-in frame driver and one model."""
import json
import os
import re
import sys
import time
from pathlib import Path

import bpy

base = Path(bpy.data.filepath).resolve().parent
kind = sys.argv[sys.argv.index("--") + 1]
if kind != "frames":
    raise ValueError("Resident mode supports the built-in frame driver only")
script = base / "generic_driver.py"
text = script.read_text("utf-8-sig")
pivot = 'total = len(q["todo"])'
assert text.count(pivot) == 1
split = text.index(pivot)
setup = compile(text[:split], str(script), 'exec')
loop = compile('\n'*text[:split].count('\n') + text[split:], str(script), 'exec')
stop = base / 'STOP'
source = sys.stdin
if source is None:
    raise RuntimeError("Blender standard input unavailable")


def send(event, *args):
    print("DR140 " + json.dumps([lease, event, *args], ensure_ascii=True), flush=True)


def output(*args, **kwargs):
    if args and args[0]=='DR CURRENT':
        return send('current',args[1])
    if args and args[0] == 'IMAGE':
        p = Path(args[1]).resolve()
        send('image', p.relative_to(root).as_posix())
        # Do not advance before the host has committed the PNG.
        if source.readline().strip() != 'ack ' + lease:
            stop.touch()
    elif args and args[0] not in ('DR FRAME', 'DR PROGRESS', 'DR SOURCE'):
        print(*args, **kwargs)


env = dict(__file__=str(script), __name__='__main__', print=output)
initialized = False
for line in source:
    lease = line.strip()
    if lease == 'quit':
        break
    if not re.fullmatch('[0-9a-f]{32}', lease):
        raise ValueError("Bad batch")
    root = base / 'chunks' / lease
    if root.resolve()!=root or not root.is_dir():
        raise ValueError("Bad batch directory")
    batch = root / 'queue.json'
    data = json.loads(batch.read_text('utf-8-sig'))
    if Path(data['root']).resolve()!=root:
        raise ValueError("Output directory mismatch")
    if not initialized:
        sys.argv = ['blender', '--', str(batch)]
        exec(setup, env)
        bpy.context.scene.render.use_persistent_data = True
        initialized = True
    env.update(root=root, job=data, q=data)
    send('ready', os.getpid())
    exec(loop, env)
    # The next lease has its own queue and output directory.
    send('end')
