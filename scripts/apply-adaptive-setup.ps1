param(
    [string]$PlanPath = (Join-Path (Split-Path -Parent $PSScriptRoot) 'results\adaptive-plan.json'),
    [ValidateSet('fast', 'balanced', 'long_context', 'coding_quality')]
    [string]$Lane = 'balanced',
    [string]$Endpoint = 'http://127.0.0.1:11434',
    [switch]$Apply,
    [switch]$Pull,
    [switch]$ConfigureHarnesses,
    [switch]$ConfigureIntegrations,
    [switch]$ConfigureCline,
    [switch]$ConfigureCodex,
    [string[]]$Integrations,
    [switch]$QuietResult
)

$ErrorActionPreference = 'Stop'
$root = Split-Path -Parent $PSScriptRoot
$plan = Get-Content -LiteralPath (Resolve-Path -LiteralPath $PlanPath) -Raw | ConvertFrom-Json
$choice = $plan.lanes.$Lane
if (-not $choice) { throw "Plan has no recommendation for lane: $Lane" }
$clineRequested = [bool]($ConfigureHarnesses -or $ConfigureCline)
$codexRequested = [bool]($ConfigureHarnesses -or $ConfigureCodex)
$integrationsRequested = [bool]($ConfigureHarnesses -or $ConfigureIntegrations)

$summary = [ordered]@{
    mode = if ($Apply) { 'apply' } else { 'dry-run' }
    lane = $Lane
    detected_vram_gib = $plan.host.accelerator.vram_total_gib
    base_model = $choice.base_model
    aliases = $choice.aliases
    registration = $choice.registration
    contexts = $choice.contexts
    requires_benchmark = $choice.requires_benchmark
    pull_requested = [bool]$Pull
    configure_cline = $clineRequested
    configure_codex = $codexRequested
    configure_integrations = $integrationsRequested
    requested_integrations = @($Integrations)
    roles = $choice.roles
}
if (-not $Apply) {
    $summary | ConvertTo-Json -Depth 8
    return
}
$summary.requested_cline = $clineRequested
$summary.requested_codex = $codexRequested
$summary.requested_integrations = $integrationsRequested
$summary.configure_cline = $false
$summary.configure_codex = $false
$summary.configure_integrations = $false

$env:OLLAMA_HOST = ([Uri]$Endpoint).Authority
$existing = @((Invoke-RestMethod -Uri "$Endpoint/api/tags" -TimeoutSec 15).models.name)
function Save-AliasModelfile([string]$Alias, [string]$Destination) {
    $content = @(& ollama show --modelfile $Alias)
    if ($LASTEXITCODE -ne 0) { throw "Failed to capture the existing alias $Alias" }
    $content | Set-Content -LiteralPath $Destination -Encoding utf8
}
if ($choice.base_model -notin $existing) {
    if (-not $Pull) {
        throw "Base model $($choice.base_model) is absent. Re-run with -Pull to download only this selected model."
    }
    & ollama pull $choice.base_model
    if ($LASTEXITCODE -ne 0) { throw "Failed to pull $($choice.base_model)" }
}
$auxiliaryRoles = [System.Collections.Generic.List[object]]::new()
foreach ($roleName in @('autocomplete', 'embedding')) {
    $roleChoice = $choice.roles.$roleName
    if ($null -eq $roleChoice) { continue }
    $auxiliaryRoles.Add([pscustomobject]@{ name = $roleName; choice = $roleChoice })
    if ($roleChoice.base_model -notin $existing) {
        if (-not $Pull) {
            throw "Role model $($roleChoice.base_model) is absent. Re-run with -Pull to download only the selected role models."
        }
        & ollama pull $roleChoice.base_model
        if ($LASTEXITCODE -ne 0) { throw "Failed to pull $($roleChoice.base_model)" }
    }
}

