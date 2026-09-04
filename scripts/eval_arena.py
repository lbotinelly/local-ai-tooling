#!/usr/bin/env python3
"""Blind pairwise adjudication of generated outputs, with Bradley-Terry aggregation.

You are the oracle here, not another model. Grading local candidates with a local
judge of the same class is circular, so this tool anonymises and shuffles outputs,
shows you two at a time, and records which you preferred. Verdicts accumulate in a
resumable ledger so a session can be abandoned and picked up later.
"""

from __future__ import annotations

import argparse
import itertools
import json
import random
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterable, Mapping, Sequence

ROOT = Path(__file__).resolve().parents[1]
RESULTS = ROOT / "results" / "evals"
BT_ITERATIONS = 200
BT_TOLERANCE = 1e-9
# Without regularization a model that wins (or loses) every comparison has no finite
# Bradley-Terry estimate, and a short judging session hits that constantly. Each model
# therefore plays PRIOR_GAMES drawn matches against a virtual opponent of strength 1.0,
# which keeps every estimate finite and non-zero while barely moving a well-sampled one.
PRIOR_GAMES = 2.0
PRIOR_STRENGTH = 1.0


def load_items(paths: Sequence[Path]) -> list[dict[str, Any]]:
    items: list[dict[str, Any]] = []
    for path in paths:
        document = json.loads(path.read_text(encoding="utf-8"))
        items.extend(document.get("items", []))
    return [item for item in items if str(item.get("text", "")).strip()]


def build_pairs(items: Sequence[Mapping[str, Any]], seed: int, limit: int | None) -> list[dict[str, Any]]:
    """One comparison per (case, model-pair), using each model's first attempt."""
    by_case: dict[str, dict[str, Mapping[str, Any]]] = {}
    for item in items:
        by_case.setdefault(str(item["case_id"]), {}).setdefault(str(item["model"]), item)
    pairs: list[dict[str, Any]] = []
    for case_id, per_model in sorted(by_case.items()):
        for left, right in itertools.combinations(sorted(per_model), 2):
            pairs.append(
                {
                    "pair_id": f"{case_id}::{left}::{right}",
                    "case_id": case_id,
                    "models": (left, right),
                }
            )
    rng = random.Random(seed)
    rng.shuffle(pairs)
    return pairs[:limit] if limit else pairs


def bradley_terry(models: Sequence[str], verdicts: Iterable[Mapping[str, Any]]) -> dict[str, float]:
    """Iterative MM estimate of latent strength. Ties count as half a win each."""
    wins = {model: 0.0 for model in models}
    meetings = {model: {other: 0.0 for other in models} for model in models}
    for verdict in verdicts:
        left, right = verdict["models"]
        if left not in wins or right not in wins:
            continue
        meetings[left][right] += 1.0
        meetings[right][left] += 1.0
        if verdict["winner"] == left:
            wins[left] += 1.0
        elif verdict["winner"] == right:
            wins[right] += 1.0
        else:
            wins[left] += 0.5
            wins[right] += 0.5

    strength = {model: 1.0 for model in models}
    for _ in range(BT_ITERATIONS):
        updated: dict[str, float] = {}
        for model in models:
            denominator = sum(
                meetings[model][other] / (strength[model] + strength[other])
                for other in models
                if other != model and meetings[model][other]
            )
            denominator += PRIOR_GAMES / (strength[model] + PRIOR_STRENGTH)
            updated[model] = (wins[model] + PRIOR_GAMES / 2.0) / denominator
        # The prior pins the absolute scale, so the estimate is identified without the
        # per-iteration renormalization a plain MM loop needs.
        shift = max(abs(updated[model] - strength[model]) for model in models)
        strength = updated
        if shift < BT_TOLERANCE:
            break
    return strength


