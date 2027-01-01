import json
from collections.abc import Awaitable, Callable
from pathlib import Path
from uuid import UUID, uuid4

import pytest

from meridian.application.assistants.budget import Limits, ReadBudget
from meridian.application.assistants.engine import EngineTool, EngineTurn
from meridian.application.assistants.prompts import (
    code_fix_prompt,
    code_fresh_prompt,
    code_review_prompt,
    code_review_system,
    code_system,
    dispute_answer_prompt,
    dispute_decision_prompt,
    dispute_planted_bug_prompt,
    dispute_red_proof_prompt,
    pr_lens,
    pr_review_system,
    re_review_prompt,
    review_brief_system,
    verify_prompt,
    verify_system,
)
from meridian.application.assistants.sources import SourceReads
from meridian.application.development.ports import (
    DECISION,
    PLANTED_BUG,
    RED_PROOF,
    FindingRow,
    NewFinding,
)
from meridian.application.development.review import (
    BRIEF_SCHEMA,
    DISPUTE_SCHEMA,
    Review,
    Reviewer,
    SpecEntry,
    VerifyEntry,
    findings_text,
    spec_findings,
)
from meridian.application.development.reviewsession import VERB, ReviewFailed
from meridian.application.development.runs import Runs, _Done


class _Runs(Runs):
    """The runs of a session that ran one command; `log` gets the close."""

    def __init__(self, log: list[str], error: Exception | None = None) -> None:
        super().__init__(
            None, None, "abc123", allowed_domains=(), swift_temp=True, hide=(),  # type: ignore[arg-type]
            budget=ReadBudget(),
        )  # fmt: skip
        self._done[1] = _Done("python p.py", [], 0, "run 1: exit 0\nrefund 10000")
        self.log, self.error = log, error

    async def close(self) -> None:
        self.log.append("runs")
        if self.error is not None:
            raise self.error


class _Session:
    def __init__(
        self, outputs: list[dict[str, object] | None], prompts: list[str], log: list[str]
    ) -> None:
        self.outputs, self.prompts, self.log = outputs, prompts, log

    async def turn(self, prompt: str) -> EngineTurn:
        self.prompts.append(prompt)
        out = self.outputs.pop(0)
        return EngineTurn(out is not None, out, None if out else "none", {})

    async def close(self) -> None:
        self.log.append("session")


class _Engine:
    def __init__(self, *outputs: dict[str, object] | None) -> None:
        self.outputs, self.opened, self.prompts = list(outputs), [], []
        self.log: list[str] = []  # what was closed, in order
        self.runs_error: Exception | None = None  # what the close of the runs raises

    async def open_session(self, **kwargs: object) -> _Session:
        self.opened.append(kwargs)
        return _Session(self.outputs, self.prompts, self.log)


def _reviewer(engine: _Engine, tmp_path: Path, attempts: int = 2) -> Reviewer:
    reads = SourceReads({"repo": (tmp_path, "abc123")}, {"repo": "https://example.com/r.git"})
    return Reviewer(
        engine,  # type: ignore[arg-type]
        "opus",
        reads,
        brief="THE BRIEF",
        instructions="BASE RULES",
        limits=Limits(max_attempts=attempts),
        runs=lambda: _Runs(engine.log, engine.runs_error),
    )


def _row(id: UUID | None = None, **kw: object) -> FindingRow:
    base: dict[str, object] = {
        "id": id or uuid4(), "run_id": uuid4(), "stage": "pre_pr", "round": 1, "source": "reviewer",
        "severity": "important", "path": "a.py", "line": 3, "quote": "x = 1",
        "scenario": "it breaks", "why": "", "detail": {}, "state": "open", "raised_sha": None,
        "closed_sha": None, "dispute": None, "answer": None,
    }  # fmt: skip
    return FindingRow(**{**base, **kw})  # type: ignore[arg-type]


