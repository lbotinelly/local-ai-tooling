param(
    [string]$OutputDirectory = (Join-Path (Split-Path -Parent $PSScriptRoot) 'results')
)

$ErrorActionPreference = 'Stop'
New-Item -ItemType Directory -Path $OutputDirectory -Force | Out-Null

function Get-OllamaEnvironment([string]$Scope) {
    $values = [Environment]::GetEnvironmentVariables($Scope)
    $result = [ordered]@{}
    foreach ($entry in $values.GetEnumerator() | Sort-Object Key) {
        if ([string]$entry.Key -like 'OLLAMA_*') {
            $result[[string]$entry.Key] = [string]$entry.Value
        }
    }
    return $result
}

$os = Get-CimInstance Win32_OperatingSystem
$computer = Get-CimInstance Win32_ComputerSystem
$cpu = Get-CimInstance Win32_Processor | Select-Object -First 1
$gpus = @(Get-CimInstance Win32_VideoController | ForEach-Object {
    [ordered]@{
        name = $_.Name
        advertised_adapter_ram = $_.AdapterRAM
        driver_version = $_.DriverVersion
        driver_date = $_.DriverDate
        pnp_device_id = $_.PNPDeviceID
    }
})

$state = [ordered]@{
    captured_at = (Get-Date).ToString('o')
    os = [ordered]@{
        caption = $os.Caption
        version = $os.Version
        build = $os.BuildNumber
        architecture = $os.OSArchitecture
    }
    cpu = [ordered]@{
        name = $cpu.Name
        cores = $cpu.NumberOfCores
        logical_processors = $cpu.NumberOfLogicalProcessors
    }
    memory = [ordered]@{
        total_bytes = [int64]$computer.TotalPhysicalMemory
        available_kib = [int64]$os.FreePhysicalMemory
    }
    gpus = $gpus
    ollama_environment = [ordered]@{
        process = Get-OllamaEnvironment 'Process'
        user = Get-OllamaEnvironment 'User'
        machine = Get-OllamaEnvironment 'Machine'
    }
    preexisting_loaded_models = @()
}

try {
    $state.preexisting_loaded_models = @((Invoke-RestMethod -Uri 'http://127.0.0.1:11434/api/ps' -TimeoutSec 3).models)
} catch {
    $state.ollama_api_before = 'unavailable'
}

$state | ConvertTo-Json -Depth 12 | Set-Content -LiteralPath (Join-Path $OutputDirectory 'initial-state.json') -Encoding utf8

