"""Source repositories for a design-stream run: three read tools over Git, and the evidence check.

The agent is untrusted input, so every tool reads the object store at one recorded commit
(`git grep <commit>`, `git show <commit>:<path>`, `git ls-tree`), never the working tree:
an untracked `.env` is invisible and a committed symbolic link is refused. Every `git` call
is `create_subprocess_exec` with no shell and `core.fsmonitor` off; a value from the agent
goes only inside `<commit>:<path>`, after `--`, or after `-e`.
"""

import asyncio
import os
import re
from collections.abc import Awaitable, Callable, Collection, Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Literal
from urllib.parse import urlsplit

from meridian.application.assistants.budget import BUDGET_USED, ReadBudget
from meridian.domain.docmodel import DocFinding

SOURCE_NAME = re.compile(r"[a-z0-9][a-z0-9-]*")
RESULT_CAP = 20000
MAX_LINES = 400
_CUT = "\n[cut at 20000 characters]"
_MARKER = re.compile(r"\[evidence:\s*([^\]]*?)\s*\]")
# <host>/<owner>/<repo>@<commit>:<path>[#L<a>[-L<b>]]; the remote has a `/`, an old-form
# source name does not
_GIT_CITE = re.compile(
    r"([^@\s/]+(?:/[^@\s/]+)+)@([0-9a-f]{7,40}):([^#\s]+)(?:#L([0-9]+)(?:-L([0-9]+))?)?"
)
_BINNACLE_CITE = re.compile(r"binnacle:(\S+)")
_SEXTANT_CITE = re.compile(r"sextant:[^:\s]+:\S+")
_FORM = (
    "is not an evidence cite: use <host>/<owner>/<repo>@<commit>:<path>[#L<a>[-L<b>]]"
    " (the remote in lower case, with no .git), binnacle:<source>:<id> or"
    " sextant:<model id>:<node id>"
)
_HIT = re.compile(r"(.+?):\d+:")
_COMMIT = re.compile(r"[0-9a-f]{7,40}")
# a `git diff -U0` hunk: `@@ -<start>[,<count>] +<start>[,<count>] @@`
_HUNK = re.compile(r"^@@ -([0-9]+)(?:,([0-9]+))? \+([0-9]+)(?:,([0-9]+))? @@", re.MULTILINE)
_NO_SOURCES = "Current Architecture changes only through a run that reads the sources, or by hand"


FETCH_SECONDS = 30


async def _git(path: Path, *args: str, timeout: float | None = None) -> str:
    process = await asyncio.create_subprocess_exec(
        "git",
        "-C",
        str(path),
        "-c",
        "core.fsmonitor=false",
        *args,
        stdin=asyncio.subprocess.DEVNULL,
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.PIPE,
        env={**os.environ, "GIT_TERMINAL_PROMPT": "0"},  # a fetch never waits for a password
    )
    try:
        out, err = await asyncio.wait_for(process.communicate(), timeout)
    except TimeoutError:
        process.kill()
        await process.wait()
        raise ValueError(f"git {args[0]} timed out") from None
    if process.returncode not in ((0, 1) if args[0] == "grep" else (0,)):  # grep: 1 = no match
        reason = err.decode("utf-8", "replace").strip().splitlines()
        raise ValueError(f"git {args[0]} failed: {reason[0][:200] if reason else 'no detail'}")
    return out.decode("utf-8", "replace")


def normalize_remote(url: str) -> str:
    """The cite form of a remote URL: `host/owner/repo`, lower case, no scheme, user, token
    or `.git` (`git@github.com:a/b.git` and `https://x:t@github.com/A/B` both give
    `github.com/a/b`)."""
    url = url.strip()
    if "://" in url:
        parts = urlsplit(url)
        host, path = parts.hostname or "", parts.path
    elif ":" in url and not url.startswith("/"):  # scp-like: [user@]host:path
        host, _, path = url.rpartition("@")[2].partition(":")
    else:  # a local path
        host, path = "", url
    return f"{host}/{path.strip('/').removesuffix('.git')}".lower().lstrip("/")


