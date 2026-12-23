"""The findings of the decision check (MERIDIAN-223): which ones a check must judge again, and
what its answer changes. It knows no agent."""

from collections.abc import Callable, Sequence
from dataclasses import asdict, replace
from typing import Literal
from uuid import UUID

from meridian.application.decisions.links import DecisionLinks, LinkedDecision
from meridian.application.development.decisioncheck import CheckAnswer, DecisionResult
from meridian.application.development.findings import add_reviewer_findings
from meridian.application.development.ports import (
    DECISION,
    DevelopmentStore,
    FindingRow,
    FindingState,
    NewEvent,
)

#: A check changes a finding in these states only: the others are settled.
UNSETTLED: frozenset[FindingState] = frozenset({"open", "disputed", "dispute_rejected"})


def _checked_against(d: LinkedDecision, decisions: Sequence[LinkedDecision]) -> dict[str, object]:
    """The part of a finding's `detail` that says which state of the decision it was checked
    against. `decisions` holds the linked ones: their text is read together with it."""
    return {
        "decision_id": str(d.decision.decision_id),
        "decision": d.text(decisions),
        "seen": d.seen(),
    }


def unsettled(f: FindingRow) -> bool:
    """A decision finding that a check can still change."""
    return f.source == DECISION and f.state in UNSETTLED


class DecisionFindings:
    def __init__(
        self, store: DevelopmentStore, links: DecisionLinks, clean: Callable[[str], str]
    ) -> None:
        self._store, self._links, self._clean = store, links, clean

    async def earlier(self, run_id: UUID, decisions: Sequence[LinkedDecision]) -> list[FindingRow]:
        """The findings that a check of `decisions` judges again: not `fixed` or `dropped`, and
        their decision is now one of `decisions`; `detail.decision_id` is that one. Not `deferred`:
        its open deferral stands for it, and when a person closed that, it is a new difference."""
        asked = {d.decision.decision_id for d in decisions}
        found = []
        for f in await self._store.findings(run_id):
            if f.source != DECISION or f.state in ("fixed", "dropped", "deferred"):
                continue
            now = await self._links.current_of(UUID(str(f.detail["decision_id"])))
            if now in asked:
                found.append(replace(f, detail={**f.detail, "decision_id": str(now)}))
        return found

    async def apply(
        self, run_id: UUID, answer: CheckAnswer, decisions: Sequence[LinkedDecision], *, head: str,
        round: int, stage: Literal["pre_pr", "pr"], actor: str, full: bool,
        closing: list[UUID] | None = None,
    ) -> dict[str, str]:  # fmt: skip
        """Close the findings that are gone, give the others the decision in force and the place of
        their difference now, add the new ones, and write the event. `full`: the check had all
        decisions of the work order. With `closing`, the ids to close go there and the
        caller closes them. Returns, as the event holds it (`unanswered`), why an unsettled finding
        has no answer, by its id."""
        checked = {str(d.decision.decision_id): _checked_against(d, decisions) for d in decisions}
        at = {d.same_as: d for d in answer.differences}
        notes = {
            str(r.decision_id): self._clean(r.note)
            for r in answer.results
            if r.result == "not_checked"
        }
        unanswered: dict[str, str] = {}
        for f in await self.earlier(run_id, decisions):
            if f.state not in UNSETTLED:
                continue
            verdict = answer.earlier.get(f.id, "not_checked")
            note = notes.get(str(f.detail["decision_id"]))
            if note is not None or verdict == "not_checked":
                unanswered[str(f.id)] = note or "no verdict on an earlier finding"
            if verdict == "gone" and closing is not None:
                closing.append(f.id)
            elif verdict == "gone":
                await self._store.set_finding(f.id, "fixed", closed_sha=head)
            elif verdict == "holds":
                now = checked[str(f.detail["decision_id"])]
                d = at.get(f.id)
                await self._store.set_finding_detail(
                    f.id,
                    self._clean(d.text) if d else f.scenario,
                    {**f.detail, **now},
                    place=(d.path, d.line, d.quote) if d else None,
                )
        new = [
            replace(d.finding(), detail=checked[str(d.decision_id)])
            for d in answer.differences
            if d.same_as is None
        ]
        await add_reviewer_findings(
            self._store, run_id, new, [], head=head, round=round, actor=actor, clean=self._clean,
            stage=stage,
        )  # fmt: skip
        results = [self._event_row(r) for r in answer.results]
        detail = {"full": full, "results": results, "unanswered": unanswered}
        await self._store.add_event(run_id, NewEvent(actor, "decision_check", head, detail))
        return unanswered

    def _event_row(self, r: DecisionResult) -> dict[str, object]:
        path = r.path and self._clean(r.path)
        return {**asdict(r), "decision_id": str(r.decision_id), "path": path, "note": self._clean(r.note)}  # fmt: skip
