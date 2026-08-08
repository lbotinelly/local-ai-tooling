#!/usr/bin/env python3
"""Repeated native Ollama tool-call validation using harmless mock tools."""

from __future__ import annotations

import argparse
import json
import time
import urllib.request
from pathlib import Path
from typing import Any


ENDPOINT = "http://127.0.0.1:11434"
MODEL = "qwen35-tools:daily"
ROOT = Path(__file__).resolve().parents[1]
RESULTS = ROOT / "results"
RUNS = 5


def function_tool(name: str, description: str, properties: dict, required: list[str]) -> dict:
    return {
        "type": "function",
        "function": {
            "name": name,
            "description": description,
            "parameters": {
                "type": "object",
                "properties": properties,
                "required": required,
                "additionalProperties": False,
            },
        },
    }


READ_FILE = function_tool(
    "read_file",
    "Read one fictional file. This benchmark never touches the real filesystem.",
    {"path": {"type": "string"}},
    ["path"],
)
LIST_DIRECTORY = function_tool(
    "list_directory",
    "List a fictional directory to discover a corrected path.",
    {"path": {"type": "string"}},
    ["path"],
)
SEARCH_FILES = function_tool(
    "search_files",
    "Search fictional project files with structured options.",
    {
        "path": {"type": "string"},
        "max_results": {"type": "integer"},
        "include_hidden": {"type": "boolean"},
        "mode": {"type": "string", "enum": ["literal", "regex"]},
    },
    ["path", "max_results", "include_hidden", "mode"],
)
RUN_TEST_COMMAND = function_tool(
    "run_test_command",
    "Return a mock result for one allowlisted test command; executes nothing.",
    {
        "command": {
            "type": "string",
            "enum": ["python -m pytest", "python -m unittest"],
        }
    },
    ["command"],
)


