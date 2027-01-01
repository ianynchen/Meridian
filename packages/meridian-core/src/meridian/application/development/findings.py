"""Findings by code: a diff that weakens the repo's checks, the quote check of a reviewer finding
against the head, the merge of findings at one place, and the sync of one check's findings with
the store. The parts of a fix round that both loops share (the loop before the PR and the PR
poll): the weakened checks of a range of the clone and the record of the fix answers."""

import re
from collections import Counter
from collections.abc import Awaitable, Callable, Iterable, Mapping, Sequence
from dataclasses import replace
from types import MappingProxyType
from typing import Literal
from uuid import UUID

from meridian.application.development.integration import Taker
from meridian.application.development.languages import (
    check_sections,
    is_config,
    is_test,
    sets_check,
    silence,
    tests_in,
)
from meridian.application.development.outside_metrics import outside_counted
from meridian.application.development.ports import (
    DECISION,
    EARLIER_TEST,
    JUDGED_BY_CHANGE,
    PROOF_COMMAND,
    RED_PROOF,
    SCENARIO_BREAK,
    SCENARIO_TEST,
    DevelopmentStore,
    DevRunRow,
    FindingRow,
    FindingState,
    NewEvent,
    NewFinding,
    Severity,
)
from meridian.application.development.report import FixOutcome
from meridian.application.development.workspace import Workspaces

#: Each change to these files is a finding: they set the rules of the checks or of the gate's scans.
_GUARDED_DOCS = ("CLAUDE.md", "AGENTS.md", ".gitleaks.toml", ".gitleaksignore", ".semgrepignore")
_DIFF_FILE = re.compile(r"^diff --git a/.* b/(.+)$", re.MULTILINE)
_HUNK = re.compile(r"^@@ -(\d+)(?:,\d+)? \+(\d+)(?:,\d+)? @@")
_Side = Literal["base", "head"]
#: The lines of each file at the head; a path that is no file there is not in it.
FileLines = Mapping[str, Sequence[str]]
#: The most severe one first.
RANK: Mapping[Severity, int] = {"important": 0, "nit": 1, "pre_existing": 2}
#: A finding of code in these states is known: a later check never raises it again.
KNOWN: frozenset[FindingState] = frozenset({"open", "disputed"})
#: The reviewer answered the dispute of these: a later check never raises them again either.
_ANSWERED: frozenset[FindingState] = frozenset({"dispute_accepted", "dispute_rejected"})
LIVE = KNOWN | _ANSWERED
#: What an agent wrote in the detail of a finding that it gave to the other one.
_HANDED = ("taker", "handed_over")
#: The end of the text of a finding that its check did not test again.
_NOT_TRIED = re.compile(r"\nNot tried again: [^\n]*\Z")


def is_outside(f: NewFinding | FindingRow) -> bool:
    """A problem outside the task: it is not work of an agent and no part of the pull request."""
    return f.severity == "pre_existing"


def _count_outside(new: Iterable[NewFinding]) -> None:
    """Count the stored findings that are problems outside the task."""
    for f in new:
        if is_outside(f):
            outside_counted("reported", f.source)


def parse_diff(diff: str) -> list[tuple[str, bool, list[tuple[str, int, str]]]]:
    """(path, deleted, [(sign, line number, text)]) for each file of the diff."""
    files: list[tuple[str, bool, list[tuple[str, int, str]]]] = []
    old = new = 0
    in_hunk = False
    for raw in diff.split("\n"):  # not splitlines(): a form feed in a line is no new line
        if raw.startswith("diff --git "):
            files.append((raw.rsplit(" b/", 1)[-1], False, []))
            in_hunk = False
        elif not files:
            continue
        elif raw.startswith("deleted file mode"):
            files[-1] = (files[-1][0], True, files[-1][2])
        elif m := _HUNK.match(raw):
            old, new, in_hunk = int(m[1]), int(m[2]), True
        elif in_hunk and raw[:1] == "-":
            files[-1][2].append(("-", old, raw[1:]))
            old += 1
        elif in_hunk and raw[:1] == "+":
            files[-1][2].append(("+", new, raw[1:]))
            new += 1
    return files


def _section(text: str, line: int) -> str:
    name = ""
    for t in text.split("\n")[:line]:
        if m := re.match(r"^\s*\[+([^\]]+)\]+", t):
            name = m[1].strip()
    return name


def _lines(changes: Iterable[tuple[str, int, str]], sign: str) -> list[tuple[int, str]]:
    return [(n, text) for s, n, text in changes if s == sign]


