#!/usr/bin/env python3
"""Tests for the deterministic evaluation check engine."""

from __future__ import annotations

import unittest

from eval_checks import CheckResult, case_score, count_words, run_checks


class CountWordsTests(unittest.TestCase):
    def test_counts_hyphenated_and_apostrophes_as_single_words(self) -> None:
        self.assertEqual(count_words("a well-worn coat isn't cheap"), 5)

    def test_ignores_standalone_punctuation_and_markdown_marks(self) -> None:
        self.assertEqual(count_words("## Title\n\n- one\n- two\n"), 3)

    def test_empty_text_is_zero(self) -> None:
        self.assertEqual(count_words("   \n\t "), 0)


class WordCountCheckTests(unittest.TestCase):
    def test_within_inclusive_bounds_passes(self) -> None:
        results = run_checks("one two three", [{"type": "word_count", "min": 3, "max": 3}])
        self.assertEqual([result.passed for result in results], [True])

    def test_below_minimum_fails_and_reports_actual(self) -> None:
        results = run_checks("one two", [{"type": "word_count", "min": 3, "max": 5}])
        self.assertFalse(results[0].passed)
        self.assertIn("2", results[0].detail)

    def test_missing_max_treated_as_unbounded(self) -> None:
        results = run_checks("a b c d", [{"type": "word_count", "min": 2}])
        self.assertTrue(results[0].passed)


class RegexCheckTests(unittest.TestCase):
    def test_forbid_regex_passes_when_hits_within_allowance(self) -> None:
        spec = {"type": "forbid_regex", "pattern": r"\b\w+ly\b", "flags": "i", "max_hits": 1}
        results = run_checks("She quickly left.", [spec])
        self.assertTrue(results[0].passed)

    def test_forbid_regex_fails_when_hits_exceed_allowance(self) -> None:
        spec = {"type": "forbid_regex", "pattern": r"\b\w+ly\b", "flags": "i", "max_hits": 1}
        results = run_checks("She quickly and softly left.", [spec])
        self.assertFalse(results[0].passed)
        self.assertIn("2", results[0].detail)

    def test_forbid_regex_defaults_to_zero_allowed_hits(self) -> None:
        results = run_checks("nope", [{"type": "forbid_regex", "pattern": "nope"}])
        self.assertFalse(results[0].passed)

    def test_require_regex_needs_at_least_one_hit(self) -> None:
        results = run_checks("Chapter 4 begins", [{"type": "require_regex", "pattern": r"Chapter \d+"}])
        self.assertTrue(results[0].passed)

    def test_require_regex_fails_without_hit(self) -> None:
        results = run_checks("no heading here", [{"type": "require_regex", "pattern": r"Chapter \d+"}])
        self.assertFalse(results[0].passed)


class LiteralCheckTests(unittest.TestCase):
    def test_require_all_is_case_insensitive_by_default(self) -> None:
        results = run_checks("Postgres and Redis", [{"type": "require_all", "values": ["postgres", "redis"]}])
        self.assertTrue(results[0].passed)

    def test_require_all_reports_only_missing_values(self) -> None:
        results = run_checks("Postgres only", [{"type": "require_all", "values": ["postgres", "redis"]}])
        self.assertFalse(results[0].passed)
        self.assertIn("redis", results[0].detail)
        self.assertNotIn("postgres", results[0].detail)

    def test_forbid_all_fails_on_any_present_value(self) -> None:
        results = run_checks("we should use Kafka", [{"type": "forbid_all", "values": ["kafka", "rabbitmq"]}])
        self.assertFalse(results[0].passed)
        self.assertIn("kafka", results[0].detail)


