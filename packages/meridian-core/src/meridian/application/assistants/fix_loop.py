"""The review-fix loop (docs/components/plan.md §5.5): after a review, an agent fixes the
blocking findings, Meridian applies the fix, and a review reads the document again, until no
blocking finding is open, the count of findings stops going down, or the round cap is reached.
Then the owner reviews.

The loop is the practice of GSD's plan check ("Revision Loop (Max 3 Iterations)": the
checker's issues go back to the planner, a new check follows, a person decides at the cap or
when the issue count does not go down) and of superpowers' fix loop
(docs/research/plan-formats.md §8).

Built from parts, so a later workflow can use them again or in another order (MERIDIAN-114):

- the loop knows no verb and no document type. It gets its two runs as functions (`fix`,
  `review`), and the RunCoordinator decides for which documents it runs;
- each step is one method with one job (`blocking`, `stop_reason`, `apply`, `mark`), and
  `run` holds only the order of the steps and the stop rules.
"""

import logging
from collections.abc import Awaitable, Callable, Sequence
from uuid import UUID

from meridian.application.authoring import AuthoringService
from meridian.application.ports import RunRow, ThreadRow

logger = logging.getLogger(__name__)

#: The key of a run's usage that says the loop starts another run after this one: the page
#: keeps polling while its state is `running`.
PENDING = "fix_loop"
#: GSD's cap: "Revision Loop (Max 3 Iterations)".
ROUNDS = 3


def stop_reason(round_: int, counts: Sequence[int], rounds: int = ROUNDS) -> str | None:
    """Why the loop stops before fix round `round_` (1 is the first), or None. `counts` is the
    count of open blocking findings after each review so far; the last one is the current
    count.

    - no blocking finding: done;
    - the count did not go down since the review before (GSD: `issue_count >=
      prev_issue_count`): the fixes do not converge;
    - `rounds` fix rounds are done."""
    now = counts[-1]
    if now == 0:
        return "done"
    if len(counts) > 1 and now >= counts[-2]:
        return "stalled"
    if round_ > rounds:
        return "cap"
    return None


class FixLoop:
    """One review-fix loop for each call of `run`; an object that the RunCoordinator holds. It keeps
    no state between calls: the round and the counts live in `run`, so a restart of the
    server ends a loop, and the owner's next Review starts a new one."""

    def __init__(
        self,
        service: AuthoringService,
        *,
        fix: Callable[[UUID, Sequence[ThreadRow]], Awaitable[RunRow | None]],
        review: Callable[[UUID], Awaitable[RunRow | None]],
        rounds: int = ROUNDS,
    ) -> None:
        """`fix` runs the fix of the given findings on a document to its end, and `review`
        runs a review of the document's latest revision to its end; each returns its ended
        run, or None when it could not start (another run has the document)."""
        self._service = service
        self._fix = fix
        self._review = review
        self._rounds = rounds

    async def blocking(self, document_id: UUID) -> list[ThreadRow]:
        """The open blocking items on the document itself, oldest first. An item that the
        document raised on an ancestor is on that ancestor, so it is not here. A question waits
        for the owner, so it is not here: no fix run can answer it (plan-clarifications §5)."""
        return [
            t
            for t in await self._service.threads(document_id)
            if t.state == "open" and t.severity == "blocking" and t.kind != "question"
        ]

    async def apply(self, fixed: RunRow) -> bool:
        """Apply the waiting suggestion of fix run `fixed` as the engine. False when the run
        made none. Raises what `AuthoringService.apply_fix` raises."""
        waiting = [
            s.row
            for s in await self._service.suggestions(fixed.document_id)
            if s.row.state == "waiting" and s.row.run_id == fixed.id
        ]
        for suggestion in waiting:
            await self._service.apply_fix(suggestion.id)
        return bool(waiting)

    async def mark(self, run: RunRow, result: str | None = None) -> None:
        """Say on ended run `run` that the loop does not wait on it any more, with `result`,
        the line that the page shows (None keeps the run's own line). A run of the loop
        ends with the `PENDING` state `running` (its caller sets it in the transaction
        that ends the run), so the page polls until this mark."""
        usage: dict[str, object] = {PENDING: {"state": "done"}}
        if result is not None:
            usage["result"] = result
        await self._service.add_run_usage(run.id, usage)

    async def run(self, reviewed: RunRow) -> RunRow:
        """The loop after ended review run `reviewed`. Returns the last run of the loop.
        A failed run ends the loop with no line: the page shows the run's own reason."""
        document_id, last = reviewed.document_id, reviewed
        counts: list[int] = []
        fixes = 0
        try:
            while last.state == "succeeded":
                findings = await self.blocking(document_id)
                counts.append(len(findings))
                reason = stop_reason(fixes + 1, counts, self._rounds)
                if reason is not None:
                    # with no fix round, the review's own result line stays
                    await self.mark(last, _line(reason, fixes, counts[-1]) if fixes else None)
                    return last
                fixed = await self._fix(document_id, findings)
                if fixed is None:
                    await self.mark(last, _line("no-start", fixes, counts[-1]))
                    return last
                await self.mark(last, _line("round", fixes, counts[-1]))
                last = fixed
                if fixed.state != "succeeded":
                    return fixed
                if not await self.apply(fixed):
                    await self.mark(fixed, _line("no-change", fixes, counts[-1]))
                    return fixed
                fixes += 1
                again = await self._review(document_id)
                if again is None:
                    await self.mark(fixed, _line("no-review", fixes, 0))
                    return fixed
                await self.mark(fixed, f"Fix round {fixes}: applied.")
                last = again
        except Exception as exc:
            logger.exception("the fix loop of document %s stopped", document_id)
            why = f"{type(exc).__name__}: {exc}"[:300]
            await self.mark(last, _line("error", fixes, counts[-1] if counts else 0) + f" ({why})")
        return last


def _line(reason: str, fixes: int, open_: int) -> str:
    """The result line of the run on which the loop stops or goes on. It names no document
    type: the loop is the same for each."""
    rounds = f"{fixes} fix round{'s' if fixes != 1 else ''}"
    left = f"{open_} blocking finding{'s are' if open_ != 1 else ' is'} open"
    return {
        "done": f"The fix loop is done after {rounds}: no blocking finding is open."
        " Answer each question that is open. Read the document, then ratify it.",
        "stalled": f"The fix loop stopped after {rounds}: the count of blocking findings did"
        f" not go down, and {left}. Answer them, or change the document.",
        "cap": f"The fix loop stopped at its limit of {rounds}: {left}. Answer them, or"
        " change the document.",
        "no-change": f"The fix run changed nothing, and {left}. It found no change to make,"
        " or it raised what is missing as a finding on an ancestor document: look there, then"
        " answer the findings or reject them with a reason.",
        "no-start": f"The fix loop stopped after {rounds}: another run has the document,"
        f" and {left}. Select Review to start it again.",
        "no-review": f"The fix loop stopped after {rounds}: the fix is applied, but another"
        " run has the document, so no review read it. Select Review.",
        "error": f"The fix loop stopped after {rounds} on an error, and {left}. When a"
        " suggestion of the fix run waits, accept it by hand. Then select Review.",
        "round": f"Review done: {left}. A fix run started.",
    }[reason]