def weakened_checks(diff: str, text_at: Mapping[tuple[_Side, str], str]) -> list[NewFinding]:
    files = parse_diff(diff)
    added_tests = {
        name for path, _, ls in files for name in tests_in(path, _lines(ls, "+"))[0].values()
    }
    found: list[NewFinding] = []

    def add(path: str, scenario: str, line: int | None = None, quote: str | None = None) -> None:
        found.append(
            NewFinding("weakened-check", "important", scenario, path=path, line=line, quote=quote)
        )

    for path, deleted, ls in files:
        base = path.rsplit("/", 1)[-1]
        if ".github/workflows/" in f"/{path}" or base in _GUARDED_DOCS:
            if ls:
                s, n, t = ls[0]
                add(
                    path,
                    f"a change to {path} edits a file that sets the rules of the checks",
                    n if s == "+" else None,
                    t.strip() if s == "+" else None,
                )
            continue
        if deleted and is_test(path):
            add(path, f"the test file {path} is deleted")
            continue
        gone, unmarked = tests_in(path, _lines(ls, "-"))
        if len(unmarked) > len(tests_in(path, _lines(ls, "+"))[1]):
            n, text = unmarked[0]
            add(path, f"a test in {path} no longer runs: its mark is removed", n, text.strip())
        for sign, n, text in ls:
            if is_config(path):
                if not sets_check(path, text):
                    continue
                side: _Side = "head" if sign == "+" else "base"
                rules = check_sections(path)
                sec = _section(text_at.get((side, path), ""), n) if rules else ""
                if rules and not any(sec == p or sec.startswith(p + ".") for p in rules):
                    continue
                where = f" in [{sec}]" if sec else ""
                add(
                    path,
                    f"a {'new' if sign == '+' else 'removed'} line in {path}{where} changes a check at {path}:{n}",
                    n,
                    text.strip(),
                )
            elif sign == "+" and (silenced := silence(path, text)):
                add(path, f'a new "{silenced}" silences a check at {path}:{n}', n, text.strip())
            elif sign == "-" and (name := gone.get(n)) and name not in added_tests:
                add(path, f"the test {name} is deleted from {path}", n, text.strip())
    return found


def _line(lines: Sequence[str], n: int) -> str | None:
    return lines[n - 1] if 0 < n <= len(lines) else None


def _quoted_line(lines: Sequence[str], quote: str | None) -> int | None:
    """The number of the one line whose text is `quote`; None when no line or more lines have it."""
    if quote is None or not (wanted := quote.strip()):
        return None
    found = [n for n, text in enumerate(lines, 1) if text.strip() == wanted]
    return found[0] if len(found) == 1 else None


def check_quotes(
    findings: Sequence[NewFinding], lines: FileLines
) -> tuple[list[NewFinding], list[tuple[NewFinding, str]]]:
    """The findings whose quote is a line at the head, and the others with the reason. A model
    counts lines badly: a wrong number becomes that of the one line that has the quote."""
    kept: list[NewFinding] = []
    dropped: list[tuple[NewFinding, str]] = []
    for f in findings:
        if f.path is None or f.line is None:
            kept.append(f)
            continue
        file = lines.get(f.path, ())
        text = _line(file, f.line)
        if text is not None and (f.quote is None or f.quote.strip() == text.strip()):
            kept.append(f)
        elif (n := _quoted_line(file, f.quote)) is not None:
            kept.append(replace(f, line=n))
        elif text is None:
            dropped.append((f, f"{f.path}:{f.line} is not a line at the head"))
        else:
            dropped.append((f, f"the quote does not match {f.path}:{f.line}"))
    return kept, dropped


def take_proof(kept: NewFinding, others: Iterable[NewFinding]) -> NewFinding:
    """`kept`, with the proof of the first proven one of its duplicates when it has none."""
    if "proof" in kept.detail:
        return kept
    proof = next((f.detail["proof"] for f in others if "proof" in f.detail), None)
    if proof is None:
        return kept
    detail = {k: v for k, v in kept.detail.items() if k != "proof_refused"}
    return replace(kept, detail={**detail, "proof": proof})


def merge_same(findings: Sequence[NewFinding]) -> list[NewFinding]:
    """One finding for each line and kind of source: the most severe one, or the first of equal
    ones, with the `why` of each."""
    out: dict[tuple[str | None, int | None, str], NewFinding] = {}
    for f in findings:
        if f.path is None or f.line is None:
            out[(None, len(out), "")] = f  # no place: never merged
            continue
        key = (f.path, f.line, f.source.split(":")[0])
        if (first := out.get(key)) is None:
            out[key] = f
        else:
            why = "\n".join(x for x in (first.why, f.why) if x)
            kept, other = (f, first) if RANK[f.severity] < RANK[first.severity] else (first, f)
            out[key] = take_proof(replace(kept, why=why), [other])
    return list(out.values())


