"""What the owner can do with the PR of a run, and why a button is off (pure): the one rule for
the work order page and for the presses of the service."""

from collections.abc import Sequence
from dataclasses import dataclass

from meridian.application.development.decisionfindings import unsettled
from meridian.application.development.ports import ACTIVE, CAP, DevRunRow, FindingRow
from meridian.application.development.verdict import SERVICES

NOTE_CHARS = 4000
REASON_CHARS = 1000
MOVED = "The PR changed after you opened this page. Read it again."
ISSUES = "The PR has issues now. Read the page again."
NO_RETRY = "The PR has no conflict and no red check."
_WORKS = "The agent works on this PR now."
AGENT_FIRST = "The agent works on the findings first."
#: The kinds of a verdict's reasons that the owner can overrule; never `ci`, `mergeable`
#: or `decisions` (a decision finding is closed in one of its own ways).
_OVERRULABLE = frozenset({"findings", "tests", "review", SERVICES})
#: For each cause that stops a merge: the reason while a round for it is due, the reason when no
#: round is due, the label of the button that asks for one (None: no such button).
_BLOCKED: dict[str, tuple[str, str, str | None]] = {
    "conflict": (
        "The agent resolves the conflict first.",
        "The agent did not resolve the conflict. Resolve it first.",
        "Resolve the conflict",
    ),
    "ci": (
        "The agent fixes the CI first.",
        "The agent did not fix the CI. Fix it first.",
        "Fix the CI",
    ),
    "checks": (
        "The agent fixes the checks first.",
        "The agent did not fix the checks. Fix them first.",
        "Fix the checks",
    ),
    "decisions": (
        AGENT_FIRST,
        "The change does not obey a decision. Close it first.",
        None,
    ),
}


@dataclass(frozen=True)
class Button:
    on: bool
    why: str | None


@dataclass(frozen=True)
class Actions:
    """A button that is None is not shown; `retry`: the label of the button that asks for one more
    round for a conflict or red checks, None when it is not offered."""

    merge: Button | None
    note: Button | None
    close: Button | None
    retry: str | None


def actions(run: DevRunRow, *, fix_due: bool, has_ci: bool | None) -> Actions:
    """`fix_due`: the store's rule for a due round of `run`; `has_ci`: of its repo."""
    on = Button(True, None)
    if run.pr_number is None or run.state in ("merged", "closed"):
        return Actions(None, None, None, None)
    if run.state == "stopped":
        left = Button(False, "The work order left the plan.")
        return Actions(left, left, on, None)
    if run.state != "pr_open":
        works = Button(False, _WORKS)
        return Actions(works, on, works, None)
    if run.verdict not in ("passes", "has_issues") or run.verdict_sha != run.head_sha:
        return Actions(Button(False, "Meridian checks this head now."), on, on, None)
    blocks = {r["kind"] for r in run.verdict_reasons} - _OVERRULABLE
    if not blocks:
        return Actions(on, on, on, None)
    if "mergeable" in blocks:
        cause = "conflict"
    elif "ci" in blocks:
        cause = "checks" if has_ci is False else "ci"
    else:
        cause = "decisions"
    first, left_over, label = _BLOCKED[cause]
    if fix_due:
        return Actions(Button(False, first), on, on, None)
    return Actions(Button(False, left_over), on, on, label)


def waits(f: FindingRow, run: DevRunRow) -> bool:
    """The unsettled decision finding `f` waits for the owner; else the agent acts first (also
    before the verdict that makes its round due), or the PR has ended."""
    if run.pr_number is None or run.state in ("merged", "closed", "stopped"):
        return False
    works = run.asked or run.state == "fixing" or run.rounds_post < CAP
    return f.state != "open" or f.stage == "pre_pr" or not works


def decision_acts(run: DevRunRow, findings: Sequence[FindingRow], *, fix_due: bool) -> Button:
    """Send back and defer: as `check_act`, and off when the agent acts first on each finding."""
    left = [f for f in findings if unsettled(f)]
    button = check_act(run, fix_due=fix_due)
    if button.on and left and not any(waits(f, run) for f in left):
        return Button(False, AGENT_FIRST)
    return button


def check_act(run: DevRunRow, *, fix_due: bool) -> Button:
    """One more check against the decisions: on while the PR is open and no round and no check is
    due. `fix_due`: as for `actions`."""
    why = None
    if run.state in ACTIVE and run.pr_number is not None:
        why = _WORKS
    elif run.state != "pr_open":
        why = f"The run is {run.state}"
    elif run.check_asked:
        why = "Meridian checks the decisions first."
    elif fix_due or run.asked:  # an ask makes a round due only after the next verdict
        why = AGENT_FIRST
    return Button(why is None, why)


def refusal(run: DevRunRow, button: Button | None) -> str | None:
    """Why the press of `button` is refused, or None."""
    return f"The run is {run.state}" if button is None else button.why


def merge_refusal(run: DevRunRow, merge: Button | None, *, sha: str, overrule: bool) -> str | None:
    """Why the merge of the head `sha`, which the page showed, is refused, or None; the first
    reason wins."""
    if run.head_sha != sha:
        return MOVED
    if why := refusal(run, merge):
        return why
    return ISSUES if run.verdict == "has_issues" and not overrule else None


def retried(source: str, *, has_ci: bool | None) -> bool:
    """A retry gives a finding of this source to the agent again: a check of code raised it, and
    the next round or poll runs that check (a round runs the gate only in a repo with no CI)."""
    return source in ("conflict", "ci") or has_ci is False and source.startswith("gate:")


def owner_text(text: str, limit: int) -> str:
    """The owner's words, trimmed; `ValueError` when none is left or there are too many."""
    if not (text := text.strip()):
        raise ValueError("Write a text first")
    if len(text) > limit:
        raise ValueError(f"The text has more than {limit} characters")
    return text
