#!/usr/bin/env python3
"""Tests for arena aggregation and catalog score derivation."""

from __future__ import annotations

import copy
import unittest

from eval_arena import bradley_terry, summarize
from eval_score import blend, rebuild_catalog

MODELS = ("strong", "middle", "weak")


def sweep(winner_by_pair: dict[tuple[str, str], str], rounds: int = 3) -> list[dict]:
    return [
        {"pair_id": f"{pair}-{index}", "models": list(pair), "winner": winner}
        for pair, winner in winner_by_pair.items()
        for index in range(rounds)
    ]


class BradleyTerryTests(unittest.TestCase):
    def test_perfect_separation_stays_finite_and_nonzero(self) -> None:
        verdicts = sweep(
            {
                ("strong", "middle"): "strong",
                ("strong", "weak"): "strong",
                ("middle", "weak"): "middle",
            }
        )
        strength = bradley_terry(MODELS, verdicts)
        for model in MODELS:
            self.assertGreater(strength[model], 0.0, model)
            self.assertLess(strength[model], 1e6, model)
        self.assertGreater(strength["strong"], strength["middle"])
        self.assertGreater(strength["middle"], strength["weak"])

    def test_no_verdicts_leaves_every_model_at_the_prior(self) -> None:
        strength = bradley_terry(MODELS, [])
        self.assertEqual({1.0}, {round(value, 6) for value in strength.values()})

    def test_ties_pull_models_together(self) -> None:
        tied = bradley_terry(("a", "b"), sweep({("a", "b"): "tie"}))
        self.assertAlmostEqual(tied["a"], tied["b"], places=6)

    def test_unknown_models_in_ledger_are_ignored(self) -> None:
        verdicts = [{"pair_id": "x", "models": ["ghost", "phantom"], "winner": "ghost"}]
        strength = bradley_terry(MODELS, verdicts)
        self.assertEqual({1.0}, {round(value, 6) for value in strength.values()})


class SummarizeTests(unittest.TestCase):
    def test_win_rate_counts_ties_as_half(self) -> None:
        standings = summarize(("a", "b"), sweep({("a", "b"): "tie"}, rounds=2))["standings"]
        rates = {row["model"]: row["win_rate"] for row in standings}
        self.assertEqual({"a": 0.5, "b": 0.5}, rates)

    def test_standings_are_ordered_by_strength(self) -> None:
        verdicts = sweep(
            {
                ("strong", "middle"): "strong",
                ("strong", "weak"): "strong",
                ("middle", "weak"): "middle",
            }
        )
        standings = summarize(MODELS, verdicts)["standings"]
        self.assertEqual(["strong", "middle", "weak"], [row["model"] for row in standings])


class BlendTests(unittest.TestCase):
    def test_preference_weight_zero_uses_adherence_alone(self) -> None:
        scored = blend({"m": 0.5}, {"m": 1.0}, weight=0.0)
        self.assertEqual(50, scored["m"]["score"])

    def test_preference_weight_one_uses_preference_alone(self) -> None:
        scored = blend({"m": 0.5}, {"m": 1.0}, weight=1.0)
        self.assertEqual(100, scored["m"]["score"])

    def test_missing_preference_falls_back_to_adherence_and_says_so(self) -> None:
        scored = blend({"m": 0.8}, {}, weight=0.5)
        self.assertEqual(80, scored["m"]["score"])
        self.assertEqual("adherence-only", scored["m"]["basis"])
        self.assertIsNone(scored["m"]["preference"])

    def test_blend_is_the_stated_weighted_average(self) -> None:
        scored = blend({"m": 0.6}, {"m": 0.2}, weight=0.25)
        self.assertEqual(50, scored["m"]["score"])


class RebuildCatalogTests(unittest.TestCase):
    def setUp(self) -> None:
        self.catalog = {
            "schema_version": 2,
            "updated": "2026-01-01",
            "models": [
                {"id": "alpha", "ollama_tag": "alpha:q4", "scores": {"balanced": 70}},
                {"id": "beta", "ollama_tag": "beta:q4", "scores": {"balanced": 50}},
            ],
        }
        self.snapshot = copy.deepcopy(self.catalog)

    def test_does_not_mutate_the_input_catalog(self) -> None:
        rebuild_catalog(self.catalog, "literary", {"alpha:q4": {"score": 88}})
        self.assertEqual(self.snapshot, self.catalog)

    def test_adds_the_lane_score_without_dropping_existing_lanes(self) -> None:
        rebuilt = rebuild_catalog(self.catalog, "literary", {"alpha:q4": {"score": 88}})
        alpha = next(model for model in rebuilt["models"] if model["id"] == "alpha")
        self.assertEqual({"balanced": 70, "literary": 88}, alpha["scores"])

    def test_leaves_unscored_models_without_the_new_lane(self) -> None:
        rebuilt = rebuild_catalog(self.catalog, "literary", {"alpha:q4": {"score": 88}})
        beta = next(model for model in rebuilt["models"] if model["id"] == "beta")
        self.assertNotIn("literary", beta["scores"])

    def test_reports_evaluated_models_absent_from_the_catalog(self) -> None:
        rebuilt = rebuild_catalog(
            self.catalog, "literary", {"alpha:q4": {"score": 88}, "ghost:q4": {"score": 42}}
        )
        self.assertEqual(["ghost:q4"], rebuilt["_unmatched"])


if __name__ == "__main__":
    unittest.main()
