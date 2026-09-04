param(
    [ValidateSet('fast', 'balanced', 'long_context', 'coding_quality')]
    [string]$Lane = 'balanced',
    [string]$ModelsPath,
    [bool]$InstallCline = $true,
    [bool]$InstallCodex = $true,
    [switch]$Apply,
    [switch]$FriendlyOutput
)

$ErrorActionPreference = 'Stop'
if ([string]::IsNullOrWhiteSpace($ModelsPath)) {
    $ModelsPath = $env:OLLAMA_MODELS
    if ([string]::IsNullOrWhiteSpace($ModelsPath)) {
        $ModelsPath = [Environment]::GetEnvironmentVariable('OLLAMA_MODELS', 'User')
    }
    if ([string]::IsNullOrWhiteSpace($ModelsPath)) {
        $ModelsPath = Join-Path $env:USERPROFILE '.ollama\models'
    }
}
$root = Split-Path -Parent $PSScriptRoot
$planPath = Join-Path $root 'results\adaptive-plan.json'
$plannedHarnesses = [System.Collections.Generic.HashSet[string]]::new([System.StringComparer]::OrdinalIgnoreCase)
if ($InstallCline) { [void]$plannedHarnesses.Add('Cline (install/configure)') }
if ($InstallCodex) { [void]$plannedHarnesses.Add('Codex CLI (install/configure)') }
$commandHarnesses = [ordered]@{
    code = 'VS Code native AI'
    opencode = 'OpenCode'
    copilot = 'Copilot CLI'
    qwen = 'Qwen Code'
    aider = 'Aider'
    zed = 'Zed'
    idea64 = 'JetBrains IDEs'
    pycharm = 'JetBrains IDEs'
    webstorm = 'JetBrains IDEs'
    rider = 'JetBrains IDEs'
}
foreach ($entry in $commandHarnesses.GetEnumerator()) {
    if (Get-Command $entry.Key -ErrorAction SilentlyContinue) {
        [void]$plannedHarnesses.Add($entry.Value)
    }
}
if (Get-Command code -ErrorAction SilentlyContinue) {
    $extensions = @(& code --list-extensions 2>$null)
    if ($extensions -contains 'continue.continue') { [void]$plannedHarnesses.Add('Continue') }
    if ($extensions -contains 'rooveterinaryinc.roo-cline') { [void]$plannedHarnesses.Add('Roo Code') }
}
$steps = @(
    'Install Python 3.12 when absent (WinGet)',
    'Install Ollama when absent (WinGet)',
    "Persist localhost-only Ollama runtime and model store: $ModelsPath",
    'Start Ollama and detect accelerator/VRAM from its runtime evidence',
    "Select the $Lane agent model and optional autocomplete/embedding models that fit",
    'Download only the recommended role models that are missing',
    'Stage and validate every role before publishing stable local-code aliases',
    'Install the tested Cline extension when absent; preserve an existing version',
    'Install/configure the Codex CLI local launcher when requested',
    'Detect installed coding harnesses and register the validated aliases where supported',
    'Retain benchmarks, configuration snapshots, guided steps, and rollback artifacts'
)
if (-not $Apply) {
    [ordered]@{
        mode = 'dry-run'
        platform = 'Windows 10 22H2 or newer'
        lane = $Lane
        models_path = $ModelsPath
        install_cline = $InstallCline
        install_codex = $InstallCodex
        harnesses = @($plannedHarnesses | Sort-Object)
        integration_policy = 'Configure detected harnesses automatically when a supported, reversible adapter exists; retain guided steps otherwise.'
        role_policy = 'Always configure the agent model; add autocomplete and embeddings only when VRAM headroom permits.'
        steps = $steps
        note = 'No changes were made.'
    } | ConvertTo-Json -Depth 5
    return
}

if ($env:OS -ne 'Windows_NT') { throw 'This bootstrap wrapper currently supports Windows. The detector and recommender are cross-platform.' }

function Refresh-ProcessPath {
    $machine = [Environment]::GetEnvironmentVariable('Path', 'Machine')
    $user = [Environment]::GetEnvironmentVariable('Path', 'User')
    $env:Path = "$machine;$user"
}

