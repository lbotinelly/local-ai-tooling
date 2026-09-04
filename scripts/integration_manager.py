#!/usr/bin/env python3
"""Detect, configure, verify, and roll back local coding harness integrations."""

from __future__ import annotations

import argparse
import datetime as dt
import glob
import hashlib
import json
import os
import platform
import re
import shutil
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable


ROOT = Path(__file__).resolve().parents[1]
DEFAULT_CATALOG = ROOT / "recommendations" / "integration-catalog.json"
DEFAULT_PLAN = ROOT / "results" / "adaptive-plan.json"
BEGIN_PREFIX = "# local-ai-tooling:"


@dataclass(frozen=True)
class HostPaths:
    platform: str
    home: Path
    appdata: Path
    localappdata: Path
    programfiles: Path


Runner = Callable[[list[str]], subprocess.CompletedProcess[str]]


def platform_key(value: str | None = None) -> str:
    system = (value or platform.system()).lower()
    if system.startswith("win"):
        return "windows"
    if system in {"darwin", "mac", "macos"}:
        return "darwin"
    return "linux"


def default_host_paths(platform_override: str | None = None) -> HostPaths:
    home = Path.home()
    return HostPaths(
        platform=platform_key(platform_override),
        home=home,
        appdata=Path(os.environ.get("APPDATA", home / "AppData" / "Roaming")),
        localappdata=Path(os.environ.get("LOCALAPPDATA", home / "AppData" / "Local")),
        programfiles=Path(os.environ.get("ProgramFiles", "C:/Program Files")),
    )


def run_command(command: list[str]) -> subprocess.CompletedProcess[str]:
    return subprocess.run(command, text=True, capture_output=True, timeout=180, check=False)


def sha256_text(value: str) -> str:
    return hashlib.sha256(value.encode("utf-8")).hexdigest()


def read_text(path: Path) -> str:
    return path.read_text(encoding="utf-8-sig") if path.is_file() else ""


