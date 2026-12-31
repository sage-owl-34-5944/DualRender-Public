"""Read-only Ethernet detection and short-lived deployment for the project wizard."""
import json
import socket
import subprocess
import time
from tkinter import messagebox, simpledialog
from . import bootstrap
from .delivery import tr
from .tasks import background

# Same physical media predicate as DirectLink.ps1, including Windows link-local addresses.
SCAN = r"""
[Console]::OutputEncoding=[System.Text.Encoding]::UTF8
$ErrorActionPreference='Stop'
$result=@(foreach($nic in Get-NetAdapter -Physical){
 if($nic.Status -ne 'Up' -or ($nic.MediaType -ne '802.3' -and $nic.NdisPhysicalMedium -ne 14)){continue}
 $idx=$nic.ifIndex
 $v4=Get-NetIPInterface -InterfaceIndex $idx -AddressFamily IPv4 -ErrorAction SilentlyContinue
 $ips=@(Get-NetIPAddress -InterfaceIndex $idx -AddressFamily IPv4 -ErrorAction SilentlyContinue |
   Where-Object {$_.AddressState -eq 'Preferred' -and !$_.SkipAsSource} |
   ForEach-Object {$_.IPAddress})
 [pscustomobject]@{name=$nic.Name; index=$idx; auto=($v4.Dhcp -eq 'Enabled'); ips=$ips}
})
ConvertTo-Json -InputObject $result -Compress
"""

def scan():
    proc = subprocess.run(['powershell.exe','-NoProfile','-NonInteractive','-Command',SCAN],
                          encoding='utf8',capture_output=True,timeout=12,
                          creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0))
    if proc.returncode:
        raise OSError(tr('Windows could not read Ethernet details. Select an adapter and start the host manually.',
                         'Windows 无法读取有线网卡。请手选网卡，启动主机后再点部署。'))
    return json.loads(proc.stdout.lstrip('\ufeff'))

def candidates(rows):
    return [(r['name'],ip,'APIPA' if ip.startswith('169.254.') else 'DHCP' if r['auto'] else tr('Static','固定地址'))
            for r in rows for ip in r['ips'] if bootstrap.local(ip)]

def reason(rows):
    if not rows:
        return tr('No live Ethernet link. Check the cable and both port lights. For a router select the adapter and start the host first.',
                  '未发现已连接的有线网卡。请检查两端网线和网口灯。使用路由器时可手选网卡并先启动主机。')
    if not any(r['auto'] for r in rows):
        return tr('No usable private IPv4. Check the static address or IPv4 binding on this Ethernet adapter.',
                  '当前以太网没有可用私有地址，请检查固定地址或是否启用 IPv4。')
    return tr('No usable address yet. Check automatic IPv4 and link-local policy on both Ethernet ports.',
              '尚无可用地址。请检查两端以太网是否自动获取 IPv4、系统是否允许链路本地地址。')

def rule_name(port):
    return 'DualRender-Deploy-TCP'+str(int(port))

def _ps_quote(value):
    return "'"+str(value).replace("'","''")+"'"

def allow_inbound(ip,port,nic=''):
    from .firewall import open_session
    if not bootstrap.local(ip) or not 1<=int(port)<=65535:raise ValueError('Invalid LAN address or port')
    return open_session(ip,int(port))

def alias_for(server,ip,port):
    name = server.rstrip('.').lower()
    if not name.endswith('.local'):
        return ''
    try:
        found = {a[4][0] for a in socket.getaddrinfo(name,port,socket.AF_INET,socket.SOCK_STREAM)}
        return f'http://{name}:{port}' if found=={ip} else ''
    except OSError:
        return ''

