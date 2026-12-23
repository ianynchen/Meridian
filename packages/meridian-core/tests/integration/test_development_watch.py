"""One poll of one open PR, with the real store, real git (a local bare folder reached by its SSH
URL through `insteadOf`) and a fake GitHub that records each call."""

import asyncio
import subprocess
from dataclasses import dataclass, field, replace
from datetime import UTC, datetime
from pathlib import Path
from typing import Any
from uuid import uuid4

import pytest
from test_development_store import make_tdd, new_run

from meridian.adapters.store import MeridianStore
from meridian.application.development.coding import Job
from meridian.application.development.decisionchanges import DecisionChanges
from meridian.application.development.ports import (
    CiJob,
    CiRun,
    DevRunRow,
    FindingRow,
    NewEvent,
    PullState,
    PullText,
)
from meridian.application.development.prend import PrEnd
from meridian.application.development.watch import PrWatch
from meridian.application.development.workspace import Workspaces
from meridian.application.ports import RepoRow

LINK = "https://portal/projects/p/plans"
GREEN = CiRun(1, "test", "completed", "success", "https://github.com/o/app/actions/runs/1")
RED = replace(GREEN, conclusion="failure")
TESTS = {"tests": [{"scenario": "SC-1", "path": "test_mine.py", "name": "test_it"}]}


def sh(cwd: Path, *args: str) -> str:
    return subprocess.run(
        ["git", *args], cwd=cwd, check=True, capture_output=True, text=True
    ).stdout.strip()


def commit(path: Path, name: str, text: str, message: str) -> str:
    (path / name).write_text(text)
    sh(path, "add", ".")
    sh(path, "-c", "user.name=O", "-c", "user.email=o@x", "commit", "-q", "-m", message)
    return sh(path, "rev-parse", "HEAD")


