"""The stop rule of the review-fix loop (docs/components/plan.md §5.5): GSD's rule, a cap of
three rounds and a stop when the count of findings does not go down."""

from dataclasses import dataclass, field
from types import SimpleNamespace
from typing import Any
from uuid import uuid4

import pytest

from meridian.application.assistants.fix_loop import PENDING, ROUNDS, FixLoop, stop_reason


@pytest.mark.parametrize(
    ("round_", "counts", "reason"),
    [
        (1, [0], "done"),  # a clean review: no fix
        (1, [3], None),  # the first review found three: fix
        (2, [3, 1], None),  # fewer after fix 1: fix again
        (2, [3, 0], "done"),
        (2, [3, 3], "stalled"),  # the same count: the fixes do not converge
        (2, [3, 4], "stalled"),  # the fix made new findings
        (3, [3, 2, 1], None),
        (4, [4, 3, 2, 1], "cap"),  # three fix rounds are done
        (4, [4, 3, 2, 0], "done"),  # done wins over the cap
    ],
)
def test_the_loop_stops_when_done_stalled_or_at_the_cap(
    round_: int, counts: list[int], reason: str | None
) -> None:
    assert ROUNDS == 3
    assert stop_reason(round_, counts) == reason


# The loop with its two runs and its service as fakes: each stop path, with no database.


DOC = uuid4()


def ended(verb: str, state: str = "succeeded") -> Any:
    return SimpleNamespace(id=uuid4(), document_id=DOC, verb=verb, state=state)


@dataclass
class Fake:
    """The service, the fix run and the review run of a loop. `open_after` is the count of
    open blocking findings after each review; a fix run makes a suggestion unless `empty`."""

    open_after: list[int]
    empty: bool = False
    fix_state: str = "succeeded"
    fix_starts: bool = True
    review_starts: bool = True
    apply_error: Exception | None = None
    runs: list[Any] = field(default_factory=list)
    usage: dict[Any, dict[str, object]] = field(default_factory=dict)
    applied: int = 0
    waiting: list[Any] = field(default_factory=list)

    async def threads(self, _: object) -> list[Any]:
        count = self.open_after.pop(0)
        return [SimpleNamespace(state="open", severity="blocking", kind="finding")] * count + [
            SimpleNamespace(state="open", severity="advisory", kind="finding"),
            # a question waits for the owner: no fix run can answer it
            SimpleNamespace(state="open", severity="blocking", kind="question"),
            SimpleNamespace(state="answered", severity="blocking", kind="finding"),
        ]

    async def suggestions(self, _: object) -> list[Any]:
        return [SimpleNamespace(row=row) for row in self.waiting]

    async def apply_fix(self, _: object) -> None:
        if self.apply_error is not None:
            raise self.apply_error
        self.applied += 1

    async def add_run_usage(self, run_id: object, usage: dict[str, object]) -> None:
        self.usage.setdefault(run_id, {}).update(usage)

    async def fix(self, _: object, findings: Any) -> Any:
        if not self.fix_starts:
            return None
        run = ended("fix", self.fix_state)
        self.runs.append(run)
        other = SimpleNamespace(id=uuid4(), state="waiting", run_id=uuid4())  # the owner's
        mine = SimpleNamespace(id=uuid4(), state="waiting", run_id=run.id)
        self.waiting = [other] if self.empty else [other, mine]
        return run

    async def review(self, _: object) -> Any:
        if not self.review_starts:
            return None
        self.runs.append(run := ended("review"))
        return run

    async def loop(self) -> tuple[list[str], str | None]:
        """The verbs of the runs after the first review, and the result line of the run
        that the loop returns."""
        first = ended("review")
        last = await FixLoop(self, fix=self.fix, review=self.review).run(first)  # type: ignore[arg-type]
        assert all(u[PENDING] == {"state": "done"} for u in self.usage.values())
        result = self.usage.get(last.id, {}).get("result")
        return [r.verb for r in self.runs], None if result is None else str(result)


async def test_a_clean_review_runs_nothing_and_keeps_its_own_line() -> None:
    fake = Fake([0])
    assert await fake.loop() == ([], None)


async def test_the_cap_is_three_fix_rounds_and_one_review_after_each() -> None:
    fake = Fake([4, 3, 2, 1])
    ran, line = await fake.loop()
    assert ran == ["fix", "review"] * 3 and fake.applied == 3
    assert line == (
        "The fix loop stopped at its limit of 3 fix rounds: 1 blocking finding is open."
        " Answer them, or change the document."
    )


async def test_done_in_the_third_round() -> None:
    ran, line = await Fake([4, 3, 2, 0]).loop()
    assert len(ran) == 6 and str(line).startswith("The fix loop is done after 3 fix rounds")


async def test_a_failed_fix_run_ends_the_loop_with_its_own_reason() -> None:
    fake = Fake([2], fix_state="failed")
    ran, line = await fake.loop()
    assert (ran, line, fake.applied) == (["fix"], None, 0)


async def test_a_fix_run_that_cannot_start_says_so_on_the_review() -> None:
    ran, line = await Fake([2], fix_starts=False).loop()
    assert ran == [] and "another run has the document, and 2 blocking findings are open" in str(
        line
    )


async def test_a_review_that_cannot_start_after_the_fix_gives_no_stale_count() -> None:
    fake = Fake([2], review_starts=False)
    ran, line = await fake.loop()
    assert (ran, fake.applied) == (["fix"], 1)
    assert "the fix is applied" in str(line) and "blocking finding" not in str(line)


async def test_only_the_suggestion_of_the_fix_run_is_applied() -> None:
    fake = Fake([1, 0])
    await fake.loop()
    assert fake.applied == 1  # the owner's waiting suggestion stays


async def test_an_error_in_the_apply_stops_the_loop_and_gives_the_cause() -> None:
    fake = Fake([1], apply_error=ValueError("a block changed"))
    ran, line = await fake.loop()
    assert ran == ["fix"]
    assert "on an error" in str(line) and "(ValueError: a block changed)" in str(line)
