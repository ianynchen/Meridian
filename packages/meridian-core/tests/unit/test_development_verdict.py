from uuid import uuid4

from meridian.application.development.ports import CiRun, FindingRow
from meridian.application.development.verdict import (
    MARK,
    Ci,
    Decision,
    ci_of,
    comment_of,
    decide,
    log_tail,
    status_of,
)


def run(name="test", status="completed", conclusion="success"):
    return CiRun(1, name, status, conclusion, "u")


def finding(severity="important", state="open", source="ci", scenario="s", **detail):
    return FindingRow(
        uuid4(),
        uuid4(),
        "pr",
        1,
        source,
        severity,
        None,
        None,
        None,
        scenario,
        "w",
        detail,
        state,
        None,
        None,
        None,
        None,
    )  # type: ignore[arg-type]


GREEN = Ci("green", ())


def go(**kw):
    args = {
        "ci": GREEN,
        "gate_passed": True,
        "findings": [],
        "proof": ["S1"],
        "tests": [{"scenario": "S1", "path": "t.py", "name": "n"}],
        "present": {"t.py"},
        "mergeable": True,
        "mergeable_state": "clean",
        "reviewed": True,
        "review_failed": None,
    }
    return decide(**{**args, **kw})


def test_ci_of():
    assert ci_of([], {}).result == "running"
    assert ci_of([run(status="in_progress", conclusion=None)], {}).result == "running"
    assert ci_of([run(conclusion=None)], {}).result == "running"
    assert ci_of([run()], {"c": "pending"}).result == "running"
    runs = [run(conclusion="success"), run(conclusion="neutral"), run(conclusion="skipped")]
    assert ci_of(runs, {"c": "success"}) == Ci("green", ())
    assert ci_of([run(conclusion="failure")], {}) == Ci("red", ("test",))
    red = ci_of(
        [run("b", conclusion="failure"), run("a", conclusion="failure")],
        {"z": "error", "ci/ext": "failure"},
    )
    assert red.failed == ("b", "a", "ci/ext", "z")
    assert ci_of([run()], {"meridian/review": "failure"}).result == "green"
    assert ci_of([], {"meridian/review": "failure"}).result == "running"
    assert ci_of([], {"ext": "success"}).result == "running"
    assert ci_of([], {"ext": "failure"}).result == "running"


def test_decide_passes_and_checking():
    assert go() == Decision("passes", [])
    assert go(ci=Ci("running", ())).value == "checking"
    assert go(mergeable=None).value == "checking"


def test_a_conflict_does_not_wait_for_ci():
    # GitHub runs no `pull_request` workflow while the PR has a conflict
    d = go(ci=ci_of([], {}), mergeable=False, mergeable_state="dirty")
    assert d == Decision(
        "has_issues", [{"kind": "mergeable", "text": "The PR cannot be merged (dirty)"}]
    )
    assert go(ci=ci_of([], {}), mergeable=None, mergeable_state="unknown").value == "checking"


def test_decide_reasons():
    d = go(ci=Ci("red", ("a", "b")))
    assert d.value == "has_issues"
    assert d.reasons == [{"kind": "ci", "text": "CI failed on the head: a, b"}]
    assert (
        go(ci=None, gate_passed=False).reasons[0]["text"] == "The gate has not passed on the head"
    )
    assert go(ci=None, gate_passed=True).value == "passes"
    assert go(findings=[finding()]).reasons == [
        {"kind": "findings", "text": "1 Important finding is not closed"}
    ]
    two = go(findings=[finding(state="disputed"), finding(state="dispute_rejected")])
    assert two.reasons[0]["text"] == "2 Important findings are not closed"
    assert go(findings=[finding("nit"), finding(state="fixed")]).value == "passes"
    assert go(tests=[]).reasons == [
        {"kind": "tests", "text": "The scenario S1 has no test in the run report"}
    ]
    assert go(present=set()).reasons == [
        {"kind": "tests", "text": "The test file t.py of the scenario S1 is not at the head"}
    ]
    assert go(mergeable=False, mergeable_state="dirty").reasons == [
        {"kind": "mergeable", "text": "The PR cannot be merged (dirty)"}
    ]
    every = go(ci=Ci("red", ("a",)), findings=[finding()], tests=[], mergeable=False)
    assert [r["kind"] for r in every.reasons] == ["ci", "findings", "tests", "mergeable"]


