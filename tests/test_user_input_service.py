"""The request_user_input bridge: ask blocks, respond resolves."""

from __future__ import annotations

import asyncio

from core.application.application import DeepCodeApplication

THREAD = "thr_userinput"
TURN = "turn_userinput"


def test_ask_waits_for_a_client_answer(tmp_path):
    application = DeepCodeApplication.open(tmp_path / "state.sqlite3")
    # This test owns no Session Turn row, so the event-log trigger is out of
    # scope; the wait/respond mechanics are what it checks.
    application.user_inputs._publish = lambda record, event_type: None
    try:

        async def scenario() -> str:
            task = asyncio.create_task(
                application.user_inputs.ask(
                    THREAD,
                    TURN,
                    "Which environment?",
                    ["staging", "production"],
                )
            )
            await asyncio.sleep(0.05)
            pending = application.user_inputs.pending_for(THREAD)
            assert pending and pending[0]["question"] == "Which environment?"
            assert pending[0]["options"] == ["staging", "production"]
            assert application.user_inputs.respond(pending[0]["requestId"], "staging")
            return await asyncio.wait_for(task, timeout=5)

        assert asyncio.run(scenario()) == "staging"
        assert application.user_inputs.pending_for(THREAD) == ()
    finally:
        application.close()


def test_responding_to_an_unknown_request_is_rejected(tmp_path):
    application = DeepCodeApplication.open(tmp_path / "state.sqlite3")
    try:
        assert application.user_inputs.respond("uin_missing", "answer") is False
    finally:
        application.close()
