#!/usr/bin/env python3
"""Validate autocomplete and embedding role aliases through Ollama's APIs."""

from __future__ import annotations

import argparse
import json
import math
import sys
import urllib.request
from datetime import datetime, timezone
from pathlib import Path
from typing import Any


ENDPOINT = "http://127.0.0.1:11434"


def api(path: str, body: dict[str, Any], timeout: int = 300) -> dict[str, Any]:
    request = urllib.request.Request(
        f"{ENDPOINT}{path}",
        data=json.dumps(body).encode("utf-8"),
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    with urllib.request.urlopen(request, timeout=timeout) as response:
        return json.load(response)


def validate_autocomplete(model: str, context: int) -> dict[str, Any]:
    prompt = "def fibonacci(n):\n    if n < 2:\n        return n\n    "
    suffix = "\n\nassert fibonacci(6) == 8\n"
    response = api(
        "/api/generate",
        {
            "model": model,
            "prompt": prompt,
            "suffix": suffix,
            "stream": False,
            "keep_alive": 0,
            "options": {"temperature": 0, "num_ctx": context, "num_predict": 64},
        },
    )
    completion = str(response.get("response", "")).strip()
    passed = bool(completion) and completion != prompt.strip() and bool(response.get("done", True))
    return {
        "role": "autocomplete",
        "model": model,
        "context": context,
        "status": "PASS" if passed else "FAIL",
        "completion_preview": completion[:240],
        "prompt_eval_count": response.get("prompt_eval_count"),
        "eval_count": response.get("eval_count"),
    }


def validate_embedding(model: str, context: int) -> dict[str, Any]:
    response = api(
        "/api/embed",
        {
            "model": model,
            "input": "Local coding assistants should retrieve the most relevant source files.",
            "keep_alive": 0,
            "options": {"num_ctx": context},
        },
    )
    vectors = response.get("embeddings") or []
    vector = vectors[0] if vectors and isinstance(vectors[0], list) else []
    finite = bool(vector) and all(isinstance(value, (int, float)) and math.isfinite(value) for value in vector)
    return {
        "role": "embedding",
        "model": model,
        "context": context,
        "status": "PASS" if finite else "FAIL",
        "dimensions": len(vector),
    }


def parse_role(value: str) -> tuple[str, str, int]:
    try:
        role, model, context = value.split("=", 2)
        return role, model, int(context)
    except ValueError as error:
        raise argparse.ArgumentTypeError("role must be ROLE=MODEL=CONTEXT") from error


def main() -> int:
    global ENDPOINT
    parser = argparse.ArgumentParser()
    parser.add_argument("--endpoint", default=ENDPOINT)
    parser.add_argument("--role", action="append", type=parse_role, default=[])
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    ENDPOINT = args.endpoint.rstrip("/")
    results = []
    for role, model, context in args.role:
        if role == "autocomplete":
            results.append(validate_autocomplete(model, context))
        elif role == "embedding":
            results.append(validate_embedding(model, context))
        else:
            parser.error(f"unsupported role: {role}")
    payload = {
        "schema_version": 1,
        "captured_at": datetime.now(timezone.utc).isoformat(),
        "endpoint": ENDPOINT,
        "status": "PASS" if all(result["status"] == "PASS" for result in results) else "FAIL",
        "results": results,
    }
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(payload, indent=2))
    return 0 if payload["status"] == "PASS" else 1


if __name__ == "__main__":
    sys.exit(main())
