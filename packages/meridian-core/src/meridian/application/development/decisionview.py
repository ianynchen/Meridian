"""The section "Decisions" of the work order page (MERIDIAN-223): what the checks said of each
decision, the findings that are left, and what the owner can do. It writes nothing."""

from collections.abc import Collection, Mapping, Sequence
from dataclasses import dataclass
from typing import cast
from uuid import UUID

from meridian.application.decisions.links import DecisionLinks
from meridian.application.decisions.model import PromotedRow, ScopeEntry
from meridian.application.decisions.promoted import PromotedDecisions
from meridian.application.development.actions import Button, check_act, decision_acts, waits
from meridian.application.development.decisioncheck import Result
from meridian.application.development.decisionfindings import UNSETTLED, unsettled
from meridian.application.development.decisionstep import NO_ANSWER, full_left
from meridian.application.development.ports import (
    DECISION,
    DevEventRow,
    DevRunRow,
    FindingRow,
    FindingState,
)


@dataclass(frozen=True)
class DecisionResultView:
    decision_id: UUID
    outcome: str
    applies: tuple[ScopeEntry, ...]
    result: Result


@dataclass(frozen=True)
class DecisionFindingView:
    """An unsettled finding. `waits`: see `actions.waits`."""

    id: UUID
    decision_id: UUID
    outcome: str
    applies: tuple[ScopeEntry, ...]
    path: str | None
    line: int | None
    scenario: str
    dispute: str | None
    answer: str | None
    waits: bool
    handed_over: object  # as in `FindingView`


@dataclass(frozen=True)
class DecisionsView:
    """`checked`: how many decisions; `results`: those that the change touches, `others`: how many
    it does not; `failed`: why the last check on the head gave no answer, so `check_again` is
    offered; `acts`: send back and defer."""

    checked: int
    results: tuple[DecisionResultView, ...]
    findings: tuple[DecisionFindingView, ...]
    others: int
    failed: str | None
    acts: Button
    check_again: Button


def failed_check(
    run: DevRunRow, events: Sequence[DevEventRow], findings: Sequence[FindingRow]
) -> str | None:
    """Why the last check on the head of `run` gave no answer, also only for a finding that is
    unsettled now; None when it gave one, or when nothing is left to check. `events`: oldest
    first."""
    if not full_left(run) and not any(map(unsettled, findings)):
        return None
    for e in reversed(events):
        if e.sha != run.head_sha:
            continue
        if e.kind == "decision_check":
            left = cast(dict[str, str], e.detail["unanswered"])
            why = (left[str(f.id)] for f in findings if unsettled(f) and str(f.id) in left)
            return next((f"{NO_ANSWER}: {w}" for w in why), None)
        if e.kind == "failed" and e.detail.get("decisions"):
            return str(e.detail["reason"])
    return None


def _checks(events: Sequence[DevEventRow]) -> list[dict[UUID, Result]]:
    """The results of the last full check, then those of each later check."""
    checks = [e for e in events if e.kind == "decision_check"]
    last = max((n for n, e in enumerate(checks) if e.detail["full"]), default=0)
    return [
        {
            UUID(str(r["decision_id"])): cast(Result, r["result"])
            for r in cast(list[dict[str, object]], e.detail["results"])
        }
        for e in checks[last:]
    ]


def _decision_of(f: FindingRow) -> UUID:
    return UUID(str(f.detail["decision_id"]))


def _result_now(given: Result, states: Collection[FindingState]) -> Result | None:
    """The result of a check after what happened to the findings of its decision; None: the
    decision went out of force or does not apply now, and code closed its findings."""
    if UNSETTLED & set(states):  # also when the round that fixed it was not pushed
        return "not_checked" if given == "not_checked" else "not_obeyed"
    if given != "not_obeyed":
        return given
    if "deferred" in states:
        return "deferred"
    return "obeyed" if "dispute_accepted" in states else None


def decisions_view(
    run: DevRunRow, events: Sequence[DevEventRow], findings: Sequence[FindingRow], fix_due: bool,
    now: Mapping[UUID, UUID], named: Mapping[UUID, PromotedRow],
) -> DecisionsView | None:  # fmt: skip
    """`now`: the decision in force of an id that was replaced (an id that is not there stands for
    itself), so the result of the new one takes the place of the old one; `fix_due`: as for
    `actions`; None when no check ran (a check of zero decisions did run)."""
    failed = failed_check(run, events, findings)
    checks = _checks(events)
    if not checks and failed is None:
        return None
    latest: dict[UUID, tuple[UUID, Result]] = {}
    for check in checks:
        latest |= {now.get(i, i): (i, result) for i, result in check.items()}
    states: dict[UUID, set[FindingState]] = {}
    for f in (f for f in findings if f.source == DECISION):
        i = _decision_of(f)
        states.setdefault(now.get(i, i), set()).add(f.state)

    def about(i: UUID) -> tuple[UUID, str, tuple[ScopeEntry, ...]]:
        row = named.get(i)  # no row only with no Binnacle
        return (i, str(i), ()) if row is None else (i, row.outcome, row.applies)

    results = [
        DecisionResultView(*about(i), result)
        for key, (i, given) in latest.items()
        if (result := _result_now(given, states.get(key, set()))) is not None
    ]
    touched = tuple(r for r in results if r.result != "not_touched")
    return DecisionsView(
        checked=len(results),
        results=touched,
        findings=tuple(
            DecisionFindingView(
                f.id, *about(_decision_of(f)), f.path, f.line, f.scenario, f.dispute, f.answer,
                waits(f, run), f.detail.get("handed_over"),
            )
            for f in findings if unsettled(f)
        ),
        others=len(results) - len(touched),
        failed=failed,
        acts=decision_acts(run, findings, fix_due=fix_due),
        check_again=check_act(run, fix_due=fix_due),
    )  # fmt: skip


class DecisionSection:
    """Reads what `decisions_view` needs of the decisions; with no Binnacle (None) their ids stand
    for their texts."""

    def __init__(self, links: DecisionLinks | None, promoted: PromotedDecisions | None) -> None:
        self._links, self._promoted = links, promoted

    async def of(
        self, run: DevRunRow, events: Sequence[DevEventRow], findings: Sequence[FindingRow],
        fix_due: bool,
    ) -> DecisionsView | None:  # fmt: skip
        checks = _checks(events)
        ids = {i for check in checks for i in check}
        ids |= {_decision_of(f) for f in findings if f.source == DECISION}
        now: dict[UUID, UUID] = {}
        # with one full check and no other id, no result can take the place of another one
        if self._links is not None and checks and ids - set(checks[0]):
            now = {i: await self._links.current_of(i) or i for i in ids}
        named = await self._promoted.named(ids) if self._promoted is not None and ids else {}
        return decisions_view(run, events, findings, fix_due, now, named)
