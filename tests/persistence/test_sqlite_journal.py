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


def test_cannot_silently_use_wal_when_rollback_is_required(tmp_path, monkeypatch):
    import sqlite3
    from unittest.mock import MagicMock

    monkeypatch.setenv("DEEPCODE_SQLITE_JOURNAL_MODE", "truncate")
    database = Database(tmp_path / "state.sqlite3")
    connection = MagicMock()
    connection.execute.return_value.fetchone.return_value = ("wal",)
    real_connect = sqlite3.connect

    def connect(path, *args, **kwargs):
        if path == database.path:
            return connection
        return real_connect(path, *args, **kwargs)

    monkeypatch.setattr(sqlite3, "connect", connect)
    with pytest.raises(sqlite3.OperationalError, match="rollback journaling"):
        with database.read():
            pytest.fail("a connection with the wrong journal mode was handed out")
    connection.close.assert_called_once()


def test_extended_local_path_is_not_classified_as_unc(monkeypatch):
    import ntpath

    monkeypatch.setattr(sqlite_journal, "_posix_filesystem_type", lambda p: "local")
    monkeypatch.setattr(sqlite_journal, "_windows_drive_is_remote", lambda p: False)
    prefix = chr(92) * 2 + "?" + chr(92)
    assert not sqlite_journal.is_network_filesystem(
        ntpath.join(prefix + "C:", "local", "db")
    )
    assert sqlite_journal.is_network_filesystem(
        prefix + "UNC" + chr(92) + "server" + chr(92) + "share"
    )


def test_existing_wal_database_reopens_in_rollback_mode(tmp_path, monkeypatch):
    path = tmp_path / "state.sqlite3"
    monkeypatch.setenv("DEEPCODE_SQLITE_JOURNAL_MODE", "wal")
    first = Database(path)
    try:
        first.initialize()
        with first.transaction() as conn:
            conn.execute("CREATE TABLE journal_probe(value TEXT)")
            conn.execute("INSERT INTO journal_probe VALUES ('kept')")
    finally:
        first.close()
    monkeypatch.setenv("DEEPCODE_SQLITE_JOURNAL_MODE", "truncate")
    reopened = Database(path)
    try:
        reopened.initialize()
        with reopened.read() as conn:
            assert conn.execute("PRAGMA journal_mode").fetchone()[0] == "truncate"
            assert (
                conn.execute("SELECT value FROM journal_probe").fetchone()[0] == "kept"
            )
    finally:
        reopened.close()
