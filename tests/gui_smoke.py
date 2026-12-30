"""GUI smoke test: Construct the main window, switch the three task types, simulate the status refresh and paste the information. Do not enter the event cycle."""
import sys, time
from pathlib import Path
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from dualrender.gui import App, TYPES, fmt_dur, parse_ip, pick_bind_ip, list_local_ips

def main():
    app = App()
    app.withdraw()
    app.update_idletasks()
    app.update()
    print('title:', app.title())
    for t in TYPES:
        app.task_type.set(t)
        app.apply_task_type()
        app.update_idletasks()
        print('task type ok:', t, '| span var:', str(app.span_entry.cget('textvariable')))
    st = dict(job='0123456789abcdef', mode='running', driver='frames', title='General dye . 1920 x 1080 . 100 frames', profile='', total=100, done=40, pending=50, leased=8, failed=2, rate=0.05, eta=1200.0, active_seconds=800, workers=[dict(node='a', name='HOST-PC', online=True, detail='Rendering 4/12 frames . About 3.2 minutes left in this instalment', done=25, assigned='41–48（8）', avg_sec=21.5), dict(node='b', name='WORKER-PC', online=False, detail='Waiting for work', done=15, assigned='—', avg_sec=None)], failed_frames=[dict(id=51, j=0, k=0, frame=51, tries=5)], results='E:/x', runtime=True, fps=24, size=[1920, 1080])
    app.show_status(st)
    app.update_idletasks()
    print('status:', app.status.get())
    print('tree rows:', [app.tree.item(i, 'values') for i in app.tree.get_children()])
    app.clipboard_get = lambda: 'http://192.168.50.1:8765\nAB12-CD34'
    app.paste_pair()
    print('pasted:', app.url.get(), app.key.get())
    app.clipboard_get = lambda: 'ab12cd34'
    app.key.set('')
    app.url.set('')
    app.paste_pair()
    print('pasted key only:', app.key.get())
    print('parse_ip:', parse_ip('192.168.50.1 [Ethernet 2]'))
    print('pick direct:', pick_bind_ip([('192.168.1.5', 'WLAN', True), ('192.168.50.1', 'Ethernet 2', True)]))
    assert pick_bind_ip([('192.168.1.5', 'WLAN', True), ('192.168.50.1', 'Ethernet 2', True)]) == '192.168.50.1'
    print('pick physical over virtual:', pick_bind_ip([('192.168.235.1', 'VMnet8', False), ('192.168.1.171', 'Ethernet', True)]))
    assert pick_bind_ip([('192.168.235.1', 'VMnet8', False), ('192.168.1.171', 'Ethernet', True)]) == '192.168.1.171'
    assert pick_bind_ip([('192.168.50.2', 'Ethernet', True), ('192.168.50.1', 'Ethernet', True)]) == '192.168.50.1'
    ips = list_local_ips()
    print('local ips:', ips[:4])
    assert all((isinstance(t, tuple) and len(t) == 3 for t in ips))
    print('fmt_dur:', fmt_dur(59), '|', fmt_dur(3725))
    app.destroy()
    print('GUI_SMOKE_OK')
if __name__ == '__main__':
    main()
