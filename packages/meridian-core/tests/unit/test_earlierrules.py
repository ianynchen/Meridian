"""What follows from the result of each earlier scenario (MERIDIAN-294): findings, the question to
the owner, and the event that a later check reads."""

import logging
from dataclasses import replace
from types import SimpleNamespace
from typing import Any
from uuid import UUID, uuid4

import pytest
from metric_recorder import MetricRecorder

from meridian.application.development.earlier_metrics import earlier_ended
from meridian.application.development.earlierback import (
    Failing,
    failing_finding,
    kept,
    unsettled,
)
from meridian.application.development.earlierjudge import Judged
from meridian.application.development.earlierlinks import Link
from meridian.application.development.earlierrules import (
    Case,
    findings_of,
    judged_again,
    question_of,
    result_entry,
    shown,
    waiting_of,
)
from meridian.application.development.findings import finding_key
from meridian.application.development.integration import taker

DOC, OTHER = uuid4(), uuid4()
TEXT = "A refund above $500 is refused."


def case(
    result: str = "other_rule", owner: str | None = None, *, scenario: str = "IS-PAY-03",
    document: UUID = DOC,
) -> Case:  # fmt: skip
    link = Link(document, "Payments", scenario, {"expected": TEXT}, "tests/pay.py", "test_cap", "c")
    other = result == "other_rule"
    judged = Judged(
        link, result, "tests/pay.py" if result != "no_test" else "", "test_cap", "c",  # type: ignore[arg-type]
        TEXT if other else "", "refund(900) == 'accepted'" if other else "",
        "It accepts $900.", owner,  # type: ignore[arg-type]
    )  # fmt: skip
    return Case(judged, "Premium customers get more.", "THE ANSWER" if owner else None)


def test_a_result_with_nothing_to_do_gives_no_finding_and_no_question() -> None:
    for one in (case("proves"), case("proves", "keep")):
        assert (findings_of([one]), question_of([one])) == ([], None)


def test_a_lost_test_is_a_finding_that_the_coder_can_dispute() -> None:
    [found] = findings_of([case("no_test")])
    assert (found.source, found.severity, found.path) == (
        "earlier-test",
        "important",
        "tests/pay.py",
    )
    assert found.scenario.startswith("The change removed the test of IS-PAY-03")
    assert TEXT in found.scenario and "refused" not in found.detail
    assert question_of([case("no_test")]) is None


@pytest.mark.parametrize("result", ["other_rule", "no_test"])
def test_the_owner_kept_the_scenario(result: str) -> None:
    one = case(result, "keep")
    [found] = findings_of([one])
    assert found.detail["refused"] is True
    for part in ("IS-PAY-03", TEXT, "test_cap", "THE ANSWER"):
        assert part in found.scenario
    assert question_of([one]) is None


@pytest.mark.parametrize("result", ["other_rule", "no_test", "proves"])
def test_the_owner_called_the_new_rule_right(result: str) -> None:
    """The coder never gets the order to put the old rule back."""
    one = case(result, "new_rule")
    assert findings_of([one]) == []
    asked = question_of([one])
    assert asked is not None
    assert asked.question.startswith("You said that the new rule is right. Payments still says: ")
    assert TEXT in asked.question
    assert asked.question.endswith("Correct IS-PAY-03 there, ratify it, and press Start again.")


def test_the_question_is_about_the_first_document_only() -> None:
    first, second = case(), case(scenario="IS-PAY-04")
    asked = question_of([first, case(document=OTHER), second])
    assert asked is not None
    assert (asked.document_id, asked.scenarios) == (DOC, ("IS-PAY-03", "IS-PAY-04"))
    assert asked.text_shas == (first.judged.link.text_sha, second.judged.link.text_sha)
    for part in (
        "Which one is right, the scenario or the new test?", f'IS-PAY-03 says: "Expected: {TEXT}"',
        "`test_cap`", "refund(900) == 'accepted'", 'The coding agent says: "Premium customers',
    ):  # fmt: skip
        assert part in asked.question


