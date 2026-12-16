"""The reviewer of a change before the pull request (MERIDIAN-154): one fresh session for each
review, re-review or dispute answer. It reads the clone through the source tools, runs commands
at its head (MERIDIAN-170) and gives structured output; the service decides what the output does
to the run."""

import json
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from typing import Literal, cast
from uuid import UUID, uuid4

from meridian.application.assistants.budget import Limits
from meridian.application.assistants.engine import AgentEngine, EngineTool
from meridian.application.assistants.prompts import (
    code_review_prompt,
    code_review_system,
    dispute_answer_prompt,
    dispute_red_proof_prompt,
    pr_lens,
    pr_review_prompt,
    pr_review_system,
    re_review_prompt,
    retry_prompt,
    review_brief_prompt,
    review_brief_system,
    verify_prompt,
    verify_system,
)
from meridian.application.assistants.sessions import attempt_numbers, source_lines
from meridian.application.assistants.sources import TOOL_SPECS, SourceReads
from meridian.application.development.ports import RED_PROOF, FindingRow, NewFinding, Severity
from meridian.application.development.runs import Runs

VERB = "code-review"
LENSES = ("correctness", "spec", "security", "data", "concurrency")
_TEXT: dict[str, object] = {"type": "string"}
_FINDING: dict[str, object] = {
    "type": "object",
    "additionalProperties": False,
    "required": ["severity", "path", "line", "quote", "scenario", "why", "proof"],
    "properties": {
        "severity": {"enum": ["important", "nit", "pre_existing"]},
        "path": _TEXT,
        "line": {"type": "integer"},
        "quote": _TEXT,
        "scenario": _TEXT,
        "why": _TEXT,
        "proof": {
            "anyOf": [
                {
                    "type": "object",
                    "additionalProperties": False,
                    "required": ["run", "line", "expected"],
                    "properties": {"run": {"type": "integer"}, "line": _TEXT, "expected": _TEXT},
                },
                {"type": "null"},
            ]
        },
    },
}


def _object(**properties: object) -> dict[str, object]:
    return {
        "type": "object",
        "additionalProperties": False,
        "required": list(properties),
        "properties": properties,
    }


def _list(item: dict[str, object]) -> dict[str, object]:
    return {"type": "array", "items": item}


REVIEW_SCHEMA = _object(
    spec=_list(
        _object(ref=_TEXT, met={"type": "boolean"}, where={"type": ["string", "null"]}, note=_TEXT)
    ),
    findings=_list(_FINDING),
)
RE_REVIEW_SCHEMA = _object(
    verdicts=_list(_object(id=_TEXT, verdict={"enum": ["addressed", "not_addressed"]}, note=_TEXT)),
    new=_list(_FINDING),
)
LENS_SCHEMA = _object(findings=_list(_FINDING), unchecked=_list(_TEXT))
VERIFY_SCHEMA = _object(
    entries=_list(
        _object(
            id=_TEXT,
            decision={"enum": ["keep", "drop"]},
            severity={"enum": ["important", "nit", "pre_existing"]},
            reason=_TEXT,
            proof_wrong={"enum": ["wrong_expected", "not_real_use", None]},
        )
    ),
    duplicates=_list(_list(_TEXT)),
)
BRIEF_SCHEMA = _object(
    overview=_TEXT,
    tests=_TEXT,
    security=_TEXT,
    effort={"type": "integer", "minimum": 1, "maximum": 5},
    effort_why=_TEXT,
    walk=_list(_object(path=_TEXT, group=_TEXT, sentence=_TEXT)),
)
DISPUTE_SCHEMA = _object(decision={"enum": ["accept", "keep"]}, reason=_TEXT)


class ReviewFailed(Exception):
    """The reviewer gave no structured output in any attempt."""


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
        rows.append(row)
    return json.dumps(rows, indent=2)


def spec_findings(review: Review) -> list[NewFinding]:
    """One Important finding for each unmet spec entry that no finding of the reviewer covers
    at the exact `path:line` of its `where`."""
    covered = {f"{f.path}:{f.line}" for f in review.findings}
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
        self._engine, self._profile, self._reads = engine, profile, reads
        self._brief, self._instructions, self._limits = brief, instructions, limits
        self._runs = runs

    async def _ask(
        self,
        system: str,
        prompt: str,
        schema: dict[str, object],
        runs: Runs | None,
        verb: str = VERB,
    ) -> dict[str, object]:
        """One fresh session, with the tool `run` when it has `runs`; a turn with no output is
        tried again in it. After it, no command runs and the clone is at its head."""
        session = await self._engine.open_session(
            session_id=str(uuid4()),
            system_prompt=system,
            output_schema=schema,
            tools=[
                *(
                    EngineTool(
                        s.name, s.description, s.input_schema, getattr(self._reads, s.method)
                    )
                    for s in TOOL_SPECS
                ),
                *([runs.tool] if runs else []),
            ],
            verb=verb,
            profile=self._profile,
        )
        try:
            reason = ""
            for _ in attempt_numbers(self._limits.max_attempts):
                turn = await session.turn(retry_prompt(reason) if reason else prompt)
                if turn.ok and turn.structured_output is not None:
                    return turn.structured_output
                reason = turn.reason or "no structured output"
            raise ReviewFailed(reason)
        finally:
            try:
                if runs:
                    await runs.close()
            finally:
                await session.close()

    @property
    def _sources(self) -> str:
        return source_lines(self._reads)

    async def review(self, report: str, known: Sequence[FindingRow], package: str) -> Review:
        runs = self._runs()
        out = await self._ask(
            code_review_system(),
            code_review_prompt(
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
            code_review_system(),
            re_review_prompt(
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
            pr_review_system(),
            pr_review_prompt(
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
            verify_system(),
            verify_prompt(self._sources, self._brief, self._instructions, package, findings),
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
            review_brief_system(),
            review_brief_prompt(work_order, self._sources, package, findings, gate, calls, tests),
            BRIEF_SCHEMA,
            None,  # it judges nothing
        )

    async def answer(
        self, finding: FindingRow, dispute: str, package: str = ""
    ) -> tuple[bool, str]:
        """(accepted, reason). A lens finding goes back to its lens (`reviewer:<lens>`); the
        reviewer's own finding has an empty lens. A red proof finding is judged by the brief and
        the `package` of the run's own change."""
        text = findings_text([finding])
        if finding.source == RED_PROOF:
            system = code_review_system()
            prompt = dispute_red_proof_prompt(
                self._sources, self._brief, self._instructions, package, text, dispute
            )
        else:
            lens = finding.source.removeprefix("reviewer:") if ":" in finding.source else ""
            system = pr_review_system() if lens else code_review_system()
            prompt = dispute_answer_prompt(
                pr_lens(lens) if lens else "", self._sources, self._instructions, text, dispute
            )
        out = await self._ask(system, prompt, DISPUTE_SCHEMA, self._runs())
        return out["decision"] == "accept", str(out["reason"])
