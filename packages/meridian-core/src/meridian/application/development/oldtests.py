"""The test that an earlier run gave for a scenario, run with its old text on the new code
(MERIDIAN-294). `held` means that this test is still there and still passes: each other case goes
to the judge. It knows no agent and no store."""

import re
from collections.abc import Sequence
from dataclasses import dataclass

from meridian.application.development.earlierlinks import Link
from meridian.application.development.languages import is_test, tests_in
from meridian.application.development.ports import DevRunRow
from meridian.application.development.redproof import Call, Fresh, on_other_code
from meridian.application.development.services import nothing
from meridian.application.development.workspace import Workspaces

OLD_TEST_SECONDS = 600.0
#: Between the file, the group and the test in the name that a report gives.
_SEPARATORS = ("::", " > ", " › ", ".", "#", "/")


@dataclass(frozen=True)
class OldTest:
    """`held`, or why not: `output` is the cleaned end of the old test's output, or one line."""

    link: Link
    held: bool
    output: str


def _has_test(path: str, text: str, name: str) -> bool:
    """If `name` is a test of `text`. A name in a comment or in a longer name is not one."""
    found = tests_in(path, enumerate(text.splitlines(), 1))[0].values()
    forms = {name, re.sub(r"(\[.*\]|\([^()]*\))$", "", name)}  # without the parameters
    return any(
        form == test or form.endswith(tuple(s + test for s in _SEPARATORS))
        for form in forms
        for test in found
    )


async def old_tests(
    run: DevRunRow,
    workspaces: Workspaces,
    links: Sequence[Link],
    *,
    base: str,
    head: str,
    call: Call,
    deadline: float,
    fresh: Fresh = nothing,
) -> list[OldTest]:
    """One result for each link. A `TimeoutError` at `deadline` goes up. `fresh`: see `red_proof`.
    The clone is at `head` after the step."""

    async def no_run(link: Link) -> str | None:
        """Why the result of the old test cannot matter; None when it can."""
        if not is_test(link.path):
            return "The file also holds product code, so the old test did not run."
        new = await workspaces.text_at(run, head, link.path)
        if new is None:
            return "The test file is not at the head."
        if not _has_test(link.path, new, link.name):
            return "The test is not in its file at the head."
        # else the old command can run no test and exit 0
        old = await workspaces.text_at(run, base, link.path)
        if old is None or not _has_test(link.path, old, link.name):
            return "The test is not in its old file."
        if not link.command.strip():
            return "The report has no command for this test."
        return None

    reasons = [await no_run(link) for link in links]
    runnable = [link for link, reason in zip(links, reasons, strict=True) if reason is None]
    ran: dict[str, tuple[int, str] | None] = {}
    if runnable:
        paths = {link.path for link in runnable}
        async with workspaces.old_code(run, base, head, lambda p: p not in paths):
            for command in dict.fromkeys(link.command for link in runnable):
                ran[command] = await on_other_code(command, OLD_TEST_SECONDS, call, deadline, fresh)

    def result(link: Link, reason: str | None) -> OldTest:
        if reason is not None:
            return OldTest(link, False, reason)
        if (done := ran[link.command]) is None:
            return OldTest(link, False, "The old test did not end in 10 minutes.")
        code, tail = done
        return OldTest(link, not code, f"exit {code}\n{tail}".rstrip("\n") if code else "")

    return [result(link, reason) for link, reason in zip(links, reasons, strict=True)]
