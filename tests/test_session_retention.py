"""Session retention: the opt-in ``cleanupPeriodDays`` sweep.

Deleting a transcript is destructive, so the tests pin the refusals as tightly
as the deletions: an unparseable timestamp, a pending tombstone, a live
cross-process owner and a deleter that refuses all leave the Session alone.
"""

from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone
from pathlib import Path

from core.sessions.retention import (
    parse_session_timestamp,
    prune_expired_sessions,
    resolve_cleanup_period_days,
)


def _iso(days_ago: float) -> str:
    moment = datetime.now(timezone.utc) - timedelta(days=days_ago)
    return moment.isoformat()


class _Summary:
    def __init__(self, session_id: str, updated_at: str | None) -> None:
        self.session_id = session_id
        self.updated_at = updated_at


class _Lease:
    def __init__(self) -> None:
        self.closed = False

    def close(self) -> None:
        self.closed = True


class _Store:
    def __init__(
        self,
        summaries: list[_Summary],
        *,
        pending: set[str] | None = None,
        leased: set[str] | None = None,
    ) -> None:
        self.summaries = summaries
        self.pending = pending or set()
        self.leased = leased or set()
        self.deleted: list[str] = []
        self.leases: list[_Lease] = []

    def list_sessions(self, *, limit: int):
        return list(self.summaries)

    def is_deletion_pending(self, session_id: str) -> bool:
        return session_id in self.pending

    def acquire_deletion_lease(self, session_id: str):
        if session_id in self.leased:
            return None
        lease = _Lease()
        self.leases.append(lease)
        return lease

    def delete_session(self, session_id: str) -> bool:
        self.deleted.append(session_id)
        return True


def test_timestamps_accept_z_and_offsets_and_normalize_to_utc():
    zulu = parse_session_timestamp("2026-01-02T03:04:05Z")
    offset = parse_session_timestamp("2026-01-02T11:04:05+08:00")
    naive = parse_session_timestamp("2026-01-02T03:04:05")

    assert zulu == offset == naive
    assert zulu is not None and zulu.tzinfo is timezone.utc


def test_bad_or_empty_timestamps_are_skipped_not_guessed():
    assert parse_session_timestamp(None) is None
    assert parse_session_timestamp("") is None
    assert parse_session_timestamp("yesterday") is None


def test_zero_or_negative_days_never_delete():
    store = _Store([_Summary("old", _iso(400))])

    assert prune_expired_sessions(store, 0) == 0
    assert prune_expired_sessions(store, -1) == 0
    assert store.deleted == []


def test_old_sessions_are_deleted_and_fresh_ones_kept():
    store = _Store(
        [
            _Summary("old", _iso(40)),
            _Summary("fresh", _iso(1)),
            _Summary("bad", "not a date"),
        ]
    )

    removed = prune_expired_sessions(store, 30)

    assert removed == 1
    assert store.deleted == ["old"]
    assert all(lease.closed for lease in store.leases)


def test_pending_deletions_and_live_owners_are_skipped():
    store = _Store(
        [
            _Summary("pending", _iso(40)),
            _Summary("busy", _iso(40)),
            _Summary("free", _iso(40)),
        ],
        pending={"pending"},
        leased={"busy"},
    )

    removed = prune_expired_sessions(store, 30)

    assert removed == 1
    assert store.deleted == ["free"]


def test_a_refusing_deleter_does_not_stop_the_sweep():
    store = _Store([_Summary("refused", _iso(40)), _Summary("gone", _iso(40))])
    seen: list[str] = []

    def deleter(session_id: str) -> None:
        seen.append(session_id)
        if session_id == "refused":
            raise RuntimeError("still open in another surface")

    removed = prune_expired_sessions(store, 30, deleter=deleter)

    assert seen == ["refused", "gone"]
    assert removed == 1
    assert store.deleted == []


def _write(path: Path, value: object) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value), encoding="utf-8")


def test_cleanup_period_is_opt_in_and_trust_gated(tmp_path, monkeypatch):
    home = tmp_path / "claude-home"
    workspace = tmp_path / "project"
    home.mkdir()
    monkeypatch.setenv("CLAUDE_CONFIG_DIR", str(home))

    assert resolve_cleanup_period_days(None) is None

    _write(home / "settings.json", {"cleanupPeriodDays": 30})
    _write(workspace / ".claude" / "settings.json", {"cleanupPeriodDays": 7})
    _write(workspace / ".claude" / "settings.local.json", {"cleanupPeriodDays": 3})

    assert resolve_cleanup_period_days(str(workspace), project_trusted=False) == 30
    assert resolve_cleanup_period_days(str(workspace), project_trusted=True) == 3


def test_zero_means_keep_forever_and_bad_values_are_ignored(tmp_path, monkeypatch):
    home = tmp_path / "claude-home"
    home.mkdir()
    monkeypatch.setenv("CLAUDE_CONFIG_DIR", str(home))

    _write(home / "settings.json", {"cleanupPeriodDays": 0})
    assert resolve_cleanup_period_days(None) == 0

    _write(home / "settings.json", {"cleanupPeriodDays": "30"})
    assert resolve_cleanup_period_days(None) is None

    _write(home / "settings.json", {"cleanupPeriodDays": -5})
    assert resolve_cleanup_period_days(None) is None
