"""Findings by code: a diff that weakens the repo's checks, the quote check of a reviewer finding
against the head, the merge of findings at one place, and the sync of one check's findings with
the store. The parts of a fix round that both loops share (the loop before the PR and the PR
poll): the weakened checks of a range of the clone and the record of the fix answers."""

import re
from collections import Counter
from collections.abc import Awaitable, Callable, Iterable, Mapping, Sequence
from dataclasses import replace
from fnmatch import fnmatch
from types import MappingProxyType
from typing import Literal
from uuid import UUID

from meridian.application.development.ports import (
    DECISION,
    JUDGED_BY_CHANGE,
    PROOF_COMMAND,
    RED_PROOF,
    DevelopmentStore,
    DevRunRow,
    FindingRow,
    FindingState,
    NewEvent,
    NewFinding,
)
from meridian.application.development.report import FixOutcome
from meridian.application.development.workspace import Workspaces

CONFIG_FILES: tuple[str, ...] = (
    "pyproject.toml", "ruff.toml", "setup.cfg", "tox.ini", ".coveragerc", "biome.json",
    "tsconfig.json", ".eslintrc*", "eslint.config.*", ".golangci.*", "Cargo.toml", "clippy.toml",
    ".clippy.toml", "rustfmt.toml", ".rustfmt.toml", "deny.toml", "checkstyle*.xml", "pmd*.xml",
    "spotbugs*.xml", "detekt*.y*ml", "detekt*.xml", "lint.xml", "lint-baseline.xml",
)  # fmt: skip
#: The usual folder of Gradle for the rules of a check.
_CONFIG_DIR = re.compile(r"(^|/)config/(?:checkstyle|pmd|spotbugs|detekt)/")
#: The sections with rules of the checks, for a file that also has other things.
_SECTIONS = {
    "pyproject.toml": ("tool.ruff", "tool.pytest.ini_options", "tool.coverage", "tool.mypy"),
    "Cargo.toml": ("lints", "workspace.lints"),
}
#: Each change to these files is a finding: they set the rules of the checks or of the gate's scans.
_GUARDED_DOCS = ("CLAUDE.md", "AGENTS.md", ".gitleaks.toml", ".gitleaksignore", ".semgrepignore")
_SILENCES = re.compile(
    r"@pytest\.mark\.(skip|xfail)|pytest\.(skip|xfail)\(|#\s*noqa|#\s*type:\s*ignore"
    r"|eslint-disable|@ts-(ignore|nocheck)|\b(it|test|describe)\.skip\b|@unittest\.skip"
    r"|nosemgrep|gitleaks:allow|#\s*nosec\b"
    # Go
    r"|\b(?:[tbf]|T\(\))\.Skip(?:f|Now)?\((?!\d)|//\s*nolint\b|//\s*lint:ignore\b"
    # Rust
    r"|#!?\[\s*(?:ignore|allow|expect)\b|#!?\[\s*cfg_attr\([^\]]*\b(?:ignore|allow)\b"
    # Java and Kotlin, with the build files
    r"|@(?:file:)?(?:[\w.]+\.)?(?:Disabled(?:(?:On|If|In|For)\w*)?|Ignore"
    r"|Suppress(?:Warnings|FBWarnings|Lint)?)\b"
    r"|\bNOPMD\b|\bNOSONAR\b|CHECKSTYLE:OFF|ktlint-disable|\bktlint_\w+\s*=\s*disabled"
    r"|<(?:skipTests|maven\.test\.skip|testFailureIgnore)>\s*true"
    r"|\b(?:ignore|isIgnore)Failures(?:\s*=\s*|\.set\(\s*)true"
    # Kotest, and Jest and Jasmine
    r"|\.config\([^)]*\benabled\s*=\s*false|\bx(?:test|it|should|context|describe)\("
)
_PY_TEST = re.compile(r"^\s*(?:async\s+)?def (test_\w+)")
_JS_TEST = re.compile(r"""^\s*(?:it|test)\((['"])(.+?)\1""")
_GO_TEST = re.compile(r"^func (?:\([^)]*\) )?((?:Test|Fuzz|Example|Benchmark)\w*)\(")
_GO_SUBTEST = re.compile(r"^\s*\w+\.Run\(\"(.+?)\"")
_KOTEST = re.compile(
    r"^\s*(?:(?:should|context|describe|feature|scenario|expect|given|then|Given|When|Then|And)\()?\"(.+?)\"\)?"
    r"(?:\.config\(.*\))?\s*(?:-\s*)?\{"
)
#: In Rust, Java and Kotlin, an attribute or an annotation makes the next function a test.
_TEST_MARK = re.compile(
    r"^\s*(?:#\[(?:\w+::)*(?:test|rstest|test_case|wasm_bindgen_test|quickcheck)\b"
    r"|@(?:[\w.]+\.)?(?:Test|ParameterizedTest|RepeatedTest|TestFactory|TestTemplate|Property(?!\(\s*name\b))\b)"
)
_FUNCTION = re.compile(
    r"^\s*(?:(?:@[\w.]+(?:\((?:\"[^\"]*\"|[^()\"])*\))?|#\[[^\]]*\])\s*)*(?:pub\([^)]*\)\s+)?"
    r"(?:[\w<>\[\]?,.]+\s+)+(`[^`]+`|\w+)\s*(?:<[^>]*>)?\s*\("
)
_TEST_FILE = re.compile(
    r"(^|/)(test_[^/]*\.py|[^/]*_test\.py|[^/]*\.(test|spec)\.[mc]?[jt]sx?"
    r"|[^/]*Tests?\.(java|kt)|[^/]*[a-z0-9]IT\.(java|kt)|[^/]*_test\.go|[^/]*_spec\.rb"
    r"|tests\.rs|[^/]*_tests?\.rs)$"
)
_TEST_DIRS = frozenset(
    {"tests", "__tests__", "test", "spec", "__snapshots__", "testdata", "testFixtures"}
)
#: A source set of Gradle: `src/integrationTest/java`, `src/commonTest/kotlin`.
_TEST_SET = re.compile(r"(^|/)src/\w*[a-z]Test/(?:java|kotlin|groovy|scala|resources)/")
_DIFF_FILE = re.compile(r"^diff --git a/.* b/(.+)$", re.MULTILINE)
_HUNK = re.compile(r"^@@ -(\d+)(?:,\d+)? \+(\d+)(?:,\d+)? @@")
_Side = Literal["base", "head"]
#: A finding of code in these states is known: a later check never raises it again.
KNOWN: frozenset[FindingState] = frozenset({"open", "disputed"})
#: The reviewer answered the dispute of these: a later check never raises them again either.
_ANSWERED: frozenset[FindingState] = frozenset({"dispute_accepted", "dispute_rejected"})
LIVE = KNOWN | _ANSWERED
#: The end of the text of a finding that its check did not test again.
_NOT_TRIED = re.compile(r"\nNot tried again: [^\n]*\Z")


