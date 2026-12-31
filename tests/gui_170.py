"""Integrated project, queue and review. No real machine, network or camera."""
import time,sys,tempfile,threading
from pathlib import Path
from unittest.mock import patch
from types import SimpleNamespace as NS
import tkinter as tk
from PIL import Image
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from dualrender import storage,gui,core,studio,wizard,timeline
def wait(fn,timeout=10):
    until=time.monotonic()+timeout
    while not fn() and not errors and time.monotonic()<until:
        app.update()
        time.sleep(.025)
    assert not errors,errors
    assert fn()
with tempfile.TemporaryDirectory() as td,patch.object(gui.App,'_refresh_ips_async'),patch.object(gui.App,'_check_leftover_link'),patch.object(storage,'data_dir',return_value=Path(td)):
    root=Path(td)
    gui.SETTINGS=root/'settings.json';gui.DATA_DIR=root;gui.LINK_STATE=root/'network.json'
    app=gui.App();app.attributes('-alpha',0.0)
    errors=[];app.report_callback_exception=lambda *exc:errors.append(exc)
    try:
        wizard.attach(app);studio.attach(app);app.choose_role(0)
        v=app._studio;v.show();app.update()
        app.state('normal');app.geometry('1080x690+8+8');app.update()
        for page in ['advanced','network','tools','render']:
            v.panel(page);app.update()
            assert v._shown and v.page==page and v.canvas.winfo_ismapped()
        assert not hasattr(app,'_wizard')
        assert v.main_button.winfo_ismapped() and v.pause_btn.winfo_ismapped() and v.stop_btn.winfo_ismapped()
        assert str(v.main_button['state'])=='normal'
        v.show_runtime();app.update()
        assert v.runtime.winfo_ismapped() and v.detail_text.get('1.0','end-1c').strip()
        v.show_runtime();app.update();assert not v.runtime.winfo_ismapped()
        src=root/'test.blend';src.write_bytes(b'UI fixture')
        sc=dict(start=11,end=15,step=1,percent=100,engine='CYCLES',width=120,height=72,fps=24,camera='Camera',cameras=['Camera'],samples=12,denoise=True,scene_name='Fixture',objects=[('CAMERA','Camera',True)],external=[],cuts=[],unknown=[],digest='a'*64)
        with patch.object(wizard.scene,'inspect',return_value=sc):
            app.open_wizard(str(src));wait(lambda:not v.loading)
        assert v.sc==sc and v.camera.get()=='Camera' and v.denoise.get()
        assert v.extra_options('trial')==dict(denoise=True,samples=12)
        assert not hasattr(app,'_wizard')
        co=app.c=core.Coordinator(root/'jobs')
        co.prepare(driver='command',template='dummy {out}',size=[120,72],span='11-15',chunk=3)
        co.smart=False;co.mode('running')
        node=app.worker_node.get()
        for owner in [node,'remote']:
            task=co.claim(owner,owner,'')
            for fid,_ in task['frames']:
                file=root/f'img{fid}.png'
                Image.new('RGB',(120,72),(fid*10,40,75)).save(file)
                assert co.upload(owner,task['job'],task['lease'],fid,core.sha(file),file.read_bytes())['ok']
        v._last_snapshot=0;wait(lambda:len(v.returns.get_children())==5 and len(v._thumbs)==5 and v.photo and v.settled)
        assert all(v._thumbs.values()) and v.index==4
        assert v._selected().fid==15 and v._selected().owner=='remote'
        assert v.data.frames[0].owner==node and v.data.frames[0].size>0
        v.scrub_to(NS(x=v.track_x+1));wait(lambda:v.settled);assert v.index==0
        v.choose_thumb(NS(x=v._slots[3][0]+2));wait(lambda:v.settled);assert v.index==3
        v.mark_a();v.select(0);v.toggle_ab();wait(lambda:v.settled);assert v._selected().fid==14
        v.toggle_ab();v.focus_mode();app.update();v.focus_mode();app.update()
        assert v.left_on and v.strip_on and v.bottom_on and v.right_on
        v.trial=(v.data.job,v.signature());wait(lambda:v.trial_ready())
        v.approve();assert v.can_dispatch()
        app.samples.set('21');v.sync_controls();assert not v.can_dispatch()
        v.network();app.update();assert v.canvas.winfo_ismapped()
        assert not errors,errors
    finally:
        app.c=None;app.destroy()
print('GUI_170_OK docked inspector / no second host window / verified filmstrip / two lanes / review / approval')

