"""A test run deletes the Claude transcript of its session when the session closes."""

import asyncio
from uuid import uuid4

from conftest import TIME_CAP_SECONDS

from meridian.application.assistants.tradewind_engine import TradewindEngine, _transcripts


async def test_a_test_run_leaves_no_transcript(engine: TradewindEngine) -> None:
    async with asyncio.timeout(TIME_CAP_SECONDS):
        session_id = str(uuid4())
        schema = {"type": "object", "properties": {"a": {"type": "string"}}, "required": ["a"]}
        session = await engine.open_session(
            session_id=session_id, system_prompt="You answer in the schema.", output_schema=schema
        )
        transcripts = _transcripts(engine._settings.scratch_dir / session_id)
        try:
            turn = await session.turn("Return the word hi in `a`.")
            assert turn.ok, turn.reason
            assert transcripts.is_dir()  # the CLI layout still matches
        finally:
            await session.close()
        assert not transcripts.exists()
