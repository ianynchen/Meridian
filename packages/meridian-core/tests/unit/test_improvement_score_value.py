"""The score of a replayed review and the match of its findings with known defects (MERIDIAN-259)."""

import json
import re
from datetime import UTC, datetime
from typing import Any, cast
from uuid import UUID, uuid4

import pytest
from test_pin_propose import Engine, Session, ok

from meridian.application.assistants.engine import EngineTurn
from meridian.application.assistants.prompts import part_texts
from meridian.application.docmodel import load_declaration
from meridian.application.improvement.cases import control_cases
from meridian.application.improvement.defects import DefectMatcher
from meridian.application.improvement.findings import PlacedFinding, placed
from meridian.application.improvement.score import Fault, score_of
from meridian.application.ports import AppraisalRow
from meridian.domain.authoring import StoredContent

DEFECTS = {"D1": "Two definitions of a late book.", "D2": "GOAL-ACME-003 has no metric."}
FINDINGS = [
    PlacedFinding("[testable] The metric gives no number.", "prd", "GOAL-ACME-003", "id: G-text"),
    PlacedFinding("Nobody pays the fine.", "frd", "Features", ""),
]


def row(view: Any = "raised", **over: Any) -> AppraisalRow:
    answers = {"need": "decision", "document": "prd", "form": "good"} if view == "raised" else {}
    return AppraisalRow(**{
        "id": uuid4(), "document_id": uuid4(), "view": view, "run_id": uuid4(),
        "thread_id": uuid4() if view == "raised" else None, "session_id": "s", "topic": "T?",
        "reason": "R.", "quote": "", "need": None, "document": None, "form": None,
        "missed": None, "threads": (), "sure": True, "created_at": datetime.now(UTC),
        **answers, **over,
    })  # fmt: skip


def notes_of(rows: list[AppraisalRow]) -> dict[UUID, str]:
    return {r.thread_id: f"note {n}" for n, r in enumerate(rows) if r.thread_id is not None}


BAD = [
    {"form": "wrong-document"}, {"form": "question-for-a-correction"}, {"form": "wrong-person"},
    {"need": "nothing"},
]  # fmt: skip


@pytest.mark.parametrize(
    ("useful", "bad", "not_asked", "not_found", "value"),
    [(7, 4, 2, 0, 0.7), (0, 0, 0, 0, 1.0), (0, 0, 0, 5, 0.0), (5, 0, 0, 0, 1.0)],
)
def test_the_value_of_a_review(
    useful: int, bad: int, not_asked: int, not_found: int, value: float
) -> None:
    rows = [
        *(row() for _ in range(useful)),
        *(row(**answers) for answers in BAD[:bad]),
        row(need="not-decided"),
        row("round"),
        *(row("not-asked") for _ in range(not_asked)),
        row("later-text"),
    ]
    defects = {f"D{n}": "A defect." for n in range(not_found)}
    score = score_of(rows, notes_of(rows), defects, frozenset(), 0.5)
    assert score.value == pytest.approx(value)
    assert (score.items, score.useful, score.bad) == (useful + bad, useful, bad)
    assert (score.not_asked, score.not_decided, score.cost_usd) == (not_asked, 1, 0.5)
    assert len(score.faults) == bad + not_asked + not_found


def test_each_fault_has_the_text_and_the_reason() -> None:
    rows = [
        row(),
        row(form="no-options", reason="It has no choice."),
        row(need="nothing", form="wrong-document", reason="It is settled."),
        row("not-asked", topic="Who pays?", reason="It is open."),
    ]
    score = score_of(rows, notes_of(rows), DEFECTS, frozenset({"D1"}), None)
    assert score.faults == (
        Fault("note 1", "no-options", "It has no choice."),
        Fault("note 2", "nothing", "It is settled."),
        Fault("Who pays?", "not-asked", "It is open."),
        Fault("GOAL-ACME-003 has no metric.", "defect-not-found", ""),
    )
    assert score.defects_found == {"D1"}
    assert score.value == pytest.approx(2 / (2 + 2 + 1 + 1))


# -- the match ---------------------------------------------------------------