$safeId = ($choice.catalog_id -replace '[^A-Za-z0-9_.-]', '-')
$runId = [DateTimeOffset]::UtcNow.ToString('yyyyMMdd-HHmmssfff')
$artifactDir = Join-Path $root "generated\$Lane-$safeId\$runId"
$backupDir = Join-Path $artifactDir 'before'
New-Item -ItemType Directory -Force -Path $artifactDir, $backupDir | Out-Null
$staging = [ordered]@{}
foreach ($profile in @('safe', 'daily', 'max')) {
    $context = [int]$choice.contexts.$profile
    $stagingAlias = "local-code-candidate:${safeId}-$profile"
    $staging[$profile] = $stagingAlias
    $modelfile = Join-Path $artifactDir "Modelfile.$profile"
    @("FROM $($choice.base_model)", "PARAMETER num_ctx $context") | Set-Content -LiteralPath $modelfile -Encoding utf8
    & ollama create $stagingAlias -f $modelfile
    if ($LASTEXITCODE -ne 0) { throw "Failed to create staging alias $stagingAlias" }
}
$roleStaging = [ordered]@{}
foreach ($role in $auxiliaryRoles) {
    $roleName = $role.name
    $roleChoice = $role.choice
    $stagingAlias = "local-code-candidate:${safeId}-$roleName"
    $roleStaging[$roleName] = $stagingAlias
    $modelfile = Join-Path $artifactDir "Modelfile.$roleName"
    @("FROM $($roleChoice.base_model)", "PARAMETER num_ctx $([int]$roleChoice.context)") |
        Set-Content -LiteralPath $modelfile -Encoding utf8
    & ollama create $stagingAlias -f $modelfile
    if ($LASTEXITCODE -ne 0) { throw "Failed to create staging role alias $stagingAlias" }
}

# An interrupted prior run can leave one of the deterministic staging aliases
# loaded. Clear only aliases owned by this setup before the isolation benchmark.
foreach ($stagingAlias in @($staging.Values) + @($roleStaging.Values)) {
    & ollama stop $stagingAlias | Out-Null
    if ($LASTEXITCODE -ne 0) { throw "Failed to unload stale staging alias $stagingAlias" }
}

$benchmarkOutput = Join-Path $artifactDir 'context-benchmarks.json'
$benchmarkArgs = @(
    (Join-Path $PSScriptRoot 'benchmark_contexts.py'), '--endpoint', $Endpoint,
    '--output', $benchmarkOutput
)
foreach ($profile in @('safe', 'daily', 'max')) {
    $benchmarkArgs += @('--candidate', "$([int]$choice.contexts.$profile)=$($staging[$profile])")
}
& python @benchmarkArgs
if ($LASTEXITCODE -ne 0) { throw "Context allocation/residency benchmark failed; generic aliases were not promoted. See $benchmarkOutput" }

$toolOutput = Join-Path $artifactDir 'tool-call-benchmarks.json'
& python (Join-Path $PSScriptRoot 'tool_call_test.py') --endpoint $Endpoint --model $staging['daily'] --output $toolOutput
if ($LASTEXITCODE -ne 0) { throw "Tool-call benchmark failed; generic aliases were not promoted. See $toolOutput" }

