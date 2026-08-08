#!/usr/bin/env python3
"""Transactionally configure or roll back Cline's installed VS Code state.

Cline 4.1.6 stores its extension settings as one JSON object in VS Code's
state.vscdb. This utility changes only the six Ollama-related properties below,
creates a consistent SQLite backup before writing, and records a field-level
snapshot so unrelated Cline state is never copied into this repository.
"""

from __future__ import annotations

import argparse
import datetime as dt
import json
import os
import sqlite3
from pathlib import Path
from typing import Any


EXTENSION_KEY = "saoudrizwan.claude-dev"
FIELDS = (
    "planModeApiProvider", "actModeApiProvider", "planModeOllamaModelId",
    "actModeOllamaModelId", "ollamaBaseUrl", "ollamaApiOptionsCtxNum",
)


def desired_settings(model: str, base_url: str, context: int) -> dict[str, Any]:
    return {
        "planModeApiProvider": "ollama",
        "actModeApiProvider": "ollama",
        "planModeOllamaModelId": model,
        "actModeOllamaModelId": model,
        "ollamaBaseUrl": base_url.rstrip("/"),
        "ollamaApiOptionsCtxNum": context,
    }


def default_database() -> Path:
    appdata = os.environ.get("APPDATA")
    if not appdata:
        raise RuntimeError("APPDATA is not set")
    return Path(appdata) / "Code" / "User" / "globalStorage" / "state.vscdb"


def load_state(connection: sqlite3.Connection, initialize: bool = False) -> dict[str, Any]:
    row = connection.execute(
        "SELECT value FROM ItemTable WHERE key = ?", (EXTENSION_KEY,)
    ).fetchone()
    if row is None:
        if initialize:
            return {}
        raise RuntimeError(f"Cline state key is missing: {EXTENSION_KEY}")
    value = json.loads(row[0])
    if not isinstance(value, dict):
        raise RuntimeError("Cline state is not a JSON object")
    return value


def filtered_snapshot(state: dict[str, Any]) -> dict[str, Any]:
    return {
        "captured_at": dt.datetime.now().astimezone().isoformat(),
        "extension_key": EXTENSION_KEY,
        "fields": {
            key: {"present": key in state, "value": state.get(key)}
            for key in FIELDS
        },
    }


def connect(path: Path) -> sqlite3.Connection:
    if not path.is_file():
        raise FileNotFoundError(path)
    connection = sqlite3.connect(path, timeout=30)
    connection.execute("PRAGMA busy_timeout = 30000")
    return connection


def write_state(connection: sqlite3.Connection, state: dict[str, Any]) -> None:
    payload = json.dumps(state, ensure_ascii=False, separators=(",", ":"))
    with connection:
        changed = connection.execute(
            "INSERT INTO ItemTable(key, value) VALUES(?, ?) "
            "ON CONFLICT(key) DO UPDATE SET value = excluded.value",
            (EXTENSION_KEY, payload),
        ).rowcount
        if changed != 1:
            raise RuntimeError(f"Expected one state row to change; changed {changed}")


def apply(database: Path, snapshot_path: Path, settings: dict[str, Any], initialize: bool = False) -> dict[str, Any]:
    stamp = dt.datetime.now().strftime("%Y%m%d-%H%M%S")
    backup = database.with_name(database.name + f".local-qwen35.{stamp}.bak")
    connection = connect(database)
    try:
        state = load_state(connection, initialize=initialize)
        if all(state.get(key) == value for key, value in settings.items()):
            return {"status": "already_configured", "database": str(database), **settings}
        snapshot = filtered_snapshot(state)
        snapshot_path.parent.mkdir(parents=True, exist_ok=True)
        snapshot_path.write_text(json.dumps(snapshot, indent=2) + "\n", encoding="utf-8")
        with sqlite3.connect(backup) as backup_connection:
            connection.backup(backup_connection)
        state.update(settings)
        write_state(connection, state)
        verified = load_state(connection)
        if any(verified.get(key) != value for key, value in settings.items()):
            raise RuntimeError("Cline state verification failed")
    finally:
        connection.close()
    return {"status": "configured", "database": str(database), "backup": str(backup), **settings}


def rollback(database: Path, snapshot_path: Path) -> dict[str, Any]:
    snapshot = json.loads(snapshot_path.read_text(encoding="utf-8"))
    fields = snapshot.get("fields", {})
    if set(fields) != set(FIELDS):
        raise RuntimeError("Snapshot does not contain the expected Cline fields")
    connection = connect(database)
    try:
        state = load_state(connection)
        for key, old in fields.items():
            if old["present"]:
                state[key] = old["value"]
            else:
                state.pop(key, None)
        write_state(connection, state)
    finally:
        connection.close()
    return {"status": "rolled_back", "database": str(database)}


def inspect(database: Path, settings: dict[str, Any]) -> dict[str, Any]:
    connection = connect(database)
    try:
        state = load_state(connection)
    finally:
        connection.close()
    return {
        "status": "inspected",
        "database": str(database),
        "matches": all(state.get(key) == value for key, value in settings.items()),
        "settings": {key: state.get(key) for key in FIELDS},
    }


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("action", choices=("apply", "inspect", "rollback"))
    parser.add_argument("--model", default="qwen35-tools:daily")
    parser.add_argument("--base-url", default="http://127.0.0.1:11434")
    parser.add_argument("--context", type=int, default=196608)
    parser.add_argument("--initialize", action="store_true", help="Create the Cline state row after the extension is installed on a fresh profile")
    parser.add_argument("--database", type=Path, default=default_database())
    parser.add_argument(
        "--snapshot",
        type=Path,
        default=Path(__file__).resolve().parents[1] / "results" / "cline-state-before.json",
    )
    args = parser.parse_args()
    settings = desired_settings(args.model, args.base_url, args.context)
    if args.action == "apply":
        result = apply(args.database, args.snapshot, settings, initialize=args.initialize)
    elif args.action == "rollback":
        result = rollback(args.database, args.snapshot)
    else:
        result = inspect(args.database, settings)
    print(json.dumps(result, indent=2))


if __name__ == "__main__":
    main()
