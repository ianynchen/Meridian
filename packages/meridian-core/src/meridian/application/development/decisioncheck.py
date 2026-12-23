"""The check of a change against the promoted decisions (MERIDIAN-223): it asks one agent session
and gives typed results. It writes nothing."""

import json
from collections.abc import Awaitable, Callable, Collection, Mapping, Sequence
from dataclasses import dataclass
from typing import Literal, cast
from uuid import UUID

from meridian.application.assistants.budget import Limits
from meridian.application.assistants.engine import AgentEngine
from meridian.application.assistants.prompts import (
    decision_check_prompt,
    decision_check_retry_prompt,
    decision_check_system,
)
from meridian.application.assistants.sources import SourceReads
from meridian.application.decisions.deferrals import Deferral
from meridian.application.decisions.links import LinkedDecision
from meridian.application.development.findings import check_quotes
from meridian.application.development.ports import DECISION, FindingRow, NewFinding
from meridian.application.development.reviewsession import ReviewSessions
from meridian.application.development.runs import Runs
from meridian.application.development.schemas import TEXT, list_of, object_of

Result = Literal["obeyed", "not_obeyed", "not_touched", "deferred", "not_checked"]
EarlierVerdict = Literal["holds", "gone", "not_checked"]
LineAt = Callable[[str, int], str | None]
#: Reads the files of the findings at the head, for the quote check (`findings.lines_at`).
ReadLines = Callable[[Sequence[NewFinding]], Awaitable[LineAt]]

CHECK_SCHEMA = object_of(
    results=list_of(
        object_of(
            decision_id=TEXT,
            result={"enum": ["obeyed", "not_obeyed", "not_touched"]},
            path={"type": ["string", "null"]},
            line={"type": ["integer", "null"]},
            note=TEXT,
            differences=list_of(
                object_of(
                    path=TEXT,
                    line={"type": "integer"},
                    quote=TEXT,
                    text=TEXT,
                    same_as={"type": ["string", "null"]},
                )
            ),
        )
    ),
    earlier=list_of(object_of(id=TEXT, verdict={"enum": ["holds", "gone"]})),
)


@dataclass(frozen=True)
class DecisionResult:
    """`path` and `line` of `obeyed` are the agent's words; those of a difference are checked."""

    decision_id: UUID
    result: Result
    path: str | None
    line: int | None
    note: str


@dataclass(frozen=True)
class Difference:
    decision_id: UUID
    path: str
    line: int
    quote: str
    text: str
    same_as: UUID | None  # an earlier finding or an open deferral, of the same decision

    def finding(self) -> NewFinding:
        return NewFinding(
            DECISION, "important", self.text, path=self.path, line=self.line, quote=self.quote
        )


@dataclass(frozen=True)
class CheckAnswer:
    results: list[DecisionResult]  # exactly one for each decision asked
    differences: list[Difference]  # quote-checked
    earlier: dict[UUID, EarlierVerdict]  # each earlier finding asked


@dataclass(frozen=True)
class _Judged:
    """What one turn said of one decision: `differences` have a good quote, `problems` say what
    is missing."""

    given: DecisionResult
    differences: list[Difference]
    problems: list[str]

    def or_better(self, second: "_Judged") -> "_Judged":
        """The complete one of two turns, the first one first; else one with a difference."""
        if not self.problems:
            return self
        return second if not second.problems or second.differences else self

    def result(self, deferred: Collection[UUID]) -> DecisionResult:
        """`deferred`: the ids that stand for an open deferral. A checked difference counts also
        when another one has a wrong quote."""
        g = self.given
        note = "; ".join(x for x in (g.note, *self.problems) if x)
        new = [d for d in self.differences if d.same_as not in deferred]
        if new:
            return DecisionResult(g.decision_id, "not_obeyed", new[0].path, new[0].line, note)
        if self.problems:
            return DecisionResult(g.decision_id, "not_checked", None, None, note)
        if self.differences:
            d = self.differences[0]
            return DecisionResult(g.decision_id, "deferred", d.path, d.line, note)
        return g


def _objects(raw: object) -> list[dict[str, object]]:
    return cast(list[dict[str, object]], raw)


def _json_rows(rows: list[dict[str, object]]) -> str:
    return json.dumps(rows, indent=2)


def _earlier_text(earlier: Sequence[FindingRow]) -> str:
    return _json_rows(
        [
            {
                "id": str(f.id), "decision_id": f.detail["decision_id"], "path": f.path,
                "line": f.line, "quote": f.quote, "text": f.scenario,
            }
            for f in earlier
        ]
    )  # fmt: skip


def _deferrals_text(deferrals: Sequence[Deferral]) -> str:
    return _json_rows(
        [
            {
                "id": str(d.id), "decision_id": str(d.decision_id), "path": d.path,
                "line": d.line, "quote": d.quote, "text": d.difference, "reason": d.reason,
            }
            for d in deferrals
        ]
    )  # fmt: skip


