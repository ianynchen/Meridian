"""What a person declares with a decision: what it applies to, and who reads it (MERIDIAN-239)."""

from datetime import UTC, datetime
from uuid import UUID, uuid4

import pytest
from binnacle_core import Decision, Ref

from meridian.application.decisions.applies import Applies
from meridian.application.identity import operator
from meridian.application.subjects import BOTH, is_declared, is_pinned, readers_of

S, M = uuid4(), uuid4()


def decision(*refs: Ref) -> Decision:
    return Decision(
        decision_id=uuid4(),
        domain="architecture",
        tier="long_term",
        status="current",
        scenario="s",
        outcome="o",
        reasoning="r",
        source="t",
        recorded_by=operator(),
        recorded_at=datetime.now(UTC),
        refs=list(refs),
    )


def subject(kind: str, identifier: str) -> Ref:
    return Ref(role="subject", kind=kind, identifier=identifier)


def test_both_readers_make_no_reference() -> None:
    assert Applies(everything=True).refs() == [subject("everything", "everything")]


def test_one_reader_is_a_reference() -> None:
    assert Applies(modules=frozenset({M}), readers=frozenset({"design"})).refs() == [
        subject("module", str(M)),
        subject("work", "design"),
    ]


def test_the_references_have_one_order() -> None:
    low, high = UUID(int=1), UUID(int=2)
    assert Applies(systems=frozenset({high, low}), modules=frozenset({high, low})).refs() == [
        subject("system", str(low)),
        subject("system", str(high)),
        subject("module", str(low)),
        subject("module", str(high)),
    ]


@pytest.mark.parametrize(
    "a",
    [
        Applies(everything=True),
        Applies(systems=frozenset({S}), modules=frozenset({M})),
        Applies(everything=True, readers=frozenset({"code"})),
    ],
)
def test_a_decision_gives_back_what_was_declared(a: Applies) -> None:
    assert Applies.of(decision(*a.refs())) == a


def test_the_other_references_are_not_declared() -> None:
    component = subject("component", "c1")
    evidence = Ref(role="evidence", kind="work", identifier="code")
    assert not is_declared(component) and not is_declared(evidence)
    assert Applies.of(decision(component, evidence)) == Applies()


def test_a_decision_with_no_work_reference_has_both_readers() -> None:
    assert readers_of(decision(subject("module", str(M)))) == BOTH
    assert readers_of(decision(subject("work", "code"))) == {"code"}


@pytest.mark.parametrize(
    ("ref", "pinned"),
    [
        (subject("system", str(S)), True),
        (subject("module", str(M)), True),
        (subject("everything", "everything"), True),
        (subject("work", "design"), False),
        (subject("component", "c1"), False),
    ],
)
def test_a_system_a_module_or_everything_pins(ref: Ref, pinned: bool) -> None:
    assert is_pinned(decision(ref)) is pinned
