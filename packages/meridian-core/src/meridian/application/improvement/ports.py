"""What the improvements need from the store (MERIDIAN-259)."""

from collections.abc import Mapping
from contextlib import AbstractAsyncContextManager
from dataclasses import dataclass
from datetime import datetime
from typing import Literal, Protocol
from uuid import UUID

from meridian.application.improvement.report import ImprovementReport, Step

type EndState = Literal["ended", "failed", "stopped"]
type State = Literal["running"] | EndState
type Decision = Literal["approved", "refused"]

#: The prompt that the improvements are for.
PROMPT = "review"


class ImprovementRuns(Exception):
    """An improvement runs already."""


@dataclass(frozen=True, kw_only=True)
class ImprovedText:
    """What the owner decides on: the result of an improvement, without its report. `base_texts`:
    the files of the prompt at its start. `best_texts`: the text with the best average, None before
    it is known. `outcome`: that of the verdict, only when it `ended`. `decision`: that of the owner
    on the best text; `decision_reason`: why it is refused; `version`: its number, only when it is
    approved."""

    id: UUID
    state: State
    start_texts: dict[str, str]
    base_texts: dict[str, str]
    best_texts: dict[str, str] | None
    outcome: str | None
    decision: Decision | None = None
    decided_by: str | None = None
    decided_at: datetime | None = None
    decision_reason: str | None = None
    version: int | None = None


@dataclass(frozen=True, kw_only=True)
class Improvement(ImprovedText):
    """One improvement of `prompt` (migrations 0056 and 0057). `error`: why it failed, or why it
    stopped when the owner did not stop it."""

    prompt: str
    rounds: int
    started_by: str
    started_at: datetime
    ended_at: datetime | None
    report: ImprovementReport
    error: str | None


@dataclass(frozen=True)
class RunningStep:
    """Where the running improvement is; `round` of `rounds` is for the step `learn`."""

    step: Step
    round: int
    rounds: int


class OwnerDecisions(Protocol):
    """What an improvement needs of the owner's decisions on the texts."""

    async def offer(self) -> ImprovedText | None:
        """The better text that waits for the owner."""
        ...

    async def refusals(self) -> list[str]:
        """The reasons of the newest refusals, the newest first."""
        ...

    async def left_text(self) -> dict[str, str] | None:
        """The text that the owner chose last, when it no longer fits the files of Meridian."""
        ...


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

    async def newest_state(self) -> State | None:
        """The state of the improvement that started last; None: there is none."""
        ...

    async def new_reviews(self) -> tuple[int, list[tuple[Mapping[str, str], int]]]:
        """The reviews judged after the last improvement that `ended`, without those that started
        before the last approval: how many, and the answers on their items (`need` and `form`, the
        owner's correction first), each with its count."""
        ...

    async def all(self) -> list[Improvement]:
        """The newest first."""
        ...


@dataclass(frozen=True)
class PromptHistory:
    """The improvements, the newest first, and the one of them whose text the owner chose last;
    None: the file."""

    improvements: list[ImprovedText]
    chosen: ImprovedText | None


class PromptChange(Protocol):
    """One transaction. `history` cannot change before its end."""

    @property
    def history(self) -> PromptHistory: ...

    async def decide(
        self,
        improvement_id: UUID,
        decision: Decision,
        by: str,
        at: datetime,
        *,
        reason: str | None = None,
        version: int | None = None,
    ) -> None: ...

    async def choose(self, improvement_id: UUID | None, by: str, at: datetime) -> None:
        """Its text is in use from now on; None: the file."""
        ...


class PromptVersionStore(Protocol):
    async def history(self) -> PromptHistory: ...

    def change(self) -> AbstractAsyncContextManager[PromptChange]:
        """The changes at the same time wait for each other. An error in the block undoes it."""
        ...


@dataclass(frozen=True)
class JudgedDocument:
    """A document of the owner with its first judged full review, `run_id`. `root_id`: the top
    document of its family."""

    document_id: UUID
    root_id: UUID
    doc_type: str
    run_id: UUID
    judged_at: datetime


class JudgedDocuments(Protocol):
    async def first_judged(self) -> list[JudgedDocument]:
        """Each document with a judged full review, the first judged one first."""
        ...
