"""The section "Decisions" of the work order page, from the events and the findings (pure)."""

from collections.abc import Sequence
from dataclasses import replace
from datetime import UTC, datetime
from uuid import UUID, uuid4

import pytest
from test_development_readiness import run

from meridian.application.decisions.model import PromotedRow, ScopeEntry
from meridian.application.development.actions import Button
from meridian.application.development.decisionview import (
    DecisionsView,
    decisions_view,
    failed_check,
)
from meridian.application.development.ports import CAP, DevEventRow, DevRunRow, FindingRow

NOW = datetime.now(UTC)
A, B, C = uuid4(), uuid4(), uuid4()
SHOP = ScopeEntry(uuid4(), "system", "Shop")
NAMED = {
    i: PromotedRow(i, f"Rule {name}", "architecture", (SHOP,), ("design", "code"), NOW)
    for i, name in ((A, "A"), (B, "B"), (C, "C"))
}
ON = Button(True, None)
FIRST = "The agent works on the findings first."
PR = run("pr_open", pr_number=7, head_sha="h1", pr_review_sha="h1", decisions_sha="h1")


def event(n: int, kind: str, sha: str = "h1", **detail: object) -> DevEventRow:
    return DevEventRow(n, PR.id, NOW, "agent:opus", kind, sha, detail)  # type: ignore[arg-type]


def check(
    n: int, full: bool, unanswered: dict[str, str] | None = None, **results: str
) -> DevEventRow:
    """The event of a check: the result by the name of the decision."""
    ids = {"a": A, "b": B, "c": C}
    rows = [
        {"decision_id": str(ids[k]), "result": r, "path": None, "line": None, "note": "n"}
        for k, r in results.items()
    ]
    return event(n, "decision_check", full=full, results=rows, unanswered=unanswered or {})


def failed(n: int, sha: str = "h1", **detail: object) -> DevEventRow:
    return event(n, "failed", sha, decisions=True, reason="overloaded", **detail)


def finding(state: str = "open", of: UUID = A, **over: object) -> FindingRow:
    fields: dict[str, object] = {
        "id": uuid4(), "run_id": PR.id, "stage": "pr", "round": 0, "source": "decision",
        "severity": "important", "path": "store.py", "line": 88, "quote": "call()",
        "scenario": "no retry", "why": "", "detail": {"decision_id": str(of), "seen": [str(of)]},
        "state": state, "raised_sha": "h1", "closed_sha": None, "dispute": None, "answer": None,
    }  # fmt: skip
    return FindingRow(**fields | over)  # type: ignore[arg-type]


def view(
    events: Sequence[DevEventRow], findings: Sequence[FindingRow] = (), row: DevRunRow = PR,
    now: dict[UUID, UUID] | None = None,
) -> DecisionsView:  # fmt: skip
    found = decisions_view(row, events, findings, False, now or {}, NAMED)
    assert found is not None
    return found


def results(shown: DecisionsView) -> list[tuple[str, str]]:
    return [(r.outcome, r.result) for r in shown.results]


def test_no_check_ran() -> None:
    assert decisions_view(PR, [event(1, "started")], [], False, {}, {}) is None


def test_the_touched_ones_are_shown_and_the_others_are_counted() -> None:
    f = finding("dispute_rejected", dispute="one-off", answer="kept")
    shown = view([check(1, True, a="not_obeyed", b="obeyed", c="not_touched")], [f])
    assert (shown.checked, shown.others, shown.failed, shown.acts) == (3, 1, None, ON)
    assert results(shown) == [("Rule A", "not_obeyed"), ("Rule B", "obeyed")]
    assert shown.results[0].applies == (SHOP,)
    [row] = shown.findings
    assert (row.id, row.decision_id, row.outcome, row.applies) == (f.id, A, "Rule A", (SHOP,))
    assert (row.path, row.line, row.scenario) == ("store.py", 88, "no retry")
    assert (row.dispute, row.answer, row.waits) == ("one-off", "kept", True)


def test_a_full_check_of_no_decision_takes_the_place_of_the_one_before() -> None:
    shown = view([check(1, True, a="obeyed", b="not_touched"), check(2, True)])
    assert (shown.checked, shown.others, shown.results, shown.failed) == (0, 0, (), None)


def test_the_later_partial_checks_are_over_the_last_full_one() -> None:
    shown = view([
        check(1, True, a="obeyed", b="obeyed", c="obeyed"),
        check(2, True, a="not_touched", b="not_obeyed"),
        check(3, False, b="obeyed"),
    ])  # fmt: skip
    assert (shown.checked, shown.others) == (2, 1)
    assert results(shown) == [("Rule B", "obeyed")]


def test_the_result_of_a_replacement_is_over_that_of_the_replaced_one() -> None:
    events = [check(1, True, a="not_obeyed", c="obeyed"), check(2, False, b="not_obeyed")]
    shown = view(events, [finding(of=B)], now={A: B, B: B, C: C})
    assert shown.checked == 2
    assert results(shown) == [("Rule B", "not_obeyed"), ("Rule C", "obeyed")]


