# Task evaluation harness

Compare local models on work that is not coding — literary craft, solution
architecture — and turn the results into catalog lane scores that are measured
rather than guessed.

## Why this is separate from the setup validation

The existing gates in `scripts/` answer capability questions with objective
oracles: did the tool call parse, was the needle retrieved, did the model stay
resident on the GPU. "Is this prose good" and "is this architecture sound" have
no such oracle, so they need a different method.

This harness splits evaluation into three tiers and never blurs them:

| Tier | What it measures | Oracle | Tool |
|---|---|---|---|
| 1 | Constraint adherence | Code | `eval_runner.py` |
| 2 | Quality preference | You | `eval_arena.py` |
| 3 | Throughput and latency | Ollama counters | `eval_runner.py` |

**There is deliberately no LLM judge.** Grading 27B local candidates with a 27B
local judge is circular: the judge shares the failure modes of the things it is
grading. Tier 2 asks you instead, and keeps the sample size honest by showing
outputs blind.

Tier 1 carries more weight than it first appears. A model that cannot hold
"110 to 130 words, second person, no `-ly` adverbs, no dialogue" is unusable for
prose work whatever its taste, and the same discipline predicts whether an
architecture answer will respect stated constraints instead of quietly relaxing
them.

## Suites

| Suite | Cases | Probes |
|---|---|---|
| `suites/literary.json` | 6 | compound constraint, register transfer with fact preservation, fixed form, banned-phrase freshness, long-form structural callback, line-level editorial specificity |
| `suites/architecture.json` | 6 | ADR format, comparison table with failure modes, machine-readable trade-offs, refusal to violate hard constraints, failure enumeration, resisting unrequested scope |
| `suites/coding.json` | 3 | signature adherence, structured refactor plan, defect localization |

The coding suite is small on purpose — the tool-call and long-context gates
already cover agentic coding. It exists only so coding scores are commensurable
with the other lanes.

Checks are declarative. Every `type` is implemented in `scripts/eval_checks.py`
and covered by `scripts/test_eval_checks.py`. An unknown check type fails loudly
rather than silently passing, so a typo in a suite can never inflate a score.

A check marked `"required": true` zeroes the whole case when it fails. Use it for
constraints where partial credit would be misleading — a design that recommends a
prohibited cloud service has not "mostly" satisfied the brief.

## Running it

```powershell
# 1. Measure constraint adherence and throughput across candidates.
python .\scripts\eval_runner.py --suite literary `
  --model qwen3.5:27b-q4_K_M --model gpt-oss:20b --model qwen3.5:9b-q4_K_M
```

This writes two artifacts to `results/evals/`: a `-summary.json` carrying scores
without prose, and a `-generations.json` carrying the outputs for adjudication.

```powershell
# 2. Judge quality blind. Resumable; 'q' or Ctrl-C saves and exits.
python .\scripts\eval_arena.py --generations .\results\evals\literary-<stamp>-generations.json
```

Outputs are anonymised and shuffled with a fixed seed, so you cannot tell which
model produced which text and reruns present the same pairs. Verdicts accumulate
in `results/evals/arena-ledger.json` and aggregate through a regularized
Bradley-Terry model.

```powershell
# 3. Derive lane scores. Prints them; writes to the catalog only with --write.
python .\scripts\eval_score.py --lane literary `
  --summary .\results\evals\literary-<stamp>-summary.json --write
```

`--preference-weight` sets the blend: `0` trusts only deterministic adherence,
`1` only your blind verdicts, default `0.5`.

## How this reaches the lane selector

`recommend_setup.py` gained two lanes, `literary` and `architecture`, publishing
into their own alias namespaces:

| Lane | Alias prefix |
|---|---|
| `fast`, `balanced`, `long_context`, `coding_quality` | `local-code:` |
| `literary` | `local-prose:` |
| `architecture` | `local-arch:` |

They were previously all `local-code:`, which meant two lanes could not coexist
as live endpoints — promoting one silently overwrote the other.

Lane scores are now **sparse**. A model carries a score only for lanes it has
been measured on, and a lane with no scored models returns no recommendation plus
a warning naming the tools to run. This is why no `literary` or `architecture`
scores ship in the catalog: inventing them would defeat the purpose of measuring.

## Interpreting a small sample

Bradley-Terry with few comparisons is noisy, and a session with no upsets has no
finite unregularized estimate at all. Each model therefore plays two drawn
matches against a virtual opponent of strength 1.0, which keeps every estimate
finite while barely moving a well-sampled one. A model with a 50% win rate lands
at exactly 1.0.

Roughly 20 comparisons per model separates clear differences; below that, treat
the ordering as a hint and the deterministic adherence number as the firmer
signal.
