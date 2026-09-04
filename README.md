# Local AI Tooling

Set up a capable local coding assistant without guessing which model, quantization,
or context window fits your machine.

The installer detects available VRAM, chooses a role-aware model combination for
your goal, validates it on the actual host, and connects stable `local-code:*`
aliases to supported coding tools it finds.

## Quick start

The automated installer currently supports Windows 10/11 with WinGet.

```powershell
git clone git@github.com:lbotinelly/local-ai-tooling.git
cd .\local-ai-tooling
.\setup.ps1
```

One command, one confirmation. Setup displays every planned action first and
makes no changes unless you answer `y` or `yes`. Any other answer cancels
cleanly.

The default `balanced` lane is the right choice for most people. To choose a
different goal or model-store location:

```powershell
.\setup.ps1 -Lane coding_quality
.\setup.ps1 -Lane long_context
.\setup.ps1 -ModelsPath D:\AI\Models
```

By default, setup includes Cline and Codex. To leave either one unchanged:

```powershell
.\setup.ps1 -InstallCline:$false
.\setup.ps1 -InstallCodex:$false
```

| Lane | Best for |
|---|---|
| `fast` | Quick responses and lower VRAM use |
| `balanced` | Everyday coding and tool use |
| `long_context` | Large repositories and long sessions |
| `coding_quality` | The strongest cataloged coding specialist that should fit |

You choose the goal. The setup chooses the model and context profiles that fit
the detected host.

## What to expect

After confirmation, setup:

1. Installs only missing prerequisites for the requested integrations.
2. Starts Ollama on localhost and detects accelerator memory from runtime
   evidence instead of guessing from a GPU name.
3. Selects an agent model with safe, daily, and maximum context profiles.
4. Adds autocomplete and embedding models only when enough VRAM remains.
5. Downloads only the selected role models that are missing.
6. Tests allocation, GPU residency, native tool use, long-context retrieval,
   autocomplete, and embeddings before publishing stable aliases.
7. Configures detected tools through supported, reversible adapters and writes
   guided steps for anything that still requires a UI choice.
8. Retains the recommendation, benchmarks, snapshots, and rollback material.

Applied validation can take several minutes and use substantial GPU memory. If
a candidate fails, setup stops before redirecting coding tools and leaves the
evidence needed to diagnose the failure.

## What you get

| Role | Stable alias |
|---|---|
| Agent, chat, editing, and tool use | `local-code:best` |
| Lower-memory fallback | `local-code:safe` |
| Largest validated context | `local-code:max` |
| Inline autocomplete, when selected | `local-code:autocomplete` |
| Repository embeddings, when selected | `local-code:embedding` |

The underlying models can change with the machine and selected lane; the aliases
remain stable for integrations.

Setup can install and configure Cline and Codex when requested. It can also
configure detected installations of VS Code, OpenCode, Copilot CLI, Qwen Code,
Continue, Aider, Zed, and JetBrains tools. Roo Code, Xcode, and other UI-only
cases receive exact guided steps. Other tools are left alone when they are not
installed. See [coding-tool integrations](docs/INTEGRATIONS.md) for the full
support and rollback matrix.

## After setup

The completion summary shows the selected agent, optional role models,
configured and guided tools, and the run's artifact directory.

- Reload VS Code once if setup installed and configured Cline.
- Run `codex-local-code` to start Codex with the validated daily profile.
- Use `http://127.0.0.1:11434` for local Ollama clients; no API key is needed.
- Open the generated `INTEGRATION-GUIDE.md` for any remaining UI step.

Current plans and run output live under `results/` and `generated/`. The original
24 GiB Qwen3.5 measurements remain under `evidence/qwen35-24gb/` as reference
evidence, not as a fixed recommendation for every machine.

## Comparing models on non-coding work

Setup validates capability. To compare candidates on *quality* — literary craft
or solution architecture — use the task evaluation harness:

```powershell
python .\scripts\eval_runner.py --suite literary --model qwen3.5:27b-q4_K_M --model gpt-oss:20b
python .\scripts\eval_arena.py --generations .\results\evals\literary-<stamp>-generations.json
python .\scripts\eval_score.py --lane literary --summary .\results\evals\literary-<stamp>-summary.json --write
```

Deterministic checks measure constraint adherence; you settle quality yourself
through blind pairwise comparison. There is no LLM judge, because grading local
models with a local judge of the same class is circular. The `literary` and
`architecture` lanes ship with no scores until you measure them, and publish to
`local-prose:*` and `local-arch:*` so they coexist with the coding aliases.

See [the evaluation harness](evals/README.md) for the method.

## Safety and recovery

- Existing applications and models are reused when possible.
- Ollama remains localhost-only by default.
- Candidate aliases are promoted only after every selected role passes.
- Configuration edits preserve unrelated settings and capture before-state.
- Rollback will not overwrite a file changed by the user after setup.
- Every applied run keeps timestamped artifacts for inspection and recovery.

See [adaptive setup and rollback](docs/ADAPTIVE-SETUP.md) for the detailed
workflow.

## Existing installations and maintainer controls

Most users do not need the commands below; `setup.ps1` performs the complete
flow.

```powershell
# Detect hardware and generate a recommendation without changing tool settings.
python .\scripts\recommend_setup.py --lane balanced

# Inspect the generated plan. No models are downloaded and no settings change.
.\scripts\apply-adaptive-setup.ps1 -Lane balanced

# Apply the plan, permit missing planned downloads, and configure detected tools.
.\scripts\apply-adaptive-setup.ps1 -Lane balanced -Apply -Pull -ConfigureHarnesses
```

## Documentation

- [Task evaluation harness for non-coding lanes](evals/README.md)
- [Adaptive selection, validation, and rollback](docs/ADAPTIVE-SETUP.md)
- [Coding-tool integrations](docs/INTEGRATIONS.md)
- [Reproducing the validated 24 GiB Qwen3.5 run](docs/PROCEDURE.md)
- [Discoveries and failed paths](docs/DISCOVERIES.md)
- [Validated Qwen3.5 example](docs/VALIDATED-QWEN35.md)
- [Measured setup report](docs/SETUP_REPORT.md)
