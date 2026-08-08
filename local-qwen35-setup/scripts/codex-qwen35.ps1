param(
    [Parameter(ValueFromRemainingArguments = $true)]
    [string[]]$CodexArguments
)

$ErrorActionPreference = 'Stop'

# Codex CLI 0.146 does not activate OSS transport from a V2 profile file alone,
# and `--oss` without an explicit model may pull Codex's default OSS model.
# Keep all routing arguments together so neither fallback can happen.
& codex `
    --oss `
    --local-provider ollama `
    --model 'qwen35-tools:daily' `
    --config 'model_context_window=196608' `
    --config 'model_auto_compact_token_limit=163840' `
    --config 'model_auto_compact_token_limit_scope="total"' `
    @CodexArguments
exit $LASTEXITCODE
