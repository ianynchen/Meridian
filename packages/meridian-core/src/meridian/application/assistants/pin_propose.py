"""The pin proposal (MERIDIAN-234): one session with no tools reads a batch of decisions that
name no system and no module, and proposes what each applies to and its domain."""

import asyncio
from collections.abc import Mapping, Sequence
from uuid import UUID, uuid4

from meridian.application.assistants.engine import AgentEngine, AgentSession
from meridian.application.assistants.prompts import (
    open_session_prompts,
    pin_propose_prompt,
    pin_propose_system,
    ste_system,
)
from meridian.application.assistants.sessions import _TEXT
from meridian.application.decisions.model import ScopeEntry, UnpinnedRow
from meridian.application.decisions.pin_checks import PinAnswer, check
from meridian.application.ports import NewDomain, ScopeProposal

VERB = "pin-propose"
TIME_CAP_SECONDS = 300.0

_NAMES: dict[str, object] = {"type": "array", "items": _TEXT}
_NEW_DOMAIN: dict[str, object] = {
    "type": "object",
    "additionalProperties": False,
    "required": ["name", "definition", "reason"],
    "properties": {"name": _TEXT, "definition": _TEXT, "reason": _TEXT},
}
SCHEMA: dict[str, object] = {
    "type": "object",
    "additionalProperties": False,
    "required": ["answers"],
    "properties": {
        "answers": {
            "type": "array",
            "items": {
                "type": "object",
                "additionalProperties": False,
                "required": ["id", "systems", "modules", "domain", "new_domain", "reason"],
                "properties": {
                    "id": _TEXT,
                    "systems": _NAMES,
                    "modules": _NAMES,
                    "domain": {"type": "string"},  # empty: new_domain gives it
                    "new_domain": {"anyOf": [_NEW_DOMAIN, {"type": "null"}]},
                    "reason": {"type": "string"},
                },
            },
        }
    },
}


def _answers(out: dict[str, object]) -> list[PinAnswer] | str:
    """The answers of one turn, or the sentence about a shape that the schema does not allow."""
    try:
        return [
            PinAnswer(
                id=str(raw["id"]),
                systems=tuple(str(x) for x in raw["systems"]),
                modules=tuple(str(x) for x in raw["modules"]),
                domain=str(raw["domain"]),
                new_domain=None if raw["new_domain"] is None else NewDomain(**raw["new_domain"]),
                reason=str(raw["reason"]),
            )
            for raw in out["answers"]  # type: ignore[attr-defined]
        ]
    except (KeyError, TypeError):
        return "the answer is malformed: give `answers` as the schema says, with no extra key"


def _told(problems: Sequence[str]) -> str:
    """The problems as one plain sentence: the first three, then how many more."""
    more = len(problems) - 3
    return "; ".join(problems[:3]) + (f" and {more} more" if more > 0 else "")


class PinProposer:
    """The `Proposer` of the pin pass. It keeps no state between calls."""

    def __init__(self, engine: AgentEngine) -> None:
        self._engine = engine

    async def __call__(
        self,
        batch: Sequence[UnpinnedRow],
        entries: Sequence[ScopeEntry],
        domains: Sequence[tuple[str, str]],
        systems_of: Mapping[UUID, tuple[str, ...]],
    ) -> dict[UUID, tuple[ScopeProposal, NewDomain | None]]:
        """The proposal of each decision of `batch`. A bad answer gets one repair turn that
        names its problems. Raises when the second turn fails too, or at the time cap."""
        open_session_prompts()
        first = pin_propose_prompt(
            [
                {
                    "id": str(r.decision_id),
                    "decision": r.outcome,
                    "context": r.scenario,
                    "domain": r.domain,
                    "hints": list(r.hints),
                }
                for r in batch
            ],
            [(e.name, e.kind, systems_of.get(e.id, ())) for e in entries],
            domains,
        )
        wanted = {r.decision_id for r in batch}
        names = [name for name, _ in domains]
        session: AgentSession | None = None
        try:
            async with asyncio.timeout(TIME_CAP_SECONDS):
                session = await self._engine.open_session(
                    session_id=str(uuid4()),
                    system_prompt=ste_system() + "\n\n" + pin_propose_system(),
                    output_schema=SCHEMA,
                    verb=VERB,
                )
                prompt = first
                for _ in range(2):  # the first turn and one repair
                    turn = await session.turn(prompt)
                    out = turn.structured_output
                    if not turn.ok or out is None:
                        problem = turn.reason or "no structured output"
                        if turn.session_lost:  # a second turn cannot work in a lost session
                            raise ValueError(problem)
                        asked = f"Your last turn was refused: {problem}."
                    else:
                        parsed = _answers(out)
                        got = (
                            [parsed]
                            if isinstance(parsed, str)
                            else check(parsed, wanted, entries, names)
                        )
                        if not isinstance(got, list):
                            return got
                        problem = _told(got)
                        asked = "Your answer has these problems:\n- " + "\n- ".join(got)
                    prompt = f"{asked}\n\nAnswer again, for every decision.\n\n{first}"
                raise ValueError(problem)
        except TimeoutError as e:
            raise ValueError(f"The agent took longer than {TIME_CAP_SECONDS:.0f} s.") from e
        finally:
            if session is not None:
                await session.close()
