"""The verdict of a pull request, its reasons, the commit status and the PR comment (pure)."""

from collections import Counter
from collections.abc import Collection, Mapping, Sequence
from dataclasses import dataclass
from typing import Literal

from meridian.application.development.findings import is_outside
from meridian.application.development.ports import DECISION, CiRun, FindingRow, Verdict
from meridian.application.development.report import harmless

OWN_STATUS = "meridian/review"
MARK = "<!-- meridian-verdict -->"
LOG_LINES = 80
LOG_CHARS = 6000
REVIEW_PENDING = "The PR review has not run yet"
#: The kind of the reason that a round after the PR waits for Docker: not of the verdict, so the poll
#: keeps it while the verdict is the same.
SERVICES = "services"
GOOD = {"success", "neutral", "skipped"}


@dataclass(frozen=True)
class Ci:
    result: Literal["running", "green", "red"]
    failed: tuple[str, ...]  # run names, then status contexts


@dataclass(frozen=True)
class Decision:
    value: Verdict
    reasons: list[dict[str, str]]


def ci_of(runs: Sequence[CiRun], statuses: Mapping[str, str]) -> Ci:
    ctx = {c: s for c, s in statuses.items() if c != OWN_STATUS}
    if not runs:
        return Ci("running", ())
    if (
        any(r.status != "completed" or r.conclusion is None for r in runs)
        or "pending" in ctx.values()
    ):
        return Ci("running", ())
    failed = [r.name for r in runs if r.conclusion not in GOOD]
    failed += sorted(c for c, s in ctx.items() if s != "success")
    return Ci("red", tuple(dict.fromkeys(failed))) if failed else Ci("green", ())


def _findings_text(n: int) -> str:
    if n == 1:
        return "1 Important finding is not closed"
    return f"{n} Important findings are not closed"


def _decisions_text(n: int) -> str:
    return f"The change does not obey {n} decision{'' if n == 1 else 's'}"


def counted(f: FindingRow) -> bool:
    """The verdict counts this finding: Important, and neither closed nor settled."""
    return f.severity == "important" and f.state in ("open", "disputed", "dispute_rejected")


def decide(
    *,
    ci: Ci | None,
    gate_passed: bool,
    findings: Sequence[FindingRow],
    proof: Sequence[str],
    tests: Sequence[Mapping[str, object]],
    present: Collection[str],
    mergeable: bool | None,
    mergeable_state: str,
    reviewed: bool,
    review_failed: str | None,
) -> Decision:
    reasons: list[dict[str, str]] = []

    def add(kind: str, text: str) -> None:
        if not any(r["text"] == text for r in reasons):
            reasons.append({"kind": kind, "text": text})

    if not reviewed:  # the review rules come before the CI wait
        if review_failed is None:
            return Decision("checking", [{"kind": "review", "text": REVIEW_PENDING}])
        add("review", f"The PR review failed: {review_failed}")
    # GitHub runs no `pull_request` workflow while the PR has a conflict: no wait for CI then
    if mergeable is None or (mergeable and ci is not None and ci.result == "running"):
        return Decision("checking", reasons)
    if ci is None:
        if not gate_passed:
            add("ci", "The gate has not passed on the head")
    elif ci.result == "red":
        add("ci", f"CI failed on the head: {', '.join(ci.failed)}")
    rest = [f for f in findings if counted(f)]
    if ci is None:  # the check command is the CI of such a repo: red, it is not overruled
        for f in (f for f in rest if f.source == "gate:check"):
            add("ci", f"The check command failed: {f.scenario.split('\n', 1)[0].rstrip(':')}")
        rest = [f for f in rest if f.source != "gate:check"]
    if missed := {f.detail["decision_id"] for f in rest if f.source == DECISION}:
        add("decisions", _decisions_text(len(missed)))
        rest = [f for f in rest if f.source != DECISION]
    if rest:
        add("findings", _findings_text(len(rest)))
    for scenario in proof:
        paths = [str(t.get("path", "")) for t in tests if t.get("scenario") == scenario]
        if not paths:
            add("tests", f"The scenario {scenario} has no test in the run report")
        for p in paths:
            if p not in present:
                add("tests", f"The test file {p} of the scenario {scenario} is not at the head")
    if not mergeable:
        add("mergeable", f"The PR cannot be merged ({mergeable_state})")
    return Decision("has_issues" if reasons else "passes", reasons)


def status_of(d: Decision) -> tuple[str, str]:
    if d.value == "checking":
        return "pending", d.reasons[0]["text"][:140] if d.reasons else "CI is running"
    if d.value == "passes":
        return "success", "Passes: ready to merge"
    return "failure", d.reasons[0]["text"][:140]


def comment_of(d: Decision, *, sha: str, findings: Sequence[FindingRow], link: str) -> str:
    lines = [MARK, f"Verdict: {d.value.replace('_', ' ')} (`{sha[:7]}`)", ""]
    lines += [f"- {harmless(r['text'])}" for r in d.reasons]  # can name an agent's test or file
    counts = Counter((f.severity, f.state) for f in findings if not is_outside(f))
    lines += ["", *(f"{sev} {st} {n}" for (sev, st), n in sorted(counts.items()))]
    lines += ["", f"In Meridian: {link}"]
    return "\n".join(lines)


def log_tail(text: str) -> str:
    return "\n".join(text.splitlines()[-LOG_LINES:])[-LOG_CHARS:]
