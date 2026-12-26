"""The versions of the review prompt: the owner's decision on a better text, and which text is in
use (MERIDIAN-260)."""

import asyncio
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from datetime import UTC, datetime
from uuid import UUID

from binnacle_core import Actor

from meridian.application.assistants.prompts import (
    review_file_version,
    review_files,
    review_prompt_version,
    use_version,
)
from meridian.application.improvement.ports import ImprovedText, PromptHistory, PromptVersionStore
from meridian.application.improvement.to_its_end import to_its_end

_GAINS = ("clearly-better", "smaller-gain")
#: How many refusals the next improvement gets.
_REFUSALS = 5


class NotPossible(Exception):
    """The versions do not permit it now. The message gives the owner the reason."""


@dataclass(frozen=True)
class PromptVersion:
    """`improvement_id` is None for the file of Meridian. `usable`: False when a file of the prompt
    has changed since the version was made."""

    version: int
    improvement_id: UUID | None
    in_use: bool
    usable: bool
    decided_by: str | None
    decided_at: datetime | None


@dataclass(frozen=True)
class Shown:
    """What the page "Prompts" shows, from one history. `offer`: the better text that waits for the
    owner. `versions`: the highest number first, with the file. `left`: the text that the owner
    chose last no longer fits the files."""

    offer: ImprovedText | None
    versions: list[PromptVersion]
    left: bool


class PromptVersions:
    """The database says which text is in use; the prompt module of this process follows it.
    Implements `OwnerDecisions`."""

    def __init__(
        self,
        store: PromptVersionStore,
        on_decided: Callable[[str, int], None] = lambda decision, version: None,
    ) -> None:
        """`on_decided` gets each saved decision (`approved`, `refused`, `chosen`) and the version
        in use after it."""
        self._store = store
        self._on_decided = on_decided
        #: From before a commit to its `use_version`: the process follows the order of the commits.
        self._using = asyncio.Lock()

    async def load(self) -> None:
        """Use the version that the database has. For the start of `serve`."""
        async with self._using:
            _use(_in_use(await self._store.history()))

    async def offer(self) -> ImprovedText | None:
        """The better text that waits for the owner."""
        return _offer(await self._store.history())

    async def shown(self) -> Shown:
        history = await self._store.history()
        used = _in_use(history)
        found = [PromptVersion(review_file_version(), None, used is None, True, None, None)]
        found += [
            PromptVersion(
                row.version, row.id, row is used, _fits(row), row.decided_by, row.decided_at
            )
            for row in history.improvements
            if row.version is not None
        ]
        found.sort(key=lambda version: version.version, reverse=True)
        return Shown(_offer(history), found, history.chosen is not used)

    async def approve(self, improvement_id: UUID, by: Actor) -> int:
        """Use its text from now on, and give the new version number. Raises `LookupError` for an
        unknown id and `NotPossible`."""
        return await to_its_end(self._approve(improvement_id, by))

    async def refuse(self, improvement_id: UUID, reason: str, by: Actor) -> None:
        """Raises `LookupError` for an unknown id and `NotPossible`."""
        reason = reason.strip()
        if not reason:
            raise NotPossible("A refusal needs a reason")
        async with self._store.change() as change:
            row = _offered(change.history, improvement_id)
            await change.decide(row.id, "refused", by.as_str(), datetime.now(UTC), reason=reason)
        self._on_decided("refused", review_prompt_version())

    async def use(self, improvement_id: UUID | None, by: Actor) -> None:
        """Use the version of an approved improvement, or the file (None). Raises `LookupError` for
        an unknown id and `NotPossible`."""
        await to_its_end(self._choose(improvement_id, by))

    async def refusals(self) -> list[str]:
        """The reasons of the newest refusals, the newest first."""
        history = await self._store.history()
        found = [
            (row.decided_at, row.decision_reason)
            for row in history.improvements
            if row.decided_at is not None and row.decision_reason is not None
        ]
        return [reason for _, reason in sorted(found, reverse=True)[:_REFUSALS]]

    async def left_text(self) -> dict[str, str] | None:
        """The text that the owner chose last, when it no longer fits the files."""
        chosen = (await self._store.history()).chosen
        return None if chosen is None or _fits(chosen) else chosen.best_texts

    async def _approve(self, improvement_id: UUID, by: Actor) -> int:
        async with self._using:
            async with self._store.change() as change:
                row = _offered(change.history, improvement_id)
                stored = [row.version for row in change.history.improvements if row.version]
                version = max([review_file_version(), *stored]) + 1
                now = datetime.now(UTC)
                await change.decide(row.id, "approved", by.as_str(), now, version=version)
                await change.choose(row.id, by.as_str(), now)
            use_version(row.best_texts, version)
            self._on_decided("approved", version)
        return version

    async def _choose(self, improvement_id: UUID | None, by: Actor) -> None:
        async with self._using:
            async with self._store.change() as change:
                history = change.history
                row = None if improvement_id is None else _find(history, improvement_id)
                if row is not None and row.version is None:
                    raise NotPossible("This text is not approved")
                if row is not None and not _fits(row):
                    raise NotPossible(
                        "The files of this prompt have changed since this version was made"
                    )
                if row is not _in_use(history):
                    if any(other.state == "running" for other in history.improvements):
                        raise NotPossible(
                            "An improvement runs, and it compares with the text in use"
                        )
                    if _offer(history) is not None:
                        raise NotPossible("A new text waits for your decision")
                changed = row is not history.chosen
                if changed:  # the file also drops a text that no longer fits
                    await change.choose(improvement_id, by.as_str(), datetime.now(UTC))
            _use(row)
            if changed:
                self._on_decided("chosen", review_prompt_version())


