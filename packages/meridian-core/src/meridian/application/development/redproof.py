"""The red proof step of the gate (MERIDIAN-169): each test of a proof scenario passes on the new
code and fails on the code before the change. A command that is green on the old code proves nothing,
and a command that is red on the new code is wrong: each is a finding."""

import asyncio
import os
from collections.abc import Awaitable, Callable, Mapping, Sequence
from dataclasses import dataclass

from meridian.application.development.languages import is_test
from meridian.application.development.ports import PROOF_COMMAND, RED_PROOF, DevRunRow, NewFinding
from meridian.application.development.report import clean, in_clone
from meridian.application.development.services import nothing
from meridian.application.development.workspace import Workspaces, hide_of

#: The limit of a command on the old code: 3 times its time on the new code, plus these seconds.
EXTRA_SECONDS = 300.0
_NO_COMMANDS = "Red proof: not done (the report has no test commands)"


@dataclass(frozen=True)
class ProofTest:
    """A test of a proof scenario, as the agent's report names it; a missing command is ""."""

    scenario: str
    name: str
    path: str
    command: str


def proof_tests(report: object, proof: Sequence[str]) -> list[ProofTest]:
    """The test entries of `report` for the scenarios in `proof`."""
    entries = report.get("tests") if isinstance(report, Mapping) else None
    return [
        ProofTest(str(t["scenario"]), *(str(t.get(k) or "") for k in ("name", "path", "command")))
        for t in (entries if isinstance(entries, list) else [])
        if isinstance(t, Mapping) and t.get("scenario") in proof
    ]


async def red_proof(
    run: DevRunRow,
    workspaces: Workspaces,
    tests: Sequence[ProofTest],
    *,
    base: str,
    head: str,
    call: Callable[[str, float], Awaitable[tuple[int, str]]],
    deadline: float,
    fresh: Callable[[], Awaitable[None]] = nothing,
) -> tuple[list[NewFinding], str | None]:
    """The findings and the note. `call` runs a command in the clone until a `loop.time()` value
    and gives its exit code and the cleaned end of its output; a `TimeoutError` at `deadline` goes
    up. `fresh` is called before each command, on the new and on the old code: a service that an
    earlier command left can answer for the old code with the new code. The clone is at
    `head` after the step."""
    if not tests:
        return [], None
    commands = list(dict.fromkeys(t.command for t in tests if t.command.strip()))
    if not commands:
        return [], _NO_COMMANDS
    folder, time = workspaces.folder(run.id), asyncio.get_running_loop().time
    clone = (str(folder.repo), os.path.realpath(folder.repo))
    paths = {t.path: in_clone(t.path, clone) or t.path for t in tests}

    failed: dict[str, str] = {}  # on the new code: the exit code and the output
    limits: dict[str, float] = {}  # of those that passed, in seconds
    for command in commands:
        await fresh()
        began = time()
        code, tail = await call(command, deadline)
        if code:
            failed[command] = f"exit {code}\n{tail}".rstrip("\n")
        else:
            limits[command] = 3 * (time() - began) + EXTRA_SECONDS

    red: set[str] = set()
    green: dict[str, str] = {}  # on the old code: the output, which can show that no test ran
    if limits:
        named = set(paths.values())
        async with workspaces.old_code(run, base, head, lambda p: is_test(p) or p in named):
            for command, limit in limits.items():
                await fresh()
                own = time() + limit
                # a `.pyc` of the old code can look valid for a head file of the same size
                quiet = f"export PYTHONDONTWRITEBYTECODE=1; {command}"
                try:
                    code, tail = await call(quiet, min(own, deadline))
                except TimeoutError:
                    if own >= deadline:  # the gate's limit, not the test's
                        raise
                    code = 1  # it waits for something that only the new code does
                if code:
                    red.add(command)
                else:
                    green[command] = tail

    hide = hide_of(folder)
    findings = []
    for t in tests:
        if t.command in red or not t.command.strip():
            continue
        name = clean(t.name, hide, limit=None, prose=True)
        command = clean(t.command, hide, limit=None)
        if t.command in failed:
            source = PROOF_COMMAND
            text = (
                f"The command of the test {name} fails on the change: `{command}`\n"
                f"{failed[t.command]}"
            )
        else:
            source = RED_PROOF
            text = (
                f"The command of the test {name} exits 0 on the code before the change, so it does"
                f" not prove the scenario {t.scenario}. Command: `{command}`. Change the test or the"
                " command so that it fails without the change. If the work order adds no new"
                " behaviour (a refactor), dispute this and say so. The output of that run:\n"
                f"{green[t.command].strip('\n') or '(no output)'}"
            )
        detail = {"scenario": t.scenario, "name": name, "command": command}
        findings.append(NewFinding(source, "important", text, path=paths[t.path], detail=detail))
    # one test can prove two scenarios: it counts once
    proved = {(t.path, t.name, t.command): t.command in red for t in tests}
    return findings, (
        f"Red proof: {sum(proved.values())} of {len(proved)} tests failed on the code before the"
        " change."
    )