_FINDING = {
    "severity": "important", "path": "a.py", "line": 3, "quote": "x = 1",
    "scenario": "s", "why": "w", "proof": None,
}  # fmt: skip
_READS = ["list_files", "read_file", "search"]
_EMPTY: dict[str, dict[str, object]] = {
    "review": {"spec": [], "findings": []},
    "re_review": {"verdicts": [], "new": []},
    "lens": {"findings": [], "unchecked": []},
    "verify": {"entries": [], "duplicates": []},
    "answer": {"decision": "keep", "reason": "r"},
}
_ASKS: dict[str, Callable[[Reviewer], Awaitable[object]]] = {
    "review": lambda r: r.review("r", [], "p"),
    "re_review": lambda r: r.re_review([], "p", "r"),
    "lens": lambda r: r.lens("data", "p", "t"),
    "verify": lambda r: r.verify("p", "[]"),
    "answer": lambda r: r.answer(_row(), "d"),
}


@pytest.mark.parametrize("kind", list(_ASKS))
async def test_each_judging_session_can_run_and_closes_its_runs_first(
    tmp_path: Path, kind: str
) -> None:
    engine = _Engine(_EMPTY[kind], None, None)
    await _ASKS[kind](_reviewer(engine, tmp_path))
    assert [t.name for t in engine.opened[0]["tools"]] == [*_READS, "run"]  # type: ignore[attr-defined]
    assert engine.log == ["runs", "session"]
    with pytest.raises(ReviewFailed):
        await _ASKS[kind](_reviewer(engine, tmp_path))
    assert engine.log == ["runs", "session"] * 2


async def test_the_session_closes_when_the_close_of_the_runs_raises(tmp_path: Path) -> None:
    engine = _Engine(_EMPTY["review"])
    engine.runs_error = OSError("the clone")
    with pytest.raises(OSError, match="the clone"):
        await _reviewer(engine, tmp_path).review("r", [], "p")
    assert engine.log == ["runs", "session"]


_PROOF = {"run": 1, "line": "refund 10000", "expected": "at most 5000"}


@pytest.mark.parametrize("kind", ["review", "re_review", "lens"])
@pytest.mark.parametrize(
    ("proof", "detail"),
    [
        (None, {}),
        (
            _PROOF,
            {
                "proof": {
                    "command": "python p.py", "files": [], "line": "refund 10000",
                    "expected": "at most 5000", "exit": 0, "output": "run 1: exit 0\nrefund 10000",
                }
            },
        ),
        (_PROOF | {"line": "refund 1"}, {"proof_refused": "run 1 does not have this line"}),
        (_PROOF | {"run": 2}, {"proof_refused": "there is no run 2 in this session"}),
    ],
)  # fmt: skip
async def test_the_proof_of_a_finding_is_checked_and_changes_nothing_else(
    tmp_path: Path, kind: str, proof: object, detail: dict[str, object]
) -> None:
    key = "new" if kind == "re_review" else "findings"
    engine = _Engine(_EMPTY[kind] | {key: [_FINDING | {"proof": proof}]})
    got = await _ASKS[kind](_reviewer(engine, tmp_path))
    source = "reviewer:data" if kind == "lens" else "reviewer"
    assert getattr(got, key) == [
        NewFinding(source, "important", "s", "w", "a.py", 3, "x = 1", detail)
    ]


async def test_a_review_session_reads_the_clone_with_the_reviewers_profile(tmp_path: Path) -> None:
    engine = _Engine({"spec": [], "findings": []})
    await _reviewer(engine, tmp_path).review("THE REPORT", [], "THE PACKAGE")
    [opened] = engine.opened
    assert opened["profile"] == "opus" and opened["verb"] == "code-review"
    assert [t.name for t in opened["tools"]] == [*_READS, "run"]  # type: ignore[attr-defined]
    assert isinstance(opened["tools"][0], EngineTool)  # type: ignore[index]
    assert opened["system_prompt"] == code_review_system()
    prompt = engine.prompts[0]
    assert all(s in prompt for s in ("THE BRIEF", "BASE RULES", "THE PACKAGE", "- repo@abc123"))


