import unittest,tempfile
from pathlib import Path
from unittest.mock import patch
from PIL import Image
from dualrender import diagnostics,studio,timeline,core
class DesktopTests(unittest.TestCase):
    def test_clean_hardware(self):
        self.assertEqual(diagnostics.public_hardware({'util':4,'path':'a'}),{'util':4})
        for bad in [1.5,True,101,-1,None,'99']:
            self.assertNotIn('util',diagnostics.public_hardware({'util':bad}))
        self.assertEqual(diagnostics.public_hardware(None),{})
    def test_missing_vendor_tool(self):
        with patch.object(Path,'is_file',return_value=False):
            self.assertNotIn('util',diagnostics.hardware())
    def test_separate_device_lanes(self):
        rows=(timeline.Frame(1,'#1','done','',owner='A'),timeline.Frame(2,'#2','leased','',owner='B'),timeline.Frame(3,'#3','pending',''))
        t=timeline.Timeline('job',Path('.'),rows,24.)
        self.assertEqual(studio.source_rows(t,'A'),[('done','pending','pending'),('pending','leased','pending')])
        self.assertEqual(studio.clip_indices(t,0,2),[0,1])
        self.assertEqual(studio.clip_indices(t,2,2),[1,2])
        self.assertEqual(studio.state_bins(['failed','done','pending'],1),[(0,1,'failed')])
    def test_receipt_reopened(self):
        with tempfile.TemporaryDirectory() as td:
            root=Path(td);im=root/'a.png';Image.new('RGB',(40,24)).save(im)
            co=core.Coordinator(root/'h')
            co.prepare(driver='command',template='unused {out}',span='7',size=[40,24])
            co.mode('running');t=co.claim('node','node','')
            self.assertTrue(co.upload('node',t['job'],t['lease'],7,core.sha(im),im.read_bytes())['ok'])
            for session in [co,core.Coordinator(root/'h')]:
                r=timeline.snapshot(session).frames[0]
                self.assertEqual((r.fid,r.owner,r.size),(7,'node',im.stat().st_size))
                self.assertGreater(r.arrival,0)

