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
    """`held`, or why not: `output` is the cleaned end of the old test's output, or one line.
    `ran`: the command ran to its end."""

    link: Link
    held: bool
    output: str
    ran: bool


def _only_adds(old: str, new: str) -> bool:
    """If each line of `old` is still in `new`, in its order."""
    rest = iter(new.splitlines())
    return all(line in rest for line in old.splitlines())


def _forms(path: str, name: str) -> list[str]:
    """The report's name and its shorter forms, the longest first: without its leading groups,
    without backticks, without its parameters. It needs no knowledge of a language."""
    go = path.endswith(".go")  # Go reports the spaces of a subtest name as `_`
    parts = [name]
    for m in re.finditer(r"::| > | › |[#/.]", name):
        own = re.split(r"::| > | › ", name[: m.start()])[-1]
        if go:  # the first `/` ends the name of the test function
            own = own.partition("/")[2].replace("_", " ")
        if m[0] not in "#/." or " " not in own:  # else it is a part of a title
            parts.append(name[m.end() :])
    forms = []
    for part in parts:
        bare = part.replace("`", "").strip()
        forms += [part.strip(), bare]
        while suffix := re.search(r"(\[[^\[\]]*\]|\([^()]*\))$", bare):
            bare = bare[: suffix.start()].rstrip()
        forms.append(bare)
    if go:
        forms = [spaced for form in forms for spaced in (form, form.replace("_", " "))]
    return [form for form in forms if re.search(r"[^\W\d_]", form)]  # a number is in each file


def _times(text: str, form: str) -> int:
    """How often `text` has `form`, not in a comment line and not in a longer word."""
    code = (x for x in text.splitlines() if not x.lstrip().startswith(("#", "//", "/*", "*")))
    return sum(len(re.findall(rf"(?<!\w){re.escape(form)}(?!\w)", line)) for line in code)


def _name_in(text: str, link: Link) -> str | None:
    """The longest form of the name of the test that `text` has."""
    return next((f for f in _forms(link.path, link.name) if _times(text, f)), None)


async def earlier_links(
    run: DevRunRow, workspaces: Workspaces, links: Sequence[Link], *bases: str
) -> list[Link]:
    """`links` without the tests that are not earlier ones for `run`: another run brought them to
    the base branch after the start of this run, and no commit of `bases` has them."""

    async def there(link: Link) -> bool:
        for base in bases:
            text = await workspaces.text_at(run, base, link.path)
            if text is not None and _name_in(text, link) is not None:
                return True
        return False

    return [link for link in links if not link.later or await there(link)]


async def run_tests(
    links: Sequence[Link], *, call: Call, deadline: float, fresh: Fresh = nothing
) -> list[OldTest]:
    """The test of each link on the code that the clone has now; the same command runs one time. A
    `TimeoutError` at `deadline` goes up. `fresh`: see `red_proof`."""
    ran: dict[str, tuple[int, str] | None] = {}
    for command in dict.fromkeys(link.command for link in links):
        ran[command] = await on_other_code(command, OLD_TEST_SECONDS, call, deadline, fresh)

    def result(link: Link) -> OldTest:
        if (done := ran[link.command]) is None:
            return OldTest(link, False, "The test did not end in 10 minutes.", False)
        code, tail = done
        return OldTest(link, not code, f"exit {code}\n{tail}".rstrip("\n") if code else "", True)

    return [result(link) for link in links]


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
            form = None if old is None else _name_in(old, link)
            if old is None or form is None:
                return "Meridian does not find the name of the test in its old file."
            if _times(new, form) < _times(old, form):
                return (
                    "The test is not in its file at the head, or it is there fewer times than"
                    " before."
                )
        if not link.command.strip():
            return "The report has no command for this test."
        return None

    reasons = [no_run(link) for link in links]
    runnable = [link for link, reason in zip(links, reasons, strict=True) if reason is None]
    ran: list[OldTest] = []
    if runnable:
        paths = {link.path for link in runnable}
        async with workspaces.old_code(run, base, head, lambda p: p not in paths):
            ran = await run_tests(runnable, call=call, deadline=deadline, fresh=fresh)
    results = iter(ran)
    return [
        next(results) if reason is None else OldTest(link, False, reason, False)
        for link, reason in zip(links, reasons, strict=True)
    ]
