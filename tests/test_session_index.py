"""Tests for the derived SQLite session index and its store integration.

The index is an optimisation over the JSONL source of truth, so the load-
bearing property is *parity*: an index-served query must return exactly what
the pure-JSONL scan returns. We also cover self-heal (a deleted index.db
rebuilds from disk) and graceful fallback (use_index=False).
"""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from core.sessions.store import SessionStore


def test_default_root_follows_deepcode_home(tmp_path, monkeypatch):
    home = tmp_path / "deepcode-home"
    monkeypatch.setenv("DEEPCODE_HOME", str(home))

    store = SessionStore(use_index=False)

    assert store.root == (home / "sessions").resolve()


def _seed(store: SessionStore) -> dict[str, str]:
    """Create three sessions with messages/tasks; return {title: id}."""
    ids: dict[str, str] = {}
    for title in ("alpha", "beta", "gamma"):
        s = store.create_session(title=title)
        ids[title] = s.session_id
        store.append_message(s.session_id, "user", f"hello from {title}")
        store.append_message(s.session_id, "assistant", f"hi {title}")
    store.attach_task(
        ids["beta"], "task-42", task_kind="paper2code", task_dir="/tmp/t42"
    )
    return ids


def test_index_db_created(tmp_path):
    store = SessionStore(tmp_path)
    store.create_session(title="x")
    assert (tmp_path / "index.db").exists()
    assert store._index is not None and store._index.available


def test_list_parity_index_vs_scan(tmp_path):
    store = SessionStore(tmp_path)
    _seed(store)
    from_index = store.list_sessions(limit=50)
    from_scan = store._list_sessions_scan(limit=50, order="recent")
    # Same sessions, same order, same counts.
    assert [s.session_id for s in from_index] == [s.session_id for s in from_scan]
    by_id = {s.session_id: s for s in from_scan}
    for s in from_index:
        assert s.message_count == by_id[s.session_id].message_count
        assert s.task_count == by_id[s.session_id].task_count


def test_message_and_task_counts(tmp_path):
    store = SessionStore(tmp_path)
    ids = _seed(store)
    listing = {s.session_id: s for s in store.list_sessions()}
    assert listing[ids["alpha"]].message_count == 2
    assert listing[ids["beta"]].task_count == 1
    assert listing[ids["alpha"]].task_count == 0


def test_find_session_by_task_uses_index(tmp_path):
    store = SessionStore(tmp_path)
    ids = _seed(store)
    found = store.find_session_by_task("task-42")
    assert found is not None and found.session_id == ids["beta"]
    assert store.find_session_by_task("nonexistent") is None


def test_list_attached_tasks(tmp_path):
    store = SessionStore(tmp_path)
    ids = _seed(store)
    pairs = store.list_attached_tasks()
    assert len(pairs) == 1
    session, task = pairs[0]
    assert session.session_id == ids["beta"]
    assert task.task_id == "task-42"


def test_delete_removes_from_index(tmp_path):
    store = SessionStore(tmp_path)
    ids = _seed(store)
    assert store.delete_session(ids["alpha"]) is True
    remaining = {s.session_id for s in store.list_sessions()}
    assert ids["alpha"] not in remaining
    assert ids["beta"] in remaining


def test_task_status_update_reflected(tmp_path):
    store = SessionStore(tmp_path)
    ids = _seed(store)
    store.update_task_status(ids["beta"], "task-42", "completed")
    # Still resolvable, and the underlying task carries the new status.
    found = store.find_session_by_task("task-42")
    assert found is not None
    assert found.tasks[0].status == "completed"


def test_self_heal_after_index_deleted(tmp_path):
    # Build sessions, then simulate a wiped/absent index (older build).
    store1 = SessionStore(tmp_path)
    ids = _seed(store1)
    store1._index.close()
    (tmp_path / "index.db").unlink()

    # A fresh store sees an empty index but non-empty disk → reconcile rebuild.
    store2 = SessionStore(tmp_path)
    listing = store2.list_sessions()
    assert {s.session_id for s in listing} == set(ids.values())
    # The task link was rebuilt from JSONL too.
    assert store2.find_session_by_task("task-42").session_id == ids["beta"]


def test_long_lived_reader_observes_another_process_writer(tmp_path):
    """CLI and Desktop stores must converge without restarting either side."""

    cli_store = SessionStore(tmp_path)
    session = cli_store.create_session(
        title="shared",
        metadata={"workspace": str(tmp_path)},
    )
    desktop_store = SessionStore(tmp_path)

    assert desktop_store.get_session(session.session_id).messages == []
    assert desktop_store.list_sessions()[0].message_count == 0

    cli_store.append_message(session.session_id, "user", "from CLI")
    cli_store.append_message(session.session_id, "assistant", "shared reply")

    reloaded = desktop_store.get_session(session.session_id)
    assert [message.content for message in reloaded.messages] == [
        "from CLI",
        "shared reply",
    ]
    assert desktop_store.list_sessions()[0].message_count == 2


def test_reindex_rebuilds(tmp_path):
    store = SessionStore(tmp_path)
    ids = _seed(store)
    n = store.reindex()
    assert n == 3
    assert {s.session_id for s in store.list_sessions()} == set(ids.values())


