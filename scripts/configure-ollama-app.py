#!/usr/bin/env python3
"""Configure the Ollama desktop fields that override its child server.

Ollama 0.32.5 converts these SQLite fields into OLLAMA_HOST and
OLLAMA_CONTEXT_LENGTH. Named Modelfile aliases still override the conservative
32 KiB desktop default used here.
"""

from __future__ import annotations

import argparse
import datetime as dt
import json
import os
import sqlite3
from pathlib import Path


FIELDS = ("expose", "context_length")
DEFAULT_TARGET = {"expose": 0, "context_length": 32768}


def default_database() -> Path:
    local = os.environ.get("LOCALAPPDATA")
    if not local:
        raise RuntimeError("LOCALAPPDATA is not set")
    return Path(local) / "Ollama" / "db.sqlite"


def connect(path: Path) -> sqlite3.Connection:
    if not path.is_file():
        raise FileNotFoundError(path)
    connection = sqlite3.connect(path, timeout=30)
    connection.execute("PRAGMA busy_timeout = 30000")
    return connection


def read_fields(connection: sqlite3.Connection) -> dict[str, int]:
    row = connection.execute(
        "SELECT expose, context_length FROM settings WHERE id = 1"
    ).fetchone()
    if row is None:
        raise RuntimeError("Ollama settings row id=1 is missing")
    return dict(zip(FIELDS, map(int, row)))


def write_fields(connection: sqlite3.Connection, values: dict[str, int]) -> None:
    with connection:
        changed = connection.execute(
            "UPDATE settings SET expose = ?, context_length = ? WHERE id = 1",
            (values["expose"], values["context_length"]),
        ).rowcount
        if changed != 1:
            raise RuntimeError(f"Expected one row to change; changed {changed}")


def apply(database: Path, snapshot: Path, target: dict[str, int]) -> dict[str, object]:
    stamp = dt.datetime.now().strftime("%Y%m%d-%H%M%S")
    backup = database.with_name(database.name + f".local-qwen35.{stamp}.bak")
    connection = connect(database)
    try:
        previous = read_fields(connection)
        if previous == target:
            return {"status": "already_configured", "database": str(database), **target}
        snapshot.parent.mkdir(parents=True, exist_ok=True)
        snapshot.write_text(
            json.dumps(
                {
                    "captured_at": dt.datetime.now().astimezone().isoformat(),
                    "database": str(database),
                    "fields": previous,
                },
                indent=2,
            )
            + "\n",
            encoding="utf-8",
        )
        with sqlite3.connect(backup) as backup_connection:
            connection.backup(backup_connection)
        write_fields(connection, target)
        if read_fields(connection) != target:
            raise RuntimeError("Ollama app settings verification failed")
    finally:
        connection.close()
    return {"status": "configured", "database": str(database), "backup": str(backup), **target}


def rollback(database: Path, snapshot: Path) -> dict[str, object]:
    values = json.loads(snapshot.read_text(encoding="utf-8"))["fields"]
    if set(values) != set(FIELDS):
        raise RuntimeError("Snapshot does not contain the expected fields")
    connection = connect(database)
    try:
        write_fields(connection, {key: int(values[key]) for key in FIELDS})
    finally:
        connection.close()
    return {"status": "rolled_back", "database": str(database), **values}


def inspect(database: Path, target: dict[str, int]) -> dict[str, object]:
    connection = connect(database)
    try:
        values = read_fields(connection)
    finally:
        connection.close()
    return {"status": "inspected", "matches": values == target, **values}


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("action", choices=("apply", "inspect", "rollback"))
    parser.add_argument("--database", type=Path, default=default_database())
    parser.add_argument("--expose", type=int, choices=(0, 1), default=DEFAULT_TARGET["expose"])
    parser.add_argument("--context-length", type=int, default=DEFAULT_TARGET["context_length"])
    parser.add_argument(
        "--snapshot",
        type=Path,
        default=Path(__file__).resolve().parents[1] / "results" / "ollama-app-state-before.json",
    )
    args = parser.parse_args()
    target = {"expose": args.expose, "context_length": args.context_length}
    if args.action == "apply":
        result = apply(args.database, args.snapshot, target)
    elif args.action == "rollback":
        result = rollback(args.database, args.snapshot)
    else:
        result = inspect(args.database, target)
    print(json.dumps(result, indent=2))


if __name__ == "__main__":
    main()
