"""The planted bugs step of the gate (MERIDIAN-240): a standard tool makes small changes on the
changed lines and runs the tests for each one. A change that no test catches is a finding. This
part has the choice of the lines, the limits and the result of each tool; an `Adapter` only starts
its tool and reads its report, and `plantedfindings.py` makes the findings."""

import asyncio
import contextlib
import logging
import os
import stat
import tempfile
from collections.abc import AsyncIterator, Awaitable, Callable, Mapping, Sequence
from dataclasses import dataclass, field
from pathlib import Path, PurePosixPath
from typing import Literal, Protocol
from uuid import UUID

from meridian.application.development import processes
from meridian.application.development.findings import parse_diff
from meridian.application.development.languages import is_test
from meridian.application.development.plantedfindings import (
    UNSETTLED,
    Bug,
    Lines,
    limited,
    planted_findings,
    untried_line,
)
from meridian.application.development.ports import DevRunRow, FindingRow, NewFinding
from meridian.application.development.redproof import ProofTest
from meridian.application.development.report import clean, in_clone
from meridian.application.development.settings import PlantedBugsSettings
from meridian.application.development.workspace import RunFolder, Workspaces, hide_of

logger = logging.getLogger(__name__)

type Reason = Literal["checks", "baseline", "no_tests", "tool", "report", "time", "runner"]
#: Runs a command in the clone until a `loop.time()` value, with or without local ports, and with
#: a folder for Unix sockets or None.
type Shell = Callable[[str, float, bool, Path | None], Awaitable[tuple[int, str]]]

_REPORT_BYTES = 50 * 1024 * 1024
_PS_SECONDS = 10.0
_LIMITS = "the time limit or the limit of bugs"
_CUT = "The time limit or the limit of bugs stopped it."
#: The code files that the note names when no adapter takes them.
_CODE = frozenset({".scala", ".rb", ".php", ".c", ".cc", ".cpp"})


# -- what an adapter gets and gives


@dataclass(frozen=True)
class Target:
    """Added lines of one changed code file. The targets are in the order to try, and a path can
    come twice: first each file with only the lines of its open findings, then each file with its
    other lines. A tool that has a limit keeps this order; one that has none may join them."""

    path: str
    lines: tuple[int, ...]


@dataclass(frozen=True)
class Tried:
    """`complete` is False when the time or `max_bugs` cut the tool; `note` is one sentence for
    the owner, for example about test files that were left out. `stopped`: the tool ended by itself
    before its last bug, for example "Cosmic Ray stopped early". `not_tried`: the reason for each
    file that has no result, when others have one. `left_out`: the reason for each line (path, number)
    with a bug that does not count or that had no time."""

    bugs: tuple[Bug, ...]
    complete: bool = True
    note: str = ""
    stopped: str = ""
    not_tried: Mapping[str, str] = field(default_factory=dict)
    left_out: Mapping[tuple[str, int], str] = field(default_factory=dict)


class NotDone(Exception):
    """The tool gave no result: the fixed word for the metrics, and the text of the note."""

    def __init__(self, reason: Reason, text: str) -> None:
        super().__init__(text)
        self.reason: Reason = reason
        self.text = text


class Bench(Protocol):
    """What an adapter may use."""

    @property
    def repo(self) -> Path:
        """The clone, at the head."""
        ...

    @property
    def out(self) -> Path:
        """A new folder in the run folder, for the config and the reports of the tool."""
        ...

    @property
    def base(self) -> str:
        """The commit before the change."""
        ...

    @property
    def proof_commands(self) -> Sequence[str]: ...

    @property
    def proof_paths(self) -> Sequence[str]: ...

    @property
    def changed_tests(self) -> Sequence[str]: ...

    @property
    def max_bugs(self) -> int: ...

    @property
    def deadline(self) -> float:
        """A `loop.time()` value."""
        ...

    async def shell(
        self, command: str, until: float, *, local_ports: bool = False, sockets: Path | None = None
    ) -> tuple[int, str]:
        """The exit code and the cleaned end of the output of a command in the sandbox; a
        `TimeoutError` at `until`. `sockets`: a new folder of the adapter, with no link in its path,
        where this command can use Unix sockets."""
        ...

    def read(self, name: str) -> str:
        """A report in `out`. `NotDone` when it is absent, a link or too large."""
        ...

    def write(self, name: str, text: str) -> None:
        """A new file in `out`. `NotDone` when something is there: a test of the agent, which can
        write `out`, made it."""
        ...


