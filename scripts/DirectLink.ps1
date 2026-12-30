param(
    [ValidateSet('Auto','Host','Worker','Restore')][string]$Role='Auto',
    [ValidateRange(1,65535)][int]$Port=8765,
    [switch]$Yes,
    [switch]$Multi,
    [string]$ResultFile=''
)
# 双机渲染台 · Windows 网线直连组网脚本
#   Auto    自动判断主机/副机（推荐，双击「一键组网.cmd」）
#   Host    强制本机为主机（192.168.x.1）
#   Worker  强制本机为副机（192.168.x.2）
#   Restore 恢复运行前的网络设置
#   -Multi  多机模式（3 台及以上经交换机/集线器组网）：主机防火墙规则放行整个 /24，
#           副机在 .2–.20 中自动取第一个空闲地址；仅用一根网线连两台时不需要
# 只修改所选物理以太网口：静态 IPv4 + 主机端一条入站规则（单机：仅对端 IP；多机：同网段 /24）。
# 不改 Wi-Fi、VPN、DNS、默认网关或其他网卡，不关闭防火墙。
$ErrorActionPreference='Stop'
$AppName='双机渲染台'
$Host.UI.RawUI.WindowTitle="$AppName · 一键组网"
$LegacyDir=Join-Path $env:LOCALAPPDATA $AppName
$StateDir=$LegacyDir
if ($StateDir -match '^C:') {
    $fixed=@([IO.DriveInfo]::GetDrives() | Where-Object { $_.DriveType -eq 'Fixed' -and $_.Name -notmatch '^C:' -and $_.IsReady } | Sort-Object Name)
    if(-not $fixed.Count){throw '没有可用的非 C 盘数据盘。'}
    $choices=@($fixed | ForEach-Object { Join-Path $_.Name ($AppName+'数据\'+$env:USERNAME) })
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
function Pause-End{ if($linkLock){ $linkLock.Dispose() }; if(-not $Yes){ Read-Host '按回车关闭' | Out-Null } }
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
    # 查询整个存储后按接口过滤，区分“该地址不存在”和“查询失败”。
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
        if(@(Get-LinkAddress $Index $IP $store).Count){ throw "直连地址 $IP 在 $store 中仍存在" }
    }
}
function Get-AddressState([int]$Index,[string]$IP){
    $a=Get-NetIPAddress -InterfaceIndex $Index -AddressFamily IPv4 -IPAddress $IP -ErrorAction SilentlyContinue | Select-Object -First 1
    if(-not $a){ return 'Missing' }
    return [string]$a.AddressState
}
function Wait-AddressState([int]$Index,[string]$IP,[int]$Seconds=12){
    # 重复地址检测（DAD）：优选状态需连续两次确认；出现 Duplicate 表示对端已占用该地址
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
    # 每次只持有一个试探地址。先记下撤销所需的信息，再请求系统添加地址。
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
        if($st -ne 'Duplicate'){ throw "地址 $IP 检测未完成（$st），请检查网线后重试" }
    }
    return $st
}
function Try-TakeWorkerIP([int]$Index,[string]$Subnet,[int]$Seconds=12){
    # 多机（交换机）场景：依次尝试 .2 … .20，返回第一个成功占用的地址（已保留）；都失败返回空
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
    # 对端防火墙可能屏蔽 ICMP，但只要同一条网线上有对端应答 ARP，就能从邻居表确认它在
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
        if(Get-LinkRule $Name){ throw "防火墙规则 $Name 仍存在" }
    }
}
function Read-State{
    if(-not (Test-Path -LiteralPath $StatePath)){ return $null }
    $old=Get-Content -LiteralPath $StatePath -Raw -Encoding UTF8 -ErrorAction Stop | ConvertFrom-Json -ErrorAction Stop
    if(-not $old.Guid -or $old.DhcpBefore -notin 'Enabled','Disabled' -or
       ($old.Added -and $old.IP -notmatch '^192\.168\.5[012]\.([1-9]|1[0-9]|20)$') -or
       ($old.RuleCreated -and $old.RuleName -ne (Get-RuleName ([int]$old.Port)))){
        throw "直连备份不完整，已保留文件，请检查 $StatePath"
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
    # 可选：把本次执行结果写成 JSON，供 双机渲染台.exe 的「一键组网 / 恢复网络」按钮读取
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
        catch{ $errors+="清理防火墙失败：$($_.Exception.Message)" }
    }
    $found=@(Get-NetAdapter -IncludeHidden -ErrorAction Stop | Where-Object {
        $Old.Guid -and ([string]$_.InterfaceGuid).Trim('{}') -eq ([string]$Old.Guid).Trim('{}')
    })
    if($found.Count -ne 1 -or [int]$found[0].ifIndex -le 0){
        $errors+='原网卡不在本机或无法识别。请插回原网卡，再点恢复网络'
    }else{
        $idx=[int]$found[0].ifIndex
        if($Old.Added){
            try{ Remove-StaticIP $idx ([string]$Old.IP) }
            catch{ $errors+="移除地址失败：$($_.Exception.Message)" }
        }
        try{
            $desired=[string]$Old.DhcpBefore
            if($desired -notin 'Enabled','Disabled'){ throw '备份中缺少原 DHCP 状态' }
            $current=[string](Get-NetIPInterface -InterfaceIndex $idx -AddressFamily IPv4 -ErrorAction Stop).Dhcp
            if($current -ne $desired){
                Set-NetIPInterface -InterfaceIndex $idx -AddressFamily IPv4 -Dhcp $desired -ErrorAction Stop
            }
            $after=[string](Get-NetIPInterface -InterfaceIndex $idx -AddressFamily IPv4 -ErrorAction Stop).Dhcp
            if($after -ne $desired){ throw "预期 $desired，实际 $after" }
        } catch{ $errors+="恢复 DHCP 失败：$($_.Exception.Message)" }
    }
    if($errors.Count){ throw (($errors -join '；')+'。已保留直连备份，可重试。') }
    Remove-Item -LiteralPath $StatePath -ErrorAction Stop
}
function Invoke-Restore($Old){
    Say ("直连备份：角色 {0}，IP {1}，网卡 {2}，端口 {3}" -f $Old.Role,$Old.IP,$Old.Alias,$Old.Port) 'Yellow'
    if(-not $Yes){
        $ans=Read-Host '恢复原网络设置？输入 Y 确认，其他键取消'
        if($ans -notmatch '^[Yy]$'){ Say '已取消。'; return $false }
    }
    $Old | Add-Member -NotePropertyName Phase -NotePropertyValue 'Restoring' -Force
    Save-State $Old
    Undo-Link $Old
    return $true
}
function Select-LinkAddress([int]$Index,[string[]]$Nets,[string]$Requested){
    $first=$null
    if($Requested -ne 'Host'){
        # 探测所有候选网段后再决定是否成为主机。
        foreach($net in $Nets){
            $candidate=Try-TakeWorkerIP $Index $net 12
            if(-not $candidate){ continue }
            if(Test-PeerOnWire $Index "$net.1"){
                return @{Role='Worker';Subnet=$net;IP=$candidate}
            }
            if(-not $first){ $first=$net }
            Remove-StaticIP $Index $candidate
        }
        if(-not $first){ throw '候选网段没有可用副机地址，请检查网线和设备数量' }
        if($Requested -eq 'Worker'){
            $candidate=Try-TakeWorkerIP $Index $first 12
            if(-not $candidate){ throw '未能取得副机地址，请重试' }
            return @{Role='Worker';Subnet=$first;IP=$candidate}
        }
    } else { $first=$Nets[0] }
    $state=Try-TakeIP $Index "$first.1" 12
    if($state -eq 'Preferred'){ return @{Role='Host';Subnet=$first;IP="$first.1"} }
    if($Requested -eq 'Auto' -and $state -eq 'Duplicate'){
        # 竞争同一主机地址失败后只复查当前网段，不能跳到下一个网段另建主机。
        Start-Sleep -Milliseconds (Get-Random -Minimum 400 -Maximum 1400)
        $candidate=Try-TakeWorkerIP $Index $first 12
        if($candidate -and (Test-PeerOnWire $Index "$first.1")){
            return @{Role='Worker';Subnet=$first;IP=$candidate}
        }
    }
    throw "无法确认 $first.1 的主机角色（$state）。请先在一台电脑指定主机，再在其他电脑指定副机。"
}