def matcher(engine: Engine) -> DefectMatcher:
    return DefectMatcher(cast(Any, engine))


def matched(*defects: list[str]) -> EngineTurn:
    return ok({"findings": [{"n": n, "reason": "R.", "defects": d} for n, d in enumerate(defects, 1)]})  # fmt: skip


async def test_one_finding_can_report_two_defects() -> None:
    engine = Engine([matched(["D1", "D2"], [])])
    assert await matcher(engine).found(DEFECTS, FINDINGS) == {"D1", "D2"}
    [opened] = engine.opened
    assert (opened["verb"], opened["tools"]) == ("match-defects", ())
    assert engine.session is not None and engine.session.closed
    [prompt] = engine.session.prompts
    said = [text for f in FINDINGS for text in (f.note, f.document, f.item, f.text)]
    for text in (*DEFECTS, *DEFECTS.values(), *said):
        assert json.dumps(text) in prompt


async def test_the_match_keeps_the_defects_of_each_finding() -> None:
    engine = Engine([matched([], ["D2"])])
    assert await matcher(engine).matches(DEFECTS, FINDINGS) == [frozenset(), {"D2"}]


@pytest.mark.parametrize(("defects", "findings"), [({}, FINDINGS), (DEFECTS, [])])
async def test_with_nothing_to_match_there_is_no_session(
    defects: dict[str, str], findings: list[PlacedFinding]
) -> None:
    engine = Engine([])
    assert await matcher(engine).found(defects, findings) == frozenset()
    assert engine.opened == []


@pytest.mark.parametrize(
    ("bad", "told"),
    [
        (matched(["D1"]), "each finding"),
        (matched(["D1"], [], []), "each finding"),
        (matched(["D1"], ["D9"]), "D9"),
        (EngineTurn(ok=False, structured_output=None, reason="usage limit", usage={}), "usage limit"),
    ],
)  # fmt: skip
async def test_a_bad_match_raises_and_closes_its_session(bad: EngineTurn, told: str) -> None:
    engine = Engine([bad])
    with pytest.raises(ValueError, match=told):
        await matcher(engine).found(DEFECTS, FINDINGS)
    assert engine.session is not None and engine.session.closed


async def test_an_error_of_the_close_does_not_lose_the_answer(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    async def fails(_: Session) -> None:
        raise OSError("the pipe is closed")

    monkeypatch.setattr(Session, "close", fails)
    assert await matcher(Engine([matched(["D1"], [])])).found(DEFECTS, FINDINGS) == {"D1"}


@pytest.mark.parametrize("name", ["match-defects-system.md", "match-defects.md"])
def test_no_match_prompt_has_an_item_id_of_a_control_case(name: str) -> None:
    contents = json.dumps([[d.content for d in c.documents] for c in control_cases()])
    ids = set(re.findall(r'"id": "([^"]+)"', contents))
    assert "GOAL-ACME-002" in ids
    text = part_texts([name])[name]
    assert [i for i in ids if i in text] == []


# -- the place of a finding ----------------------------------------------------


def test_the_place_of_a_finding() -> None:
    [document] = next(c for c in control_cases() if c.name == "order-tracker").documents
    stored = StoredContent.model_validate(document.content)

    def on(block: object, note: str = "N.") -> PlacedFinding:
        return placed(load_declaration(), stored, str(block), note)

    goal = on(
        stored.structured["goals"][2]["block_id"],
        "No number. [evidence: github.com/a/b@0123456:src/x.py]",
    )
    assert (goal.document, goal.item) == ("prd", "GOAL-ACME-003")
    assert "success_metric: A better experience" in goal.text
    assert "evidence" not in goal.note
    assert "GOAL-ACME-003" in goal.described() and "A better experience" in goal.described()

    persona = on(stored.structured["personas"][0]["block_id"])  # it has no id
    assert persona.item == "Personas" and "name: Clerk" in persona.text
    whole = on(stored.section_headers["business-problem"])  # a finding on the section
    assert whole.item == "Business Problem" and "40 orders shipped" in whole.text
    assert on(stored.section_headers["goals"]).text == ""
