"""The check of the appraisal against the joint answers (MERIDIAN-256): the choice, the sheet of the
owner and the total. No model and no database."""

import json
import sys
from collections import Counter
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, cast
from uuid import uuid4

import pytest
from test_appraisal_checks import answer, group, item, one
from test_pin_propose import Engine

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "evals"))
from appraisal_eval import (
    CHOICE,
    Chosen,
    answers_in,
    block_text,
    candidates,
    check,
    choose,
    dsn_of,
    judgeable,
    loaded,
    round_of,
    saved,
    sheet,
    whole_texts,
)


def exported(doc_type: str, db: str, document: str) -> dict[str, Any]:
    return {
        "id": str(uuid4()), "document_id": document, "kind": "finding", "doc_type": doc_type,
        "doc_title": "Library", "db": db, "origin_document_id": None,
        "raised_on_proposal": None, "raised_on_revision": str(uuid4()),
        "msgs": [{"author": "agent:meridian", "body": "No day."}],
    }  # fmt: skip


def export() -> list[dict[str, Any]]:
    """Three documents of each type in two databases, with ten findings each."""
    return [
        exported(doc_type, f"m_{n % 2}_test", f"{doc_type}-{n}")
        for doc_type in (*CHOICE, "plan")
        for n in range(3)
        for _ in range(10)
    ]


def test_the_choice_has_no_judged_item_and_the_number_of_each_type() -> None:
    items = export()
    judged = {i["id"] for i in items[::2]}
    chosen = choose(candidates(items, judged))
    assert not judged & {i["id"] for i in chosen}
    assert len({i["id"] for i in chosen}) == 25
    assert Counter(i["doc_type"] for i in chosen) == CHOICE
    assert {i["document_id"] for i in chosen} == {f"{t}-{n}" for t in CHOICE for n in range(3)}


def test_the_choice_is_the_same_for_the_same_seed() -> None:
    items = export()
    assert choose(items, seed=1) == choose(items[::-1], seed=1)
    assert choose(items, seed=1) != choose(items, seed=2)


@pytest.mark.parametrize(
    "over",
    [
        {"doc_title": "Acme PRD"},
        {"db": "meridian_integ_test"},
        {"kind": "question"},
        {"origin_document_id": "a child"},
        {"raised_on_revision": None},
        {"msgs": [{"author": "agent:meridian", "body": "Sextant is absent: review-only."}]},
        {"msgs": [{"author": "engine:meridian", "body": "A check of the code."}]},
    ],
)
def test_the_choice_leaves_out_what_the_check_cannot_use(over: dict[str, Any]) -> None:
    bad = [{**exported("prd", "a_test", "bad"), **over} for _ in range(50)]
    assert candidates(bad, set()) == []


def test_too_few_findings_is_an_error() -> None:
    with pytest.raises(ValueError, match="prd"):
        choose([i for i in export() if i["doc_type"] != "prd"])


@pytest.mark.parametrize(
    ("doc_type", "parents", "length", "good"),
    [
        ("prd", [], 3000, True),
        ("prd", [], 2999, False),
        ("frd", ["prd"], 3000, True),
        ("frd", [], 3000, False),
        ("tdd", ["frd"], 3000, False),
        ("low-level-tdd", ["prd", "frd", "tdd"], 3000, True),
        ("low-level-tdd", ["tdd"], 3000, False),
    ],
)
def test_a_finding_needs_the_whole_chain_and_a_text(
    doc_type: str, parents: list[str], length: int, good: bool
) -> None:
    texts = tuple((parent, "Text.") for parent in parents)
    assert judgeable(group(item(), doc_type=doc_type, parents=texts, text="x" * length)) is good


def test_only_a_test_database_is_read_and_only_read() -> None:
    assert "default_transaction_read_only=on" in dsn_of("trial_test")
    with pytest.raises(RuntimeError, match="_test"):
        dsn_of("meridian")


