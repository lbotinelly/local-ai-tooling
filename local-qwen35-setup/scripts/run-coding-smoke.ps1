param(
    [string]$Destination = (Join-Path $env:TEMP 'local-qwen35-coding-smoke'),
    [switch]$KeepExisting
)

$ErrorActionPreference = 'Stop'
$root = Split-Path -Parent $PSScriptRoot
$template = Join-Path $root 'coding-smoke-template'

if (Test-Path -LiteralPath $Destination) {
    if (-not $KeepExisting) {
        throw "Destination already exists; choose a new disposable path: $Destination"
    }
} else {
    New-Item -ItemType Directory -Path $Destination | Out-Null
    Copy-Item -LiteralPath (Join-Path $template 'calculator.py') -Destination $Destination
    Copy-Item -LiteralPath (Join-Path $template 'test_calculator.py') -Destination $Destination
    Copy-Item -LiteralPath (Join-Path $template 'README.md') -Destination $Destination
    Copy-Item -LiteralPath (Join-Path $template 'PROMPT.txt') -Destination $Destination
    & git -C $Destination init
    if ($LASTEXITCODE -ne 0) { throw 'git init failed' }
}

Write-Output 'Expected failing baseline:'
& python -m unittest discover -v -s $Destination
if ($LASTEXITCODE -eq 0) { throw 'Smoke test must start with one failing test' }

$prompt = Get-Content -LiteralPath (Join-Path $Destination 'PROMPT.txt') -Raw
& (Join-Path $PSScriptRoot 'codex-qwen35.ps1') `
    --ask-for-approval never `
    exec `
    --cd $Destination `
    --ephemeral `
    --sandbox workspace-write `
    $prompt
if ($LASTEXITCODE -ne 0) { throw 'Local Codex smoke run failed' }

Write-Output 'Final verification:'
& python -m unittest discover -v -s $Destination
if ($LASTEXITCODE -ne 0) { throw 'Local agent did not produce a passing repository' }
& git -C $Destination diff -- calculator.py test_calculator.py README.md
Write-Output "SMOKE_PASS=$Destination"