def is_config(path: str) -> bool:
    name = path.rsplit("/", 1)[-1]
    return bool(_CONFIG_DIR.search(path)) or any(fnmatch(name, p) for p in CONFIG_FILES)


def is_test(path: str) -> bool:
    if _TEST_FILE.search(path) or _TEST_SET.search(path):
        return True
    return any(f in _TEST_DIRS for f in path.split("/")[:-1])


def _tests(
    path: str, lines: Iterable[tuple[str, int, str]], sign: str
) -> tuple[dict[int, str], list[tuple[int, str]]]:
    """In the added or the removed lines: the names of the tests by the number of their line, and
    the marks of a test whose function is not in these lines."""
    found: dict[int, str] = {}
    loose: list[tuple[int, str]] = []
    test_file = is_test(path)
    marks = test_file or path.endswith(".rs")  # Rust has tests in the code files
    mark: tuple[int, str] | None = None  # of a function that did not come yet
    first: tuple[int, str] | None = None  # the function before the first mark of the block
    seen, last = False, 0  # a mark in the block; the line before

    def end() -> None:
        if mark and first:  # git can start a block at the function, and end it at the next mark
            found[first[0]] = first[1]
        elif mark:
            loose.append(mark)

    for n, text in ((n, text) for s, n, text in lines if s == sign):
        if n != last + 1:
            end()
            mark = first = None
            seen = False
        last = n
        if marks:
            if _TEST_MARK.match(text):
                mark, seen = mark or (n, text), True
            if (mark or not (seen or first)) and (m := _FUNCTION.match(text)):
                name = m[1].strip("`")
                if mark:
                    found[n], mark = name, None
                    continue
                first = n, name
        if test_file and (name := _named_test(path, text)):
            found[n] = name
    end()
    return found, loose


def _named_test(path: str, text: str) -> str | None:
    if m := _PY_TEST.match(text) or _GO_TEST.match(text):
        return m[1]
    if m := _JS_TEST.match(text):
        return m[2]
    form = _GO_SUBTEST if path.endswith(".go") else _KOTEST if path.endswith(".kt") else None
    return m[1] if form and (m := form.match(text)) else None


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


def weakened_checks(diff: str, text_at: Mapping[tuple[_Side, str], str]) -> list[NewFinding]:
    files = parse_diff(diff)
    added_tests = {name for path, _, ls in files for name in _tests(path, ls, "+")[0].values()}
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
        gone, unmarked = _tests(path, ls, "-")
        if len(unmarked) > len(_tests(path, ls, "+")[1]):
            n, text = unmarked[0]
            add(path, f"a test in {path} no longer runs: its mark is removed", n, text.strip())
        for sign, n, text in ls:
            if is_config(path):
                side: _Side = "head" if sign == "+" else "base"
                rules = _SECTIONS.get(base)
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
            elif sign == "+" and (m := _SILENCES.search(text)):
                add(path, f'a new "{m[0].strip()}" silences a check at {path}:{n}', n, text.strip())
            elif sign == "-" and (name := gone.get(n)) and name not in added_tests:
                add(path, f"the test {name} is deleted from {path}", n, text.strip())
    return found