def test_the_sheet_has_the_finding_and_its_block_and_no_answer() -> None:
    raised = item("Which day?", ("human:owner", "REPLY the third day"), state="rejected",
                  state_reason="REASON not now")  # fmt: skip
    text = sheet([Chosen("My library", group(raised))])
    assert "## 1. FRD: My library" in text
    assert "Which day?" in text
    assert "A **late** book gets `one` reminder." in text
    assert "Needed: decision / correction / nothing" in text
    assert "Document: PRD / FRD / TDD / low-level TDD / plan / integration plan" in text
    for hidden in ("REPLY", "REASON", "rejected", "blocking", "GOAL-1", "mdid"):
        assert hidden not in text


def test_the_sheet_links_a_file_with_the_whole_texts_and_no_answer() -> None:
    raised = item("Which day?", ("human:owner", "REPLY the third day"), state="rejected",
                  state_reason="REASON not now")  # fmt: skip
    one = Chosen("My library", group(raised, earlier=(item("EARLIER"),)))
    assert "](finding-01.md)" in sheet([one]) and "EARLIER" not in sheet([one])
    text = whole_texts(1, one)
    assert text.index("GOAL-1") < text.index("The product lends books.")
    for hidden in ("REPLY", "REASON", "EARLIER", "rejected", "blocking", "mdid"):
        assert hidden not in text


def stored(item_id: str, minute: int, kind: str = "finding") -> dict[str, Any]:
    """A thread as an old trial database gives it: it has no `session_id`."""
    at = f"2026-12-01T10:{minute:02}:00Z"
    message = {"id": str(uuid4()), "thread_id": item_id, "body": f"At {minute}.",
               "author": "agent:meridian", "created_at": at}  # fmt: skip
    return {
        "id": item_id, "document_id": str(uuid4()), "block_id": "b2", "kind": kind,
        "severity": "blocking", "class": "missing", "raised_against": None, "state": "open",
        "state_reason": None, "raised_on_proposal": None, "raised_on_revision": str(uuid4()),
        "decided_on_revision": None, "anchor_meta": None, "created_at": at, "reopened_at": None,
        "reopened_reason": None, "msgs": [message],
    }  # fmt: skip


@pytest.mark.parametrize(
    ("verb", "scope", "full", "before"),
    [
        ("review", "full", True, ["At 1."]),
        ("review", "narrow", False, ["At 1."]),
        ("draft", None, True, ["At 1.", "At 6."]),  # not from a review: up to the finding
    ],
)
def test_a_finding_has_its_review_and_the_items_before_it(
    verb: str, scope: str | None, full: bool, before: list[str]
) -> None:
    run = {"id": uuid4(), "verb": verb, "started_at": datetime(2026, 12, 1, 10, 5, tzinfo=UTC),
           "usage": {"review_scope": scope} if scope else None}  # fmt: skip
    found = str(uuid4())
    items = [stored(str(uuid4()), 1), stored(str(uuid4()), 2, "confirmation"),
             stored(str(uuid4()), 6), stored(found, 7), stored(str(uuid4()), 8)]  # fmt: skip
    of_round = round_of(found, "prd", items, run)
    assert of_round["run_id"] == (run["id"] if verb == "review" else None)
    assert of_round["full"] is full
    assert [i.messages[0].body for i in of_round["earlier"]] == before


def test_the_text_of_a_block_ends_at_the_next_marker() -> None:
    text = "<!-- mdid:a -->\nOne.\n\nTwo.\n\n<!-- mdid:b -->\nThree.\n"
    assert block_text(text, "a") == "One.\n\nTwo."
    assert block_text(text, "b") == "Three."
    with pytest.raises(ValueError, match="block"):
        block_text(text, "c")


SECTIONS = (
    "<!-- mdid:t -->\n# Library\n\n<!-- mdid:g -->\n## Goals\n\n<!-- mdid:a -->\n- One.\n\n"
    "<!-- mdid:b -->\nTwo.\n\n<!-- mdid:e -->\n## Risks\n\n## Later\n\n"
    "<!-- mdid:l -->\n## Last\n\n<!-- mdid:z -->\n"
)


