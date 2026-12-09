"""Per-turn file captures for code undo.

A full-workspace git snapshot is too expensive for large repositories (a
first ``git add -A`` on this machine did not finish in 60s and produced
~1 GB of objects). Code undo only needs the files a Turn actually touches,
so the file tools copy the original bytes here immediately before their
first write, and ``restore`` puts them back (or deletes files that did not
exist before the Turn).
"""

from __future__ import annotations

import json
import os
import re
import shutil
import threading
from pathlib import Path

from core.config import deepcode_home

_SAFE_ID = re.compile(r"[^A-Za-z0-9._-]+")
_LOCK = threading.Lock()


def _safe(value: str) -> str:
    return _SAFE_ID.sub("_", value)[:80] or "_"


def _turn_dir(thread_id: str, turn_id: str) -> Path:
    return deepcode_home() / "checkpoints" / _safe(thread_id) / _safe(turn_id)


def capture_for(thread_id: str, turn_id: str | None):
    """Return the ``capture(path)`` callback the file tools call first."""
    if turn_id is None:

        def _noop(_path: str) -> None:
            return None

        return _noop

    seen: set[str] = set()
    counter = 0

    def capture(raw_path: str) -> None:
        nonlocal counter
        if not raw_path:
            return
        target = Path(raw_path)
        try:
            key = os.path.normcase(os.path.abspath(str(target)))
        except (OSError, ValueError):
            return
        with _LOCK:
            if key in seen:
                return
            seen.add(key)
            directory = _turn_dir(thread_id, turn_id)
            directory.mkdir(parents=True, exist_ok=True)
            entry: dict[str, object] = {"path": str(target)}
            if target.is_file():
                counter += 1
                backup = directory / f"{counter:05d}.bak"
                try:
                    shutil.copy2(target, backup)
                except OSError:
                    return
                entry["backup"] = backup.name
            else:
                entry["backup"] = None
            with (directory / "manifest.jsonl").open("a", encoding="utf-8") as handle:
                handle.write(json.dumps(entry, ensure_ascii=False) + "\n")

    return capture


def has_manifest(thread_id: str, turn_id: str) -> bool:
    return (_turn_dir(thread_id, turn_id) / "manifest.jsonl").is_file()


def restore(thread_id: str, turn_id: str) -> int:
    """Put every captured file back; delete files the Turn created."""
    directory = _turn_dir(thread_id, turn_id)
    manifest = directory / "manifest.jsonl"
    if not manifest.is_file():
        return 0
    restored = 0
    with _LOCK:
        for line in manifest.read_text(encoding="utf-8").splitlines():
            line = line.strip()
            if not line:
                continue
            try:
                entry = json.loads(line)
            except json.JSONDecodeError:
                continue
            raw_path = entry.get("path")
            if not isinstance(raw_path, str) or not raw_path:
                continue
            target = Path(raw_path)
            backup_name = entry.get("backup")
            try:
                if isinstance(backup_name, str) and backup_name:
                    source = directory / backup_name
                    if not source.is_file():
                        continue
                    target.parent.mkdir(parents=True, exist_ok=True)
                    shutil.copy2(source, target)
                    restored += 1
                elif target.exists():
                    target.unlink()
                    restored += 1
            except OSError:
                continue
    return restored


__all__ = ["capture_for", "has_manifest", "restore"]
