"""Local service discovery, explicit dual confirmation and connection checks."""
import hashlib
import hmac
import ipaddress
import json
import os
from pathlib import Path
import re
import secrets
import socket
import threading
import time
import urllib.error
import urllib.request

from . import VERSION

SERVICE = "_dualrender._tcp.local."
PROTOCOL = "DualRender/2"


def local_address(addr):
    try:
        ip = ipaddress.IPv4Address(addr)
        return ip.is_private and not (ip.is_unspecified or ip.is_multicast or ip.is_reserved)
    except ValueError:
        return False


def safe_label(name):
    return re.sub(r"[^\w .()-]", "", str(name))[:48].strip() or "电脑"


def service_url(ip, port):
    if not local_address(ip) or not 1 <= int(port) <= 65535:
        raise ValueError("请选择局域网 IPv4 和有效端口")
    return f"http://{ip}:{int(port)}"


def protect(key):
    import win32crypt
    return win32crypt.CryptProtectData(key.encode(), "DualRender", None, None, None, 1).hex()


def unprotect(blob):
    import win32crypt
    return win32crypt.CryptUnprotectData(bytes.fromhex(blob), None, None, None, 1)[1].decode()


def write_json(p, data):
    tmp = p.with_suffix(".new")
    tmp.write_text(json.dumps(data, ensure_ascii=False), "utf8")
    os.replace(tmp, p)


def fingerprint(value):
    return hashlib.sha256(value.encode("ascii")).hexdigest()


def pair_code(host_id, digest):
    return f"{int(fingerprint(host_id + digest)[:12], 16) % 1000000:06d}"


class Pairing:
    """The app thread approves a request while the HTTP thread waits."""
    def __init__(self, root):
        self.path = Path(root) / "devices.json"
        self.lock = threading.Lock()
        self.callback = None
        self.pending = {}
        self.last_request = {}
        if self.path.exists():
            state = json.loads(self.path.read_text("utf8"))
            self.identity, self.devices = state["id"], state["devices"]
        else:
            self.identity = secrets.token_hex(16)
            self.devices = {}
            self._save(self.devices)

    def _save(self, devices):
        write_json(self.path, {"id": self.identity, "devices": devices})

    def hello(self):
        return dict(service=PROTOCOL, id=self.identity, name=safe_label(socket.gethostname()), version=VERSION)

    def trusted(self, key):
        if not re.fullmatch(r"dr2-[0-9a-f]{64}", key):
            return False
        with self.lock:
            return fingerprint(key) in self.devices

    def request(self, data, ip, timeout=75):
        digest = data.get("digest", "")
        if (data.get("host") != self.identity or not local_address(ip)
                or not isinstance(digest, str) or not re.fullmatch(r"[0-9a-f]{64}", digest)):
            raise ValueError("配对信息无效，请重新发现主机")
        name = safe_label(data.get("name", ""))
        event = threading.Event()
        with self.lock:
            callback = self.callback
            now = time.monotonic()
            if not callback:
                raise ValueError("主机未启用弹窗配对")
            self.last_request = {k: v for k, v in self.last_request.items() if now-v < 5}
            if ip in self.last_request or self.pending:
                raise ValueError("主机正在处理配对，请稍后重试")
            self.last_request[ip] = now
            self.pending[digest] = (name, ip, event, now+timeout)
        try:
            callback((self, name, ip, pair_code(self.identity, digest), digest))
            if not event.wait(timeout):
                raise ValueError("等待主机确认超时，请重试")
            with self.lock:
                if digest not in self.devices:
                    raise ValueError("主机未同意配对")
                return {"paired": True, "host": self.identity}
        finally:
            with self.lock:
                self.pending.pop(digest, None)

    def resolve(self, digest, allow):
        with self.lock:
            item = self.pending.get(digest)
            if not item or item[2].is_set():
                return False
            name, ip, event, expires = item
            try:
                if time.monotonic() >= expires:
                    return False
                if allow:
                    devices = {**self.devices, digest: {"name": name, "ip": ip}}
                    self._save(devices)
                    self.devices = devices
                return True
            finally:
                event.set()

    def forget_all(self):
        with self.lock:
            self._save({})
            self.devices = {}
            for _, _, event, _ in self.pending.values():
                event.set()


def diagnose(error):
    cause = error.reason if isinstance(error, urllib.error.URLError) else error
    if isinstance(cause, socket.gaierror):
        return "主机名无法解析，请确认主机 IPv4 地址。"
    if isinstance(cause, ConnectionRefusedError):
        return "目标拒绝连接，请在主机点「启动主机」，核对绑定 IP 和端口。"
    if isinstance(cause, (TimeoutError, socket.timeout)):
        return "连接超时，请核对两机网线、网段、路由器客户端隔离和主机防火墙。"
    if isinstance(cause, OSError):
        return "网络不可达或连接已中断，请检查网线和网卡，再重新发现主机。"
    if "配对码错误" in str(error):
        return "主机可达，但配对已失效或配对码错误，请重新配对。"
    return str(error)[:200]


def version_mismatch(host_version, local=None):
    from . import VERSION
    local = VERSION if local is None else str(local)
    host_version = str(host_version or '').strip()
    return host_version != local

