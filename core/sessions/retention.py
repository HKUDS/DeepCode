"""Transcript retention driven by Claude Code's ``cleanupPeriodDays``.

Claude Code deletes local chat transcripts whose last activity is older than
``cleanupPeriodDays`` (its own default is 30 days). DEEPCODE only prunes when
the key is explicitly configured with a positive value: a compatibility layer
must not silently delete a user's history because a file never mentioned
retention.

Deletion goes through a caller-supplied deleter when one is given, so a pruned
Session gets the same tombstone / projection cleanup as a user-requested
deletion. Without one (unit tests, headless tools) the store's own
``delete_session`` is used, still guarded by the cross-process activity lease
so a Session open in another surface is skipped, never killed.
"""

from __future__ import annotations

import json
import logging
import os
from collections.abc import Callable
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

logger = logging.getLogger(__name__)

# ``list_sessions`` is limit-bounded; ask for effectively everything. The store
# slices to the real count, so an oversized limit only costs the SQLite LIMIT.
_SCAN_LIMIT = 1_000_000

_CLEANUP_KEY = "cleanupPeriodDays"


def parse_session_timestamp(value: str | None) -> datetime | None:
    """Parse a Session ``updated_at`` string, normalizing to UTC.

    Both ``+00:00`` (``datetime.isoformat``) and ``Z`` forms occur in the
    wild; an empty or malformed value yields ``None`` so the caller skips the
    Session rather than guessing its age.
    """

    text = (value or "").strip()
    if not text:
        return None
    if text.endswith("Z"):
        text = text[:-1] + "+00:00"
    try:
        parsed = datetime.fromisoformat(text)
    except ValueError:
        return None
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed.astimezone(timezone.utc)


def _config_dir() -> Path:
    return Path(os.environ.get("CLAUDE_CONFIG_DIR") or (Path.home() / ".claude"))


def _settings_paths(workspace: str | None, *, project_trusted: bool) -> list[Path]:
    paths = [_config_dir() / "settings.json"]
    if project_trusted and workspace:
        project = Path(workspace) / ".claude"
        paths.extend([project / "settings.json", project / "settings.local.json"])
    return paths


def _read_json(path: Path) -> dict | None:
    try:
        raw = path.read_text(encoding="utf-8-sig")
    except (OSError, UnicodeDecodeError):
        return None
    if not raw.strip():
        return None
    try:
        value = json.loads(raw)
    except json.JSONDecodeError:
        return None
    return value if isinstance(value, dict) else None


def resolve_cleanup_period_days(
    workspace: str | None, *, project_trusted: bool = False
) -> int | None:
    """The configured retention window, or ``None`` when nothing selects one.

    User settings load always; project settings only for a trusted workspace,
    with ``settings.local.json`` after ``settings.json``. A non-integer or
    negative value is ignored rather than guessed at, and ``0`` is returned as
    ``0`` because that is Claude Code's "keep forever".
    """
    selected: int | None = None
    for path in _settings_paths(workspace, project_trusted=project_trusted):
        data = _read_json(path)
        if data is None:
            continue
        value = data.get(_CLEANUP_KEY)
        if isinstance(value, bool) or not isinstance(value, int):
            continue
        if value < 0:
            continue
        selected = value
    return selected


def prune_expired_sessions(
    store: Any,
    days: int,
    *,
    deleter: Callable[[str], Any] | None = None,
    now: datetime | None = None,
) -> int:
    """Delete Sessions whose last activity predates ``days``; return the count.

    ``days <= 0`` is a no-op (``0`` is Claude Code's "keep forever"). Sessions
    with an unparseable timestamp, a pending deletion tombstone, or a live
    cross-process owner are left alone. ``deleter`` receives the session id;
    when omitted, ``store.delete_session`` runs under an acquisition of the
    activity lease.
    """

    if days <= 0:
        return 0
    moment = now or datetime.now(timezone.utc)
    cutoff = moment - timedelta(days=days)
    removed = 0

    for summary in store.list_sessions(limit=_SCAN_LIMIT):
        session_id = summary.session_id
        updated = parse_session_timestamp(summary.updated_at)
        if updated is None or updated >= cutoff:
            continue
        if store.is_deletion_pending(session_id):
            continue

        if deleter is not None:
            try:
                deleter(session_id)
            except Exception:  # noqa: BLE001 - one live/odd Session must not stop the sweep
                logger.info(
                    "retention: skipped session %s (deletion refused)", session_id
                )
                continue
            removed += 1
            continue

        lease = store.acquire_deletion_lease(session_id)
        if lease is None:
            continue
        try:
            if store.delete_session(session_id):
                removed += 1
        finally:
            lease.close()

    return removed


__all__ = [
    "parse_session_timestamp",
    "prune_expired_sessions",
    "resolve_cleanup_period_days",
]
