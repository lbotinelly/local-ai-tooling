#!/usr/bin/env python3
"""Blend measured adherence and blind preference into catalog lane scores.

Reads eval_runner.py summaries and the eval_arena.py ledger, produces a lane score
per model, and (only with --write) emits an updated model catalog. The catalog is
rebuilt as a new document rather than mutated in place, and every score it writes
carries provenance naming the runs it came from.
"""

from __future__ import annotations

import argparse
import json
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Mapping, Sequence

ROOT = Path(__file__).resolve().parents[1]
CATALOG = ROOT / "recommendations" / "model-catalog.json"
RESULTS = ROOT / "results" / "evals"
SCORE_CEILING = 100.0


def adherence_by_model(summaries: Sequence[Path], lane: str) -> tuple[dict[str, float], list[str]]:
    """Mean adherence per model across every summary matching the lane."""
    totals: dict[str, list[float]] = {}
    sources: list[str] = []
    for path in summaries:
        document = json.loads(path.read_text(encoding="utf-8"))
        if document.get("suite", {}).get("lane") != lane:
            continue
        sources.append(path.name)
        for report in document.get("reports", []):
            totals.setdefault(str(report["model"]), []).append(float(report["adherence"]))
    return {model: sum(values) / len(values) for model, values in totals.items()}, sources


def preference_by_model(ledger: Path | None) -> tuple[dict[str, float], int]:
    """Bradley-Terry strengths rescaled so the strongest model sits at 1.0."""
    if ledger is None or not ledger.exists():
        return {}, 0
    document = json.loads(ledger.read_text(encoding="utf-8"))
    standings = document.get("standings", [])
    strengths = {
        str(row["model"]): float(row["bradley_terry"])
        for row in standings
        if row.get("bradley_terry") is not None and row.get("comparisons")
    }
    if not strengths:
        return {}, 0
    peak = max(strengths.values()) or 1.0
    return {model: value / peak for model, value in strengths.items()}, len(document.get("verdicts", []))


def blend(
    adherence: Mapping[str, float],
    preference: Mapping[str, float],
    weight: float,
) -> dict[str, dict[str, Any]]:
    """Combine the two signals. Models lacking preference data fall back to adherence."""
    blended: dict[str, dict[str, Any]] = {}
    for model, adherence_value in adherence.items():
        preference_value = preference.get(model)
        if preference_value is None:
            score = adherence_value
            basis = "adherence-only"
        else:
            score = (1.0 - weight) * adherence_value + weight * preference_value
            basis = "adherence+preference"
        blended[model] = {
            "score": int(round(score * SCORE_CEILING)),
            "adherence": round(adherence_value, 4),
            "preference": round(preference_value, 4) if preference_value is not None else None,
            "basis": basis,
        }
    return blended


def rebuild_catalog(catalog: Mapping[str, Any], lane: str, scored: Mapping[str, dict[str, Any]]) -> dict[str, Any]:
    """Return a new catalog document with lane scores applied. Never mutates the input."""
    by_tag = {str(model["ollama_tag"]): model for model in catalog["models"]}
    unmatched = [name for name in scored if name not in by_tag]
    models = [
        {**model, "scores": {**model["scores"], lane: scored[model["ollama_tag"]]["score"]}}
        if model["ollama_tag"] in scored
        else dict(model)
        for model in catalog["models"]
    ]
    return {
        **catalog,
        "updated": datetime.now(timezone.utc).date().isoformat(),
        "models": models,
        "_unmatched": unmatched,
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--lane", required=True, help="lane the scores belong to, e.g. literary")
    parser.add_argument("--summary", type=Path, action="append", required=True, help="repeatable")
    parser.add_argument("--ledger", type=Path, default=RESULTS / "arena-ledger.json")
    parser.add_argument("--catalog", type=Path, default=CATALOG)
    parser.add_argument(
        "--preference-weight",
        type=float,
        default=0.5,
        help="0 trusts only deterministic adherence; 1 trusts only your blind verdicts",
    )
    parser.add_argument("--output", type=Path, default=RESULTS / "lane-scores.json")
    parser.add_argument("--write", action="store_true", help="apply the scores to the model catalog")
    args = parser.parse_args()

    if not 0.0 <= args.preference_weight <= 1.0:
        parser.error("--preference-weight must be between 0 and 1")

    adherence, sources = adherence_by_model(args.summary, args.lane)
    if not adherence:
        parser.error(f"no summaries matched lane {args.lane!r}")
    preference, verdict_count = preference_by_model(args.ledger)
    scored = blend(adherence, preference, args.preference_weight)

    catalog = json.loads(args.catalog.read_text(encoding="utf-8"))
    rebuilt = rebuild_catalog(catalog, args.lane, scored)
    unmatched = rebuilt.pop("_unmatched")

    payload = {
        "schema_version": 1,
        "captured_at": datetime.now(timezone.utc).isoformat(),
        "lane": args.lane,
        "preference_weight": args.preference_weight,
        "provenance": {
            "summaries": sources,
            "arena_verdicts": verdict_count,
            "ledger": str(args.ledger) if args.ledger.exists() else None,
        },
        "scores": dict(sorted(scored.items(), key=lambda row: row[1]["score"], reverse=True)),
        "unmatched_models": unmatched,
        "applied_to_catalog": bool(args.write),
    }
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")

    if args.write:
        args.catalog.write_text(json.dumps(rebuilt, indent=2) + "\n", encoding="utf-8")

    if verdict_count == 0:
        payload["warning"] = "No arena verdicts found; scores rest on deterministic adherence alone."
    if unmatched:
        payload["warning_unmatched"] = (
            f"{len(unmatched)} evaluated model(s) are not in the catalog and were not scored: "
            + ", ".join(unmatched)
        )
    print(json.dumps({key: value for key, value in payload.items() if key != "scores"}, indent=2))
    print(json.dumps(payload["scores"], indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
