"""What the improvements need from the store (MERIDIAN-259)."""

from collections.abc import Mapping
from dataclasses import dataclass
from datetime import datetime
from typing import Literal, Protocol
from uuid import UUID

from meridian.application.improvement.report import ImprovementReport, Step

type EndState = Literal["ended", "failed", "stopped"]


class ImprovementRuns(Exception):
    """An improvement runs already."""


@dataclass(frozen=True)
class Improvement:
    """One improvement of `prompt` (migration 0056). `best_texts`: the text with the best average,
    None before it is known. `outcome`: that of the verdict, only when it `ended`. `error`: why it
    failed, or why it stopped when the owner did not stop it."""

    id: UUID
    prompt: str
    state: Literal["running", "ended", "failed", "stopped"]
    rounds: int
    started_by: str
    started_at: datetime
    ended_at: datetime | None
    start_texts: dict[str, str]
    best_texts: dict[str, str] | None
    report: ImprovementReport
    outcome: str | None
    error: str | None


@dataclass(frozen=True)
class RunningStep:
    """Where the running improvement is; `round` of `rounds` is for the step `learn`."""

    step: Step
    round: int
    rounds: int


class ImprovementStore(Protocol):
    """Each write is one transaction."""

    async def add(self, row: Improvement) -> None:
        """Raises `ImprovementRuns` when the store has a running one."""
        ...

    async def save_report(self, improvement_id: UUID, report: ImprovementReport) -> None:
        """Nothing for one that does not run."""
        ...

    async def end(
        self,
        improvement_id: UUID,
        state: EndState,
        at: datetime,
        *,
        report: ImprovementReport | None = None,
        outcome: str | None = None,
        error: str | None = None,
    ) -> bool:
        """End a running one; with no `report` the saved one stays. False: it does not run."""
        ...

    async def stop_running(self, at: datetime, error: str) -> int:
        """End each running one as `stopped`, and give their number."""
        ...

    async def running(self) -> RunningStep | None: ...

    async def new_reviews(self) -> tuple[int, list[tuple[Mapping[str, str], int]]]:
        """The reviews judged after the last improvement that `ended`: how many, and the answers
        on their items (`need` and `form`, the owner's correction first), each with its count."""
        ...

    async def all(self) -> list[Improvement]:
        """The newest first."""
        ...
