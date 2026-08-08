#!/usr/bin/env python3

from __future__ import annotations

import unittest
from unittest.mock import patch

from validate_role_models import validate_autocomplete, validate_embedding


class RoleModelValidationTests(unittest.TestCase):
    @patch("validate_role_models.api")
    def test_autocomplete_accepts_a_completed_infill(self, mocked_api) -> None:
        mocked_api.return_value = {"response": "return fibonacci(n - 1) + fibonacci(n - 2)", "done": True}
        result = validate_autocomplete("local-code:autocomplete", 32768)
        self.assertEqual("PASS", result["status"])

    @patch("validate_role_models.api")
    def test_autocomplete_rejects_an_empty_completion(self, mocked_api) -> None:
        mocked_api.return_value = {"response": "", "done": True}
        result = validate_autocomplete("local-code:autocomplete", 32768)
        self.assertEqual("FAIL", result["status"])

    @patch("validate_role_models.api")
    def test_embedding_requires_a_finite_nonempty_vector(self, mocked_api) -> None:
        mocked_api.return_value = {"embeddings": [[0.1, -0.2, 0.3]]}
        self.assertEqual("PASS", validate_embedding("local-code:embedding", 2048)["status"])
        mocked_api.return_value = {"embeddings": [[]]}
        self.assertEqual("FAIL", validate_embedding("local-code:embedding", 2048)["status"])


if __name__ == "__main__":
    unittest.main(verbosity=2)