async def lines_at(
    workspaces: Workspaces, run: DevRunRow, findings: Sequence[NewFinding], head: str
) -> FileLines:
    """The files of `findings` at `head`, for the quote check."""
    texts: dict[str, list[str]] = {}
    for path in {f.path for f in findings if f.path}:
        if (text := await workspaces.text_at(run, head, path)) is not None:
            lines = text.split("\n")
            texts[path] = lines[:-1] if lines[-1] == "" else lines
    return texts


async def add_reviewer_findings(
    store: DevelopmentStore, run_id: UUID, kept: Sequence[NewFinding],
    dropped: Sequence[tuple[NewFinding, str]], *, head: str, round: int, actor: str,
    clean: Callable[[str], str], stage: Literal["pre_pr", "pr"],
) -> list[FindingRow]:  # fmt: skip
    """The reviewer's findings, cleaned; a dropped one is stored `dropped` with its reason.
    Returns the rows, kept ones first."""
    # a dropped finding's place is the agent's text, not a line of the clone
    rows = [
        *kept,
        *(
            replace(
                f, path=f.path and clean(f.path), quote=f.quote and clean(f.quote),
                detail={**f.detail, "dropped": clean(why)},
            )
            for f, why in dropped
        ),
    ]  # fmt: skip
    rows = [replace(f, scenario=clean(f.scenario), why=clean(f.why)) for f in rows]
    added = await store.add_findings(run_id, rows, round=round, sha=head, actor=actor, stage=stage)
    _count_outside(kept)
    for row in added[len(kept) :]:
        await store.set_finding(row.id, "dropped")
    return added


def finding_key(f: NewFinding | FindingRow) -> tuple[object, ...]:
    """A finding of code on a later head: its line moves, its quote (or first line) stays.
    One of the red proof step or of a system test is the test's: its command and its exit code can
    change. One of a break is the scenario's, which can get another break. One of an earlier test is
    that of its scenario too: the owner can answer, and the test can move."""
    if f.source == EARLIER_TEST:
        return (f.source, f.detail.get("document_id"), f.detail.get("scenario"))
    if f.source in (RED_PROOF, PROOF_COMMAND, SCENARIO_TEST, SCENARIO_BREAK):
        return (f.source, f.path, f.detail.get("scenario"), f.detail.get("name"))
    return (f.source, f.path, f.quote or f.scenario.split("\n", 1)[0])


def keyed[F: (NewFinding, FindingRow)](
    findings: Sequence[F],
) -> list[tuple[tuple[object, ...], F]]:
    """Each finding with its key and its count among equal keys: two equal lines in one file
    (two `# noqa` lines) are two findings, and a moved line still keeps its finding."""
    seen: Counter[tuple[object, ...]] = Counter()
    out: list[tuple[tuple[object, ...], F]] = []
    for f in findings:
        key: tuple[object, ...] = finding_key(f)
        seen[key] += 1
        out.append(((*key, seen[key]), f))
    return out


async def sync_findings(
    store: DevelopmentStore, run_id: UUID, found: Sequence[NewFinding],
    own: Callable[[str], bool], *, head: str, round: int, stage: Literal["pre_pr", "pr"],
    actor: str = "meridian", refresh: bool = False, settled: bool = False,
    closing: list[UUID] | None = None, keep: Mapping[UUID, str] = MappingProxyType({}),
) -> tuple[list[NewFinding], set[UUID]]:  # fmt: skip
    """The findings of one check of code: an open one that the check no longer gives is fixed;
    a known one is not added again. One of the gate or of an earlier test, and with `refresh` each one, takes the check's
    new text and detail, also when it is `disputed`: a round works on the last command and its
    output, and a job red again on a later head shows its new log. With `settled`, a `disputed`
    one that the check no longer gives is fixed too: the check itself answered the dispute (a job
    that is green after a re-run). One whose dispute was answered keeps its text and is not added
    again; a rejected one that the check no longer gives is fixed. A `disputed` one of an earlier test
    is open again when the check gives it as `refused`. With `closing`, the ids to fix
    go there and the caller fixes them. One in `keep` was not tested, for the reason there: it
    keeps its state, its text says so, and `detail.not_tried` starts no round after the PR. Returns
    the new ones and the ids of the rows it read, without those in `keep`."""
    rows = [f for f in await store.findings(run_id) if own(f.source)]
    now = dict(keyed(found))
    live = keyed([f for f in rows if f.state in LIVE])
    for k, f in live:
        if why := keep.get(f.id):
            text = f"{_NOT_TRIED.sub('', f.scenario)}\nNot tried again: {why}"
            await store.set_finding_detail(f.id, text, {**f.detail, "not_tried": why})
            continue
        if "not_tried" in f.detail:  # it was tested now
            tried = {x: v for x, v in f.detail.items() if x != "not_tried"}
            f = replace(f, scenario=_NOT_TRIED.sub("", f.scenario), detail=tried)
            await store.set_finding_detail(f.id, f.scenario, f.detail)
        n = now.get(k)
        detail = {x: f.detail[x] for x in _HANDED if x in f.detail} | dict(n.detail if n else {})
        if n is None:
            if f.state == "dispute_accepted" or f.state == "disputed" and not settled:
                continue
            if closing is None:
                await store.set_finding(f.id, "fixed", closed_sha=head)
            else:
                closing.append(f.id)
        # a log still missing after its one re-read stays as it is (no re-read loop)
        elif (
            (refresh or f.source == EARLIER_TEST or f.source.startswith("gate:"))
            and f.state in KNOWN
            and (n.scenario, detail) != (f.scenario, dict(f.detail))
            and not (f.detail.get("retried") and n.detail.get("log") == f.detail.get("log"))
        ):
            await store.set_finding_detail(f.id, n.scenario, detail)
        if (  # the owner answered: a dispute from before the answer keeps no round away
            n is not None and f.source == EARLIER_TEST and f.state == "disputed"
            and n.detail.get("refused")
        ):  # fmt: skip
            await store.set_finding(f.id, "open")
    known = {k for k, _ in live}
    new = [f for k, f in keyed(found) if k not in known]
    if new:
        await store.add_findings(run_id, new, round=round, sha=head, actor=actor, stage=stage)
        _count_outside(new)
    return new, {f.id for f in rows} - keep.keys()


