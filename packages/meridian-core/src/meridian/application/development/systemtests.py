"""The system tests of an integration run for its loop (MERIDIAN-158): what the scenario step works
on, from the report of the run, and the result of its last pass. The step is `scenariostep`."""

import asyncio
from collections.abc import Mapping, Sequence
from typing import Any

from meridian.application.assistants.actions.table import limits_for
from meridian.application.development.brief import tried_breaks
from meridian.application.development.coding import VERB, Job
from meridian.application.development.gate import run_sandbox
from meridian.application.development.integration import Break
from meridian.application.development.ports import DevRunRow
from meridian.application.development.sandbox import NO_CAP
from meridian.application.development.scenariostep import (
    ScenarioResult,
    Scenarios,
    ScenarioTest,
    scenario_step,
)
from meridian.application.development.services import services_reason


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
            return services_reason({"scenario": t.scenario, "service": service}, access)

        last = self._last
        green = last[1] if last and last[0] == head and not last[1].findings else None
        tests = [
            ScenarioTest(t["scenario"], t["name"], t["path"], t["command"], t["services"])
            for t in self._entries(run, "tests")
        ]
        return Scenarios(tests, [Break(**b) for b in self._entries(run, "breaks")], missing, green)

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
        self._last = head, result
        self.tried = tried_breaks(given.breaks, result.outputs)
        return result

    def _entries(self, run: DevRunRow, key: str) -> list[dict[str, Any]]:
        report = run.report if isinstance(run.report, Mapping) else {}
        return [e for e in report[key] if e["scenario"] in self._proof]