async def test_the_review_output_becomes_spec_entries_and_findings(tmp_path: Path) -> None:
    engine = _Engine(
        {
            "spec": [{"ref": "R1", "met": True, "where": "a.py:3", "note": "ok"}],
            "findings": [_FINDING],
        }
    )
    review = await _reviewer(engine, tmp_path).review("r", [], "p")
    assert review.spec == [SpecEntry("R1", True, "a.py:3", "ok")]
    assert review.findings == [NewFinding("reviewer", "important", "s", "w", "a.py", 3, "x = 1")]


def test_an_unmet_spec_entry_without_a_finding_becomes_one() -> None:
    review = Review(
        spec=[
            SpecEntry("R1", False, "a.py:3", "missing"),
            SpecEntry("R2", False, "b.py:9", "missing too"),
            SpecEntry("R3", True, None, "fine"),
        ],
        findings=[NewFinding("reviewer", "important", "s", path="a.py", line=3)],
    )
    [f] = spec_findings(review)
    assert (f.source, f.severity, f.scenario) == ("reviewer", "important", "R2: missing too")
    assert f.detail == {"spec": "R2"}


async def test_a_re_review_sorts_each_id_and_ignores_an_unknown_id(tmp_path: Path) -> None:
    a, b = _row(), _row()
    engine = _Engine(
        {
            "verdicts": [
                {"id": str(a.id), "verdict": "addressed", "note": "gone"},
                {"id": str(b.id), "verdict": "not_addressed", "note": "still"},
                {"id": str(uuid4()), "verdict": "addressed", "note": "who?"},
            ],
            "new": [_FINDING],
        }
    )
    result = await _reviewer(engine, tmp_path).re_review([a, b], "FIXDIFF", "r")
    assert result.addressed == {a.id: "gone"} and result.not_addressed == {b.id: "still"}
    assert [f.scenario for f in result.new] == ["s"]
    assert "FIXDIFF" in engine.prompts[0] and str(a.id) in engine.prompts[0]


@pytest.mark.parametrize(("decision", "accepted"), [("accept", True), ("keep", False)])
async def test_a_dispute_answer_is_accept_or_keep(
    tmp_path: Path, decision: str, accepted: bool
) -> None:
    engine = _Engine({"decision": decision, "reason": "a.py:3 decides"})
    got = await _reviewer(engine, tmp_path).answer(_row(), "the guard is at a.py:2")
    assert got == (accepted, "a.py:3 decides")
    assert "the guard is at a.py:2" in engine.prompts[0]


async def test_no_structured_output_after_the_attempts_raises(tmp_path: Path) -> None:
    engine = _Engine(None, None)
    with pytest.raises(ReviewFailed):
        await _reviewer(engine, tmp_path, attempts=2).review("r", [], "p")
    assert len(engine.prompts) == 2


async def test_a_retry_can_succeed(tmp_path: Path) -> None:
    engine = _Engine(None, {"spec": [], "findings": []})
    assert (await _reviewer(engine, tmp_path).review("r", [], "p")).findings == []


def test_the_prompts_of_the_reviewers_say_how_to_run_and_to_prove() -> None:
    systems = [code_review_system(), pr_review_system(), verify_system()]
    disputes = [
        dispute_answer_prompt("", "s", "i", "{}", "d"),
        dispute_red_proof_prompt("s", "b", "i", "p", "{}", "d"),
        dispute_planted_bug_prompt("s", "b", "i", "p", "{}", "d"),
    ]
    for text in systems:
        assert "## How to run code" in text and "the run time is used" in text
    for text in systems[:2]:
        assert "`refund 10000`" in text and "`proof: null`" in text
    for text in (*systems, *disputes):
        said = " ".join(text.split())
        assert "You only read" not in said and "You cannot run" not in said


def test_each_prompt_with_a_proven_finding_says_what_proven_by_is() -> None:
    verifier, coder = verify_system(), code_system()
    for text in (
        verifier, coder, verify_prompt("s", "b", "i", "p", "[]"),
        re_review_prompt("s", "b", "i", "[]", "fp", "r"),
        dispute_answer_prompt("", "s", "i", "{}", "d"),
        code_fix_prompt(1, 3, "[]", "", "Docker: no."), code_fresh_prompt(1, 1, 3, "b.md", "r.json", "main", "[]", "", "Docker: no."),
    ):  # fmt: skip
        assert "`proven_by`" in text
    assert "`wrong_expected`" in verifier and "`not_real_use`" in verifier
    assert "proof is the strongest" not in verifier
    assert "do not run tests" not in " ".join(coder.split())


