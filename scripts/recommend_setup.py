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
LANES = ("fast", "balanced", "long_context", "coding_quality", "literary", "architecture")
AUXILIARY_ROLES = ("autocomplete", "embedding")

# Lanes publish into separate alias namespaces so a prose lane and a coding lane can
# coexist as live endpoints instead of overwriting each other's local-code:* aliases.
LANE_ALIAS_PREFIX = {
    "fast": "local-code",
    "balanced": "local-code",
    "long_context": "local-code",
    "coding_quality": "local-code",
    "literary": "local-prose",
    "architecture": "local-arch",
}
DEFAULT_ALIAS_PREFIX = "local-code"
RANK_LABELS = {
    "best": "Best",
    "max": "Max",
    "good": "Good",
    "fast": "Fast",
    "candidate": "Candidate",
}


def alias_prefix(lane: str) -> str:
    return LANE_ALIAS_PREFIX.get(lane, DEFAULT_ALIAS_PREFIX)


def model_alias(model: dict, prefix: str) -> str:
    return f"{prefix}:{model['id']}"


def model_status(model: dict, vram_gib: float, lane: str) -> str:
    if lane not in model.get("scores", {}):
        return "candidate"
    validation = model.get("validation", {})
    if validation.get("status") == "passed" and validation.get("host_vram_gib", float("inf")) <= vram_gib:
        return "validated"
    return "provisional"


def registration_entry(
    model: dict,
    vram_gib: float,
    lane: str,
    rank: str,
    *,
    primary: bool = False,
) -> dict:
    prefix = alias_prefix(lane)
    contexts = contexts_for(model, vram_gib)
    immutable_alias = model_alias(model, prefix)
    return {
        "rank": rank,
        "rank_label": RANK_LABELS[rank],
        "alias": f"{prefix}:best" if primary else immutable_alias,
        "model_alias": immutable_alias,
        "display_name": f"{RANK_LABELS[rank]} — {model['display_name']}",
        "model_display_name": model["display_name"],
        "catalog_id": model["id"],
        "base_model": model["ollama_tag"],
        "context": contexts["daily"],
        "status": model_status(model, vram_gib, lane),
        "published": primary,
    }


def contexts_for(model: dict, vram_gib: float) -> dict[str, int]:
    profiles = model.get("profiles")
    if profiles:
        choices = [profile for profile in profiles if profile["min_vram_gib"] <= vram_gib]
        if not choices:
            return {}
        profile = max(choices, key=lambda item: item["min_vram_gib"])
        return {key: int(profile[key]) for key in ("safe", "daily", "max")}
    return {key: int(value) for key, value in model["contexts"].items()}


def auxiliary_roles(
    catalog: dict, model: dict, vram_gib: float, prefix: str = DEFAULT_ALIAS_PREFIX
) -> tuple[dict[str, dict | None], float]:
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
            "alias": f"{prefix}:{role}",
            "display_name": candidate["display_name"],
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
    prefix = alias_prefix(lane)
    aliases = {key: f"{prefix}:{key}" for key in ("safe", "daily", "max")}
    registration = registration_entry(model, vram_gib, lane, "best", primary=True)
    auxiliary, remaining = auxiliary_roles(catalog, model, vram_gib, prefix)
    roles = {
        "agent": {
            "role": "agent",
            "catalog_id": model["id"],
            "base_model": model["ollama_tag"],
            "alias": registration["alias"],
            "display_name": registration["display_name"],
            "model_alias": registration["model_alias"],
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
        "registration": registration,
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
    eligible: list[dict] = []
    if not vram:
        warnings.append("No GPU budget is available; no automatic model selection was made.")
    else:
        eligible = [model for model in catalog["models"] if model["min_vram_gib"] <= vram and contexts_for(model, vram)]
        for lane in LANES:
            # Scores are sparse on purpose: a lane with no measured scores yields no
            # recommendation rather than a guess. Run the eval harness to populate one.
            scored = [model for model in eligible if lane in model.get("scores", {})]
            ranked = sorted(
                scored,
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
    if vram and selected is None:
        warnings.append(
            f"No cataloged model carries a '{active_lane}' score yet. "
            f"Run scripts/eval_runner.py and scripts/eval_score.py to measure one."
        )
    if selected and selected["requires_benchmark"]:
        warnings.append("The selected model/context is provisional until allocation, GPU residency, tool-use, and canary checks pass.")
    registry_entries: list[dict] = []
    if selected and vram:
        by_id = {model["id"]: model for model in eligible}
        selected_model = by_id[selected["catalog_id"]]
        registry_entries.append(registration_entry(selected_model, vram, active_lane, "best", primary=True))
        used = {selected_model["id"]}
        rank_sources = (
            ("max", "coding_quality"),
            ("good", active_lane),
            ("fast", "fast"),
        )
        for rank, score_lane in rank_sources:
            ranked = sorted(
                (model for model in eligible if score_lane in model.get("scores", {}) and model["id"] not in used),
                key=lambda model: (model["scores"][score_lane], model["native_context"], -model["weight_gib"]),
                reverse=True,
            )
            if ranked:
                registry_entries.append(registration_entry(ranked[0], vram, active_lane, rank))
                used.add(ranked[0]["id"])
        for model in eligible:
            if model["id"] not in used and active_lane not in model.get("scores", {}):
                registry_entries.append(registration_entry(model, vram, active_lane, "candidate"))
    return {
        "schema_version": 2,
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "mode": "recommendation-only",
        "active_lane": active_lane,
        "host": capabilities,
        "lanes": lane_results,
        "selected": selected,
        "environment_registry": {
            "category": alias_prefix(active_lane).removeprefix("local-"),
            "canonical_alias": selected["registration"]["alias"] if selected else None,
            "entries": registry_entries,
        },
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
            reason = plan["warnings"][-1] if plan["warnings"] else "pass --vram-gib"
            print(f"{args.output}: no recommendation; {reason}")
    return 0 if plan["selected"] else 2


if __name__ == "__main__":
    sys.exit(main())
