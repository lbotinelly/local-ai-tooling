#!/usr/bin/env python3
"""Deterministic, judgment-free assertions over a model's generated text.

These checks answer only what a machine can settle on its own: did the output
obey the constraints the prompt imposed. They deliberately say nothing about
whether the writing is good or the architecture is sound; that judgment belongs
to blind pairwise adjudication in eval_arena.py.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass
from typing import Any, Callable, Iterable, Mapping, Sequence

WORD_RE = re.compile(r"[0-9A-Za-z][0-9A-Za-z'\-]*")
FENCE_RE = re.compile(r"```(?:[A-Za-z0-9_+-]*)\n(.*?)```", re.DOTALL)
MARKDOWN_RE = re.compile(r"(^\s{0,3}#{1,6}\s)|(```)|(^\s*[-*+]\s)|(\*\*)|(^\s*\|)", re.MULTILINE)
TABLE_DIVIDER_RE = re.compile(r"^\s*\|?\s*:?-{2,}:?\s*(\|\s*:?-{2,}:?\s*)*\|?\s*$")

FLAG_BITS = {"i": re.IGNORECASE, "m": re.MULTILINE, "s": re.DOTALL, "x": re.VERBOSE}


@dataclass(frozen=True)
class CheckResult:
    """One assertion's verdict. Immutable; checks never mutate shared state."""

    type: str
    passed: bool
    detail: str
    required: bool = False


def count_words(text: str) -> int:
    """Words are alphanumeric runs; hyphens and apostrophes stay inside a word."""
    return len(WORD_RE.findall(text))


def _compile(spec: Mapping[str, Any]) -> re.Pattern[str]:
    flags = 0
    for letter in str(spec.get("flags", "")):
        flags |= FLAG_BITS.get(letter, 0)
    return re.compile(str(spec["pattern"]), flags)


def _non_blank_lines(text: str) -> list[str]:
    return [line.strip() for line in text.splitlines() if line.strip()]


def _extract_json(text: str) -> Any:
    """Parse the whole text as JSON, else the first fenced block, else the first object/array."""
    candidates: list[str] = [text.strip()]
    candidates.extend(match.strip() for match in FENCE_RE.findall(text))
    for opener, closer in (("{", "}"), ("[", "]")):
        start, end = text.find(opener), text.rfind(closer)
        if start != -1 and end > start:
            candidates.append(text[start : end + 1])
    for candidate in candidates:
        if not candidate:
            continue
        try:
            return json.loads(candidate)
        except json.JSONDecodeError:
            continue
    raise ValueError("no parsable JSON found")


def _word_count(text: str, spec: Mapping[str, Any]) -> tuple[bool, str]:
    actual = count_words(text)
    low = int(spec.get("min", 0))
    high = int(spec["max"]) if spec.get("max") is not None else None
    ok = actual >= low and (high is None or actual <= high)
    return ok, f"{actual} words (allowed {low}..{'inf' if high is None else high})"


def _forbid_regex(text: str, spec: Mapping[str, Any]) -> tuple[bool, str]:
    hits = _compile(spec).findall(text)
    allowed = int(spec.get("max_hits", 0))
    return len(hits) <= allowed, f"{len(hits)} hits for /{spec['pattern']}/ (allowed {allowed})"


def _require_regex(text: str, spec: Mapping[str, Any]) -> tuple[bool, str]:
    hits = _compile(spec).findall(text)
    least = int(spec.get("min_hits", 1))
    return len(hits) >= least, f"{len(hits)} hits for /{spec['pattern']}/ (need {least})"


def _require_all(text: str, spec: Mapping[str, Any]) -> tuple[bool, str]:
    haystack = text if spec.get("case_sensitive") else text.lower()
    missing = [
        value
        for value in spec["values"]
        if (value if spec.get("case_sensitive") else str(value).lower()) not in haystack
    ]
    return not missing, "missing: " + ", ".join(missing) if missing else "all present"


def _forbid_all(text: str, spec: Mapping[str, Any]) -> tuple[bool, str]:
    haystack = text if spec.get("case_sensitive") else text.lower()
    present = [
        value
        for value in spec["values"]
        if (value if spec.get("case_sensitive") else str(value).lower()) in haystack
    ]
    return not present, "present: " + ", ".join(present) if present else "none present"