async def remote_commit(path: Path, ref: str) -> tuple[str, str, bool]:
    """(normalized remote, commit of `origin/<ref>`, fetched) for the source at `path`.
    `fetched` is False when `git fetch origin <ref>` failed (offline): the commit is then the
    last fetched one. Raises ValueError with no `origin` remote or no `origin/<ref>`."""
    if not ref or ref.startswith("-") or ":" in ref:
        raise ValueError(f"ref {ref!r} is not a branch name")
    try:
        url = (await _git(path, "remote", "get-url", "origin")).strip()
    except ValueError:
        raise ValueError(f"source at {path} has no origin remote") from None
    try:
        await _git(
            path,
            "fetch",
            "origin",
            f"+refs/heads/{ref}:refs/remotes/origin/{ref}",
            timeout=FETCH_SECONDS,
        )
        fetched = True
    except ValueError:  # failed or timed out; the reason can hold the URL with its credentials
        fetched = False
    try:
        commit = (
            await _git(path, "rev-parse", "--verify", f"refs/remotes/origin/{ref}^{{commit}}")
        ).strip()
    except ValueError:
        raise ValueError(f"source at {path} has no origin/{ref}") from None
    return normalize_remote(url), commit, fetched


def _clean(path: str, *, what: str = "path") -> str:
    parts = path.split("/")
    if path.startswith(("/", "-", ":")) or ".." in parts or "\0" in path or "\n" in path:
        raise ValueError(f"{what} {path!r} is not a path inside the source")
    return path


def _cut(text: str) -> str:
    return text if len(text) <= RESULT_CAP else text[:RESULT_CAP] + _CUT


class SourceReads:
    """The sources chosen for one run, each at its recorded commit, and what the tools returned."""

    def __init__(
        self,
        sources: Mapping[str, tuple[Path, str]],
        remotes: Mapping[str, str] | None = None,
        stale: Collection[str] = (),
        read_chars: int | None = None,
        budget: ReadBudget | None = None,
    ) -> None:
        self.sources = dict(sources)
        self.remotes = dict(remotes or {})  # name -> normalized remote, for the evidence check
        self.stale = frozenset(stale)  # names whose fetch failed: read as of the last fetch
        self.read_paths: set[tuple[str, str]] = set()
        self.calls = 0
        self.budget = budget or ReadBudget(read_chars)

    @property
    def budget_reached(self) -> bool:
        return self.budget.reached

    def _charge(self, text: str) -> bool:
        return self.budget.charge(text)

    def _source(self, name: str) -> tuple[Path, str]:
        self.calls += 1
        if name not in self.sources:
            raise ValueError(f"unknown source {name!r}; choose one of {sorted(self.sources)}")
        return self.sources[name]

    async def _at(self, name: str, commit: str) -> tuple[Path, str, bool]:
        """(repo, commit to read, whether it is the recorded commit) of source `name`: the
        recorded commit, or `commit` when it is on the remote (an ancestor of the recorded
        one), so a review can read the cited version (design-evidence §1.4 rule 5)."""
        path, recorded = self._source(name)
        if not commit:
            return path, recorded, True
        full = await _on_remote(path, commit, recorded)
        return path, full, full == recorded

    async def list_files(self, *, source: str, folder: str = "", commit: str = "") -> str:
        path, commit, _ = await self._at(source, commit)
        folder = _clean(folder, what="folder").strip("/")
        spec = [f"{folder}/"] if folder else []
        out = await _git(path, "ls-tree", "-z", commit, "--", *spec)
        names = []
        for entry in filter(None, out.split("\0")):
            info, name = entry.split("\t", 1)
            names.append(name + "/" if " tree " in info else name)
        text = _cut("\n".join(names) or "(no files)")
        return text if self._charge(text) else BUDGET_USED

    async def read_file(
        self,
        *,
        source: str,
        path: str,
        first_line: int = 1,
        line_count: int = MAX_LINES,
        commit: str = "",
    ) -> str:
        repo, commit, recorded = await self._at(source, commit)
        path = _clean(path)
        out = await _git(repo, "ls-tree", "-z", commit, "--", path)
        info, _, name = out.rstrip("\0").partition("\t")
        at = "the recorded commit" if recorded else f"commit {commit}"
        if name != path:
            raise ValueError(f"{path!r} is not a file at {at}")
        mode, kind, oid = info.split(" ")[:3]
        if mode == "120000":
            raise ValueError(f"{path!r} is a symbolic link; it is not read")
        if kind != "blob":
            raise ValueError(f"{path!r} is not a file at {at}")
        text = await _git(repo, "cat-file", "blob", oid)
        lines = text.split("\n")  # not splitlines(): line numbers must agree with git grep -n
        if lines[-1] == "":
            lines.pop()
        start = max(first_line, 1) - 1
        chosen = lines[start : start + max(1, min(line_count, MAX_LINES))]
        text = _cut("\n".join(chosen))
        if not self._charge(text):
            return BUDGET_USED
        if chosen and recorded:  # the save check asks for a read at the run's commit
            self.read_paths.add((source, path))
        return text

    async def search(self, *, source: str, pattern: str, paths: str = "", commit: str = "") -> str:
        repo, commit, recorded = await self._at(source, commit)
        spec = _clean(paths, what="paths") if paths else "."
        out = await _git(repo, "grep", "-n", "-I", "-e", pattern, commit, "--", spec)
        prefix = f"{commit}:"
        # split("\n"), not splitlines(): a form feed in a line must not start a forged hit
        lines = [line.removeprefix(prefix) for line in out.rstrip("\n").split("\n") if line]
        text = _cut("\n".join(lines) or "(no matches)")
        if not self._charge(text):
            return BUDGET_USED
        for line in text.split("\n") if recorded else ():
            if hit := _HIT.match(line):
                self.read_paths.add((source, hit.group(1)))
        return text


