#!/usr/bin/env python3
"""Measure Q8 context allocation and full Ollama GPU residency.

The script sends harmless deterministic prompts only. It never executes tools.
"""

from __future__ import annotations

import argparse
import ctypes
import json
import platform
import subprocess
import time
import urllib.error
import urllib.request
from dataclasses import asdict, dataclass
from pathlib import Path


ENDPOINT = "http://127.0.0.1:11434"
ROOT = Path(__file__).resolve().parents[1]
RESULTS = ROOT / "results"
SERVER_LOG = RESULTS / "server" / "ollama-serve.stderr.log"
DEFAULT_PLAN = RESULTS / "adaptive-plan.json"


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
    if platform.system() == "Linux":
        values = {}
        for line in Path("/proc/meminfo").read_text().splitlines():
            key, raw = line.split(":", 1)
            values[key] = int(raw.split()[0]) * 1024
        total, available = values["MemTotal"], values["MemAvailable"]
        return {"total_bytes": total, "available_bytes": available, "used_bytes": total - available}
    if platform.system() == "Darwin":
        total = int(subprocess.check_output(["sysctl", "-n", "hw.memsize"], text=True).strip())
        page = int(subprocess.check_output(["sysctl", "-n", "hw.pagesize"], text=True).strip())
        vm = subprocess.check_output(["vm_stat"], text=True)
        free_pages = sum(int(value.replace(".", "")) for key, value in
                         (line.split(":", 1) for line in vm.splitlines() if ":" in line)
                         if key in {"Pages free", "Pages inactive", "Pages speculative"})
        available = free_pages * page
        return {"total_bytes": total, "available_bytes": available, "used_bytes": total - available}
    status = MEMORYSTATUSEX()
    status.dwLength = ctypes.sizeof(status)
    if not ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(status)):
        raise ctypes.WinError()
    return {
        "total_bytes": status.ullTotalPhys,
        "available_bytes": status.ullAvailPhys,
        "used_bytes": status.ullTotalPhys - status.ullAvailPhys,
    }


def api(path: str, body: dict | None = None, timeout: int = 600) -> dict:
    data = None if body is None else json.dumps(body).encode("utf-8")
    request = urllib.request.Request(
        ENDPOINT + path,
        data=data,
        headers={"Content-Type": "application/json"},
        method="GET" if body is None else "POST",
    )
    with urllib.request.urlopen(request, timeout=timeout) as response:
        return json.load(response)


def unload(model: str) -> None:
    api("/api/generate", {"model": model, "keep_alive": 0, "stream": False})
    deadline = time.monotonic() + 30
    while time.monotonic() < deadline:
        if not api("/api/ps").get("models"):
            return
        time.sleep(0.5)
    raise RuntimeError(f"Model did not unload within 30 seconds: {model}")


def log_tail(start: int) -> str:
    if not SERVER_LOG.exists():
        return ""
    with SERVER_LOG.open("r", encoding="utf-8", errors="replace") as handle:
        handle.seek(start)
        return handle.read()


@dataclass
class CandidateResult:
    candidate_context: int
    model: str
    passed: bool
    reported_context: int | None
    size_bytes: int | None
    size_vram_bytes: int | None
    processor: str
    ram_before: dict[str, int]
    ram_loaded: dict[str, int] | None
    load_duration_seconds: float | None
    prompt_eval_rate: float | None
    generation_rate: float | None
    generations_passed: int
    warnings: list[str]
    reason: str


def parse_candidate(value: str) -> tuple[int, str]:
    try:
        context, model = value.split("=", 1)
        return int(context), model
    except ValueError as exc:
        raise argparse.ArgumentTypeError("candidate must be CONTEXT=MODEL") from exc


def candidates_from_plan(path: Path, lane: str) -> list[tuple[int, str]]:
    plan = json.loads(path.read_text(encoding="utf-8"))
    choice = plan["lanes"][lane]
    return [(int(choice["contexts"][name]), choice["aliases"][name]) for name in ("safe", "daily", "max")]