$dailyContext = [int]$choice.contexts.daily
$lineCount = [Math]::Max(200, [Math]::Floor($dailyContext * 0.65 / 71))
$canaryOutput = Join-Path $artifactDir 'long-context-canary.json'
$syntheticOutput = Join-Path $artifactDir 'synthetic-canary.txt'
& python (Join-Path $PSScriptRoot 'long_context_canary.py') --endpoint $Endpoint --model $staging['daily'] `
    --context $dailyContext --line-count $lineCount --output $canaryOutput --synthetic-output $syntheticOutput
if ($LASTEXITCODE -ne 0) { throw "Long-context canary failed; generic aliases were not promoted. See $canaryOutput" }

$roleValidationOutput = Join-Path $artifactDir 'role-model-validation.json'
$roleValidationArgs = @(
    (Join-Path $PSScriptRoot 'validate_role_models.py'), '--endpoint', $Endpoint,
    '--output', $roleValidationOutput
)
foreach ($role in $auxiliaryRoles) {
    $roleValidationArgs += @(
        '--role', "$($role.name)=$($roleStaging[$role.name])=$([int]$role.choice.context)"
    )
}
& python @roleValidationArgs
if ($LASTEXITCODE -ne 0) {
    throw "Auxiliary role validation failed; no stable aliases or harnesses were changed. See $roleValidationOutput"
}

$roleAliases = [ordered]@{}
foreach ($role in $auxiliaryRoles) {
    $roleAliases[$role.name] = $role.choice.alias
}
$disabledRoleAliases = [ordered]@{}
foreach ($roleName in @('autocomplete', 'embedding')) {
    if ($roleAliases.Contains($roleName)) { continue }
    $alias = "local-code:$roleName"
    if ($alias -in $existing) { $disabledRoleAliases[$roleName] = $alias }
}
foreach ($profile in @('safe', 'daily', 'max')) {
    $alias = $choice.aliases.$profile
    if ($alias -in $existing) {
        Save-AliasModelfile $alias (Join-Path $backupDir "${profile}.Modelfile")
    }
}
foreach ($property in $roleAliases.GetEnumerator()) {
    if ($property.Value -in $existing) {
        Save-AliasModelfile $property.Value (Join-Path $backupDir "$($property.Key).Modelfile")
    }
}
foreach ($property in $disabledRoleAliases.GetEnumerator()) {
    Save-AliasModelfile $property.Value (Join-Path $backupDir "disabled-$($property.Key).Modelfile")
}
$registrationAliases = [ordered]@{
    best = $choice.registration.alias
    model = $choice.registration.model_alias
}
foreach ($property in $registrationAliases.GetEnumerator()) {
    if ($property.Value -in $existing) {
        Save-AliasModelfile $property.Value (Join-Path $backupDir "registration-$($property.Key).Modelfile")
    }
}
$summary.role_aliases = $roleAliases
$summary.disabled_role_aliases = $disabledRoleAliases
$summary.registration_aliases = $registrationAliases
$summary.artifact_directory = $artifactDir
$summary.benchmarks = @($benchmarkOutput, $toolOutput, $canaryOutput, $roleValidationOutput)
$summary.integrations = $null
$summary.rollback = Join-Path $PSScriptRoot 'rollback-adaptive-setup.ps1'
function Save-ApplyState([string]$Status) {
    $summary.status = $Status
    $summary | ConvertTo-Json -Depth 8 |
        Set-Content -LiteralPath (Join-Path $artifactDir 'apply-result.json') -Encoding utf8
}
Save-ApplyState 'PROMOTING_MODELS'

foreach ($profile in @('safe', 'daily', 'max')) {
    $alias = $choice.aliases.$profile
    $modelfile = Join-Path $artifactDir "Modelfile.$profile"
    & ollama create $alias -f $modelfile
    if ($LASTEXITCODE -ne 0) { throw "Failed to promote $alias" }
}
foreach ($property in $registrationAliases.GetEnumerator()) {
    & ollama create $property.Value -f (Join-Path $artifactDir 'Modelfile.daily')
    if ($LASTEXITCODE -ne 0) { throw "Failed to promote registration alias $($property.Value)" }
}
foreach ($role in $auxiliaryRoles) {
    $roleName = $role.name
    $alias = $role.choice.alias
    $modelfile = Join-Path $artifactDir "Modelfile.$roleName"
    & ollama create $alias -f $modelfile
    if ($LASTEXITCODE -ne 0) { throw "Failed to promote $alias" }
}
foreach ($property in $disabledRoleAliases.GetEnumerator()) {
    & ollama rm $property.Value
    if ($LASTEXITCODE -ne 0) { throw "Failed to retire no-longer-recommended role alias $($property.Value)" }
}
Save-ApplyState 'MODELS_PROMOTED'

$compactLimit = [Math]::Floor($dailyContext * 5 / 6)
$codexProfile = @"
model = "$($choice.roles.agent.alias)"
model_provider = "ollama"
oss_provider = "ollama"
model_context_window = $dailyContext
model_auto_compact_token_limit = $compactLimit
model_auto_compact_token_limit_scope = "total"
"@
$codexProfile | Set-Content -LiteralPath (Join-Path $artifactDir 'local-code.config.toml') -Encoding utf8
$codexLauncher = @"
param([Parameter(ValueFromRemainingArguments = `$true)][string[]]`$CodexArguments)
& codex --oss --local-provider ollama --model '$($choice.roles.agent.alias)' --config 'model_context_window=$dailyContext' --config 'model_auto_compact_token_limit=$compactLimit' --config 'model_auto_compact_token_limit_scope="total"' @CodexArguments
exit `$LASTEXITCODE
"@
$codexLauncher | Set-Content -LiteralPath (Join-Path $artifactDir 'codex-local-code.ps1') -Encoding utf8