class StructureCheckTests(unittest.TestCase):
    def test_line_count_ignores_blank_lines(self) -> None:
        results = run_checks("a\n\nb\n\nc\n", [{"type": "line_count", "min": 3, "max": 3}])
        self.assertTrue(results[0].passed)

    def test_sections_requires_every_heading(self) -> None:
        text = "## Context\nx\n## Decision\ny\n## Consequences\nz"
        spec = {"type": "sections", "headings": ["Context", "Decision", "Consequences"]}
        self.assertTrue(run_checks(text, [spec])[0].passed)

    def test_sections_fails_when_heading_is_plain_text(self) -> None:
        text = "Context\nx\n## Decision\ny"
        spec = {"type": "sections", "headings": ["Context", "Decision"]}
        result = run_checks(text, [spec])[0]
        self.assertFalse(result.passed)
        self.assertIn("Context", result.detail)

    def test_markdown_table_counts_body_rows_only(self) -> None:
        text = "| a | b |\n| --- | --- |\n| 1 | 2 |\n| 3 | 4 |\n"
        self.assertTrue(run_checks(text, [{"type": "markdown_table", "min_rows": 2}])[0].passed)
        self.assertFalse(run_checks(text, [{"type": "markdown_table", "min_rows": 3}])[0].passed)

    def test_no_markdown_rejects_fences_and_headings(self) -> None:
        self.assertFalse(run_checks("## hi", [{"type": "no_markdown"}])[0].passed)
        self.assertFalse(run_checks("```py\nx\n```", [{"type": "no_markdown"}])[0].passed)
        self.assertTrue(run_checks("Just prose, plainly set.", [{"type": "no_markdown"}])[0].passed)

    def test_distinct_lines_counts_unique_non_blank_lines(self) -> None:
        text = "same\nsame\nother\n"
        self.assertTrue(run_checks(text, [{"type": "distinct_lines", "min": 2}])[0].passed)
        self.assertFalse(run_checks(text, [{"type": "distinct_lines", "min": 3}])[0].passed)


class JsonCheckTests(unittest.TestCase):
    def test_json_parses_accepts_fenced_json(self) -> None:
        text = 'Here it is:\n```json\n{"a": 1}\n```'
        self.assertTrue(run_checks(text, [{"type": "json_parses"}])[0].passed)

    def test_json_parses_rejects_prose(self) -> None:
        self.assertFalse(run_checks("not json at all", [{"type": "json_parses"}])[0].passed)

    def test_json_array_length_bounds(self) -> None:
        text = '{"options": [1, 2, 3]}'
        spec = {"type": "json_array_length", "key": "options", "min": 3, "max": 3}
        self.assertTrue(run_checks(text, [spec])[0].passed)

    def test_json_array_length_fails_on_wrong_count(self) -> None:
        text = '{"options": [1, 2]}'
        spec = {"type": "json_array_length", "key": "options", "min": 3, "max": 3}
        result = run_checks(text, [spec])[0]
        self.assertFalse(result.passed)
        self.assertIn("2", result.detail)


class UnknownCheckTests(unittest.TestCase):
    def test_unknown_check_type_fails_loudly_rather_than_silently_passing(self) -> None:
        result = run_checks("anything", [{"type": "does_not_exist"}])[0]
        self.assertFalse(result.passed)
        self.assertIn("unknown check", result.detail)


class CaseScoreTests(unittest.TestCase):
    def test_score_is_fraction_of_passing_checks(self) -> None:
        results = (
            CheckResult(type="a", passed=True, detail=""),
            CheckResult(type="b", passed=False, detail=""),
            CheckResult(type="c", passed=True, detail=""),
            CheckResult(type="d", passed=True, detail=""),
        )
        self.assertEqual(case_score(results), 0.75)

    def test_empty_check_list_scores_zero(self) -> None:
        self.assertEqual(case_score(()), 0.0)

    def test_required_failure_zeroes_the_case(self) -> None:
        results = (
            CheckResult(type="a", passed=True, detail=""),
            CheckResult(type="b", passed=False, detail="", required=True),
            CheckResult(type="c", passed=True, detail=""),
        )
        self.assertEqual(case_score(results), 0.0)


if __name__ == "__main__":
    unittest.main()
