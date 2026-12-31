"""The PR review (MERIDIAN-174, "One review"): the lenses and the check against the decisions at
the same time, the code check of the lens findings, the verifier, and the store. Its parts with no
side effects come first: which lenses run, where the diff changed, what the verifier's result does
to the findings, the PR text for a prompt. Each end, also a failure, puts the run back in
`pr_open`."""

import asyncio
import json
import logging
import re
from collections import Counter
from collections.abc import Awaitable, Callable, Mapping, Sequence
from dataclasses import replace
from typing import get_args

from meridian.application.development.coding import CodingRun, Job, first_line
from meridian.application.development.decisionstep import NO_ANSWER, DecisionStep
from meridian.application.development.findings import (
    add_reviewer_findings,
    check_quotes,
    lines_at,
    take_proof,
)
from meridian.application.development.integration import at_head
from meridian.application.development.ports import (
    CodeHost,
    DevelopmentDocuments,
    DevelopmentStore,
    DevRunRow,
    NewEvent,
    NewFinding,
    PullText,
    Severity,
)
from meridian.application.development.prstep import PrStep, Stop
from meridian.application.development.readiness import repo_path
from meridian.application.development.report import clean
from meridian.application.development.review import (
    LENSES,
    LensReview,
    Reviewer,
    VerifyEntry,
)
from meridian.application.development.reviewers import make_reviewer
from meridian.application.development.reviewsession import ReviewFailed
from meridian.application.development.verdict import MARK
from meridian.application.ports import RepoRow
from meridian.domain.docmodel import Declaration

logger = logging.getLogger(__name__)

PR_TEXT_CHARS = 20000
# `publish.harmless` puts U+200B after `<`; such a tag still ends the block for a model
_TAG = re.compile("<\u200b?/?untrusted_pull_request_text>", re.IGNORECASE)

# Lowercase substrings, wide on purpose: a false pick costs one lens session.
SECURITY_INPUT = (
    "pickle", "yaml.load", "deserializ", "argparse", "request.body", "request.form",
    "request.json", "formdata", "multipart", "upload", "req.body", "req.query", "req.params",
    "requestbody", "requestparam", "json.parse", "objectinputstream",
)  # fmt: skip
SECURITY_AUTH = ("auth", "login", "password", "permission", "session", "cookie", "jwt", "oauth")
SECURITY_SECRETS = ("secret", "token", "credential", "api_key", "apikey", "private_key")
SECURITY_SUBPROCESS = (
    "subprocess", "popen", "os.system", "exec(", "shell=", "child_process", "processbuilder",
    "spawn(", "execsync", "eval(",
)  # fmt: skip
SECURITY_FILES = (
    "open(", "path(", "os.path", "shutil", "path.of(", "paths.get(", "files.", "file(", "fs.",
    "path.join", "readfile", "writefile",
)  # fmt: skip
SECURITY_SQL = ("select", "insert", "update", "delete", "execute(", "cursor", ".sql")
DATA_PATHS = (
    "migration", "alembic/", "schema", ".sql", "prisma", "models.py", "models/", "entity",
    "entities",
)  # fmt: skip
CONCURRENCY_LINES = (
    "async", "await", "asyncio", "threading", "thread", "lock", "semaphore",
    "multiprocessing", "concurrent", "executor", "synchronized", "go func",
    "promise.all", "settimeout", "celery", "@shared_task", "cron", "setinterval",
    "completablefuture", "volatile", "atomic", "@scheduled", "@async", "taskgroup", "create_task",
)  # fmt: skip
_SECURITY = (
    SECURITY_INPUT + SECURITY_AUTH + SECURITY_SECRETS + SECURITY_SUBPROCESS + SECURITY_FILES
    + SECURITY_SQL
)  # fmt: skip


def _hits(texts: Sequence[str], patterns: Sequence[str]) -> bool:
    lowered = [t.lower() for t in texts]
    return any(p in t for t in lowered for p in patterns)


def pick_lenses(paths: Sequence[str], lines: Sequence[str], builds: Mapping[str, str]) -> list[str]:
    """The lenses that run, in `LENSES` order. `builds` maps an item id to its section id."""
    sections = set(builds.values())
    texts = [*paths, *lines]
    on = {
        "correctness": True,
        "spec": True,
        "security": "contract-details" in sections or _hits(texts, _SECURITY),
        "data": "data-model" in sections or _hits(paths, DATA_PATHS),
        "concurrency": _hits(lines, CONCURRENCY_LINES),
    }
    return [lens for lens in LENSES if on[lens]]


_HUNK = re.compile(r"^@@ -\d+(?:,\d+)? \+(\d+)(?:,(\d+))? @@")


def hunks(diff0: str) -> dict[str, list[tuple[int, int]]]:
    """The new-side line ranges of a `git diff -U0`, by path. A pure deletion holds no line."""
    out: dict[str, list[tuple[int, int]]] = {}
    path: str | None = None
    for row in diff0.splitlines():
        if row.startswith("diff --git "):
            path = None
        elif row.startswith("+++ "):
            path = row[4:].removeprefix("b/") if row != "+++ /dev/null" else None
        elif path and (m := _HUNK.match(row)):
            start, count = int(m[1]), int(m[2] if m[2] is not None else 1)
            if count:
                out.setdefault(path, []).append((start, start + count - 1))
    return out