def test_a_finding_on_a_heading_shows_the_section() -> None:
    assert block_text(SECTIONS + "End.\n", "g") == "## Goals\n\n- One.\n\nTwo."
    assert block_text(SECTIONS + "End.\n", "e") == "## Risks\n\n(the section is empty)"
    assert block_text(SECTIONS + "End.\n", "l") == "## Last\n\nEnd."


def test_a_long_section_is_cut_with_a_note() -> None:
    text = block_text(SECTIONS + "x" * 9000, "l")
    assert text.startswith("## Last\n\nxxx")
    assert text.endswith("(cut: the section has 9009 characters, and this is the first 7000)")
    assert text.count("x") < 7000


def test_the_chosen_findings_come_back_from_the_file() -> None:
    chosen = [Chosen("My library", group(item("Which day?"), run_id=None))]
    assert loaded(saved(chosen)) == chosen
    old = json.loads(saved(chosen))
    for field in ("earlier", "full"):  # a file from before these fields
        del old[0]["group"][field]
    assert loaded(json.dumps(old).encode()) == chosen


@pytest.mark.parametrize(
    "raw",
    [
        {"1": {"need": "decision", "document": "prd"}},
        {"1": {"need": "decision", "document": "prd"}, "2": {"need": "decision"}},
        {"1": {"need": "decision", "document": "prd"}, "2": {"need": "maybe", "document": "prd"}},
        {"1": {"need": "decision", "document": "prd"}, "2": {"need": "decision", "document": "x"}},
    ],
)
def test_a_missing_or_wrong_answer_is_an_error(raw: dict[str, Any]) -> None:
    with pytest.raises(ValueError, match="answer 2"):
        answers_in(raw, 2)


class Engines:
    """A new session with the next answer for each finding."""

    def __init__(self, *turns: Any) -> None:
        self._turns = list(turns)

    async def open_session(self, **given: Any) -> Any:
        return await Engine([self._turns.pop(0)]).open_session(**given)


async def checked(right: int) -> bool:
    """The check of 25 findings of reviews, where the agent gives the joint answer for `right`."""
    chosen = [Chosen("L", group(item())) for _ in range(25)]
    given = answers_in({str(n): {"need": "decision", "document": "prd"} for n in range(1, 26)}, 25)
    turns = [
        answer(one(document="prd") if n < right else one(need="correction")) for n in range(25)
    ]
    return await check(chosen, given, cast(Any, Engines(*turns)))


async def test_21_passes_and_20_does_not(capsys: pytest.CaptureFixture[str]) -> None:
    assert await checked(21)
    out = capsys.readouterr().out
    assert out.splitlines()[-1] == "need and document: 21 of 25, pass at 21"
    assert out.count("No text says it.") == 4  # the agent's reason for each difference
    assert not await checked(20)


async def test_nothing_agrees_with_nothing_whatever_the_document() -> None:
    chosen = [Chosen("L", group(item(), run_id=None)) for _ in range(25)]
    given = answers_in({str(n): {"need": "nothing"} for n in range(1, 26)}, 25)
    engine = Engines(*[answer(one(need="nothing", document="tdd")) for _ in range(25)])
    assert await check(chosen, given, cast(Any, engine))


async def test_the_same_need_in_another_document_is_a_difference(
    capsys: pytest.CaptureFixture[str],
) -> None:
    given = answers_in({"1": {"need": "decision", "document": "prd"}}, 1)
    engine = Engines(answer(one(document="frd")))
    assert not await check([Chosen("L", group(item(), run_id=None))], given, cast(Any, engine))
    out = capsys.readouterr().out
    assert "1. joint: decision, prd. agent: decision, frd. No text says it." in out
    assert "need and document: 0 of 1" in out


async def test_a_finding_with_no_result_is_named(capsys: pytest.CaptureFixture[str]) -> None:
    given = answers_in({"1": {"need": "decision", "document": "prd"}}, 1)
    engine = Engines()  # no session opens
    assert not await check([Chosen("L", group(item(), run_id=None))], given, cast(Any, engine))
    assert "1. no result: IndexError" in capsys.readouterr().out