class Adapter(Protocol):
    """One tool. `run` may raise `NotDone`, or let a `TimeoutError` of `shell` go up."""

    @property
    def language(self) -> str: ...

    def takes(self, path: str) -> bool: ...

    async def run(self, bench: Bench, targets: Sequence[Target]) -> Tried: ...


async def run_each(
    tool: str,
    kind: Literal["package", "module", "workspace", "project"],
    targets: Sequence[Target],
    folder_of: Callable[[str], PurePosixPath],
    run: Callable[[int, PurePosixPath, Mapping[str, set[int]]], Awaitable[Tried]],
) -> Tried:
    """For a tool that runs in the folder of a package or a module: one `run` for each, with its
    number, its folder and the lines of its files. The result has the
    `bugs`, `complete`, `note`, `not_tried` and `left_out` of each. One that
    fails does not hide the others. The order of the targets has no effect."""
    folders: dict[PurePosixPath, dict[str, set[int]]] = {}
    for t in targets:
        files = folders.setdefault(folder_of(t.path), {})
        files.setdefault(t.path, set()).update(t.lines)
    results: list[Tried] = []
    failed: dict[PurePosixPath, NotDone] = {}
    for n, (folder, files) in enumerate(folders.items()):
        try:
            results.append(await run(n, folder, files))
        except NotDone as why:
            failed[folder] = why
        except TimeoutError:
            failed[folder] = NotDone("time", "the time limit")
    if len(failed) == len(folders):
        raise next(iter(failed.values()))
    names = (
        f"{f'the root {kind}' if folder == PurePosixPath('.') else folder} ({why.text})"
        for folder, why in failed.items()
    )
    notes = [r.note for r in results if r.note]
    if failed:
        notes.append(f"{tool} gave no result for {' and '.join(names)}.")
    return Tried(
        tuple(b for r in results for b in r.bugs),
        complete=all(r.complete for r in results),
        note=" ".join(notes),
        not_tried={path: why for r in results for path, why in r.not_tried.items()}
        | {path: why.text for f, why in failed.items() for path in folders[f]},
        left_out={line: why for r in results for line, why in r.left_out.items()},
    )