@pytest.fixture(autouse=True)
def owner_config(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    cfg = tmp_path / "gitconfig"
    cfg.write_text(
        "[user]\n\tname = Owner\n\temail = owner@example.com\n"
        f'[url "{tmp_path / "remotes"}/"]\n\tinsteadOf = git@github.com:o/\n'
    )
    monkeypatch.setenv("GIT_CONFIG_GLOBAL", str(cfg))
    monkeypatch.setenv("GIT_CONFIG_NOSYSTEM", "1")


@dataclass
class Host:
    """GitHub as a script: each answer is a field; each call is kept in `calls`."""

    pull_state: PullState
    runs: list[CiRun] = field(default_factory=lambda: [GREEN])
    jobs: dict[int, list[CiJob]] = field(default_factory=dict)
    logs: dict[int, str | None] = field(default_factory=dict)
    contexts: dict[str, str] = field(default_factory=dict)
    comment_gone: bool = False
    status_fails: bool = False
    unsettled: int = 0  # this many reads give `mergeable` null first
    calls: list[tuple[Any, ...]] = field(default_factory=list)

    async def pull(self, owner: str, repo: str, number: int) -> PullState:
        self.calls.append(("pull", owner, repo, number))
        if self.unsettled:
            self.unsettled -= 1
            return replace(self.pull_state, mergeable=None, mergeable_state="unknown")
        return self.pull_state

    async def pull_text(self, owner: str, repo: str, number: int) -> PullText:
        return PullText("", "", [])

    async def ci_runs(self, owner: str, repo: str, sha: str) -> list[CiRun]:
        self.calls.append(("ci_runs", sha))
        return self.runs

    async def failed_jobs(self, owner: str, repo: str, run_id: int) -> list[CiJob]:
        self.calls.append(("failed_jobs", run_id))
        return self.jobs.get(run_id, [])

    async def job_log(self, owner: str, repo: str, job_id: int) -> str | None:
        self.calls.append(("job_log", job_id))
        return self.logs.get(job_id)

    async def statuses(self, owner: str, repo: str, sha: str) -> dict[str, str]:
        self.calls.append(("statuses", sha))
        return self.contexts

    async def set_status(
        self, owner: str, repo: str, sha: str, *, state: str, description: str, target_url: str
    ) -> None:
        if self.status_fails:
            raise RuntimeError("GitHub answered 502")
        self.calls.append(("set_status", sha, state, description, target_url))

    async def add_comment(self, owner: str, repo: str, number: int, body: str) -> int:
        self.calls.append(("add_comment", number, body))
        return 100 + sum(c[0] == "add_comment" for c in self.calls)

    async def edit_comment(self, owner: str, repo: str, comment_id: int, body: str) -> bool:
        self.calls.append(("edit_comment", comment_id, body))
        return not self.comment_gone

    def named(self, name: str) -> list[tuple[Any, ...]]:
        return [c for c in self.calls if c[0] == name]


@dataclass
class World:
    store: MeridianStore
    ws: Workspaces
    remote: Path
    repo: RepoRow
    run_id: Any
    clone: Path
    host: Host
    tmp: Path

    async def run(self) -> DevRunRow:
        run = await self.store.dev_run(self.run_id)
        assert run is not None
        return run

    def watch(self, run: DevRunRow) -> PrWatch:
        end = PrEnd(self.store, self.ws, None, run, None)  # type: ignore[arg-type]  # no ticket
        changes = DecisionChanges(Job(None, None, self.ws, {}))  # type: ignore[arg-type]
        return PrWatch(
            self.store, self.host, self.ws, run, self.repo,  # type: ignore[arg-type]
            proof=["SC-1"], link=LINK, end=end, changes=changes,
        )  # fmt: skip

    async def poll(self, *, settle: bool = False) -> DevRunRow:
        """A new watch on the run as stored, as the service builds it on each poll."""
        await self.watch(await self.run()).poll(settle=settle)
        return await self.run()

    def set_pull(self, **changes: Any) -> None:
        self.host.pull_state = replace(self.host.pull_state, **changes)

    def hand_clone(self) -> Path:
        other = self.tmp / f"other-{uuid4().hex[:6]}"
        sh(self.tmp, "clone", "-q", str(self.remote), str(other))
        return other

    async def events(self, kind: str) -> list[NewEvent]:
        return [
            NewEvent(e.actor, e.kind, e.sha, e.detail)
            for e in await self.store.dev_events(self.run_id)
            if e.kind == kind
        ]

    async def findings(self, source: str) -> list[FindingRow]:
        return [f for f in await self.store.findings(self.run_id) if f.source == source]


def seed_remote(tmp_path: Path) -> Path:
    remote = tmp_path / "remotes" / "app.git"
    seed = tmp_path / "seed"
    seed.mkdir()
    sh(seed, "init", "-q", "-b", "main")
    commit(seed, "a.txt", "a\n", "first")
    subprocess.run(["git", "clone", "-q", "--bare", str(seed), str(remote)], check=True)
    return remote


@pytest.fixture
async def world(meridian_store: MeridianStore, tmp_path: Path) -> World:
    """A `pr_open` run whose head (one commit with `test_mine.py`) is on the remote; the PR is
    open, mergeable and its CI is green."""
    remote = await asyncio.to_thread(seed_remote, tmp_path)
    repo = RepoRow(
        id=uuid4(), name="app", url="git@github.com:o/app.git",
        branch="main", issues_url=None,
    )  # fmt: skip
    tdd = await make_tdd(meridian_store)
    [stored] = await meridian_store.start_development(
        tdd, 1, [replace(new_run("WO-1"), repo_id=repo.id)]
    )
    ws = Workspaces(tmp_path / "work")
    base = await ws.prepare(stored, repo)
    clone = ws.folder(stored.id).repo
    head = commit(clone, "test_mine.py", "def test_it(): pass\n", "work")
    assert await ws.push(stored, repo) == "pushed"
    opened = NewEvent("meridian", "pr_opened", head, {"number": 7})
    assert await meridian_store.change_run(
        stored.id, "waiting", "pr_open", opened, base_sha=base, head_sha=head, pr_number=7,
        pr_url="https://github.com/o/app/pull/7", report=TESTS, pr_review_sha=head,
    )  # fmt: skip
    pull = PullState("open", False, None, None, head, True, "clean")
    return World(meridian_store, ws, remote, repo, stored.id, clone, Host(pull), tmp_path)


async def test_a_green_head_passes_and_writes_status_and_comment_once(world: World) -> None:
    await world.poll()
    run = await world.poll()
    head = world.host.pull_state.head_sha
    assert world.host.named("set_status") == [
        ("set_status", head, "success", "Passes: ready to merge", LINK)
    ]
    [comment] = world.host.named("add_comment")
    assert (
        comment[2].startswith("<!-- meridian-verdict -->") and f"In Meridian: {LINK}" in comment[2]
    )
    assert world.host.named("edit_comment") == []
    assert await world.events("verdict") == [
        NewEvent("meridian", "verdict", head, {"verdict": "passes", "reasons": []})
    ]
    assert (run.verdict, run.verdict_sha, run.verdict_reasons) == ("passes", head, [])
    assert run.verdict_comment_id == 101


async def test_no_ci_run_yet_is_checking(world: World) -> None:
    world.host.runs = []
    run = await world.poll()
    assert run.verdict == "checking"
    [status] = world.host.named("set_status")
    assert status[2:4] == ("pending", "CI is running")
    assert [e.detail for e in await world.events("ci")] == [{"result": "running", "failed": []}]


@pytest.mark.parametrize("state", ["unknown", "behind"])
async def test_mergeable_null_waits(
    world: World, monkeypatch: pytest.MonkeyPatch, state: str
) -> None:
    merges: list[object] = []

    async def spy(*args: object) -> list[str]:
        merges.append(args)
        return []

    monkeypatch.setattr(world.ws, "merge_base", spy)
    world.set_pull(mergeable=None, mergeable_state=state)
    run = await world.poll()
    assert merges == []
    assert run.verdict == "checking"


@pytest.mark.parametrize(
    ("settle", "unsettled", "reads", "verdict"),
    [
        (True, 2, 3, "passes"),
        (True, 99, 6, "checking"),
        (False, 2, 1, "checking"),
    ],
)
async def test_mergeable_null_is_read_again(
    world: World, monkeypatch: pytest.MonkeyPatch, settle: bool, unsettled: int, reads: int,
    verdict: str,
) -> None:  # fmt: skip
    monkeypatch.setattr("meridian.application.development.watch.SETTLE_SECONDS", 0)
    world.host.unsettled = unsettled
    run = await world.poll(settle=settle)
    assert len(world.host.named("pull")) == reads
    assert run.verdict == verdict
    assert len(await world.events("verdict")) == 1  # none was written before the last read


async def test_red_ci_raises_one_finding_per_failed_job_with_its_log_tail(world: World) -> None:
    world.host.runs = [RED]
    world.host.jobs = {1: [CiJob(11, "unit", "https://j/11"), CiJob(12, "lint", "https://j/12")]}
    folder = world.ws.folder(world.run_id).root
    log = "".join(f"line {i}\n" for i in range(100)) + f"boom in {folder}/repo/x.py"
    world.host.logs = {11: log, 12: None}
    run = await world.poll()

    unit, lint = await world.findings("ci")
    assert [(f.stage, f.severity, f.state) for f in (unit, lint)] == [
        ("pr", "important", "open")
    ] * 2
    assert unit.scenario == "The CI job test / unit failed"
    assert lint.scenario == "The CI job test / lint failed"
    assert lint.detail == {"url": "https://j/12", "log": "The log is not available."}
    tail = str(unit.detail["log"]).split("\n")
    assert len(tail) == 80 and tail[-1] == "boom in ./repo/x.py" and tail[0] == "line 21"
    assert run.verdict == "has_issues"
    assert run.verdict_reasons[0] == {"kind": "ci", "text": "CI failed on the head: test"}

    events = len(await world.store.dev_events(world.run_id))
    await world.poll()
    # the same red head: the jobs and the logs of the red runs are read again for the missing lint log
    assert world.host.named("failed_jobs") == [("failed_jobs", 1)] * 2
    assert world.host.named("job_log") == [("job_log", 11), ("job_log", 12)] * 2
    assert len(await world.findings("ci")) == 2
    assert len(await world.store.dev_events(world.run_id)) == events
    assert [e.detail for e in await world.events("ci")] == [{"result": "red", "failed": ["test"]}]


async def test_a_red_status_context_is_a_finding_and_meridians_own_is_not(world: World) -> None:
    world.host.contexts = {"deploy/preview": "error", "meridian/review": "failure"}
    run = await world.poll()
    [found] = await world.findings("ci")
    assert found.scenario == "The status deploy/preview is error"
    assert run.verdict_reasons[0]["text"] == "CI failed on the head: deploy/preview"


async def test_green_after_red_fixes_the_ci_findings(world: World) -> None:
    world.host.runs = [RED]
    world.host.jobs = {1: [CiJob(11, "unit", "https://j/11")]}
    await world.poll()
    new = commit(world.clone, "fix.txt", "f\n", "fix")
    assert await world.ws.push(await world.run(), world.repo) == "pushed"
    world.set_pull(head_sha=new)
    world.host.runs = [GREEN]
    run = await world.poll()

    [found] = await world.findings("ci")
    assert (found.state, found.closed_sha) == ("fixed", new)
    assert (run.head_sha, run.verdict, run.verdict_sha) == (new, "passes", new)


async def test_behind_merges_the_base_and_pushes(world: World) -> None:
    other = world.hand_clone()
    base = commit(other, "b.txt", "b\n", "on main")
    sh(other, "push", "-q", "origin", "main")
    head = world.host.pull_state.head_sha
    world.set_pull(mergeable_state="behind")
    run = await world.poll()

    merge = sh(world.remote, "rev-parse", "refs/heads/meridian/wo-1")
    assert sh(world.remote, "log", "-1", "--format=%P", merge).split() == [head, base]
    assert [(e.sha, e.kind) for e in await world.events("push")] == [(merge, "push")]
    assert run.head_sha == merge
    assert world.host.named("ci_runs") == []  # the new head has no CI yet
    assert run.verdict is None


async def test_dirty_with_a_conflict_raises_a_conflict_finding(world: World) -> None:
    other = world.hand_clone()
    commit(other, "test_mine.py", "other\n", "the same file on main")
    sh(other, "push", "-q", "origin", "main")
    head = world.host.pull_state.head_sha
    world.set_pull(mergeable=False, mergeable_state="dirty")
    run = await world.poll()

    [found] = await world.findings("conflict")
    assert found.scenario == "The branch conflicts with main in: test_mine.py"
    assert (found.detail, found.stage, found.severity) == (
        {"files": ["test_mine.py"]},
        "pr",
        "important",
    )
    assert (await world.ws.state(run)).dirty == ()
    assert await world.ws.head(run) == head
    assert sh(world.remote, "rev-parse", "refs/heads/meridian/wo-1") == head
    assert await world.events("push") == []
    assert run.verdict == "has_issues"
    assert [r["kind"] for r in run.verdict_reasons] == ["findings", "mergeable"]


async def test_a_conflicted_head_with_no_ci_run_gets_has_issues(world: World) -> None:
    # GitHub runs no `pull_request` workflow while the PR has a conflict (MERIDIAN-182)
    other = world.hand_clone()
    commit(other, "test_mine.py", "other\n", "the same file on main")
    sh(other, "push", "-q", "origin", "main")
    world.set_pull(mergeable=False, mergeable_state="dirty")
    world.host.runs = []
    run = await world.poll()
    [found] = await world.findings("conflict")
    assert found.state == "open"
    assert (run.verdict, run.verdict_sha) == ("has_issues", run.head_sha)
    assert [r["kind"] for r in run.verdict_reasons] == ["findings", "mergeable"]
    taken = await world.store.take_waiting(1)
    assert taken is not None and (taken.id, taken.state) == (run.id, "fixing")


async def test_a_job_green_after_a_re_run_closes_its_disputed_finding(world: World) -> None:
    world.host.runs = [RED]
    world.host.jobs = {1: [CiJob(11, "unit", "https://j/11")]}
    await world.poll()
    [found] = await world.findings("ci")
    await world.store.set_finding(found.id, "disputed", dispute="it fails on main too")
    assert (await world.poll()).verdict == "has_issues"
    world.host.runs = [GREEN]  # the owner ran the job again
    run = await world.poll()
    [found] = await world.findings("ci")
    assert (found.state, found.closed_sha) == ("fixed", run.head_sha)
    assert (run.verdict, run.verdict_sha) == ("passes", run.head_sha)


async def test_a_resolved_conflict_is_fixed(world: World) -> None:
    other = world.hand_clone()
    commit(other, "test_mine.py", "other\n", "the same file on main")
    sh(other, "push", "-q", "origin", "main")
    world.set_pull(mergeable=False, mergeable_state="dirty")
    await world.poll()
    world.set_pull(mergeable=True, mergeable_state="clean")
    await world.poll()
    [found] = await world.findings("conflict")
    assert found.state == "fixed"


async def test_a_head_pushed_by_hand_is_followed(world: World) -> None:
    other = world.hand_clone()
    sh(other, "checkout", "-q", "meridian/wo-1")
    sha = commit(other, "hand.txt", "h\n", "by hand")
    sh(other, "push", "-q", "origin", "meridian/wo-1")
    world.set_pull(head_sha=sha)
    run = await world.poll()

    assert await world.events("push") == [
        NewEvent("meridian", "push", sha, {"outside": True, "fast_forward": True})
    ]
    assert run.head_sha == sha
    assert await world.ws.head(run) == sha
    assert world.host.named("ci_runs") == [("ci_runs", sha)]
    assert run.verdict_sha == sha


async def test_a_deleted_comment_is_posted_again(world: World) -> None:
    await world.poll()
    world.host.comment_gone = True
    world.host.runs = []
    run = await world.poll()
    assert [c[1] for c in world.host.named("edit_comment")] == [101]
    assert len(world.host.named("add_comment")) == 2
    assert run.verdict_comment_id == 102


@pytest.mark.parametrize("merged", [True, False])
async def test_a_merged_pr_ends_the_run(world: World, merged: bool) -> None:
    at = datetime(2026, 12, 13, 9, 30, tzinfo=UTC)
    world.set_pull(
        state="closed", merged=merged, merged_by="github:octo" if merged else None,
        merged_at=at if merged else None,
    )  # fmt: skip
    before = datetime.now(UTC)
    run = await world.poll()
    assert run.ended_at is not None and run.ended_at >= before
    if merged:
        assert (run.state, run.merged_by, run.merged_at) == ("merged", "github:octo", at)
        assert len(await world.events("merged")) == 1
    else:
        assert (run.state, run.merged_by) == ("closed", None)
        assert len(await world.events("closed")) == 1
    assert world.host.named("ci_runs") == world.host.named("set_status") == []


async def test_a_missing_test_file_is_a_reason(world: World) -> None:
    report = {"tests": [{"scenario": "SC-1", "path": "test_gone.py", "name": "test_it"}]}
    assert await world.store.change_run(world.run_id, "pr_open", "pr_open", None, report=report)
    run = await world.poll()
    assert run.verdict == "has_issues"
    assert run.verdict_reasons == [
        {
            "kind": "tests",
            "text": "The test file test_gone.py of the scenario SC-1 is not at the head",
        }
    ]


async def test_a_host_error_writes_nothing(world: World) -> None:
    world.host.status_fails = True
    with pytest.raises(RuntimeError, match="502"):
        await world.poll()
    run = await world.run()
    assert (run.verdict, run.verdict_sha, run.verdict_reasons, run.verdict_comment_id) == (
        None, None, [], None,
    )  # fmt: skip
    assert await world.events("verdict") == []
    assert world.host.named("add_comment") == []


async def test_a_run_that_left_pr_open_ends_the_poll(world: World) -> None:
    run = await world.run()  # read before the run is stopped, as the service reads it
    assert await world.store.change_run(world.run_id, "pr_open", "stopped", None)
    other = world.hand_clone()
    sh(other, "checkout", "-q", "meridian/wo-1")
    world.set_pull(head_sha=commit(other, "hand.txt", "h\n", "by hand"))
    sh(other, "push", "-q", "origin", "meridian/wo-1")
    await world.watch(run).poll()
    assert await world.events("push") == []
    assert world.host.named("ci_runs") == world.host.named("set_status") == []


async def test_a_repo_without_ci_passes_on_the_gate_of_the_head(world: World) -> None:
    world.repo = replace(world.repo, has_ci=False)
    run = await world.poll()
    assert run.verdict_reasons == [{"kind": "ci", "text": "The gate has not passed on the head"}]
    head = world.host.pull_state.head_sha
    await world.store.add_event(world.run_id, NewEvent("meridian", "gate", head, {}))
    run = await world.poll()
    assert run.verdict == "passes"
    assert world.host.named("ci_runs") == world.host.named("statuses") == []


async def test_two_runs_of_one_name_give_one_finding_per_failed_job(world: World) -> None:
    # a workflow `on: [push, pull_request]` runs twice on one head
    world.host.runs = [replace(RED, id=1), replace(GREEN, id=2), replace(RED, id=3)]
    unit = CiJob(11, "unit", "https://j/11")
    world.host.jobs = {1: [unit], 2: [CiJob(21, "lint", "https://j/21")], 3: [unit]}
    await world.poll()
    assert [f.scenario for f in await world.findings("ci")] == ["The CI job test / unit failed"]
    assert world.host.named("failed_jobs") == [("failed_jobs", 1), ("failed_jobs", 3)]


async def test_a_red_run_with_no_failed_job_gets_a_finding(world: World) -> None:
    world.host.runs = [replace(RED, conclusion="startup_failure")]
    await world.poll()
    [found] = await world.findings("ci")
    assert found.scenario == "The CI run test ended startup_failure"
    assert found.detail == {"url": RED.url, "log": "The log is not available."}


async def test_a_missing_log_is_read_again(world: World) -> None:
    world.host.runs = [RED]
    world.host.jobs = {1: [CiJob(11, "unit", "https://j/11")]}
    await world.poll()
    [found] = await world.findings("ci")
    assert found.detail["log"] == "The log is not available."

    world.host.logs = {11: "boom\n"}
    await world.poll()
    [found] = await world.findings("ci")
    assert found.detail == {"url": "https://j/11", "log": "boom"}
    assert len(await world.events("ci")) == 1

    await world.poll()
    assert world.host.named("job_log") == [("job_log", 11)] * 2
    assert len(await world.findings("ci")) == 1


async def test_a_red_head_with_only_a_run_finding_reads_its_jobs_once(world: World) -> None:
    world.host.runs = [replace(RED, conclusion="startup_failure")]
    for _ in range(3):
        await world.poll()
    assert world.host.named("failed_jobs") == [("failed_jobs", 1)]


async def test_a_log_missing_after_the_re_read_stays_missing(world: World) -> None:
    world.host.runs = [RED]
    world.host.jobs = {1: [CiJob(11, "unit", "https://j/11")]}
    for _ in range(3):
        await world.poll()
    assert world.host.named("job_log") == [("job_log", 11)] * 2
    [found] = await world.findings("ci")
    assert found.detail == {
        "url": "https://j/11",
        "log": "The log is not available.",
        "retried": True,
    }


async def test_a_rewritten_head_is_not_merged_and_still_gets_its_verdict(
    world: World, monkeypatch: pytest.MonkeyPatch
) -> None:
    other = world.hand_clone()
    sh(other, "checkout", "-q", "-B", "meridian/wo-1", "origin/main")
    sha = commit(other, "new.txt", "n\n", "rewritten")
    sh(other, "push", "-q", "--force", "origin", "meridian/wo-1")
    merges: list[object] = []

    async def spy(*args: object) -> list[str]:
        merges.append(args)
        return []

    monkeypatch.setattr(world.ws, "merge_base", spy)
    world.set_pull(head_sha=sha, mergeable=False, mergeable_state="dirty")
    for _ in range(2):  # the next poll too: the head is the run's now
        run = await world.poll()
    assert merges == []
    assert [e.detail["fast_forward"] for e in await world.events("push")] == [False]
    assert sh(world.remote, "rev-parse", "refs/heads/meridian/wo-1") == sha
    assert (run.verdict, run.verdict_sha) == ("has_issues", sha)
    assert {"kind": "mergeable", "text": "The PR cannot be merged (dirty)"} in run.verdict_reasons


async def test_a_rejected_merge_push_ends_the_poll(world: World) -> None:
    other = world.hand_clone()
    commit(other, "b.txt", "b\n", "on main")
    sh(other, "push", "-q", "origin", "main")
    sh(other, "checkout", "-q", "meridian/wo-1")
    commit(other, "hand.txt", "h\n", "by hand, not yet in the PR state")
    sh(other, "push", "-q", "origin", "meridian/wo-1")
    world.set_pull(mergeable_state="behind")
    run = await world.poll()
    assert await world.events("push") == []
    assert world.host.named("ci_runs") == world.host.named("set_status") == []
    assert run.verdict is None


async def test_a_stale_behind_with_nothing_to_merge_goes_on_to_the_verdict(world: World) -> None:
    head = world.host.pull_state.head_sha
    world.set_pull(mergeable_state="behind")
    run = await world.poll()
    assert await world.events("push") == []
    assert (run.head_sha, run.verdict_sha, run.verdict) == (head, head, "passes")


async def test_a_job_red_again_on_a_new_head_gets_the_new_log(world: World) -> None:
    world.host.runs = [RED]
    world.host.jobs = {1: [CiJob(11, "unit", "https://j/11")]}
    world.host.logs = {11: "log A\n"}
    await world.poll()
    new = commit(world.clone, "fix.txt", "f\n", "a round's fix")
    assert await world.ws.push(await world.run(), world.repo) == "pushed"
    world.set_pull(head_sha=new)
    world.host.runs = [replace(RED, id=2)]
    world.host.jobs = {2: [CiJob(21, "unit", "https://j/21")]}
    world.host.logs = {21: "log B\n"}
    await world.poll()
    [found] = await world.findings("ci")
    assert (found.state, found.detail) == ("open", {"url": "https://j/21", "log": "log B"})


async def test_a_log_missing_on_a_new_head_is_read_again(world: World) -> None:
    world.host.runs = [RED]
    world.host.jobs = {1: [CiJob(11, "unit", "https://j/11")]}
    world.host.logs = {11: "log A\n"}
    await world.poll()
    new = commit(world.clone, "fix.txt", "f\n", "a round's fix")
    assert await world.ws.push(await world.run(), world.repo) == "pushed"
    world.set_pull(head_sha=new)
    world.host.runs = [replace(RED, id=2)]
    world.host.jobs = {2: [CiJob(21, "unit", "https://j/21")]}
    await world.poll()  # the log of job 21 is not there yet
    [found] = await world.findings("ci")
    assert found.detail == {"url": "https://j/21", "log": "The log is not available."}

    world.host.logs = {21: "log B\n"}
    await world.poll()
    [found] = await world.findings("ci")
    assert (found.state, found.detail) == ("open", {"url": "https://j/21", "log": "log B"})
    assert world.host.named("job_log") == [("job_log", 11), ("job_log", 21), ("job_log", 21)]


async def test_a_conflict_on_new_files_gets_the_new_files(world: World) -> None:
    other = world.hand_clone()
    commit(other, "test_mine.py", "other\n", "the same file on main")
    sh(other, "push", "-q", "origin", "main")
    world.set_pull(mergeable=False, mergeable_state="dirty")
    await world.poll()
    # the head moves; the base now conflicts in a second file too
    new = commit(world.clone, "b.txt", "mine\n", "a round's commit")
    assert await world.ws.push(await world.run(), world.repo) == "pushed"
    commit(other, "b.txt", "theirs\n", "main writes b.txt")
    sh(other, "push", "-q", "origin", "main")
    world.set_pull(head_sha=new)
    await world.poll()
    [found] = [f for f in await world.findings("conflict") if f.state == "open"]
    assert found.detail == {"files": ["b.txt", "test_mine.py"]}


async def test_the_poll_passes_the_review_facts_to_the_verdict(world: World) -> None:
    head = world.host.pull_state.head_sha
    assert await world.store.change_run(
        world.run_id, "pr_open", "pr_open", None, pr_review_sha=None
    )
    run = await world.poll()
    assert (run.verdict, run.verdict_reasons) == (
        "checking", [{"kind": "review", "text": "The PR review has not run yet"}],
    )  # fmt: skip
    [status] = world.host.named("set_status")
    assert status[2:4] == ("pending", "The PR review has not run yet")
    failed = NewEvent("meridian", "failed", head, {"pr_review": True, "reason": "a lens broke"})
    assert await world.store.change_run(world.run_id, "pr_open", "pr_open", failed)
    run = await world.poll()
    assert (run.verdict, run.verdict_reasons) == (
        "has_issues", [{"kind": "review", "text": "The PR review failed: a lens broke"}],
    )  # fmt: skip
