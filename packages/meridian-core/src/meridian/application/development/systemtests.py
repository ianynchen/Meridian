"""The system tests of an integration run for its loop (MERIDIAN-158): what the scenario step works
on, from the report of the run, and the result of its last pass. The step is `scenariostep`."""

import asyncio
from collections.abc import Mapping, Sequence
from dataclasses import replace
from typing import Any
from uuid import UUID

from meridian.application.assistants.actions.table import limits_for
from meridian.application.development.brief import tried_breaks
from meridian.application.development.coding import VERB, Job
from meridian.application.development.findings import keyed
from meridian.application.development.gate import run_sandbox
from meridian.application.development.integration import Break
from meridian.application.development.plantedfindings import UNSETTLED
from meridian.application.development.ports import (
    SCENARIO_BREAK,
    SCENARIO_TEST,
    DevRunRow,
    FindingRow,
    IntegrationRecord,
    NewFinding,
    StepResult,
)
from meridian.application.development.report import clean
from meridian.application.development.sandbox import NO_CAP
from meridian.application.development.scenariodisputes import with_answers
from meridian.application.development.scenariostep import (
    ScenarioResult,
    Scenarios,
    ScenarioTest,
    check_services,
    scenario_step,
    untried_breaks,
)
from meridian.application.development.services import services_reason
from meridian.application.development.workspace import hide_of


def is_scenario(source: str) -> bool:
    """A finding of the scenario step."""
    return source in (SCENARIO_TEST, SCENARIO_BREAK)


class SystemTests:
    def __init__(self, job: Job, proof: Sequence[str]) -> None:
        """`proof`: the scenarios of the work order."""
        self._job, self._proof = job, proof
        self._last: tuple[str, ScenarioResult] | None = None  # and the head of that pass
        #: The breaks of the last pass with their output, for the reviewers; "" when none ran.
        self.tried = ""

    async def scenarios(self, run: DevRunRow, head: str) -> Scenarios:
        """The tests and the breaks of the report, and what the run does not have now."""
        access = await self._job.access(run.id)
        permissions = await self._job.workspaces.permissions(run, swift_temp=False, access=access)

        def missing(t: ScenarioTest) -> str | None:
            if t.services == "docker" and access.docker is None:
                service = "Docker"
            elif t.services == "local" and not permissions.local_ports:
                service = "local services"
            else:
                return None
            needs = {"scenario": t.scenario, "service": service}
            return services_reason(needs, access, pull_request=run.pr_number is not None)

        last = self._last[1] if self._last and self._last[0] == head else None
        tests = [
            ScenarioTest(t["scenario"], t["name"], t["path"], t["command"], t["services"])
            for t in self._entries(run, "tests")
        ]
        return Scenarios(tests, [Break(**b) for b in self._entries(run, "breaks")], missing, last)

    async def check_services(self, run: DevRunRow, head: str) -> None:
        """Raises `ServicesMissing` when the run does not have now what a test needs."""
        given = await self.scenarios(run, head)
        check_services(given.tests, given.missing)

    async def step(self, run: DevRunRow, head: str) -> ScenarioResult:
        """One pass at `head`, under the time cap of the verb `code`."""
        job = self._job
        cap = limits_for(job.limits, VERB).time_cap_seconds
        deadline = asyncio.get_running_loop().time() + (cap or NO_CAP)
        given = await self.scenarios(run, head)
        result = await scenario_step(
            run, job.workspaces, given.tests, given.breaks, head=head, missing=given.missing,
            call=await run_sandbox(
                run, job.workspaces, job.settings, deadline, access=lambda: job.access(run.id)
            ),
            deadline=deadline, fresh=lambda: job.clean(run.id),
        )  # fmt: skip
        await job.clean(run.id)  # the last command left the services of other code
        self.tried = tried_breaks(given.breaks, result.outputs)
        return result

    async def check(
        self, run: DevRunRow, head: str, rows: Sequence[FindingRow]
    ) -> tuple[list[NewFinding], dict[UUID, str]]:
        """One pass at `head`, for `sync_findings`: its findings, with the owner's answers, and those
        of `rows`, the findings of the run, that it did not test. A test that was red at `head` stays
        red: a green run with the same code and command shows only that it is not stable. Not
        one with the owner's answer: no agent could then end the round."""
        result = await self.step(run, head)
        new = [
            replace(f, detail={**f.detail, "head": head}) if f.source == SCENARIO_TEST else f
            for f in result.findings
        ]
        hide = hide_of(self._job.workspaces.folder(run.id))
        commands = {clean(t["command"], hide, limit=None) for t in self._entries(run, "tests")}
        now = {k for k, _ in keyed(new)}
        before = [
            NewFinding(f.source, f.severity, f.scenario, path=f.path, detail=dict(f.detail))
            for k, f in keyed(
                [f for f in rows if f.source == SCENARIO_TEST and f.state in UNSETTLED]
            )
            if k not in now
            and f.detail.get("head") == head
            and f.detail["command"] in commands
            and not f.detail.get("refused")
        ]
        note = result.note
        if before:  # as for each red test: no break counts
            new = [f for f in new if f.source == SCENARIO_TEST]
            note += f" Not stable: {len(before)} failed before at this commit."
            result = replace(result, breaks=dict.fromkeys(result.breaks, "not_tried"))
        found = with_answers(new + before, rows)
        self._last = head, replace(result, findings=found, note=note)
        return found, untried_breaks(found, rows)

    def kept(self, record: IntegrationRecord) -> IntegrationRecord:
        """`record` with the result of the last pass."""
        assert self._last is not None
        head, result = self._last
        return replace(record, step=StepResult(head, result.breaks))

    def _entries(self, run: DevRunRow, key: str) -> list[dict[str, Any]]:
        report = run.report if isinstance(run.report, Mapping) else {}
        return [e for e in report[key] if e["scenario"] in self._proof]