ITEM = {
    "id": "IS-PAY-03", "name": "Refund above the limit", "kind": "negative",
    "given": "A paid order.", "input": "A refund of $900.", "expected": TEXT,
    "requirements": ["FR-PAY-02"], "contracts": ["CD-PAY-01"],
}  # fmt: skip
LINES = f"Refund above the limit.\nGiven: A paid order.\nInput: A refund of $900.\nExpected: {TEXT}"


def test_a_person_reads_only_the_name_and_the_own_words_of_a_scenario() -> None:
    def full(one: Case) -> Case:
        return replace(one, judged=replace(one.judged, link=replace(one.judged.link, item=ITEM)))

    new, right, lost = full(case()), full(case(owner="new_rule")), full(case("no_test"))
    asked = [question_of([one]) for one in (new, right)]
    texts = [q.question for q in asked if q]
    texts += [f.scenario for f in (*waiting_of([new, right]), *findings_of([lost]))]
    texts.append(failing_finding(Failing(lost.judged.link, "exit 1", None)).scenario)
    assert len(texts) == 6
    for text in texts:
        assert LINES in text
        for raw in ("id:", "kind:", "requirements:", "contracts:", "FR-PAY-02"):
            assert raw not in text
    # a system scenario has steps
    system = replace(
        lost.judged.link, item={"flows": ["F-1"], "steps": "Pay.", "expected": "Paid."}
    )
    assert "It says:\nSteps: Pay.\nExpected: Paid.\n" in (
        failing_finding(Failing(system, "exit 1", None)).scenario
    )
    # the judge reads the full text, and its sha does not change
    assert "requirements: FR-PAY-02" in lost.judged.link.text
    assert lost.judged.link.text_sha == "b62e765c84b5"


def test_a_result_is_used_again_only_while_all_is_the_same() -> None:
    one, files = case("other_rule", "keep"), {"tests/pay.py": "b1"}
    entry = result_entry(one.judged.link, "other_rule", files, one)
    link = one.judged.link
    assert judged_again(entry, link, files, "THE ANSWER", same_head=False) == one.judged
    assert judged_again(entry, link, {"tests/pay.py": "b2"}, "THE ANSWER", same_head=True) is None
    assert judged_again(entry, link, files, "Another answer.", same_head=True) is None
    changed = replace(link, item={"expected": "Another text."})
    assert judged_again(entry, changed, files, "THE ANSWER", same_head=True) is None
    held = result_entry(link, "held", {})
    assert judged_again(held, link, {}, None, same_head=True) is None
    fails = result_entry(link, "fails", {})
    assert judged_again(fails, link, {}, None, same_head=True) is None
    # the product failed the test that the judge named: the command runs again, not the judge
    proves = case("proves")
    red = result_entry(link, "fails", files, proves)
    assert red["result"] == "fails"
    assert judged_again(red, link, files, None, same_head=False) == proves.judged
    # a new file can hold the test now, and `files` does not name it
    lost = result_entry(link, "no_test", files, case("no_test"))
    assert judged_again(lost, link, files, None, same_head=False) is None
    assert judged_again(lost, link, files, None, same_head=True) == case("no_test").judged


def test_the_key_of_a_finding_is_its_scenario() -> None:
    [lost], [kept] = findings_of([case("no_test")]), findings_of([case("other_rule", "keep")])
    [other] = findings_of([case("no_test", document=OTHER)])
    assert finding_key(lost) == finding_key(kept) != finding_key(other)


