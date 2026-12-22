"""The pin proposal turn (MERIDIAN-234): one session, no tools, one repair turn."""

import asyncio
from dataclasses import dataclass, field
from typing import Any
from uuid import uuid4

import pytest

from meridian.application.assistants import pin_propose
from meridian.application.assistants.engine import EngineTool, EngineTurn, WebScope
from meridian.application.assistants.pin_propose import PinProposer
from meridian.application.assistants.prompts import ste_system
from meridian.application.decisions.model import ScopeEntry, UnpinnedRow

MODULE = ScopeEntry(uuid4(), "module", "api")
ROW = UnpinnedRow(
    uuid4(), "Use REST.", "We need an API style.", "architecture", "", ("component:x",), None
)
DOMAINS = [("architecture", "Design decisions"), ("security", "Safety rules")]


def good(**over: object) -> dict[str, object]:
    one = {
        "id": str(ROW.decision_id),
        "systems": [],
        "modules": ["api"],
        "domain": "architecture",
        "new_domain": None,
        "reason": "It is about the API.",
    } | over
    return {"answers": [one]}


def ok(out: dict[str, object]) -> EngineTurn:
    return EngineTurn(ok=True, structured_output=out, reason=None, usage={"tokens": 1})


@dataclass
class Session:
    script: list[Any]
    prompts: list[str] = field(default_factory=list)
    closed: bool = False

    async def turn(self, prompt: str) -> EngineTurn:
        self.prompts.append(prompt)
        step = self.script.pop(0)
        if step == "hang":
            await asyncio.sleep(10)
        return step  # type: ignore[no-any-return]

    async def close(self) -> None:
        self.closed = True


@dataclass
class Engine:
    script: list[Any]
    opened: list[dict[str, Any]] = field(default_factory=list)
    session: Session | None = None

    async def open_session(
        self,
        *,
        session_id: str,
        system_prompt: str,
        output_schema: dict[str, object],
        tools: tuple[EngineTool, ...] = (),
        verb: str | None = None,
        web: WebScope | None = None,
    ) -> Session:
        self.opened.append(
            {
                "system": system_prompt,
                "schema": output_schema,
                "tools": tools,
                "verb": verb,
                "web": web,
            }
        )
        self.session = Session(self.script)
        return self.session


async def test_the_session_has_no_tools_and_the_prompt_holds_the_batch() -> None:
    engine = Engine([ok(good())])
    got = await PinProposer(engine)([ROW], [MODULE], DOMAINS)  # type: ignore[arg-type]
    (opened,) = engine.opened
    assert opened["verb"] == "pin-propose" and opened["tools"] == () and opened["web"] is None
    assert opened["system"].startswith(ste_system())
    assert engine.session is not None and engine.session.closed
    (prompt,) = engine.session.prompts
    for text in (
        str(ROW.decision_id),
        "Use REST.",
        "We need an API style.",
        "component:x",
        "api",
        "security",
        "Safety rules",
    ):
        assert text in prompt
    proposal, new = got[ROW.decision_id]
    assert proposal.modules == (MODULE.id,) and proposal.domain == "architecture" and new is None


async def test_a_bad_answer_gets_one_repair_turn_that_names_the_problem() -> None:
    engine = Engine([ok(good(modules=["ghost"])), ok(good())])
    got = await PinProposer(engine)([ROW], [MODULE], DOMAINS)  # type: ignore[arg-type]
    assert ROW.decision_id in got
    assert engine.session is not None and len(engine.session.prompts) == 2
    assert "`ghost`" in engine.session.prompts[1]


async def test_a_second_bad_answer_raises_with_the_problems() -> None:
    engine = Engine([ok(good(modules=["ghost"])), ok(good(domain="nope"))])
    with pytest.raises(ValueError, match="`nope`"):
        await PinProposer(engine)([ROW], [MODULE], DOMAINS)  # type: ignore[arg-type]
    assert engine.session is not None and engine.session.closed


async def test_a_turn_with_no_output_raises_after_one_repair() -> None:
    bad = EngineTurn(ok=False, structured_output=None, reason="refused", usage={})
    engine = Engine([bad, bad])
    with pytest.raises(ValueError, match="refused"):
        await PinProposer(engine)([ROW], [MODULE], DOMAINS)  # type: ignore[arg-type]
    assert engine.session is not None and len(engine.session.prompts) == 2


async def test_a_lost_session_raises_at_once() -> None:
    lost = EngineTurn(ok=False, structured_output=None, reason="gone", usage={}, session_lost=True)
    engine = Engine([lost, ok(good())])
    with pytest.raises(ValueError, match="gone"):
        await PinProposer(engine)([ROW], [MODULE], DOMAINS)  # type: ignore[arg-type]
    assert engine.session is not None and len(engine.session.prompts) == 1


async def test_the_time_cap_raises_and_closes(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(pin_propose, "TIME_CAP_SECONDS", 0.05)
    engine = Engine(["hang"])
    with pytest.raises(TimeoutError):
        await PinProposer(engine)([ROW], [MODULE], DOMAINS)  # type: ignore[arg-type]
    assert engine.session is not None and engine.session.closed
