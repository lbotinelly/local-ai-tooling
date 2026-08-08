#!/usr/bin/env python3
"""Cross-platform, dependency-free host capability detection for adaptive setup."""

from __future__ import annotations

import argparse
import ctypes
import json
import os
import platform
import re
import shutil
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path

GIB = 1024**3


def run_text(command: list[str]) -> str | None:
    try:
        return subprocess.run(command, capture_output=True, text=True, timeout=8, check=True).stdout.strip()
    except (OSError, subprocess.SubprocessError):
        return None


def total_ram_gib() -> float | None:
    system = platform.system()
    if system == "Windows":
        class MemoryStatus(ctypes.Structure):
            _fields_ = [("dwLength", ctypes.c_ulong), ("dwMemoryLoad", ctypes.c_ulong),
                        ("ullTotalPhys", ctypes.c_ulonglong), ("ullAvailPhys", ctypes.c_ulonglong),
                        ("ullTotalPageFile", ctypes.c_ulonglong), ("ullAvailPageFile", ctypes.c_ulonglong),
                        ("ullTotalVirtual", ctypes.c_ulonglong), ("ullAvailVirtual", ctypes.c_ulonglong),
                        ("ullAvailExtendedVirtual", ctypes.c_ulonglong)]
        status = MemoryStatus()
        status.dwLength = ctypes.sizeof(status)
        if ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(status)):
            return round(status.ullTotalPhys / GIB, 2)
    elif system == "Linux":
        try:
            value = next(line for line in Path("/proc/meminfo").read_text().splitlines() if line.startswith("MemTotal:"))
            return round(int(value.split()[1]) * 1024 / GIB, 2)
        except (OSError, StopIteration, ValueError):
            pass
    elif system == "Darwin":
        value = run_text(["sysctl", "-n", "hw.memsize"])
        if value and value.isdigit():
            return round(int(value) / GIB, 2)
    return None


def default_logs() -> list[Path]:
    candidates: list[Path] = []
    local = os.environ.get("LOCALAPPDATA")
    if local:
        candidates.append(Path(local) / "Ollama" / "server.log")
    candidates.extend([Path.home() / ".ollama" / "logs" / "server.log", Path.home() / "Library" / "Logs" / "Ollama" / "server.log"])
    return candidates


def from_ollama_log(paths: list[Path]) -> dict | None:
    pattern = re.compile(
        r"inference compute.*?library=(?P<backend>\S+).*?name=(?:\"(?P<quoted>[^\"]+)\"|(?P<plain>\S+)).*?total=\"(?P<total>[0-9.]+) GiB\".*?available=\"(?P<available>[0-9.]+) GiB\"",
        re.IGNORECASE,
    )
    latest = None
    for path in paths:
        try:
            text = path.read_text(encoding="utf-8", errors="replace")
        except OSError:
            continue
        matches = list(pattern.finditer(text))
        if matches:
            match = matches[-1]
            latest = {
                "name": match.group("quoted") or match.group("plain"),
                "backend": match.group("backend").lower(),
                "vram_total_gib": float(match.group("total")),
                "vram_available_gib": float(match.group("available")),
                "source": str(path),
            }
    return latest


def from_nvidia_smi() -> dict | None:
    if not shutil.which("nvidia-smi"):
        return None
    output = run_text(["nvidia-smi", "--query-gpu=name,memory.total,memory.free", "--format=csv,noheader,nounits"])
    if not output:
        return None
    rows = []
    for line in output.splitlines():
        fields = [part.strip() for part in line.rsplit(",", 2)]
        if len(fields) == 3:
            try:
                rows.append((fields[0], float(fields[1]) / 1024, float(fields[2]) / 1024))
            except ValueError:
                pass
    if not rows:
        return None
    name, total, available = max(rows, key=lambda row: row[1])
    return {"name": name, "backend": "cuda", "vram_total_gib": round(total, 2),
            "vram_available_gib": round(available, 2), "source": "nvidia-smi"}


def from_windows_registry() -> dict | None:
    if platform.system() != "Windows":
        return None
    try:
        import winreg
        root = winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, r"SYSTEM\CurrentControlSet\Control\Video")
        rows = []
        for guid_index in range(winreg.QueryInfoKey(root)[0]):
            guid = winreg.EnumKey(root, guid_index)
            guid_key = winreg.OpenKey(root, guid)
            for adapter_index in range(winreg.QueryInfoKey(guid_key)[0]):
                adapter = winreg.EnumKey(guid_key, adapter_index)
                try:
                    key = winreg.OpenKey(guid_key, adapter)
                    raw, _ = winreg.QueryValueEx(key, "HardwareInformation.qwMemorySize")
                    name, _ = winreg.QueryValueEx(key, "HardwareInformation.AdapterString")
                    size = int.from_bytes(raw, "little") if isinstance(raw, bytes) else int(raw)
                    if isinstance(name, bytes):
                        name = name.decode("utf-16-le", errors="replace")
                    if size > 0:
                        rows.append((str(name).rstrip("\x00�"), size))
                except OSError:
                    continue
        if not rows:
            return None
        name, size = max(rows, key=lambda row: row[1])
        gib = size / GIB
        nearest = round(gib)
        reported_gib = float(nearest) if abs(gib - nearest) <= 0.25 else round(gib, 2)
        return {"name": name, "backend": "windows-gpu", "vram_total_gib": reported_gib,
                "vram_available_gib": None, "source": "Windows HardwareInformation.qwMemorySize registry value"}
    except (OSError, ImportError, ValueError):
        return None


def detect(server_logs: list[Path], vram_override: float | None = None, backend_override: str | None = None) -> dict:
    accelerator = from_ollama_log(server_logs) or from_nvidia_smi() or from_windows_registry()
    ram = total_ram_gib()
    if platform.system() == "Darwin" and accelerator is None and ram:
        accelerator = {"name": "Apple unified memory", "backend": "metal", "vram_total_gib": round(ram * 0.75, 2),
                       "vram_available_gib": None, "source": "sysctl (75% unified-memory budget)"}
    if vram_override is not None:
        accelerator = accelerator or {"name": "manual override", "vram_available_gib": None, "source": "--vram-gib"}
        accelerator["vram_total_gib"] = vram_override
        accelerator["source"] = "--vram-gib"
    if backend_override:
        accelerator = accelerator or {"name": "manual override", "vram_total_gib": None, "vram_available_gib": None, "source": "--backend"}
        accelerator["backend"] = backend_override
    return {
        "schema_version": 1,
        "detected_at": datetime.now(timezone.utc).isoformat(),
        "platform": {"system": platform.system(), "release": platform.release(), "machine": platform.machine(), "ram_gib": ram},
        "accelerator": accelerator,
        "ollama": {"executable": shutil.which("ollama"), "server_logs_checked": [str(path) for path in server_logs]},
        "warnings": [] if accelerator and accelerator.get("vram_total_gib") else ["VRAM was not detected; pass --vram-gib explicitly."],
    }


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--server-log", action="append", type=Path, default=[])
    parser.add_argument("--vram-gib", type=float)
    parser.add_argument("--backend")
    parser.add_argument("--output", type=Path)
    args = parser.parse_args()
    result = detect(args.server_log or default_logs(), args.vram_gib, args.backend)
    payload = json.dumps(result, indent=2)
    if args.output:
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(payload + "\n", encoding="utf-8")
    print(payload)
    return 0 if result["accelerator"] else 2


if __name__ == "__main__":
    sys.exit(main())