def outside_hunks(f: NewFinding, ranges: Mapping[str, Sequence[tuple[int, int]]]) -> bool:
    """True when the finding's line is not in a changed range of its file."""
    if f.path is None or f.line is None:
        return True
    line = f.line
    return not any(a <= line <= b for a, b in ranges.get(f.path, ()))


def changed_lines(diff0: str) -> list[str]:
    """The added and removed lines of a diff, without the `+` or `-`."""
    out: list[str] = []
    in_hunk = False
    for row in diff0.splitlines():
        if row.startswith("diff --git "):
            in_hunk = False
        elif row.startswith("@@"):
            in_hunk = True
        elif in_hunk and row[:1] in ("+", "-"):
            out.append(row[1:])
    return out


def verify_text(findings: Sequence[tuple[str, NewFinding, bool]]) -> str:
    """The `$findings` of the verifier prompt: a JSON list."""
    return json.dumps(
        [
            {
                "id": id_,
                "lens": f.source.removeprefix("reviewer:"),
                "severity": f.severity,
                "path": f.path,
                "line": f.line,
                "quote": f.quote,
                "scenario": f.scenario,
                "why": f.why,
                "outside_hunks": outside,
                **({"proven_by": f.detail["proof"]} if "proof" in f.detail else {}),
            }
            for id_, f, outside in findings
        ],
        indent=2,
    )


def apply_verify(
    findings: Sequence[tuple[str, NewFinding]],
    entries: Mapping[str, VerifyEntry],
    duplicates: Sequence[Sequence[str]],
    clean: Callable[[str], str],
) -> tuple[list[tuple[str, NewFinding]], list[tuple[NewFinding, str]]]:
    """Split the findings into kept (with their ids) and dropped (with the reason), by the
    verifier's entries and duplicate groups. Unknown ids are ignored. A proven finding is dropped
    only with a `proof_wrong`."""
    kept: dict[str, NewFinding] = {}
    dropped: dict[str, tuple[NewFinding, str]] = {}
    for id_, f in findings:
        e = entries.get(id_)
        if e is None:
            kept[id_] = replace(f, detail={**f.detail, "verify": "The verifier gave no entry"})
        elif e.decision == "drop" and "proof" not in f.detail:
            reason = clean(e.reason)
            dropped[id_] = (replace(f, detail={**f.detail, "dropped": reason}), reason)
        elif e.decision == "drop" and e.proof_wrong:
            reason = clean(e.reason)
            wrong = {**f.detail, "dropped": reason, "proof_wrong": e.proof_wrong}
            dropped[id_] = (replace(f, detail=wrong), reason)
        elif e.decision == "drop":
            kept[id_] = replace(f, detail={**f.detail, "verify": clean(e.reason)})
        else:
            detail: dict[str, object] = {**f.detail, "verify": clean(e.reason)}
            if e.severity != f.severity:
                detail["lens_severity"] = f.severity
            kept[id_] = replace(f, severity=e.severity, detail=detail)
    sets: list[list[str]] = []  # groups that share an id are one defect; the first id stays kept
    for group in duplicates:
        live = list(dict.fromkeys(i for i in group if i in kept))
        hit = [s for s in sets if set(s) & set(live)]
        merged = [i for s in (*hit, live) for i in s]
        sets = [s for s in sets if s not in hit] + [list(dict.fromkeys(merged))]
    for live in filter(None, sets):
        kept[live[0]] = take_proof(kept[live[0]], [kept[i] for i in live[1:]])
        for id_ in live[1:]:
            reason = f"Duplicate of {live[0]}"
            f = kept.pop(id_)
            dropped[id_] = (
                replace(f, detail={**f.detail, "dropped": reason, "duplicate_of": live[0]}),
                reason,
            )
    return (
        [(i, kept[i]) for i, _ in findings if i in kept],
        [dropped[i] for i, _ in findings if i in dropped],
    )


def pr_text(text: PullText, hide: tuple[str, ...]) -> str:
    """The PR text for `$pr_text`: no verdict comment, each line cleaned, no tag that could close
    the block, at most `PR_TEXT_CHARS`."""
    parts = [text.title, text.body, *(c for c in text.comments if MARK not in c)]
    out = "\n\n".join(
        "\n".join(clean(line, hide, limit=None, prose=True) for line in p.splitlines())
        for p in parts
    )
    while (cut := _TAG.sub("", out)) != out:  # a removal can join a new tag
        out = cut
    return out[:PR_TEXT_CHARS]


#: The stored reason of a duplicate: the verifier's `F<n>` is the call's own, not a row's id.
DUPLICATE = "A duplicate of a kept finding"