def test_findings_text_is_json_with_detail_only_for_some_sources() -> None:
    assert findings_text([]) == "[]"
    text = findings_text([_row(source="ci", detail={"tail": "boom"}), _row(detail={"x": 1})])
    assert '"tail": "boom"' in text and '"x"' not in text and '"scenario"' in text


def test_findings_text_gives_the_decision_and_the_refused_exception() -> None:
    detail = {"decision_id": "d1", "decision": "- d1: Retry (context: s)", "seen": ["d1"]}
    rows = [
        _row(source="decision", detail=detail),
        _row(source="decision", detail={**detail, "refused": True}),
        _row(),
    ]
    first, refused, other = json.loads(findings_text(rows))
    assert first["decision"] == "- d1: Retry (context: s)" and "refused" not in first
    assert (refused["decision"], refused["refused"]) == (first["decision"], True)
    assert other.keys() == first.keys() - {"decision"}


def test_findings_text_gives_the_hand_over_and_the_refusal_of_each_finding() -> None:
    handed = {"taker": "tester", "handed_over": "the test has a wrong import"}
    rows = [_row(detail=handed), _row(source="gate:scenario-test", detail={"refused": True})]
    reviewer, red = json.loads(findings_text(rows))
    assert reviewer["handed_over"] == "the test has a wrong import" and "detail" not in reviewer
    assert red["refused"] is True


def test_both_fix_prompts_give_the_rule_of_a_decision_and_the_known_exceptions() -> None:
    def prompts(exceptions: str) -> list[str]:
        return [
            code_fix_prompt(1, 3, "[]", exceptions, "Docker: no."),
            code_fresh_prompt(1, 1, 3, "b.md", "r.json", "main", "[]", exceptions, "Docker: no."),
        ]

    for text in prompts("- a.py:1, decision d1: no retry (reason: once)"):
        said = " ".join(text.split())
        assert "A `decision` finding" in said and "do not decide it" in said
        assert "`refused`" in said and "may not dispute it" in said
        assert 'part "Answers"' in said and "do not undo it" in said and "quote the answer" in said
        assert "read them together" in said
        assert "- a.py:1, decision d1: no retry (reason: once)" in text and "None." not in text
    for text in prompts(""):
        assert "# The known exceptions" in text and "\nNone.\n" in text


def test_findings_text_gives_the_proof() -> None:
    text = "def cap():\n    if True:\n        print('refund', 10000)\n\n\ncap()\n"
    proof = {
        "command": "cd src &&  python p.py\n", "files": [{"path": "src/p.py", "text": text}],
        "line": "refund 10000", "expected": "at most 5000", "exit": 0,
        "output": "run 1: exit 0\nrefund 10000",
    }  # fmt: skip
    rows = [_row(detail={"proof": proof}), _row(), _row(detail={"proof_refused": "no run 2"})]
    proven, plain, refused = json.loads(findings_text(rows))
    assert proven["proven_by"] == proof and "proof" not in proven
    assert plain.keys() == refused.keys() == proven.keys() - {"proven_by"}


def test_each_prompt_function_fills_every_name() -> None:
    texts = [
        code_review_system(),
        code_review_prompt("s", "b", "r", "i", "[]", "p"),
        re_review_prompt("s", "b", "i", "[]", "fp", "r"),
        dispute_answer_prompt("lens", "s", "i", "{}", "d"),
        dispute_red_proof_prompt("s", "b", "i", "p", "{}", "d"),
        dispute_planted_bug_prompt("s", "b", "i", "p", "{}", "d"),
        dispute_decision_prompt("s", "b", "i", "{}", "d"),
        code_fix_prompt(1, 3, "[]", "", "Docker: no."),
        code_fresh_prompt(1, 1, 3, "b.md", "r.json", "main", "[]", "", "Docker: no."),
    ]
    assert all("$" not in t.replace("$HOME", "") for t in texts), [t for t in texts if "$" in t]


