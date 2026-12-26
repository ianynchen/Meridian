"""Which known defects the findings of a review report (MERIDIAN-259): one judge session."""

import logging
from collections.abc import Mapping, Sequence
from dataclasses import asdict
from typing import Any
from uuid import uuid4

from meridian.application.assistants.engine import AgentEngine
from meridian.application.assistants.prompts import (
    match_defects_prompt,
    match_defects_system,
    session_prompts,
    ste_system,
)
from meridian.application.improvement.findings import PlacedFinding

logger = logging.getLogger(__name__)

VERB = "match-defects"


def _schema(defects: Mapping[str, str]) -> dict[str, object]:
    """The reason comes before the answer, as in the appraisal."""
    finding = {
        "type": "object",
        "additionalProperties": False,
        "properties": {
            "n": {"type": "integer"},
            "reason": {"type": "string"},
            "defects": {"type": "array", "items": {"type": "string", "enum": [*defects]}},
        },
        "required": ["n", "reason", "defects"],
    }
    return {
        "type": "object",
        "additionalProperties": False,
        "properties": {"findings": {"type": "array", "items": finding}},
        "required": ["findings"],
    }


class DefectMatcher:
    """Matches findings with known defects. It keeps no state between calls, and has no time
    limit of its own."""

    def __init__(self, engine: AgentEngine) -> None:
        self._engine = engine

    async def found(
        self, defects: Mapping[str, str], findings: Sequence[PlacedFinding]
    ) -> frozenset[str]:
        """The ids of the `defects` (`{id: text}`) that one or more of the `findings` report.
        Raises as `matches`."""
        return frozenset[str]().union(*await self.matches(defects, findings))

    async def matches(
        self, defects: Mapping[str, str], findings: Sequence[PlacedFinding]
    ) -> list[frozenset[str]]:
        """For each finding, the ids of the defects that it reports. One session, and none when
        there is nothing to match. Raises when the engine fails or the answer is not usable."""
        if not defects or not findings:
            return [frozenset() for _ in findings]
        with session_prompts():
            session = await self._engine.open_session(
                session_id=str(uuid4()),
                system_prompt=ste_system() + "\n\n" + match_defects_system(),
                output_schema=_schema(defects),
                verb=VERB,
            )
            try:
                shown = [asdict(finding) for finding in findings]
                turn = await session.turn(match_defects_prompt(defects, shown))
            finally:
                try:  # a close error does not lose the answer
                    await session.close()
                except Exception:
                    logger.exception("the %s session did not close", VERB)
        answer: Any = turn.structured_output
        if not turn.ok or answer is None:
            raise ValueError(turn.reason or "no structured output")
        entries = sorted(answer["findings"], key=lambda e: int(e["n"]))
        if [e["n"] for e in entries] != [*range(1, len(findings) + 1)]:
            raise ValueError("the match does not have one answer for each finding")
        reported = [frozenset[str](e["defects"]) for e in entries]
        if unknown := frozenset[str]().union(*reported) - defects.keys():
            raise ValueError(f"the match names unknown defects: {', '.join(sorted(unknown))}")
        return reported
