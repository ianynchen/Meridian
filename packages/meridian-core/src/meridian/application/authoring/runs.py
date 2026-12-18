"""The run rows of the documents: start, end, usage, reads (MERIDIAN-213). Nothing here
knows `AuthoringService`."""

from collections.abc import Callable, Mapping
from uuid import UUID

from meridian.application.ports import DocumentStore, RunRow


class RunRecords:
    """The run rows of the documents: start, end, usage, reads."""

    def __init__(self, store: DocumentStore) -> None:
        self._store = store
        self._is_run: Callable[[str], bool] | None = None

    def use_actions(self, is_run: Callable[[str], bool]) -> None:
        """Set at wiring: `is_run(name)` is whether the action `name` can have a run row. It is
        asked at each start, so it sees the table as it is then."""
        self._is_run = is_run

    async def start_run(
        self,
        document_id: UUID,
        verb: str,
        base_revision_id: UUID | None,
        item_id: UUID | None = None,
        *,
        sources: Mapping[str, object] | None = None,
    ) -> RunRow:
        """Record a running run, which takes the document's run lock (journey §2); an answer
        run names its item `item_id`, a system-review run its `sources`. Raises
        `RunInProgress` and `DocumentNotFound`; after `use_actions`, first `ValueError` for a
        `verb` that is no action with a run."""
        if self._is_run is not None and not self._is_run(verb):
            raise ValueError(f"unknown action '{verb}'")
        return await self._store.start_run(
            document_id, verb, base_revision_id, item_id, sources=sources
        )

    async def succeed_run(
        self, run_id: UUID, document_id: UUID, attempts: int, usage: dict[str, object] | None
    ) -> None:
        """Mark a running run succeeded, which releases the lock (a run whose result lives
        outside this store). Raises `ValueError` (not running on the document)."""
        await self._store.succeed_run(run_id, document_id, attempts, usage)

    async def fail_run(
        self, run_id: UUID, reason: str, attempts: int, usage: dict[str, object] | None
    ) -> RunRow:
        """Mark a running run failed, which releases the lock. Raises `LookupError` (no such
        run) and `ValueError` (not running)."""
        return await self._store.fail_run(run_id, reason, attempts, usage)

    async def add_run_usage(self, run_id: UUID, usage: dict[str, object]) -> None:
        """Merge `usage` into run `run_id`'s usage, key by key. Raises `LookupError`."""
        await self._store.add_run_usage(run_id, usage)

    async def fail_running_runs(self, reason: str) -> int:
        """Mark every running run failed (at start); returns how many."""
        return await self._store.fail_running_runs(reason)

    async def get_run(self, run_id: UUID) -> RunRow:
        """Raises `LookupError` for an unknown run."""
        return await self._store.get_run(run_id)

    async def runs_for(self, document_id: UUID) -> list[RunRow]:
        """Every run of the document, newest first."""
        return await self._store.runs_for(document_id)

    async def running_runs(self) -> list[RunRow]:
        """The newest run of each document, when it is running."""
        return await self._store.running_runs()