if ($clineRequested) {
    $clineSnapshot = Join-Path $artifactDir 'cline-state-before.json'
    & python (Join-Path $PSScriptRoot 'configure-cline.py') apply --model $choice.roles.agent.alias --context $dailyContext `
        --snapshot $clineSnapshot --initialize
    if ($LASTEXITCODE -ne 0) {
        if (Test-Path -LiteralPath $clineSnapshot) {
            & python (Join-Path $PSScriptRoot 'configure-cline.py') rollback --snapshot $clineSnapshot | Out-Null
        }
        throw 'Cline configuration failed'
    }
    $summary.configure_cline = $true
    Save-ApplyState 'CONFIGURING_HARNESSES'
}
if ($codexRequested) {
    $codexDirectory = Join-Path $env:USERPROFILE '.codex'
    $launcherDirectory = Join-Path $env:APPDATA 'npm'
    New-Item -ItemType Directory -Force -Path $codexDirectory, $launcherDirectory | Out-Null
    $installedProfile = Join-Path $codexDirectory 'local-code.config.toml'
    $installedLauncher = Join-Path $launcherDirectory 'codex-local-code.ps1'
    if (Test-Path -LiteralPath $installedProfile) {
        Copy-Item -LiteralPath $installedProfile -Destination (Join-Path $backupDir 'local-code.config.toml') -Force
    }
    if (Test-Path -LiteralPath $installedLauncher) {
        Copy-Item -LiteralPath $installedLauncher -Destination (Join-Path $backupDir 'codex-local-code.ps1') -Force
    }
    try {
        Copy-Item -LiteralPath (Join-Path $artifactDir 'local-code.config.toml') -Destination $installedProfile -Force
        Copy-Item -LiteralPath (Join-Path $artifactDir 'codex-local-code.ps1') -Destination $installedLauncher -Force
    } catch {
        $oldProfile = Join-Path $backupDir 'local-code.config.toml'
        $oldLauncher = Join-Path $backupDir 'codex-local-code.ps1'
        if (Test-Path -LiteralPath $oldProfile) { Copy-Item -LiteralPath $oldProfile -Destination $installedProfile -Force }
        elseif (Test-Path -LiteralPath $installedProfile) { Remove-Item -LiteralPath $installedProfile -Force }
        if (Test-Path -LiteralPath $oldLauncher) { Copy-Item -LiteralPath $oldLauncher -Destination $installedLauncher -Force }
        elseif (Test-Path -LiteralPath $installedLauncher) { Remove-Item -LiteralPath $installedLauncher -Force }
        throw
    }
    $summary.configure_codex = $true
    Save-ApplyState 'CONFIGURING_HARNESSES'
}

$integrationResult = $null
if ($integrationsRequested) {
    $integrationArtifact = Join-Path $artifactDir 'integrations'
    $integrationArgs = @(
        (Join-Path $PSScriptRoot 'integration_manager.py'), 'apply',
        '--plan', $PlanPath,
        '--lane', $Lane,
        '--artifact-directory', $integrationArtifact
    )
    if (@($Integrations).Count -gt 0) {
        $integrationArgs += @('--include', ($Integrations -join ','))
    }
    $integrationJson = & python @integrationArgs | Out-String
    if ($LASTEXITCODE -ne 0) {
        if (Test-Path -LiteralPath (Join-Path $integrationArtifact 'integrations-before.json')) {
            & python (Join-Path $PSScriptRoot 'integration_manager.py') rollback `
                --artifact-directory $integrationArtifact | Out-Null
        }
        throw 'Harness integration configuration failed'
    }
    try {
        $integrationResult = $integrationJson | ConvertFrom-Json
    } catch {
        & python (Join-Path $PSScriptRoot 'integration_manager.py') rollback `
            --artifact-directory $integrationArtifact | Out-Null
        throw
    }
    $summary.configure_integrations = $true
    $summary.integrations = $integrationResult
    Save-ApplyState 'CONFIGURING_HARNESSES'
}

Save-ApplyState 'PASS'
$summaryJson = Get-Content -LiteralPath (Join-Path $artifactDir 'apply-result.json') -Raw
$summaryJson | Set-Content -LiteralPath (Join-Path $root 'results\latest-apply.json') -Encoding utf8
if (-not $QuietResult) { $summaryJson }