class Deployment:
    def __init__(self,wizard):
        self.w = wizard
        self.app = wizard.app
        self.offer = None
        self.generation = 0
        self.scanning = self.asking = False
        self.label = ''

    def cancel(self):
        self.generation += 1
        self.scanning = False
        if self.offer and self.app.c and getattr(self.app.c,'offer',None) is self.offer:
            bootstrap.revoke(self.app.c)
        self.offer = None
        for field in (self.w.url,self.w.backup,self.w.join_code):
            field.set('')
        self.w.deploy_note.set('')

    def copy(self,field):
        if field.get():
            self.w.clipboard_clear()
            self.w.clipboard_append(field.get())

    def start(self):
        a = self.app
        if a.closing or a.busy or a.starting or a.link_busy or self.scanning or self.asking or self.w.loading:
            return
        self.cancel()
        if a.server:
            self.label = tr('Existing host interface','已启动的主机网卡')
            return self.open()
        self.scanning = True
        self.deadline = time.monotonic()+75
        self.w.deploy_note.set(tr('Looking for wired Ethernet…','正在检测有线网卡…'))
        self.detect(self.generation)

    def detect(self,g):
        if g!=self.generation:
            return
        def result(rows,error):
            if g!=self.generation:
                return
            self.scanning = False
            if error:
                return self.w.deploy_note.set(str(error)[:200])
            opts = candidates(rows)
            if not opts:
                left = int(self.deadline-time.monotonic())
                if left<=0:
                    return self.w.deploy_note.set(reason(rows))
                self.w.deploy_note.set(tr('Waiting for Ethernet / IPv4','等待网线连接及 IPv4 地址')+f' ({left}s)  '+reason(rows))
                self.scanning = True
                return self.w.after(2500,lambda:self.detect(g))
            idx = 1
            if len(opts)>1 or len(rows)>1 or opts[0][2] not in ('APIPA','DHCP'):
                prompt = tr('Choose the trusted Ethernet link by number. No addresses will be changed.',
                            '请输入可信网线对应的序号。已有固定地址时请确认两端同网段。不会改动地址。')
                idx = simpledialog.askinteger('DualRender',prompt+'\n'+'\n'.join(
                    f'{i}.  {name}   {ip}   {kind}' for i,(name,ip,kind) in enumerate(opts,1)),
                    minvalue=1,maxvalue=len(opts),parent=self.w)
            if not idx or g!=self.generation:
                return self.cancel()
            a = self.app
            if a.server or a.starting or a.link_busy or a.busy or a.closing:
                return self.w.deploy_note.set(tr('Host state changed. Try again.','主机状态已改变，请重新部署。'))
            name,ip,kind = opts[idx-1]
            self.label = f'{name} · {kind} · {ip}'
            self.scanning = True
            self.w.deploy_note.set(self.label+'   '+tr('Starting host…','正在启动主机…'))
            if not self.confirm(ip):return self.cancel()
            a._set_bind_ip(ip)
            a.host_start()
            self.started(g,ip)
        background(self.w,scan,result)

    def started(self,g,ip):
        if g!=self.generation:
            return
        if self.app.starting:
            return self.w.after(200,lambda:self.started(g,ip))
        self.scanning = False
        if not self.app.server or self.app.server.server_address[0]!=ip:
            return self.w.deploy_note.set(tr('Could not bind. Check the selected adapter, workspace and port.',
                                             '启动失败，请检查网卡、工作目录和端口占用。'))
        self.open(confirmed=True)

    def confirm(self,ip):
        return messagebox.askyesno('DualRender',tr(
            'Host on this LAN address? Only the selected adapter is used. IP settings stay unchanged.',
            '在此地址启动局域网主机？只使用选定网卡，不会改动 IP。')+'\n'+ip,parent=self.w,default='no')

    def open(self,confirmed=False):
        a=self.app
        ip,port=a.server.server_address
        if not confirmed and not self.confirm(ip):return
        if not bootstrap.worker_file().is_file():
            return self.w.deploy_note.set(tr('Worker executable missing. Extract the complete archive.','缺少副机程序，请完整解压安装包。'))
        if getattr(a,'firewall_session',None):return self.ready()
        if not messagebox.askyesno('DualRender',tr(
            'Temporarily allow local subnet access through Windows Firewall? Choose No to use your existing rules. The rule ends with the host.',
            '允许本地子网临时通过 Windows 防火墙？主机退出时撤销。选“否”沿用现有规则。')+f'\n{ip}   TCP {port}',parent=self.w,default='no'):
            return self.ready()
        generation=self.generation
        self.scanning=True
        a.link_busy=True
        self.w.deploy_note.set(tr('Waiting for Windows…','等待 Windows 授权…'))
        def finished(session,error):
            self.scanning=False
            a.link_busy=False
            if error:return self.w.deploy_note.set(str(error)[:220])
            a.firewall_session=session
            if generation!=self.generation:
                if hasattr(session,'close'):session.close()
                a.firewall_session=None
                return
            self.ready()
        background(self.w,lambda:allow_inbound(ip,port),finished)

    def ready(self):
        try:
            offer=self.offer=bootstrap.enable(self.app)
        except Exception as exc:
            return self.w.deploy_note.set(str(exc))
        self.w.network_requested=True
        if hasattr(self.w,'verified'):self.w.verified=None
        self.app.c.only_node=None
        self.w.url.set(offer.url)
        self.w.backup.set(offer.url)
        self.w.join_code.set(offer.code)
        self.w.deploy_note.set((self.label or offer.ip)+'  ·  '+tr(
            'On the other PC open the address, enter the code, run Worker, then click Join.',
            '请在副机打开上面的地址，输入加入码，运行 Worker，再点接单。'))
        self.resolve(offer,0)

    def resolve(self,offer,i):
        if self.offer is not offer or not offer.live():
            return
        ad = getattr(self.app,'_announce',None)
        if not ad:
            if i<15:
                self.w.after(500,lambda:self.resolve(offer,i+1))
            return
        def done(alias,error):
            if alias and self.offer is offer and offer.live():
                offer.alias = alias
                self.w.backup.set(offer.url)
                self.w.url.set(alias)
        background(self.w,lambda:alias_for(ad.info.server,offer.ip,offer.port),done)

    def tick(self):
        o = self.offer
        if not o or self.asking:
            return
        if not o.live():
            state = o.state
            self.cancel()
            self.w.deploy_note.set({
                'locked':tr('Five incorrect attempts. Deploy again.','加入码错五次，已锁定。请重新部署。'),
                'used':tr('Download authorized. Run Worker, compare the device code and join.','已授权一次下载。副机运行 Worker，核对设备配对码并接单。'),
                'denied':tr('Declined. Deploy again if needed.','已拒绝，如需下载请重新部署。')
                }.get(state,tr('Expired. Deploy again.','已过期，请重新部署。')))
        elif o.state=='waiting':
            self.asking = True
            try:
                o.approve(messagebox.askyesno('DualRender Worker',o.peer+'\n'+tr(
                    'Allow one Worker download? This does not pair the device. Verify the new code when Worker starts.',
                    '允许这台电脑下载一次 Worker？这次仅批准下载，运行 Worker 后请另核对设备配对码。'),
                    parent=self.w,default='no'))
            finally:
                self.asking = False
        else:
            self.w.join_code.set(f'{o.code}   {max(0,int(o.until-time.monotonic()))}s')