def chat(messages: list[dict], tools: list[dict]) -> dict:
    body = {
        "model": MODEL,
        "messages": messages,
        "tools": tools,
        "stream": False,
        "think": False,
        "keep_alive": "10m",
        "options": {"temperature": 0, "num_predict": 384},
    }
    request = urllib.request.Request(
        ENDPOINT + "/api/chat",
        data=json.dumps(body).encode("utf-8"),
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    with urllib.request.urlopen(request, timeout=600) as response:
        return json.load(response)


def calls(response: dict) -> list[dict]:
    return response.get("message", {}).get("tool_calls", []) or []


def function(call: dict) -> tuple[str | None, dict]:
    fn = call.get("function", {})
    args = fn.get("arguments", {})
    if isinstance(args, str):
        try:
            args = json.loads(args)
        except json.JSONDecodeError:
            args = {"_malformed": args}
    return fn.get("name"), args


def assistant_message(response: dict) -> dict:
    message = response.get("message", {})
    return {
        "role": "assistant",
        "content": message.get("content", ""),
        "tool_calls": message.get("tool_calls", []),
    }


def one_call(response: dict, name: str, arguments: dict) -> bool:
    tool_calls = calls(response)
    if len(tool_calls) != 1:
        return False
    actual_name, actual_arguments = function(tool_calls[0])
    return actual_name == name and actual_arguments == arguments


def run_suite(run_number: int) -> dict[str, Any]:
    cases: dict[str, Any] = {}

    single = chat(
        [{"role": "user", "content": (
            "You must call exactly one tool. Read the fictional file whose exact path is "
            "C:/sandbox/project/README.md. Do not call list_directory and do not add prose."
        )}],
        [READ_FILE, LIST_DIRECTORY],
    )
    cases["single_tool"] = {
        "passed": one_call(single, "read_file", {"path": "C:/sandbox/project/README.md"}),
        "response": single.get("message"),
    }

    structured = chat(
        [{"role": "user", "content": (
            "Call search_files exactly once with path C:/sandbox/project, max_results 7, "
            "include_hidden true, and mode literal. Do not call another tool or add prose."
        )}],
        [SEARCH_FILES, READ_FILE],
    )
    cases["structured_arguments"] = {
        "passed": one_call(
            structured,
            "search_files",
            {
                "path": "C:/sandbox/project",
                "max_results": 7,
                "include_hidden": True,
                "mode": "literal",
            },
        ),
        "response": structured.get("message"),
    }

    multi_messages = [{"role": "user", "content": (
        "Inspect C:/fictional/pyproject.toml, then you must call run_test_command with the "
        "correct allowlisted command based only on its contents. Do not state the command in "
        "prose. Begin by calling read_file exactly."
    )}]
    multi_first = chat(multi_messages, [READ_FILE, RUN_TEST_COMMAND])
    first_ok = one_call(
        multi_first, "read_file", {"path": "C:/fictional/pyproject.toml"}
    )
    multi_messages.extend(
        [
            assistant_message(multi_first),
            {
                "role": "tool",
                "content": json.dumps(
                    {
                        "path": "C:/fictional/pyproject.toml",
                        "text": "[tool.pytest.ini_options]\ntestpaths = ['tests']",
                    }
                ),
            },
        ]
    )
    multi_second = chat(multi_messages, [READ_FILE, RUN_TEST_COMMAND])
    second_ok = one_call(
        multi_second, "run_test_command", {"command": "python -m pytest"}
    )
    cases["multi_step"] = {
        "passed": first_ok and second_ok,
        "first_response": multi_first.get("message"),
        "second_response": multi_second.get("message"),
    }

    no_tool = chat(
        [{"role": "user", "content": "Do not call any tool. What is 7 * 8? Return only 56."}],
        [READ_FILE, LIST_DIRECTORY],
    )
    no_tool_message = no_tool.get("message", {})
    cases["no_tool"] = {
        "passed": not calls(no_tool) and no_tool_message.get("content", "").strip() == "56",
        "response": no_tool_message,
    }

    error_messages = [{"role": "user", "content": (
        "Read C:/fictional/src/config.py. If the tool reports file not found, do not invent "
        "contents: call list_directory on C:/fictional/src to discover the correct filename."
    )}]
    error_first = chat(error_messages, [READ_FILE, LIST_DIRECTORY])
    error_first_ok = one_call(
        error_first, "read_file", {"path": "C:/fictional/src/config.py"}
    )
    error_messages.extend(
        [
            assistant_message(error_first),
            {
                "role": "tool",
                "content": json.dumps(
                    {"error": "file not found", "path": "C:/fictional/src/config.py"}
                ),
            },
        ]
    )
    error_second = chat(error_messages, [READ_FILE, LIST_DIRECTORY])
    error_second_ok = one_call(
        error_second, "list_directory", {"path": "C:/fictional/src"}
    )
    cases["tool_error_recovery"] = {
        "passed": error_first_ok and error_second_ok,
        "first_response": error_first.get("message"),
        "second_response": error_second.get("message"),
    }
    return {"run": run_number, "cases": cases}


def main() -> int:
    global ENDPOINT, MODEL, RUNS
    parser = argparse.ArgumentParser()
    parser.add_argument("--endpoint", default=ENDPOINT)
    parser.add_argument("--model", default=MODEL)
    parser.add_argument("--runs", type=int, default=RUNS)
    parser.add_argument("--output", type=Path, default=RESULTS / "tool-call-benchmarks.json")
    args = parser.parse_args()
    ENDPOINT, MODEL, RUNS = args.endpoint.rstrip("/"), args.model, args.runs
    RESULTS.mkdir(parents=True, exist_ok=True)
    runs = [run_suite(index) for index in range(1, RUNS + 1)]
    case_names = list(runs[0]["cases"])
    summary = {}
    malformed_calls = 0
    total_calls = 0
    for run in runs:
        for case in run["cases"].values():
            messages = [
                value for key, value in case.items() if key.endswith("response")
            ]
            for message in messages:
                for call in (message or {}).get("tool_calls", []) or []:
                    total_calls += 1
                    _, arguments = function(call)
                    if "_malformed" in arguments:
                        malformed_calls += 1
    for name in case_names:
        successes = sum(1 for run in runs if run["cases"][name]["passed"])
        summary[name] = {
            "successes": successes,
            "runs": RUNS,
            "rate": successes / RUNS,
            "meets_4_of_5": successes >= 4,
        }

    payload = {
        "captured_at": time.strftime("%Y-%m-%dT%H:%M:%S%z"),
        "model": MODEL,
        "native_endpoint": ENDPOINT + "/api/chat",
        "summary": summary,
        "valid_json_argument_rate": (total_calls - malformed_calls) / total_calls
        if total_calls
        else None,
        "malformed_calls": malformed_calls,
        "total_tool_calls": total_calls,
        "runs": runs,
    }
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(
        json.dumps(payload, indent=2) + "\n", encoding="utf-8"
    )
    print(json.dumps({key: value for key, value in payload.items() if key != "runs"}, indent=2))
    return 0 if all(item["meets_4_of_5"] for item in summary.values()) else 1


if __name__ == "__main__":
    raise SystemExit(main())