def summarize(models: Sequence[str], verdicts: Sequence[Mapping[str, Any]]) -> dict[str, Any]:
    played = {model: 0 for model in models}
    won = {model: 0.0 for model in models}
    for verdict in verdicts:
        left, right = verdict["models"]
        for model in (left, right):
            if model in played:
                played[model] += 1
        if verdict["winner"] in won:
            won[verdict["winner"]] += 1.0
        elif verdict["winner"] == "tie":
            won[left] = won.get(left, 0.0) + 0.5
            won[right] = won.get(right, 0.0) + 0.5
    strength = bradley_terry(models, verdicts)
    rows = [
        {
            "model": model,
            "comparisons": played[model],
            "win_rate": round(won[model] / played[model], 4) if played[model] else None,
            "bradley_terry": round(strength[model], 4),
        }
        for model in models
    ]
    return {"standings": sorted(rows, key=lambda row: row["bradley_terry"], reverse=True)}


def prompt_for_verdict(index: int, total: int, pair: Mapping[str, Any], texts: Sequence[str]) -> str | None:
    """Render one anonymised comparison. Returns the chosen model name, 'tie', or None to stop."""
    print("\n" + "=" * 78)
    print(f"[{index}/{total}]  case: {pair['case_id']}")
    print("=" * 78)
    for label, text in zip("AB", texts):
        print(f"\n----- OUTPUT {label} " + "-" * 58)
        print(text.strip()[:4000])
    print("\n" + "-" * 78)
    while True:
        answer = input("Better output?  [a]  [b]  [t]ie  [s]kip  [q]uit > ").strip().lower()
        if answer in {"a", "b"}:
            return pair["_shuffled"][0 if answer == "a" else 1]
        if answer in {"t", "tie"}:
            return "tie"
        if answer in {"s", "skip"}:
            return None
        if answer in {"q", "quit"}:
            raise KeyboardInterrupt
        print("  Enter a, b, t, s, or q.")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--generations", type=Path, action="append", required=True, help="repeatable")
    parser.add_argument("--ledger", type=Path, default=RESULTS / "arena-ledger.json")
    parser.add_argument("--seed", type=int, default=1729)
    parser.add_argument("--limit", type=int, help="stop after this many comparisons")
    parser.add_argument("--report-only", action="store_true", help="aggregate the ledger without adjudicating")
    args = parser.parse_args()

    items = load_items(args.generations)
    if not items:
        parser.error("no non-empty generations found")
    models = sorted({str(item["model"]) for item in items})
    lookup = {(str(item["case_id"]), str(item["model"])): str(item["text"]) for item in items}

    ledger: dict[str, Any] = (
        json.loads(args.ledger.read_text(encoding="utf-8"))
        if args.ledger.exists()
        else {"schema_version": 1, "verdicts": []}
    )
    verdicts: list[dict[str, Any]] = list(ledger.get("verdicts", []))
    judged = {verdict["pair_id"] for verdict in verdicts}

    if not args.report_only:
        pending = [pair for pair in build_pairs(items, args.seed, args.limit) if pair["pair_id"] not in judged]
        rng = random.Random(args.seed)
        print(f"{len(pending)} comparisons pending across {len(models)} models. Ctrl-C or 'q' saves and exits.")
        try:
            for position, pair in enumerate(pending, start=1):
                shuffled = list(pair["models"])
                rng.shuffle(shuffled)
                pair["_shuffled"] = shuffled
                texts = [lookup.get((pair["case_id"], model), "") for model in shuffled]
                if not all(text.strip() for text in texts):
                    continue
                winner = prompt_for_verdict(position, len(pending), pair, texts)
                if winner is None:
                    continue
                verdicts.append(
                    {
                        "pair_id": pair["pair_id"],
                        "case_id": pair["case_id"],
                        "models": list(pair["models"]),
                        "winner": winner,
                        "judged_at": datetime.now(timezone.utc).isoformat(),
                    }
                )
        except (KeyboardInterrupt, EOFError):
            print("\nStopping; verdicts so far are saved.")

    payload = {
        "schema_version": 1,
        "updated_at": datetime.now(timezone.utc).isoformat(),
        "models": models,
        "verdicts": verdicts,
        **summarize(models, verdicts),
    }
    args.ledger.parent.mkdir(parents=True, exist_ok=True)
    args.ledger.write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")
    print("\n" + json.dumps({"standings": payload["standings"], "verdicts": len(verdicts)}, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