@pytest.mark.parametrize(
    ("where", "found"),
    [("a.py:3", False), ("a.py:9", True), ("a.py", True), (None, True)],
)
def test_a_spec_entry_is_covered_only_by_a_finding_at_its_exact_line(
    where: str | None, found: bool
) -> None:
    review = Review(
        spec=[SpecEntry("R1", False, where, "missing")],
        findings=[NewFinding("reviewer", "important", "s", path="a.py", line=3)],
    )
    assert bool(spec_findings(review)) is found


def test_a_problem_outside_the_task_covers_no_spec_entry() -> None:
    review = Review(
        spec=[SpecEntry("R1", False, "a.py:3", "missing")],
        findings=[NewFinding("reviewer", "pre_existing", "s", path="a.py", line=3)],
    )
    assert [f.severity for f in spec_findings(review)] == ["important"]


async def test_a_re_review_ends_each_id_in_one_dict(tmp_path: Path) -> None:
    a, b, c = _row(), _row(), _row()
    engine = _Engine(
        {
            "verdicts": [
                {"id": str(a.id), "verdict": "not_addressed", "note": "first"},
                {"id": str(a.id), "verdict": "addressed", "note": "last"},
                {"id": str(b.id), "verdict": "not_addressed", "note": "still"},
            ],
            "new": [],
        }
    )
    result = await _reviewer(engine, tmp_path).re_review([a, b, c], "F", "r")
    assert result.addressed == {a.id: "last"}
    assert result.not_addressed == {b.id: "still", c.id: "no verdict"}


async def test_a_lens_review_gives_findings_with_the_lens_source_and_unchecked(
    tmp_path: Path,
) -> None:
    engine = _Engine({"findings": [_FINDING], "unchecked": ["callers: read budget"]})
    got = await _reviewer(engine, tmp_path).lens("security", "PKG", "PRTEXT")
    assert got.lens == "security" and got.unchecked == ["callers: read budget"]
    assert [(f.source, f.scenario) for f in got.findings] == [("reviewer:security", "s")]
    [opened] = engine.opened
    assert opened["system_prompt"] == pr_review_system() and opened["verb"] == "code-review"
    assert "PKG" in engine.prompts[0] and "PRTEXT" in engine.prompts[0]
    assert pr_lens("security") in engine.prompts[0]


async def test_verify_gives_entries_by_id_and_the_duplicate_groups(tmp_path: Path) -> None:
    out = {
        "entries": [
            {"id": "a", "decision": "keep", "severity": "nit", "reason": "a.py:3",
             "proof_wrong": None},
            {"id": "b", "decision": "drop", "severity": "important", "reason": "guard",
             "proof_wrong": "not_real_use"},
        ],
        "duplicates": [["a", "b"]],
    }  # fmt: skip
    engine = _Engine(out)
    entries, dups = await _reviewer(engine, tmp_path).verify("PKG", "FINDINGS")
    assert entries == {
        "a": VerifyEntry("keep", "nit", "a.py:3"),
        "b": VerifyEntry("drop", "important", "guard", "not_real_use"),
    }
    assert dups == [["a", "b"]]
    assert engine.opened[0]["verb"] == "code-review" and "FINDINGS" in engine.prompts[0]


async def test_a_lens_findings_dispute_answer_uses_the_lens_and_the_pr_review_system_prompt(
    tmp_path: Path,
) -> None:
    engine = _Engine({"decision": "keep", "reason": "r"})
    await _reviewer(engine, tmp_path).answer(_row(source="reviewer:data"), "d")
    [opened] = engine.opened
    assert opened["system_prompt"] == pr_review_system() and opened["verb"] == "code-review"
    assert pr_lens("data") in engine.prompts[0]


async def test_a_reviewer_findings_dispute_answer_is_unchanged(tmp_path: Path) -> None:
    engine = _Engine({"decision": "keep", "reason": "r"})
    await _reviewer(engine, tmp_path).answer(_row(), "d")
    [opened] = engine.opened
    assert opened["system_prompt"] == code_review_system() and opened["verb"] == "code-review"


