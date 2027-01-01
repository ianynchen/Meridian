"""The reviewer of a change before the pull request (MERIDIAN-154): one fresh session for each
review, re-review or dispute answer. It reads the clone through the source tools, runs commands
at its head (MERIDIAN-170) and gives structured output; the service decides what the output does
to the run."""

import json
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from typing import Literal, cast
from uuid import UUID

from meridian.application.assistants.budget import Limits
from meridian.application.assistants.engine import AgentEngine
from meridian.application.assistants.prompts import (
    code_review_prompt,
    code_review_system,
    dispute_answer_prompt,
    dispute_decision_prompt,
    dispute_planted_bug_prompt,
    dispute_red_proof_prompt,
    pr_lens,
    pr_review_prompt,
    pr_review_system,
    re_review_prompt,
    review_brief_prompt,
    review_brief_system,
    verify_prompt,
    verify_system,
)
from meridian.application.assistants.sources import SourceReads
from meridian.application.development.findings import is_outside
from meridian.application.development.ports import (
    DECISION,
    JUDGED_BY_CHANGE,
    RED_PROOF,
    FindingRow,
    NewFinding,
    Severity,
)
from meridian.application.development.reviewsession import ReviewSessions
from meridian.application.development.runs import Runs
from meridian.application.development.schemas import TEXT, list_of, object_of

LENSES = ("correctness", "spec", "security", "data", "concurrency")
_FINDING: dict[str, object] = {
    "type": "object",
    "additionalProperties": False,
    "required": ["severity", "path", "line", "quote", "scenario", "why", "proof"],
    "properties": {
        "severity": {"enum": ["important", "nit", "pre_existing"]},
        "path": TEXT,
        "line": {"type": "integer"},
        "quote": TEXT,
        "scenario": TEXT,
        "why": TEXT,
        "proof": {
            "anyOf": [
                {
                    "type": "object",
                    "additionalProperties": False,
                    "required": ["run", "line", "expected"],
                    "properties": {"run": {"type": "integer"}, "line": TEXT, "expected": TEXT},
                },
                {"type": "null"},
            ]
        },
    },
}


REVIEW_SCHEMA = object_of(
    spec=list_of(
        object_of(ref=TEXT, met={"type": "boolean"}, where={"type": ["string", "null"]}, note=TEXT)
    ),
    findings=list_of(_FINDING),
)
RE_REVIEW_SCHEMA = object_of(
    verdicts=list_of(
        object_of(id=TEXT, verdict={"enum": ["addressed", "not_addressed"]}, note=TEXT)
    ),
    new=list_of(_FINDING),
)
LENS_SCHEMA = object_of(findings=list_of(_FINDING), unchecked=list_of(TEXT))
VERIFY_SCHEMA = object_of(
    entries=list_of(
        object_of(
            id=TEXT,
            decision={"enum": ["keep", "drop"]},
            severity={"enum": ["important", "nit", "pre_existing"]},
            reason=TEXT,
            proof_wrong={"enum": ["wrong_expected", "not_real_use", None]},
        )
    ),
    duplicates=list_of(list_of(TEXT)),
)
BRIEF_SCHEMA = object_of(
    overview=TEXT,
    tests=TEXT,
    security=TEXT,
    effort={"type": "integer", "minimum": 1, "maximum": 5},
    effort_why=TEXT,
    walk=list_of(object_of(path=TEXT, group=TEXT, sentence=TEXT)),
)
DISPUTE_SCHEMA = object_of(decision={"enum": ["accept", "keep"]}, reason=TEXT)


@dataclass(frozen=True)
class SpecEntry:
    ref: str
    met: bool
    where: str | None
    note: str


@dataclass(frozen=True)
class Review:
    spec: list[SpecEntry]
    findings: list[NewFinding]


@dataclass(frozen=True)
class ReReview:
    """The notes by finding id."""

    addressed: dict[UUID, str]
    not_addressed: dict[UUID, str]
    new: list[NewFinding]


