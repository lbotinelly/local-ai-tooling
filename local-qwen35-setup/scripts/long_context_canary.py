#!/usr/bin/env python3
"""Run a reproducible, private-data-free long-context retrieval canary."""

from __future__ import annotations

import argparse
import ctypes
import hashlib
import json
import random
import re
import time
import urllib.request
from pathlib import Path


ENDPOINT = "http://127.0.0.1:11434"
MODEL = "qwen35-tools:daily"
ROOT = Path(__file__).resolve().parents[1]
RESULTS = ROOT / "results"
SEED = 3509
LINE_COUNT = 1820
NEEDLE_INDEXES = [round(LINE_COUNT * fraction) for fraction in (0.10, 0.50, 0.90)]


class MEMORYSTATUSEX(ctypes.Structure):
    _fields_ = [
        ("dwLength", ctypes.c_ulong),
        ("dwMemoryLoad", ctypes.c_ulong),
        ("ullTotalPhys", ctypes.c_ulonglong),
        ("ullAvailPhys", ctypes.c_ulonglong),
        ("ullTotalPageFile", ctypes.c_ulonglong),
        ("ullAvailPageFile", ctypes.c_ulonglong),
        ("ullTotalVirtual", ctypes.c_ulonglong),
        ("ullAvailVirtual", ctypes.c_ulonglong),
        ("ullAvailExtendedVirtual", ctypes.c_ulonglong),
    ]


def memory_status() -> dict[str, int]:
    status = MEMORYSTATUSEX()
    status.dwLength = ctypes.sizeof(status)
    if not ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(status)):
        raise ctypes.WinError()
    return {
        "total_bytes": status.ullTotalPhys,
        "available_bytes": status.ullAvailPhys,
        "used_bytes": status.ullTotalPhys - status.ullAvailPhys,
    }


def api(path: str, body: dict | None = None, timeout: int = 1800) -> dict:
    data = None if body is None else json.dumps(body).encode("utf-8")
    request = urllib.request.Request(
        ENDPOINT + path,
        data=data,
        headers={"Content-Type": "application/json"},
        method="GET" if body is None else "POST",
    )
    with urllib.request.urlopen(request, timeout=timeout) as response:
        return json.load(response)


def build_document() -> tuple[str, dict[str, dict[str, object]]]:
    rng = random.Random(SEED)
    needle_indexes = [round(LINE_COUNT * fraction) for fraction in (0.10, 0.50, 0.90)]
    needles: dict[str, dict[str, object]] = {}
    lines = []
    for line_number in range(1, LINE_COUNT + 1):
        random_bytes = bytes(rng.getrandbits(8) for _ in range(24))
        identifier = hashlib.sha256(random_bytes).hexdigest()[:28].upper()
        payload = hashlib.blake2s(random_bytes).hexdigest()[:32].upper()
        suffix = ""
        if line_number in needle_indexes:
            needle = "NEEDLE-" + hashlib.sha256(
                f"{SEED}:{line_number}:needle".encode("ascii")
            ).hexdigest()[:24].upper()
            needles[needle] = {"line": line_number, "position": needle_indexes.index(line_number)}
            suffix = f" | EXACT_NEEDLE={needle}"
        lines.append(
            f"LINE {line_number:06d} | RECORD_ID={identifier} | CHECKSUM={payload}{suffix}"
        )
    return "\n".join(lines), needles