@dataclass(frozen=True)
class ToolSpec:
    name: str
    description: str
    input_schema: dict[str, object]
    method: str


def _schema(**properties: dict[str, object]) -> dict[str, object]:
    return {
        "type": "object",
        "properties": properties,
        "required": [k for k in properties if k in ("source", "path", "pattern")],
        "additionalProperties": False,
    }


_STR: dict[str, object] = {"type": "string"}
_INT: dict[str, object] = {"type": "integer"}

_OLDER = " Give `commit` to read an older commit of the source's remote, such as a cited one."
TOOL_SPECS: tuple[ToolSpec, ...] = (
    ToolSpec(
        "list_files",
        "List the files and folders directly inside a folder of a source at the recorded commit."
        + _OLDER,
        _schema(source=_STR, folder=_STR, commit=_STR),
        "list_files",
    ),
    ToolSpec(
        "read_file",
        "Read up to 400 lines of one file of a source at the recorded commit." + _OLDER,
        _schema(source=_STR, path=_STR, first_line=_INT, line_count=_INT, commit=_STR),
        "read_file",
    ),
    ToolSpec(
        "search",
        "Search the files of a source at the recorded commit for a pattern, "
        "returning path:line:text." + _OLDER,
        _schema(source=_STR, pattern=_STR, paths=_STR, commit=_STR),
        "search",
    ),
)


@dataclass(frozen=True)
class Evidence:
    """One parsed cite of an `[evidence: <cite>]` marker (design-evidence §1.2)."""

    raw: str
    kind: Literal["git", "binnacle", "sextant"]
    remote: str | None
    commit: str | None
    path: str | None
    lines: tuple[int, int] | None
    record_id: str | None


def parse_cite(raw: str) -> Evidence:
    """One cite (the text of a marker, or a bare `evidence` value). Raises ValueError."""
    if match := _BINNACLE_CITE.fullmatch(raw):
        return Evidence(raw, "binnacle", None, None, None, None, match.group(1))
    if _SEXTANT_CITE.fullmatch(raw):
        return Evidence(raw, "sextant", None, None, None, None, None)
    match = _GIT_CITE.fullmatch(raw)
    if match is None:
        raise ValueError(f"{raw} {_FORM}")
    remote, commit, path, first, last = match.groups()
    lines = None if first is None else (int(first), int(last or first))
    # the normalized remote (`normalize_remote`): a cite in another spelling never matches
    if remote != remote.lower() or remote.endswith(".git"):
        raise ValueError(f"{raw} {_FORM}")
    if lines is not None and not 1 <= lines[0] <= lines[1]:
        raise ValueError(f"{raw} {_FORM}")
    return Evidence(raw, "git", remote, commit, path, lines, None)


def parse_evidence(text: str) -> list[Evidence]:
    """The cites of the `[evidence: <cite>]` markers in `text`, in order. Raises ValueError
    for a cite that does not parse."""
    return [parse_cite(raw) for raw in _MARKER.findall(text)]


