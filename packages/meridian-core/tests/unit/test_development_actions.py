"""Which button of the work order page is on, and why not (pure)."""

from dataclasses import replace

import pytest
from test_development_readiness import run

from meridian.application.development.actions import (
    Actions,
    Button,
    actions,
    decision_acts,
    merge_refusal,
    owner_text,
    retried,
)
from meridian.application.development.ports import DevRunRow, RunState

ON = Button(True, None)
NONE = Actions(None, None, None, None)
WORKS = Button(False, "The agent works on this PR now.")
LEFT = Button(False, "The work order left the plan.")
CHECKS = Button(False, "Meridian checks this head now.")


def pr(state: RunState = "pr_open", *kinds: str, **fields: object) -> DevRunRow:
    """A run with a PR at `h1`; with `kinds`, `has_issues` there for a reason of each kind."""
    if kinds:
        reasons = [{"kind": k, "text": f"a {k} reason"} for k in kinds]
        fields = {"verdict": "has_issues", "verdict_sha": "h1", "verdict_reasons": reasons} | fields
    return replace(run(state, pr_number=7, head_sha="h1"), **fields)  # type: ignore[arg-type]


PASSES = pr(verdict="passes", verdict_sha="h1")
CONFLICT_DUE = "The agent resolves the conflict first."
CONFLICT_LEFT = "The agent did not resolve the conflict. Resolve it first."
CI_DUE = "The agent fixes the CI first."
CI_LEFT = "The agent did not fix the CI. Fix it first."
CHECKS_DUE = "The agent fixes the checks first."
CHECKS_LEFT = "The agent did not fix the checks. Fix them first."
DECISION_DUE = "The agent works on the findings first."
DECISION_LEFT = "The change does not obey a decision. Close it first."


@pytest.mark.parametrize(
    ("row", "fix_due", "has_ci", "want"),
    [
        (PASSES, False, True, Actions(ON, ON, ON, None)),
        (pr("pr_open", "findings"), True, True, Actions(ON, ON, ON, None)),
        (pr("pr_open", "tests"), False, True, Actions(ON, ON, ON, None)),
        (pr("pr_open", "review"), False, True, Actions(ON, ON, ON, None)),
        (pr("pr_open", "ci"), True, True, Actions(Button(False, CI_DUE), ON, ON, None)),
        (pr("pr_open", "ci"), False, True, Actions(Button(False, CI_LEFT), ON, ON, "Fix the CI")),
        (pr("pr_open", "ci", "findings"), False, None,
         Actions(Button(False, CI_LEFT), ON, ON, "Fix the CI")),
        (pr("pr_open", "mergeable"), True, True,
         Actions(Button(False, CONFLICT_DUE), ON, ON, None)),
        (pr("pr_open", "mergeable"), False, True,
         Actions(Button(False, CONFLICT_LEFT), ON, ON, "Resolve the conflict")),
        (pr("pr_open", "ci", "mergeable"), True, False,
         Actions(Button(False, CONFLICT_DUE), ON, ON, None)),
        (pr("pr_open", "ci", "mergeable"), False, True,
         Actions(Button(False, CONFLICT_LEFT), ON, ON, "Resolve the conflict")),
        (pr("pr_open", "ci"), True, False, Actions(Button(False, CHECKS_DUE), ON, ON, None)),
        (pr("pr_open", "ci"), False, False,
         Actions(Button(False, CHECKS_LEFT), ON, ON, "Fix the checks")),
        (pr("pr_open", "decisions", "findings"), True, True,
         Actions(Button(False, DECISION_DUE), ON, ON, None)),
        (pr("pr_open", "decisions"), False, False,
         Actions(Button(False, DECISION_LEFT), ON, ON, None)),
        (pr("pr_open", "ci", "decisions"), False, True,
         Actions(Button(False, CI_LEFT), ON, ON, "Fix the CI")),
        (pr("pr_open", "ci", "decisions"), False, False,
         Actions(Button(False, CHECKS_LEFT), ON, ON, "Fix the checks")),
        (pr("pr_open", "decisions", "mergeable"), True, True,
         Actions(Button(False, CONFLICT_DUE), ON, ON, None)),
        (pr(), False, True, Actions(CHECKS, ON, ON, None)),  # no verdict yet
        (pr(verdict="checking", verdict_sha="h1"), False, True, Actions(CHECKS, ON, ON, None)),
        (pr(verdict="passes", verdict_sha="h0"), False, True, Actions(CHECKS, ON, ON, None)),
        (pr("pr_open", "ci", verdict_sha="h0"), False, True, Actions(CHECKS, ON, ON, None)),
        (pr("fixing"), False, True, Actions(WORKS, ON, WORKS, None)),
        (pr("pr_review"), False, True, Actions(WORKS, ON, WORKS, None)),
        (pr("pr_brief"), False, True, Actions(WORKS, ON, WORKS, None)),
        (pr("pr_decisions"), False, True, Actions(WORKS, ON, WORKS, None)),
        (pr("stopped"), False, True, Actions(LEFT, LEFT, ON, None)),
        (run("stopped"), False, True, NONE),
        (run("fixing"), False, True, NONE),
        (run("coding"), False, True, NONE),
        (pr("merged"), False, True, NONE),
        (pr("closed"), False, True, NONE),
    ],
)  # fmt: skip
def test_the_button_table(
    row: DevRunRow, fix_due: bool, has_ci: bool | None, want: Actions
) -> None:
    assert actions(row, fix_due=fix_due, has_ci=has_ci) == want