@dataclass(frozen=True)
class _Bench:
    repo: Path
    out: Path
    base: str
    proof_commands: Sequence[str]
    proof_paths: Sequence[str]
    changed_tests: Sequence[str]
    max_bugs: int
    deadline: float
    call: Shell

    async def shell(
        self, command: str, until: float, *, local_ports: bool = False, sockets: Path | None = None
    ) -> tuple[int, str]:
        return await self.call(command, until, local_ports, sockets)

    def read(self, name: str) -> str:
        # the tests of the agent can write `out`: a link is not followed, a pipe does not block
        try:
            fd = os.open(self.out / name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
        except OSError:
            raise NotDone("report", "the tool gave no report") from None
        with os.fdopen(fd, "rb") as file:
            info = os.fstat(fd)
            if not stat.S_ISREG(info.st_mode) or info.st_size > _REPORT_BYTES:
                raise NotDone("report", "the report cannot be read")
            return file.read().decode("utf-8", "replace")

    def write(self, name: str, text: str) -> None:
        # this runs outside the sandbox: a link in `out`, or in place of `out`, is not followed
        try:
            folder = os.open(self.out, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
            try:
                fd = os.open(name, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600, dir_fd=folder)
            finally:
                os.close(folder)
        except OSError:
            raise NotDone("tool", "a file of the tool cannot be written") from None
        with os.fdopen(fd, "w", encoding="utf-8") as file:
            file.write(text)


# -- the step


@dataclass(frozen=True)
class Stats:
    """The numbers of one language, for the telemetry. `reason`: why it was not done."""

    language: str
    done: bool
    reason: Reason | None
    caught: int
    not_caught: int
    no_test: int
    seconds: float


@dataclass(frozen=True)
class Planted:
    """`untried`: the known findings that wait for an answer and that this gate did not test, with
    the reason; the others that `findings` does not have are fixed."""

    findings: list[NewFinding]
    notes: list[str]
    untried: Mapping[UUID, str]
    stats: list[Stats]


def _targets(lines: Lines, known: Sequence[FindingRow]) -> list[Target]:
    """The lines of the open findings of each file, then the other lines: a limit cuts the end."""
    first = {(f.path, f.quote.strip()) for f in known if f.state == "open" and f.quote}
    return [
        Target(path, own)
        for is_open in (True, False)
        for path, texts in lines.items()
        if (own := tuple(n for n in sorted(texts) if ((path, texts[n]) in first) is is_open))
    ]


async def _run(
    adapter: Adapter, targets: Sequence[Target], bench: _Bench, run: DevRunRow,
    workspaces: Workspaces, head: str,
) -> Tried | NotDone:  # fmt: skip
    """The result of one tool; the clone is at `head` after it."""
    async with workspaces.lent(run, head):
        try:
            return await adapter.run(bench, targets)
        except NotDone as why:
            return why
        except TimeoutError:
            return NotDone("time", "the time limit")
        except Exception as error:  # noqa: BLE001 - a problem of a tool never fails the gate
            # only the type: the text can hold a file name or code
            logger.warning(
                "planted bugs (%s) stopped on an error: %s", adapter.language, type(error).__name__
            )
            return NotDone("tool", "the tool stopped on an error")


async def planted_bugs(
    run: DevRunRow,
    workspaces: Workspaces,
    adapters: Sequence[Adapter],
    settings: PlantedBugsSettings,
    *,
    base: str,
    head: str,
    tests: Sequence[ProofTest],
    known: Sequence[FindingRow],
    checks_pass: bool,
    shell: Shell,
    deadline: float,
) -> Planted:
    """`known`: the findings of this step in the run, in the order of the store. `deadline` is the
    gate's: the step takes at most half of what is left. The clone is at `head` after the step."""
    waiting = [f for f in known if f.state in UNSETTLED]
    if settings.severity == "off":
        return Planted([], [], {f.id: "the step is off" for f in waiting}, [])
    files = parse_diff(await workspaces.diff0(run, base, head))
    lines: Lines = {
        path: texts
        for path, deleted, changes in files
        if not deleted
        and not is_test(path)
        and (texts := {n: t.strip() for sign, n, t in changes if sign == "+" and t.strip()})
    }
    targets = _targets(lines, known)
    groups = [(a, mine) for a in adapters if (mine := [t for t in targets if a.takes(t.path)])]
    folder = workspaces.folder(run.id)
    hide = hide_of(folder)

    def not_done(text: str, paths: Sequence[str] = ()) -> str:
        names = ", ".join(clean(p, hide, prose=True) for p in list(dict.fromkeys(paths))[:3])
        return f"Planted bugs: not done {f'for {names} ' if names else ''}({text})"

    notes = []  # of the parts with no result
    no_tool = [
        t.path for t in targets
        if PurePosixPath(t.path).suffix in _CODE and not any(a.takes(t.path) for a in adapters)
    ]  # fmt: skip
    if no_tool:
        notes.append(not_done("no tool for them", no_tool))
    if groups and not checks_pass:
        text = "the checks fail"
        stats = [Stats(a.language, False, "checks", 0, 0, 0, 0.0) for a, _ in groups]
        return Planted([], [not_done(text), *notes], {f.id: text for f in waiting}, stats)

    time = asyncio.get_running_loop().time
    now = time()
    until = min(now + 60 * settings.max_minutes, now + (deadline - now) / 2)
    bugs: list[Bug] = []
    at_limit = False
    stats, said, failed, cut = [], [], list[tuple[Adapter, str]](), dict[str, str]()
    left_out = dict[tuple[str, int], str]()
    for adapter, mine in groups:
        began = time()
        async with _out(folder) as out:
            bench = _Bench(
                folder.repo, out, base, *_proof(tests, folder),
                [path for path, deleted, _ in files if is_test(path) and not deleted],
                settings.max_bugs, until, shell,
            )  # fmt: skip
            result = await _run(adapter, mine, bench, run, workspaces, head)
        seconds = time() - began
        if isinstance(result, NotDone):
            text = clean(result.text, hide, prose=True)
            failed.append((adapter, text))
            # with two tools, the note says which files have no result
            notes.append(not_done(text, [t.path for t in mine] if len(groups) > 1 else ()))
            stats.append(Stats(adapter.language, False, result.reason, 0, 0, 0, seconds))
            continue
        # a report is data that the agent could change: only the lines that were asked count
        wanted = {(t.path, n) for t in mine for n in t.lines}
        own = [b for b in result.bugs if (b.path, b.line) in wanted]
        bugs += own
        n = {r: sum(b.result == r for b in own) for r in ("caught", "not_caught", "no_test")}
        stats.append(
            Stats(adapter.language, True, None, n["caught"], n["not_caught"], n["no_test"], seconds)
        )
        at_limit |= not result.complete
        if result.stopped:
            said.append(f"{clean(result.stopped, hide, prose=True)}.")
        if stop := result.stopped or ("" if result.complete else _LIMITS):
            cut |= {t.path: stop for t in mine}
        cut |= {p: clean(why, hide, prose=True) for p, why in result.not_tried.items()}
        left_out |= result.left_out
        if result.note:
            said.append(clean(result.note, hide, prose=True))

    found = planted_findings(bugs, lines, settings.severity, hide)
    kept = limited(found, known, settings.max_findings_per_file)
    if len(failed) < len(groups):
        text = (
            f"Planted bugs: {sum(b.result == 'caught' for b in bugs)} of {len(bugs)} caught."
            f" {kept.shown} finding{'' if kept.shown == 1 else 's'}."
        )
        more = [f"{kept.hidden} more not shown."] if kept.hidden else []
        notes.insert(0, " ".join([text, *more, *([_CUT] if at_limit else []), *said]))

    untried: dict[UUID, str] = {}
    for f in waiting:
        path = f.path or ""
        why = next((text for a, text in failed if a.takes(path)), None)
        if why is None and f.id not in kept.again:
            if path in lines and not any(a.takes(path) for a in adapters):
                why = "no tool for this file"
            else:
                why = untried_line(
                    f, lines.get(path, {}), bugs, cut=cut.get(path), left_out=left_out
                )
        if why:
            untried[f.id] = why
    return Planted(kept.findings, notes, untried, stats)


@contextlib.asynccontextmanager
async def _out(folder: RunFolder) -> AsyncIterator[Path]:
    # a new name each time, that the agent cannot prepare; a file that a tool leaves read-only
    # never fails the gate
    with tempfile.TemporaryDirectory(
        prefix="planted-bugs-", dir=folder.root, ignore_cleanup_errors=True
    ) as out:
        try:
            yield Path(out)
        finally:
            ending = asyncio.create_task(_end_processes(out))
            try:
                await asyncio.shield(ending)
            except asyncio.CancelledError:
                await asyncio.wait({ending})
                raise


async def _end_processes(out: str) -> None:
    """A test can start in a process group of its own (`swift test` does that): with a bug that
    never ends it would run after the step, for ever. Its command line has the new name of `out`."""
    # some programs of macOS write /private/tmp as /tmp
    names = (out, os.path.realpath(out).removeprefix("/private"))
    try:
        await processes.kill_processes(
            lambda command: any(name in command for name in names),
            asyncio.get_running_loop().time() + _PS_SECONDS,
        )
    except (OSError, TimeoutError) as error:  # a system with no `ps`
        logger.warning("planted bugs: no process was ended: %s", type(error).__name__)


def _proof(tests: Sequence[ProofTest], folder: RunFolder) -> tuple[list[str], list[str]]:
    """The commands and the files of the proof tests, each once."""
    clone = (str(folder.repo), os.path.realpath(folder.repo))
    paths = [p for t in tests if (p := in_clone(t.path, clone))]
    return (
        list(dict.fromkeys(t.command for t in tests if t.command.strip())),
        list(dict.fromkeys(paths)),
    )
