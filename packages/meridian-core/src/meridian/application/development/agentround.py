"""A fix round of one agent of an integration run (MERIDIAN-158): its session, its prompt, what it
may change, and what the run keeps from it. The round itself is `CodingRun.fix`."""

from collections.abc import Collection, Mapping, Sequence
from dataclasses import dataclass, replace
from typing import Any

from meridian.application.assistants.prompts import (
    code_system,
    integration_correct_prompt,
    integration_test_fix_prompt,
    integration_test_system,
)
from meridian.application.development.integration import (
    Taker,
    is_integration,
    next_taker,
    product_changed,
    protected_of,
    protected_problems,
    taker,
    tester_problems,
)
from meridian.application.development.ports import DevRunRow, FindingRow, IntegrationRecord
from meridian.application.development.report import break_paths
from meridian.application.development.workspace import RunFolder, Workspaces


class ProtectedChanged(Exception):
    """The correction agent changed a protected file to the end of its round. The text is for the
    owner."""


async def next_turn(
    ws: Workspaces,
    run: DevRunRow,
    findings: Sequence[FindingRow],
    *,
    base: str | None = None,
    first: Sequence[FindingRow] = (),
) -> tuple[Taker | None, list[FindingRow]]:
    """The agent of the next round and its findings. A component run has one agent: None. `base`:
    the start of the run's own change (default: the run's base commit). `first`: those of `findings`
    that say which agent has the round; it gets its other findings too."""
    if not is_integration(run):
        return None, list(findings)
    base = base or run.base_sha
    assert base is not None  # each run with a clone has it
    changed = await ws.changed_files(run, base, await ws.head(run), deleted=True)
    protected = run.integration.protected if run.integration else ()
    code_changed = product_changed(changed)
    agent, todo = next_taker(first or findings, protected, code_changed)
    if first:
        todo = [f for f in findings if f in todo or taker(f, protected, code_changed) == agent]
    return agent, todo


async def with_tests(
    ws: Workspaces, run: DevRunRow, record: IntegrationRecord, since: str, head: str,
    brought: Collection[str] = (),
) -> IntegrationRecord:  # fmt: skip
    """`record` at `head`, with the files that the test agent committed after `since`, without those
    that a merge `brought` from the base branch."""
    changed = await ws.changed_files(run, since, head)
    files = protected_of([p for p in changed if p not in brought])
    protected = tuple(dict.fromkeys((*record.protected, *files)))
    return replace(record, protected=protected, head=head)


def session_fields(run: DevRunRow, taker: Taker | None, session_id: str) -> dict[str, Any]:
    """The fields of the run that hold the new session of `taker`."""
    if taker != "corrector":
        return {"session_id": session_id}
    assert run.integration is not None  # the test agent works before each correction
    return {"integration": replace(run.integration, corrector_session=session_id)}


@dataclass(frozen=True)
class AgentRound:
    """`start`: the head at the start of the round; `before`: the blob ids of the protected files
    there, or in the merge that Meridian began; `brought`: the files that this merge brings from the
    base branch, which are not the work of the agent."""

    ws: Workspaces
    taker: Taker
    start: str
    before: Mapping[str, str]
    brought: Collection[str] = ()

    @classmethod
    async def of(cls, ws: Workspaces, run: DevRunRow, taker: Taker, start: str) -> "AgentRound":
        assert run.integration is not None  # the first accepted report made it
        ref = None if await ws.merging(run) else start
        before = await ws.blobs(run, ref, run.integration.protected)
        return cls(ws, taker, start, before, await ws.brought(run))

    def session(self, run: DevRunRow) -> str | None:
        """The one that rounds 1 and 2 resume; None when the agent has none yet."""
        if self.taker == "tester":
            return run.session_id
        return run.integration.corrector_session if run.integration else None

    def system(self) -> str:
        return integration_test_system() if self.taker == "tester" else code_system()

    def prompt(
        self, run: DevRunRow, folder: RunFolder, round: int, cap: int, findings: str,
        exceptions: str, services: str,
    ) -> str:  # fmt: skip
        """For the agent's own session and for a new one."""
        paths = str(folder.brief), str(folder.report)
        given = (round, cap, *paths, run.base_ref, findings, exceptions, services)
        if self.taker == "tester":
            return integration_test_fix_prompt(*given)
        assert run.integration is not None
        return integration_correct_prompt(*given, run.integration.protected)

    async def problems(
        self, run: DevRunRow, answer: Mapping[str, object], head: str, proof: Sequence[str]
    ) -> list[str]:
        """What is wrong with the work of this agent, beyond the answer to each finding."""
        if self.taker == "corrector":
            wrong = protected_problems(self.before, await self._after(run, head))
            if answer.get("proof") or answer.get("breaks"):
                wrong.append(
                    "`proof` and `breaks` must be empty: the system tests and their breaks belong"
                    " to the test agent."
                )
            return wrong
        changed = [
            p for p in await self.ws.changed_files(run, self.start, head, deleted=True)
            if p not in self.brought
        ]  # fmt: skip
        texts = {p: await self.ws.text_at(run, head, p) for p in break_paths(answer)}
        breaks = answer.get("breaks")
        given = {b["scenario"] for b in breaks} if isinstance(breaks, list) else set()
        return tester_problems(answer, changed, texts, [s for s in proof if s in given])

    async def check_protected(self, run: DevRunRow, head: str) -> None:
        """Raises `ProtectedChanged` when a protected file is not as it was."""
        if self.taker == "corrector":
            after = await self._after(run, head)
            for path, blob in self.before.items():
                if after.get(path) != blob:
                    raise ProtectedChanged(
                        f"The correction agent changed the protected file {path}"
                    )

    async def record(self, run: DevRunRow, head: str) -> IntegrationRecord:
        """What the run keeps from an accepted round."""
        assert run.integration is not None
        if self.taker == "corrector":
            return replace(run.integration, head=head)
        return await with_tests(self.ws, run, run.integration, self.start, head, self.brought)

    async def _after(self, run: DevRunRow, head: str) -> dict[str, str]:
        return await self.ws.blobs(run, head, list(self.before))