function Install-WinGetPackage([string]$Id) {
    if (-not (Get-Command winget -ErrorAction SilentlyContinue)) {
        throw "WinGet is required to install $Id. Install Microsoft App Installer, then rerun."
    }
    & winget install --id $Id --exact --silent --accept-package-agreements --accept-source-agreements --disable-interactivity
    if ($LASTEXITCODE -ne 0) { throw "WinGet failed to install $Id" }
    Refresh-ProcessPath
}

Refresh-ProcessPath
if (-not (Get-Command python -ErrorAction SilentlyContinue)) {
    Install-WinGetPackage 'Python.Python.3.12'
}
if (-not (Get-Command ollama -ErrorAction SilentlyContinue)) {
    Install-WinGetPackage 'Ollama.Ollama'
}
if ($InstallCline -and -not (Get-Command code -ErrorAction SilentlyContinue)) {
    Install-WinGetPackage 'Microsoft.VisualStudioCode'
}
if ($InstallCodex -and -not (Get-Command npm -ErrorAction SilentlyContinue)) {
    Install-WinGetPackage 'OpenJS.NodeJS.LTS'
}

New-Item -ItemType Directory -Force -Path $ModelsPath | Out-Null
$runtime = [ordered]@{
    OLLAMA_HOST = '127.0.0.1:11434'
    OLLAMA_MODELS = $ModelsPath
    OLLAMA_KV_CACHE_TYPE = 'q8_0'
    OLLAMA_NUM_PARALLEL = '1'
    OLLAMA_FLASH_ATTENTION = '1'
    OLLAMA_MAX_LOADED_MODELS = '1'
    OLLAMA_KEEP_ALIVE = '5m'
    OLLAMA_NO_CLOUD = '1'
}
foreach ($entry in $runtime.GetEnumerator()) {
    [Environment]::SetEnvironmentVariable($entry.Key, $entry.Value, 'User')
    Set-Item -Path "Env:$($entry.Key)" -Value $entry.Value
}
[Environment]::SetEnvironmentVariable('OLLAMA_CONTEXT_LENGTH', $null, 'User')
Remove-Item Env:OLLAMA_CONTEXT_LENGTH -ErrorAction SilentlyContinue

$endpoint = 'http://127.0.0.1:11434'
try {
    Invoke-RestMethod -Uri "$endpoint/api/version" -TimeoutSec 3 | Out-Null
} catch {
    $ollamaExe = (Get-Command ollama -ErrorAction Stop).Source
    Start-Process -FilePath $ollamaExe -ArgumentList 'serve' -WindowStyle Hidden | Out-Null
}
$deadline = [DateTime]::UtcNow.AddSeconds(90)
do {
    try {
        Invoke-RestMethod -Uri "$endpoint/api/version" -TimeoutSec 3 | Out-Null
        $ready = $true
    } catch {
        Start-Sleep -Seconds 2
    }
} until ($ready -or [DateTime]::UtcNow -ge $deadline)
if (-not $ready) { throw 'Ollama did not become ready on localhost within 90 seconds.' }

$ollamaDatabase = Join-Path $env:LOCALAPPDATA 'Ollama\db.sqlite'
if (Test-Path -LiteralPath $ollamaDatabase) {
    & python (Join-Path $PSScriptRoot 'configure-ollama-app.py') apply --expose 0 --context-length 32768
    if ($LASTEXITCODE -ne 0) { throw 'Ollama desktop settings configuration failed' }
}

& python (Join-Path $PSScriptRoot 'recommend_setup.py') --lane $Lane --output $planPath
if ($LASTEXITCODE -ne 0) { throw 'Capability detection could not produce a recommendation.' }

$clineInstalled = $false
$clineReady = $false
if ($InstallCline) {
    $installedExtensions = @(& code --list-extensions --show-versions)
    $clineExtension = $installedExtensions | Where-Object { $_ -match '^saoudrizwan\.claude-dev@' } | Select-Object -First 1
    if (-not $clineExtension) {
        & code --install-extension 'saoudrizwan.claude-dev@4.1.6'
        if ($LASTEXITCODE -ne 0) { throw 'Cline extension installation failed' }
        $clineExtension = 'saoudrizwan.claude-dev@4.1.6'
    }
    $clineInstalled = $true
    if ($clineExtension -eq 'saoudrizwan.claude-dev@4.1.6') {
        $clineDatabase = Join-Path $env:APPDATA 'Code\User\globalStorage\state.vscdb'
        if (-not (Test-Path -LiteralPath $clineDatabase)) {
            Start-Process -FilePath (Get-Command code).Source -ArgumentList @('--new-window', $root) | Out-Null
            $clineDeadline = [DateTime]::UtcNow.AddSeconds(45)
            do { Start-Sleep -Seconds 2 } until ((Test-Path -LiteralPath $clineDatabase) -or [DateTime]::UtcNow -ge $clineDeadline)
        }
        if (-not (Test-Path -LiteralPath $clineDatabase)) {
            throw 'VS Code did not initialize its state database. Open VS Code once, then rerun the bootstrap.'
        }
        $clineReady = $true
    }
}