def without_markers(value: object) -> object:
    """`value` with each `[evidence: …]` marker (and the space before it) taken out, in
    every string it holds: a cite that code attached does not change what a text says."""
    if isinstance(value, str):
        return re.sub(r"\s*" + _MARKER.pattern, "", value)
    if isinstance(value, Mapping):
        return {k: without_markers(v) for k, v in value.items()}
    if isinstance(value, list | tuple):
        return [without_markers(v) for v in value]
    return value


def evidence_in(value: object, field: str | None = None) -> list[str]:
    """The cites in a field value, in order, once each: each marker's cite, and a value of
    Current Architecture's `evidence` field (a bare cite) as a whole."""
    if isinstance(value, str):
        found = _MARKER.findall(value)
        return found or ([value.strip()] if field == "evidence" else [])
    pairs: list[tuple[str | None, object]]
    if isinstance(value, Mapping):
        pairs = [(str(k), v) for k, v in value.items()]
    elif isinstance(value, list | tuple):
        pairs = [(field, v) for v in value]
    else:
        return []
    return list(dict.fromkeys(c for key, v in pairs for c in evidence_in(v, key)))


async def _on_remote(path: Path, commit: str, run_commit: str) -> str:
    """The full id of `commit` (7 to 40 hex digits) when it is `run_commit` or an ancestor of
    it, that is a commit on the remote. Raises ValueError."""
    if not _COMMIT.fullmatch(commit):
        raise ValueError(f"commit {commit!r} is not a commit id (7 to 40 hex digits)")
    try:
        full = (await _git(path, "rev-parse", "--verify", "-q", f"{commit}^{{commit}}")).strip()
        await _git(path, "merge-base", "--is-ancestor", full, run_commit)
    except ValueError:
        raise ValueError(f"commit {commit} is not on the remote at {run_commit[:12]}") from None
    return full


type _Hunk = tuple[int, int, int, int]  # old start, old count, new start, new count


def _hunks(diff: str) -> list[_Hunk]:
    return [
        (int(m.group(1)), int(m.group(2) or 1), int(m.group(3)), int(m.group(4) or 1))
        for m in _HUNK.finditer(diff)
    ]


def _touches(hunks: Sequence[_Hunk], first: int, last: int) -> bool:
    """Whether a hunk changes old lines `first`..`last` (an insert counts when both of its
    neighbours are in the range)."""
    return any(
        (first <= start < last) if count == 0 else (start <= last and start + count > first)
        for start, count, _, _ in hunks
    )


def _new_line(hunks: Sequence[_Hunk], line: int, *, end: bool) -> int:
    """Old line `line` in the new file: shifted by the hunks above it; a line inside a
    changed hunk takes the hunk's first (or, for `end`, last) new line."""
    shift = 0
    for start, count, new_start, new_count in hunks:
        if (count == 0 and start < line) or (count and start + count - 1 < line):
            shift += new_count - count
        elif count and start <= line:
            return new_start + (max(new_count, 1) - 1 if end else 0)
        else:
            break
    return line + shift


async def evidence_changed(
    path: Path, cited: Evidence, run_commit: str, since: str | None = None
) -> bool:
    """Whether the place a Git cite names changed between `since` (default: its commit; a
    later commit where a review read it) and `run_commit`, the code's check with no model
    (design-evidence §1.4 rule 2). A line range is checked on the old side of `git diff -U0`,
    so lines that only moved (an insert above them) are unchanged; `git log -L` is not used,
    as it takes the range in the new file. With `since`, the range is first carried from the
    cite's commit to `since` (widened over a hunk that changed it). A whole-file cite
    compares the blob; a file that is gone has changed. Raises ValueError when a commit is
    not on the remote or the cited file is not at the cited commit."""
    file = _clean(str(cited.path))
    old = await _on_remote(path, str(cited.commit), run_commit)
    base = old if since is None else await _on_remote(path, since, run_commit)

    async def blob(commit: str) -> str:
        return (await _git(path, "rev-parse", "--verify", "-q", f"{commit}:{file}")).strip()

    async def diff(a: str, b: str) -> list[_Hunk]:
        out = await _git(
            path, "diff", "--text", "--no-ext-diff", "--no-color", "--no-renames", "-U0", a, b,
            "--", file,
        )  # fmt: skip
        return _hunks(out)

    try:
        await blob(old)
    except ValueError:
        raise ValueError("the cited file is not at the cited commit") from None
    if cited.lines is None:
        try:
            return await blob(run_commit) != await blob(base)
        except ValueError:
            return True
    first, last = cited.lines
    if base != old:
        moved = await diff(old, base)
        first = max(1, _new_line(moved, first, end=False))
        last = max(first, _new_line(moved, last, end=True))
    return _touches(await diff(base, run_commit), first, last)