def _use(row: ImprovedText | None) -> None:
    if row is None or row.version is None:
        use_version(None)
    else:
        use_version(row.best_texts, row.version)


def _fits(row: ImprovedText) -> bool:
    """The files of the prompt are the same as when `row` started. An old row has only the parts."""
    return _part_of(row.base_texts, review_files())


def _part_of(some: Mapping[str, str], texts: Mapping[str, str]) -> bool:
    return some.items() <= texts.items()


def _in_use(history: PromptHistory) -> ImprovedText | None:
    """None: the file, also when the chosen text no longer fits."""
    chosen = history.chosen
    return chosen if chosen is not None and _fits(chosen) else None


def _find(history: PromptHistory, improvement_id: UUID) -> ImprovedText:
    for row in history.improvements:
        if row.id == improvement_id:
            return row
    raise LookupError(f"no improvement {improvement_id}")


def _why_no_offer(row: ImprovedText, history: PromptHistory) -> str | None:
    """The reason why the owner cannot decide on `row`; None: it can be the offer."""
    if row.decision is not None:
        return "This text has a decision already"
    if row.state != "ended" or row.outcome not in _GAINS or row.best_texts is None:
        return "This improvement has no better text"
    if not _fits(row):
        return "The files of this prompt have changed since this improvement started"
    used = _in_use(history)
    stored = None if used is None else used.best_texts
    if not _part_of(row.start_texts, review_files() | (stored or {})):
        return "This improvement started from a text that is not in use now"
    return None


def _offer(history: PromptHistory) -> ImprovedText | None:
    """The newest one that waits for a decision."""
    return next((r for r in history.improvements if _why_no_offer(r, history) is None), None)


def _offered(history: PromptHistory, improvement_id: UUID) -> ImprovedText:
    """The improvement, when it is the offer."""
    row = _find(history, improvement_id)
    reason = _why_no_offer(row, history)
    if reason is not None:
        raise NotPossible(reason)
    if row is not _offer(history):
        raise NotPossible("A newer text waits for your decision")
    return row