def test_the_merge_refusals_in_their_order() -> None:
    def why(row: DevRunRow, sha: str = "h1", overrule: bool = False) -> str | None:
        shown = actions(row, fix_due=False, has_ci=True)
        return merge_refusal(row, shown.merge, sha=sha, overrule=overrule)

    moved = "The PR changed after you opened this page. Read it again."
    assert why(PASSES) is None
    assert why(PASSES, "h0", True) == why(pr("pr_open", "ci"), "h0", True) == moved
    assert why(pr("pr_open", "ci"), overrule=True) == CI_LEFT
    assert why(pr("pr_open", "decisions"), overrule=True) == DECISION_LEFT
    assert why(pr("pr_open", "findings")) == "The PR has issues now. Read the page again."
    assert why(pr("pr_open", "findings"), overrule=True) is None
    assert why(pr("merged")) == "The run is merged"  # no button, so no reason of one


def test_the_findings_of_a_check_open_again_at_a_retry() -> None:
    sources = ["conflict", "ci", "gate:check", "owner", "reviewer", "reviewer:security",
               "weakened-check", "decision"]  # fmt: skip
    assert [s for s in sources if retried(s, has_ci=False)] == ["conflict", "ci", "gate:check"]
    for has_ci in (True, None):  # no round runs the gate: nothing would close its finding
        assert [s for s in sources if retried(s, has_ci=has_ci)] == ["conflict", "ci"]


def test_the_owners_text_is_trimmed_and_has_its_limits() -> None:
    assert owner_text("  Use a set.\nNot a list.\n", 100) == "Use a set.\nNot a list."
    assert owner_text(f" {'x' * 10} ", 10) == "x" * 10
    with pytest.raises(ValueError, match="^Write a text first$"):
        owner_text(" \n ", 10)
    with pytest.raises(ValueError, match="^The text has more than 10 characters$"):
        owner_text("x" * 11, 10)


@pytest.mark.parametrize(
    ("row", "fix_due", "why"),
    [
        (pr("pr_open", "decisions"), False, None),
        (pr("pr_open", "decisions"), True, DECISION_DUE),
        (pr(asked=True), False, DECISION_DUE),  # before the verdict that makes the round due
        (pr(check_asked=True), False, "Meridian checks the decisions first."),
        (pr("fixing"), False, WORKS.why),
        (pr("pr_decisions"), False, WORKS.why),
        (pr("merged"), False, "The run is merged"),
        (pr("stopped"), False, "The run is stopped"),
        (run("coded"), False, "The run is coded"),
    ],
)
def test_when_the_owner_can_close_a_decision_finding(
    row: DevRunRow, fix_due: bool, why: str | None
) -> None:
    assert decision_acts(row, fix_due=fix_due) == Button(why is None, why)