def _unread(cite: Evidence, reads: SourceReads | None) -> str | None:
    """Why a Git cite does not name a file that the run read at one of its sources' commits."""
    names = [n for n, r in (reads.remotes if reads else {}).items() if r == cite.remote]
    if reads is None or not names:
        return f"{cite.raw} names a source that this run did not read"
    at = [n for n in names if reads.sources[n][1].startswith(str(cite.commit))]
    if not at:
        return f"{cite.raw} is not at commit {reads.sources[names[0]][1]}"
    if all((n, cite.path) not in reads.read_paths for n in at):
        return f"{cite.raw} names a file that this run did not read"
    return None


async def check_evidence(
    changes: Sequence[Mapping[str, object]],
    reads: SourceReads | None,
    section: str,
    *,
    stored: Mapping[str, set[str]],
    binnacle_ids: Callable[[str], Awaitable[bool]] | None,
    describe: bool = False,
) -> list[DocFinding]:
    """The findings on `changes` by a run that read `reads` (None: a run with no read tools).
    Each new or changed cite (one not in `stored`, the cites of the changed block in the
    latest revision, by block id) must parse; a Git cite names a file read at a run source's
    remote and commit; a Binnacle cite a record that `binnacle_ids` finds (None: Binnacle is
    not connected); a Sextant cite is refused. An entry of `section` (Current Architecture)
    needs `evidence`, and only a run with read tools adds or changes one. With `describe`, a
    change to another section is out of the run's scope."""
    findings: list[DocFinding] = []

    def found(code: str, where: str, item: str, field: str | None, message: str) -> None:
        findings.append(
            DocFinding(code=code, section=where, item=item, field=field, message=message)
        )

    for index, change in enumerate(changes, start=1):
        where = str(change.get("section"))
        if describe and where != section:
            findings.append(
                DocFinding(
                    code="describe-scope",
                    section=str(change.get("section")),
                    item=None,
                    field=None,
                    message=f"a describe run changes only {section}",
                )
            )
            continue
        item = change.get("item")
        if change.get("action") == "delete":
            continue
        label = item.get("label") if isinstance(item, Mapping) else None
        label = label if isinstance(label, str) else f"#{index}"
        if where == section and isinstance(item, Mapping):
            if reads is None:
                found("no-sources", where, label, "evidence", _NO_SOURCES)
                continue
            values = item.get("evidence")
            if not isinstance(values, list) or not values:
                missing = "an entry from the agent cites the files that show it"
                found("evidence-missing", where, label, "evidence", missing)
                continue
        fields = (
            [(str(k), v) for k, v in item.items()]
            if isinstance(item, Mapping)
            else [(None, change.get("markdown"))]
        )
        known = stored.get(str(change.get("block_id")), set())
        for field, value in fields:
            for raw in evidence_in(value, field):
                if raw in known:  # unchanged: an answer run need not read it again
                    continue
                try:
                    cite = parse_cite(raw)
                except ValueError as exc:
                    found("evidence-form", where, label, field, str(exc))
                    continue
                if cite.kind == "sextant":
                    refused = f"{raw}: Sextant is not connected; cite the code or a doc"
                    found("evidence-sextant", where, label, field, refused)
                elif cite.kind == "binnacle":
                    if binnacle_ids is None:
                        unknown = f"{raw}: Binnacle is not connected, so the record is not checked"
                    elif not await binnacle_ids(str(cite.record_id)):
                        unknown = (
                            f"{raw} names no record that Binnacle holds; cite a record by its"
                            " global id, binnacle:<source>:<id>"
                        )
                    else:
                        continue
                    found("evidence-unknown-record", where, label, field, unknown)
                elif (why := _unread(cite, reads)) is not None:
                    found("evidence-unread", where, label, field, why)
    return findings
