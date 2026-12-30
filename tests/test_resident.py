import os, sys, time, tempfile, unittest, threading, subprocess, re
from pathlib import Path
from dualrender import resident,core
from unittest.mock import patch

BLENDER=Path(os.environ.get('DR_BLENDER',r'D:\blender\blender.exe'))

class ResidentTests(unittest.TestCase):
    def test_pressure_steady(self):
        self.assertTrue(resident.pressure([(6700,8000),(7220,8000),(7620,8000)]))
        self.assertFalse(resident.pressure([(7590,8000),(7700,8000),(7650,8000)]))
        self.assertEqual(resident.steady([171,20,20,20,19]),20)

    def test_key_guard(self):
        x = dict(job="task1", driver="frames", profile="final", assets={"model.blend": dict(sha="example-model")}, frames=[[1, 1]])
        key = resident.scene_key(x)
        self.assertIsNotNone(key)
        self.assertEqual(key, resident.scene_key(dict(x, frames=[[2, 2]])))
        self.assertNotEqual(key, resident.scene_key(dict(x, job="task2")))
        self.assertNotEqual(key, resident.scene_key(dict(x, assets={"model.blend": dict(sha="changed-model")})))
        self.assertIsNone(resident.scene_key(dict(x, driver="command")))
        self.assertIsNone(resident.scene_key(dict(x, driver="shot")))

    @unittest.skipUnless(BLENDER.is_file(),'requires Blender')
    def test_live_blender(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp)
            model=root/'tiny.blend'
            cmd=["-b","--factory-startup","--disable-autoexec","--python-exit-code","1"]
            expr=("import bpy;s=bpy.context.scene;r=s.render;r.engine='CYCLES';s.cycles.use_denoising=False;"
                "s.frame_end=8;r.resolution_x=96;r.resolution_y=64;"
                "bpy.ops.wm.save_as_mainfile(filepath="+repr(str(model))+")")
            subprocess.run([str(BLENDER),*cmd,'--python-expr',expr],check=True,capture_output=True,timeout=60)
            c=core.Coordinator(root/'host')
            c.prepare(driver='frames',model=model,blender=BLENDER,span='1-8',chunk=2,options={'samples':1,'device':'CPU'})
            server=core.start_server(c,'127.0.0.1',0)
            self.addCleanup(server.server_close)
            self.addCleanup(server.shutdown)
            client=core.Client('http://127.0.0.1:'+str(server.server_port),c.token)
            w=core.Worker(client,root/'tmp',BLENDER,node='test',report=lambda s:print(s,flush=True))
            w._batch_loop=True
            def run():
                t=client.json('/api/claim',w.info());self.assertEqual(t['mode'],'work')
                w.run_task(t)
            try:
                c.mode('running')
                run()
                self.assertIsNotNone(w.session)
                proc=w.proc
                run()
                self.assertIs(proc,w.proc)
                self.assertEqual((c.status()['done'],w.session.batches),(4,2))
                # Controlled crash of the isolated subprocess during a lease.
                t=client.json('/api/claim',w.info())
                old=w.session.write
                def crash(message):
                    proc.kill();proc.wait();old(message)
                with patch.object(w.session,'write',crash):
                    w.run_task(t)
                self.assertEqual(c.status()['done'],4)
                self.assertEqual(c.status()['leased'],0)
                run()
                self.assertNotEqual(proc.pid,w.proc.pid)
                self.assertEqual(c.status()['done'],6)
                # Pause when the host confirms the next PNG, leaving exactly one frame pending.
                oldput=client.put
                def paused(*a,**kw):
                    c.mode('paused')
                    return oldput(*a,**kw)
                with patch.object(client,'put',paused):
                    run()
                self.assertIsNone(w.session)
                self.assertEqual(c.status()['done'],7)
                c.mode('running')
                run()
                self.assertIsNone(w.session)
                self.assertEqual(c.status()['done'],8)
                self.assertEqual(c.status()['failed'],0)
                self.assertFalse(list((root/'tmp').glob('dr-work-*')))
            finally:w._clear_workspace()
