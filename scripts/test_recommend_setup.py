#!/usr/bin/env python3
"""Dependency-free synthetic tests for every supported VRAM tier."""

from __future__ import annotations

import json
import unittest
from pathlib import Path

from recommend_setup import AUXILIARY_ROLES, LANES, alias_prefix, recommend

ROOT = Path(__file__).resolve().parents[1]
CATALOG = json.loads((ROOT / "recommendations" / "model-catalog.json").read_text(encoding="utf-8"))


def capabilities(vram: float) -> dict:
    return {
        "schema_version": 1,
        "platform": {"system": "Synthetic", "ram_gib": max(16, vram * 2)},
        "accelerator": {"name": "synthetic", "backend": "test", "vram_total_gib": vram, "source": "unit test"},
        "warnings": [],
    }


class RecommendationTests(unittest.TestCase):
    def test_supported_vram_tiers_are_in_bounds(self) -> None:
        by_id = {model["id"]: model for model in CATALOG["models"]}
        for vram in (4, 6, 8, 12, 16, 20, 24, 32, 40, 48, 80, 96, 320):
            with self.subTest(vram=vram):
                plan = recommend(CATALOG, capabilities(vram))
                self.assertIsNotNone(plan["selected"])
                for lane in LANES:
                    choice = plan["lanes"][lane]
                    if choice is None:
                        continue  # lane has no measured scores yet; see eval_score.py
                    model = by_id[choice["catalog_id"]]
                    self.assertLessEqual(model["min_vram_gib"], vram)
                    self.assertLessEqual(choice["contexts"]["max"], model["native_context"])
                    self.assertLessEqual(choice["contexts"]["safe"], choice["contexts"]["daily"])
                    self.assertLessEqual(choice["contexts"]["daily"], choice["contexts"]["max"])
                    used_budget = model["min_vram_gib"] + sum(
                        choice["roles"][role]["budget_gib"]
                        for role in AUXILIARY_ROLES
                        if choice["roles"][role]
                    )
                    self.assertLessEqual(used_budget, vram)
                    self.assertEqual(
                        f"{alias_prefix(lane)}:best", choice["roles"]["agent"]["alias"]
                    )

    def test_current_host_preserves_validated_balanced_default(self) -> None:
        plan = recommend(CATALOG, capabilities(24))
        self.assertEqual("qwen35-9b-q4", plan["selected"]["catalog_id"])
        self.assertEqual({"safe": 131072, "daily": 196608, "max": 262144}, plan["selected"]["contexts"])
        self.assertFalse(plan["selected"]["requires_benchmark"])
        self.assertEqual("local-code:best", plan["selected"]["registration"]["alias"])
        self.assertEqual("local-code:qwen35-9b-q4", plan["selected"]["registration"]["model_alias"])
        self.assertEqual("Best — Qwen 3.5 9B (Q4_K_M)", plan["selected"]["registration"]["display_name"])
        self.assertEqual("validated", plan["selected"]["registration"]["status"])
        self.assertEqual("qwen25-coder-3b-base", plan["selected"]["roles"]["autocomplete"]["catalog_id"])
        self.assertEqual("embeddinggemma-300m-q4", plan["selected"]["roles"]["embedding"]["catalog_id"])

    def test_current_host_offers_coding_specialist_lane(self) -> None:
        plan = recommend(CATALOG, capabilities(24), "coding_quality")
        self.assertEqual("qwen3-coder-30b-q4", plan["selected"]["catalog_id"])
        self.assertTrue(plan["selected"]["requires_benchmark"])
        self.assertIsNone(plan["selected"]["roles"]["autocomplete"])
        self.assertIsNone(plan["selected"]["roles"]["embedding"])

    def test_qwen38_candidate_is_cataloged_without_changing_lane_winners(self) -> None:
        candidate = next(model for model in CATALOG["models"] if model["id"] == "qwen38-27b-mtp-q4")
        self.assertEqual("qwen3.8:27b-mtp-q4_K_M", candidate["ollama_tag"])
        self.assertEqual(24, candidate["min_vram_gib"])
        self.assertEqual({}, candidate["scores"])
        self.assertEqual("passed", candidate["validation"]["status"])

        plan = recommend(CATALOG, capabilities(24))
        self.assertEqual("qwen35-9b-q4", plan["selected"]["catalog_id"])
        self.assertNotIn(
            "qwen38-27b-mtp-q4",
            {choice["catalog_id"] for choice in plan["lanes"].values() if choice},
        )
        registry_candidate = next(
            entry for entry in plan["environment_registry"]["entries"]
            if entry["catalog_id"] == "qwen38-27b-mtp-q4"
        )
        self.assertEqual("candidate", registry_candidate["rank"])
        self.assertEqual("Candidate — Qwen 3.8 27B MTP (Q4_K_M)", registry_candidate["display_name"])
        self.assertFalse(registry_candidate["published"])

    def test_environment_registry_has_distinct_ranked_models(self) -> None:
        registry = recommend(CATALOG, capabilities(24))["environment_registry"]
        self.assertEqual("local-code:best", registry["canonical_alias"])
        entries = {entry["rank"]: entry for entry in registry["entries"]}
        self.assertEqual("qwen35-9b-q4", entries["best"]["catalog_id"])
        self.assertEqual("qwen3-coder-30b-q4", entries["max"]["catalog_id"])
        self.assertEqual("qwen35-27b-q4", entries["good"]["catalog_id"])
        self.assertEqual("qwen35-2b-q4", entries["fast"]["catalog_id"])
        self.assertEqual("local-code:qwen35-27b-q4", entries["good"]["alias"])

    def test_auxiliary_aliases_are_stable_when_budget_allows(self) -> None:
        plan = recommend(CATALOG, capabilities(12))
        roles = plan["selected"]["roles"]
        self.assertEqual("local-code:autocomplete", roles["autocomplete"]["alias"])
        self.assertEqual("local-code:embedding", roles["embedding"]["alias"])

    def test_no_vram_refuses_to_guess(self) -> None:
        plan = recommend(CATALOG, {"accelerator": None, "warnings": []})
        self.assertIsNone(plan["selected"])

    def test_unmeasured_lane_yields_no_recommendation_instead_of_a_guess(self) -> None:
        plan = recommend(CATALOG, capabilities(24), "literary")
        self.assertIsNone(plan["selected"])
        self.assertTrue(any("literary" in warning for warning in plan["warnings"]))

    def test_prose_and_coding_lanes_do_not_share_an_alias_namespace(self) -> None:
        coding = recommend(CATALOG, capabilities(24), "balanced")["lanes"]["balanced"]
        self.assertEqual("local-code:best", coding["roles"]["agent"]["alias"])
        self.assertEqual("local-prose", alias_prefix("literary"))
        self.assertEqual("local-arch", alias_prefix("architecture"))
        self.assertNotEqual(alias_prefix("literary"), alias_prefix("balanced"))


if __name__ == "__main__":
    unittest.main(verbosity=2)
