# Hardware-adaptive local model setup

This project turns detected host capabilities into a repeatable recommendation
and validation workflow. Detection and planning are read-only. Applying a plan
never downloads a model unless `-Pull` is supplied, and it does not redirect a
coding tool unless every selected role passes validation and integration
configuration is requested.

## Fresh-machine bootstrap (Windows)

`setup.ps1` is the friendly entry point for a clean
Windows 10/11 machine. It first shows a numbered plan and asks for confirmation.
If approved, it installs Python, Ollama, VS Code,
the tested Cline extension, Node.js and Codex only when each is absent;
persists the local-only Ollama settings; detects VRAM after Ollama starts;
downloads only the selected role models; runs the full staging gate; and
configures Cline, Codex, and other detected supported harnesses:

```powershell
.\setup.ps1
```

No second command is required. Answering anything other than `y` or `yes`
cancels without making changes.

Options include `-Lane coding_quality`, `-ModelsPath D:\AI\Models`,
`-InstallCline:$false`, and `-InstallCodex:$false`. The script uses WinGet for
missing applications and fails rather than silently substituting packages when
WinGet/App Installer is unavailable. A missing Cline extension is installed at
the tested `saoudrizwan.claude-dev@4.1.6` layout; an existing version is never
downgraded. Reload VS Code once after bootstrap when the versioned adapter was
used so its extension host reads the persisted local provider state.
Integrations that require an in-app choice, including Xcode, are retained as
short guided steps instead of being changed through private state.

The bootstrap is currently Windows-specific because the retained Cline and
Ollama desktop configuration paths are Windows-specific. Capability detection,
catalog selection and Python benchmark tools are portable; Linux/macOS install
wrappers remain future work.

## What is detected

`scripts/detect_capabilities.py` records the operating system, system RAM,
accelerator backend, total VRAM, initially available VRAM, Ollama executable and
the evidence source. Detection order is:

1. The latest Ollama `inference compute` record. This is authoritative on the
   present AMD/ROCm host and avoids the Windows WMI 4 GiB integer overflow.
2. `nvidia-smi` on NVIDIA hosts.
3. The 64-bit Windows display-adapter registry value on a fresh AMD/Intel host.
4. A conservative 75% unified-memory budget on Apple Silicon.
5. An explicit `--vram-gib` override when automatic evidence is unavailable.

The recommendation is refused when VRAM cannot be detected; it never silently
guesses from the GPU product name.

## Recommendation lanes

- `fast`: favors the smallest responsive tool-capable model.
- `balanced`: favors broad coding/tool quality while preserving context and
  previously measured configurations.
- `long_context`: favors native context capacity and practical KV headroom.
- `coding_quality`: favors agentic-coding specialists.

The catalog is `recommendations/model-catalog.json`. Every entry includes its
exact Ollama tag, weight size, native context, minimum VRAM nomination, tool
capabilities, lane scores, and source links. Static sizes only nominate a
candidate. Ollama allocation, exact reported context, 100% GPU residency,
repeated tool calls and bounded long-context retrieval decide whether it is
safe to promote.

The committed 24 GiB reference evidence deliberately preserves the proven
Qwen3.5 9B Q4 balanced profile:

| Lane | Current 24 GiB recommendation | Contexts | Status |
|---|---|---|---|
| Fast | Qwen3.5 2B Q4 | 32K / 64K / 96K | Must benchmark |
| Balanced | Qwen3.5 9B Q4 | 128K / 192K / 256K | Previously passed |
| Long context | Qwen3.5 9B Q4 | 128K / 192K / 256K | Previously passed |
| Coding quality | Qwen3-Coder 30B-A3B Q4 | 32K / 64K / 96K | Tight fit; must benchmark |

The specialist lane is an option, not an automatic replacement. A nominal
19 GiB weight on a 24 GiB GPU leaves much less KV/runtime headroom than the
current 9B model, so the staging gate is essential.

## Role-aware recommendations

Every lane always selects one tool-capable `agent` model. The recommender then
uses the remaining conservative VRAM budget for two optional specialist roles:

