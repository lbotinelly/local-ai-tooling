# Hardware-adaptive local model setup

This guide explains how hardware detection becomes a model recommendation, a
validated set of stable aliases, and a reversible coding-tool configuration.

For a normal Windows installation, use the friendly entry point:

```powershell
.\setup.ps1
```

It shows the complete plan, asks once for confirmation, and performs the full
workflow. The lower-level commands later in this guide are for maintainers,
testing, and unusual existing installations.

## Fresh-machine setup

The installer currently supports Windows 10/11 with WinGet. After confirmation,
it can:

1. Install Python, Ollama, VS Code, the tested Cline extension, Node.js, and
   Codex when requested and missing.
2. Persist a localhost-only Ollama runtime and the chosen model-store path.
3. Start Ollama, detect available VRAM, and generate a recommendation.
4. Download only the selected agent and optional auxiliary models.
5. Stage and validate every selected role before publishing stable aliases.
6. Configure Cline, Codex, and other detected supported coding tools.
7. Retain benchmarks, snapshots, guided steps, and rollback artifacts.

No second command is required. Anything other than `y` or `yes` at the prompt
cancels without making changes.

Common options:

```powershell
.\setup.ps1 -Lane coding_quality
.\setup.ps1 -ModelsPath D:\AI\Models
.\setup.ps1 -InstallCline:$false
.\setup.ps1 -InstallCodex:$false
```

The installer fails with a clear message if WinGet/App Installer is unavailable;
it does not silently substitute packages. A missing Cline extension is installed
at the tested `saoudrizwan.claude-dev@4.1.6` layout. An existing version is
preserved and receives automatic configuration only when a supported adapter is
available.

Reload VS Code once after setup if the versioned Cline adapter was used.
Integrations that require an in-app choice, including Xcode, are listed in the
generated `INTEGRATION-GUIDE.md` instead of being changed through private state.

The bootstrap remains Windows-specific because the retained Cline and Ollama
desktop configuration paths are Windows-specific. Capability detection, catalog
selection, and the Python benchmarks are portable; Linux and macOS bootstrap
wrappers are not yet included.

## What is detected

`scripts/detect_capabilities.py` records the operating system, system RAM,
accelerator backend, total and initially available VRAM, Ollama executable, and
the evidence source.

Accelerator evidence is considered in this order:

1. The latest Ollama `inference compute` record. This is authoritative on the
   reference AMD/ROCm host and avoids the Windows WMI 4 GiB integer overflow.
2. `nvidia-smi` on NVIDIA hosts.
3. The 64-bit Windows display-adapter registry value on a fresh AMD or Intel
   host.
4. A conservative 75% unified-memory budget on Apple Silicon.

An explicit `--vram-gib` value overrides the detected total when needed. If no
VRAM evidence is available, recommendation stops and asks for that override; it
never guesses from a GPU product name.

## Recommendation lanes

| Lane | Selection goal |
|---|---|
| `fast` | Prefer the smallest responsive, tool-capable model |
| `balanced` | Balance coding quality, tool use, and context headroom |
| `long_context` | Prefer native context capacity and practical KV-cache headroom |
| `coding_quality` | Prefer agentic-coding specialists that fit the detected host |

The catalog lives at `recommendations/model-catalog.json`. Each entry records an
exact Ollama tag, weight size, native context, minimum VRAM nomination, tool
capabilities, lane scores, and source links.

Catalog sizes only nominate a candidate. Live allocation, exact reported
context, full GPU residency, repeated native tool calls, and bounded
long-context retrieval decide whether it is promoted.

## Role-aware recommendations

Every lane selects one tool-capable `agent` model. The recommender uses the
remaining conservative VRAM budget for optional specialist roles:

- `local-code:best` is the canonical client-facing alias for the validated
  winner on this machine. Client labels include the resolved model, for example
  `Best — Qwen 3.5 9B (Q4_K_M)`.
- `local-code:<catalog-id>` is an immutable, model-specific alias retained for
  reproducibility. Existing `safe`, `daily`, and `max` aliases remain context
  profiles and are not repurposed as model-quality ranks.
- `local-code:autocomplete` uses a compact fill-in-the-middle coding model.
- `local-code:embedding` uses an embedding model for repository indexing and
  retrieval.

Smaller hosts may receive a smaller autocomplete model or no auxiliary role.
Larger hosts receive the largest cataloged specialist that fits the remaining
budget. Setup downloads and publishes only the roles in that host's plan.

The generated `environment_registry` also records distinct `Max`, `Good`, and
`Fast` alternatives that fit the detected VRAM. Those entries use model-specific
aliases and remain unpublished until selected and passed through the normal
benchmark gate. Models without a measured lane score are labeled `Candidate`;
capability validation alone cannot promote one to `Best`.

`OLLAMA_MAX_LOADED_MODELS=1` remains the conservative default, so roles swap
through one residency slot rather than accumulating in VRAM.