def identify(url, timeout=2):
    from .core import Client
    client = Client(url, "")
    try:
        info = client.json("/api/hello", timeout=timeout)
    except RuntimeError as e:
        if "配对码错误" in str(e) or "未知路径" in str(e):
            raise ValueError("主机可能是旧版，请同步升级，或使用手动配对码") from e
        raise
    if (not isinstance(info, dict) or info.get("service") != PROTOCOL or
            not re.fullmatch("[0-9a-f]{32}", str(info.get("id", "")))):
        raise ValueError("该端口未返回双机渲染台的识别信息")
    return {**info, "name": safe_label(info.get("name", "")), "url": client.url}


def connect_saved(record, url):
    from .core import Client
    info = identify(url)
    if not hmac.compare_digest(info["id"], record["id"]):
        raise ValueError("该地址已换主机，请重新选择，未发送配对凭据")
    try:
        key = unprotect(record["secret"])
    except Exception as e:
        raise ValueError("本机无法读取旧配对，请重新配对") from e
    client = Client(url, key)
    return info, client, client.json("/api/status", timeout=3)


def pair_device(info, key):
    from .core import Client
    url = info["url"]
    result = Client(url, "").json("/api/pair", {
        "name": safe_label(socket.gethostname()), "host": info["id"], "digest": fingerprint(key)
    }, timeout=80)
    if not result.get("paired") or result.get("host") != info["id"]:
        raise ValueError("主机未确认此次配对")
    client = Client(url, key)
    status = client.json("/api/status", timeout=3)
    return info, client, status


class Announcement:
    def __init__(self, ip, port, identity):
        from zeroconf import Zeroconf, IPVersion, ServiceInfo
        self.info = ServiceInfo(SERVICE, f"DR-{identity[:12]}.{SERVICE}",
                                addresses=[socket.inet_aton(ip)], port=port,
                                properties={"id": identity, "version": VERSION},
                                server=f"dr-{identity[:8]}.local.")
        self.zc = Zeroconf(interfaces=[ip], ip_version=IPVersion.V4Only)
        try:
            self.zc.register_service(self.info, allow_name_change=True)
        except Exception:
            self.zc.close()
            raise

    def close(self):
        try:
            self.zc.unregister_service(self.info)
        finally:
            self.zc.close()


def discover(addresses, direct="", seconds=2.1):
    """Browse only DualRender DNS-SD advertisements on selected local interfaces."""
    from zeroconf import Zeroconf, IPVersion, ServiceBrowser
    interfaces = [x for x in addresses if local_address(x)]
    found = {}
    warnings = []
    if direct:
        try:
            candidate = identify(direct, 1.2)
            found[candidate["id"]] = candidate
        except Exception as e:
            warnings.append(diagnose(e))
    if not interfaces:
        return list(found.values()), warnings or ["未检测到已连接的局域网网卡。"]
    names = set()
    lock = threading.Lock()

    class Listener:
        def add_service(self, zc, type_, name):
            with lock:
                names.add(name)

        update_service = add_service

        def remove_service(self, zc, type_, name):
            with lock:
                names.discard(name)

    zc = None
    try:
        zc = Zeroconf(interfaces=interfaces, ip_version=IPVersion.V4Only)
        browser = ServiceBrowser(zc, SERVICE, listener=Listener())
        try:
            time.sleep(seconds)
            with lock:
                visible = sorted(names)[:12]
            for name in visible:
                service = zc.get_service_info(SERVICE, name, timeout=650)
                if not service:
                    continue
                for ip in service.parsed_addresses(IPVersion.V4Only):
                    if not local_address(ip) or (ip in interfaces and not ip.startswith("127.")):
                        continue
                    try:
                        peer = identify(service_url(ip, service.port), 1)
                        if service.properties.get(b"id") == peer["id"].encode():
                            found[peer["id"]] = peer
                    except Exception as e:
                        warnings.append(diagnose(e))
        finally:
            browser.cancel()
    except Exception as e:
        warnings.append("自动发现不可用，可手填地址。" + diagnose(e))
    finally:
        if zc:
            zc.close()
    return list(found.values()), warnings

def reconnect(record, addresses, direct=""):
    try:
        return connect_saved(record, record["url"])
    except Exception as original:
        peers, _ = discover(addresses, direct)
        for peer in peers:
            if peer["id"] == record["id"] and peer["url"] != record["url"]:
                return connect_saved(record, peer["url"])
        raise original


def self_test():
    """Exercise the packaged discovery and DPAPI modules on loopback only."""
    import tempfile
    from .core import Coordinator, start_server
    with tempfile.TemporaryDirectory() as tmp:
        co = Coordinator(tmp)
        srv = start_server(co, "127.0.0.1", 0)
        try:
            ad = Announcement("127.0.0.1", srv.server_port, co.pairing.identity)
            try:
                peers, notes = discover(["127.0.0.1"])
                info = next((p for p in peers if p["id"] == co.pairing.identity), None)
                if not info:
                    raise RuntimeError("Loopback discovery failed: " + str(notes))
                key = "dr2-" + secrets.token_hex(32)
                co.pairing.callback = lambda req: req[0].resolve(req[-1], True)
                pair_device(info, key)
                saved = {"id": info["id"], "secret": protect(key)}
                _, client, state = connect_saved(saved, info["url"])
                from .diagnostics import transfer_test
                if not transfer_test(client)["sha256_ok"]:
                    raise RuntimeError("File verification failed")
                state = client.json("/api/status")
                if state["workers"] or state["mode"] != "none":
                    raise RuntimeError("Unexpected task state")
                co.pairing.forget_all()
                if co.pairing.trusted(key):
                    raise RuntimeError("Revocation failed")
            finally:
                ad.close()
        finally:
            srv.shutdown()
            srv.server_close()
