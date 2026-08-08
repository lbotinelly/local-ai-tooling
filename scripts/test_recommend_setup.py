#!/usr/bin/env python3
"""Dependency-free synthetic tests for every supported VRAM tier."""

from __future__ import annotations

import json
import unittest
from pathlib import Path

from recommend_setup import AUXILIARY_ROLES, LANES, recommend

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
                    self.assertEqual("local-code:daily", choice["roles"]["agent"]["alias"])

    def test_current_host_preserves_validated_balanced_default(self) -> None:
        plan = recommend(CATALOG, capabilities(24))
        self.assertEqual("qwen35-9b-q4", plan["selected"]["catalog_id"])
        self.assertEqual({"safe": 131072, "daily": 196608, "max": 262144}, plan["selected"]["contexts"])
        self.assertFalse(plan["selected"]["requires_benchmark"])
        self.assertEqual("qwen25-coder-3b-base", plan["selected"]["roles"]["autocomplete"]["catalog_id"])
        self.assertEqual("embeddinggemma-300m-q4", plan["selected"]["roles"]["embedding"]["catalog_id"])

    def test_current_host_offers_coding_specialist_lane(self) -> None:
        plan = recommend(CATALOG, capabilities(24), "coding_quality")
        self.assertEqual("qwen3-coder-30b-q4", plan["selected"]["catalog_id"])
        self.assertTrue(plan["selected"]["requires_benchmark"])
        self.assertIsNone(plan["selected"]["roles"]["autocomplete"])
        self.assertIsNone(plan["selected"]["roles"]["embedding"])

    def test_auxiliary_aliases_are_stable_when_budget_allows(self) -> None:
        plan = recommend(CATALOG, capabilities(12))
        roles = plan["selected"]["roles"]
        self.assertEqual("local-code:autocomplete", roles["autocomplete"]["alias"])
        self.assertEqual("local-code:embedding", roles["embedding"]["alias"])

    def test_no_vram_refuses_to_guess(self) -> None:
        plan = recommend(CATALOG, {"accelerator": None, "warnings": []})
        self.assertIsNone(plan["selected"])


if __name__ == "__main__":
    unittest.main(verbosity=2)