def check_quotes(
    findings: Sequence[NewFinding], line_at: Callable[[str, int], str | None]
) -> tuple[list[NewFinding], list[tuple[NewFinding, str]]]:
    kept: list[NewFinding] = []
    dropped: list[tuple[NewFinding, str]] = []
    for f in findings:
        if f.path is None or f.line is None:
            kept.append(f)
        elif (text := line_at(f.path, f.line)) is None:
            dropped.append((f, f"{f.path}:{f.line} is not a line at the head"))
        elif f.quote is not None and f.quote.strip() != text.strip():
            dropped.append((f, f"the quote does not match {f.path}:{f.line}"))
        else:
            kept.append(f)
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
            out[key] = take_proof(replace(first, why=why), [f])
    return list(out.values())


async def lines_at(
    workspaces: Workspaces, run: DevRunRow, findings: Sequence[NewFinding], head: str
) -> Callable[[str, int], str | None]:
    """`line_at` for the quote check: the files of `findings` read at `head` first."""
    texts: dict[str, list[str]] = {}
    for path in {f.path for f in findings if f.path}:
        if (text := await workspaces.text_at(run, head, path)) is not None:
            lines = text.split("\n")
            texts[path] = lines[:-1] if lines[-1] == "" else lines

    def line_at(path: str, n: int) -> str | None:
        lines = texts.get(path, [])
        return lines[n - 1] if 0 < n <= len(lines) else None

    return line_at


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
    for row in added[len(kept) :]:
        await store.set_finding(row.id, "dropped")
    return added


def finding_key(f: NewFinding | FindingRow) -> tuple[object, ...]:
    """A finding of code on a later head: its line moves, its quote (or first line) stays.
    One of the red proof step is the test's: its command and its exit code can change."""
    if f.source in (RED_PROOF, PROOF_COMMAND):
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
    a known one is not added again. One of the gate, and with `refresh` each one, takes the check's
    new text and detail, also when it is `disputed`: a round works on the last command and its
    output, and a job red again on a later head shows its new log. With `settled`, a `disputed`
    one that the check no longer gives is fixed too: the check itself answered the dispute (a job
    that is green after a re-run). One whose dispute was answered keeps its text and is not added
    again; a rejected one that the check no longer gives is fixed. With `closing`, the ids to fix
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
            detail = {x: v for x, v in f.detail.items() if x != "not_tried"}
            f = replace(f, scenario=_NOT_TRIED.sub("", f.scenario), detail=detail)
            await store.set_finding_detail(f.id, f.scenario, f.detail)
        n = now.get(k)
        if n is None:
            if f.state == "dispute_accepted" or f.state == "disputed" and not settled:
                continue
            if closing is None:
                await store.set_finding(f.id, "fixed", closed_sha=head)
            else:
                closing.append(f.id)
        # a log still missing after its one re-read stays as it is (no re-read loop)
        elif (
            (refresh or f.source.startswith("gate:"))
            and f.state in KNOWN
            and (n.scenario, dict(n.detail)) != (f.scenario, dict(f.detail))
            and not (f.detail.get("retried") and n.detail.get("log") == f.detail.get("log"))
        ):
            await store.set_finding_detail(f.id, n.scenario, n.detail)
    known = {k for k, _ in live}
    new = [f for k, f in keyed(found) if k not in known]
    if new:
        await store.add_findings(run_id, new, round=round, sha=head, actor=actor, stage=stage)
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


async def record_answers(
    store: DevelopmentStore, run_id: UUID, outcome: FixOutcome, todo: Sequence[FindingRow],
    head: str, *, actor: str, round: int, clean: Callable[[str], str],
    answer: Callable[[FindingRow, str], Awaitable[tuple[bool, str, str]]] | None,
) -> set[UUID]:  # fmt: skip
    """The events of the fix answers of `todo`. A dispute of a reviewer or lens finding, of one in
    `JUDGED_BY_CHANGE` or of a decision finding gets `answer` (accepted, reason, the reviewer's
    actor); a dispute of another finding of code or of an owner's note, or any dispute with no
    `answer`, goes to the owner (`disputed`). Returns the fixed ids."""
    rows, fixed = {f.id: f for f in todo}, set[UUID]()
    for fid, (action, said) in outcome.answers.items():
        if (f := rows.get(fid)) is None:
            continue
        text = clean(said)
        detail: dict[str, object] = {"finding": str(fid), "round": round}
        if action == "fixed":
            fixed.add(fid)
            await store.add_event(run_id, NewEvent(actor, "fix", head, detail | {"commit": text}))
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