class PrReview(PrStep):
    STATE = "pr_review"
    KEY = "pr_review"
    NOUN = "review"
    LOG = "PR review"

    def __init__(
        self,
        store: DevelopmentStore,
        documents: DevelopmentDocuments,
        declaration: Declaration,
        run: DevRunRow,
        repo: Callable[[], Awaitable[RepoRow]],
        job: Job,
        host: Callable[[RepoRow], CodeHost],
    ) -> None:
        """`run` is `pr_review`, as `take_waiting` gave it; `host` gives the repo's code host:
        a step of the review, whose failure ends it as any other."""
        super().__init__(store, documents, declaration, run, repo, job)
        self._host_of = host
        if job.links is not None and run.decisions_sha != run.head_sha:
            self._more = {"decisions": True}  # until the full check ends: no answer on this head

    async def _run_step(self) -> None:
        run, ws, head = self._run, self._ws, self._head
        repo = await self._read_repo()
        host = self._host_of(repo)
        if (tip := await ws.reset(run, repo, head)) != head:
            # the owner pushed after the take: the next take reviews the new head
            event = NewEvent("meridian", "push", tip, {"outside": True})
            await self._end(event, head_sha=tip, **at_head(run, tip))
            return
        coder = CodingRun(
            self._store, self._documents, self._declaration, run, repo, self._job,
            state="pr_review",
        )  # fmt: skip
        brief = await coder.read_brief(decisions=False)
        instructions = await ws.instructions(run)
        fork = await ws.fork(run, repo)
        package = await ws.package(run, fork, head, limit=self._prompt_chars)
        diff0 = await ws.diff0(run, fork, head)
        paths = await ws.changed_files(run, fork, head)
        text = pr_text(await host.pull_text(*repo_path(repo.url), self._number), self._hide)
        names = pick_lenses(paths, changed_lines(diff0), brief.builds)

        def reviewer() -> tuple[Reviewer, str]:
            return make_reviewer(
                self._job, repo, run, head, brief=brief.for_review, instructions=instructions
            )

        async def lens(name: str) -> LensReview:
            try:
                return await reviewer()[0].lens(name, package, text)
            except ReviewFailed as error:
                raise Stop(f"The {name} lens gave no answer: {first_line(error)}") from error

        async def decisions() -> None:
            """The check stores its own findings: the verifier does not judge them."""
            step = DecisionStep(
                self._store, self._job, run, repo, brief=brief.text, instructions=instructions
            )
            try:
                await step.full(package, head, round=0, stage="pr")
            except ReviewFailed as error:
                raise Stop(f"{NO_ANSWER}: {first_line(error)}") from error
            self._more = {}

        ends: dict[str, object] = {"pr_review_sha": head, "decisions_sha": head}
        checks = run.decisions_sha != head  # else the loop before the PR checked this head
        if checks:
            ends["check_asked"] = False  # the full check answers it
        async with self._app_tests():
            try:
                async with asyncio.TaskGroup() as group:  # a failure cancels the others
                    tasks = [group.create_task(lens(n)) for n in names]
                    if checks:
                        group.create_task(decisions())
            except ExceptionGroup as failed:
                raise failed.exceptions[0] from None
            reviews = [t.result() for t in tasks]
            found = [f for r in reviews for f in r.findings]
            left, by_code = check_quotes(found, await lines_at(ws, run, found, head))
            ranges = hunks(diff0)
            ids = [
                (
                    f"F{n}",
                    replace(f, detail={**f.detail, "outside_hunks": outside_hunks(f, ranges)}),
                )
                for n, f in enumerate(left, 1)
            ]
            verifier, actor = reviewer()
            kept: list[tuple[str, NewFinding]] = []
            dropped: list[tuple[NewFinding, str]] = []
            if ids:
                given = verify_text([(i, f, bool(f.detail["outside_hunks"])) for i, f in ids])
                try:
                    entries, groups = await verifier.verify(package, given)
                except ReviewFailed as error:
                    raise Stop(f"The verifier gave no answer: {first_line(error)}") from error
                kept, dropped = apply_verify(ids, entries, groups, self._clean)
        rows = await add_reviewer_findings(
            self._store, run.id, [f for _, f in kept], [], head=head, round=0, actor=actor,
            clean=self._clean, stage="pr",
        )  # fmt: skip
        stored = {i: str(row.id) for (i, _), row in zip(kept, rows, strict=True)}
        dups = [
            (replace(f, detail={**f.detail, "duplicate_of": stored[str(of)]}), DUPLICATE)
            for f, _ in dropped if (of := f.detail.get("duplicate_of")) is not None
        ]  # fmt: skip
        verified = [(f, why) for f, why in dropped if "duplicate_of" not in f.detail]
        await add_reviewer_findings(
            self._store, run.id, [], [*by_code, *verified, *dups], head=head, round=0,
            actor=actor, clean=self._clean, stage="pr",
        )  # fmt: skip
        severities = Counter(f.severity for _, f in kept)
        detail: dict[str, object] = {
            "stage": "pr", "lenses": names,
            "unchecked": {r.lens: [self._clean(u) for u in r.unchecked] for r in reviews},
            "found": len(found), "dropped_by_code": len(by_code),
            "dropped_by_verifier": len(verified), "duplicates": len(dups),
            **{s: severities[s] for s in get_args(Severity)},
        }  # fmt: skip
        await self._end(NewEvent("meridian", "review", head, detail), **ends)
