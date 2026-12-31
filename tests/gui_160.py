from pathlib import Path
from types import SimpleNamespace as NS
from unittest.mock import patch
import hashlib,sys,tempfile,time,threading
from PIL import Image
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from dualrender import gui,studio,wizard,storage,outputs
def spin(a,condition):
 end=time.monotonic()+5
 while not condition() and time.monotonic()<end:
  a.update();time.sleep(.02)
 assert condition()
with tempfile.TemporaryDirectory() as temp, patch.object(gui,'list_local_ips',return_value=[]),patch.object(gui.App,'_check_leftover_link'),patch.object(storage,'data_dir',return_value=Path(temp)):
 gui.DATA_DIR=Path(temp);gui.SETTINGS=gui.DATA_DIR/'settings.json';gui.LINK_STATE=gui.DATA_DIR/'link.json'
 a=gui.App();a.withdraw()
 errors=[];a.report_callback_exception=lambda *args:errors.append(args)
 try:
  wizard.attach(a);studio.attach(a);a.choose_role(0);v=a._studio;v.show();a.update()
  assert v._shown
  state={'job':'0123456789abcdef','fps':24,'frames':[{'id':i,'frame':i*3,'status':s,'tries':5 if i==2 else 0} for i,s in enumerate(('done','pending','pending','done'),1)]}
  state['frames'][1]['status']='done' # two verified frames
  p=outputs.frames(Path(temp),state);p.mkdir(parents=True)
  for r in state['frames']:
   if r['status']=='done':
    f=p/f"{r['id']:06d}.png";Image.new('RGB',(256,128),'orange' if r['id']==1 else 'blue').save(f)
    r['digest']=hashlib.sha256(f.read_bytes()).hexdigest()
  a.c=NS(root=Path(temp),lock=threading.RLock(),state=state,_preview_latest=('0123456789abcdef',1))
  v.update_data(studio.timeline.snapshot(a.c))
  spin(a,lambda:v.settled and v.photo is not None)
  assert v.index==0
  v.mark_a();v.select(1);spin(a,lambda:v.settled and v.photo is not None)
  v.toggle_ab();spin(a,lambda:v.settled and v.photo is not None)
  assert v._selected().fid==1
  v.toggle_ab();v.select(2);assert v.photo is None
  v.toggle_play();assert v.playing;v.toggle_play();spin(a,lambda:v.settled and v.photo is not None)
  v.toggle_play() if v.playing else None
  v.toggle_left();v.toggle_left();v.toggle_right();v.toggle_right()
  v.update_devices({'workers':[{'node':'w','name':'Worker','online':True,'hardware':{'gpu':'Fixture GPU','vram':'8 GiB'},'progress':{'fid':1,'phase':'sampling','sample':16,'total':32,'elapsed':2}}]})
  assert float(v.samplebar['value'])==50
  v.advanced_panel();assert v._shown and v.page=='advanced'
  v.show();a.update()
  assert not errors,errors
 finally:
  a.c=None;a.destroy()
print('GUI_160_OK verified preview, missing frame, A/B, playback, measured samples, panels')
