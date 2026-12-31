"""The test that an earlier run gave for a scenario, run with its old text on the new code
(MERIDIAN-294). `held` means that this test is still there and still passes: each other case goes
to the judge. It knows no agent and no store."""

import re
from collections.abc import Sequence
from dataclasses import dataclass

from meridian.application.development.earlierlinks import Link
from meridian.application.development.languages import is_test
from meridian.application.development.ports import DevRunRow
from meridian.application.development.redproof import Call, Fresh, on_other_code
from meridian.application.development.services import nothing
from meridian.application.development.workspace import Workspaces

OLD_TEST_SECONDS = 600.0


@dataclass(frozen=True)
class OldTest:
    """`held`, or why not: `output` is the cleaned end of the old test's output, or one line."""

    link: Link
    held: bool
    output: str


def _only_adds(old: str, new: str) -> bool:
    """If each line of `old` is still in `new`, in its order."""
    rest = iter(new.splitlines())
    return all(line in rest for line in old.splitlines())


def _times(path: str, text: str, name: str) -> int:
    """How often `text` has the last part of the report's `name`, not in a comment line and not
    in a longer word. It needs no knowledge of the test forms of a language."""
    name = name.replace("`", "").strip()
    while suffix := re.search(r"(\[[^\[\]]*\]|\([^()]*\))$", name):  # parameters
        name = name[: suffix.start()].rstrip()
    part = re.split(r"::| > | › |[#/.]", name)[-1].strip()
    if not re.search(r"\w", part):  # punctuation is in each file
        return 0
    pattern = re.escape(part)
    if path.endswith(".go"):  # Go reports the spaces of a subtest name as `_`
        pattern = pattern.replace("_", "[ _]")
    code = (x for x in text.splitlines() if not x.lstrip().startswith(("#", "//", "/*", "*")))
    return sum(len(re.findall(rf"(?<!\w){pattern}(?!\w)", line)) for line in code)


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

    texts: dict[str, tuple[str | None, str | None]] = {}  # at the base and at the head
    for path in dict.fromkeys(link.path for link in links if is_test(link.path)):
        old = await workspaces.text_at(run, base, path)
        texts[path] = old, await workspaces.text_at(run, head, path)

    def no_run(link: Link) -> str | None:
        """Why the result of the old test cannot matter; None when it can."""
        if not is_test(link.path):
            return "The file also holds product code, so the old test did not run."
        old, new = texts[link.path]
        if new is None:
            return "The test file is not at the head."
        if old is None or not _only_adds(old, new):
            # else the old command can run no test and exit 0
            if old is None or not (before := _times(link.path, old, link.name)):
                return "Meridian does not find the name of the test in its old file."
            if _times(link.path, new, link.name) < before:
                return (
                    "The test is not in its file at the head, or it is there fewer times than"
                    " before."
                )
        if not link.command.strip():
            return "The report has no command for this test."
        return None

    reasons = [no_run(link) for link in links]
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
