"""One short-lived download on the host's explicitly selected listener."""
import hmac
import ipaddress
from pathlib import Path
import secrets
import shutil
import sys
import time

def local(ip):
    addr = ipaddress.IPv4Address(ip)
    return any(addr in ipaddress.ip_network(n) for n in
               ('10.0.0.0/8','172.16.0.0/12','192.168.0.0/16','169.254.0.0/16'))

def worker_file():
    return (Path(sys.executable).parent if getattr(sys,'frozen',False) else
            Path(__file__).resolve().parents[1]/'dist')/'DualRender-Worker.exe'

def enable(app):
    ip,port = app.server.server_address
    if not local(ip):
        raise ValueError('Select a LAN or link-local IPv4 interface')
    path = worker_file()
    if not path.is_file() or path.is_symlink():
        raise FileNotFoundError(path)
    route = '/w/'+secrets.token_hex(8)
    app.c.offer = (route,time.monotonic()+600,path)
    return f'http://{ip}:{port}{route}'

def serve(h,co):
    offer = getattr(co,'offer',None)
    ip,port = h.server.server_address
    if (not offer or time.monotonic()>=offer[1] or not local(h.client_address[0]) or
            not local(ip) or not hmac.compare_digest(h.path.encode(),offer[0].encode())):
        return h.js({},404)
    with offer[2].open('rb') as src:
        h.send_response(200)
        h.send_header('Content-Length',str(offer[2].stat().st_size))
        h.send_header('Cache-Control','no-store')
        h.send_header('Content-Type','application/octet-stream')
        h.send_header('Content-Disposition',f'attachment; filename="DualRender-Worker_{ip}_{port}.exe"')
        h.end_headers()
        shutil.copyfileobj(src,h.wfile,1<<20)

