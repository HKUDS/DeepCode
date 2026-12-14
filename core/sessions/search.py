"""Full-text search helpers for the JSONL session store.

The store keeps the query surface, but the ranking and snippet logic lives
here so the already-large ``store.py`` does not grow another concern. The
SQLite FTS5 index is an optimisation; every path falls back to a JSONL scan
when the index is unavailable or cannot answer the query.
"""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import asdict, dataclass
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from core.sessions.models import Session
    from core.sessions.store import SessionStore

MAX_SEARCH_BODY_CHARS = 64_000
MAX_SEARCH_MESSAGE_CHARS = 8_000


@dataclass(frozen=True, slots=True)
class SessionSearchHit:
    """One ranked full-text match over a Session transcript."""

    session_id: str
    title: str
    updated_at: str
    snippet: str

    def to_dict(self) -> dict[str, str]:
        return asdict(self)


def search_text(session: Session) -> str | None:
    """Return a complete bounded search document, or use JSONL for this session."""
    parts: list[str] = []
    remaining = MAX_SEARCH_BODY_CHARS
    for message in session.messages:
        if message.role == "system":
            continue
        content = message.content.strip()
        if not content:
            continue
        if len(content) > min(MAX_SEARCH_MESSAGE_CHARS, remaining):
            return None
        parts.append(content)
        remaining -= len(content) + 1
    return "\n".join(parts)


def search_sessions(
    store: SessionStore, query: str, *, limit: int = 20
) -> list[SessionSearchHit]:
    """Search titles and transcripts through the index, then the JSONL scan."""

    text = query.strip()
    if not text:
        return []
    limit = max(1, int(limit))
    with store._lock:
        if store._index is not None and store._index.available:
            store._ensure_reconciled()
            hits = store._index.search(text, limit=limit)
            if hits is not None:
                if len(hits) >= limit:
                    return hits
                unindexed = store._index.unindexed_search_ids()
                if unindexed is not None:
                    return hits + _scan(
                        store, text, limit=limit - len(hits), session_ids=unindexed
                    )
        return _scan(store, text, limit=limit)


def _scan(
    store: SessionStore,
    query: str,
    *,
    limit: int,
    session_ids: Iterable[str] | None = None,
) -> list[SessionSearchHit]:
    needle = query.casefold()
    terms = [term for term in needle.split() if term]
    if not terms:
        return []
    hits: list[tuple[int, SessionSearchHit]] = []
    for session_id in store._disk_session_ids() if session_ids is None else session_ids:
        session = store.get_session(session_id)
        if session is None:
            continue
        searchable = "\n".join(
            [session.title or ""]
            + [
                message.content
                for message in session.messages
                if message.role != "system"
            ]
        )
        folded = searchable.casefold()
        if not all(term in folded for term in terms):
            continue
        score = sum(folded.count(term) for term in terms)
        hits.append(
            (
                score,
                SessionSearchHit(
                    session_id=session.session_id,
                    title=session.title,
                    updated_at=session.updated_at,
                    snippet=_snippet_around(searchable, terms[0]),
                ),
            )
        )
    hits.sort(key=lambda item: (item[0], item[1].updated_at), reverse=True)
    return [hit for _, hit in hits[:limit]]


def _snippet_around(text: str, needle: str, *, radius: int = 80) -> str:
    """A single-line window around the first match, or an empty string."""

    index = text.casefold().find(needle.casefold())
    if index < 0:
        return ""
    start = max(0, index - radius)
    end = min(len(text), index + len(needle) + radius)
    snippet = " ".join(text[start:end].split())
    return ("…" if start else "") + snippet + ("…" if end < len(text) else "")


__all__ = [
    "SessionSearchHit",
    "search_sessions",
    "search_text",
]
