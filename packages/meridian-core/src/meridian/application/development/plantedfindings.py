"""The findings of the planted bugs (MERIDIAN-240), from the bugs that a tool tried: their texts,
their limit for one file, and what the step did not try again (pure)."""

from collections import Counter
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from typing import Literal
from uuid import UUID

from meridian.application.development.findings import LIVE, keyed
from meridian.application.development.ports import (
    PLANTED_BUG,
    FindingRow,
    FindingState,
    NewFinding,
    Severity,
)
from meridian.application.development.report import clean

type Result = Literal["caught", "not_caught", "no_test"]
#: The changed code files: the text of each added line, with no space around it, by its number.
type Lines = Mapping[str, Mapping[int, str]]

#: A finding in these states waits for an answer: only a line that was tried can close it.
UNSETTLED: frozenset[FindingState] = frozenset({"open", "disputed", "dispute_rejected"})
#: `finding_key` knows the finding of a file by this line.
_NO_TEST = "No test runs some changed lines of this file."
_ASK = (
    "Add or correct a test that fails with this change. If the change makes no difference that"
    " matters, dispute this and say why."
)
_ASK_FILE = "Add a test that runs these lines and checks what they do, or dispute this and say why."


@dataclass(frozen=True)
class Bug:
    """One planted bug, as a tool reports it: `path` from the root of the clone, `line` from 1 at
    the head. `change` is the start of a sentence in Markdown that the adapter keeps short, for example
    "`a <= b` was changed to `a < b`"; the finding goes on with ", and no test failed.". `last`: the
    last line that it changes, when that is not `line`."""

    path: str
    line: int
    change: str
    result: Result
    last: int | None = None

    def covers(self, line: int) -> bool:
        return self.line <= line <= (self.last or self.line)


def planted_findings(
    bugs: Sequence[Bug], lines: Lines, severity: Severity, hide: Sequence[str]
) -> list[NewFinding]:
    """One for each line with a bug that no test caught, and one for each file with lines that no
    test runs: that one first, because it says the most."""

    def shown(text: str) -> str:
        # the database refuses a NUL and a half surrogate, which JSON can hold
        text = text.replace("\0", "").encode("utf-8", "replace").decode()
        return clean(text, hide, limit=None, prose=True)

    found = []
    for path, texts in lines.items():
        own = [b for b in bugs if b.path == path]
        if unrun := {b.line for b in own if b.result == "no_test"}:
            text = f"{_NO_TEST}\nLines: {_ranges(unrun)}. {_ASK_FILE}"
            found.append(NewFinding(PLANTED_BUG, severity, text, path=path))
        changes: dict[int, dict[str, None]] = {}
        for b in own:
            if b.result == "not_caught":
                text = f"{shown(b.change)}, and no test failed."
                changes.setdefault(b.line, {})[text] = None
        found += [
            NewFinding(
                PLANTED_BUG, severity, " ".join([*changes[n], _ASK]), path=path, line=n,
                quote=texts[n],
            )
            for n in sorted(changes)
        ]  # fmt: skip
    return found


def _ranges(lines: Iterable[int]) -> str:
    """ "12, 14-20" """
    return ", ".join(str(a) if a == b else f"{a}-{b}" for a, b in blocks(lines))


def blocks(lines: Iterable[int]) -> list[tuple[int, int]]:
    """The first and the last line of each group of lines with no line between them."""
    out: list[tuple[int, int]] = []
    for n in sorted(lines):
        if out and out[-1][1] == n - 1:
            out[-1] = (out[-1][0], n)
        else:
            out.append((n, n))
    return out


@dataclass(frozen=True)
class Limited:
    """`shown`: the number for the note, without those whose dispute was accepted; `hidden`: the
    findings over the limit; `again`: the known rows that `findings` has."""

    findings: list[NewFinding]
    shown: int
    hidden: int
    again: frozenset[UUID]


def limited(found: Sequence[NewFinding], known: Sequence[FindingRow], most: int) -> Limited:
    """At most `most` findings for one file in the whole run. A known one is always kept."""
    rows = dict(keyed([f for f in known if f.state in LIVE]))  # as `sync_findings` knows them
    used = Counter(f.path for f in known if f.state != "dropped")
    kept, again, hidden, accepted = [], set[UUID](), 0, 0
    for key, f in keyed(found):
        if row := rows.get(key):
            again.add(row.id)
            accepted += row.state == "dispute_accepted"
        elif used[f.path] >= most:
            hidden += 1
            continue
        else:
            used[f.path] += 1
        kept.append(f)
    return Limited(kept, len(kept) - accepted, hidden, frozenset(again))


def untried_line(
    f: FindingRow, texts: Mapping[int, str], bugs: Sequence[Bug], *, cut: str | None,
    left_out: Mapping[tuple[str, int], str],
) -> str | None:  # fmt: skip
    """Why the line of `f`, which the step does not give again, was not tried; None when a test
    caught each bug on it, or when it is gone. `texts`: the changed lines of its file;
    `cut`: what stopped the tool before its last bug; `left_out`: as in `Tried`."""
    if f.quote is None:  # the finding of a file
        # of a line that is not in the change now, nothing is left to try
        return (
            next((why for n in texts if (why := left_out.get((f.path or "", n)))), cut)
            if texts
            else None
        )
    quote = f.quote.strip()
    lines = [n for n, text in texts.items() if text == quote]
    tried = not lines
    for n in lines:  # equal lines: each of them
        if why := left_out.get((f.path or "", n)):
            return why
        own = [b for b in bugs if b.path == f.path and b.covers(n)]
        if any(b.result == "no_test" and b.line == n for b in own):
            return "no test runs this line"
        if cut and not own:
            return cut
        tried |= bool(own)
    # one result is enough: an equal line can be where the tool plants nothing, as in a test
    return None if tried else "the tool planted no bug on this line"
