from __future__ import annotations

from pathlib import Path

import pytest

from core.persistence import sqlite_journal
from core.persistence.database import Database


def test_default_is_wal_on_local_storage(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
):
    monkeypatch.delenv("DEEPCODE_SQLITE_JOURNAL_MODE", raising=False)
    monkeypatch.setattr(sqlite_journal, "is_network_filesystem", lambda _path: False)

    database = Database(tmp_path / "state.sqlite3")
    database.initialize()
    try:
        with database.read() as connection:
            assert connection.execute("PRAGMA journal_mode").fetchone()[0] == "wal"
    finally:
        database.close()


def test_network_storage_uses_truncate_on_every_connection(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
):
    monkeypatch.delenv("DEEPCODE_SQLITE_JOURNAL_MODE", raising=False)
    monkeypatch.setattr(sqlite_journal, "is_network_filesystem", lambda _path: True)

    database = Database(tmp_path / "state.sqlite3")
    database.initialize()
    try:
        with database.read() as connection:
            assert connection.execute("PRAGMA journal_mode").fetchone()[0] == "truncate"
        with database.transaction() as connection:
            assert connection.execute("PRAGMA journal_mode").fetchone()[0] == "truncate"
        assert database._anchor is None
    finally:
        database.close()


def test_environment_override_wins(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setattr(sqlite_journal, "is_network_filesystem", lambda _path: False)
    monkeypatch.setenv("DEEPCODE_SQLITE_JOURNAL_MODE", "truncate")

    database = Database(tmp_path / "state.sqlite3")
    database.initialize()
    try:
        with database.read() as connection:
            assert connection.execute("PRAGMA journal_mode").fetchone()[0] == "truncate"
    finally:
        database.close()


def test_invalid_environment_override_falls_back_to_detection(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
):
    monkeypatch.setattr(sqlite_journal, "is_network_filesystem", lambda _path: False)
    monkeypatch.setenv("DEEPCODE_SQLITE_JOURNAL_MODE", "walrus")

    assert sqlite_journal.journal_mode_for_path(tmp_path) == "wal"


def test_fstype_classifier_recognizes_network_mounts():
    assert sqlite_journal._is_network_fstype("nfs") is True
    assert sqlite_journal._is_network_fstype("smbfs") is True
    assert sqlite_journal._is_network_fstype("magic:0x6969") is True
    assert sqlite_journal._is_network_fstype("magic:0xfe534d42") is True
    assert sqlite_journal._is_network_fstype("ext4") is False
    assert sqlite_journal._is_network_fstype("magic:0xef53") is False
    assert sqlite_journal._is_network_fstype(None) is False


def test_unc_paths_are_network_without_statfs():
    assert sqlite_journal.is_network_filesystem(r"\\server\share\state.sqlite3") is True
