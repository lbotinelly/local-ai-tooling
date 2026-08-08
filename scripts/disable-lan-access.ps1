param(
    [switch]$SkipRestart
)

$ErrorActionPreference = 'Stop'
$root = Split-Path -Parent $PSScriptRoot
$statePath = Join-Path $root 'results\lan-network-state-before.json'
$appSnapshot = Join-Path $root 'results\lan-app-state-before.json'
$ruleInternalName = 'LocalQwenOllamaLan11434'

if (-not (Test-Path -LiteralPath $statePath)) { throw "LAN state snapshot is missing: $statePath" }
$state = Get-Content -Raw -LiteralPath $statePath | ConvertFrom-Json

$rule = Get-NetFirewallRule -Name $ruleInternalName -ErrorAction SilentlyContinue
if ($rule) {
    if ($rule.Group -ne 'Local Qwen 3.5 Setup') { throw "Refusing to remove unowned firewall rule: $ruleInternalName" }
    Remove-NetFirewallRule -Name $ruleInternalName
}
foreach ($saved in $state.firewall_rules) {
    $existing = Get-NetFirewallRule -Name $saved.name -ErrorAction SilentlyContinue
    if ($existing) {
        if ($saved.enabled -eq 'True') { Enable-NetFirewallRule -Name $saved.name | Out-Null }
        else { Disable-NetFirewallRule -Name $saved.name | Out-Null }
    }
}

[Environment]::SetEnvironmentVariable('OLLAMA_HOST', [string]$state.user_ollama_host, 'User')
if ([string]::IsNullOrEmpty($state.user_ollama_host)) { Remove-Item Env:OLLAMA_HOST -ErrorAction SilentlyContinue }
else { $env:OLLAMA_HOST = [string]$state.user_ollama_host }

& python (Join-Path $PSScriptRoot 'configure-ollama-app.py') rollback --snapshot $appSnapshot
if ($LASTEXITCODE -ne 0) { throw 'Failed to restore Ollama desktop network fields' }

if (-not $SkipRestart) {
    & (Join-Path $PSScriptRoot 'restart-ollama-app.ps1') -ListenAddress '127.0.0.1'
    if ($LASTEXITCODE -ne 0) { throw 'Ollama localhost restart failed' }
}
Write-Output 'LAN access disabled; the pre-LAN environment and firewall rules were restored.'
