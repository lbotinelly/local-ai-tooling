#!/usr/bin/env python3
"""Run a task suite against one or more Ollama models and record measured results.

Produces two artifacts per run: a scored summary of the deterministic checks, and
a generations file that eval_arena.py consumes for blind pairwise adjudication.
Nothing here judges quality; it only measures constraint adherence and throughput.
"""

from __future__ import annotations

import argparse
import json
import sys
import time
import urllib.error
import urllib.request
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from eval_checks import case_score, run_checks

ROOT = Path(__file__).resolve().parents[1]
SUITES = ROOT / "evals" / "suites"
RESULTS = ROOT / "results" / "evals"
ENDPOINT = "http://127.0.0.1:11434"
TIMEOUT = 900


def generate(endpoint: str, model: str, prompt: str, system: str | None, options: dict[str, Any]) -> dict[str, Any]:
    """One non-streaming completion. Returns the raw Ollama payload plus wall time."""
    body: dict[str, Any] = {
        "model": model,
        "prompt": prompt,
        "stream": False,
        "keep_alive": "10m",
        "options": options,
    }
    if system:
        body["system"] = system
    request = urllib.request.Request(
        f"{endpoint}/api/generate",
        data=json.dumps(body).encode("utf-8"),
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    started = time.monotonic()
    with urllib.request.urlopen(request, timeout=TIMEOUT) as response:
        payload = json.load(response)
    payload["_wall_seconds"] = round(time.monotonic() - started, 3)
    return payload


def throughput(payload: dict[str, Any]) -> dict[str, Any]:
    """Ollama reports nanosecond counters; convert to the numbers a human reads."""
    eval_count = payload.get("eval_count") or 0
    eval_duration = payload.get("eval_duration") or 0
    prompt_duration = payload.get("prompt_eval_duration") or 0
    return {
        "eval_tokens": eval_count,
        "tokens_per_second": round(eval_count / (eval_duration / 1e9), 2) if eval_duration else None,
        "time_to_first_token_seconds": round(prompt_duration / 1e9, 3) if prompt_duration else None,
        "wall_seconds": payload.get("_wall_seconds"),
    }


def run_case(endpoint: str, model: str, case: dict[str, Any], defaults: dict[str, Any]) -> dict[str, Any]:
    options = {**defaults.get("options", {}), **case.get("options", {})}
    repeats = int(case.get("repeats", defaults.get("repeats", 1)))
    attempts: list[dict[str, Any]] = []
    for index in range(1, repeats + 1):
        try:
            payload = generate(endpoint, model, case["prompt"], case.get("system"), options)
        except (urllib.error.URLError, TimeoutError, json.JSONDecodeError) as error:
            attempts.append(
                {
                    "attempt": index,
                    "error": f"{type(error).__name__}: {error}",
                    "score": 0.0,
                    "checks": [],
                    "text": "",
                }
            )
            continue
        text = str(payload.get("response", ""))
        results = run_checks(text, case.get("checks", []))
        attempts.append(
            {
                "attempt": index,
                "score": round(case_score(results), 4),
                "checks": [
                    {
                        "type": result.type,
                        "passed": result.passed,
                        "required": result.required,
                        "detail": result.detail,
                    }
                    for result in results
                ],
                "metrics": throughput(payload),
                "text": text,
            }
        )
    scores = [attempt["score"] for attempt in attempts]
    mean = sum(scores) / len(scores) if scores else 0.0
    return {
        "case_id": case["id"],
        "title": case.get("title", case["id"]),
        "repeats": repeats,
        "mean_score": round(mean, 4),
        "worst_score": round(min(scores), 4) if scores else 0.0,
        "consistency": round(1.0 - (max(scores) - min(scores)), 4) if scores else 0.0,
        "attempts": attempts,
    }


def run_suite(endpoint: str, model: str, suite: dict[str, Any]) -> dict[str, Any]:
    defaults = suite.get("defaults", {})
    cases = [run_case(endpoint, model, case, defaults) for case in suite["cases"]]
    scores = [case["mean_score"] for case in cases]
    failures = [
        {"case_id": case["case_id"], "detail": check["detail"]}
        for case in cases
        for attempt in case["attempts"]
        for check in attempt.get("checks", [])
        if check["required"] and not check["passed"]
    ]
    return {
        "model": model,
        "lane": suite["lane"],
        "adherence": round(sum(scores) / len(scores), 4) if scores else 0.0,
        "weakest_case": min(cases, key=lambda case: case["mean_score"])["case_id"] if cases else None,
        "required_check_failures": len(failures),
        "failure_samples": failures[:10],
        "cases": cases,
    }


def strip_text(report: dict[str, Any]) -> dict[str, Any]:
    """Summary artifact carries scores, not prose. Generations live in their own file."""
    return {
        **report,
        "cases": [
            {
                **case,
                "attempts": [
                    {key: value for key, value in attempt.items() if key != "text"}
                    for attempt in case["attempts"]
                ],
            }
            for case in report["cases"]
        ],
    }


def generations(report: dict[str, Any]) -> list[dict[str, Any]]:
    return [
        {
            "lane": report["lane"],
            "case_id": case["case_id"],
            "model": report["model"],
            "attempt": attempt["attempt"],
            "text": attempt.get("text", ""),
        }
        for case in report["cases"]
        for attempt in case["attempts"]
    ]


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--suite", required=True, help="suite name (literary) or path to a suite JSON file")
    parser.add_argument("--model", action="append", required=True, help="repeatable; an Ollama model or alias")
    parser.add_argument("--endpoint", default=ENDPOINT)
    parser.add_argument("--output-dir", type=Path, default=RESULTS)
    args = parser.parse_args()

    path = Path(args.suite) if Path(args.suite).exists() else SUITES / f"{args.suite}.json"
    if not path.exists():
        parser.error(f"suite not found: {args.suite}")
    suite = json.loads(path.read_text(encoding="utf-8"))
    endpoint = args.endpoint.rstrip("/")

    reports = [run_suite(endpoint, model, suite) for model in args.model]
    stamp = datetime.now(timezone.utc)
    summary = {
        "schema_version": 1,
        "captured_at": stamp.isoformat(),
        "endpoint": endpoint,
        "suite": {"lane": suite["lane"], "path": str(path), "cases": len(suite["cases"])},
        "ranking": sorted(
            ({"model": report["model"], "adherence": report["adherence"]} for report in reports),
            key=lambda row: row["adherence"],
            reverse=True,
        ),
        "reports": [strip_text(report) for report in reports],
    }

    slug = stamp.strftime("%Y%m%dT%H%M%SZ")
    args.output_dir.mkdir(parents=True, exist_ok=True)
    summary_path = args.output_dir / f"{suite['lane']}-{slug}-summary.json"
    generations_path = args.output_dir / f"{suite['lane']}-{slug}-generations.json"
    summary_path.write_text(json.dumps(summary, indent=2) + "\n", encoding="utf-8")
    generations_path.write_text(
        json.dumps(
            {
                "schema_version": 1,
                "captured_at": stamp.isoformat(),
                "lane": suite["lane"],
                "items": [item for report in reports for item in generations(report)],
            },
            indent=2,
        )
        + "\n",
        encoding="utf-8",
    )

    print(json.dumps({"ranking": summary["ranking"], "summary": str(summary_path), "generations": str(generations_path)}, indent=2))
    return 0 if all(report["required_check_failures"] == 0 for report in reports) else 1


if __name__ == "__main__":
    sys.exit(main())
