param(
    [string]$OllamaHost = '127.0.0.1:11434'
)

$ErrorActionPreference = 'Stop'
$env:OLLAMA_HOST = $OllamaHost
$profileDirectory = Join-Path (Split-Path -Parent $PSScriptRoot) 'profiles'
$profiles = [ordered]@{
    'qwen35-tools:64k' = 'Modelfile.64k'
    'qwen35-tools:96k' = 'Modelfile.96k'
    'qwen35-tools:128k' = 'Modelfile.128k'
    'qwen35-tools:160k' = 'Modelfile.160k'
    'qwen35-tools:192k' = 'Modelfile.192k'
    'qwen35-tools:224k' = 'Modelfile.224k'
    'qwen35-tools:256k' = 'Modelfile.256k'
}

foreach ($entry in $profiles.GetEnumerator()) {
    $modelfile = Join-Path $profileDirectory $entry.Value
    & ollama create $entry.Key -f $modelfile
    if ($LASTEXITCODE -ne 0) {
        throw "Failed to create $($entry.Key) from $modelfile"
    }
}

