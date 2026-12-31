"""The guard for the tests of earlier scenarios (MERIDIAN-294), at a head of a run: the links that
the change touches or whose problem is not solved, their old tests on the new code, the judge for
each one that is not `held`, then the tests that the judge named. The loop before the pull request
and the rounds after it write what it gives."""

import asyncio
import os
from collections.abc import Awaitable, Callable, Mapping, Sequence
from dataclasses import dataclass, replace
from datetime import datetime
from typing import Any, cast
from uuid import UUID

from meridian.application.assistants.actions.table import limits_for
from meridian.application.assistants.budget import DEFAULT_PROMPT_CHARS, size_for
from meridian.application.development.coding import VERB, Job
from meridian.application.development.earlier_metrics import earlier_ended
from meridian.application.development.earlierback import (
    Failing,
    failing_finding,
    kept,
    unsettled,
)
from meridian.application.development.earlierjudge import Asked, EarlierJudge, Judged
from meridian.application.development.earlierlinks import Link, links_of
from meridian.application.development.earlierquestion import answers_of
from meridian.application.development.earlierrules import (
    Case,
    EarlierQuestion,
    findings_of,
    judged_again,
    question_of,
    result_entry,
)
from meridian.application.development.gate import run_sandbox
from meridian.application.development.oldtests import (
    OldTest,
    earlier_links,
    old_tests,
    run_tests,
)
from meridian.application.development.ports import (
    DevelopmentDocuments,
    DevelopmentStore,
    DevEventRow,
    DevRunRow,
    NewEvent,
    NewFinding,
)
from meridian.application.development.redproof import Call, Fresh
from meridian.application.development.report import clean, in_clone
from meridian.application.development.reviewers import make_judge
from meridian.application.development.reviewsession import ReviewFailed
from meridian.application.development.sandbox import NO_CAP, clean_output
from meridian.application.development.workspace import hide_of
from meridian.application.ports import RepoRow
from meridian.domain.docmodel import Declaration

type _Key = tuple[UUID, str]  # the document and the scenario


@dataclass(frozen=True)
class Checked:
    """What a check gives. The texts of `findings` and `question` are clean. `cases`: each scenario
    that the judge got and that is not `fails`, for a caller that cannot stop on `question`; the
    `name` and the `command` of a judged test and the place of its `link` are raw there, and also in
    `event`, because a later run uses them. Clean a `name` before it goes into a text. `event`: None
    when the run never touched a link."""

    findings: Sequence[NewFinding] = ()
    question: EarlierQuestion | None = None
    event: NewEvent | None = None
    cases: Sequence[Case] = ()


def _key(link: Link) -> _Key:
    return link.document_id, link.scenario


