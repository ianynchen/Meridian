"""Push, the PR and the ticket steps, with real git (a local bare folder stands in for the SSH
remote) and the real store. Fakes only at the GitHub and tracker boundary."""

import asyncio
import subprocess
from dataclasses import dataclass, field, replace
from pathlib import Path
from uuid import uuid4

import pytest
from test_development_store import make_tdd, new_run

from meridian.adapters.store import MeridianStore
from meridian.application.development.ports import (
    DevRunRow,
    FindingRow,
    NewEvent,
    NewFinding,
    PullRequest,
)
from meridian.application.development.publish import pr_body, publish
from meridian.application.development.review import SpecEntry
from meridian.application.development.workspace import Workspaces
from meridian.application.ports import RepoRow, TicketLinkRow
from meridian.application.tickets.ports import TrackerError

REJECTED = NewFinding("gate:push", "important", "Commit on top; do not rewrite pushed commits")


def sh(cwd: Path, *args: str) -> str:
    return subprocess.run(
        ["git", *args], cwd=cwd, check=True, capture_output=True, text=True
    ).stdout.strip()


@pytest.fixture(autouse=True)
def owner_config(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    cfg = tmp_path / "gitconfig"
    cfg.write_text("[user]\n\tname = Owner\n\temail = owner@example.com\n")
    monkeypatch.setenv("GIT_CONFIG_GLOBAL", str(cfg))
    monkeypatch.setenv("GIT_CONFIG_NOSYSTEM", "1")


@dataclass
class Host:
    pulls: dict[str, PullRequest] = field(default_factory=dict)
    opened: list[tuple[str, str, str, str, str]] = field(default_factory=list)

    async def find_pull(self, owner: str, repo: str, branch: str) -> PullRequest | None:
        return self.pulls.get(branch)

    async def open_pull(
        self, owner: str, repo: str, *, head: str, base: str, title: str, body: str
    ) -> PullRequest:
        self.opened.append((f"{owner}/{repo}", head, base, title, body))
        return self.pulls.setdefault(head, PullRequest(5, "https://github.com/o/r/pull/5"))


@dataclass
class Tickets:
    notes: list[tuple[str, str]] = field(default_factory=list)
    fail: bool = False

    async def note_pr(self, row: TicketLinkRow, url: str) -> None:
        if self.fail:
            raise TrackerError("Plane refused the token (401)")
        self.notes.append((row.work_order, url))


@dataclass
class World:
    store: MeridianStore
    ws: Workspaces
    origin: Path
    repo: RepoRow
    run: DevRunRow
    clone: Path
    host: Host = field(default_factory=Host)
    tickets: Tickets = field(default_factory=Tickets)

    async def publish(
        self, ticket: TicketLinkRow | None = None
    ) -> tuple[PullRequest, NewEvent] | NewFinding:
        return await publish(
            store=self.store,
            tickets=self.tickets,  # type: ignore[arg-type]
            host=self.host,
            run=self.run,
            repo=self.repo,
            owner_repo=("o", "r"),
            workspaces=self.ws,
            order={"id": "WO-1", "title": "Build it", "goal": "Orders get stored"},
            proof="- SC-1 It works",
            review="REVIEW-TEXT",
            report={"summary": "Built it", "calls": [], "tests": []},
            spec=[],
            findings=[],
            link="https://portal/projects/p/plans",
            ticket=ticket,
        )


def link_row() -> TicketLinkRow:
    from datetime import UTC, datetime

    return TicketLinkRow(
        tdd_id=uuid4(), plan_id=uuid4(), work_order="WO-1", target="t", dedupe_key="k",
        tracker_host="github.com", external_id="1", number="#1", url="https://x/1",
        state="made", error=None, plan_revision_id=None, made_at=datetime.now(UTC),
        removed_noted_at=None, blocked_by_done=[], left_open=False,
    )  # fmt: skip


def seed_origin(tmp_path: Path) -> Path:
    origin = tmp_path / "origin.git"
    seed = tmp_path / "seed"
    seed.mkdir()
    sh(seed, "init", "-q", "-b", "main")
    (seed / "a.txt").write_text("a\n")
    sh(seed, "add", ".")
    sh(seed, "commit", "-q", "-m", "first")
    subprocess.run(["git", "clone", "-q", "--bare", str(seed), str(origin)], check=True)
    return origin


@pytest.fixture
async def world(meridian_store: MeridianStore, tmp_path: Path) -> World:
    origin = await asyncio.to_thread(seed_origin, tmp_path)
    repo = RepoRow(
        id=uuid4(), name="app", url=str(origin), branch="main",
        issues_url=None,
    )  # fmt: skip
    tdd = await make_tdd(meridian_store)
    [stored] = await meridian_store.start_development(
        tdd, 1, [replace(new_run("WO-1"), repo_id=repo.id)]
    )
    ws = Workspaces(tmp_path / "work")
    base = await ws.prepare(stored, repo)
    run = replace(stored, base_sha=base)
    clone = ws.folder(run.id).repo
    (clone / "b.txt").write_text("b\n")
    sh(clone, "add", ".")
    sh(clone, "commit", "-q", "-m", "work")
    return World(meridian_store, ws, origin, repo, run, clone)


async def kinds(w: World) -> list[str]:
    return [e.kind for e in await w.store.dev_events(w.run.id)]


async def test_the_branch_is_pushed_and_never_forced(world: World) -> None:
    head = sh(world.clone, "rev-parse", "HEAD")
    pull = PullRequest(5, "https://github.com/o/r/pull/5")
    opened = NewEvent("meridian", "pr_opened", head, {"number": 5, "url": pull.url})
    assert await world.publish() == (pull, opened)
    assert sh(world.origin, "rev-parse", world.run.branch) == head
    # the caller writes `pr_opened` with the state change, in one transaction
    assert await kinds(world) == ["push"]


async def test_a_rewritten_pushed_commit_is_refused_as_a_finding(world: World) -> None:
    await world.ws.push(world.run, world.repo)
    sh(world.clone, "commit", "-q", "--amend", "-m", "rewritten")

    assert await world.ws.push(world.run, world.repo) == "rejected"
    assert await world.publish() == REJECTED
    assert world.host.opened == []


async def test_a_branch_already_on_the_remote_fast_forwards(world: World) -> None:
    assert await world.ws.push(world.run, world.repo) == "pushed"
    (world.clone / "c.txt").write_text("c\n")
    sh(world.clone, "add", ".")
    sh(world.clone, "commit", "-q", "-m", "more")

    assert await world.ws.push(world.run, world.repo) == "pushed"
    assert sh(world.origin, "rev-parse", world.run.branch) == sh(world.clone, "rev-parse", "HEAD")


async def test_an_open_pr_for_the_branch_is_reused(world: World) -> None:
    world.host.pulls[world.run.branch] = PullRequest(9, "https://github.com/o/r/pull/9")

    pushed = await world.publish()
    assert not isinstance(pushed, NewFinding)
    assert pushed[0] == PullRequest(9, "https://github.com/o/r/pull/9")
    assert world.host.opened == []


def test_the_pr_body_has_the_parts_and_the_key() -> None:
    run_id = uuid4()
    finding = FindingRow(
        id=uuid4(), run_id=run_id, stage="pre_pr", round=1, source="reviewer", severity="nit",
        path="a.py", line=3, quote=None, scenario="A name is long", why="", detail={},
        state="open", raised_sha=None, closed_sha=None, dispute=None, answer=None,
    )  # fmt: skip
    body = pr_body(
        order={"id": "WO-1", "title": "Build it", "goal": "Orders get stored"},
        proof="- SC-1 It works",
        report={"summary": "Built it", "calls": ["Used a queue"], "tests": []},
        review="REVIEW-TEXT: 1 met, 1 not met",
        spec=[SpecEntry("REQ-1", True, "a.py:3", "ok"), SpecEntry("REQ-2", False, None, "no")],
        findings=[finding],
        link="https://portal/projects/p/plans",
        run_id=run_id,
    )

    for part in ("WO-1", "SC-1 It works", "Built it", "Used a queue", "REQ-1", "REQ-2",
                 "A name is long", "Orders get stored", "REVIEW-TEXT: 1 met, 1 not met"):  # fmt: skip
        assert part in body
    assert "In Meridian: https://portal/projects/p/plans" in body
    assert body.rstrip().endswith(f"meridian-key: {run_id}")


def test_the_pr_body_lists_each_finding_for_the_owner_with_its_dispute() -> None:
    run_id = uuid4()

    def row(
        state: str, source: str = "reviewer", dispute: str | None = None,
        answer: str | None = None, path: str | None = "a.py",
    ) -> FindingRow:  # fmt: skip
        return FindingRow(
            id=uuid4(), run_id=run_id, stage="pre_pr", round=1, source=source,
            severity="important", path=path, line=3 if path else None, quote=None,
            scenario=f"S {state}", why="", detail={}, state=state,  # type: ignore[arg-type]
            raised_sha=None, closed_sha=None, dispute=dispute, answer=answer,
        )  # fmt: skip

    body = pr_body(
        order={"id": "WO-1", "title": "Build it"}, proof="- SC-1", report={}, review="R",
        spec=[], link="https://portal/p", run_id=run_id,
        findings=[
            row("open", "gate:check", path=None), row("fixed"), row("dropped"),
            row("disputed", "weakened-check", dispute="the test moved to /Users/bob/x"),
            row("dispute_accepted", dispute="a.py:3 is dead", answer="agreed"),
            row("dispute_rejected", dispute="a.py:3 holds it", answer="the defect stands"),
        ],
    )  # fmt: skip
    section = body.split("## Open findings\n\n")[1].split("\n\nIn Meridian")[0]
    assert section.splitlines() == [
        "- important, open, gate:check: S open",
        "- important, disputed, weakened-check at a.py:3: S disputed",
        "  - Dispute: the test moved to <\u200bpath>",
        "- important, dispute_rejected, reviewer at a.py:3: S dispute_rejected",
        "  - Dispute: a.py:3 holds it",
        "  - Answer: the defect stands",
    ]


def test_the_pr_body_names_the_defects_that_the_system_tests_found_one_time() -> None:
    def fixed(scenario: str, sha: str) -> FindingRow:
        return FindingRow(
            id=uuid4(), run_id=uuid4(), stage="pre_pr", round=1, source="gate:scenario-test",
            severity="important", path=None, line=None, quote=None, scenario="red", why="",
            detail={"scenario": scenario}, state="fixed", raised_sha=None, closed_sha=sha,
            dispute=None, answer=None,
        )  # fmt: skip

    def body(*defects: FindingRow) -> str:
        return pr_body(
            order={"id": "IWO-1", "title": "Test it"}, proof="- SYS-1", report={}, review="R",
            spec=[], link="https://portal/p", run_id=uuid4(), findings=[], defects=defects,
        )  # fmt: skip

    two = fixed("SYS-1", "a" * 40), fixed("SYS-1", "a" * 40), fixed("SYS-2", "b" * 40)
    part = body(*two).split("## Defects that the system tests found\n\n")[1].split("\n\n")[0]
    assert part.splitlines() == ["- SYS-1: corrected in aaaaaaa", "- SYS-2: corrected in bbbbbbb"]
    assert "Defects" not in body()


def test_the_pr_body_of_an_integration_run_says_whose_words_from_before_the_corrections() -> None:
    def body(integration: bool) -> str:
        return pr_body(
            order={"id": "IWO-1", "title": "Test it"}, proof="- SYS-1", review="R", spec=[],
            report={"summary": "The test is red.", "calls": ["One test."]}, findings=[],
            link="https://portal/p", run_id=uuid4(), integration=integration,
        )  # fmt: skip

    of_two, of_one = body(True), body(False)
    assert "## Summary by the test agent, before the corrections\n\nThe test is red." in of_two
    assert "## Calls of the test agent, before the corrections\n\n- One test." in of_two
    assert "## Summary by the coding agent\n\n" in of_one
    assert "## Calls the agent made\n\n" in of_one


def test_the_pr_body_says_how_an_open_finding_was_proven() -> None:
    run_id = uuid4()

    def row(state: str, detail: dict[str, object]) -> FindingRow:
        return FindingRow(
            id=uuid4(), run_id=run_id, stage="pre_pr", round=1, source="reviewer",
            severity="important", path=None, line=None, quote=None, scenario=f"S {state}", why="",
            detail=detail, state=state,  # type: ignore[arg-type]
            raised_sha=None, closed_sha=None, dispute="no" if state == "disputed" else None,
            answer=None,
        )  # fmt: skip

    def proof(command: str, line: str = "  refund\t10000") -> dict[str, object]:
        return {"proof": {"command": command, "files": [], "line": line,
                          "expected": "at most\n5000", "exit": 0, "output": ""}}  # fmt: skip

    body = pr_body(
        order={"id": "WO-1", "title": "Build it"}, proof="- SC-1", report={}, review="R",
        spec=[], link="https://portal/p", run_id=run_id,
        findings=[
            row("open", proof("cat /Users/bob/x\npython p.py")),
            row("disputed", proof("x" * 400)),
            row("open", proof("echo `id`", "assertion `left == right` failed at /Users/bob/a.rs")),
            row("open", {}), row("open", {"proof_refused": "no run 2"}), row("fixed", proof("y")),
        ],
    )  # fmt: skip
    section = body.split("## Open findings\n\n")[1].split("\n\nIn Meridian")[0]
    assert section.splitlines() == [
        "- important, open, reviewer: S open",
        "  - Proven by a run: `cat <path> python p.py` gave `refund 10000`, expected at most 5000",
        "- important, disputed, reviewer: S disputed",
        f"  - Proven by a run: `{'x' * 300}` gave `refund 10000`, expected at most 5000",
        "  - Dispute: no",
        "- important, open, reviewer: S open",
        (
            "  - Proven by a run: `echo 'id'` gave `assertion 'left == right' failed at <path>`,"
            " expected at most 5000"
        ),
        "- important, open, reviewer: S open",
        "- important, open, reviewer: S open",
    ]


async def test_the_ticket_gets_the_pr_comment_and_moves_to_started(world: World) -> None:
    row = link_row()

    pushed = await world.publish(row)

    assert not isinstance(pushed, NewFinding)
    assert world.tickets.notes == [("WO-1", pushed[0].url)]


async def test_a_ticket_error_is_an_event_detail_and_does_not_fail_the_run(world: World) -> None:
    world.tickets.fail = True

    pushed = await world.publish(link_row())
    assert not isinstance(pushed, NewFinding)
    assert "refused the token" in str(pushed[1].detail["ticket_error"])


async def test_a_work_order_without_a_ticket_skips_the_ticket_steps(world: World) -> None:
    pushed = await world.publish(None)
    assert not isinstance(pushed, NewFinding)
    assert world.tickets.notes == []
    assert "ticket_error" not in pushed[1].detail


def test_the_pr_body_has_no_outside_problem_and_its_agent_text_names_nobody() -> None:
    def row(severity: str, scenario: str) -> FindingRow:
        return FindingRow(
            id=uuid4(), run_id=uuid4(), stage="pre_pr", round=1, source="reviewer",
            severity=severity, path="a.py", line=3, quote=None, scenario=scenario, why="",  # type: ignore[arg-type]
            detail={}, state="open", raised_sha=None, closed_sha=None, dispute=None, answer=None,
        )  # fmt: skip

    body = pr_body(
        order={"id": "WO-1", "title": "Build it"}, proof="- SC-1",
        report={"summary": "ask @octocat", "calls": ["<!-- hidden"]},
        review="- Spec: 0 of 1 entries met; not met: @team.",
        spec=[SpecEntry("REQ-@ref", False, None, "no")], link="https://portal/p", run_id=uuid4(),
        findings=[row("nit", "NIT by @dev"), row("pre_existing", "OUTSIDE")],
    )  # fmt: skip
    assert "NIT by @\u200bdev" in body and "OUTSIDE" not in body and "pre_existing" not in body
    assert "ask @\u200boctocat" in body and "<\u200b!-- hidden" in body
    assert "@\u200bteam" in body and "REQ-@\u200bref" in body


async def test_the_title_of_the_pr_names_nobody(world: World) -> None:
    order: dict[str, object] = {"id": "WO-1", "title": "Ping @octocat"}
    await publish(
        store=world.store, tickets=world.tickets, host=world.host, run=world.run,  # type: ignore[arg-type]
        repo=world.repo, owner_repo=("o", "r"), workspaces=world.ws, order=order, proof="p",
        report={}, review="r", spec=[], findings=[], link="l", ticket=None,
    )  # fmt: skip
    [(_, _, _, title, _)] = world.host.opened
    assert title == "WO-1: Ping @\u200boctocat"


def test_the_proof_text_of_the_pr_body_mentions_nobody() -> None:
    body = pr_body(
        order={"id": "WO-1", "title": "Build it"}, proof="- `test_@octocat<b>`", review="r",
        report={"summary": "s"}, spec=[], findings=[], link="l", run_id=uuid4(),
    )  # fmt: skip
    assert "@octocat" not in body and "<b>" not in body
