# PowerShell 5.1. Only import function definitions. Never run the elevation or adapter entry point.
$ErrorActionPreference='Stop'
$source=Join-Path $PSScriptRoot '..\scripts\DirectLink.ps1'
$tokens=$null; $errors=$null
$ast=[Management.Automation.Language.Parser]::ParseFile((Resolve-Path $source),[ref]$tokens,[ref]$errors)
if($errors){ throw ($errors | Out-String) }
foreach($fn in $ast.FindAll({param($a) $a -is [Management.Automation.Language.FunctionDefinitionAst]},$false)){
    . ([scriptblock]::Create($fn.Extent.Text))
}
$Yes=$true
$StatePath=Join-Path ([IO.Path]::GetTempPath()) ("dr-state-"+[guid]::NewGuid().ToString('N')+".json")
$adapter=[pscustomobject]@{InterfaceGuid='{test-guid}';ifIndex=19}
$script:addresses=@()
$script:removed=@()
$script:dhcp='Disabled'
$script:rule=$true
$script:canSet=$false
$script:canRemove=$true
$script:canDeleteIP=$true
$script:clash=$false
$script:logFile=$null
function Say {}
function Start-Sleep {}
function Get-NetAdapter { param([switch]$IncludeHidden) $script:adapter }
function Get-NetIPInterface {param($InterfaceIndex) if($InterfaceIndex -ne 19){throw 'wrong adapter'};[pscustomobject]@{Dhcp=$script:dhcp} }
function Set-NetIPInterface {param($InterfaceIndex,$Dhcp) if($InterfaceIndex -ne 19){throw 'wrong adapter'};if(-not $script:canSet){throw 'DHCP failure'}; $script:dhcp=$Dhcp }
function Get-NetFirewallRule {if($script:rule){[pscustomobject]@{Name='mock'}}}
function Remove-NetFirewallRule {if($script:canRemove){$script:rule=$false}}
function Get-NetIPAddress {param($PolicyStore) foreach($address in $script:addresses){[pscustomobject]@{IPAddress=$address;InterfaceIndex=19}}}
function Remove-NetIPAddress {param($InterfaceIndex,$IPAddress,$Confirm) if($InterfaceIndex -ne 19){throw 'wrong adapter'}; $script:removed+=$InterfaceIndex; if($script:canDeleteIP){$script:addresses=@($script:addresses | Where-Object {$_ -ne $IPAddress})}}
function New-NetIPAddress {param($InterfaceIndex,$IPAddress)
    $snapshot=Read-State
    if($snapshot.IP -ne $IPAddress -or -not $snapshot.Added){throw 'missing preflight state'}
    $script:addresses+=$IPAddress
}
function Wait-AddressState($Index,$IP,$Seconds){if($script:clash -and $IP -like '*.1'){return 'Duplicate'};return 'Preferred'}
function Test-PeerOnWire($Index,$IP){$script:probes+=$IP; return ($IP -eq $script:peer -and $script:probes.Count -gt $script:delay)}
function Assert-True($ok,$label){ if(-not $ok){throw "FAIL $label"}; Write-Output "PASS $label" }
function Reset-Backup {
    $script:backup=[ordered]@{Version=2;Guid='test-guid';IfIndex=7;IP='192.168.50.1';Added=$true;DhcpBefore='Enabled';RuleCreated=$true;RuleName='DualRender-DirectCable-TCP8765';Port=8765}
    Save-State $script:backup
}
function Assert-Blocked($label){
    $failed=$false
    try{ Invoke-Restore (Read-State) | Out-Null }catch{ $failed=$true }
    Assert-True ($failed -and (Test-Path -LiteralPath $StatePath) -and (Read-State).Phase -eq 'Restoring') $label
}
try {
    Reset-Backup
    $script:addresses=@('192.168.50.1','10.0.0.99')
    Assert-Blocked 'failed DHCP retains state'
    Assert-True ($script:removed[0] -eq 19 -and $script:addresses.Count -eq 1 -and $script:addresses[0] -eq '10.0.0.99') 'new index and original address preserved'
    $script:canSet=$true
    Assert-True ((Invoke-Restore (Read-State)) -and $script:dhcp -eq 'Enabled' -and -not (Test-Path -LiteralPath $StatePath)) 'retry restores and clears backup'
    Reset-Backup
    $savedAdapter=$adapter; $adapter=$null; $script:rule=$true
    Assert-Blocked 'USB removed'
    Assert-True (-not $script:rule) 'USB absent still cleans rule'
    $adapter=$savedAdapter
    $script:rule=$true; $script:canRemove=$false
    Assert-Blocked 'firewall removal not effective'
    $script:canRemove=$true; $script:canDeleteIP=$false; $script:addresses=@('192.168.50.1')
    Assert-Blocked 'IP removal not effective'
    $script:canDeleteIP=$true
    Assert-True (Invoke-Restore (Read-State)) 'replug retry'
    $nets=@('192.168.50','192.168.51','192.168.52')
    foreach($target in 50,51,52,0){
        Reset-Backup
        $script:probes=@(); $script:delay=0; $script:peer="192.168.$target.1"; $script:addresses=@()
        $result=Select-LinkAddress 19 $nets Auto
        if($target){
            Assert-True ($result.Role -eq 'Worker' -and $result.IP -eq "192.168.$target.2" -and $script:addresses.Count -eq 1) "host on $target"
        }else{
            Assert-True ($result.Role -eq 'Host' -and $result.IP -eq '192.168.50.1' -and $script:probes.Count -eq 3 -and $script:addresses.Count -eq 1) 'host after full scan'
        }
    }
    $script:probes=@();$script:peer='192.168.50.1';$script:delay=3;$script:clash=$true;$script:addresses=@()
    $result=Select-LinkAddress 19 $nets Auto
    Assert-True ($result.Role -eq 'Worker' -and $result.IP -eq '192.168.50.2') 'host race returns to same subnet'
    $script:addresses=@('192.168.50.2'); $script:delay=0
    $result=Select-LinkAddress 19 $nets Worker
    Assert-True ($result.IP -eq '192.168.50.3' -and $script:addresses -contains '192.168.50.2') 'existing address preserved'
    Set-Content -LiteralPath $StatePath -Value '{' -Encoding UTF8
    $blocked=$false
    try{Read-State | Out-Null}catch{$blocked=$true}
    Assert-True $blocked 'bad JSON prevents setup'
    'DIRECTLINK_MOCK_OK'
}finally{if(Test-Path -LiteralPath $StatePath){Remove-Item -LiteralPath $StatePath}}