## Reference evidence from the 24 GiB host

The committed evidence preserves the original Qwen3.5 9B Q4 balanced result.
These are reference measurements, not fixed recommendations for other machines.

| Lane | Reference recommendation | Contexts | Status |
|---|---|---|---|
| Fast | Qwen3.5 2B Q4 | 32K / 64K / 96K | Requires benchmark |
| Balanced | Qwen3.5 9B Q4 | 128K / 192K / 256K | Previously passed |
| Long context | Qwen3.5 9B Q4 | 128K / 192K / 256K | Previously passed |
| Coding quality | Qwen3-Coder 30B-A3B Q4 | 32K / 64K / 96K | Tight fit; must benchmark |

The specialist lane is an option, not an automatic upgrade. Nominal 19 GiB
weights on a 24 GiB GPU leave much less KV-cache and runtime headroom than the
9B model, which is why the staging gate remains mandatory.

Qwen3.8 27B MTP Q4 is also cataloged for 24 GiB hosts after passing the
allocation, full-GPU-residency, native-tool-use, and long-context gates at
32K / 64K / 96K on the reference Radeon RX 7900 XTX. It remains unscored and
cannot win a recommendation lane until comparative quality is adjudicated.
The retained measurements are under `evidence/qwen38-24gb/`.

## Maintainer workflow

The direct planner and apply script separate read-only planning from explicit
machine changes. Unlike `setup.ps1`, they do not provide an interactive
confirmation.

```powershell
# 1. Inspect detected host capabilities.
python .\scripts\detect_capabilities.py

# 2. Generate or refresh the recommendation.
python .\scripts\recommend_setup.py --lane balanced

# 3. Preview the generated plan. This changes nothing.
.\scripts\apply-adaptive-setup.ps1 -Lane balanced

# 4. Apply when every selected model is already installed.
.\scripts\apply-adaptive-setup.ps1 -Lane balanced -Apply -ConfigureHarnesses

# 5. Or permit downloads for missing selected models.
.\scripts\apply-adaptive-setup.ps1 -Lane balanced -Apply -Pull -ConfigureHarnesses

# 6. Verify the promoted plan and localhost runtime.
.\scripts\verify.ps1 -PlanPath .\results\adaptive-plan.json -Lane balanced
```

Without `-Pull`, direct apply fails if a selected model is absent. Without
`-ConfigureHarnesses`, it validates and promotes aliases but leaves coding-tool
settings unchanged.

## Retained artifacts

Each applied run writes to
`generated/<lane>-<catalog-id>/<timestamp>/`. The directory includes:

- Agent and optional auxiliary-role Modelfiles.
- Previous alias Modelfiles when an alias already existed.
- Allocation, tool-call, role-validation, and long-context results.
- The synthetic canary input and output.
- Generated Codex files.
- Integration snapshots, results, and `INTEGRATION-GUIDE.md`.
- The final `apply-result.json` used for verification and rollback.

## Rollback

Rollback previews its actions unless `-Apply` is supplied:

```powershell
$artifact = (Get-Content .\results\latest-apply.json -Raw | ConvertFrom-Json).artifact_directory
.\scripts\rollback-adaptive-setup.ps1 -ArtifactDirectory $artifact
.\scripts\rollback-adaptive-setup.ps1 -ArtifactDirectory $artifact -Apply
```

It restores prior alias Modelfiles and generated Codex files, rolls back only
Cline fields owned by setup, invokes supported Ollama integration restore flows,
and restores managed config files only when they still match setup's output.
Files changed afterward are left alone for manual resolution.

## Synthetic tier validation

The dependency-free recommendation engine is tested at 4, 6, 8, 12, 16, 20,
24, 32, 40, 48, 80, 96, and 320 GiB. Tests ensure each lane stays inside the
catalog VRAM floor, auxiliary roles fit the remaining budget, contexts remain
ordered, and no context exceeds its model's native limit:

```powershell
cd .\scripts
python -m unittest -v test_recommend_setup.py
```

## Why these candidates

The baseline family comes from the current
[Qwen3.5 Ollama tags](https://ollama.com/library/qwen3.5/tags), which expose tool
use, thinking, and 256K context across compact and larger sizes.
[Qwen3-Coder](https://ollama.com/library/qwen3-coder/tags) supplies the coding
specialist; [Devstral Small 2](https://ollama.com/library/devstral-small-2/tags)
and [gpt-oss](https://ollama.com/library/gpt-oss/tags) are cataloged alternatives.

The policy follows Ollama's guidance that coding-agent workloads need at least
64K context and that larger contexts consume more VRAM
([context documentation](https://docs.ollama.com/context-length)). Q8 KV is
paired with flash attention based on the [Ollama FAQ](https://docs.ollama.com/faq).

Catalog estimates must be refreshed when tags, runtimes, or quantizations
change. A changed tag is unvalidated even when its family and nominal size match
an older successful result.