@pytest.mark.parametrize("answer", [None, "THE ANSWER"])
def test_an_old_test_that_is_back_and_fails_is_a_finding_about_the_product(
    answer: str | None,
) -> None:
    link = case().judged.link
    found = failing_finding(Failing(link, "exit 1\nrefund(900) is accepted", answer))
    assert (found.source, found.severity, found.path) == ("earlier-test", "important", link.path)
    assert finding_key(found) == finding_key(findings_of([case("no_test")])[0])
    for part in ("IS-PAY-03", TEXT, "test_cap", "the product does not pass it", "refund(900) is"):
        assert part in found.scenario
    assert found.detail.get("refused", False) is (answer is not None)
    assert ("THE ANSWER" in found.scenario) is (answer is not None)
    for changed in (True, False):  # the test is right now: the product is the work
        row: Any = SimpleNamespace(source=found.source, path=found.path, detail=found.detail)
        assert taker(row, [link.path], changed) == "corrector"


def test_a_link_is_checked_again_until_its_last_result_is_good() -> None:
    link = case().judged.link
    for result, again in (
        ("held", False), ("proves", False), ("fails", True), ("no_test", True),
        ("other_rule", True),
    ):  # fmt: skip
        entries = [result_entry(link, result, {})]
        assert unsettled(entries, link) is again
        assert not unsettled(entries, replace(link, item={"expected": "Another text."}))
        assert not unsettled(entries, case(document=OTHER).judged.link)


def test_only_an_answer_that_the_judge_read_keeps_the_rule() -> None:
    link = case().judged.link
    held = result_entry(link, "held", {})
    new, keep = (
        result_entry(link, "other_rule", {}, case("other_rule", owner))
        for owner in ("new_rule", "keep")
    )
    assert kept([new, keep, held], link, "THE ANSWER")
    assert not kept([keep, new], link, "THE ANSWER") and not kept([held], link, "THE ANSWER")
    assert not kept([keep], link, "THE ANSWER\nThe new rule is right.")
    assert not kept([keep], replace(link, item={"expected": "Another text."}), "THE ANSWER")


def test_the_agent_of_an_integration_run_that_takes_the_finding() -> None:
    def of(one: Case, code_changed: bool, **detail: object) -> str:
        [found] = findings_of([one])
        row: Any = SimpleNamespace(
            source=found.source, path=found.path, detail={**found.detail, **detail}
        )
        return taker(row, ["tests/pay.py"], code_changed)

    assert of(case("no_test"), True) == "tester"
    assert of(case("other_rule", "keep"), True) == "corrector"
    assert of(case("other_rule", "keep"), False) == "tester"
    assert of(case("other_rule", "keep"), True, taker="tester") == "tester"


def test_each_check_counts_its_results_and_writes_one_line(
    measured: MetricRecorder, caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level(logging.INFO)
    earlier_ended([])
    earlier_ended(["held", "other_rule", "fails", "held"])
    earlier_ended(["no_answer"])
    points = measured.metrics()[0]["meridian.earlier_tests"].data.data_points
    assert {tuple(dict(p.attributes or {}).items()): p.value for p in points} == {  # type: ignore[union-attr]
        (("meridian.result", "held"),): 2,
        (("meridian.result", "other_rule"),): 1,
        (("meridian.result", "fails"),): 1,
        (("meridian.result", "no_answer"),): 1,
    }
    assert [r.getMessage() for r in caplog.records] == [
        "Earlier tests: 4 checked, 2 held, 1 fails, 1 other rule",
        "Earlier tests: 1 checked, 1 no answer",
    ]


def test_each_field_of_the_shown_scenario_ends_as_a_sentence() -> None:
    link = case().judged.link
    item = {"name": "Is it refused?", "given": "A paid order", "input": "Refund $900!",
            "steps": "Pay, then:", "expected": "It is refused. "}  # fmt: skip
    assert shown(replace(link, item=item)).split("\n") == [
        "Is it refused?", "Given: A paid order.", "Input: Refund $900!", "Steps: Pay, then:",
        "Expected: It is refused.",
    ]  # fmt: skip
    assert shown(replace(link, item={"name": "Refund cap"})) == "Refund cap."
