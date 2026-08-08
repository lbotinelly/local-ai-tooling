param(
    [string]$RuleName = 'Local Qwen Ollama LAN 11434',
    [string]$ServerExe = 'E:\AI\Ollama\ollama.exe'
)

$ErrorActionPreference = 'Stop'
$root = Split-Path -Parent $PSScriptRoot
$statePath = Join-Path $root 'results\lan-network-state-before.json'
$appSnapshot = Join-Path $root 'results\lan-app-state-before.json'
$resultPath = Join-Path $root 'results\lan-access-result.json'
$ruleInternalName = 'LocalQwenOllamaLan11434'
$ruleGroup = 'Local Qwen 3.5 Setup'

$applicationPaths = @($ServerExe, 'E:\AI\Ollama\ollama app.exe')
$existingRules = @(Get-NetFirewallApplicationFilter |
    Where-Object { $_.Program -in $applicationPaths } |
    Get-NetFirewallRule |
    Where-Object { $_.Direction -eq 'Inbound' -and $_.Action -eq 'Allow' })

if (-not (Test-Path -LiteralPath $statePath)) {
    $appState = & python (Join-Path $PSScriptRoot 'configure-ollama-app.py') inspect | ConvertFrom-Json
    [ordered]@{
        captured_at = (Get-Date).ToString('o')
        user_ollama_host = [Environment]::GetEnvironmentVariable('OLLAMA_HOST', 'User')
        app_fields = @{ expose = $appState.expose; context_length = $appState.context_length }
        firewall_rules = @($existingRules | ForEach-Object {
            @{ name = $_.Name; display_name = $_.DisplayName; enabled = [string]$_.Enabled }
        })
    } | ConvertTo-Json -Depth 8 | Set-Content -LiteralPath $statePath -Encoding utf8
}

if (Get-NetFirewallRule -Name $ruleInternalName -ErrorAction SilentlyContinue) {
    $owned = Get-NetFirewallRule -Name $ruleInternalName
    if ($owned.Group -ne $ruleGroup) { throw "Firewall rule name collision: $ruleInternalName" }
} else {
    foreach ($rule in $existingRules) {
        Disable-NetFirewallRule -Name $rule.Name | Out-Null
    }
    New-NetFirewallRule -Name $ruleInternalName -DisplayName $RuleName -Group $ruleGroup `
        -Enabled True -Direction Inbound -Action Allow -Profile Private,Public `
        -Program $ServerExe -Protocol TCP -LocalPort 11434 -RemoteAddress LocalSubnet `
        -EdgeTraversalPolicy Block | Out-Null
}

[Environment]::SetEnvironmentVariable('OLLAMA_HOST', '0.0.0.0:11434', 'User')
$env:OLLAMA_HOST = '0.0.0.0:11434'

$appChange = & python (Join-Path $PSScriptRoot 'configure-ollama-app.py') apply `
    --expose 1 --snapshot $appSnapshot | ConvertFrom-Json
if ($LASTEXITCODE -ne 0) { throw 'Failed to enable the Ollama desktop expose setting' }

$restart = & (Join-Path $PSScriptRoot 'restart-ollama-app.ps1') -ListenAddress '0.0.0.0' | ConvertFrom-Json
if ($LASTEXITCODE -ne 0) { throw 'Ollama restart failed' }

$profile = Get-NetConnectionProfile | Where-Object { $_.IPv4Connectivity -eq 'Internet' } | Select-Object -First 1
$lanAddress = Get-NetIPAddress -AddressFamily IPv4 -InterfaceAlias $profile.InterfaceAlias |
    Where-Object { $_.AddressState -eq 'Preferred' -and $_.IPAddress -notlike '169.254.*' } |
    Select-Object -First 1 -ExpandProperty IPAddress
if (-not $lanAddress) { throw 'Could not determine the active LAN IPv4 address' }
$lanVersion = Invoke-RestMethod -Uri "http://${lanAddress}:11434/api/version" -NoProxy -TimeoutSec 5

$scopedRule = Get-NetFirewallRule -Name $ruleInternalName
$addressFilter = $scopedRule | Get-NetFirewallAddressFilter
$portFilter = $scopedRule | Get-NetFirewallPortFilter
if ($scopedRule.Enabled -ne 'True' -or $addressFilter.RemoteAddress -notcontains 'LocalSubnet' -or $portFilter.LocalPort -notcontains '11434') {
    throw 'Scoped firewall rule verification failed'
}

[ordered]@{
    captured_at = (Get-Date).ToString('o')
    status = 'PASS'
    local_endpoint = 'http://127.0.0.1:11434'
    lan_endpoint = "http://${lanAddress}:11434"
    ollama_version = $lanVersion.version
    listener = '0.0.0.0:11434'
    firewall_rule = @{
        name = $ruleInternalName
        profiles = @('Private', 'Public')
        remote_address = 'LocalSubnet'
        protocol = 'TCP'
        local_port = 11434
        program = $ServerExe
    }
    disabled_preexisting_broad_rules = @($existingRules.Name)
    app_database_backup = $appChange.backup
    restart = $restart
} | ConvertTo-Json -Depth 10 | Set-Content -LiteralPath $resultPath -Encoding utf8

Get-Content -Raw -LiteralPath $resultPath
