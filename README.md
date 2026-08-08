# Local AI Tooling

Set up a capable local coding assistant without having to guess which model,
quantization, or context window fits your machine.

The project detects your hardware, recommends a model for your goal, validates
that it actually fits in GPU memory, and configures Ollama, Cline, and Codex.
Model-specific profiles are exposed through stable `local-code:*` aliases, so
your tools do not need to change when the recommended model does.

## Quick start

The automated installer currently supports Windows 10/11 with WinGet.

```powershell
git clone git@github.com:lbotinelly/local-ai-tooling.git
cd .\local-ai-tooling

# Review the plan, then confirm whether to continue.
.\setup.ps1
```

That is the entire setup flow. The script shows every planned action first and
makes no changes unless you answer `y` or `yes` at the confirmation prompt.

The default `balanced` lane is the right choice for most people. You can choose
a different goal without knowing a model name:

| Lane | Best for |
|---|---|
| `fast` | Quick responses and lower VRAM use |
| `balanced` | Everyday coding and tool use |
| `long_context` | Large repositories and long sessions |
| `coding_quality` | The strongest coding specialist that should fit |

```powershell
.\setup.ps1 -Lane coding_quality
.\setup.ps1 -ModelsPath D:\AI\Models
.\setup.ps1 -InstallCodex:$false
```

## What happens

After you approve the displayed plan, setup:

1. Installs missing prerequisites.
2. Starts Ollama on localhost and detects available VRAM.
3. Selects one model and sensible safe, daily, and maximum contexts.
4. Downloads only the selected base model.
5. Stages aliases and tests allocation, GPU residency, tool calls, and context.
6. Promotes `local-code:safe`, `local-code:daily`, and `local-code:max` only
   after validation succeeds.
7. Configures Cline and Codex and keeps rollback artifacts.

Expect the applied validation to use substantial GPU memory for several
minutes. If a candidate fails, setup stops before redirecting your tools and
leaves the evidence needed to diagnose it.

## After setup

- Reload VS Code once, open Cline, and use its configured local Ollama model.
- Run `codex-local-code` for Codex with the validated daily profile.
- Ollama listens on `http://127.0.0.1:11434` by default.
- Cline's local provider needs no API key.

Plans and current-run output are written to `results/` and `generated/`.
Committed measurements from the original 24 GiB Qwen3.5 validation are kept
separately under `evidence/qwen35-24gb/`; they are evidence, not a fixed model
requirement.

## Existing installations and advanced use

```powershell
# Detect hardware and generate a recommendation without applying it.
python .\scripts\recommend_setup.py --lane balanced

# Preview the generated plan.
.\scripts\apply-adaptive-setup.ps1 -Lane balanced

# Apply it; add -Pull only if its selected model is not installed.
.\scripts\apply-adaptive-setup.ps1 -Lane balanced -Apply -Pull
```

More detail:

- [Adaptive setup and model selection](docs/ADAPTIVE-SETUP.md)
- [Step-by-step procedure](docs/PROCEDURE.md)
- [Validated Qwen3.5 example](docs/VALIDATED-QWEN35.md)
- [Measured setup report](docs/SETUP_REPORT.md)
- [Discoveries and failed paths](docs/DISCOVERIES.md)