@dataclass(frozen=True)
class LensReview:
    lens: str
    findings: list[NewFinding]
    unchecked: list[str]


@dataclass(frozen=True)
class VerifyEntry:
    decision: Literal["keep", "drop"]
    severity: Severity
    reason: str
    proof_wrong: Literal["wrong_expected", "not_real_use"] | None = None


def findings_text(findings: Sequence[FindingRow]) -> str:
    """The `$findings` / `$known` block of a prompt: one JSON object for each finding."""
    rows = []
    for f in findings:
        row: dict[str, object] = {
            "id": str(f.id), "severity": f.severity, "source": f.source, "path": f.path,
            "line": f.line, "quote": f.quote, "scenario": f.scenario,
        }  # fmt: skip
        if f.source in ("ci", "conflict") or f.source.startswith("gate:"):
            row["detail"] = dict(f.detail)
        if "proof" in f.detail:
            row["proven_by"] = f.detail["proof"]
        if f.source == DECISION:
            row["decision"] = f.detail["decision"]
        if f.detail.get("refused"):
            row["refused"] = True
        if "handed_over" in f.detail:
            row["handed_over"] = f.detail["handed_over"]
        rows.append(row)
    return json.dumps(rows, indent=2)


def spec_findings(review: Review) -> list[NewFinding]:
    """One Important finding for each unmet spec entry that no finding of the reviewer covers
    at the exact `path:line` of its `where`. A problem outside the task covers none."""
    covered = {f"{f.path}:{f.line}" for f in review.findings if not is_outside(f)}
    return [
        NewFinding("reviewer", "important", f"{e.ref}: {e.note}", detail={"spec": e.ref})
        for e in review.spec
        if not e.met and e.where not in covered
    ]


def _new(raw: object, runs: Runs, source: str = "reviewer") -> NewFinding:
    f = cast(dict[str, object], raw)
    return NewFinding(
        source,
        cast(Severity, f["severity"]),
        str(f["scenario"]),
        str(f["why"]),
        str(f["path"]),
        cast(int, f["line"]),
        str(f["quote"]),
        runs.check(cast("Mapping[str, object] | None", f["proof"])),
    )


