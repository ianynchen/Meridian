"""A dispute about a red system test (MERIDIAN-158): before the pull request it stops the run, and
the owner says if the test or the code is right. After the answer no agent disputes that scenario
again."""

from collections.abc import Sequence
from dataclasses import replace

from meridian.application.development.ports import (
    SCENARIO_TEST,
    DevelopmentStore,
    FindingRow,
    NewFinding,
)

_NAMES = {"tester": "test agent", "corrector": "correction agent"}


def _disputed(rows: Sequence[FindingRow]) -> list[FindingRow]:
    return [f for f in rows if f.source == SCENARIO_TEST and f.state == "disputed"]


def dispute_gap(rows: Sequence[FindingRow]) -> dict[str, str] | None:
    """The question for the owner, the scenario that it is about, and what the test gave."""
    if not (disputed := _disputed(rows)):
        return None
    said = []
    for f in disputed:
        own = "tester" if f.detail.get("taker") == "tester" else "corrector"
        text = f"{f.detail['scenario']} is red. The {_NAMES[own]} says: {f.dispute}"
        if handed := f.detail.get("handed_over"):
            other = "corrector" if own == "tester" else "tester"
            text += f" The {_NAMES[other]} says: {handed}"
        said.append(text)
    return {
        "question": f"Which one is right, the system test or the code? {' '.join(said)}",
        "scenario": str(disputed[0].detail["scenario"]),
        "output": "\n\n".join(f.scenario for f in disputed),
    }


async def close_disputes(store: DevelopmentStore, rows: Sequence[FindingRow], answer: str) -> None:
    """The owner answered: a test that is red again gives a new finding."""
    for f in _disputed(rows):
        await store.set_finding(f.id, "fixed", answer=answer)


def with_answers(found: Sequence[NewFinding], rows: Sequence[FindingRow]) -> list[NewFinding]:
    """`found`, with the owner's answer in each red test of a scenario that had a dispute.
    `refused`: no agent may dispute it."""
    answers = {
        f.detail["scenario"]: f.answer
        for f in rows
        if f.source == SCENARIO_TEST and f.state == "fixed" and f.dispute and f.answer
    }
    return [
        replace(
            f,
            scenario=f"{f.scenario}\nThe owner answered the dispute: {answers[s]}",
            detail={**f.detail, "refused": True},
        )
        if f.source == SCENARIO_TEST and (s := f.detail["scenario"]) in answers
        else f
        for f in found
    ]