$principal=[Security.Principal.WindowsPrincipal]::new([Security.Principal.WindowsIdentity]::GetCurrent())
if(-not $principal.IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator)){
    $argLine='-NoProfile -ExecutionPolicy Bypass -File "{0}" -Role {1} -Port {2}' -f $PSCommandPath,$Role,$Port
    if($Yes){ $argLine += ' -Yes' }
    if($Multi){ $argLine += ' -Multi' }
    if($ResultFile){ $argLine += (' -ResultFile "{0}"' -f $ResultFile) }
    try{ Start-Process powershell.exe -Verb RunAs -ArgumentList $argLine | Out-Null; exit 0 }
    catch{ Set-Result 'denied' '未获得管理员授权，未做任何更改' ''; Write-Host '未获得管理员授权，未做任何更改。' -ForegroundColor Yellow; Pause-End; exit 1 }
}

try{
    New-Item -ItemType Directory -Path $StateDir -Force | Out-Null
    New-Item -ItemType Directory -Path $LogDir -Force | Out-Null
    $script:LogFile=Join-Path $LogDir ("directlink-{0}.log" -f (Get-Date -Format 'yyyyMMdd-HHmmss'))
    Write-Log ("Role={0} Port={1} Yes={2}" -f $Role,$Port,[bool]$Yes)

    $lockPath=Join-Path $StateDir 'direct-link.lock'
    try{ $linkLock=[IO.File]::Open($lockPath,'OpenOrCreate','ReadWrite','None') }
    catch{ throw '无法取得组网锁，请等待另一个组网窗口结束后重试' }
    $existing=Read-State
    if($Role -eq 'Restore'){
        if(-not $existing){ Say '没有需要恢复的直连设置。' 'Yellow'; Set-Result 'none' '没有需要恢复的直连设置' 'restore'; Pause-End; exit 0 }
        $okRestore=Invoke-Restore $existing
        if($okRestore){
            Say '已恢复。需要时重新连接原网线。' 'Green'
            Set-Result 'ok' '已恢复原网络设置' 'restore' ([string]$existing.Role) ([string]$existing.IP) ([string]$existing.PeerIp)
        } else {
            Set-Result 'cancelled' '已取消恢复' 'restore' ([string]$existing.Role) ([string]$existing.IP) ([string]$existing.PeerIp)
        }
        Pause-End; exit 0
    }
    if($existing){
        Say ("本机已经配置过直连：{0}，IP {1}" -f $existing.Role,$existing.IP) 'Yellow'
        $ans=''
        if(-not $Yes){ $ans=Read-Host '输入 R 立即恢复原网络设置后重来；直接回车退出' }
        if($ans -match '^[Rr]$'){
            $okRestore=Invoke-Restore $existing
            if($okRestore){
                Say '已恢复，请重新运行组网脚本。' 'Green'
                Set-Result 'ok' '已恢复原网络设置，可重新组网' 'restore' ([string]$existing.Role) ([string]$existing.IP) ([string]$existing.PeerIp)
            } else {
                Set-Result 'cancelled' '已取消恢复' 'restore' ([string]$existing.Role) ([string]$existing.IP) ([string]$existing.PeerIp)
            }
        } else {
            Set-Result 'exists' ("本机已有直连配置：{0} {1}" -f $existing.Role,$existing.IP) 'setup' ([string]$existing.Role) ([string]$existing.IP) ([string]$existing.PeerIp)
        }
        Pause-End; exit 0
    }

    $adapters=@(Get-WiredAdapters)
    if($adapters.Count -eq 0){ throw '没有检测到已连接的物理以太网口。请确认网线已插牢并直接连接两台电脑（不会选择 Wi-Fi 或虚拟网卡）。' }
    if($adapters.Count -gt 1){
        Say '检测到多个已连接的物理网卡：'
        for($i=0;$i -lt $adapters.Count;$i++){ Write-Host ("  [{0}] {1} - {2}  ({3})" -f ($i+1),$adapters[$i].Name,$adapters[$i].InterfaceDescription,$adapters[$i].LinkSpeed) }
        $pick='1'
        if(-not $Yes){ $pick=Read-Host '输入仅用于两台电脑直连的网卡编号' }
        $n=0
        if(-not [int]::TryParse($pick,[ref]$n) -or $n -lt 1 -or $n -gt $adapters.Count){ throw '网卡编号无效。' }
        $nic=$adapters[$n-1]
    } else { $nic=$adapters[0] }

    $free=@($Subnets | Where-Object { Test-SubnetFree $_ ([int]$nic.ifIndex) })
    if($free.Count -eq 0){ throw '192.168.50.0/24、192.168.51.0/24、192.168.52.0/24 均被其他网卡占用，无法分配直连地址。请先断开占用这些网段的其他网络。' }
    $dhcpBefore=[string](Get-NetIPInterface -InterfaceIndex $nic.ifIndex -AddressFamily IPv4 -ErrorAction Stop).Dhcp
    if(-not $nic.InterfaceGuid -or $dhcpBefore -notin 'Enabled','Disabled'){ throw '网卡原始信息不完整，未更改设置' }
    $currentBefore=@(Get-NicIPv4 ([int]$nic.ifIndex) | ForEach-Object { "$($_.IPAddress)/$($_.PrefixLength)" })
    $previewRole='自动判断（先探测对端；没有任何对端时本机作为主机）'
    if($Role -eq 'Host'){ $previewRole="主机 $($free[0]).1" }
    elseif($Role -eq 'Worker'){ $previewRole="副机 $($free[0]).2（对端主机在 51/52 网段时会自动跟随）" }
    Say ("网卡：{0}（{1}）  链路：{2}" -f $nic.Name,$nic.InterfaceDescription,$nic.LinkSpeed) 'Cyan'
    $curText=if($currentBefore.Count -gt 0){ $currentBefore -join ', ' } else { '无' }
    Say ("当前 IPv4：{0}  DHCP：{1}" -f $curText,$dhcpBefore)
    Say ("计划：{0}；端口 {1}；候选网段：{2}{3}" -f $previewRole,$Port,($free -join ', '),$(if($Multi){'；多机模式（主机规则放行整个 /24，副机自动取 .2–.20 空闲地址）'}else{''}))
    Say '只修改这一块物理以太网口；不改 Wi-Fi、VPN、DNS、默认网关或其他网卡；不关闭防火墙。'
    if(-not $Yes){
        $ans=Read-Host '确认网线已直接连接两台电脑并继续？输入 Y 确认，其他键取消'
        if($ans -notmatch '^[Yy]$'){ Say '已取消，未更改任何设置。'; Set-Result 'cancelled' '已取消，未更改任何设置' 'setup'; Pause-End; exit 0 }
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
            if(Get-LinkRule $ruleName){ throw "已存在同名防火墙规则 $ruleName，未覆盖" }
            $script:backup.RuleCreated=$true
            Save-State $script:backup
            New-NetFirewallRule -Name $ruleName -DisplayName ("{0} 直连渲染 TCP {1}" -f $AppName,$Port) -Direction Inbound -Action Allow -Protocol TCP -LocalPort $Port -LocalAddress $ip -RemoteAddress $ruleRemote -InterfaceAlias $nic.Name -Profile Any -ErrorAction Stop | Out-Null
            if(-not (Get-LinkRule $ruleName)){ throw '新建的防火墙规则未通过复查' }
        }
        if((Get-AddressState ([int]$nic.ifIndex) $ip) -ne 'Preferred'){ throw '直连 IP 未通过复查' }
        $script:backup.Phase='Active'
        Save-State $script:backup
    } catch {
        $msg=$_.Exception.Message
        try{ Undo-Link ([pscustomobject]$script:backup) }
        catch{ throw "组网失败：$msg。回滚未完成：$($_.Exception.Message)" }
        throw "组网失败且已回滚：$msg"
    }
    $roleText=if($finalRole -eq 'Host'){ '主机' } else { '副机' }
    Say ("直连地址已生效：{0}/24    角色：{1}    对端：{2}" -f $ip,$roleText,$peerIp) 'Cyan'
    if($finalRole -eq 'Host' -and $ruleRemote -eq "$subnet.0/24"){ Say ("多机模式：主机防火墙已放行同网段 {0}.0/24 访问 TCP {1}；其余电脑运行「多机一键组网.cmd」即可自动取到 {0}.2–{0}.20 的空闲地址。" -f $subnet,$Port) 'Cyan' }
    $peerAlive=Test-PeerOnWire ([int]$nic.ifIndex) $peerIp
    if($finalRole -eq 'Host'){
        if($peerAlive){ Say ("连通性自检：对端 {0} 在线（同一根网线上已发现对端网卡）。" -f $peerIp) 'Green' }
        else{ Say ("连通性自检：对端 {0} 尚未上线。若副机还没运行组网脚本，这是正常现象；两台都配置完后再看会更准确。" -f $peerIp) 'Yellow' }
        Say ("设置完成。打开 {0} → 主机管理：绑定 {1}、端口 {2} → 启动主机 → 复制配对信息。" -f $AppName,$ip,$Port) 'Green'
    } else {
        if($peerAlive){
            if(Test-PortOpen $peerIp $Port){ Say ("连通性自检：主机 {0} 在线，TCP {1} 已可连接。" -f $peerIp,$Port) 'Green' }
            else{ Say ("连通性自检：主机 {0} 在线，但 TCP {1} 尚未监听——请在主机上启动 {2} 并点击「启动主机」。" -f $peerIp,$Port,$AppName) 'Yellow' }
        } else {
            Say ("连通性自检：未发现主机 {0}。若主机尚未组网，请先到主机运行「一键组网.cmd」。" -f $peerIp) 'Yellow'
        }
        Say ("设置完成。打开 {0} → 工作机 / 副机：地址 http://{1}:{2}，粘贴主机配对信息 → 检查连接 → 连接 / 参与渲染。" -f $AppName,$peerIp,$Port) 'Green'
    }
    Set-Result 'ok' ("{0} {1}" -f $roleText,$ip) 'setup'
    Write-Log 'DONE'
    Pause-End
    exit 0
} catch {
    Say ("失败：" + $_.Exception.Message) 'Red'
    Set-Result 'error' ([string]$_.Exception.Message) ''
    if(Test-Path -LiteralPath $StatePath){ Say '直连备份仍在。请解决提示的问题后重试恢复。' 'Yellow' }
    Pause-End
    exit 1
} finally {
    if($linkLock){ $linkLock.Dispose() }
}
