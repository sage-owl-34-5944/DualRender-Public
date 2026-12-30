import hashlib
import tempfile
from pathlib import Path
from types import SimpleNamespace as NS
import unittest
from PIL import Image
from dualrender import telemetry,timeline,core
class Test160(unittest.TestCase):
 def test_progress(self):
  self.assertEqual(telemetry.parse_line('Fra:12 | Sample 16/128'),('sampling',16,128))
  self.assertEqual(telemetry.parse_line('Rendering 8/32 samples'),('sampling',8,32))
  self.assertIsNone(telemetry.parse_line('DR PROGRESS 3/12'))
  p=telemetry.FrameProgress();p.begin(3);p.observe(telemetry.parse_line('Sample 64/128'))
  self.assertEqual(p.read()['sample'],64)
  self.assertFalse(telemetry.checked(p.read(),{4}))
  self.assertEqual(telemetry.checked(p.read(),{3})['total'],128)
  self.assertFalse(telemetry.visible({'seen':1,'progress':p.read()},{3},20))
  p.observe(telemetry.parse_line('Denoising'))
  self.assertIsNone(p.read()['sample']);p.clear();self.assertIsNone(p.read()['fid'])
 def test_timeline(self):
  rows=tuple(timeline.Frame(i,str(i),s,'') for i,s in enumerate(('done','pending','failed','done')))
  self.assertEqual(timeline.next_done(rows,0),3)
  self.assertIsNone(timeline.next_done(rows,3))
  self.assertEqual(timeline.next_done(rows,3,loop=True),0)
  self.assertEqual(timeline.bins(rows,1)[0][2],'failed')
  self.assertEqual(timeline.choose_index(rows,200,100),3)
 def test_verified_preview(self):
  with tempfile.TemporaryDirectory() as t:
   f=Path(t)/'000003.png';Image.new('RGB',(256,128),'orange').save(f)
   h=hashlib.sha256(f.read_bytes()).hexdigest()
   loader=timeline.Loader(max_bytes=100000)
   try:
    req=timeline.Request('job',3,f,h,(64,64),False,(.5,.5))
    result=loader.load(req)
    self.assertEqual(result[0].size,(64,32))
    self.assertEqual(result[2],(256,128))
    f.write_bytes(b'bad')
    with self.assertRaises(ValueError):loader.load(req)
   finally:loader.close()

 def test_out_of_order_and_lease_telemetry(self):
  with tempfile.TemporaryDirectory() as t:
   t=Path(t);img=t/'image.png';Image.new('RGB',(64,48),'green').save(img)
   co=core.Coordinator(t/'host')
   co.prepare(driver='command',template='unused {out}',span='11-15',fps=24,size=[64,48],chunk=5)
   co.smart=False
   co.mode('running')
   a=co.claim('A','Host','')
   ids=[r[0] for r in a['frames']]
   self.assertEqual(len(ids),5)
   data=img.read_bytes();digest=core.sha(img)
   for fid in (ids[0],ids[4],ids[2]):
    self.assertTrue(co.upload('A',a['job'],a['lease'],fid,digest,data)['ok'])
   self.assertEqual(timeline.snapshot(co).latest,ids[2])
   self.assertEqual(co.status()['done'],3)
   co.heartbeat('A','Host','',a['job'],a['lease'],{},dict(fid=ids[1],phase='sampling',sample=16,total=64,elapsed=2))
   self.assertEqual(co.status()['workers'][0]['progress']['sample'],16)
   co.heartbeat('A','Host','',a['job'],a['lease'],{},dict(fid=ids[2],phase='sampling',sample=16,total=64,elapsed=2))
   self.assertFalse(co.status()['workers'][0]['progress'])
   self.assertEqual(timeline.snapshot(core.Coordinator(t/'host')).latest,ids[2])
