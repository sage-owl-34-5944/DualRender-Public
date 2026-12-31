"""Exercise the actual deployment controller using Tk and fake adapters."""
from pathlib import Path
from types import SimpleNamespace as NS
from unittest.mock import patch
import sys,tempfile,time,tkinter as tk
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from dualrender import bootstrap,deploy
def spin(root, condition):
    end=time.monotonic()+6
    while not condition() and time.monotonic()<end:
        root.update()
        time.sleep(.02)
    assert condition()
with tempfile.TemporaryDirectory() as tmp:
    f=Path(tmp)/'worker.exe'; f.write_bytes(b'inert')
    w=tk.Tk(); w.withdraw()
    errors=[]; w.report_callback_exception=lambda *a:errors.append(a)
    try:
        for key in ('url','backup','join_code','deploy_note'):
            setattr(w,key,tk.StringVar(w))
        w.loading=False
        a=w.app=NS(busy=False,starting=False,link_busy=False,closing=False,server=None,c=None)
        a._set_bind_ip=lambda ip:setattr(a,'ip',ip)
        def launch():
            a.server=NS(server_address=(a.ip,8765))
            a.c=NS(offer=None)
        a.host_start=launch
        d=deploy.Deployment(w)
        with patch.object(deploy,'scan',return_value=[dict(name='Ethernet',index=1,auto=True,ips=['169.254.1.5'])]),patch.object(bootstrap,'worker_file',return_value=f),patch.object(deploy.messagebox,'askyesno',return_value=True),patch.object(deploy,'allow_inbound',return_value=True):
            d.start()
            spin(w,lambda:d.offer is not None)
            assert a.ip=='169.254.1.5' and w.url.get()=='http://169.254.1.5:8765'
            o=d.offer
            assert o.submit('169.254.1.6',o.token,o.code)==200
            with patch.object(deploy.messagebox,'askyesno',return_value=True) as prompt:
                d.tick()
                prompt.assert_called_once()
            assert o.take('169.254.1.6')
            d.tick()
            assert not w.url.get() and not a.c.offer
            d.cancel()
        a.server=None; a.c=None
        rows=[dict(name='A',index=1,auto=True,ips=['169.254.1.5']),dict(name='B',index=2,auto=False,ips=['192.168.1.5'])]
        with patch.object(deploy,'scan',return_value=rows),patch.object(bootstrap,'worker_file',return_value=f),patch.object(deploy.simpledialog,'askinteger',return_value=2) as ask,patch.object(deploy.messagebox,'askyesno',return_value=True),patch.object(deploy,'allow_inbound',return_value=True):
            d.start()
            spin(w,lambda:d.offer is not None)
            ask.assert_called_once()
            assert a.ip=='192.168.1.5'
            d.cancel()
        assert not errors,errors
    finally:
        w.destroy()
print('GUI_151_OK auto-select / explicit multi-adapter / approval / revoke')
