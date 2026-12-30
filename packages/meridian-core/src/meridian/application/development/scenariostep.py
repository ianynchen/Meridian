"""The scenario step of an integration run (MERIDIAN-158): each system test passes at the head, and
fails when one small change breaks its scenario. A red test shows a defect, and a test that stays
green with its break proves nothing: each is a finding. It knows no agent and no store."""

import asyncio
import os
import time
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from typing import Literal
from uuid import UUID

from meridian.application.development.integration import Break
from meridian.application.development.plantedfindings import UNSETTLED
from meridian.application.development.ports import (
    SCENARIO_BREAK,
    SCENARIO_TEST,
    DevRunRow,
    FindingRow,
    NewFinding,
)
from meridian.application.development.redproof import Call, Fresh, ProofTest, on_head, on_other_code
from meridian.application.development.report import clean, in_clone
from meridian.application.development.sandbox import clean_output, duration
from meridian.application.development.services import nothing
from meridian.application.development.workspace import Workspaces, hide_of

BreakResult = Literal["found", "not_found", "not_tried"]


@dataclass(frozen=True)
class ScenarioTest(ProofTest):
    """The system test of a scenario, and what it needs on this machine."""

    services: Literal["none", "local", "docker"]


@dataclass(frozen=True)
class ScenarioResult:
    """`outputs`: for each scenario, the end of the output of its test with its break."""

    findings: list[NewFinding]
    note: str
    outputs: Mapping[str, str]


@dataclass(frozen=True)
class Scenarios:
    """What the step works on. `missing`: why the run does not have now what a test needs, or
    None. `last`: the result of the step at this head: it does not run again, else a test that is not
    stable could hide its own red result."""

    tests: Sequence[ScenarioTest]
    breaks: Sequence[Break]
    missing: Callable[[ScenarioTest], str | None]
    last: ScenarioResult | None = None


class ServicesMissing(Exception):
    """The run does not have what a test needs. The text is for the owner."""


def check_services(
    tests: Sequence[ScenarioTest], missing: Callable[[ScenarioTest], str | None]
) -> None:
    for t in tests:
        if why := missing(t):
            raise ServicesMissing(why)


def untried_breaks(found: Sequence[NewFinding], known: Sequence[FindingRow]) -> dict[UUID, str]:
    """The known findings of breaks that the step with the findings `found` did not try, with the
    reason, for `sync_findings`: only a break that ran can close them."""
    if not any(f.source == SCENARIO_TEST for f in found):
        return {}
    return {
        f.id: "a system test is red"
        for f in known
        if f.source == SCENARIO_BREAK and f.state in UNSETTLED
    }


def break_result(
    scenario: str, rows: Sequence[FindingRow], *, reviewed: bool
) -> BreakResult | None:
    """What the last step gave for the break of `scenario`, from the findings of the run; None: no
    result yet. The step writes nothing when each test and break is right, so `reviewed` (a review
    of the run ended) shows that it ran.
    shortcut: a new report after "Start again" shows the old results until its first step ends;
    upgrade when the step writes an event."""
    own = [f for f in rows if f.source in (SCENARIO_TEST, SCENARIO_BREAK)]
    left = [f for f in own if f.state != "fixed"]
    if any(f.source == SCENARIO_TEST for f in left):
        return "not_tried"
    for f in left:
        if f.detail["scenario"] == scenario:
            # only a break that is not valid any more starts with the test agent
            return "not_tried" if f.detail.get("taker") == "tester" else "not_found"
    return "found" if reviewed or left or any(f.closed_sha for f in own) else None


def _code(text: str, hide: Sequence[str]) -> str:
    """`text` cleaned, with the indentation of each line: a break can change only that."""
    lines = ((x, x.lstrip()) for x in text.splitlines())
    return "\n".join(x[: len(x) - len(rest)] + clean_output(rest, hide) for x, rest in lines)


async def _next_second() -> None:
    """Python, make and other tools take compiled code as valid when the time of the source file is
    the same, some in whole seconds. So the broken file is one second newer than the code compiled
    at the head, and the restored file is one second newer than the code compiled with the break."""
    await asyncio.sleep(1.05 - time.time() % 1)  # past the slow clock that a disk can use


async def scenario_step(
    run: DevRunRow,
    workspaces: Workspaces,
    tests: Sequence[ScenarioTest],
    breaks: Sequence[Break],
    *,
    head: str,
    missing: Callable[[ScenarioTest], str | None],
    call: Call,
    deadline: float,
    fresh: Fresh = nothing,
) -> ScenarioResult:
    """The tests at `head`, then, when all are green, each break with the tests of its scenario. A
    missing service raises `ServicesMissing` before a command runs, and a `TimeoutError` at
    `deadline` goes up. `fresh`: see `red_proof`. The clone is at `head` after the step."""
    check_services(tests, missing)
    folder = workspaces.folder(run.id)
    hide = hide_of(folder)
    clone = (str(folder.repo), os.path.realpath(folder.repo))
    paths = {t.path: in_clone(t.path, clone) or t.path for t in tests}

    async with workspaces.lent(run, head):
        failed, limits = await on_head(
            list(dict.fromkeys(t.command for t in tests)), call, deadline, fresh
        )
    findings = []
    for t in tests:
        if t.command in failed:
            command = clean(t.command, hide, limit=None)
            text = f"The test of {t.scenario} fails: `{command}`\n{failed[t.command]}"
            name = clean(t.name, hide, limit=None, prose=True)
            detail = {"scenario": t.scenario, "name": name, "command": command}
            findings.append(
                NewFinding(SCENARIO_TEST, "important", text, path=paths[t.path], detail=detail)
            )
    note = f"System scenarios: {len(tests) - len(findings)} of {len(tests)} tests pass."
    if findings:
        return ScenarioResult(findings, f"{note} No break was tried.", {})

    outputs: dict[str, str] = {}
    for b in breaks:
        own = [t for t in tests if t.scenario == b.scenario]
        path = clean(b.path, hide, limit=None)
        old, new = _code(b.old, hide), _code(b.new, hide)
        detail = {"scenario": b.scenario, "path": path, "old": old, "new": new}
        async with workspaces.lent(run, head):
            await _next_second()
            try:
                workspaces.change(run, b.path, b.old, b.new)
            except ValueError as why:
                reason = clean(str(why), hide, limit=None, prose=True)
                text = (
                    f"The break of {b.scenario} is not valid any more: {reason}. Give a new break."
                )
                detail["taker"] = "tester"  # also after a hand-over: only it can give a break
            else:
                found = False
                for command in dict.fromkeys(t.command for t in own):
                    result = await on_other_code(command, limits[command], call, deadline, fresh)
                    found = result is None or result[0] != 0
                    outputs[b.scenario] = (
                        f"The test did not end in {duration(round(limits[command]))}."
                        if result is None
                        else result[1]
                    )
                    if found:
                        break
                await _next_second()
                if found:
                    continue
                text = (
                    f"The test of {b.scenario} passes also with this change, so it does not prove"
                    f" the scenario.\nIn {path}:\n{old}\nbecomes:\n{new}\nThe output of that run:\n"
                    f"{outputs.get(b.scenario, '').strip('\n') or '(no output)'}"
                )
        place = paths[own[0].path] if own else None
        findings.append(NewFinding(SCENARIO_BREAK, "important", text, path=place, detail=detail))
    return ScenarioResult(
        findings,
        f"{note} The tests found {len(breaks) - len(findings)} of {len(breaks)} changes that break"
        " a scenario.",
        outputs,
    )
