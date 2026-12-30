"""Double Renderer . Camera Drive Example (film.py).

Read-only camera drive: no project is saved, no scene animation on disk is modified.
Queue.json, todo = [(scope j, mirror frame k, total frame n), ...];
For each line of `IMAGE < png absolute path' printed, the `DR FRAME j name k/n queue completed/total ETA(min) minute ' is optional for the host to show progress.
"""
import bpy as b, math, sys, json, hashlib, time, shutil, os
from pathlib import Path
from mathutils import Vector
BASE = Path(__file__).resolve().parent

def read(p):
    return json.loads(p.read_text('utf-8-sig'))
cfg = read(BASE / 'config.json')
shots = read(BASE / 'shots.json')
s = b.context.scene

def world(pt):
    x, y, z = pt
    a = math.radians(16.1)
    return Vector((500 - math.cos(a) * x + math.sin(a) * (y + 2.74), math.sin(a) * x + math.cos(a) * (y + 2.74), z))

def pose(row, t):
    if not cfg['moving']:
        t = 0.5
    t = t + 0.12 * t * (1 - t) * (2 * t - 1)

    def curve(key, end, points):
        a = world(row[key])
        b = world(row[end])
        if points not in row:
            return a.lerp(b, t)
        m, n = map(world, row[points])
        return a * (1 - t) ** 3 + m * (3 * t * (1 - t) ** 2) + n * (3 * (1 - t) * t * t) + b * t ** 3
    return (curve('from', 'to', 'path'), curve('aim1', 'aim2', 'look'))

def device():
    cp = b.context.preferences.addons['cycles'].preferences
    typ = cfg['device']
    if typ == 'CPU':
        s.cycles.device = 'CPU'
        return 'CPU'
    cp.compute_device_type = typ
    cp.get_devices()
    for d in cp.devices:
        d.use = d.type == typ
    gpu = [d.name for d in cp.devices if d.use]
    if not gpu:
        raise RuntimeError('GPU unavailable: ' + typ)
    s.cycles.device = 'GPU'
    return str(gpu)

def light(row):
    tilt, az, energy, sky, exp, *rgb = cfg['lights'][cfg['force'] or row['light']]
    sun = next((o for o in s.objects if o.type == 'LIGHT' and o.data.type == 'SUN'), None)
    if sun is None:
        raise ValueError('The example requires a Sun light in the scene.')
    sun.rotation_euler = (math.radians(tilt), 0, math.radians(az))
    sun.data.energy = energy
    if cfg['force'] == 'sample':
        sun.data.angle = math.radians(1.6)
    sun.data.color = rgb
    s.world.node_tree.nodes['Background'].inputs['Strength'].default_value = sky
    s.view_settings.exposure = exp

def camera(row, t):
    eye, target = pose(row, t)
    delta = target - eye
    assert delta.length > 1 and delta.xy.length > 0.25
    cam.location = eye
    cam.rotation_euler = delta.to_track_quat('-Z', 'Y').to_euler()
    cam.data.lens = row['lens']
    return (eye, delta)

def configure(profile):
    r = s.render
    r.engine = 'CYCLES'
    r.resolution_x, r.resolution_y, s.cycles.samples = cfg['profiles'][profile]
    r.resolution_percentage = 100
    r.pixel_aspect_x = r.pixel_aspect_y = 1
    r.fps = cfg['draft_fps'] if profile == 'draft' else cfg['fps']
    r.fps_base = 1
    r.use_border = r.use_sequencer = r.use_compositing = r.use_motion_blur = r.film_transparent = False
    r.use_file_extension = True
    r.use_persistent_data = True
    r.image_settings.file_format = 'PNG'
    r.image_settings.color_mode = 'RGB'
    r.image_settings.color_depth = '8'
    r.image_settings.compression = 25
    s.cycles.use_denoising = cfg['denoise']
    s.cycles.denoiser = 'OPENIMAGEDENOISE'
    s.cycles.use_adaptive_sampling = True
    s.cycles.adaptive_threshold = (0.009 if s.cycles.samples >= 128 else 0.015) if profile in ('final', 'still') else 0.07
    s.cycles.transparent_max_bounces = 36
    s.cycles.max_bounces = 7
    s.cycles.diffuse_bounces = 3
    s.cycles.glossy_bounces = 3
    s.cycles.transmission_bounces = 5
    s.cycles.seed = 71
    s.cycles.use_animated_seed = False
    s.view_settings.view_transform = 'AgX'
    s.view_settings.look = 'AgX - Medium High Contrast'
    print('DR DEVICE', device(), r.resolution_x, r.resolution_y, r.fps, flush=True)