def test_decision_findings_have_their_own_reason():
    def missed(decision, state="open"):
        return finding(state=state, source="decision", decision_id=decision)

    one = go(findings=[missed("d1"), missed("d1", "disputed")])  # one decision, two places
    text = "The change does not obey 1 decision"
    assert one == Decision("has_issues", [{"kind": "decisions", "text": text}])
    assert status_of(one) == ("failure", text)
    both = go(findings=[missed("d1"), missed("d2", "dispute_rejected"), finding(source="owner")])
    assert both.reasons == [
        {"kind": "decisions", "text": "The change does not obey 2 decisions"},
        {"kind": "findings", "text": "1 Important finding is not closed"},
    ]
    assert f"- {text}\n" in comment_of(one, sha="abcdef1234", findings=[], link="L")
    for settled in ("fixed", "deferred", "dispute_accepted"):
        assert go(findings=[missed("d1", settled)]).value == "passes"


def test_a_failed_check_of_a_repo_with_no_ci_is_a_ci_reason():
    check = finding(
        state="disputed", source="gate:check", scenario="`make check` failed (exit 1):\n1 failed"
    )
    ci = {"kind": "ci", "text": "The check command failed: `make check` failed (exit 1)"}
    assert go(ci=None, findings=[check]) == Decision("has_issues", [ci])
    # the scans of the gate stay with the findings, and each finding counts once
    both = go(ci=None, findings=[check, finding(source="gate:gitleaks"), finding(source="owner")])
    findings = {"kind": "findings", "text": "2 Important findings are not closed"}
    assert both.reasons == [ci, findings]
    # with CI, the CI decides: the check is a finding
    assert [r["kind"] for r in go(findings=[check]).reasons] == ["findings"]
    gone = finding(state="fixed", source="gate:check", scenario="`make check` failed (exit 1):")
    assert go(ci=None, findings=[gone]).value == "passes"


def test_status_of():
    assert status_of(Decision("checking", [])) == ("pending", "CI is running")
    assert status_of(Decision("passes", [])) == ("success", "Passes: ready to merge")
    state, text = status_of(Decision("has_issues", [{"kind": "ci", "text": "x" * 200}]))
    assert (state, len(text)) == ("failure", 140)


def test_comment_of():
    d = Decision("has_issues", [{"kind": "findings", "text": "1 Important finding is not closed"}])
    c = comment_of(d, sha="abcdef1234", findings=[finding()], link="http://l")
    assert c.splitlines()[0] == MARK
    for part in (
        "has issues",
        "abcdef1",
        "1 Important finding is not closed",
        "important open 1",
        "In Meridian: http://l",
    ):
        assert part in c
    assert "abcdef12" not in c


def test_log_tail():
    text = "\n".join(str(i) for i in range(100))
    assert log_tail(text).splitlines() == [str(i) for i in range(20, 100)]
    assert len(log_tail("x" * 10000)) == 6000


NOT_YET = {"kind": "review", "text": "The PR review has not run yet"}


def test_not_reviewed_is_checking_with_the_review_reason():
    assert go(reviewed=False) == Decision("checking", [NOT_YET])
    assert go(reviewed=False, ci=Ci("running", ())) == Decision("checking", [NOT_YET])
    assert go(reviewed=False, mergeable=None).reasons == [NOT_YET]


def test_a_failed_review_is_the_first_reason_of_has_issues():
    failed = {"kind": "review", "text": "The PR review failed: lens timed out"}
    d = go(reviewed=False, review_failed="lens timed out", ci=Ci("red", ("a",)))
    assert d.value == "has_issues"
    assert d.reasons == [failed, {"kind": "ci", "text": "CI failed on the head: a"}]
    assert go(reviewed=False, review_failed="lens timed out") == Decision("has_issues", [failed])


def test_a_failed_review_while_ci_runs_is_checking_with_its_reason():
    d = go(reviewed=False, review_failed="x", ci=Ci("running", ()))
    assert d == Decision("checking", [{"kind": "review", "text": "The PR review failed: x"}])


def test_reviewed_keeps_the_155_rules():
    assert go(reviewed=True, review_failed="ignored") == Decision("passes", [])
    assert go(reviewed=True, ci=Ci("running", ())) == Decision("checking", [])


def test_status_of_a_checking_verdict_with_a_reason_gives_its_text():
    assert status_of(Decision("checking", [NOT_YET])) == (
        "pending",
        "The PR review has not run yet",
    )


def test_comment_of_counts_no_outside_problem_and_names_nobody():
    d = Decision("has_issues", [{"kind": "tests", "text": "The scenario @octocat has no test"}])
    found = [finding(severity="nit"), finding(severity="pre_existing")]
    c = comment_of(d, sha="abcdef1234", findings=found, link="http://l")
    assert "nit open 1" in c and "pre_existing" not in c
    assert "@\u200boctocat" in c and "@o" not in c
    assert c.startswith(MARK)
