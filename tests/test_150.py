"""New release, bootstrap, timeline, cache and recovery boundaries."""
import hashlib
import io
from pathlib import Path
from types import SimpleNamespace as NS
import tempfile
import unittest
from unittest.mock import patch
import urllib.error
import urllib.request
import zipfile
from PIL import Image
from dualrender import bootstrap, core, delivery, lite, outbox, portable, scene, updates

class NewTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()

    def release(self,payload=b'abc'):
        name = f'DualRender-v1.6.0-{updates.LANG}-Public-Windows.zip'
        return dict(tag_name='v1.6.0',draft=False,prerelease=False,body='New',assets=[
            dict(name=name,state='uploaded',size=len(payload),digest='sha256:'+hashlib.sha256(payload).hexdigest(),
                 browser_download_url=f'https://github.com/{updates.REPO}/releases/download/v1.6.0/{name}')])

    def test_optional_exact_language(self):
        data = self.release()
        for key, value in [('draft',True),('prerelease',True),('tag_name','v1.5.0'),('tag_name','v1.4.9')]:
            self.assertIsNone(updates.select(dict(data,**{key:value})))
        self.assertEqual(updates.select(data)['notes'],'New')
        for key,value in [('digest',''),('name','other.zip'),('browser_download_url','https://github.com/x')]:
            with self.assertRaises(ValueError):
                updates.select(dict(data,assets=[dict(data['assets'][0],**{key:value})]))

    def test_reject_redirect(self):
        for url in ['http://github.com','https://github.com.invalid/','https://github.com@evil.invalid/']:
            with self.assertRaises(ValueError):
                updates.trusted(url)

    def test_stage_side_by_side(self):
        f = io.BytesIO()
        with zipfile.ZipFile(f,'w') as z:
            for name in [updates.GUI,'dualrender.exe','DualRender-Worker.exe','_gui/python312.dll','_cli/python312.dll']:
                z.writestr(name,b'inert')
        raw=f.getvalue()
        info=updates.select(self.release(raw))
        old=self.root/'old'
        old.write_bytes(b'unchanged')
        with patch.object(updates,'open_url',return_value=io.BytesIO(raw)):
            exe=updates.stage(info,self.root)
        self.assertEqual(exe.read_bytes(),b'inert')
        self.assertEqual(old.read_bytes(),b'unchanged')
        with self.assertRaises(FileExistsError):
            updates.stage(info,self.root)

    def test_bad_hash_no_stage(self):
        with patch.object(updates,'open_url',return_value=io.BytesIO(b'abd')),self.assertRaises(ValueError):
            updates.stage(updates.select(self.release()),self.root)
        self.assertFalse(list(self.root.iterdir()))

    def test_busy_host(self):
        app=NS(busy=False,starting=False,closing=False,link_busy=False,worker_active=lambda:False,_link_wait=False,c=None,server=None)
        self.assertTrue(updates.idle(app))
        for k in ['busy','starting','server','_link_wait','c','link_busy','closing']:
            with patch.object(app,k,True):
                self.assertFalse(updates.idle(app))

    def test_hostile_archive_names(self):
        for name in ['../escape','foo\\..\\x','D:/x','x:stream','aux.txt','a./b','/root','a//b']:
            f=io.BytesIO()
            with zipfile.ZipFile(f,'w') as z:
                z.writestr(name,'bad')
            with self.assertRaises(ValueError):
                delivery.unpack(f,self.root/'stage')

    def test_selected_interface_and_expiration(self):
        f=self.root/'worker.exe'
        f.write_bytes(b'binary')
        a=NS(server=NS(server_address=('169.254.22.11',8765)),c=NS())
        with patch.object(bootstrap,'worker_file',return_value=f):
            o=bootstrap.enable(a)
        self.assertEqual(o.url,'http://169.254.22.11:8765')
        self.assertEqual(len(o.code),6)
        self.assertEqual(len(o.token),64)
        self.assertEqual(o.submit('169.254.11.22','invalid',o.code),404)
        self.assertEqual(o.submit('169.254.11.22',o.token,o.code),200)
        self.assertFalse(o.take('169.254.11.22'))
        o.approve(True)
        self.assertFalse(o.take('169.254.11.23'))
        with patch.object(bootstrap.time,'monotonic',return_value=o.until+1):
            self.assertFalse(o.take('169.254.11.22'))
        self.assertTrue(o.take('169.254.11.22'))
        self.assertFalse(o.take('169.254.11.22'))
        for ip in ['0.0.0.0','127.0.0.1','8.8.8.8']:
            self.assertFalse(bootstrap.local(ip))

    def test_bootstrap_filename(self):
        self.assertEqual(lite.suggested('DualRender-Worker_169.254.10.4_8765 (2).exe'),'http://169.254.10.4:8765')

    def test_filter(self):
        for p in ['config/userpref.blend','extensions/private/x.py','scripts/addons/x.py',
                  'scripts/addons_core/unknown/x.py','scripts/modules/secret.blend','python/lib/site-packages/custom/x.py']:
            self.assertIsNone(portable.group(Path('5.3')/p,'5.3'))
        self.assertEqual(portable.group(Path('5.3/scripts/modules/_bpy_internal/extensions/foo.py'),'5.3'),'scripts')

    def test_actual_frames_step(self):
        sc=dict(start=11,end=20,step=2)
        self.assertEqual(scene.frames(sc,11,20,preview=True),([11,15,19],'1,5,9'))
        self.assertEqual(scene.frames(sc,17,20,True),([17],'7'))
        with self.assertRaises(ValueError):
            scene.frames(sc,10,11)

    def test_missing_and_camera(self):
        sc=dict(camera='',cameras=['B'],external=[],unknown=[])
        scene.validate(sc,True,'B')
        with self.assertRaises(ValueError):
            scene.validate(sc,False,'')
        with self.assertRaisesRegex(ValueError,'lost.png'):
            scene.validate(dict(sc,missing=['lost.png'],external=['lost.png']),True,'B')

    def network(self):
        self.co=core.Coordinator(self.root/'host')
        self.co.prepare(driver='command',span='1',template='INERT',size=[10,10])
        self.co.mode('running')
        server=core.start_server(self.co,'127.0.0.1',0)
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        self.client=core.Client(f'http://127.0.0.1:{server.server_port}',self.co.token)
        self.w=core.Worker(self.client,self.root/'worker',None,report=lambda s:None)
        self.w._batch_loop=True
        self.w.task=t=self.client.json('/api/claim',self.w.info())
        self.addCleanup(self.w._clear_workspace)
        return t

    def test_range_and_cache(self):
        t=self.network()
        f=self.co.jobdir()/'assets'/'job.json'
        p=self.root/'file'
        p.with_suffix('.part').write_bytes(f.read_bytes()[:5])
        url='/api/asset/'+t['job']+'/job.json'
        with patch.object(self.client.net,'open',wraps=self.client.net.open) as op:
            self.client.download(url,p,t['assets']['job.json'])
            self.assertEqual(op.call_args.args[0].get_header('Range'),'bytes=5-')
            self.assertEqual(f.read_bytes(),p.read_bytes())
            self.client.download(url,p,t['assets']['job.json'])
            self.assertEqual(op.call_count,1)
            p.write_bytes(bytes(len(p.read_bytes())))
            self.client.download(url,p,t['assets']['job.json'])
            self.assertEqual(op.call_count,2)

    def offline(self):
        t=self.network()
        p=self.w.workspace.begin(t['job'])/'1.png'
        Image.new('RGB',(10,10),'red').save(p)
        self.w._lease_lost.set()
        self.assertFalse(self.w._put_frame(1,t['job'],t['lease'],p,1,set()))
        self.w._clear_workspace()
        self.co.release(self.w.node,t['job'],t['lease'],'paused')
        self.assertEqual(len(list(self.root.rglob('Outbox/*.png'))),1)
        return core.Worker(self.client,self.root/'worker',None)

    def test_recover_restart_and_expired_lease(self):
        worker=self.offline()
        outbox.replay(worker)
        self.assertEqual(self.co.status()['done'],1)
        self.assertFalse(list(self.root.rglob('Outbox/*.png')))
        self.assertTrue(core.verify_image(self.co.images(1),self.co.state['frames'][0]['digest'],[10,10]))

    def test_never_steal_or_replay_after_requeue(self):
        worker=self.offline()
        t=self.co.claim('other','other','')
        outbox.replay(worker)
        self.assertEqual(self.co.status()['leased'],1)
        self.co.release('other',t['job'],t['lease'],'paused')
        self.co.requeue([1])
        outbox.replay(worker)
        self.assertEqual(self.co.status()['pending'],1)
        self.assertEqual(len(list(self.root.rglob('Outbox/*.png'))),1)


    def test_interrupted_component_releases_without_stopping_worker(self):
        t=self.network()
        with patch.object(self.w,'ensure_engine',side_effect=ConnectionResetError('offline')),self.assertRaises(ConnectionResetError):
            self.w.run_task(t)
        self.assertFalse(self.w.stop.is_set())
        self.assertEqual(self.co.status()['leased'],0)
        self.assertEqual(self.co.state['frames'][0]['tries'],0)
        self.assertEqual(self.client.json('/api/claim',self.w.info())['mode'],'work')

    def test_cached_components_are_reverified(self):
        f=self.root/'payload'
        f.write_bytes(b'original')
        m=dict(size=8,sha=delivery.sha(f))
        f.write_bytes(b'bad-data')
        client=NS(url='http://127.0.0.1:8765',key='synthetic',net=NS())
        with patch.object(client.net,'open',create=True,side_effect=ConnectionResetError()) as op:
            with self.assertRaises(ConnectionResetError):
                delivery.download(client,'/api/component/'+m['sha'],f,m)
            op.assert_called_once()
        self.assertNotEqual(delivery.sha(f),m['sha'])

    def test_outbox_corruption_is_never_uploaded(self):
        worker=self.offline()
        p=next(self.root.rglob('Outbox/*.png'))
        p.write_bytes(b'corrupt')
        worker.report=lambda msg:None
        with patch.object(worker.client,'put') as upload:
            outbox.replay(worker)
            upload.assert_not_called()
        self.assertTrue(p.is_file())
        self.assertEqual(self.co.status()['done'],0)

    def test_download_route_requires_exact_token_and_can_be_revoked(self):
        import time
        import threading
        from urllib.parse import urlencode
        self.network()
        f=self.root/'test-worker.exe'
        f.write_bytes(b'INERT FILE')
        ip,port='127.0.0.1',int(self.client.url.rsplit(':',1)[1])
        o=self.co.offer=bootstrap.Offer(ip,port,f)
        with patch.object(bootstrap,'local',return_value=True):
            for path in ['/w/1234567890abcdef/../secret','/w/bad','/w/%2e%2e','/?q=0']:
                with self.assertRaises(urllib.error.HTTPError) as result:
                    self.client.net.open(self.client.url+path,timeout=3)
                self.assertIn(result.exception.code,(403,404))
            with self.client.net.open(self.client.url+'/',timeout=3) as response:
                self.assertIn(o.token.encode(),response.read())
            def authorize():
                until=time.monotonic()+2
                while o.state!='waiting' and time.monotonic()<until:
                    time.sleep(.01)
                o.approve(True)
            t=threading.Thread(target=authorize,daemon=True); t.start()
            req=urllib.request.Request(self.client.url+'/join',data=urlencode({'token':o.token,'code':o.code}).encode())
            with urllib.request.urlopen(req,timeout=3) as response:
                self.assertEqual(response.read(),f.read_bytes())
                self.assertIn('attachment',response.headers['Content-Disposition'])
            t.join(3)
            with self.assertRaises(urllib.error.HTTPError) as exc:
                urllib.request.urlopen(req,timeout=3)
            self.assertIn(exc.exception.code,(403,404))
            bootstrap.revoke(self.co)
            with self.assertRaises(urllib.error.HTTPError):
                self.client.net.open(self.client.url+'/',timeout=3)

    def test_exclude_private_and_unrelated_runtime_files(self):
        for p in ['blender.shared/user.blend','license/sample.blend','5.3/datafiles/unrelated/data.json',
                  '5.3/extensions/user/example.py','5.3/scripts/modules/secrets.txt',
                  '5.3/python/lib/site-packages/myaddon/plugin.py','5.3/python/private/asset.py']:
            self.assertIsNone(portable.group(Path(p),'5.3'),p)

    def test_recovery_after_host_restart(self):
        worker=self.offline()
        recovered=core.Coordinator(self.co.root)
        self.assertEqual(recovered.status()['mode'],'paused')
        recovered.mode('running')
        server=core.start_server(recovered,'127.0.0.1',0)
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        worker.client=core.Client(f'http://127.0.0.1:{server.server_port}',recovered.token)
        outbox.replay(worker)
        self.assertEqual(recovered.status()['done'],1)
        self.assertFalse(list(self.root.rglob('Outbox/*.png')))


