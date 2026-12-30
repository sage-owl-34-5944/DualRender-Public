"""Opt-in local two-lease smoke check for the packaged GUI and its bridge."""
from pathlib import Path
import subprocess
import tempfile

from . import core, storage


def run(blender):
    blender=Path(blender).resolve(strict=True)
    with tempfile.TemporaryDirectory(prefix='resident-test-') as tmp:
        root=Path(tmp)
        model=root/'tiny.blend'
        expr=("import bpy;s=bpy.context.scene;r=s.render;r.engine='CYCLES';"
              "s.cycles.use_denoising=False;s.frame_end=2;"
              "r.resolution_x=96;r.resolution_y=64;"
              "bpy.ops.wm.save_as_mainfile(filepath="+repr(str(model))+")")
        subprocess.run([str(blender),'-b','--factory-startup','--disable-autoexec',
                        '--python-exit-code','1','--python-expr',expr],cwd=root,
                       env=storage.worker_env(root),capture_output=True,
                       creationflags=core.NO_WINDOW,check=True,timeout=60)
        c=core.Coordinator(root/'records')
        c.prepare(driver='frames',model=model,blender=blender,span='1-2',chunk=1,
                  options={'samples':1,'device':'CPU'})
        server=core.start_server(c,'127.0.0.1',0)
        try:
            client=core.Client('http://127.0.0.1:'+str(server.server_port),c.token)
            logs=[]
            w=core.Worker(client,root/'worker',blender,node='check',report=logs.append)
            w._batch_loop=True
            try:
                c.mode('running')
                for _ in range(2):
                    task=client.json('/api/claim',w.info())
                    w.run_task(task)
                if not (c.status()['done']==2 and w.session is None and
                        any('复用场景' in s and '批次 2' in s for s in logs)):
                    raise RuntimeError(str(logs))
            finally:
                w._clear_workspace()
        finally:
            server.shutdown()
            server.server_close()