def main() -> int:
    global ENDPOINT, SERVER_LOG
    parser = argparse.ArgumentParser()
    parser.add_argument("--endpoint", default=ENDPOINT)
    parser.add_argument("--server-log", type=Path, default=SERVER_LOG)
    parser.add_argument("--output", type=Path, default=RESULTS / "context-benchmarks.json")
    parser.add_argument("--plan", type=Path)
    parser.add_argument("--lane", default="balanced")
    parser.add_argument("--candidate", action="append", type=parse_candidate)
    args = parser.parse_args()
    ENDPOINT, SERVER_LOG = args.endpoint.rstrip("/"), args.server_log
    plan_path = args.plan or (DEFAULT_PLAN if DEFAULT_PLAN.is_file() else None)
    if args.candidate:
        candidates = args.candidate
    elif plan_path:
        candidates = candidates_from_plan(plan_path, args.lane)
    else:
        parser.error("provide --plan or at least one --candidate CONTEXT=MODEL")
    RESULTS.mkdir(parents=True, exist_ok=True)
    all_results: list[CandidateResult] = []
    previous_model: str | None = None

    for context, model in candidates:
        ram_before = memory_status()
        log_position = SERVER_LOG.stat().st_size if SERVER_LOG.exists() else 0
        result = CandidateResult(
            candidate_context=context,
            model=model,
            passed=False,
            reported_context=None,
            size_bytes=None,
            size_vram_bytes=None,
            processor="unknown",
            ram_before=ram_before,
            ram_loaded=None,
            load_duration_seconds=None,
            prompt_eval_rate=None,
            generation_rate=None,
            generations_passed=0,
            warnings=[],
            reason="not run",
        )
        try:
            if previous_model:
                unload(previous_model)
            loaded_before = api("/api/ps").get("models", [])
            if loaded_before:
                raise RuntimeError(f"Unexpected loaded models: {[m.get('name') for m in loaded_before]}")

            responses = []
            wall_start = time.monotonic()
            for run in range(3):
                response = api(
                    "/api/generate",
                    {
                        "model": model,
                        "prompt": f"Return exactly the text OK-{run + 1} and nothing else.",
                        "stream": False,
                        "keep_alive": "10m",
                        "think": False,
                        "options": {"temperature": 0, "num_predict": 12},
                    },
                )
                responses.append(response)
                if response.get("done") and response.get("response", "").strip():
                    result.generations_passed += 1
            wall_end = time.monotonic()

            ps_models = api("/api/ps").get("models", [])
            if len(ps_models) != 1:
                raise RuntimeError(f"Expected one loaded model, found {len(ps_models)}")
            loaded = ps_models[0]
            result.reported_context = int(loaded.get("context_length", 0))
            result.size_bytes = int(loaded.get("size", 0))
            result.size_vram_bytes = int(loaded.get("size_vram", 0))
            if result.size_bytes and result.size_vram_bytes >= result.size_bytes * 0.99:
                result.processor = "100% GPU"
            else:
                pct = 0 if not result.size_bytes else round(100 * result.size_vram_bytes / result.size_bytes, 1)
                result.processor = f"{pct}% GPU"
            result.ram_loaded = memory_status()
            result.load_duration_seconds = round(wall_end - wall_start, 3)

            prompt_tokens = sum(int(r.get("prompt_eval_count", 0)) for r in responses)
            prompt_ns = sum(int(r.get("prompt_eval_duration", 0)) for r in responses)
            eval_tokens = sum(int(r.get("eval_count", 0)) for r in responses)
            eval_ns = sum(int(r.get("eval_duration", 0)) for r in responses)
            result.prompt_eval_rate = round(prompt_tokens / (prompt_ns / 1e9), 3) if prompt_ns else None
            result.generation_rate = round(eval_tokens / (eval_ns / 1e9), 3) if eval_ns else None

            log_text = log_tail(log_position)
            warning_lines = []
            for line in log_text.splitlines():
                lower = line.lower()
                is_warning = (
                    " level=warn " in lower
                    or " level=error " in lower
                    or "out of memory" in lower
                    or "fallback" in lower
                    or "offloaded" in lower and "to cpu" in lower
                    or "offloading" in lower and "to cpu" in lower
                    or "truncated = 1" in lower
                    or "failed to load" in lower
                    or "unable to allocate" in lower
                )
                # Ollama logs this transient INFO status while the runner is
                # starting; subsequent health and generation checks decide it.
                if "waiting for llama-server to become available" in lower:
                    is_warning = False
                if is_warning:
                    warning_lines.append(line.strip())
            result.warnings = warning_lines[-50:]

            checks = {
                "reported context differs": result.reported_context != context,
                "not fully GPU resident": result.processor != "100% GPU",
                "fewer than three generations": result.generations_passed != 3,
                "server warning/error detected": bool(result.warnings),
            }
            failures = [name for name, failed in checks.items() if failed]
            if failures:
                result.reason = "; ".join(failures)
            else:
                result.passed = True
                result.reason = "allocated exact context; three generations; fully GPU resident"
            previous_model = model
        except Exception as exc:  # Keep evidence for the first failing ceiling.
            result.reason = f"{type(exc).__name__}: {exc}"

        all_results.append(result)
        print(json.dumps(asdict(result), indent=2))
        if not result.passed:
            break

    if previous_model:
        try:
            unload(previous_model)
        except Exception as exc:
            print(f"Warning: final unload failed: {exc}")

    payload = {
        "captured_at": time.strftime("%Y-%m-%dT%H:%M:%S%z"),
        "endpoint": ENDPOINT,
        "kv_cache_type": "q8_0",
        "results": [asdict(item) for item in all_results],
    }
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(
        json.dumps(payload, indent=2) + "\n", encoding="utf-8"
    )
    return 0 if all_results and all(item.passed for item in all_results) else 1


if __name__ == "__main__":
    raise SystemExit(main())
