[CmdletBinding()]
param(
    [ValidateSet('fast', 'balanced', 'long_context', 'coding_quality')]
    [string]$Lane = 'balanced',
    [string]$ModelsPath = (Join-Path $env:USERPROFILE '.ollama\models'),
    [bool]$InstallCline = $true,
    [bool]$InstallCodex = $true,
    [switch]$Apply
)

$ErrorActionPreference = 'Stop'
$bootstrap = Join-Path $PSScriptRoot 'scripts\bootstrap-new-machine.ps1'
$parameters = @{
    Lane = $Lane
    ModelsPath = $ModelsPath
    InstallCline = $InstallCline
    InstallCodex = $InstallCodex
    Apply = $Apply
}

& $bootstrap @parameters
