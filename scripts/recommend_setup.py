#!/usr/bin/env python3
"""Build a deterministic, benchmark-gated local model plan from host capabilities."""

from __future__ import annotations

import argparse
import json
import sys
from datetime import datetime, timezone
from pathlib import Path

from detect_capabilities import default_logs, detect

ROOT = Path(__file__).resolve().parents[1]
DEFAULT_CATALOG = ROOT / "recommendations" / "model-catalog.json"
DEFAULT_OUTPUT = ROOT / "results" / "adaptive-plan.json"
LANES = ("fast", "balanced", "long_context", "coding_quality")
AUXILIARY_ROLES = ("autocomplete", "embedding")


def contexts_for(model: dict, vram_gib: float) -> dict[str, int]:
    profiles = model.get("profiles")
    if profiles:
        choices = [profile for profile in profiles if profile["min_vram_gib"] <= vram_gib]
        if not choices:
            return {}
        profile = max(choices, key=lambda item: item["min_vram_gib"])
        return {key: int(profile[key]) for key in ("safe", "daily", "max")}
    return {key: int(value) for key, value in model["contexts"].items()}


def auxiliary_roles(catalog: dict, model: dict, vram_gib: float) -> tuple[dict[str, dict | None], float]:
    remaining = max(0.0, float(vram_gib) - float(model["min_vram_gib"]))
    selected: dict[str, dict | None] = {}
    for role in AUXILIARY_ROLES:
        eligible = [
            candidate
            for candidate in catalog.get("auxiliary_models", {}).get(role, [])
            if float(candidate["budget_gib"]) <= remaining
        ]
        if not eligible:
            selected[role] = None
            continue
        candidate = max(eligible, key=lambda item: (float(item["budget_gib"]), float(item["weight_gib"])))
        selected[role] = {
            "role": role,
            "catalog_id": candidate["id"],
            "base_model": candidate["ollama_tag"],
            "alias": f"local-code:{role}",
            "weight_gib": candidate["weight_gib"],
            "budget_gib": candidate["budget_gib"],
            "context": int(candidate["context"]),
            "capabilities": candidate["capabilities"],
            "requires_benchmark": True,
        }
        remaining -= float(candidate["budget_gib"])
    return selected, round(remaining, 3)


def model_entry(catalog: dict, model: dict, vram_gib: float, lane: str) -> dict:
    contexts = contexts_for(model, vram_gib)
    validation = model.get("validation")
    validation_applies = bool(validation and vram_gib >= validation["host_vram_gib"])
    aliases = {key: f"local-code:{key}" for key in ("safe", "daily", "max")}
    auxiliary, remaining = auxiliary_roles(catalog, model, vram_gib)
    roles = {
        "agent": {
            "role": "agent",
            "catalog_id": model["id"],
            "base_model": model["ollama_tag"],
            "alias": aliases["daily"],
            "context": contexts["daily"],
            "capabilities": model["capabilities"],
            "requires_benchmark": not validation_applies,
        },
        **auxiliary,
    }
    return {
        "lane": lane,
        "catalog_id": model["id"],
        "base_model": model["ollama_tag"],
        "family": model["family"],
        "weight_gib": model["weight_gib"],
        "min_vram_gib": model["min_vram_gib"],
        "native_context": model["native_context"],
        "contexts": contexts,
        "aliases": aliases,
        "candidate_contexts": sorted(set(contexts.values())),
        "capabilities": model["capabilities"],
        "catalog_score": model["scores"][lane],
        "previously_validated_on_this_tier": validation_applies,
        "requires_benchmark": not validation_applies,
        "roles": roles,
        "auxiliary_budget_remaining_gib": remaining,
    }


def recommend(catalog: dict, capabilities: dict, active_lane: str = "balanced") -> dict:
    accelerator = capabilities.get("accelerator") or {}
    vram = accelerator.get("vram_total_gib")
    warnings = list(capabilities.get("warnings", []))
    lane_results: dict[str, dict | None] = {}
    if not vram:
        warnings.append("No GPU budget is available; no automatic model selection was made.")
    else:
        eligible = [model for model in catalog["models"] if model["min_vram_gib"] <= vram and contexts_for(model, vram)]
        for lane in LANES:
            ranked = sorted(
                eligible,
                key=lambda model: (
                    model["scores"][lane] + (
                        20 if lane in {"balanced", "long_context"}
                        and model.get("validation", {}).get("host_vram_gib", 10**9) <= vram else 0
                    ),
                    model["native_context"],
                    -model["weight_gib"],
                ),
                reverse=True,
            )
            lane_results[lane] = model_entry(catalog, ranked[0], vram, lane) if ranked else None
    selected = lane_results.get(active_lane)
    if selected and selected["requires_benchmark"]:
        warnings.append("The selected model/context is provisional until allocation, GPU residency, tool-use, and canary checks pass.")
    return {
        "schema_version": 1,
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "mode": "recommendation-only",
        "active_lane": active_lane,
        "host": capabilities,
        "lanes": lane_results,
        "selected": selected,
        "apply_policy": {
            "download": "selected agent and enabled auxiliary role models only; alternatives require explicit comparison",
            "promotion": "benchmark-gated",
            "kv_cache": "q8_0",
            "flash_attention": True,
            "num_parallel": 1,
            "max_loaded_models": 1,
        },
        "warnings": warnings,
        "catalog": {"schema_version": catalog["schema_version"], "updated": catalog["updated"], "path": str(DEFAULT_CATALOG)},
    }


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--catalog", type=Path, default=DEFAULT_CATALOG)
    parser.add_argument("--output", type=Path, default=DEFAULT_OUTPUT)
    parser.add_argument("--lane", choices=LANES, default="balanced")
    parser.add_argument("--vram-gib", type=float)
    parser.add_argument("--backend")
    parser.add_argument("--server-log", type=Path, action="append", default=[])
    parser.add_argument("--stdout", action="store_true")
    args = parser.parse_args()
    catalog = json.loads(args.catalog.read_text(encoding="utf-8"))
    capabilities = detect(args.server_log or default_logs(), args.vram_gib, args.backend)
    plan = recommend(catalog, capabilities, args.lane)
    payload = json.dumps(plan, indent=2)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(payload + "\n", encoding="utf-8")
    if args.stdout:
        print(payload)
    else:
        selected = plan["selected"]
        if selected:
            print(f"{args.output}: {selected['base_model']} ({args.lane}), contexts={selected['contexts']}")
        else:
            print(f"{args.output}: no recommendation; pass --vram-gib")
    return 0 if plan["selected"] else 2


if __name__ == "__main__":
    sys.exit(main())