class EarlierGuard:
    def __init__(
        self, store: DevelopmentStore, documents: DevelopmentDocuments, declaration: Declaration,
        job: Job, repo: RepoRow, *, proof: Sequence[str], brief: str, instructions: str,
    ) -> None:  # fmt: skip
        """`proof`: the scenarios of the work order, which are not earlier ones."""
        self._store, self._documents, self._declaration = store, documents, declaration
        self._job, self._repo, self._ws = job, repo, job.workspaces
        self._proof, self._brief, self._instructions = proof, brief, instructions

    async def check(
        self, run: DevRunRow, *, base: str, head: str, before: datetime | None
    ) -> Checked:
        """`base..head` is the run's own change; `before` as for `links_of`. Writes nothing. The
        caller opens the app tests around it. Raises `ReviewFailed`, `GateUnavailable` and
        `TimeoutError`."""
        links = await links_of(
            self._store, self._documents, self._declaration, run, self._proof, before=before
        )
        links = await earlier_links(run, self._ws, links, base)
        changed = await self._ws.changed_files(run, base, head, deleted=True) if links else ()
        events = await self._store.dev_events(run.id)
        checks = [e for e in events if e.kind == "earlier_tests"]
        last = checks[-1] if checks else None
        answers = {
            _key(k): self._clean(run, a)
            for k, a in await answers_of(self._documents, run, events, links)
        }
        links = [
            k for k in links
            if k.path in changed or _key(k) in answers or unsettled(_results(last), k)
        ]  # fmt: skip
        if not links:  # the last event holds all places, so a new one takes the old ones away
            return Checked(event=_event(head, []) if last else None)
        old = await self._old_tests(run, links, base, head)
        hide = hide_of(self._ws.folder(run.id))
        seen = [r for e in checks for r in _results(e)]
        # the old test is back, and it ran: when it is red, the product is wrong
        red = {_key(o.link): o for o in old if o.ran and not o.held and o.link.path not in changed}
        failing = {
            k: o for k, o in red.items() if k not in answers or kept(seen, o.link, answers[k])
        }
        left = [o for o in old if not o.held and _key(o.link) not in failing]
        found = await self._known(run, left, answers, last, head)
        ask = [o for o in left if _key(o.link) not in found]
        why = self._reasons(run)
        try:
            for judged in await self._judge(run, ask, answers, why, base, head):
                found[_key(judged.link)] = judged
        except ReviewFailed:
            known = [j.result for j in found.values()]
            held = len(old) - len(left) - len(failing)
            by_code = ["held"] * held + ["fails"] * len(failing)
            earlier_ended(by_code + known + ["no_answer"] * len(ask))
            raise
        cases = {
            k: Case(j, _said(why.get(j.link.path, []), j.link.name), answers.get(k))
            for k, j in found.items()
        }
        # the judge read the answer now: `keep` counts more than its result
        failing |= {k: red[k] for k, c in cases.items() if k in red and c.judged.owner == "keep"}
        proved = [
            c.judged for k, c in cases.items()
            if c.judged.result == "proves" and c.judged.owner != "new_rule" and k not in failing
        ]  # fmt: skip
        ran = await self._named_tests(run, proved, head)
        named = {_key(o.link): o for o in ran if not o.held}
        failing |= named
        blobs = await self._blobs(run, head, [p for j in found.values() for p in _paths(j)])
        results = []
        for o in old:
            case = cases.get(_key(o.link))
            files = {p: blobs[p] for p in _paths(case.judged)} if case else {}
            result: str = case.judged.result if case else "held"
            if _key(o.link) in failing:
                result = "fails"
            results.append(result_entry(o.link, result, files, case))
        earlier_ended([str(r["result"]) for r in results])
        ordered = [cases[k] for o in left if (k := _key(o.link)) not in failing]
        found_now = findings_of(ordered) + [
            failing_finding(
                Failing(o.link, clean_output(o.output, hide), answers.get(k), named=k in named)
            )
            for k, o in failing.items()
        ]
        question = question_of(ordered)
        return Checked(
            [replace(f, scenario=clean_output(f.scenario, hide)) for f in found_now],
            question and replace(question, question=self._clean(run, question.question)),
            _event(head, results), ordered,
        )  # fmt: skip

    async def _old_tests(
        self, run: DevRunRow, links: Sequence[Link], base: str, head: str
    ) -> list[OldTest]:
        return await self._sandboxed(
            run,
            lambda call, deadline, fresh: old_tests(
                run, self._ws, links, base=base, head=head, call=call, deadline=deadline,
                fresh=fresh,
            ),
        )  # fmt: skip

    async def _named_tests(
        self, run: DevRunRow, proved: Sequence[Judged], head: str
    ) -> list[OldTest]:
        """The test that the judge named for each scenario, on the product at the head: the judge
        says what a test expects, not that it passes."""
        if not proved:
            return []
        # shortcut: a command that runs no test and exits 0 passes. To know it, read the count of
        # the tests in the output of each test tool.
        links = [replace(j.link, path=j.path, name=j.name, command=j.command) for j in proved]
        async with self._ws.lent(run, head):
            return await self._sandboxed(
                run,
                lambda call, deadline, fresh: run_tests(
                    links, call=call, deadline=deadline, fresh=fresh
                ),
            )

    async def _sandboxed(
        self, run: DevRunRow, step: Callable[[Call, float, Fresh], Awaitable[list[OldTest]]]
    ) -> list[OldTest]:
        """Under the time cap of the verb `code`, as the scenario step."""
        job = self._job
        cap = limits_for(job.limits, VERB).time_cap_seconds
        deadline = asyncio.get_running_loop().time() + (cap or NO_CAP)
        call = await run_sandbox(
            run, self._ws, job.settings, deadline, access=lambda: job.access(run.id)
        )
        try:
            return await step(call, deadline, lambda: job.clean(run.id))
        finally:
            await job.clean(run.id)  # the last command left the services of other code

    async def _known(
        self, run: DevRunRow, left: Sequence[OldTest], answers: Mapping[_Key, str],
        last: DevEventRow | None, head: str,
    ) -> dict[_Key, Judged]:  # fmt: skip
        """The answers of the judge in the last event that still hold."""
        results = _results(last)
        entries = {(UUID(r["document_id"]), r["scenario"]): r for r in results}
        blobs = await self._blobs(run, head, [p for r in results for p in r["files"]])
        found = {}
        for link in (o.link for o in left):
            if (entry := entries.get(_key(link))) is None:
                continue
            files = {p: blobs[p] for p in entry["files"]}
            same_head = last is not None and last.sha == head
            judged = judged_again(entry, link, files, answers.get(_key(link)), same_head=same_head)
            if judged:
                found[_key(link)] = judged
        return found

    async def _judge(
        self, run: DevRunRow, old: Sequence[OldTest], answers: Mapping[_Key, str],
        why: Mapping[str, Sequence[tuple[str, str]]], base: str, head: str,
    ) -> list[Judged]:  # fmt: skip
        if not old:
            return []
        ws, clone = self._ws, self._clone(run)
        texts = {
            p: (await ws.text_at(run, base, p), await ws.text_at(run, head, p))
            for p in dict.fromkeys(o.link.path for o in old)
        }
        hide = hide_of(ws.folder(run.id))
        asked = [
            Asked(
                o.link, *texts[o.link.path], clean_output(o.output, hide),
                [f"{name}: {text}" for name, text in why.get(o.link.path, [])],
                answers.get(_key(o.link)),
            )
            for o in old
        ]  # fmt: skip

        async def text_at(path: str) -> str | None:
            return await ws.text_at(run, head, in_clone(path, clone) or path)

        limit = (
            size_for(self._job.limits, "code-review", "prompt_chars", DEFAULT_PROMPT_CHARS)
            or DEFAULT_PROMPT_CHARS
        )
        judge, _ = make_judge(
            EarlierJudge, self._job, self._repo, run, head, brief=self._brief,
            instructions=self._instructions,
        )  # fmt: skip
        return [
            replace(
                j, path=in_clone(j.path, clone) or "", note=self._clean(run, j.note),
                scenario_quote=self._clean(run, j.scenario_quote),
                test_quote=self._clean(run, j.test_quote),
            )
            for j in await judge.ask(asked, await ws.package(run, base, head, limit=limit), text_at)
        ]  # fmt: skip

    def _reasons(self, run: DevRunRow) -> dict[str, list[tuple[str, str]]]:
        """The name and the reason of each entry of `changed_tests`, by path."""
        report = run.report if isinstance(run.report, Mapping) else {}
        found: dict[str, list[tuple[str, str]]] = {}
        for e in report.get("changed_tests") or ():
            path = in_clone(e["path"], self._clone(run)) or e["path"]
            found.setdefault(path, []).append(
                (self._clean(run, e["name"]), self._clean(run, e["why"]))
            )
        return found

    async def _blobs(
        self, run: DevRunRow, head: str, paths: Sequence[str]
    ) -> dict[str, str | None]:
        blobs = await self._ws.blobs(run, head, list(dict.fromkeys(paths)))
        return {p: blobs.get(p) for p in paths}

    def _clone(self, run: DevRunRow) -> tuple[str, str]:
        repo = self._ws.folder(run.id).repo
        return str(repo), os.path.realpath(repo)

    def _clean(self, run: DevRunRow, text: str) -> str:
        return clean(text, hide_of(self._ws.folder(run.id)), limit=None, prose=True)


def _event(head: str, results: Sequence[dict[str, object]]) -> NewEvent:
    return NewEvent("meridian", "earlier_tests", head, {"results": list(results)})


def _results(event: DevEventRow | None) -> list[dict[str, Any]]:
    return cast(list[dict[str, Any]], event.detail["results"]) if event else []


def _paths(judged: Judged) -> list[str]:
    """The old test file, and the one that the judge named."""
    return [p for p in dict.fromkeys((judged.link.path, judged.path)) if p]


def _said(why: Sequence[tuple[str, str]], name: str) -> str:
    """The reasons for the test `name`; when no entry has its name, those of its file."""
    return " ".join(dict.fromkeys([w for n, w in why if n == name] or [w for _, w in why]))