def test_fallback_without_index_matches(tmp_path):
    # use_index=False forces the pure-JSONL path; results must be identical.
    indexed = SessionStore(tmp_path / "a")
    plain = SessionStore(tmp_path / "b", use_index=False)
    assert plain._index is None
    for store in (indexed, plain):
        s = store.create_session(title="one")
        store.append_message(s.session_id, "user", "hi")
        store.attach_task(s.session_id, "t1", task_kind="k", task_dir="/tmp")
    a = store_summary(indexed)
    b = store_summary(plain)
    assert a == b


def test_search_finds_titles_and_transcripts(tmp_path):
    store = SessionStore(tmp_path)
    ids = _seed(store)

    assert {hit.session_id for hit in store.search_sessions("hello")} == set(
        ids.values()
    )
    assert [hit.session_id for hit in store.search_sessions("alpha")] == [ids["alpha"]]
    assert store.search_sessions("no such text") == []
    assert store.search_sessions("   ") == []


def test_search_parity_index_vs_scan(tmp_path):
    indexed = SessionStore(tmp_path / "indexed")
    plain = SessionStore(tmp_path / "plain", use_index=False)
    for store in (indexed, plain):
        for title in ("one", "two"):
            session = store.create_session(title=title)
            store.append_message(session.session_id, "user", f"hello from {title}")

    assert plain._index is None
    assert {hit.title for hit in indexed.search_sessions("hello")} == {
        hit.title for hit in plain.search_sessions("hello")
    }


def test_search_handles_cjk_and_short_queries(tmp_path):
    store = SessionStore(tmp_path)
    session = store.create_session(title="中文")
    store.append_message(session.session_id, "user", "你好世界，今天天气不错")

    assert [hit.session_id for hit in store.search_sessions("你好世")] == [
        session.session_id
    ]
    # Two characters are below the trigram minimum; the JSONL scan still finds them.
    assert [hit.session_id for hit in store.search_sessions("你好")] == [
        session.session_id
    ]


def test_search_removes_deleted_session(tmp_path):
    store = SessionStore(tmp_path)
    ids = _seed(store)

    assert store.delete_session(ids["alpha"]) is True
    assert ids["alpha"] not in {
        hit.session_id for hit in store.search_sessions("hello")
    }


def test_search_self_heals_after_index_deleted(tmp_path):
    store1 = SessionStore(tmp_path)
    ids = _seed(store1)
    store1._index.close()
    (tmp_path / "index.db").unlink()

    store2 = SessionStore(tmp_path)
    assert {hit.session_id for hit in store2.search_sessions("hello")} == set(
        ids.values()
    )


def test_search_falls_back_when_fts_is_unavailable(tmp_path, monkeypatch):
    from core.sessions.index import SessionIndex

    monkeypatch.setattr(SessionIndex, "_init_fts", lambda self, connection: False)
    store = SessionStore(tmp_path)
    session = store.create_session(title="no fts")
    store.append_message(session.session_id, "user", "hello from the scan path")

    assert [hit.session_id for hit in store.search_sessions("hello")] == [
        session.session_id
    ]


def store_summary(store: SessionStore) -> list[tuple[str, int, int]]:
    return [
        (s.title, s.message_count, s.task_count)
        for s in store.list_sessions(order="oldest")
    ]


def test_store_close_releases_index_for_offline_replacement(tmp_path):
    import sqlite3

    store = SessionStore(tmp_path / "sessions")
    index = store._index
    assert index is not None and index.available
    connection = index._conn
    store.close()
    store.close()
    assert not index.available
    with pytest.raises(sqlite3.ProgrammingError, match="closed"):
        connection.execute("SELECT 1")
    (store.root / "index.db").unlink()


def test_search_tracks_writes_after_first_search(tmp_path):
    store = SessionStore(tmp_path)
    item = store.create_session(title="Before rename")
    assert store.search_sessions("Before")
    store.append_message(item.session_id, "user", "fresh transcript text")
    assert [hit.session_id for hit in store.search_sessions("fresh")] == [
        item.session_id
    ]
    store.rename_session(item.session_id, "Changed title")
    assert store.search_sessions("Changed") and not store.search_sessions("Before")
    other = store.create_session(title="Later creation")
    assert [hit.session_id for hit in store.search_sessions("Later")] == [
        other.session_id
    ]


def test_search_finds_matches_outside_the_fts_budget(tmp_path):
    from core.sessions.search import MAX_SEARCH_MESSAGE_CHARS

    store = SessionStore(tmp_path)
    large = store.create_session(title="long history")
    store.append_message(
        large.session_id, "user", "z" * MAX_SEARCH_MESSAGE_CHARS + " appendix marker"
    )
    small = store.create_session(title="short history")
    store.append_message(small.session_id, "user", "appendix marker")
    assert {hit.session_id for hit in store.search_sessions("appendix")} == {
        large.session_id,
        small.session_id,
    }


def test_second_cli_store_reuses_unchanged_search_documents(tmp_path, monkeypatch):
    first = SessionStore(tmp_path)
    session = first.create_session(title="Existing history")
    first.append_message(session.session_id, "user", "A searchable decision")
    assert first.search_sessions("decision")
    first.close()
    second = SessionStore(tmp_path)
    try:
        if not second._index._fts_ready or second._index._fts_tokenizer != "trigram":
            import pytest

            pytest.skip("requires SQLite trigram FTS")

        def no_reload(*_args):
            raise AssertionError("unchanged JSONL should not be re-read")

        monkeypatch.setattr(second, "get_session", no_reload)
        assert [hit.session_id for hit in second.search_sessions("decision")] == [
            session.session_id
        ]
    finally:
        second.close()