$codexReady = $false
if ($InstallCodex) {
    if (-not (Get-Command codex -ErrorAction SilentlyContinue)) {
        & npm install --global '@openai/codex'
        if ($LASTEXITCODE -ne 0) { throw 'Codex CLI installation failed' }
        Refresh-ProcessPath
    }
    $codexReady = $true
}

$applyParameters = @{
    PlanPath = $planPath
    Lane = $Lane
    Endpoint = $endpoint
    Apply = $true
    Pull = $true
    QuietResult = $true
}
if ($clineReady) { $applyParameters.ConfigureCline = $true }
if ($codexReady) { $applyParameters.ConfigureCodex = $true }
$applyParameters.ConfigureIntegrations = $true
& (Join-Path $PSScriptRoot 'apply-adaptive-setup.ps1') @applyParameters
if ($LASTEXITCODE -ne 0) { throw 'Adaptive model setup failed.' }

$selected = (Get-Content -LiteralPath $planPath -Raw | ConvertFrom-Json).lanes.$Lane
$applyResult = Get-Content -LiteralPath (Join-Path $root 'results\latest-apply.json') -Raw | ConvertFrom-Json
if ($applyResult.lane -ne $Lane -or $applyResult.base_model -ne $selected.base_model) {
    throw 'The retained apply result does not match this bootstrap plan.'
}
$artifactDirectory = $applyResult.artifact_directory
$bootstrapResult = [ordered]@{
    status = 'PASS'
    captured_at = [DateTimeOffset]::Now.ToString('o')
    lane = $Lane
    base_model = $selected.base_model
    daily_alias = $selected.roles.agent.alias
    daily_context = $selected.contexts.daily
    roles = $selected.roles
    ollama_endpoint = $endpoint
    cline_installed = $clineInstalled
    cline_installed_and_configured = $clineReady
    codex_installed_and_configured = $codexReady
    integrations = $applyResult.integrations
    plan = $planPath
    artifact_directory = $artifactDirectory
    integration_guide = if ($applyResult.integrations) { $applyResult.integrations.guide } else { $null }
    next_step = if ($clineReady) { 'Reload VS Code once. Detected tools are ready; any remaining UI-only steps are in the integration guide.' } else { 'Detected tools are ready; open the integration guide for any UI-only step.' }
}
$bootstrapJson = $bootstrapResult | ConvertTo-Json -Depth 8
$bootstrapJson | Set-Content -LiteralPath (Join-Path $root 'results\bootstrap-result.json') -Encoding utf8
if ($FriendlyOutput) {
    $configured = @($applyResult.integrations.results | Where-Object { $_.status -eq 'configured' } | ForEach-Object { $_.id })
    $guided = @($applyResult.integrations.results | Where-Object { $_.status -eq 'guided' } | ForEach-Object { $_.id })
    $extraRoles = @(
        $selected.roles.PSObject.Properties |
            Where-Object { $_.Name -ne 'agent' -and $null -ne $_.Value } |
            ForEach-Object { $_.Value.alias }
    )
    Write-Host ''
    Write-Host 'Setup complete.'
    Write-Host "Agent:       $($selected.roles.agent.display_name) as $($selected.roles.agent.alias) ($($selected.contexts.daily) tokens)"
    Write-Host "Extra roles: $(if ($extraRoles.Count) { $extraRoles -join ', ' } else { 'none on this VRAM tier' })"
    Write-Host "Configured:  $(if ($configured.Count) { $configured -join ', ' } else { 'no installed harnesses detected' })"
    if ($guided.Count) { Write-Host "Guided:      $($guided -join ', ')" }
    Write-Host "Artifacts:   $artifactDirectory"
    Write-Host "Next:        $($bootstrapResult.next_step)"
} else {
    $bootstrapJson
}
