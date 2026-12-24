"""Safety envelope for an unattended memory consolidation pass.

Before/after snapshots, a lock against overlapping runs, and a restore that
puts every note back byte-for-byte on failure. A preview run restores the
snapshot unconditionally, so "preview" can never leave a write behind.
"""

from __future__ import annotations

import os
import shutil
import time
from dataclasses import dataclass, field
from pathlib import Path

LOCK_NAME = ".consolidate.lock"
BACKUP_DIR = ".consolidate-backups"


@dataclass
class MemorySnapshot:
    files: dict[str, bytes] = field(default_factory=dict)
    backup: Path | None = None


def snapshot(directory: Path, *, keep: bool = True) -> MemorySnapshot:
    """Capture every note's bytes; optionally copy them to a backup dir."""
    files: dict[str, bytes] = {}
    if directory.is_dir():
        for path in sorted(directory.iterdir()):
            if path.is_file() and path.name != LOCK_NAME:
                try:
                    files[path.name] = path.read_bytes()
                except OSError:
                    continue
    backup: Path | None = None
    if keep and files:
        backup = directory / BACKUP_DIR / str(int(time.time()))
        backup.mkdir(parents=True, exist_ok=True)
        for name, payload in files.items():
            (backup / name).write_bytes(payload)
    return MemorySnapshot(files=files, backup=backup)


def diff(before: MemorySnapshot, directory: Path) -> dict[str, list[str]]:
    """Names added / changed / removed since the snapshot."""
    current: dict[str, bytes] = {}
    if directory.is_dir():
        for path in directory.iterdir():
            if path.is_file() and path.name != LOCK_NAME:
                try:
                    current[path.name] = path.read_bytes()
                except OSError:
                    continue
    added = sorted(set(current) - set(before.files))
    removed = sorted(set(before.files) - set(current))
    changed = sorted(
        name
        for name in set(current) & set(before.files)
        if current[name] != before.files[name]
    )
    return {"added": added, "changed": changed, "removed": removed}


def restore(before: MemorySnapshot, directory: Path) -> None:
    """Put the directory back exactly as the snapshot saw it."""
    if directory.is_dir():
        for path in directory.iterdir():
            if (
                path.is_file()
                and path.name not in before.files
                and path.name != LOCK_NAME
            ):
                try:
                    path.unlink()
                except OSError:
                    pass
    for name, payload in before.files.items():
        target = directory / name
        try:
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(payload)
        except OSError:
            continue


def acquire_lock(directory: Path, *, stale_seconds: float = 3600) -> Path | None:
    """Take the consolidation lock; ``None`` when another live run holds it."""
    directory.mkdir(parents=True, exist_ok=True)
    lock = directory / LOCK_NAME
    try:
        if lock.exists() and time.time() - lock.stat().st_mtime < stale_seconds:
            return None
        lock.write_text(f"{os.getpid()}\n{time.time():.0f}\n", encoding="utf-8")
    except OSError:
        return None
    return lock


def release(lock: Path | None) -> None:
    if lock is None:
        return
    try:
        lock.unlink()
    except OSError:
        pass


def prune_backups(directory: Path, *, keep: int = 3) -> None:
    """Keep only the newest few backup directories."""
    root = directory / BACKUP_DIR
    if not root.is_dir():
        return
    backups = sorted(
        (path for path in root.iterdir() if path.is_dir()),
        key=lambda path: path.name,
    )
    for path in backups[:-keep] if keep > 0 else backups:
        shutil.rmtree(path, ignore_errors=True)


__all__ = [
    "BACKUP_DIR",
    "LOCK_NAME",
    "MemorySnapshot",
    "acquire_lock",
    "diff",
    "prune_backups",
    "release",
    "restore",
    "snapshot",
]