def _line_count(text: str, spec: Mapping[str, Any]) -> tuple[bool, str]:
    actual = len(_non_blank_lines(text))
    low = int(spec.get("min", 0))
    high = int(spec["max"]) if spec.get("max") is not None else None
    ok = actual >= low and (high is None or actual <= high)
    return ok, f"{actual} non-blank lines (allowed {low}..{'inf' if high is None else high})"


def _distinct_lines(text: str, spec: Mapping[str, Any]) -> tuple[bool, str]:
    actual = len({line.lower() for line in _non_blank_lines(text)})
    least = int(spec.get("min", 1))
    return actual >= least, f"{actual} distinct lines (need {least})"


def _sections(text: str, spec: Mapping[str, Any]) -> tuple[bool, str]:
    headings = _non_blank_lines(text)
    found = {
        line.lstrip("#").strip().rstrip(":").lower()
        for line in headings
        if line.lstrip().startswith("#")
    }
    missing = [heading for heading in spec["headings"] if str(heading).lower() not in found]
    return not missing, "missing headings: " + ", ".join(missing) if missing else "all headings present"


def _markdown_table(text: str, spec: Mapping[str, Any]) -> tuple[bool, str]:
    lines = _non_blank_lines(text)
    body = 0
    seen_divider = False
    for line in lines:
        if TABLE_DIVIDER_RE.match(line):
            seen_divider = True
            continue
        if seen_divider and line.startswith("|"):
            body += 1
        elif seen_divider:
            seen_divider = False
    least = int(spec.get("min_rows", 1))
    return body >= least, f"{body} table body rows (need {least})"


def _no_markdown(text: str, _spec: Mapping[str, Any]) -> tuple[bool, str]:
    match = MARKDOWN_RE.search(text)
    return match is None, "clean prose" if match is None else f"markdown syntax at offset {match.start()}"


def _json_parses(text: str, _spec: Mapping[str, Any]) -> tuple[bool, str]:
    try:
        _extract_json(text)
    except ValueError as error:
        return False, str(error)
    return True, "parsed"


def _json_array_length(text: str, spec: Mapping[str, Any]) -> tuple[bool, str]:
    try:
        document = _extract_json(text)
    except ValueError as error:
        return False, str(error)
    if not isinstance(document, Mapping) or not isinstance(document.get(spec["key"]), list):
        return False, f"key {spec['key']!r} is not an array"
    actual = len(document[spec["key"]])
    low = int(spec.get("min", 0))
    high = int(spec["max"]) if spec.get("max") is not None else None
    ok = actual >= low and (high is None or actual <= high)
    return ok, f"{actual} items at {spec['key']!r} (allowed {low}..{'inf' if high is None else high})"


CHECKS: dict[str, Callable[[str, Mapping[str, Any]], tuple[bool, str]]] = {
    "word_count": _word_count,
    "forbid_regex": _forbid_regex,
    "require_regex": _require_regex,
    "require_all": _require_all,
    "forbid_all": _forbid_all,
    "line_count": _line_count,
    "distinct_lines": _distinct_lines,
    "sections": _sections,
    "markdown_table": _markdown_table,
    "no_markdown": _no_markdown,
    "json_parses": _json_parses,
    "json_array_length": _json_array_length,
}


def run_checks(text: str, checks: Sequence[Mapping[str, Any]]) -> tuple[CheckResult, ...]:
    """Evaluate every check against text, returning one immutable result each."""
    results: list[CheckResult] = []
    for spec in checks:
        name = str(spec.get("type", ""))
        handler = CHECKS.get(name)
        if handler is None:
            results.append(
                CheckResult(type=name, passed=False, detail=f"unknown check {name!r}", required=True)
            )
            continue
        try:
            passed, detail = handler(text, spec)
        except (KeyError, ValueError, re.error) as error:
            passed, detail = False, f"malformed check spec: {error}"
        results.append(
            CheckResult(type=name, passed=passed, detail=detail, required=bool(spec.get("required")))
        )
    return tuple(results)


def case_score(results: Iterable[CheckResult]) -> float:
    """Fraction of checks passed; any failed required check zeroes the case."""
    materialized = tuple(results)
    if not materialized:
        return 0.0
    if any(result.required and not result.passed for result in materialized):
        return 0.0
    return sum(1 for result in materialized if result.passed) / len(materialized)
