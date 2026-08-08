# Coding-tool integrations

Setup detects installed coding tools after model validation. It configures a
tool automatically only when there is a supported reversible adapter. Other
detected tools receive a short handoff in the generated
`INTEGRATION-GUIDE.md`.

| Tool | Setup behavior |
|---|---|
| VS Code native AI | Uses Ollama's supported launcher with `local-code:daily` |
| Cline | Uses Ollama's launcher for Cline CLI or the version-gated 4.1.6 VS Code adapter |
| Codex CLI and App | Uses separate Ollama launch profiles; the CLI also gets `codex-local-code` |
| OpenCode, Copilot CLI, Qwen Code | Uses each supported Ollama launcher |
| Continue | Merges agent, autocomplete, and embedding roles into public YAML |
| Aider | Adds a local alias and validated context metadata |
| Zed | Merges the validated Ollama model into strict JSON settings |
| JetBrains | Registers a detected Cline/OpenCode ACP agent; retains local-model guidance |
| Roo Code and Xcode | Generates the supported UI steps |

Only installed tools are touched. A failure to use an automatic adapter becomes
a guided result and is recorded instead of attempting an unsafe private-state
rewrite.

## Role mapping

- Agent/chat/edit/tool use: `local-code:daily`
- Inline autocomplete, when selected: `local-code:autocomplete`
- Embeddings/indexing, when selected: `local-code:embedding`

The aliases are stable; their underlying models and contexts come from the
machine's VRAM-aware plan.

## Safety and rollback

Automatic file edits preserve unrelated configuration and capture exact
before-content plus before/after hashes. Ollama launcher integrations use
Ollama's matching restore command. Cline's legacy VS Code adapter records only
the six fields it owns.

Rollback previews its actions first:

```powershell
$artifact = (Get-Content .\results\latest-apply.json -Raw | ConvertFrom-Json).artifact_directory
.\scripts\rollback-adaptive-setup.ps1 -ArtifactDirectory $artifact
```

If a managed file changed after setup, rollback leaves it alone and marks the
step for manual resolution. The guide, result, state, and snapshots live under
`generated/<lane>-<catalog-id>/<timestamp>/integrations/`.

## Maintainer references

- [Ollama integration overview](https://docs.ollama.com/integrations)
- [Ollama launch CLI](https://docs.ollama.com/cli)
- [Continue Ollama configuration](https://docs.continue.dev/customize/model-providers/top-level/ollama)
- [Aider with Ollama](https://aider.chat/docs/llms/ollama.html)
- [Zed local models](https://zed.dev/docs/ai/use-a-local-model)
- [JetBrains ACP](https://www.jetbrains.com/help/ai-assistant/acp.html)
- [Xcode with Ollama](https://docs.ollama.com/integrations/xcode)
