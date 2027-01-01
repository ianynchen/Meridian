"""After the gate, Meridian's code (never the agent) pushes the run's branch, opens the PR and
tells the ticket. `publish` never changes the run's state: the caller writes `pr_open` with the
`pr_opened` event that `publish` returns, in one transaction."""

import logging
from collections.abc import Mapping, Sequence
from uuid import UUID

from meridian.application.development.findings import is_outside
from meridian.application.development.integration import is_integration, product_changed
from meridian.application.development.ports import (
    SCENARIO_TEST,
    CodeHost,
    DevelopmentStore,
    DevRunRow,
    FindingRow,
    NewEvent,
    NewFinding,
    PullRequest,
)
from meridian.application.development.report import clean, harmless
from meridian.application.development.review import SpecEntry
from meridian.application.development.workspace import Workspaces
from meridian.application.ports import RepoRow, TicketLinkRow
from meridian.application.tickets.service import TicketService

log = logging.getLogger(__name__)

#: The states that the owner reads in the PR body: open, or a dispute that waits on the owner.
FOR_OWNER = ("open", "disputed", "dispute_rejected")

REWRITE = NewFinding("gate:push", "important", "Commit on top; do not rewrite pushed commits")


def _text(value: object) -> str:
    return harmless(clean(str(value), (), limit=None, prose=True))


def pr_body(
    *,
    order: Mapping[str, object],
    proof: str,
    report: Mapping[str, object],
    review: str,
    spec: Sequence[SpecEntry],
    findings: Sequence[FindingRow],
    link: str,
    run_id: UUID,
    defects: Sequence[FindingRow] = (),
    integration: bool = False,
) -> str:
    """The PR description. The agent's texts are cleaned; it ends with the key line. The open
    findings are those in `FOR_OWNER`, each with its dispute and the reviewer's answer. `defects`: the
    red system tests that a change of the product made green. `integration`: the report is of the
    test agent, from before the corrections, so it can call a test red that is green now."""
    raw = report.get("calls")
    calls = [str(c) for c in raw] if isinstance(raw, list) else []
    goal = _text(order.get("goal") or "")
    summary, made = "Summary by the coding agent", "Calls the agent made"
    if integration:
        summary = "Summary by the test agent, before the corrections"
        made = "Calls of the test agent, before the corrections"
    parts = [
        f"## {_text(order.get('id', ''))}: {_text(order.get('title', ''))}",
    ]
    if goal:
        parts.append(f"## Goal\n\n{goal}")
    parts += [
        f"## Proof\n\n{harmless(proof.strip())}",
        f"## Pre-PR review\n\n{harmless(review.strip())}",
        f"## {summary}\n\n{_text(report.get('summary', ''))}",
    ]
    if defects:
        # no code format: GitHub makes a link only of a bare commit
        lines = [
            f"- {_text(f.detail['scenario'])}: corrected in {str(f.closed_sha)[:7]}"
            for f in defects
        ]
        found = "\n".join(dict.fromkeys(lines))
        parts.append(f"## Defects that the system tests found\n\n{found}")
    if calls:
        parts.append(f"## {made}\n\n" + "\n".join(f"- {_text(c)}" for c in calls))
    if spec:
        rows = (
            f"- {'met' if e.met else 'NOT MET'} {harmless(e.ref)}: {_text(e.note)}" for e in spec
        )
        parts.append("## Spec coverage\n\n" + "\n".join(rows))
    owner = [_finding(f) for f in findings if f.state in FOR_OWNER and not is_outside(f)]
    if owner:
        parts.append("## Open findings\n\n" + "\n".join(owner))
    parts.append(f"In Meridian: {link}")
    parts.append(f"meridian-key: {run_id}")
    return "\n\n".join(parts) + "\n"


def _finding(f: FindingRow) -> str:
    place = f" at {_text(f.path)}:{f.line}" if f.path and f.line else ""
    lines = [f"- {f.severity}, {f.state}, {_text(f.source)}{place}: {_text(f.scenario)}"]
    if isinstance(proof := f.detail.get("proof"), Mapping):
        # a backtick would end the code format, and GitHub hides a bare `<path>` as a tag
        command = clean(str(proof["command"]), ()).replace("`", "'")
        line = clean(str(proof["line"]), (), prose=True).replace("`", "'")
        lines.append(
            f"  - Proven by a run: `{command}` gave `{line}`, expected {_text(proof['expected'])}"
        )
    lines += [
        f"  - {k}: {_text(v)}" for k, v in (("Dispute", f.dispute), ("Answer", f.answer)) if v
    ]
    return "\n".join(lines)


async def _defects(
    workspaces: Workspaces, run: DevRunRow, findings: Sequence[FindingRow]
) -> list[FindingRow]:
    """The corrected red system tests. A repair of the test alone is no defect of the product. One that
    closed with the owner's answer has no commit: a test that is red again has its own finding."""
    return [
        f for f in findings
        if f.source == SCENARIO_TEST and f.state == "fixed" and f.raised_sha and f.closed_sha
        and product_changed(
            await workspaces.changed_files(run, f.raised_sha, f.closed_sha, deleted=True)
        )
    ]  # fmt: skip


async def publish(
    *,
    store: DevelopmentStore,
    tickets: TicketService,
    host: CodeHost,
    run: DevRunRow,
    repo: RepoRow,
    owner_repo: tuple[str, str],
    workspaces: Workspaces,
    order: Mapping[str, object],
    proof: str,
    report: Mapping[str, object],
    review: str,
    spec: Sequence[SpecEntry],
    findings: Sequence[FindingRow],
    link: str,
    ticket: TicketLinkRow | None,
) -> tuple[PullRequest, NewEvent] | NewFinding:
    """Push, write the `push` event, find or open the PR, and tell the made ticket; the PR and
    its `pr_opened` event (not written). A rejected push gives the finding. A ticket error is
    logged and kept in the event."""
    if await workspaces.push(run, repo) == "rejected":
        return REWRITE
    head = await workspaces.head(run)
    await store.add_event(run.id, NewEvent("meridian", "push", head, {"branch": run.branch}))
    owner, name = owner_repo
    pull = await host.find_pull(owner, name, run.branch)
    if pull is None:
        body = pr_body(
            order=order, proof=proof, report=report, review=review, spec=spec,
            findings=findings, link=link, run_id=run.id,
            defects=await _defects(workspaces, run, findings), integration=is_integration(run),
        )  # fmt: skip
        title = f"{_text(order.get('id', ''))}: {_text(order.get('title', ''))}"
        pull = await host.open_pull(
            owner, name, head=run.branch, base=run.base_ref, title=title, body=body
        )
    detail: dict[str, object] = {"number": pull.number, "url": pull.url}
    if ticket is not None:
        try:
            await tickets.note_pr(ticket, pull.url)
        except Exception as error:  # noqa: BLE001 - a ticket error never fails the run
            log.warning(
                "The ticket of %s did not take the PR: %s", run.work_order, type(error).__name__
            )
            detail["ticket_error"] = clean(f"{type(error).__name__}: {error}", ())
    return pull, NewEvent("meridian", "pr_opened", head, detail)