def check():
    missing = [i.name for i in b.data.images if i.source == 'FILE' and i.users and (not i.packed_file) and (not Path(b.path.abspath(i.filepath, library=i.library)).is_file())]
    assert not missing, missing
    b.context.view_layer.update()
    dg = b.context.evaluated_depsgraph_get()
    for j, row in enumerate(shots, 1):
        light(row)
        near = set()
        hits = []
        for k in range(41):
            eye, delta = camera(row, k / 40)
            unit = delta.normalized()
            for direction in (unit, Vector((0, 0, -1)), Vector((0, 0, 1)), Vector((1, 0, 0)), Vector((-1, 0, 0)), Vector((0, 1, 0)), Vector((0, -1, 0))):
                ok, p, _, _, ob, _ = s.ray_cast(dg, eye, direction, distance=delta.length if direction is unit else 0.55)
                if ok and (p - eye).length < 0.55:
                    near.add((k, ob.name))
                if direction is unit and ok and ((p - eye).length < 0.54 * delta.length):
                    hits.append(ob.name)
        print('DR SHOT', j, row['name'], 'NEAR', sorted(near), 'EARLY', len(hits), sorted(set(hits))[:4], flush=True)
    print('DR CHECK_OK', len(shots), sum((q['seconds'] for q in shots)) * cfg['fps'], flush=True)

def run(job):
    import hashlib
    assert job['mode'] == 'render'
    root = Path(job['root'])
    assert root.resolve().is_relative_to(Path(cfg['output']).resolve())
    assert hashlib.file_digest(open(b.data.filepath, 'rb'), 'sha256').hexdigest() == job['sha']
    if job['profile'] == 'draft':
        s.cycles.max_bounces = 4
        s.cycles.diffuse_bounces = 2
    total = len(job['todo'])
    start = time.monotonic()
    last = None
    for done, (j, k, n) in enumerate(job['todo'], 1):
        if (BASE / 'STOP').exists():
            print('DR PAUSED', flush=True)
            return
        if shutil.disk_usage(root).free < cfg['reserve_gib'] * 2 ** 30:
            raise RuntimeError('Free space below reserve')
        row = shots[j - 1]
        if last != j:
            light(row)
        last = j
        print('SHOT_BEGIN', j, k, n, flush=True)
        if j == 17 and n == 1 and (cfg['force'] == 'sample'):
            camera(dict(row, lens=24, **{'from': [365.95, -129.7, 16.28], 'to': [365.95, -129.7, 16.28]}, aim1=[368.17, -145.8, 17.0], aim2=[368.17, -145.8, 17.0]), 0.5)
            cam.data.shift_y = 0.058
        else:
            cam.data.shift_y = 0
            camera(row, 0.5 if n == 1 else k / (n - 1))
        b.context.view_layer.update()
        folder = root / f'{j:02d}'
        folder.mkdir(exist_ok=True)
        tmp = folder / f'{k:05d}.partial.png'
        dest = folder / f'{k:05d}.png'
        s.render.filepath = str(tmp)
        if b.ops.render.render(write_still=True, scene=s.name) != {'FINISHED'}:
            raise RuntimeError('render failed')
        if tmp.stat().st_size < 256:
            raise RuntimeError(str(tmp))
        digest = hashlib.file_digest(tmp.open('rb'), 'sha256').hexdigest()
        os.replace(tmp, dest)
        dest.with_suffix('.sha256').write_text(digest, 'ascii')
        elapsed = time.monotonic() - start
        print('IMAGE', dest, flush=True)
        print('DR FRAME', j, row['name'], k + 1, '/', n, '  queue', done, '/', total, 'ETA(min)', round(elapsed * (total - done) / done / 60, 1), flush=True)
    print('DR COMPLETE', total, flush=True)
arg = sys.argv[sys.argv.index('--') + 1]
assert Path(b.data.filepath).resolve() == (BASE / cfg['model']).resolve()
cam = b.data.objects.new('DR Film Camera', b.data.cameras.new('Film Camera'))
s.collection.objects.link(cam)
s.camera = cam
cam.data.clip_start = 0.06
cam.data.clip_end = 2400
cam.data.sensor_fit = 'HORIZONTAL'
cam.data.sensor_width = 36
if arg == 'check':
    configure('final')
    check()
else:
    job = read(Path(arg))
    configure(job['profile'])
    run(job)
