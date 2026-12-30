"""One short-lived browser download. A grant never authorizes a render client."""
import hmac
import ipaddress
from pathlib import Path
import re
import secrets
import shutil
import sys
import threading
import time
from urllib.parse import parse_qs
from .delivery import tr

def local(ip):
    try:
        addr = ipaddress.IPv4Address(ip)
    except ValueError:
        return False
    return any(addr in ipaddress.ip_network(n) for n in
               ('10.0.0.0/8','172.16.0.0/12','192.168.0.0/16','169.254.0.0/16'))

def worker_file():
    return (Path(sys.executable).parent if getattr(sys,'frozen',False) else
            Path(__file__).resolve().parents[1]/'dist')/'DualRender-Worker.exe'

class Offer:
    def __init__(self, ip, port, path):
        self.ip, self.port, self.path = ip, port, path
        self.url = f'http://{ip}:{port}'
        self.alias = ''
        self.code = f'{secrets.randbelow(1000000):06}'
        self.token = secrets.token_hex(32)
        self.until = time.monotonic()+600
        self.lock = threading.Lock()
        self.state = 'open'
        self.peer = ''
        self.attempts = 0
        self.next_try = 0
        self.event = threading.Event()

    def live(self):
        return self.state in ('open','waiting','allowed') and time.monotonic()<self.until

    def stop(self, reason='revoked'):
        with self.lock:
            self.state = reason
            self.event.set()

    def submit(self, peer, token, code):
        with self.lock:
            now = time.monotonic()
            if not self.live() or self.state!='open' or not hmac.compare_digest(token,self.token):
                return 404
            if now < self.next_try:
                return 429
            self.next_try = now+2
            self.attempts += 1
            if not hmac.compare_digest(self.code,code):
                if self.attempts>=5:
                    self.state = 'locked'
                return 403
            self.peer = peer
            self.state = 'waiting'
            self.until = min(self.until,now+75)
            return 200

    def approve(self, yes):
        with self.lock:
            if self.live() and self.state=='waiting':
                self.state = 'allowed' if yes else 'denied'
                self.event.set()

    def take(self, peer):
        with self.lock:
            if self.state!='allowed' or not self.live() or peer!=self.peer:
                return False
            self.state = 'used'
            return True

def revoke(co):
    old = getattr(co,'offer',None)
    if old:
        old.stop()
    co.offer = None

def enable(app):
    ip,port = app.server.server_address
    if not local(ip):
        raise ValueError(tr('Choose a private LAN or link-local IPv4 address','请选择局域网或链路本地 IPv4 地址'))
    path = worker_file()
    if not path.is_file() or path.is_symlink():
        raise FileNotFoundError(path)
    revoke(app.c)
    app.c.offer = Offer(ip,port,path)
    return app.c.offer

def page(h, status, msg, token=''):
    form = ''
    if token:
        form = f"""<form method="post" action="/join">
<input name="token" type="hidden" value="{token}">
<input name="code" aria-label="Code" placeholder="000000" inputmode="numeric" autocomplete="off"
 pattern="[0-9]{{6}}" minlength="6" maxlength="6" required autofocus>
<button>{tr('Request Worker','申请下载 Worker')}</button></form>"""
    data = f"""<!doctype html><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>DualRender Worker</title><style>body{{font:17px/1.6 system-ui;color:#14384c;background:#eff5f8;margin:8vh auto;padding:1rem;max-width:30rem}}
input,button{{font:inherit;padding:.65rem;border-radius:.5rem;border:1px solid #a4b7bf}}input{{width:8em;letter-spacing:.25em}}
button{{color:white;background:#075b6d;cursor:pointer}}</style>
<h1>DualRender Worker</h1><p>{msg}</p>{form}""".encode()
    h.send_response(status)
    h.send_header('Content-Type','text/html; charset=utf-8')
    h.send_header('Cache-Control','no-store')
    h.send_header('Content-Security-Policy',"default-src 'none'; style-src 'unsafe-inline'; form-action 'self'; frame-ancestors 'none'")
    h.send_header('Referrer-Policy','no-referrer')
    h.send_header('Content-Length',str(len(data)))
    h.end_headers()
    h.wfile.write(data)

def serve(h,co):
    offer = getattr(co,'offer',None)
    peer = h.client_address[0]
    if (not offer or not offer.live() or not local(peer) or
        (offer.ip,offer.port)!=h.server.server_address or not local(offer.ip)):
        return h.js({},404)
    host = 'http://'+h.headers.get('Host','').lower()
    origins = {u for u in (offer.url,offer.alias) if u}
    if offer.port==80:
        origins |= {u.removesuffix(':80') for u in origins}
    if host not in origins or h.headers.get('Origin',host).lower()!=host:
        return h.js({},403)
    if h.command=='GET' and h.path=='/' and offer.state=='open':
        return page(h,200,tr('Enter the six digits shown on the host. Approve the download there within 75 seconds. Run the file and compare the new device code.',
                             '输入主机显示的六位加入码，75 秒内在主机同意下载。运行下载文件后再核对设备配对码。'),offer.token)
    if h.command!='POST' or h.path!='/join':
        return h.js({},404)
    try:
        h.connection.settimeout(8)
        n = int(h.headers.get('Content-Length','0'))
        if not 1<=n<=160 or h.headers.get_content_type()!='application/x-www-form-urlencoded':
            raise ValueError
        fields = parse_qs(h.rfile.read(n).decode('ascii'),strict_parsing=True,max_num_fields=2)
        token,code = fields['token'][0],fields['code'][0]
        if not re.fullmatch('[0-9a-f]{64}',token) or not re.fullmatch('[0-9]{6}',code):
            raise ValueError
    except (ValueError,KeyError,OSError):
        return h.js({},400)
    status = offer.submit(peer,token,code)
    if status!=200:
        return page(h,status,tr('Check the code. Wait two seconds and try again. After five errors ask the host to deploy again.',
                               '请核对加入码，等两秒再试。错五次后需在主机重新部署。'),offer.token if offer.live() and offer.state=='open' else '')
    offer.event.wait(max(0,offer.until-time.monotonic()))
    if co.offer is not offer or not offer.take(peer):
        return page(h,403,tr('Expired or declined. Ask the host to deploy again.','已超时或未获批准，请主机重新部署。'))
    with offer.path.open('rb') as src:
        h.connection.settimeout(60)
        h.send_response(200)
        h.send_header('Content-Length',str(offer.path.stat().st_size))
        h.send_header('Cache-Control','no-store')
        h.send_header('Content-Type','application/octet-stream')
        h.send_header('X-Content-Type-Options','nosniff')
        h.send_header('Content-Disposition',f'attachment; filename="DualRender-Worker_{offer.ip}_{offer.port}.exe"')
        h.end_headers()
        shutil.copyfileobj(src,h.wfile,1<<20)
