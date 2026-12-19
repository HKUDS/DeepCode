"""Bridge the ``request_user_input`` tool to interactive clients.

The agent tool asks the user one question at a time through an injected
callback. The app-server has no terminal of its own, so this service turns
each question into ``userinput.requested`` on the event stream and blocks the
tool until the client answers with ``userinput/respond`` (or the deadline
passes, in which case the model is told to proceed on an assumption).
"""

from __future__ import annotations

import asyncio
import threading
from dataclasses import dataclass, field
from typing import Any
from uuid import uuid4

from core.domain.common import utc_now
from core.persistence.database import Database
from core.persistence.event_repository import EventRepository
from core.application.event_service import EventBroker

# How long one question may wait for a person before the tool degrades.
USER_INPUT_TIMEOUT_SECONDS = 300.0
_NO_ANSWER = (
    "No answer was provided in time. Make a reasonable assumption, state it "
    "briefly, and continue."
)

REQUESTED_EVENT = "userinput.requested"
RESOLVED_EVENT = "userinput.resolved"


@dataclass(slots=True)
class _PendingQuestion:
    request_id: str
    thread_id: str
    turn_id: str | None
    question: str
    options: tuple[str, ...]
    loop: asyncio.AbstractEventLoop
    event: asyncio.Event = field(default_factory=asyncio.Event)
    answer: str | None = None


class UserInputService:
    """One question/answer channel shared by every app-server client."""

    def __init__(self, database: Database, broker: EventBroker) -> None:
        self._database = database
        self._broker = broker
        self._pending: dict[str, _PendingQuestion] = {}
        self._lock = threading.Lock()

    # -- tool callback --------------------------------------------------------

    def ask(
        self,
        thread_id: str,
        turn_id: str | None,
        question: str,
        options: list[str] | None = None,
    ):
        """Return an awaitable the agent tool blocks on for one answer."""

        async def _wait() -> str:
            request_id = f"uin_{uuid4().hex[:16]}"
            record = _PendingQuestion(
                request_id=request_id,
                thread_id=thread_id,
                turn_id=turn_id,
                question=str(question),
                options=tuple(str(option) for option in (options or ())),
                loop=asyncio.get_running_loop(),
            )
            with self._lock:
                self._pending[request_id] = record
            try:
                self._publish(record, REQUESTED_EVENT)
            except BaseException:
                with self._lock:
                    self._pending.pop(request_id, None)
                raise
            try:
                await asyncio.wait_for(
                    record.event.wait(), timeout=USER_INPUT_TIMEOUT_SECONDS
                )
            except asyncio.TimeoutError:
                return _NO_ANSWER
            finally:
                with self._lock:
                    self._pending.pop(request_id, None)
            answer = (record.answer or "").strip()
            return answer or _NO_ANSWER

        return _wait()

    # -- client response ------------------------------------------------------

    def respond(self, request_id: str, answer: str) -> bool:
        with self._lock:
            record = self._pending.get(request_id)
        if record is None:
            return False
        record.answer = str(answer)
        record.loop.call_soon_threadsafe(record.event.set)
        try:
            self._publish(record, RESOLVED_EVENT)
        except Exception:  # noqa: BLE001 - the answer already landed
            pass
        return True

    def pending_for(self, thread_id: str) -> tuple[dict[str, Any], ...]:
        with self._lock:
            records = tuple(self._pending.values())
        return tuple(
            {
                "requestId": record.request_id,
                "question": record.question,
                "options": list(record.options),
            }
            for record in records
            if record.thread_id == thread_id
        )

    # -- events ---------------------------------------------------------------

    def _publish(self, record: _PendingQuestion, event_type: str) -> None:
        payload = {
            "requestId": record.request_id,
            "question": record.question,
            "options": list(record.options),
            "createdAt": utc_now().isoformat(),
        }
        with self._database.transaction() as connection:
            event = EventRepository(connection).append(
                thread_id=record.thread_id,
                type=event_type,
                payload=payload,
                turn_id=record.turn_id,
            )
        self._broker.publish(event)


__all__ = ["UserInputService", "USER_INPUT_TIMEOUT_SECONDS"]