def main() -> int:
    global ENDPOINT, MODEL, LINE_COUNT, SEED
    parser = argparse.ArgumentParser()
    parser.add_argument("--endpoint", default=ENDPOINT)
    parser.add_argument("--model", default=MODEL)
    parser.add_argument("--context", type=int, default=196608)
    parser.add_argument("--line-count", type=int, default=LINE_COUNT)
    parser.add_argument("--seed", type=int, default=SEED)
    parser.add_argument("--output", type=Path, default=RESULTS / "long-context-canary.json")
    parser.add_argument("--synthetic-output", type=Path, default=RESULTS / "synthetic-canary.txt")
    args = parser.parse_args()
    ENDPOINT, MODEL = args.endpoint.rstrip("/"), args.model
    LINE_COUNT, SEED = args.line_count, args.seed
    RESULTS.mkdir(parents=True, exist_ok=True)
    document, needles = build_document()
    synthetic_path = args.synthetic_output
    synthetic_path.parent.mkdir(parents=True, exist_ok=True)
    synthetic_path.write_text(document + "\n", encoding="utf-8")

    prompt = f"""You are validating exact retrieval from a synthetic document.
Return exactly one compact JSON object with a single key named \"needles\".
The value must be an array of three objects, each with keys \"line\" (integer)
and \"value\" (string). Find every EXACT_NEEDLE in the document and copy its
complete value and LINE number exactly. There are exactly three markers, near
10%, 50%, and 90% of the document. Scan the entire document. Sort by line.
Do not add prose and do not return RECORD_ID or CHECKSUM values.

BEGIN SYNTHETIC DOCUMENT
{document}
END SYNTHETIC DOCUMENT

Now find all three occurrences of EXACT_NEEDLE across the entire document.
Return exactly: {{\"needles\":[{{\"line\":INTEGER,\"value\":\"NEEDLE-...\"}},
{{\"line\":INTEGER,\"value\":\"NEEDLE-...\"}},
{{\"line\":INTEGER,\"value\":\"NEEDLE-...\"}}]}}
"""

    output_schema = {
        "type": "object",
        "properties": {
            "needles": {
                "type": "array",
                "minItems": 3,
                "maxItems": 3,
                "items": {
                    "type": "object",
                    "properties": {
                        "line": {"type": "integer"},
                        "value": {"type": "string", "pattern": "^NEEDLE-[0-9A-F]{24}$"},
                    },
                    "required": ["line", "value"],
                    "additionalProperties": False,
                },
            }
        },
        "required": ["needles"],
        "additionalProperties": False,
    }

    ram_before = memory_status()
    started = time.monotonic()
    response = api(
        "/api/generate",
        {
            "model": MODEL,
            "prompt": prompt,
            "stream": False,
            "keep_alive": "10m",
            "think": False,
            "format": output_schema,
            "options": {"temperature": 0, "num_predict": 512},
        },
    )
    elapsed = time.monotonic() - started
    ram_after = memory_status()
    loaded_models = api("/api/ps").get("models", [])
    loaded = loaded_models[0] if len(loaded_models) == 1 else {}

    raw_answer = response.get("response", "")
    try:
        parsed = json.loads(raw_answer)
    except json.JSONDecodeError:
        match = re.search(r"\{.*\}", raw_answer, re.DOTALL)
        parsed = json.loads(match.group(0)) if match else {}

    expected = sorted(
        ({"line": int(meta["line"]), "value": value} for value, meta in needles.items()),
        key=lambda item: item["line"],
    )
    actual = parsed.get("needles", []) if isinstance(parsed, dict) else []
    exact_retrieval = actual == expected
    prompt_count = int(response.get("prompt_eval_count", 0))
    prompt_duration = int(response.get("prompt_eval_duration", 0))
    size = int(loaded.get("size", 0))
    size_vram = int(loaded.get("size_vram", 0))
    fully_gpu = bool(size and size_vram >= size * 0.99)

    payload = {
        "captured_at": time.strftime("%Y-%m-%dT%H:%M:%S%z"),
        "model": MODEL,
        "configured_context": args.context,
        "document_lines": LINE_COUNT,
        "document_bytes": len(document.encode("utf-8")),
        "seed": SEED,
        "expected": expected,
        "actual": actual,
        "exact_retrieval": exact_retrieval,
        "prompt_eval_count": prompt_count,
        "context_utilization": round(prompt_count / args.context, 4),
        "prompt_eval_duration_seconds": round(prompt_duration / 1e9, 3),
        "prompt_eval_rate": round(prompt_count / (prompt_duration / 1e9), 3)
        if prompt_duration
        else None,
        "wall_duration_seconds": round(elapsed, 3),
        "reported_context": loaded.get("context_length"),
        "size_bytes": size,
        "size_vram_bytes": size_vram,
        "fully_gpu_resident": fully_gpu,
        "truncation_detected": prompt_count >= args.context,
        "ram_before": ram_before,
        "ram_after": ram_after,
        "raw_answer": raw_answer,
    }
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(
        json.dumps(payload, indent=2) + "\n", encoding="utf-8"
    )
    print(json.dumps(payload, indent=2))
    return 0 if exact_retrieval and fully_gpu and prompt_count < args.context else 1


if __name__ == "__main__":
    raise SystemExit(main())
