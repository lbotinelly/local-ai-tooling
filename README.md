# Local AI Tooling

Reproducible, hardware-aware setup for running coding models locally with
Ollama, Cline, and Codex. It detects available VRAM, recommends an appropriate
model and context profile, validates GPU residency and tool use, and preserves
the setup, evidence, discoveries, and rollback artifacts.

The automated fresh-machine bootstrap currently targets Windows 10/11. The
capability detector and recommendation engine are also designed for Linux and
macOS, but their complete installation wrappers are not yet included.

## Quick start

From PowerShell:

```powershell
cd .\local-qwen35-setup

# Preview every planned action. This changes nothing.
.\scripts\bootstrap-new-machine.ps1

# Install missing prerequisites, download the recommendation, validate it,
# and configure Cline and Codex.
.\scripts\bootstrap-new-machine.ps1 -Apply
```

The bootstrap uses the balanced recommendation by default. Common options:

```powershell
.\scripts\bootstrap-new-machine.ps1 -Lane coding_quality -Apply
.\scripts\bootstrap-new-machine.ps1 -ModelsPath D:\AI\Models -Apply
.\scripts\bootstrap-new-machine.ps1 -InstallCodex:$false -Apply
```

For an existing Ollama installation, generate and inspect a recommendation
without applying it:

```powershell
python .\scripts\recommend_setup.py --lane balanced
.\scripts\apply-adaptive-setup.ps1 -Lane balanced
```

## What to expect

- The default endpoint is localhost only: `http://127.0.0.1:11434`.
- A dry run does not install software, download models, or change configuration.
- `-Apply` may install missing tools and downloads only the selected base model.
- New model profiles are staged and tested before stable aliases are promoted.
- Validation uses substantial GPU memory and may take several minutes.
- A failed validation stops safely and leaves evidence for diagnosis.
- Cline uses the local Ollama provider without an API key; reload VS Code once
  after initial configuration.
- Generated plans, benchmarks, backups, and rollback information are retained
  under `local-qwen35-setup`.

## More information

- [Adaptive setup and model selection](local-qwen35-setup/ADAPTIVE-SETUP.md)
- [Validated setup report](local-qwen35-setup/SETUP_REPORT.md)
- [Step-by-step procedure](local-qwen35-setup/PROCEDURE.md)
- [Discoveries and failed paths](local-qwen35-setup/DISCOVERIES.md)
- [Setup artifact index](local-qwen35-setup/README.md)