@pytest.mark.parametrize(
    ("given", "states", "want"),
    [
        ("not_obeyed", ["deferred"], "deferred"),
        ("not_obeyed", ["deferred", "open"], "not_obeyed"),
        ("not_obeyed", ["dispute_accepted"], "obeyed"),
        ("not_checked", ["open"], "not_checked"),
        ("obeyed", ["open"], "not_obeyed"),  # the round that fixed it was not pushed
        ("not_obeyed", ["fixed"], None),  # the decision is gone: code closed the finding
        ("obeyed", ["fixed"], "obeyed"),
    ],
)
def test_a_result_follows_the_findings_of_its_decision(
    given: str, states: list[str], want: str | None
) -> None:
    shown = view([check(1, True, a=given)], [finding(s) for s in states])
    assert [r.result for r in shown.results] == ([] if want is None else [want])
    assert shown.checked == len(shown.results)


def test_only_an_unsettled_finding_of_a_decision_is_shown() -> None:
    rows = [finding("deferred"), finding("fixed"), finding(source="reviewer", detail={})]
    assert view([check(1, True, a="deferred")], rows).findings == ()


@pytest.mark.parametrize(
    ("over", "row", "waits"),
    [
        ({"state": "dispute_rejected"}, {}, True),
        ({"state": "disputed"}, {}, True),
        ({}, {}, False),  # the agent acts first
        ({}, {"rounds_post": CAP}, True),
        ({}, {"rounds_post": CAP, "asked": True}, False),
        ({}, {"rounds_post": CAP, "state": "fixing"}, False),
        ({"stage": "pre_pr"}, {}, True),  # no round after the PR takes it
        ({"state": "dispute_rejected"}, {"pr_number": None, "state": "coded"}, False),
        ({"state": "dispute_rejected"}, {"state": "merged"}, False),
        ({"state": "dispute_rejected"}, {"state": "stopped"}, False),
    ],
)
def test_when_a_finding_waits_for_the_person(
    over: dict[str, object], row: dict[str, object], waits: bool
) -> None:
    shown = view([check(1, True, a="not_obeyed")], [finding(**over)], replace(PR, **row))  # type: ignore[arg-type]
    assert [f.waits for f in shown.findings] == [waits]


def test_the_acts_are_off_while_the_agent_acts_first_on_each_finding() -> None:
    """CI runs after a round: no round is due yet, and the next one comes by itself."""
    events = [check(1, True, a="not_obeyed"), failed(2)]
    mine, its = finding("dispute_rejected"), finding()
    shown = view(events, [its])
    assert (shown.acts, shown.check_again) == (Button(False, FIRST), ON)
    assert view(events, [its, mine]).acts == view(events, [mine]).acts == ON
    due = decisions_view(PR, events, [mine], True, {}, NAMED)
    assert due is not None and due.acts == due.check_again == Button(False, FIRST)


def test_a_failed_check_is_shown_until_another_one_gives_an_answer() -> None:
    row, unsettled = finding("dispute_rejected"), check(1, True, a="not_obeyed")
    assert view([unsettled, failed(2)], [row]).failed == "overloaded"
    assert view([unsettled, failed(2), check(3, False, a="not_obeyed")], [row]).failed is None
    assert view([unsettled, failed(2, sha="h0")], [row]).failed is None  # of another head
    # a brief or a lens that failed is not a check
    other = event(3, "failed", brief=True, reason="x")
    assert failed_check(PR, [unsettled, other], [row]) is None
    # nothing is left to check
    assert failed_check(PR, [unsettled, failed(2)], [finding("fixed")]) is None


def test_a_check_that_left_an_unsettled_finding_with_no_answer_failed() -> None:
    row = finding("dispute_rejected")
    left = check(1, False, {str(row.id): "wrong quote"}, a="not_checked")
    assert failed_check(PR, [left], [row]) == "The decision check gave no answer: wrong quote"
    assert failed_check(PR, [left], [replace(row, state="deferred"), finding()]) is None
    assert failed_check(PR, [left, check(2, False, a="not_obeyed")], [row]) is None


def test_a_failed_full_check_of_the_pr_review_needs_no_finding() -> None:
    row = replace(PR, pr_review_sha=None, decisions_sha="h0")
    assert failed_check(row, [failed(1, pr_review=True)], []) == "overloaded"
    assert failed_check(row, [failed(1, pr_review=True), failed(2)], []) == "overloaded"
    assert failed_check(replace(row, decisions_sha="h1"), [failed(1, pr_review=True)], []) is None
    shown = view([failed(1, pr_review=True)], row=row)
    assert (shown.checked, shown.results, shown.failed) == (0, (), "overloaded")