- `local-code:autocomplete` uses a compact Qwen2.5-Coder base model with
  fill-in-the-middle support.
- `local-code:embedding` uses EmbeddingGemma for repository indexing and RAG.

Smaller hosts may receive a smaller autocomplete model or no auxiliary role at
all. Larger hosts receive the largest cataloged specialist that fits the
remaining budget. Setup downloads and publishes only the roles in that
machine's generated plan. `OLLAMA_MAX_LOADED_MODELS=1` remains the conservative
default, so roles swap rather than accumulating in VRAM.

## Step-by-step usage

From the repository root:

```powershell
# 1. Detect this host without changing it.
python .\scripts\detect_capabilities.py

# 2. Generate/refresh the plan. Use --lane coding_quality to change the active lane.
python .\scripts\recommend_setup.py --lane balanced

# 3. Inspect exactly what apply would do. This downloads and changes nothing.
.\scripts\apply-adaptive-setup.ps1 -Lane balanced

# 4. Apply an already-installed selection, stage aliases, and run every gate.
.\scripts\apply-adaptive-setup.ps1 -Lane balanced -Apply

# 5. If and only if selected role models are absent, permit those planned pulls.
.\scripts\apply-adaptive-setup.ps1 -Lane coding_quality -Apply -Pull

# 6. After successful validation, optionally configure all detected harnesses.
.\scripts\apply-adaptive-setup.ps1 -Lane balanced -Apply -ConfigureHarnesses

# 7. Verify the promoted plan. Live Ollama remains localhost-only by default.
.\scripts\verify.ps1 -PlanPath .\results\adaptive-plan.json -Lane balanced
```

Apply artifacts are retained under
`generated/<lane>-<catalog-id>/<timestamp>/`: all three agent Modelfiles, any
auxiliary-role Modelfiles, preexisting alias Modelfiles
when present, raw allocation results, tool-call and role-validation results,
the synthetic canary and result, generated Codex files, configuration
snapshots, the integration handoff guide, and `apply-result.json`.

Rollback is a dry run unless `-Apply` is supplied. It restores any prior
generic alias Modelfiles and generated Codex files, rolls back only Cline's six
changed fields, calls supported Ollama integration restore flows, and restores
managed config files only when they have not changed since setup. User changes
made afterward are never overwritten automatically:

```powershell
$artifact = (Get-Content .\results\latest-apply.json -Raw | ConvertFrom-Json).artifact_directory
.\scripts\rollback-adaptive-setup.ps1 -ArtifactDirectory $artifact
.\scripts\rollback-adaptive-setup.ps1 -ArtifactDirectory $artifact -Apply
```

## Synthetic tier validation

The recommendation engine is dependency-free and tested at 4, 6, 8, 12, 16,
20, 24, 32, 40, 48, 80, 96 and 320 GiB. The test asserts that every lane stays
inside the catalog's VRAM floor, auxiliary roles remain within the remaining
budget, every context is ordered, and no context exceeds the model's native
limit:

```powershell
cd .\scripts
python -m unittest -v test_recommend_setup.py
```

## Why these candidates

The baseline family comes from the current [Qwen3.5 Ollama tags](https://ollama.com/library/qwen3.5/tags),
which expose tools, thinking and 256K context across compact and larger sizes.
[Qwen3-Coder](https://ollama.com/library/qwen3-coder/tags) supplies the agentic
coding specialist; [Devstral Small 2](https://ollama.com/library/devstral-small-2/tags)
and [gpt-oss](https://ollama.com/library/gpt-oss/tags) are cataloged alternatives.
The policy follows Ollama's guidance that coding/agent workloads need at least
64K context and that larger contexts consume more VRAM
([context documentation](https://docs.ollama.com/context-length)). Q8 KV is
paired with flash attention based on the [Ollama FAQ](https://docs.ollama.com/faq).

Catalog estimates must be refreshed when tags, runtimes or quantizations
change. A changed tag is always treated as unvalidated even when its family and
nominal size match an older successful result.
