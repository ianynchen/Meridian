"""The rules of a surprising example (MERIDIAN-295): out of date, "Correct", what to examine."""

from datetime import UTC, datetime
from uuid import uuid4

from docmodel_fixtures import _stored

from meridian.application.authoring.examples import (
    Example,
    added_criterion,
    criterion_change,
    is_current,
    note_of,
    read_of,
    to_examine,
)
from meridian.application.docmodel import load_declaration
from meridian.application.ports import ThreadRow
from meridian.domain.authoring import StoredContent
from meridian.domain.authoring.changes import apply_changes, to_change_ops

DECL = load_declaration()
RULES = DECL.normalization
REQ = "REQ-LIB-007"
OTHER = "REQ-LIB-008"
QUOTE = "a fee for each calendar day"


def frd(
    statement: str = "The system charges a fee for each calendar day that a book is late.",
    criteria: tuple[str, ...] = ("first", "second"),
    other: str = "The system lends books.",
    other_criterion: str = "a book has one reader",
) -> StoredContent:
    return _stored(
        "frd",
        "LIB",
        {
            "functional-requirements": [
                {"id": REQ, "statement": statement},
                {"id": OTHER, "statement": other},
            ],
            "acceptance-criteria": [
                {
                    "id": f"AC-LIB-007.{n}",
                    "requirement": REQ,
                    "criterion": {"shape": "behavioural", "given": "g", "when": "w", "then": then},
                }
                for n, then in enumerate(criteria, 1)
            ]
            + [
                {
                    "id": "AC-LIB-008.1",
                    "requirement": OTHER,
                    "criterion": {"shape": "invariant", "always": other_criterion},
                }
            ],
        },
    )


def example(requirement: str = REQ, stored: StoredContent | None = None) -> Example:
    return Example(
        requirement=requirement,
        quote=QUOTE,
        given="a book that is due on Monday",
        when="the reader returns it on Tuesday at 00:01",
        then="the fee is one full day",
        why="One minute costs the same as a full day.",
        proposal="Add a grace period of one hour.",
        read=read_of(stored or frd(), requirement, RULES),
    )


def current(stored: StoredContent) -> bool:
    texts = [str(i["statement"]) for i in stored.structured["functional-requirements"]]
    return is_current(example(), stored, texts, RULES)


def test_the_requirement_block_and_its_criteria_are_read() -> None:
    assert set(read_of(frd(), REQ, RULES)) == {
        f"blk-{REQ}",
        "blk-AC-LIB-007.1",
        "blk-AC-LIB-007.2",
    }


def test_an_unchanged_text_keeps_the_example_current() -> None:
    assert current(frd())


def test_a_new_criterion_makes_the_example_out_of_date() -> None:
    assert not current(frd(criteria=("first", "second", "third")))


def test_a_changed_or_removed_criterion_makes_the_example_out_of_date() -> None:
    assert not current(frd(criteria=("first", "changed")))
    assert not current(frd(criteria=("first",)))


def test_a_removed_quote_makes_the_example_out_of_date() -> None:
    assert not is_current(example(), frd(), ["Another text."], RULES)


def test_a_change_of_another_requirement_does_not_make_the_example_out_of_date() -> None:
    assert current(frd(other="The system lends books and films."))
    assert current(frd(other_criterion="a book has two readers"))


def test_correct_adds_the_next_criterion_with_the_three_parts() -> None:
    base = frd()
    ops = to_change_ops(DECL, "frd", [criterion_change(example())], base)
    out = apply_changes(base, ops, "agent:x", declaration=DECL)
    added = added_criterion(out)
    assert added == "AC-LIB-007.3"
    [item] = [i for i in out.structured["acceptance-criteria"] if i["id"] == added]
    assert item["requirement"] == REQ
    assert item["criterion"] == {
        "shape": "behavioural",
        "given": "a book that is due on Monday",
        "when": "the reader returns it on Tuesday at 00:01",
        "then": "the fee is one full day",
    }


def test_the_note_has_the_quote_the_three_parts_and_the_reason_on_their_lines() -> None:
    assert note_of(example()) == (
        f'"{QUOTE}"\n'
        "Given: a book that is due on Monday\n"
        "When: the reader returns it on Tuesday at 00:01\n"
        "Then: the fee is one full day\n"
        "Why look at it: One minute costs the same as a full day."
    )


def thread(stored: object) -> ThreadRow:
    return ThreadRow(
        uuid4(), uuid4(), "b", "question", "blocking", "example", None, "open", None,
        None, None, None, None, datetime.now(UTC), None, None, example=stored,
    )  # fmt: skip


def test_the_example_of_a_thread_reads_back() -> None:
    assert Example.of(thread(example().as_json())) == example()
    assert Example.of(thread(None)) is None


def examined(
    changed: set[str] | None,
    *examples: tuple[str, str],
    stale: tuple[str, ...] = (),
) -> list[str]:
    return to_examine(frd(), changed, [(example(r), state) for r, state in examples], stale)


def test_the_first_time_every_requirement_is_examined_in_document_order() -> None:
    assert examined(None) == [REQ, OTHER]


def test_a_changed_statement_is_in_and_a_changed_criterion_alone_is_not() -> None:
    assert examined({f"blk-{OTHER}", f"blk-{REQ}"}) == [REQ, OTHER]
    assert examined({f"blk-{OTHER}"}) == [OTHER]
    assert examined({"blk-AC-LIB-007.1"}) == []


def test_an_answered_example_leaves_its_requirement_out_also_when_changed() -> None:
    for state in ("accepted", "answered", "rejected"):
        assert examined({f"blk-{REQ}"}, (REQ, state)) == [], state
        assert examined(None, (REQ, state)) == [OTHER], state


def test_a_withdrawn_example_does_not_leave_its_requirement_out() -> None:
    assert examined({f"blk-{REQ}"}, (REQ, "withdrawn")) == [REQ]
    assert examined(set(), (REQ, "withdrawn"), stale=(REQ,)) == [REQ]


def test_an_open_example_is_examined_only_when_it_is_stale() -> None:
    assert examined({f"blk-{REQ}"}, (REQ, "open")) == []
    assert examined(set(), (REQ, "open"), stale=(REQ,)) == [REQ]
