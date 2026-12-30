param(
    [ValidateSet('Auto','Host','Worker','Restore')][string]$Role='Auto',
    [ValidateRange(1,65535)][int]$Port=8765,
    [switch]$Yes,
    [switch]$Multi,
    [string]$ResultFile=''
)
# DualRender: Windows Ethernet direct-link setup
# Auto: detect host or worker (recommended; run Setup-DirectLink.cmd)
# Host: force this PC to host (192.168.x.1)
# Worker: force this PC to worker (192.168.x.2)
# Restore: restore settings saved before setup
# -Multi: switch-based network (3+ PCs); host rule allows the local /24.
# Workers choose a free address in .2-.20. Not required for a direct two-PC cable.
# Only change the chosen Ethernet adapter (IPv4 plus one scoped inbound host rule).
# Do not change Wi-Fi, VPN, DNS, gateway, other adapters or disable the firewall.
$ErrorActionPreference='Stop'
$AppName='DualRender'
$Host.UI.RawUI.WindowTitle="$AppName · Set up direct link"
$LegacyDir=Join-Path $env:LOCALAPPDATA $AppName
$StateDir=$LegacyDir
if ($StateDir -match '^C:') {
    $fixed=@([IO.DriveInfo]::GetDrives() | Where-Object { $_.DriveType -eq 'Fixed' -and $_.Name -notmatch '^C:' -and $_.IsReady } | Sort-Object Name)
    if(-not $fixed.Count){throw 'No fixed non-C data drive is available.'}
    $choices=@($fixed | ForEach-Object { Join-Path $_.Name ($AppName+' Data\'+$env:USERNAME) })
    $StateDir=$choices[0]
    foreach($choice in $choices){ if(Test-Path -LiteralPath $choice -PathType Container){$StateDir=$choice; break} }
}
$StatePath=Join-Path $StateDir 'direct-link-backup.json'
$Previous=Join-Path $LegacyDir 'direct-link-backup.json'
if(!(Test-Path -LiteralPath $StatePath) -and (Test-Path -LiteralPath $Previous)){$StatePath=$Previous}
$LogDir=Join-Path $StateDir 'logs'
$Subnets=@('192.168.50','192.168.51','192.168.52')
$script:LogFile=$null

function Write-Log([string]$m){
    if($script:LogFile){
        try{ Add-Content -LiteralPath $script:LogFile -Value ("{0} {1}" -f (Get-Date -Format 'HH:mm:ss'),$m) -Encoding UTF8 }catch{}
    }
}
function Say([string]$m,[string]$Color='Gray'){ Write-Host $m -ForegroundColor $Color; Write-Log $m }
function Pause-End{ if($linkLock){ $linkLock.Dispose() }; if(-not $Yes){ Read-Host 'Press Enter to close' | Out-Null } }
function Get-WiredAdapters{
    @(Get-NetAdapter -Physical -ErrorAction SilentlyContinue | Where-Object { $_.Status -eq 'Up' -and ($_.MediaType -eq '802.3' -or $_.NdisPhysicalMedium -eq 14) })
}
function Get-NicIPv4([int]$Index){
    @(Get-NetIPAddress -InterfaceIndex $Index -AddressFamily IPv4 -ErrorAction SilentlyContinue | Where-Object { $_.IPAddress -notlike '169.254.*' })
}
function Test-SubnetFree([string]$Net,[int]$ExcludeIndex){
    $other=@(Get-NetIPAddress -AddressFamily IPv4 -ErrorAction SilentlyContinue | Where-Object { $_.InterfaceIndex -ne $ExcludeIndex -and $_.IPAddress -like "$Net.*" })
    if($other.Count -gt 0){ return $false }
    $routes=@(Get-NetRoute -AddressFamily IPv4 -DestinationPrefix "$Net.0/24" -ErrorAction SilentlyContinue | Where-Object { $_.InterfaceIndex -ne $ExcludeIndex -and $_.NextHop -ne '0.0.0.0' })
    return ($routes.Count -eq 0)
}
function Add-StaticIP([int]$Index,[string]$IP){
    New-NetIPAddress -InterfaceIndex $Index -IPAddress $IP -PrefixLength 24 -AddressFamily IPv4 -ErrorAction Stop | Out-Null
}
function Get-LinkAddress([int]$Index,[string]$IP,[string]$Store){
    # Search the entire storage and filter it through an interface to distinguish between  The address does not exist  and  The query fails  .
    try{
        Get-NetIPAddress -PolicyStore $Store -ErrorAction Stop |
            Where-Object { $_.InterfaceIndex -eq $Index -and $_.IPAddress -eq $IP }
    }catch{
        if($_.CategoryInfo.Category -ne 'ObjectNotFound'){ throw }
    }
}
function Remove-StaticIP([int]$Index,[string]$IP){
    foreach($store in 'PersistentStore','ActiveStore'){
        if(@(Get-LinkAddress $Index $IP $store).Count){
            Remove-NetIPAddress -InterfaceIndex $Index -IPAddress $IP -AddressFamily IPv4 -PolicyStore $store -Confirm:$false -ErrorAction Stop
        }
    }
    foreach($store in 'ActiveStore','PersistentStore'){
        if(@(Get-LinkAddress $Index $IP $store).Count){ throw "Direct-link IP $IP still exists in $store" }
    }
}
function Get-AddressState([int]$Index,[string]$IP){
    $a=Get-NetIPAddress -InterfaceIndex $Index -AddressFamily IPv4 -IPAddress $IP -ErrorAction SilentlyContinue | Select-Object -First 1
    if(-not $a){ return 'Missing' }
    return [string]$a.AddressState
}
function Wait-AddressState([int]$Index,[string]$IP,[int]$Seconds=12){
    # Repeat Address Test (Pilot)DAD): The preferred status requires two consecutive confirmations; Duplicate Means that the opposite end has taken over the address
    $deadline=(Get-Date).AddSeconds($Seconds)
    while((Get-Date) -lt $deadline){
        $st=Get-AddressState $Index $IP
        if($st -eq 'Preferred'){
            Start-Sleep -Milliseconds 500
            if((Get-AddressState $Index $IP) -eq 'Preferred'){ return 'Preferred' }
        } elseif($st -eq 'Duplicate' -or $st -eq 'Invalid'){
            return $st
        } elseif($st -eq 'Missing'){
            Start-Sleep -Milliseconds 150
        } else {
            Start-Sleep -Milliseconds 300
        }
    }
    return (Get-AddressState $Index $IP)
}
function Try-TakeIP([int]$Index,[string]$IP,[int]$Seconds=12){
    foreach($store in 'ActiveStore','PersistentStore'){
        if(@(Get-LinkAddress $Index $IP $store).Count){ return 'InUse' }
    }
    # Only one test address is held each time.
    $script:backup.IP=$IP
    $script:backup.Added=$true
    Save-State $script:backup
    try{ Add-StaticIP $Index $IP }
    catch{
        # A competing local process may have claimed the same IP after our pre-check.
        if($_.CategoryInfo.Category -eq 'ResourceExists'){
            $script:backup.Added=$false
            Save-State $script:backup
        }
        throw
    }
    $st=Wait-AddressState $Index $IP $Seconds
    if($st -ne 'Preferred'){
        Remove-StaticIP $Index $IP
        if($st -ne 'Duplicate'){ throw "Address $IP detection incomplete ($st). Check the cable and retry." }
    }
    return $st
}
function Try-TakeWorkerIP([int]$Index,[string]$Subnet,[int]$Seconds=12){
    # Multi-engineer (switcher) scene: try in turn .2 … .20, Returns first successfully occupied address (reserved); both failed to return empty
    for($oct=2;$oct -le 20;$oct++){
        $cand="$Subnet.$oct"
        $st=Try-TakeIP $Index $cand $Seconds
        Write-Log ("Worker slot {0}: {1}" -f $cand,$st)
        if($st -eq 'Preferred'){ return $cand }
    }
    return $null
}
function Get-NeighborMac([int]$Index,[string]$IP){
    try{
        $n=Get-NetNeighbor -InterfaceIndex $Index -IPAddress $IP -ErrorAction SilentlyContinue | Select-Object -First 1
        if($n -and $n.LinkLayerAddress -and $n.State -ne 'Incomplete' -and $n.State -ne 'Unreachable' -and $n.LinkLayerAddress -notmatch '^(00-00-00-00-00-00)?$'){ return [string]$n.LinkLayerAddress }
    }catch{}
    return $null
}
function Test-PeerOnWire([int]$Index,[string]$IP){
    # The anti-fire wall may be shielded. ICMP, But as long as theres an end-to-end response on the same line, ARP, We can confirm it from the neighbors watch.
    try{ Remove-NetNeighbor -InterfaceIndex $Index -IPAddress $IP -Confirm:$false -ErrorAction SilentlyContinue }catch{}
    try{ $p=New-Object System.Net.NetworkInformation.Ping; $null=$p.Send($IP,600); $p.Dispose() }catch{}
    Start-Sleep -Milliseconds 300
    return [bool](Get-NeighborMac $Index $IP)
}
function Test-PortOpen([string]$IP,[int]$Port,[int]$TimeoutMs=1000){
    $c=New-Object System.Net.Sockets.TcpClient
    try{
        $iar=$c.BeginConnect($IP,$Port,$null,$null)
        if($iar.AsyncWaitHandle.WaitOne($TimeoutMs,$false)){ $c.EndConnect($iar); return $true }
        return $false
    }catch{ return $false } finally { try{ $c.Close() }catch{} }
}
function Get-RuleName([int]$P){ return "DualRender-DirectCable-TCP$P" }
function Get-LinkRule([string]$Name){
    try { Get-NetFirewallRule -Name $Name -ErrorAction Stop }
    catch {
        if($_.CategoryInfo.Category -ne 'ObjectNotFound'){ throw }
    }
}
function Remove-Rule([string]$Name){
    if(Get-LinkRule $Name){
        Remove-NetFirewallRule -Name $Name -ErrorAction Stop
        if(Get-LinkRule $Name){ throw "Firewall rule $Name still exists" }
    }
}
function Read-State{
    if(-not (Test-Path -LiteralPath $StatePath)){ return $null }
    $old=Get-Content -LiteralPath $StatePath -Raw -Encoding UTF8 -ErrorAction Stop | ConvertFrom-Json -ErrorAction Stop
    if(-not $old.Guid -or $old.DhcpBefore -notin 'Enabled','Disabled' -or
       ($old.Added -and $old.IP -notmatch '^192\.168\.5[012]\.([1-9]|1[0-9]|20)$') -or
       ($old.RuleCreated -and $old.RuleName -ne (Get-RuleName ([int]$old.Port)))){
        throw "Incomplete direct-link backup. The file was retained. Check $StatePath"
    }
    return $old
}
function Save-State($Obj){
    $tmp=$StatePath+'.'+[guid]::NewGuid().ToString('N')+'.tmp'
    try{
        $Obj | ConvertTo-Json -Depth 4 | Set-Content -LiteralPath $tmp -Encoding UTF8 -ErrorAction Stop
        if([IO.File]::Exists($StatePath)){
            [IO.File]::Replace($tmp,$StatePath,[NullString]::Value)
        } else { [IO.File]::Move($tmp,$StatePath) }
    }finally{
        if([IO.File]::Exists($tmp)){ [IO.File]::Delete($tmp) }
    }
}
function Set-Result([string]$Status,[string]$Message='',[string]$Action='',[string]$RRole='',[string]$RIp='',[string]$RPeer=''){
    # Optional: to write the results of this implementation JSON, A double replica..exe The One Key Set Network / Restore Networks Read
    if(-not $ResultFile){ return }
    try{
        $rr=$RRole; if(-not $rr){ $rr=[string]$finalRole }
        $ri=$RIp; if(-not $ri){ $ri=[string]$ip }
        $rp=$RPeer; if(-not $rp){ $rp=[string]$peerIp }
        $o=[ordered]@{ Status=$Status; Message=$Message; Action=$Action; Role=$rr; IP=$ri; PeerIp=$rp; Port=$Port; Time=(Get-Date).ToString('s') }
        $o | ConvertTo-Json | Set-Content -LiteralPath $ResultFile -Encoding UTF8
    }catch{}
}
function Undo-Link($Old){
    $errors=@()
    if($Old.RuleCreated -and $Old.RuleName){
        try{ Remove-Rule ([string]$Old.RuleName) }
        catch{ $errors+="Failed to remove firewall rule: $($_.Exception.Message)" }
    }
    $found=@(Get-NetAdapter -IncludeHidden -ErrorAction Stop | Where-Object {
        $Old.Guid -and ([string]$_.InterfaceGuid).Trim('{}') -eq ([string]$Old.Guid).Trim('{}')
    })
    if($found.Count -ne 1 -or [int]$found[0].ifIndex -le 0){
        $errors+='Original network adapter is missing or unrecognized. Reconnect it and restore the network.'
    }else{
        $idx=[int]$found[0].ifIndex
        if($Old.Added){
            try{ Remove-StaticIP $idx ([string]$Old.IP) }
            catch{ $errors+="Failed to remove address: $($_.Exception.Message)" }
        }
        try{
            $desired=[string]$Old.DhcpBefore
            if($desired -notin 'Enabled','Disabled'){ throw 'Backup lacks the original DHCP state' }
            $current=[string](Get-NetIPInterface -InterfaceIndex $idx -AddressFamily IPv4 -ErrorAction Stop).Dhcp
            if($current -ne $desired){
                Set-NetIPInterface -InterfaceIndex $idx -AddressFamily IPv4 -Dhcp $desired -ErrorAction Stop
            }
            $after=[string](Get-NetIPInterface -InterfaceIndex $idx -AddressFamily IPv4 -ErrorAction Stop).Dhcp
            if($after -ne $desired){ throw "Expected $desired, found $after" }
        } catch{ $errors+="Failed to restore DHCP: $($_.Exception.Message)" }
    }
    if($errors.Count){ throw (($errors -join '; ')+'. The direct-link backup was retained. Retry restoration.') }
    Remove-Item -LiteralPath $StatePath -ErrorAction Stop
}
function Invoke-Restore($Old){
    Say ("Direct-link backup: Role {0}, IP {1}, adapter {2}, port {3}" -f $Old.Role,$Old.IP,$Old.Alias,$Old.Port) 'Yellow'
    if(-not $Yes){
        $ans=Read-Host 'Restore the previous network settings? Enter Y to confirm, any other key to cancel'
        if($ans -notmatch '^[Yy]$'){ Say 'Canceled.'; return $false }
    }
    $Old | Add-Member -NotePropertyName Phase -NotePropertyValue 'Restoring' -Force
    Save-State $Old
    Undo-Link $Old
    return $true
}
function Select-LinkAddress([int]$Index,[string[]]$Nets,[string]$Requested){
    $first=$null
    if($Requested -ne 'Host'){
        # All candidate segments are detected before deciding whether to become hosts.
        foreach($net in $Nets){
            $candidate=Try-TakeWorkerIP $Index $net 12
            if(-not $candidate){ continue }
            if(Test-PeerOnWire $Index "$net.1"){
                return @{Role='Worker';Subnet=$net;IP=$candidate}
            }
            if(-not $first){ $first=$net }
            Remove-StaticIP $Index $candidate
        }
        if(-not $first){ throw 'No available worker address. Check the cable and number of computers.' }
        if($Requested -eq 'Worker'){
            $candidate=Try-TakeWorkerIP $Index $first 12
            if(-not $candidate){ throw 'Could not obtain a worker address. Retry.' }
            return @{Role='Worker';Subnet=$first;IP=$candidate}
        }
    } else { $first=$Nets[0] }
    $state=Try-TakeIP $Index "$first.1" 12
    if($state -eq 'Preferred'){ return @{Role='Host';Subnet=$first;IP="$first.1"} }
    if($Requested -eq 'Auto' -and $state -eq 'Duplicate'){
        # The competition for the same host address failed to review only the current segment and cannot jump to the next segment to create another host.
        Start-Sleep -Milliseconds (Get-Random -Minimum 400 -Maximum 1400)
        $candidate=Try-TakeWorkerIP $Index $first 12
        if($candidate -and (Test-PeerOnWire $Index "$first.1")){
            return @{Role='Worker';Subnet=$first;IP=$candidate}
        }
    }
    throw "Cannot confirm host role for $first.1 ($state). Set one computer as Host, then the others as Worker."
}

$principal=[Security.Principal.WindowsPrincipal]::new([Security.Principal.WindowsIdentity]::GetCurrent())
if(-not $principal.IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator)){
    $argLine='-NoProfile -ExecutionPolicy Bypass -File "{0}" -Role {1} -Port {2}' -f $PSCommandPath,$Role,$Port
    if($Yes){ $argLine += ' -Yes' }
    if($Multi){ $argLine += ' -Multi' }
    if($ResultFile){ $argLine += (' -ResultFile "{0}"' -f $ResultFile) }
    try{ Start-Process powershell.exe -Verb RunAs -ArgumentList $argLine | Out-Null; exit 0 }
    catch{ Set-Result 'denied' 'Administrator permission denied; nothing changed' ''; Write-Host 'Administrator permission denied; nothing changed.' -ForegroundColor Yellow; Pause-End; exit 1 }
}

try{
    New-Item -ItemType Directory -Path $StateDir -Force | Out-Null
    New-Item -ItemType Directory -Path $LogDir -Force | Out-Null
    $script:LogFile=Join-Path $LogDir ("directlink-{0}.log" -f (Get-Date -Format 'yyyyMMdd-HHmmss'))
    Write-Log ("Role={0} Port={1} Yes={2}" -f $Role,$Port,[bool]$Yes)

    $lockPath=Join-Path $StateDir 'direct-link.lock'
    try{ $linkLock=[IO.File]::Open($lockPath,'OpenOrCreate','ReadWrite','None') }
    catch{ throw 'Could not lock network setup. Wait for the other setup window to close and retry.' }
    $existing=Read-State
    if($Role -eq 'Restore'){
        if(-not $existing){ Say 'There are no direct-link settings that need to be restored.' 'Yellow'; Set-Result 'none' 'No direct-link settings to restore' 'restore'; Pause-End; exit 0 }
        $okRestore=Invoke-Restore $existing
        if($okRestore){
            Say 'Restored. Reconnects the original line when needed.' 'Green'
            Set-Result 'ok' 'Restored original network settings' 'restore' ([string]$existing.Role) ([string]$existing.IP) ([string]$existing.PeerIp)
        } else {
            Set-Result 'cancelled' 'Unrecovered' 'restore' ([string]$existing.Role) ([string]$existing.IP) ([string]$existing.PeerIp)
        }
        Pause-End; exit 0
    }
    if($existing){
        Say ("This machine has been equipped with a direct company:{0}, IP {1}" -f $existing.Role,$existing.IP) 'Yellow'
        $ans=''
        if(-not $Yes){ $ans=Read-Host 'Input R Immediately restore the original network setup and restart; exit directly' }
        if($ans -match '^[Rr]$'){
            $okRestore=Invoke-Restore $existing
            if($okRestore){
                Say 'Restored, please rerun the group web script.' 'Green'
                Set-Result 'ok' 'The original network setup has been restored and can be regrouped' 'restore' ([string]$existing.Role) ([string]$existing.IP) ([string]$existing.PeerIp)
            } else {
                Set-Result 'cancelled' 'Unrecovered' 'restore' ([string]$existing.Role) ([string]$existing.IP) ([string]$existing.PeerIp)
            }
        } else {
            Set-Result 'exists' ("This machine has a direct company configuration:{0} {1}" -f $existing.Role,$existing.IP) 'setup' ([string]$existing.Role) ([string]$existing.IP) ([string]$existing.PeerIp)
        }
        Pause-End; exit 0
    }

    $adapters=@(Get-WiredAdapters)
    if($adapters.Count -eq 0){ throw 'No connected physical Ethernet adapter. Connect the two PCs by cable; Wi-Fi and virtual adapters are excluded.' }
    if($adapters.Count -gt 1){
        Say 'Multiple connected physical network adapters found:'
        for($i=0;$i -lt $adapters.Count;$i++){ Write-Host ("  [{0}] {1} - {2}  ({3})" -f ($i+1),$adapters[$i].Name,$adapters[$i].InterfaceDescription,$adapters[$i].LinkSpeed) }
        $pick='1'
        if(-not $Yes){ $pick=Read-Host 'Enter the adapter number used exclusively for the direct PC-to-PC cable' }
        $n=0
        if(-not [int]::TryParse($pick,[ref]$n) -or $n -lt 1 -or $n -gt $adapters.Count){ throw 'Invalid adapter number.' }
        $nic=$adapters[$n-1]
    } else { $nic=$adapters[0] }

    $free=@($Subnets | Where-Object { Test-SubnetFree $_ ([int]$nic.ifIndex) })
    if($free.Count -eq 0){ throw 'All candidate subnets (192.168.50.0/24, 192.168.51.0/24, 192.168.52.0/24) are in use. Disconnect conflicting adapters first.' }
    $dhcpBefore=[string](Get-NetIPInterface -InterfaceIndex $nic.ifIndex -AddressFamily IPv4 -ErrorAction Stop).Dhcp
    if(-not $nic.InterfaceGuid -or $dhcpBefore -notin 'Enabled','Disabled'){ throw 'Incomplete adapter details; no settings changed' }
    $currentBefore=@(Get-NicIPv4 ([int]$nic.ifIndex) | ForEach-Object { "$($_.IPAddress)/$($_.PrefixLength)" })
    $previewRole='Automatic role detection (check the peer first; become host only if no peer exists)'
    if($Role -eq 'Host'){ $previewRole="Host $($free[0]).1" }
    elseif($Role -eq 'Worker'){ $previewRole="Worker $($free[0]).2 (follows host on subnet 51 or 52 if necessary)" }
    Say ("Adapter: {0} ({1})  Link: {2}" -f $nic.Name,$nic.InterfaceDescription,$nic.LinkSpeed) 'Cyan'
    $curText=if($currentBefore.Count -gt 0){ $currentBefore -join ', ' } else { 'None' }
    Say ("Current IPv4: {0}  DHCP: {1}" -f $curText,$dhcpBefore)
    Say ("Plan: {0}; port {1}; candidate subnets: {2}{3}" -f $previewRole,$Port,($free -join ', '),$(if($Multi){'; multi-node mode: host firewall permits its /24, workers use free .2-.20 addresses'}else{''}))
    Say 'Only the selected physical Ethernet adapter will change. No changes to Wi-Fi, VPN, DNS, gateway, other adapters or firewall protection.'
    if(-not $Yes){
        $ans=Read-Host 'Confirm the two PCs are directly connected by cable. Enter Y to proceed, any other key to cancel'
        if($ans -notmatch '^[Yy]$'){ Say 'Canceled; no settings changed.'; Set-Result 'cancelled' 'Canceled; no settings changed' 'setup'; Pause-End; exit 0 }
    }

    $ruleName=Get-RuleName $Port
    $script:backup=[ordered]@{
        Version=3; ManagedByApp=[bool]$ResultFile; Phase='Preparing'; Created=(Get-Date).ToString('s'); Role=$Role; IP=''; Prefix=24; Subnet=''; PeerIp=''; Port=$Port; Multi=[bool]$Multi
        Guid=[string]$nic.InterfaceGuid; Alias=[string]$nic.Name; IfIndex=[int]$nic.ifIndex
        DhcpBefore=$dhcpBefore; Added=$false; RuleName=$ruleName; RuleCreated=$false
    }
    Save-State $script:backup
    try{
        Start-Sleep -Milliseconds (Get-Random -Minimum 150 -Maximum 900)
        $selected=Select-LinkAddress ([int]$nic.ifIndex) $free $Role
        $finalRole=$selected.Role; $subnet=$selected.Subnet; $ip=$selected.IP
        $peerIp=if($finalRole -eq 'Host'){ "$subnet.2" } else { "$subnet.1" }
        $ruleRemote=$peerIp
        $script:backup.Role=$finalRole
        $script:backup.Subnet=$subnet
        $script:backup.PeerIp=$peerIp
        if($finalRole -eq 'Host'){
            if($Multi){ $ruleRemote="$subnet.0/24" }
            if(Get-LinkRule $ruleName){ throw "Firewall rule $ruleName already exists; not overwritten" }
            $script:backup.RuleCreated=$true
            Save-State $script:backup
            New-NetFirewallRule -Name $ruleName -DisplayName ("{0} Direct render TCP {1}" -f $AppName,$Port) -Direction Inbound -Action Allow -Protocol TCP -LocalPort $Port -LocalAddress $ip -RemoteAddress $ruleRemote -InterfaceAlias $nic.Name -Profile Any -ErrorAction Stop | Out-Null
            if(-not (Get-LinkRule $ruleName)){ throw 'Firewall rule verification failed' }
        }
        if((Get-AddressState ([int]$nic.ifIndex) $ip) -ne 'Preferred'){ throw 'Direct-link IP verification failed' }
        $script:backup.Phase='Active'
        Save-State $script:backup
    } catch {
        $msg=$_.Exception.Message
        try{ Undo-Link ([pscustomobject]$script:backup) }
        catch{ throw "Network setup failed: $msg. Rollback incomplete: $($_.Exception.Message)" }
        throw "Network setup failed and was rolled back: $msg"
    }
    $roleText=if($finalRole -eq 'Host'){ 'Host' } else { 'Worker' }
    Say ("Direct-link address active: {0}/24  Role: {1}  Peer: {2}" -f $ip,$roleText,$peerIp) 'Cyan'
    if($finalRole -eq 'Host' -and $ruleRemote -eq "$subnet.0/24"){ Say ("Multi-node: host allows TCP {1} on {0}.0/24; other PCs run Setup-MultiNode.cmd to select a free {0}.2 through {0}.20 address." -f $subnet,$Port) 'Cyan' }
    $peerAlive=Test-PeerOnWire ([int]$nic.ifIndex) $peerIp
    if($finalRole -eq 'Host'){
        if($peerAlive){ Say ("Connectivity check: peer {0} online (adapter detected on the cable)." -f $peerIp) 'Green' }
        else{ Say ("Connectivity check: peer {0} not yet online. This is normal if the worker has not configured the link." -f $peerIp) 'Yellow' }
        Say ("Done. Open {0}, bind {1}, port {2}, start host and copy pairing details." -f $AppName,$ip,$Port) 'Green'
    } else {
        if($peerAlive){
            if(Test-PortOpen $peerIp $Port){ Say ("Connectivity check: host {0} is online; TCP {1} is reachable." -f $peerIp,$Port) 'Green' }
            else{ Say ("Connectivity check: host {0} online, but TCP {1} not listening. Open {2} on host and click Start host." -f $peerIp,$Port,$AppName) 'Yellow' }
        } else {
            Say ("Connectivity check: host {0} not found. If not configured, run Setup-DirectLink.cmd on the host first." -f $peerIp) 'Yellow'
        }
        Say ("Done. Open {0} on worker, connect to http://{1}:{2}, paste pairing details and join rendering." -f $AppName,$peerIp,$Port) 'Green'
    }
    Set-Result 'ok' ("{0} {1}" -f $roleText,$ip) 'setup'
    Write-Log 'DONE'
    Pause-End
    exit 0
} catch {
    Say ("Failed: " + $_.Exception.Message) 'Red'
    Set-Result 'error' ([string]$_.Exception.Message) ''
    if(Test-Path -LiteralPath $StatePath){ Say 'The direct-link backup remains. Resolve the issue and retry restoration.' 'Yellow' }
    Pause-End
    exit 1
} finally {
    if($linkLock){ $linkLock.Dispose() }
}