def _difference(decision: UUID, raw: dict[str, object], known: Mapping[str, UUID]) -> Difference:
    """`known`: the decision of each earlier finding and deferral, by id."""
    same_as = str(raw["same_as"])
    return Difference(
        decision,
        str(raw["path"]),
        cast(int, raw["line"]),
        str(raw["quote"]),
        str(raw["text"]),
        UUID(same_as) if known.get(same_as) == decision else None,
    )


async def _judge(
    out: dict[str, object], asked: Sequence[UUID], known: Mapping[str, UUID], lines: ReadLines
) -> dict[UUID, _Judged]:
    """One entry for each decision asked. The last result of an id wins; an unknown id is
    ignored."""
    given = {str(r["decision_id"]): r for r in _objects(out["results"])}
    found = {
        i: [_difference(i, d, known) for d in _objects(given[str(i)]["differences"])]
        for i in asked
        if str(i) in given
    }
    line_at = await lines([d.finding() for ds in found.values() for d in ds])
    judged: dict[UUID, _Judged] = {}
    for i in asked:
        if i not in found:
            judged[i] = _Judged(DecisionResult(i, "not_checked", None, None, ""), [], ["no result"])
            continue
        raw, good, problems = given[str(i)], list[Difference](), list[str]()
        for d in found[i]:
            _, dropped = check_quotes([d.finding()], line_at)
            problems += [why for _, why in dropped]
            if not dropped:
                good.append(d)
        if raw["result"] == "not_obeyed" and not found[i]:
            problems.append("`not_obeyed` with no difference")
        result = DecisionResult(
            i,
            cast(Result, raw["result"]),
            cast("str | None", raw["path"]),
            cast("int | None", raw["line"]),
            str(raw["note"]),
        )
        judged[i] = _Judged(result, good, problems)
    return judged


def _verdicts(out: dict[str, object]) -> dict[str, EarlierVerdict]:
    return {str(v["id"]): cast(EarlierVerdict, v["verdict"]) for v in _objects(out["earlier"])}


class DecisionCheck:
    def __init__(
        self,
        engine: AgentEngine,
        profile: str,
        reads: SourceReads,
        *,
        brief: str,
        instructions: str,
        limits: Limits,
        runs: Callable[[], Runs],
    ) -> None:
        """As `Reviewer`: `runs` makes the runs of one session."""
        self._sessions = ReviewSessions(engine, profile, reads, limits)
        self._brief, self._instructions, self._runs = brief, instructions, runs

    async def ask(
        self,
        decisions: Sequence[LinkedDecision],
        package: str,
        earlier: Sequence[FindingRow],
        deferrals: Sequence[Deferral],
        lines: ReadLines,
    ) -> CheckAnswer:
        """The result of each decision, from one session; what is missing in the first answer is
        asked for once more, and then it is `not_checked`. `earlier` comes from
        `DecisionFindings.earlier` and `deferrals` from `Deferrals.of_repo`: their decision ids are
        ids of `decisions`. Raises `ReviewFailed`."""
        if not decisions:
            return CheckAnswer([], [], {})
        asked = [d.decision.decision_id for d in decisions]
        owner = {f.id: UUID(str(f.detail["decision_id"])) for f in earlier}
        known = {str(i): d for i, d in owner.items()} | {
            str(d.id): d.decision_id for d in deferrals
        }
        async with self._sessions.open(
            decision_check_system(), CHECK_SCHEMA, self._runs()
        ) as session:
            out = await session.ask(
                decision_check_prompt(
                    self._sessions.sources,
                    self._brief,
                    self._instructions,
                    "\n".join(d.text() for d in decisions),
                    _deferrals_text(deferrals),
                    _earlier_text(earlier),
                    package,
                )
            )
            judged, verdicts = await _judge(out, asked, known, lines), _verdicts(out)
            missing = [
                *(f"- decision {i}: {'; '.join(j.problems)}" for i, j in judged.items() if j.problems),
                *(f"- earlier finding {i}: no verdict" for i in owner if str(i) not in verdicts),
            ]  # fmt: skip
            if missing:
                again = await session.ask_once(decision_check_retry_prompt("\n".join(missing)))
                if again is not None:
                    second = await _judge(again, asked, known, lines)
                    judged = {i: j.or_better(second[i]) for i, j in judged.items()}
                    verdicts |= _verdicts(again)
        differences = [d for j in judged.values() for d in j.differences]
        named = {d.same_as for d in differences}

        def verdict(finding: UUID) -> EarlierVerdict:
            if finding in named:
                return "holds"
            said = verdicts.get(str(finding), "not_checked")
            # a decision with no complete answer closes nothing
            return "not_checked" if said == "gone" and judged[owner[finding]].problems else said

        deferred = {i for d in deferrals for i in (d.id, d.finding_id)}
        return CheckAnswer(
            [j.result(deferred) for j in judged.values()],
            differences,
            {i: verdict(i) for i in owner},
        )
