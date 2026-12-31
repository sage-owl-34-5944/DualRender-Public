"""Offline v1.8 regression suite. No OS firewall writes, GUI, or real workspaces."""
import hashlib, io, os, tempfile, unittest, threading, time, zlib
from pathlib import Path
from unittest.mock import Mock, patch
from types import SimpleNamespace as NS
from PIL import Image
from dualrender import core, flow, delta, timeline, continuity, pngpack, outbox, VERSION

class Tests(unittest.TestCase):
    def setUp(self):
        td=tempfile.TemporaryDirectory()
        self.addCleanup(td.cleanup)
        self.root=Path(td.name)
        self.c=c=core.Coordinator(self.root/'host')
        c.prepare(driver='command',template='INERT',span='1-5',chunk=2,size=[16,16])
        c.mode('running')
        self.image=self.root/'image.png'
        Image.new('RGBA',(16,16),(4,20,32,190)).save(self.image,compress_level=0)

    def commit(self,t,node='A',i=0):
        return self.c.upload(node,t['job'],t['lease'],t['frames'][i][0],core.sha(self.image),self.image.read_bytes())

    def test_swapped_on_restart(self):
        t=self.c.claim('A','A','');self.commit(t)
        p=self.c.images(1)
        Image.new('RGBA',(16,16),(0,0,250,255)).save(p)
        p.with_suffix('.sha256').write_text(core.sha(p),'ascii')
        c=core.Coordinator(self.c.root)
        self.assertEqual(c.status()['done'],0)
        with self.assertRaises(ValueError):c.mode('running')
        with self.assertRaises(ValueError):continuity.check_progress(c)
        p.unlink();p.with_suffix('.sha256').unlink()
        self.assertEqual(continuity.check_progress(c)['done'],0)
        c.mode('running')

    def test_versions(self):
        for v in ('','1.7.1',None):
            self.assertEqual(self.c.claim('W','W','',version=v)['mode'],'upgrade')
        self.assertEqual(self.c.status()['leased'],0)
        self.assertEqual(self.c.claim('W','W','',version=VERSION)['mode'],'work')

    def test_local_transfer_keeps_source_until_ack(self):
        t=self.c.claim('A','A','')
        w=core.Worker(None,self.root/'cache',None,node='A')
        w.local_host=self.c
        self.assertTrue(flow.transfer(w,1,t['job'],t['lease'],self.image,1)['ok'])
        self.assertTrue(self.image.exists())
        self.assertEqual(self.c.status()['done'],1)
        self.assertEqual(core.sha(self.image),core.sha(self.c.images(1)))

    def test_unlocked_receive_and_late_commit(self):
        c=self.c;t=c.claim('A','A','')
        ready=threading.Event();release=threading.Event()
        errors=[]
        def recv(n):
            ready.set();release.wait(5);return self.image.read_bytes()
        def run():
            try:c.upload('A',t['job'],t['lease'],1,core.sha(self.image),NS(read=recv),length=self.image.stat().st_size)
            except ValueError:errors.append(True)
        thread=threading.Thread(target=run);thread.start()
        self.assertTrue(ready.wait(3))
        try:
            self.assertTrue(c.lock.acquire(timeout=1))
            c.lock.release()
            c.release('A',t['job'],t['lease'],'paused')
        finally:release.set();thread.join(6)
        self.assertTrue(errors)
        self.assertEqual(c.status()['done'],0)
        self.assertFalse(list(c.images(1).parent.glob('*.partial.png')))

    def test_multiple_lease_bounded(self):
        c=self.c;c.state['driver']='frames'
        t=c.claim('A','A','',capacity=1)
        self.assertEqual(len(t['frames']),1)
        self.assertEqual(c.claim('A','A','')['mode'],'busy')
        self.assertEqual(c.claim('A','A','',trailing='bad')['mode'],'busy')
        t2=c.claim('A','A','',trailing=t['lease'],capacity=1)
        self.assertNotEqual(t['lease'],t2['lease'])
        self.assertEqual(c.claim('A','A','',trailing=t2['lease'])['mode'],'busy')
        self.assertTrue(flow.extend(c,'A',t['job'],t['lease'])['valid'])
        self.commit(t2);self.commit(t)
        self.assertEqual(c.status()['done'],2)
        self.assertEqual(c.status()['leased'],0)

    def test_timeline_and_requeue(self):
        c=self.c
        a=timeline.snapshot(c);self.assertIs(a,timeline.snapshot(c))
        t=c.claim('A','A','')
        self.commit(t)
        b=timeline.snapshot(c)
        self.assertIs(a.frames[4],b.frames[4])
        self.assertEqual(b.frames[0].state,'done')
        c.release('A',t['job'],t['lease'],'paused')
        c.mode('paused')
        self.assertEqual(continuity.check_progress(c)['done'],1)
        c.requeue([1]);self.assertEqual(c.status()['done'],0)
        self.assertEqual(timeline.snapshot(c).frames[0].state,'pending')

    def test_png_repack(self):
        with Image.open(self.image) as im:before=im.tobytes()
        self.assertTrue(pngpack.pack(self.image))
        with Image.open(self.image) as im:self.assertEqual(im.tobytes(),before)

    def test_corruption_blocks_resume(self):
        t=self.c.claim('A','A','');self.commit(t)
        self.c.release('A',t['job'],t['lease'],'paused')
        self.c.mode('paused');self.c.images(1).write_bytes(b'broken')
        with self.assertRaises(ValueError):continuity.check_progress(self.c)
        with self.assertRaises(ValueError):self.c.mode('running')

    def test_deploy_paused_with_inflight(self):
        c=self.c;c.claim('A','A','');c.mode('paused')
        a=NS(c=c,starting=False,busy=False,closing=False,link_busy=False,_link_wait=False,worker_active=lambda:True,worker=Mock(),host_release=Mock())
        v=NS(app=a,loading=False,deploy_note=Mock())
        continuity.Continuity.switch_host(v)
        a.worker.interrupt.assert_not_called();a.host_release.assert_not_called()

    def test_stop_preserves_remote_dispatch(self):
        self.c.seen('B','B','',version=VERSION)
        a=NS(c=self.c,closing=False,worker_node=NS(get=lambda:'A'),worker_active=lambda:True,worker=Mock())
        v=NS(app=a,local=Mock())
        with patch.object(continuity,'interrupt') as stop,patch.object(continuity.messagebox,'askyesno',return_value=True):
            continuity.Continuity.stop_local(v);stop.assert_called_once()
        self.assertEqual(self.c.status()['mode'],'running')

    def test_delta_one_block(self):
        c=self.c
        old=b'1'*(delta.BLOCK*5)
        new=b'2'*delta.BLOCK+old[delta.BLOCK:]
        meta={'size':len(new),'sha':hashlib.sha256(new).hexdigest()}
        c.state['assets']['model.blend']=meta
        (c.jobdir()/'assets'/'model.blend').write_bytes(new)
        srv=core.start_server(c,'127.0.0.1',0)
        self.addCleanup(srv.server_close);self.addCleanup(srv.shutdown)
        cl=core.Client(f'http://127.0.0.1:{srv.server_port}',c.token)
        w=core.Worker(cl,self.root/'cache',None,report=Mock())
        w._previous_blend=(hashlib.sha256(old).hexdigest(),old,delta.hashes(old))
        target=self.root/'copy.blend'
        with patch.object(cl.net,'open',wraps=cl.net.open) as request:
            self.assertTrue(delta.reuse(w,c.state['job'],target,meta))
            self.assertEqual(request.call_count,2)
        self.assertEqual(target.read_bytes(),new)

    def test_bad_frame_isolated(self):
        c=self.c
        for _ in range(5):
            t=c.claim('A','A','',capacity=1)
            for i in range(5):
                if t['frames'][0][0]==1:break
                self.commit(t)
                t=c.claim('A','A','',capacity=1)
            c.release('A',t['job'],t['lease'],'error')
        self.assertEqual(c.status()['failed'],1)
        self.assertEqual(c.status()['done'],4)
        c.retry_failed(1)
        self.commit(c.claim('B','B',''),'B')
        self.assertEqual(c.status()['mode'],'complete')