def atomic_write(path: Path, content: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(path.name + ".local-ai-tooling.tmp")
    temporary.write_text(content, encoding="utf-8")
    os.replace(temporary, path)


def expand_path(pattern: str, host: HostPaths) -> str:
    values = {
        "home": host.home.as_posix(),
        "appdata": host.appdata.as_posix(),
        "localappdata": host.localappdata.as_posix(),
        "programfiles": host.programfiles.as_posix(),
    }
    return pattern.format(**values)


def code_extensions(code: str | None, runner: Runner, injected: set[str] | None) -> set[str]:
    if injected is not None:
        return {item.lower() for item in injected}
    if not code:
        return set()
    result = runner([code, "--list-extensions"])
    if result.returncode != 0:
        return set()
    return {line.strip().lower() for line in result.stdout.splitlines() if line.strip()}


def detect_all(
    catalog: dict[str, Any],
    host: HostPaths,
    runner: Runner = run_command,
    injected_commands: dict[str, str] | None = None,
    injected_extensions: set[str] | None = None,
) -> list[dict[str, Any]]:
    commands = injected_commands or {}

    def command_path(name: str) -> str | None:
        if name in commands:
            return commands[name] or None
        return shutil.which(name)

    extensions = code_extensions(command_path("code"), runner, injected_extensions)
    detected: list[dict[str, Any]] = []
    for entry in catalog["integrations"]:
        supported_platform = host.platform in entry["platforms"]
        evidence: list[str] = []
        command_paths: dict[str, str] = {}
        if supported_platform:
            for command in entry.get("detect", {}).get("commands", []):
                found = command_path(command)
                if found:
                    command_paths[command] = found
                    evidence.append(f"command:{command}")
            for extension in entry.get("detect", {}).get("vscode_extensions", []):
                if extension.lower() in extensions:
                    evidence.append(f"vscode-extension:{extension}")
            for path_pattern in entry.get("detect", {}).get("paths", []):
                expanded = expand_path(path_pattern, host)
                if glob.glob(expanded):
                    evidence.append(f"path:{expanded}")
        item = dict(entry)
        item.update(
            {
                "supported_platform": supported_platform,
                "detected": bool(evidence),
                "evidence": evidence,
                "command_paths": command_paths,
            }
        )
        detected.append(item)
    return detected


def load_choice(plan_path: Path, lane: str) -> tuple[dict[str, Any], dict[str, Any]]:
    plan = json.loads(plan_path.read_text(encoding="utf-8"))
    choice = plan.get("lanes", {}).get(lane)
    if not choice:
        raise RuntimeError(f"Plan has no recommendation for lane: {lane}")
    return plan, choice


def action_for(entry: dict[str, Any], choice: dict[str, Any]) -> str:
    alias = choice["roles"]["agent"]["alias"]
    mode = entry["mode"]
    if mode == "ollama_launch":
        return f"Register {alias} using Ollama's supported {entry['name']} launcher"
    if mode == "cline":
        return f"Register {alias} with Cline using its supported launcher or versioned legacy adapter"
    if mode == "continue_yaml":
        roles = [role for role in entry["roles"] if choice["roles"].get(role)]
        return f"Merge {', '.join(roles)} roles into Continue's public YAML configuration"
    if mode == "aider_yaml":
        return f"Add a local-code model alias and context metadata to Aider"
    if mode == "zed_json":
        return f"Register {alias} and its validated context in Zed settings"
    if mode == "jetbrains":
        return "Add a detected local ACP agent and generate JetBrains local-model guidance"
    return entry.get("guide", f"Configure {entry['name']} manually")


def build_plan(catalog: dict[str, Any], choice: dict[str, Any], detections: list[dict[str, Any]]) -> dict[str, Any]:
    integrations: list[dict[str, Any]] = []
    for entry in detections:
        context = int(choice["roles"]["agent"]["context"])
        minimum = int(entry.get("minimum_context", 0))
        warnings = []
        if minimum and context < minimum:
            warnings.append(f"validated context {context} is below this harness's recommended {minimum}")
        integrations.append(
            {
                "id": entry["id"],
                "name": entry["name"],
                "detected": entry["detected"],
                "supported_platform": entry["supported_platform"],
                "mode": entry["mode"],
                "automatic": entry["mode"] != "guided",
                "evidence": entry["evidence"],
                "roles": [role for role in entry["roles"] if choice["roles"].get(role)],
                "action": action_for(entry, choice),
                "warnings": warnings,
            }
        )
    return {
        "schema_version": 1,
        "mode": "integration-plan",
        "model": choice["roles"]["agent"]["alias"],
        "display_name": choice["roles"]["agent"]["display_name"],
        "context": choice["roles"]["agent"]["context"],
        "integrations": integrations,
        "detected": [item["id"] for item in integrations if item["detected"]],
        "automatic": [item["id"] for item in integrations if item["detected"] and item["automatic"]],
        "guided": [item["id"] for item in integrations if item["detected"] and not item["automatic"]],
    }


def snapshot_file(state: dict[str, Any], integration: str, path: Path) -> dict[str, Any]:
    content = read_text(path)
    record = {
        "integration": integration,
        "path": str(path),
        "existed": path.is_file(),
        "before": content,
        "before_hash": sha256_text(content),
    }
    state["files"].append(record)
    return record


def finish_snapshot(record: dict[str, Any], path: Path) -> None:
    record["after_hash"] = sha256_text(read_text(path))


def replace_managed_yaml_list(content: str, key: str, integration: str, items: list[str]) -> str:
    begin = f"{BEGIN_PREFIX}{integration}:begin"
    end = f"{BEGIN_PREFIX}{integration}:end"
    block = [f"  {begin}", *(f"  {line}" for line in items), f"  {end}"]
    lines = content.splitlines()
    begin_index = next((index for index, line in enumerate(lines) if line.strip() == begin), None)
    end_index = next((index for index, line in enumerate(lines) if line.strip() == end), None)
    if begin_index is not None or end_index is not None:
        if begin_index is None or end_index is None or end_index < begin_index:
            raise RuntimeError(f"Malformed managed block for {integration}")
        lines[begin_index : end_index + 1] = block
        return "\n".join(lines).rstrip() + "\n"
    key_pattern = re.compile(rf"^{re.escape(key)}:\s*(?:#.*)?$")
    key_index = next((index for index, line in enumerate(lines) if key_pattern.match(line)), None)
    if key_index is None:
        inline_pattern = re.compile(rf"^{re.escape(key)}:\s*\S")
        if any(inline_pattern.match(line) for line in lines):
            raise RuntimeError(f"Inline {key} YAML cannot be merged safely")
        if lines and lines[-1].strip():
            lines.append("")
        lines.extend([f"{key}:", *block])
    else:
        lines[key_index + 1 : key_index + 1] = block
    return "\n".join(lines).rstrip() + "\n"


def continue_items(choice: dict[str, Any]) -> list[str]:
    roles = choice["roles"]
    agent = roles["agent"]
    items = [
        f"- name: {agent['display_name']}",
        "  provider: ollama",
        f"  model: {agent['alias']}",
        "  apiBase: http://127.0.0.1:11434",
        "  roles:",
        "    - chat",
        "    - edit",
        "    - apply",
        "  capabilities:",
        "    - tool_use",
        "  defaultCompletionOptions:",
        f"    contextLength: {agent['context']}",
    ]
    autocomplete = roles.get("autocomplete")
    if autocomplete:
        items.extend(
            [
                f"- name: Autocomplete — {autocomplete['display_name']}",
                "  provider: ollama",
                f"  model: {autocomplete['alias']}",
                "  apiBase: http://127.0.0.1:11434",
                "  roles:",
                "    - autocomplete",
                "  defaultCompletionOptions:",
                f"    contextLength: {autocomplete['context']}",
            ]
        )
    embedding = roles.get("embedding")
    if embedding:
        items.extend(
            [
                f"- name: Embeddings — {embedding['display_name']}",
                "  provider: ollama",
                f"  model: {embedding['alias']}",
                "  apiBase: http://127.0.0.1:11434",
                "  roles:",
                "    - embed",
            ]
        )
    return items


def apply_continue(choice: dict[str, Any], host: HostPaths, state: dict[str, Any]) -> dict[str, Any]:
    path = host.home / ".continue" / "config.yaml"
    original = read_text(path)
    if not original:
        original = "name: Local AI Tooling\nversion: 1.0.0\nschema: v1\n"
    record = snapshot_file(state, "continue", path)
    updated = replace_managed_yaml_list(original, "models", "continue", continue_items(choice))
    atomic_write(path, updated)
    finish_snapshot(record, path)
    return {"id": "continue", "status": "configured", "path": str(path)}


def merge_json_file(
    path: Path,
    integration: str,
    state: dict[str, Any],
    update: Callable[[dict[str, Any]], None],
) -> dict[str, Any]:
    original = read_text(path)
    try:
        data = json.loads(original) if original.strip() else {}
    except json.JSONDecodeError as error:
        raise RuntimeError(f"{path} contains comments or invalid JSON; guided setup is required") from error
    if not isinstance(data, dict):
        raise RuntimeError(f"{path} must contain a JSON object")
    record = snapshot_file(state, integration, path)
    update(data)
    atomic_write(path, json.dumps(data, indent=2, ensure_ascii=False) + "\n")
    finish_snapshot(record, path)
    return {"id": integration, "status": "configured", "path": str(path)}


def apply_aider(choice: dict[str, Any], host: HostPaths, state: dict[str, Any]) -> dict[str, Any]:
    config = host.home / ".aider.conf.yml"
    agent = choice["roles"]["agent"]
    provider_model = f"ollama_chat/{agent['alias']}"
    record = snapshot_file(state, "aider", config)
    updated = replace_managed_yaml_list(
        read_text(config),
        "alias",
        "aider",
        [f'- "local-code:{provider_model}"'],
    )
    atomic_write(config, updated)
    finish_snapshot(record, config)
    metadata = host.home / ".aider.model.metadata.json"
    def update(data: dict[str, Any]) -> None:
        data[provider_model] = {
            "max_tokens": 8192,
            "max_input_tokens": agent["context"],
            "max_output_tokens": 8192,
            "input_cost_per_token": 0,
            "output_cost_per_token": 0,
            "litellm_provider": "ollama_chat",
            "mode": "chat",
        }

    merge_json_file(metadata, "aider-metadata", state, update)
    return {"id": "aider", "status": "configured", "path": str(config), "model_alias": "local-code"}


def zed_settings_path(host: HostPaths) -> Path:
    if host.platform == "windows":
        return host.appdata / "Zed" / "settings.json"
    if host.platform == "darwin":
        return host.home / "Library" / "Application Support" / "Zed" / "settings.json"
    return host.home / ".config" / "zed" / "settings.json"


def apply_zed(choice: dict[str, Any], host: HostPaths, state: dict[str, Any]) -> dict[str, Any]:
    path = zed_settings_path(host)
    agent = choice["roles"]["agent"]

    def update(data: dict[str, Any]) -> None:
        language_models = data.setdefault("language_models", {})
        ollama = language_models.setdefault("ollama", {})
        ollama["api_url"] = "http://127.0.0.1:11434"
        ollama["auto_discover"] = False
        models = [
            model
            for model in ollama.get("available_models", [])
            if not isinstance(model, dict) or model.get("name") != agent["alias"]
        ]
        models.append(
            {
                "name": agent["alias"],
                "display_name": agent["display_name"],
                "max_tokens": agent["context"],
                "supports_tools": "tools" in agent["capabilities"],
                "supports_thinking": "thinking" in agent["capabilities"],
                "supports_images": "vision" in agent["capabilities"],
            }
        )
        ollama["available_models"] = models

    return merge_json_file(path, "zed", state, update)


def select_acp_agent(detections: list[dict[str, Any]]) -> tuple[str, list[str]] | None:
    by_id = {entry["id"]: entry for entry in detections}
    for integration_id, command, args in (("cline", "cline", ["--acp"]), ("opencode", "opencode", ["acp"])):
        path = by_id.get(integration_id, {}).get("command_paths", {}).get(command)
        if path:
            return path, args
    return None


def apply_jetbrains(host: HostPaths, state: dict[str, Any], detections: list[dict[str, Any]]) -> dict[str, Any]:
    agent = select_acp_agent(detections)
    if not agent:
        return {"id": "jetbrains", "status": "guided", "reason": "No configured Cline or OpenCode ACP command was detected"}
    path = host.home / ".jetbrains" / "acp.json"

    def update(data: dict[str, Any]) -> None:
        data.setdefault("default_mcp_settings", {"use_idea_mcp": True, "use_custom_mcp": True})
        servers = data.setdefault("agent_servers", {})
        servers["Local AI Tooling"] = {"command": agent[0], "args": agent[1], "env": {}}

    return merge_json_file(path, "jetbrains", state, update)


def apply_ollama_launch(entry: dict[str, Any], choice: dict[str, Any], state: dict[str, Any], runner: Runner) -> dict[str, Any]:
    command = [
        "ollama",
        "launch",
        entry["launch_id"],
        "--model",
        choice["roles"]["agent"]["alias"],
        "--config",
        "--yes",
    ]
    result = runner(command)
    if result.returncode != 0:
        raise RuntimeError(result.stderr.strip() or result.stdout.strip() or f"Ollama launch failed for {entry['id']}")
    state["ollama_launch"].append({"integration": entry["id"], "launch_id": entry["launch_id"]})
    return {"id": entry["id"], "status": "configured", "method": "ollama launch --config"}


def codex_profile_matches(choice: dict[str, Any], host: HostPaths) -> bool:
    profile = host.home / ".codex" / "local-code.config.toml"
    launcher = host.appdata / "npm" / "codex-local-code.ps1"
    content = read_text(profile)
    agent = choice["roles"]["agent"]
    return (
        launcher.is_file()
        and f'model = "{agent["alias"]}"' in content
        and f'model_context_window = {agent["context"]}' in content
    )


def cline_state_matches(choice: dict[str, Any], database: Path, runner: Runner) -> bool:
    if not database.is_file():
        return False
    agent = choice["roles"]["agent"]
    result = runner(
        [
            sys.executable,
            str(ROOT / "scripts" / "configure-cline.py"),
            "inspect",
            "--database",
            str(database),
            "--model",
            agent["alias"],
            "--context",
            str(agent["context"]),
        ]
    )
    if result.returncode != 0:
        return False
    try:
        return bool(json.loads(result.stdout).get("matches"))
    except (json.JSONDecodeError, AttributeError):
        return False


def apply_cline(
    entry: dict[str, Any],
    choice: dict[str, Any],
    host: HostPaths,
    state: dict[str, Any],
    artifact: Path,
    runner: Runner,
) -> dict[str, Any]:
    database = host.appdata / "Code" / "User" / "globalStorage" / "state.vscdb"
    if cline_state_matches(choice, database, runner):
        return {"id": "cline", "status": "configured", "method": "verified existing Cline state"}
    legacy_version = entry.get("legacy_extension_version")
    legacy_install = list(
        (host.home / ".vscode" / "extensions").glob(
            f"saoudrizwan.claude-dev-{legacy_version}*"
        )
    ) if legacy_version else []
    if database.is_file() and legacy_install:
        snapshot = artifact / "cline-state-before.json"
        command = [
            sys.executable,
            str(ROOT / "scripts" / "configure-cline.py"),
            "apply",
            "--database",
            str(database),
            "--model",
            choice["roles"]["agent"]["alias"],
            "--context",
            str(choice["roles"]["agent"]["context"]),
            "--snapshot",
            str(snapshot),
            "--initialize",
        ]
        result = runner(command)
        if result.returncode != 0:
            raise RuntimeError(result.stderr.strip() or result.stdout.strip() or "Cline configuration failed")
        state["cline"] = {"database": str(database), "snapshot": str(snapshot)}
        return {"id": "cline", "status": "configured", "method": "versioned VS Code state adapter"}
    if entry.get("command_paths", {}).get("cline"):
        return apply_ollama_launch(entry, choice, state, runner)
    return {
        "id": "cline",
        "status": "guided",
        "reason": "The installed Cline extension is not the tested legacy version and no Cline CLI command was detected",
    }


def write_guide(path: Path, choice: dict[str, Any], results: list[dict[str, Any]], detections: list[dict[str, Any]]) -> None:
    by_id = {entry["id"]: entry for entry in detections}
    lines = [
        "# Local AI integration handoff",
        "",
        f"Validated agent model: `{choice['roles']['agent']['alias']}`",
        f"Display label: {choice['roles']['agent']['display_name']}",
        f"Validated context: {choice['roles']['agent']['context']:,} tokens",
        "",
        "Automatic configuration and guided steps are both retained here.",
        "",
    ]
    for result in results:
        entry = by_id[result["id"]]
        lines.extend([f"## {entry['name']}", "", f"Status: **{result['status']}**", ""])
        if result.get("reason"):
            lines.append(result["reason"])
            lines.append("")
        if entry.get("guide"):
            lines.append(entry["guide"])
            lines.append("")
    atomic_write(path, "\n".join(lines).rstrip() + "\n")


def apply_integrations(
    catalog: dict[str, Any],
    choice: dict[str, Any],
    detections: list[dict[str, Any]],
    host: HostPaths,
    artifact: Path,
    include: set[str] | None = None,
    runner: Runner = run_command,
) -> dict[str, Any]:
    artifact.mkdir(parents=True, exist_ok=True)
    known = {entry["id"] for entry in catalog["integrations"]}
    unknown = sorted((include or set()) - known)
    if unknown:
        raise RuntimeError(f"Unknown integration IDs: {', '.join(unknown)}")
    state: dict[str, Any] = {
        "schema_version": 1,
        "captured_at": dt.datetime.now().astimezone().isoformat(),
        "files": [],
        "ollama_launch": [],
        "cline": None,
    }
    results: list[dict[str, Any]] = []
    for entry in detections:
        if not entry["detected"] or (include is not None and entry["id"] not in include):
            continue
        try:
            if entry["id"] == "codex" and codex_profile_matches(choice, host):
                result = {"id": "codex", "status": "configured", "method": "verified local-code Codex profile"}
            elif entry["mode"] == "ollama_launch":
                result = apply_ollama_launch(entry, choice, state, runner)
            elif entry["mode"] == "cline":
                result = apply_cline(entry, choice, host, state, artifact, runner)
            elif entry["mode"] == "continue_yaml":
                result = apply_continue(choice, host, state)
            elif entry["mode"] == "aider_yaml":
                result = apply_aider(choice, host, state)
            elif entry["mode"] == "zed_json":
                result = apply_zed(choice, host, state)
            elif entry["mode"] == "jetbrains":
                result = apply_jetbrains(host, state, detections)
            else:
                result = {"id": entry["id"], "status": "guided"}
        except Exception as error:  # A safe guided fallback is preferable to damaging editor state.
            result = {"id": entry["id"], "status": "guided", "reason": str(error)}
        results.append(result)
    state_path = artifact / "integrations-before.json"
    result_path = artifact / "integration-result.json"
    guide_path = artifact / "INTEGRATION-GUIDE.md"
    atomic_write(state_path, json.dumps(state, indent=2, ensure_ascii=False) + "\n")
    payload = {
        "schema_version": 1,
        "status": "PASS" if all(item["status"] == "configured" for item in results) else "PARTIAL",
        "results": results,
        "state": str(state_path),
        "guide": str(guide_path),
    }
    atomic_write(result_path, json.dumps(payload, indent=2, ensure_ascii=False) + "\n")
    write_guide(guide_path, choice, results, detections)
    return payload


def inspect_integrations(artifact: Path) -> dict[str, Any]:
    result_path = artifact / "integration-result.json"
    state_path = artifact / "integrations-before.json"
    result = json.loads(result_path.read_text(encoding="utf-8"))
    state = json.loads(state_path.read_text(encoding="utf-8"))
    checks = []
    for record in state["files"]:
        path = Path(record["path"])
        matches = path.is_file() and sha256_text(read_text(path)) == record.get("after_hash")
        checks.append({"integration": record["integration"], "path": str(path), "matches": matches})
    configuration_status = (
        "PASS" if all(item["status"] == "configured" for item in result["results"]) else "PARTIAL"
    )
    if not all(item["matches"] for item in checks):
        status = "CHANGED"
    else:
        status = configuration_status
    return {"status": status, "checks": checks, "results": result["results"]}


def rollback_integrations(artifact: Path, runner: Runner = run_command) -> dict[str, Any]:
    state = json.loads((artifact / "integrations-before.json").read_text(encoding="utf-8"))
    actions: list[dict[str, Any]] = []
    cline = state.get("cline")
    if cline and Path(cline["snapshot"]).is_file():
        result = runner(
            [
                sys.executable,
                str(ROOT / "scripts" / "configure-cline.py"),
                "rollback",
                "--database",
                cline["database"],
                "--snapshot",
                cline["snapshot"],
            ]
        )
        actions.append({"integration": "cline", "status": "restored" if result.returncode == 0 else "failed"})
    for launch in reversed(state.get("ollama_launch", [])):
        result = runner(["ollama", "launch", launch["launch_id"], "--restore", "--yes"])
        actions.append(
            {
                "integration": launch["integration"],
                "status": "restored" if result.returncode == 0 else "failed",
            }
        )
    for record in reversed(state.get("files", [])):
        path = Path(record["path"])
        current = read_text(path)
        if sha256_text(current) != record.get("after_hash"):
            actions.append({"integration": record["integration"], "path": str(path), "status": "manual", "reason": "file changed after setup"})
            continue
        if record["existed"]:
            atomic_write(path, record["before"])
        elif path.is_file():
            path.unlink()
        actions.append({"integration": record["integration"], "path": str(path), "status": "restored"})
    status = "ROLLED_BACK" if all(action["status"] == "restored" for action in actions) else "PARTIAL"
    return {"status": status, "actions": actions}


def parse_set(value: str | None) -> set[str] | None:
    return {item.strip() for item in value.split(",") if item.strip()} if value else None


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("action", choices=("plan", "apply", "inspect", "rollback"))
    parser.add_argument("--catalog", type=Path, default=DEFAULT_CATALOG)
    parser.add_argument("--plan", type=Path, default=DEFAULT_PLAN)
    parser.add_argument("--lane", default="balanced")
    parser.add_argument("--artifact-directory", type=Path)
    parser.add_argument("--platform")
    parser.add_argument("--home", type=Path)
    parser.add_argument("--appdata", type=Path)
    parser.add_argument("--localappdata", type=Path)
    parser.add_argument("--programfiles", type=Path)
    parser.add_argument("--extensions", help="Comma-separated VS Code extensions; intended for deterministic tests")
    parser.add_argument("--include", help="Comma-separated integration IDs")
    args = parser.parse_args()
    base_host = default_host_paths(args.platform)
    host = HostPaths(
        platform=base_host.platform,
        home=args.home or base_host.home,
        appdata=args.appdata or base_host.appdata,
        localappdata=args.localappdata or base_host.localappdata,
        programfiles=args.programfiles or base_host.programfiles,
    )
    if args.action in {"plan", "apply"}:
        catalog = json.loads(args.catalog.read_text(encoding="utf-8"))
        _, choice = load_choice(args.plan, args.lane)
        detections = detect_all(catalog, host, injected_extensions=parse_set(args.extensions))
    if args.action == "plan":
        result = build_plan(catalog, choice, detections)
    else:
        if not args.artifact_directory:
            parser.error("--artifact-directory is required for apply, inspect, and rollback")
        if args.action == "apply":
            result = apply_integrations(catalog, choice, detections, host, args.artifact_directory, parse_set(args.include))
        elif args.action == "inspect":
            result = inspect_integrations(args.artifact_directory)
        else:
            result = rollback_integrations(args.artifact_directory)
    print(json.dumps(result, indent=2, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
