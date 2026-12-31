"""Optional, per-process Windows Firewall rule. No persistent policy changes."""
import base64, os, secrets, subprocess, sys
from pathlib import Path
from .delivery import tr

def encoded(script):
    return base64.b64encode(script.encode('utf-16le')).decode('ascii')

def quote(value):
    return "'"+str(value).replace("'","''")+"'"

def open_session(ip,port):
    # The elevated helper has a fixed lifetime and never reads commands from the client.
    import win32event, win32api
    nonce=secrets.token_hex(16)
    name='DualRender-'+nonce
    ready=win32event.CreateEvent(None,True,False,'Local\\'+name+'-ready')
    stop=win32event.CreateEvent(None,True,False,'Local\\'+name+'-stop')
    script=f"""
$ErrorActionPreference='Stop'
$owner=Get-Process -Id {os.getpid()} -ErrorAction Stop
$stop=[Threading.EventWaitHandle]::OpenExisting('Local\\{name}-stop')
$ready=[Threading.EventWaitHandle]::OpenExisting('Local\\{name}-ready')
$ip={quote(ip)}
$nic=@(Get-NetIPAddress -IPAddress $ip -AddressFamily IPv4)
if ($nic.Count -ne 1) {{throw 'Adapter is ambiguous'}}
$rule=$null
try {{
 $rule=New-NetFirewallRule -Name '{name}' -DisplayName 'DualRender LAN TCP {port}' -Direction Inbound -Action Allow -Protocol TCP -LocalPort {port} -LocalAddress $ip -RemoteAddress LocalSubnet -InterfaceAlias $nic[0].InterfaceAlias -Program {quote(Path(sys.executable).resolve())} -Profile Any -PolicyStore ActiveStore
 $check=Get-NetFirewallRule -Name '{name}' -PolicyStore ActiveStore
 if ($check.Enabled -ne 'True' -or $check.Action -ne 'Allow') {{ throw 'Rule inactive' }}
 [void]$ready.Set()
 while (-not $owner.HasExited -and -not $stop.WaitOne(1000)) {{}}
}} finally {{
 if($rule) {{ Remove-NetFirewallRule -Name '{name}' -PolicyStore ActiveStore }}
}}
"""
    exe=str(Path(os.environ['SystemRoot'])/'System32/WindowsPowerShell/v1.0/powershell.exe')
    launcher="$ErrorActionPreference='Stop'; $p=Start-Process -FilePath "+quote(exe)+" -Verb RunAs -WindowStyle Hidden -ArgumentList '-NoProfile -NonInteractive -EncodedCommand "+encoded(script)+"' -PassThru -Wait;exit $p.ExitCode"
    proc=subprocess.Popen([exe,'-NoProfile','-NonInteractive','-Command',launcher],
        creationflags=subprocess.CREATE_NO_WINDOW,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)
    class Session:
        def close(self):
            win32event.SetEvent(stop)
            try:proc.wait(5)
            except subprocess.TimeoutExpired:pass
    session=Session()
    for _ in range(360):
        if win32event.WaitForSingleObject(ready,250)==0 and proc.poll() is None:return session
        if proc.poll() is not None:break
    session.close()
    raise OSError(tr('Windows did not confirm the temporary rule. Retry or use existing rules.',
                     'Windows 未确认临时规则。请重新部署，或使用已有规则。'))

