"""The check of a change against the promoted decisions (MERIDIAN-223): it asks one agent session
and gives typed results. It writes nothing."""

import json
from collections import Counter
from collections.abc import Awaitable, Callable, Collection, Mapping, Sequence
from dataclasses import dataclass, replace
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

    def corrected_by(self, second: "_Judged") -> "_Judged":
        """After the retry. A complete second answer replaces the first one; of an incomplete one
        and the first one, each checked difference stays, one for each place."""
        if second.given.result == "not_checked":  # the second turn does not name it
            return self
        if not second.problems:
            return second
        places = {(d.path, d.line) for d in second.differences}
        more = [d for d in self.differences if (d.path, d.line) not in places]
        return replace(second, differences=[*second.differences, *more])

    def with_one_use(self) -> "_Judged":
        """The first use of a `same_as` keeps the id; each other one is a new difference."""
        used, differences = set[UUID | None](), list[Difference]()
        for d in self.differences:
            differences.append(replace(d, same_as=None) if d.same_as in used else d)
            used.add(d.same_as)
        return replace(self, differences=differences)

    def result(self, deferred: Collection[UUID], accepted: Collection[UUID]) -> DecisionResult:
        """`deferred`: the ids of the open deferrals; `accepted`: the findings whose dispute the
        reviewer accepted, so the code obeys there. A checked difference counts also when another
        one has a wrong quote."""
        g = self.given
        note = "; ".join(x for x in (g.note, *self.problems) if x)

        def at(result: Result, d: Difference) -> DecisionResult:
            return DecisionResult(g.decision_id, result, d.path, d.line, note)

        for d in self.differences:
            if d.same_as not in deferred and d.same_as not in accepted:
                return at("not_obeyed", d)
        if self.problems:
            return DecisionResult(g.decision_id, "not_checked", None, None, note)
        for d in self.differences:
            if d.same_as in deferred:
                return at("deferred", d)
        return at("obeyed", self.differences[0]) if self.differences else g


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


#: The decision and the id of each earlier finding and open deferral, by the id that the agent
#: gives. The finding that a deferral settled has the id of the deferral: they are one difference.
_Known = Mapping[str, tuple[UUID, UUID]]


def _difference(decision: UUID, raw: dict[str, object], known: _Known) -> Difference:
    owner, same_as = known.get(str(raw["same_as"]), (None, None))
    return Difference(
        decision,
        str(raw["path"]),
        cast(int, raw["line"]),
        str(raw["quote"]),
        str(raw["text"]),
        same_as if owner == decision else None,
    )


async def _judge(
    out: dict[str, object], asked: Sequence[UUID], known: _Known, lines: ReadLines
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
        uses = Counter(d.same_as for d in found[i] if d.same_as)
        problems += [
            f"{s} is the `same_as` of more than one difference" for s, n in uses.items() if n > 1
        ]
        result = DecisionResult(
            i,
            cast(Result, raw["result"]),
            cast("str | None", raw["path"]),
            cast("int | None", raw["line"]),
            str(raw["note"]),
        )
        judged[i] = _Judged(result, good, problems)
    return judged


def _verdicts(out: dict[str, object], asked: Collection[UUID]) -> dict[UUID, EarlierVerdict]:
    given = {str(v["id"]): cast(EarlierVerdict, v["verdict"]) for v in _objects(out["earlier"])}
    return {i: given[str(i)] for i in asked if str(i) in given}


def _with_contradictions(
    judged: Mapping[UUID, _Judged],
    verdicts: Mapping[UUID, EarlierVerdict],
    owner: Mapping[UUID, UUID],
) -> dict[UUID, _Judged]:
    """A result that says "no difference" while a finding of its decision holds is a problem."""
    out = dict(judged)
    for finding, said in verdicts.items():
        j = out[owner[finding]]
        if said == "holds" and j.given.result in ("obeyed", "not_touched"):
            why = f"`{j.given.result}`, but its earlier finding {finding} is `holds`"
            out[owner[finding]] = replace(j, problems=[*j.problems, why])
    return out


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
        known = {str(i): (d, i) for i, d in owner.items()} | {
            str(i): (d.decision_id, d.id) for d in deferrals for i in (d.id, d.finding_id)
        }
        async with self._sessions.open(
            "decisions", decision_check_system, CHECK_SCHEMA, self._runs()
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
            verdicts = _verdicts(out, owner)
            first = await _judge(out, asked, known, lines)
            judged = _with_contradictions(first, verdicts, owner)
            named = {i for i, j in judged.items() if j.problems}
            missing = [
                *(f"- decision {i}: {'; '.join(j.problems)}" for i, j in judged.items() if j.problems),
                *(f"- earlier finding {i}: no verdict" for i in owner if i not in verdicts),
            ]  # fmt: skip
            if missing:
                again = await session.ask_once(decision_check_retry_prompt("\n".join(missing)))
                if again is not None:
                    verdicts |= {
                        f: said
                        for f, said in _verdicts(again, owner).items()
                        if f not in verdicts or owner[f] in named
                    }
                    second = _with_contradictions(
                        await _judge(again, asked, known, lines), verdicts, owner
                    )
                    judged = {
                        i: j.corrected_by(second[i]) if i in named else j
                        for i, j in _with_contradictions(first, verdicts, owner).items()
                    }
        judged = {i: j.with_one_use() for i, j in judged.items()}
        differences = [d for j in judged.values() for d in j.differences]
        held = {d.same_as for d in differences}

        def verdict(finding: UUID) -> EarlierVerdict:
            if finding in held:
                return "holds"
            said = verdicts.get(finding, "not_checked")
            # a decision with no complete answer closes nothing
            return "not_checked" if said == "gone" and judged[owner[finding]].problems else said

        deferred = {d.id for d in deferrals}
        accepted = {f.id for f in earlier if f.state == "dispute_accepted"}
        return CheckAnswer(
            [j.result(deferred, accepted) for j in judged.values()],
            differences,
            {i: verdict(i) for i in owner},
        )