class Reviewer:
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
        """`runs` makes the runs of one session; their time starts then."""
        self._sessions = ReviewSessions(engine, profile, reads, limits)
        self._brief, self._instructions, self._runs = brief, instructions, runs

    async def _ask(
        self,
        step: str,
        system: Callable[[], str],
        prompt: Callable[[], str],
        schema: dict[str, object],
        runs: Runs | None,
    ) -> dict[str, object]:
        """`system` and `prompt` are read inside the session, so its list has their files."""
        async with self._sessions.open(step, system, schema, runs) as session:
            return await session.ask(prompt())

    @property
    def _sources(self) -> str:
        return self._sessions.sources

    async def review(self, report: str, known: Sequence[FindingRow], package: str) -> Review:
        runs = self._runs()
        out = await self._ask(
            "review",
            code_review_system,
            lambda: code_review_prompt(
                self._sources,
                self._brief,
                report,
                self._instructions,
                findings_text(known),
                package,
            ),
            REVIEW_SCHEMA,
            runs,
        )
        spec = [
            SpecEntry(str(e["ref"]), bool(e["met"]), cast("str | None", e["where"]), str(e["note"]))
            for e in cast(list[dict[str, object]], out["spec"])
        ]
        return Review(spec, [_new(f, runs) for f in cast(list[object], out["findings"])])

    async def re_review(
        self, findings: Sequence[FindingRow], fix_package: str, report: str
    ) -> ReReview:
        runs = self._runs()
        out = await self._ask(
            "re-review",
            code_review_system,
            lambda: re_review_prompt(
                self._sources,
                self._brief,
                self._instructions,
                findings_text(findings),
                fix_package,
                report,
            ),
            RE_REVIEW_SCHEMA,
            runs,
        )
        known = {str(f.id): f.id for f in findings}
        verdicts = {  # the last verdict of an id wins; an unknown id is ignored
            known[str(v["id"])]: (v["verdict"], str(v["note"]))
            for v in cast(list[dict[str, object]], out["verdicts"])
            if str(v["id"]) in known
        }
        given = {i: n for i, (v, n) in verdicts.items() if v == "addressed"}
        missed = {
            i: verdicts.get(i, ("", "no verdict"))[1] for i in known.values() if i not in given
        }
        return ReReview(
            given,
            missed,
            [_new(f, runs) for f in cast(list[object], out["new"])],
        )

    async def lens(self, name: str, package: str, pr_text: str) -> LensReview:
        """One lens of the pull request review."""
        runs = self._runs()
        out = await self._ask(
            f"lens: {name}",
            pr_review_system,
            lambda: pr_review_prompt(
                pr_lens(name), self._sources, self._brief, self._instructions, package, pr_text
            ),
            LENS_SCHEMA,
            runs,
        )
        found = [_new(f, runs, f"reviewer:{name}") for f in cast(list[object], out["findings"])]
        return LensReview(name, found, [str(u) for u in cast(list[object], out["unchecked"])])

    async def verify(
        self, package: str, findings: str
    ) -> tuple[dict[str, VerifyEntry], list[list[str]]]:
        """The verifier's entries by finding id, then its groups of duplicate ids."""
        out = await self._ask(
            "verify",
            verify_system,
            lambda: verify_prompt(
                self._sources, self._brief, self._instructions, package, findings
            ),
            VERIFY_SCHEMA,
            self._runs(),
        )
        entries = {
            str(e["id"]): VerifyEntry(
                cast(Literal["keep", "drop"], e["decision"]),
                cast(Severity, e["severity"]),
                str(e["reason"]),
                cast('Literal["wrong_expected", "not_real_use"] | None', e["proof_wrong"]),
            )
            for e in cast(list[dict[str, object]], out["entries"])
        }
        groups = [[str(i) for i in g] for g in cast(list[list[object]], out["duplicates"])]
        return entries, groups

    async def brief(
        self, work_order: str, package: str, findings: str, gate: str, calls: str, tests: str
    ) -> dict[str, object]:
        """The review brief of one pull request head, as the schema shapes it."""
        return await self._ask(
            "brief",
            review_brief_system,
            lambda: review_brief_prompt(
                work_order, self._sources, package, findings, gate, calls, tests
            ),
            BRIEF_SCHEMA,
            None,  # it judges nothing
        )

    async def answer(
        self, finding: FindingRow, dispute: str, package: str = ""
    ) -> tuple[bool, str]:
        """(accepted, reason). A lens finding goes back to its lens (`reviewer:<lens>`); the
        reviewer's own finding has an empty lens. One in `JUDGED_BY_CHANGE` is judged by the
        brief and the `package` of the run's own change, a decision finding by the text of its
        decision."""
        text = findings_text([finding])
        own = finding.source in JUDGED_BY_CHANGE or ":" not in finding.source
        lens = "" if own else finding.source.removeprefix("reviewer:")

        def prompt() -> str:
            if finding.source in JUDGED_BY_CHANGE:
                red = finding.source == RED_PROOF
                fill = dispute_red_proof_prompt if red else dispute_planted_bug_prompt
                return fill(self._sources, self._brief, self._instructions, package, text, dispute)
            if finding.source == DECISION:
                return dispute_decision_prompt(
                    self._sources, self._brief, self._instructions, text, dispute
                )
            return dispute_answer_prompt(
                pr_lens(lens) if lens else "", self._sources, self._instructions, text, dispute
            )

        system = pr_review_system if lens else code_review_system
        out = await self._ask("answer", system, prompt, DISPUTE_SCHEMA, self._runs())
        return out["decision"] == "accept", str(out["reason"])