@pytest.mark.parametrize(("decision", "accepted"), [("accept", True), ("keep", False)])
@pytest.mark.parametrize(
    ("source", "title"),
    [(RED_PROOF, "# A dispute of a red proof"), (PLANTED_BUG, "# A dispute of a planted bug")],
)
async def test_the_dispute_of_a_finding_judged_by_the_change_has_the_brief_and_the_diff(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, source: str, title: str, decision: str,
    accepted: bool,
) -> None:  # fmt: skip
    monkeypatch.setattr("meridian.application.development.review.pr_lens", lambda name: 1 / 0)
    engine = _Engine({"decision": decision, "reason": "`R1` moves it"})
    row = _row(source=source, scenario="THE FINDING", detail={"command": "THE COMMAND"})
    got = await _reviewer(engine, tmp_path).answer(row, "THE DISPUTE", "THE PACKAGE")
    assert got == (accepted, "`R1` moves it")
    [opened], [prompt] = engine.opened, engine.prompts
    assert opened["system_prompt"] == code_review_system()
    assert opened["output_schema"] == DISPUTE_SCHEMA and opened["verb"] == VERB
    assert prompt.startswith(title)
    for part in (
        "THE BRIEF", "BASE RULES", "THE PACKAGE", "THE FINDING", "THE COMMAND", "THE DISPUTE",
        "- repo@abc123",
    ):  # fmt: skip
        assert part in prompt


async def test_the_dispute_of_a_decision_has_the_brief_and_the_text_of_the_decision(
    tmp_path: Path,
) -> None:
    engine = _Engine({"decision": "keep", "reason": "a.py:3 calls once"})
    row = _row(source=DECISION, scenario="THE FINDING", detail={"decision": "THE DECISION"})
    got = await _reviewer(engine, tmp_path).answer(row, "THE DISPUTE")
    assert got == (False, "a.py:3 calls once")
    [opened], [prompt] = engine.opened, engine.prompts
    assert opened["system_prompt"] == code_review_system()
    assert opened["output_schema"] == DISPUTE_SCHEMA and opened["verb"] == VERB
    for part in (
        "THE BRIEF", "BASE RULES", "THE FINDING", "THE DECISION", "THE DISPUTE", "- repo@abc123",
    ):  # fmt: skip
        assert part in prompt
    assert "Give only the answer field `decision`" in " ".join(prompt.split())
    assert "Read them together" in prompt


@pytest.mark.parametrize("source", ["reviewer", "reviewer:data"])
async def test_the_dispute_of_a_reviewers_finding_keeps_its_prompt(
    tmp_path: Path, source: str
) -> None:
    engine = _Engine({"decision": "keep", "reason": "r"})
    reviewer, row = _reviewer(engine, tmp_path), _row(source=source)
    await reviewer.answer(row, "d")
    lens = pr_lens("data") if source == "reviewer:data" else ""
    assert engine.prompts == [
        dispute_answer_prompt(lens, reviewer._sources, "BASE RULES", findings_text([row]), "d")
    ]


async def test_brief_asks_once_with_the_brief_prompts(tmp_path: Path) -> None:
    out = {
        "overview": "o",
        "tests": "t",
        "security": "s",
        "effort": 2,
        "effort_why": "w",
        "walk": [],
    }
    engine = _Engine(out)
    got = await _reviewer(engine, tmp_path).brief("WO", "PKG", "FINDS", "GATE", "CALLS", "TESTS")
    [opened] = engine.opened
    assert got == out and len(engine.prompts) == 1
    assert [t.name for t in opened["tools"]] == _READS  # it judges nothing: no `run`
    assert engine.log == ["session"]
    assert opened["system_prompt"] == review_brief_system() and opened["verb"] == VERB
    assert all(x in engine.prompts[0] for x in ("WO", "PKG", "FINDS", "GATE", "CALLS", "TESTS"))
    assert BRIEF_SCHEMA["required"] == [
        "overview",
        "tests",
        "security",
        "effort",
        "effort_why",
        "walk",
    ]