async def weakened_findings(
    workspaces: Workspaces, run: DevRunRow, since: str, head: str
) -> list[NewFinding]:
    """The weakened checks of `since..head` in the clone of `run`."""
    diff = await workspaces.diff0(run, since, head)
    text_at: dict[tuple[_Side, str], str] = {}
    for path in _DIFF_FILE.findall(diff):
        if is_config(path):
            text_at[("base", path)] = await workspaces.text_at(run, since, path) or ""
            text_at[("head", path)] = await workspaces.text_at(run, head, path) or ""
    return weakened_checks(diff, text_at)


async def end_hand_over(store: DevelopmentStore, f: FindingRow) -> None:
    """The agent that got the finding says that it is fixed. When the check is red again, the usual
    rules say who takes it; `handed_over` stays, so no agent gives it away a second time."""
    if "taker" in f.detail:
        detail = {k: v for k, v in f.detail.items() if k != "taker"}
        await store.set_finding_detail(f.id, f.scenario, detail)


async def record_answers(
    store: DevelopmentStore, run_id: UUID, outcome: FixOutcome, todo: Sequence[FindingRow],
    head: str, *, actor: str, round: int, clean: Callable[[str], str],
    answer: Callable[[FindingRow, str], Awaitable[tuple[bool, str, str]]] | None,
    other: Taker | None = None, hand_back: bool = True,
) -> set[UUID]:  # fmt: skip
    """The events of the fix answers of `todo`. A dispute of a reviewer or lens finding, of one in
    `JUDGED_BY_CHANGE` or of a decision finding gets `answer` (accepted, reason, the reviewer's
    actor); a dispute of another finding of code or of an owner's note, or any dispute with no
    `answer`, goes to the owner (`disputed`). A finding for the `other` agent of an integration run
    stays open, with the reason, and belongs to that agent until it answers `fixed`. Without
    `hand_back`, the caller ends the hand-overs of the fixed ones. Returns the fixed ids."""
    rows, fixed = {f.id: f for f in todo}, set[UUID]()
    for fid, (action, said) in outcome.answers.items():
        if (f := rows.get(fid)) is None:
            continue
        text = clean(said)
        detail: dict[str, object] = {"finding": str(fid), "round": round}
        if action == "fixed":
            fixed.add(fid)
            if hand_back:
                await end_hand_over(store, f)
            await store.add_event(run_id, NewEvent(actor, "fix", head, detail | {"commit": text}))
            continue
        if action == "other_agent":
            handed = {"taker": other, "handed_over": text}
            await store.set_finding_detail(fid, f.scenario, {**f.detail, **handed})
            continue
        await store.add_event(run_id, NewEvent(actor, "dispute", head, detail | {"evidence": text}))
        judged = f.source in JUDGED_BY_CHANGE or f.source in ("reviewer", DECISION)
        answered = judged or f.source.startswith("reviewer:")
        if not answered or answer is None:
            await store.set_finding(fid, "disputed", dispute=text)
            continue
        accepted, reason, reviewer = await answer(f, text)
        reason = clean(reason)
        state: FindingState = "dispute_accepted" if accepted else "dispute_rejected"
        await store.set_finding(fid, state, dispute=text, answer=reason)
        said_back = detail | {"accepted": accepted, "reason": reason}
        await store.add_event(run_id, NewEvent(reviewer, "dispute_answer", head, said_back))
    return fixed
