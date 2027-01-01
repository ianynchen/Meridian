"""One fix round after the PR (`PrFixLoop`), with the real store, the real authoring and ticket
services, real git (a local repo reached by its SSH URL) and a scripted coding session and
reviewer. The run comes to `pr_open` by the real path (a wave), then the store's taker moves it to
`fixing` as the service does."""

import os
import shutil
from dataclasses import dataclass, replace
from pathlib import Path
from types import SimpleNamespace
from typing import cast
from uuid import uuid4

import pytest
from metric_recorder import MetricRecorder
from test_development_service import (  # noqa: F401
    IDS,
    LIMITS,
    PROVES,
    Ask,
    FakeEngine,
    FewerBugs,
    LocalDocker,
    Make,
    PlantedBugs,
    Script,
    Turn,
    _Decided,
    all_fixed,
    commit,
    docker,
    engine,
    entries,
    fix_answer,
    gate_tools,
    git,
    good,
    host,
    make,
    planted_steps,
    ready,
    remotes,
    reviewed_prs,
    run_of,
    run_wave,
    settings,
    tools,
)
from test_integration_plan_checks import Integration, design  # noqa: F401
from test_low_level_state import service  # noqa: F401
from test_ticket_service import hub, queued, shop, systems, tickets  # noqa: F401
from test_work_queue_service import W1

from meridian.adapters.store import MeridianStore
from meridian.application.assistants.engine import EngineTurn
from meridian.application.assistants.prompts import code_fresh_prompt
from meridian.application.authoring import AuthoringService, WorkQueueService
from meridian.application.development.actions import Button, actions
from meridian.application.development.coding import Job, RunGone
from meridian.application.development.earlierlinks import Link
from meridian.application.development.plantedbugs import NotDone
from meridian.application.development.ports import (
    CAP,
    PLANTED_BUG,
    RED_PROOF,
    DevRunRow,
    FindingRow,
    NewFinding,
)
from meridian.application.development.prfix import PrFixLoop
from meridian.application.development.review import findings_text
from meridian.application.development.services import LocalServices
from meridian.application.development.verdict import decide
from meridian.application.development.workspace import Workspaces
from meridian.application.docmodel import load_declaration
from meridian.application.identity import operator
from meridian.application.ports import RepoRow
from meridian.application.systems.service import SystemsService

RED = NewFinding(
    "ci", "important", "The CI job test / unit failed",
    detail={"url": "https://github.com/acme/api/actions/runs/1", "log": "1 test failed"},
)  # fmt: skip


@dataclass
class World:
    store: MeridianStore
    engine: FakeEngine
    authoring: AuthoringService
    job: Job
    repo: RepoRow  # has_ci True: a round runs no gate
    remote: Path
    clone: Path
    tmp: Path
    run_id: object
    mark: int = 0  # the events before the round

    async def run(self) -> DevRunRow:
        run = await self.store.dev_run(self.run_id)  # type: ignore[arg-type]
        assert run is not None
        return run

    async def due(self, *found: NewFinding, **fields: object) -> DevRunRow:
        """The PR head judged `has_issues` with `found` (stage `pr`), then taken as the service
        takes it."""
        run = await self.run()
        if found:
            await self.store.add_findings(
                run.id, found, round=0, sha=run.head_sha, actor="meridian", stage="pr"
            )
        self.mark = len(await self.store.dev_events(run.id))
        fields = {"verdict": "has_issues", "verdict_sha": run.head_sha, **fields}
        assert await self.store.change_run(run.id, "pr_open", "pr_open", None, **fields)
        taken = await self.store.take_waiting(5)
        assert taken is not None and (taken.id, taken.state) == (run.id, "fixing")
        return taken

    async def not_due_until_judged(self) -> None:
        """An end that pushed nothing leaves the head unjudged: no slot takes the run until
        the poll writes the verdict again (`due` writes it as the poll does)."""
        run = await self.run()
        assert (run.state, run.verdict_sha) == ("pr_open", None)
        assert await self.store.take_waiting(5) is None

    async def drive(self, run: DevRunRow, repo: RepoRow | None = None) -> DevRunRow:
        assert run.head_sha is not None

        async def read() -> RepoRow:
            return repo or self.repo

        loop = PrFixLoop(
            self.store, self.authoring, load_declaration(), run, read, self.job,
            pr_head=run.head_sha,
        )  # fmt: skip
        await loop.drive()
        return await self.run()

    def remote_head(self, branch: str) -> str:
        return git(self.remote, "rev-parse", branch)

    def base_moves(self) -> str:
        """A commit on `main` of the remote (its work tree is on `main`) that conflicts with
        the branch's test file."""
        return commit(self.remote, "tests/test_it.py", "the base changes the test")

    def push_outside(self, branch: str, path: str, message: str) -> str:
        """A commit on `branch` of the remote from another clone (the owner)."""
        other = self.tmp / f"other-{uuid4().hex[:6]}"
        git(self.tmp, "clone", "-q", "-b", branch, str(self.remote), str(other))
        sha = commit(other, path, message)
        git(other, "push", "-q", "origin", branch)
        return sha

    async def events(self, kind: str) -> list[dict[str, object]]:
        return [
            {"sha": e.sha, **e.detail}
            for e in (await self.store.dev_events(self.run_id))[self.mark :]  # type: ignore[arg-type]
            if e.kind == kind
        ]

    async def findings(self, source: str) -> list[FindingRow]:
        return [
            f for f in await self.store.findings(self.run_id)  # type: ignore[arg-type]
            if f.source == source
        ]  # fmt: skip


@pytest.fixture
async def world(
    make: Make, ready: Integration, engine: FakeEngine, meridian_store: MeridianStore,  # noqa: F811
    service: AuthoringService, systems: SystemsService, remotes: Path,  # noqa: F811
    tmp_path: Path,
) -> World:  # fmt: skip
    """W1 at `pr_open` with its PR head pushed to `api.git`; the service is stopped."""
    dev = await run_wave(make, ready)
    await dev.aclose()
    run = await run_of(meridian_store, ready.tdd, W1)
    assert run.state == "pr_open" and run.pr_number is not None
    found = await systems.system_named("Shop")
    assert found is not None
    repo = next(r for r in found[1] if r.id == run.repo_id)
    sets = settings(tmp_path)
    job = Job(engine, sets, Workspaces(sets.work_dir), LIMITS, adapters=())
    return World(
        meridian_store, engine, service, job, replace(repo, has_ci=True), remotes / "api.git",
        job.workspaces.folder(run.id).repo, tmp_path, run.id,
    )  # fmt: skip


def answer_all(t: Turn, action: str, sha: str = "") -> EngineTurn:
    answers = [
        {"id": i, "action": action, "commit": sha[:7], "evidence": "" if sha else "a.py:1 holds it"}
        for i in dict.fromkeys(IDS.findall(t.prompt))
    ]
    return EngineTurn(
        True,
        {"answers": answers, "tests": [], "proof": [], "changed_tests": []},
        None,
        {"input_tokens": 10},
    )


async def test_a_red_ci_round_fixes_pushes_and_goes_back_to_pr_open(world: World) -> None:
    run = await world.due(RED)
    pr_head = run.head_sha
    assert run.rounds_post == 1
    after = await world.drive(run)
    assert after.state == "pr_open" and after.rounds_post == 1
    assert after.head_sha == git(world.clone, "rev-parse", "HEAD") != pr_head
    assert world.remote_head(run.branch) == after.head_sha
    [f] = await world.findings("ci")
    assert f.state == "open"  # the next poll's CI closes it
    [fix] = await world.events("fix")
    assert (fix["finding"], fix["round"]) == (str(f.id), 1)
    assert await world.events("push") == [{"sha": after.head_sha, "branch": run.branch}]
    # rounds 1 and 2 resume the coding session
    assert world.engine.opened[-1]["session_id"] == run.session_id
    # the new head is not judged yet: no second round
    assert await world.store.take_waiting(5) is None


async def test_a_conflict_round_resolves_and_pushes(world: World) -> None:
    world.base_moves()
    resolved: list[str] = []

    async def resolves(t: Turn) -> EngineTurn:
        assert (t.cwd / ".git" / "MERGE_HEAD").exists()
        (t.cwd / "tests/test_it.py").write_text("# both\n")
        git(t.cwd, "add", "tests/test_it.py")
        git(t.cwd, "commit", "-q", "--no-edit")
        resolved.append(git(t.cwd, "rev-parse", "HEAD"))
        return answer_all(t, "fixed", resolved[-1])

    world.engine.scripts[W1] = resolves
    conflict = NewFinding(
        "conflict", "important", "The branch conflicts with main in: tests/test_it.py",
        detail={"files": ["tests/test_it.py"]},
    )  # fmt: skip
    run = await world.due(conflict)
    after = await world.drive(run)
    assert after.state == "pr_open" and after.head_sha == resolved[0]
    assert world.remote_head(run.branch) == resolved[0]
    parents = git(world.remote, "rev-list", "--parents", "-n1", resolved[0]).split()
    assert parents[1:] == [run.head_sha, world.remote_head("main")]  # a merge commit
    assert not (world.clone / ".git" / "MERGE_HEAD").exists()
    # the base's commit that the merge brought is not the agent's
    assert [e["sha"] for e in await world.events("commit")] == resolved


async def test_a_round_after_the_polls_base_merge_records_only_the_agents_commit(
    world: World,
) -> None:
    run = await world.run()
    commit(world.remote, "docs/base.md", "the base moves")
    # the poll's merge of the base, pushed as the poll pushes it
    assert await world.job.workspaces.merge_base(run, world.repo) == []
    merged = git(world.clone, "rev-parse", "HEAD")
    assert merged != run.head_sha
    assert await world.job.workspaces.push(run, world.repo) == "pushed"
    taken = await world.due(RED, head_sha=merged, verdict_sha=merged)
    after = await world.drive(taken)
    assert after.head_sha != merged
    assert [e["sha"] for e in await world.events("commit")] == [after.head_sha]


async def test_a_conflict_round_holds_the_base_commits_out_of_the_checks(
    world: World, monkeypatch: pytest.MonkeyPatch
) -> None:
    # the base's own commit: a workflow change and a file of its own, beside the conflict
    (world.remote / ".github/workflows").mkdir(parents=True)
    (world.remote / ".github/workflows/ci.yml").write_text("on: [push]\n")
    (world.remote / "docs").mkdir()
    (world.remote / "docs/base_only.md").write_text("the base's own text\n")
    (world.remote / "tests").mkdir(exist_ok=True)
    (world.remote / "tests/test_left.py").write_text("# the base's test\n")
    (world.remote / "tests/test_edited.py").write_text("# the base's test\n")
    git(world.remote, "add", ".github", "docs", "tests")
    git(world.remote, "commit", "-q", "-m", "the base changes its workflow")
    world.base_moves()

    async def links(*_: object, **__: object) -> list[Link]:
        return [
            Link(uuid4(), "T", "IS-OLD-1", {}, path, "test_it", "")
            for path in ("tests/test_left.py", "tests/test_edited.py", "tests/test_it.py")
        ]

    monkeypatch.setattr("meridian.application.development.coding.links_of", links)

    async def resolves(t: Turn) -> EngineTurn:
        if t.n == 1:
            (t.cwd / "tests/test_it.py").write_text("# both\n")
            git(t.cwd, "add", "tests/test_it.py")
            git(t.cwd, "commit", "-q", "--no-edit")
            commit(t.cwd, "tests/test_edited.py", "make the base's test green")
        # the second turn gives the answers again, with the reason
        first = replace(t, prompt=t.session.prompts[0])
        out = answer_all(first, "fixed", git(t.cwd, "rev-parse", "HEAD"))
        assert out.structured_output is not None
        if t.n > 1:
            out.structured_output["changed_tests"] = [
                {"path": f"tests/test_{n}.py", "name": "test_it", "why": "Both stay."}
                for n in ("it", "edited")
            ]
        return out

    world.engine.scripts[W1] = resolves
    conflict = NewFinding(
        "conflict", "important", "The branch conflicts with main in: tests/test_it.py",
        detail={"files": ["tests/test_it.py"]},
    )  # fmt: skip
    run = await world.due(conflict)
    after = await world.drive(run)
    assert world.remote_head(run.branch) == after.head_sha != run.head_sha
    assert await world.findings("weakened-check") == []  # the base's workflow is not the agent's
    [re_review] = [a for a in world.engine.asks if a.kind == "re_review"]
    assert "base_only.md" not in re_review.prompt and "ci.yml" not in re_review.prompt
    assert "tests/test_it.py" in re_review.prompt  # the run's own change
    # a conflict file and a brought file that the agent edits need their reason; a file with
    # the content that the base brought needs none
    repair = world.engine.of(W1)[-1].prompts[1]
    assert "tests/test_it.py" in repair and "tests/test_edited.py" in repair
    assert "test_left.py" not in repair


async def test_an_open_pre_pr_weakened_check_still_in_the_change_stays_open(
    world: World,
) -> None:
    run = await world.run()
    # a skip marker in the change before the PR, left open after the loop before the PR
    other = world.tmp / "skip"
    git(world.tmp, "clone", "-q", "-b", run.branch, str(world.remote), str(other))
    (other / "tests/test_skip.py").write_text("import pytest\n\n\n@pytest.mark.skip\n")
    git(other, "add", "tests/test_skip.py")
    git(other, "commit", "-q", "-m", "skip it")
    git(other, "push", "-q", "origin", run.branch)
    sha = git(other, "rev-parse", "HEAD")
    [kept] = await world.store.add_findings(
        run.id,
        [
            NewFinding(
                "weakened-check", "important", "a skip", path="tests/test_skip.py", line=4,
                quote="@pytest.mark.skip",
            )
        ],
        round=1, sha=sha, actor="meridian", stage="pre_pr",
    )  # fmt: skip
    taken = await world.due(RED, head_sha=sha, verdict_sha=sha)
    after = await world.drive(taken)
    assert after.head_sha != sha  # the round committed and pushed its fix
    [w] = await world.findings("weakened-check")
    assert (w.id, w.state, w.stage) == (kept.id, "open", "pre_pr")


@pytest.mark.parametrize("ends", ["uncommitted", "disputed"])
async def test_an_unfinished_merge_is_aborted_and_nothing_is_pushed(
    world: World, ends: str
) -> None:
    world.base_moves()

    async def leaves(t: Turn) -> EngineTurn:
        if ends == "uncommitted":  # a file resolved, not committed: the check refuses it
            (t.cwd / "tests/test_it.py").write_text("# half\n")
        else:  # the branch's side kept and staged: a clean tree, the merge still in progress
            git(t.cwd, "checkout", "--ours", "tests/test_it.py")
            git(t.cwd, "add", "tests/test_it.py")
        return answer_all(t, "disputed")

    world.engine.scripts[W1] = leaves
    conflict = NewFinding(
        "conflict", "important", "The branch conflicts with main in: tests/test_it.py",
        detail={"files": ["tests/test_it.py"]},
    )  # fmt: skip
    run = await world.due(conflict)
    after = await world.drive(run)
    assert (after.state, after.head_sha) == ("pr_open", run.head_sha)
    assert world.remote_head(run.branch) == run.head_sha
    assert await world.events("push") == []
    assert not (world.clone / ".git" / "MERGE_HEAD").exists()
    assert git(world.clone, "rev-parse", "HEAD") == run.head_sha
    [f] = await world.findings("conflict")
    if ends == "uncommitted":
        assert f.state == "open" and after.rounds_post == 1  # a failed round counts
        [failed] = await world.events("failed")
        assert failed["round"] == 1
        assert str(failed["reason"]).startswith("The fix round 1 gave no answer:")
    else:
        assert f.state == "disputed" and after.rounds_post == 0  # a dispute is not a round


@pytest.fixture
async def small(queue: WorkQueueService, ready: Integration) -> None:  # noqa: F811
    """W1 starts `small`: its `tier_start`."""
    await queue.set_tier(ready.tdd, ready.api_plan, W1, "small")


async def test_round_3_uses_a_fresh_session_one_tier_above_the_pr_tier(
    small: None, world: World
) -> None:
    # the loop before the PR bumped `small` to `standard`; `tier_start` + 1 would stay
    # `standard`, the PR tier + 1 is `complex`
    before = await world.run()
    assert await world.store.change_run(
        before.id, "pr_open", "pr_open", None, tier_now="standard", tier_pr="standard",
        rounds_post=2,
    )  # fmt: skip
    run = await world.due(RED)
    assert run.rounds_post == 3
    n = len(world.engine.opened)
    after = await world.drive(run)
    assert (after.state, after.tier_now, after.rounds_post) == ("pr_open", "complex", 3)
    opened = world.engine.opened[n]
    assert opened["session_id"] == after.session_id != run.session_id
    assert opened["workspace"].profile == "opus"  # type: ignore[attr-defined]
    [bump] = await world.events("tier_bump")
    assert (bump["from"], bump["to"], bump["round"]) == ("standard", "complex", 3)
    [f] = await world.findings("ci")
    folder = world.job.workspaces.folder(run.id)
    assert world.engine.sessions[n].prompts[0] == code_fresh_prompt(
        3, 3, 5, str(folder.brief), str(folder.report), run.base_sha or "", findings_text([f]), "",
        "Docker: no. Local services: no.",
    )  # fmt: skip
    [re_review] = [a for a in world.engine.asks if a.kind == "re_review"]
    assert re_review.profile == "opus"  # the reviewer: one tier above the coder, Opus stays


async def test_a_dispute_only_round_does_not_count(world: World) -> None:
    async def disputes(t: Turn) -> EngineTurn:
        return fix_answer(t, "disputed")

    world.engine.scripts[W1] = disputes
    run = await world.due(RED)
    after = await world.drive(run)
    assert (after.state, after.rounds_post, after.head_sha) == ("pr_open", 0, run.head_sha)
    [f] = await world.findings("ci")
    assert (f.state, f.dispute) == ("disputed", "src/a.py:1 holds it")
    assert [a.kind for a in world.engine.asks if a.kind == "answer"] == []  # the owner's
    assert await world.events("push") == []


async def test_a_skip_marker_added_by_the_agent_is_a_weakened_check_of_stage_pr(
    world: World,
) -> None:
    async def skips(t: Turn) -> EngineTurn:
        (t.cwd / "tests/test_it.py").write_text("import pytest\n\n\n@pytest.mark.skip\n")
        git(t.cwd, "commit", "-q", "-am", "make CI green")
        return answer_all(t, "fixed", git(t.cwd, "rev-parse", "HEAD"))

    world.engine.scripts[W1] = skips
    run = await world.due(RED)
    after = await world.drive(run)
    [w] = await world.findings("weakened-check")
    assert (w.stage, w.state, w.severity, w.raised_sha) == (
        "pr", "open", "important", after.head_sha,
    )  # fmt: skip
    assert w.quote == "@pytest.mark.skip"
    assert world.remote_head(run.branch) == after.head_sha  # pushed: the verdict sees it


async def test_the_scoped_re_review_finding_gets_stage_pr(world: World) -> None:
    async def reviews(ask: Ask) -> dict[str, object] | None:
        if ask.kind != "re_review":
            return None
        new = {
            "severity": "important", "path": "src/fix.py", "line": 7,  # the quote corrects it
            "quote": ask.line("src/fix.py"), "scenario": "the fix breaks S1", "why": "wrong",
            "proof": None,
        }  # fmt: skip
        gone = {**new, "line": 9, "quote": "not there", "scenario": "a line that is not there"}
        return {"verdicts": [], "new": [new, gone]}

    world.engine.reviews[W1] = reviews
    run = await world.due(RED)
    after = await world.drive(run)
    [re_review] = [a for a in world.engine.asks if a.kind == "re_review"]
    # the round's own commits only: not the commit before the PR
    assert "fix it" in re_review.prompt and "add a test" not in re_review.prompt
    kept, dropped = await world.findings("reviewer")
    assert (kept.stage, kept.state, kept.raised_sha, kept.scenario) == (
        "pr", "open", after.head_sha, "the fix breaks S1",
    )  # fmt: skip
    assert (kept.path, kept.line) == ("src/fix.py", 1)
    assert (dropped.stage, dropped.state) == ("pr", "dropped")
    review = (await world.events("review"))[-1]
    assert (review["sha"], review["round"], review["findings"], review["dropped"]) == (
        after.head_sha, 1, 1, 1,
    )  # fmt: skip


async def test_a_rejected_push_keeps_the_pr_head(world: World) -> None:
    run = await world.due(RED)
    owner: list[str] = []

    async def races(t: Turn) -> EngineTurn:
        owner.append(world.push_outside(run.branch, "docs/owner.md", "the owner's change"))
        return fix_answer(t)

    world.engine.scripts[W1] = races
    after = await world.drive(run)
    assert (after.state, after.head_sha) == ("pr_open", run.head_sha)
    assert world.remote_head(run.branch) == owner[0]
    [push] = await world.events("push")
    assert push["rejected"] is True
    await world.not_due_until_judged()
    assert (await world.due()).rounds_post == 2  # the poll judged the head again


async def test_a_failed_session_goes_back_to_pr_open_and_counts(world: World) -> None:
    async def fails(t: Turn) -> EngineTurn:
        if t.n == 1:
            commit(t.cwd, "src/lost.py", "a commit of the failed round")
        return EngineTurn(False, None, "the model stopped", {"input_tokens": 1})

    world.engine.scripts[W1] = fails
    run = await world.due(RED)
    after = await world.drive(run)
    assert (after.state, after.rounds_post, after.head_sha) == ("pr_open", 1, run.head_sha)
    assert after.error is None and after.ended_at is None
    [failed] = await world.events("failed")
    assert failed == {
        "sha": None, "round": 1,
        "reason": "The fix round 1 gave no answer: The session gave no report: the model stopped",
    }  # fmt: skip
    assert world.remote_head(run.branch) == run.head_sha
    await world.not_due_until_judged()

    world.engine.scripts[W1] = good  # the next round starts from the PR head
    again = await world.drive(await world.due())
    assert again.rounds_post == 2
    log = git(world.remote, "log", "--format=%s", run.branch)
    assert "fix it" in log and "a commit of the failed round" not in log


async def test_the_no_ci_gate_only_pass_writes_a_gate_event_and_no_round(world: World) -> None:
    run = await world.run()
    sha = world.push_outside(run.branch, "docs/owner.md", "the owner's change")
    n = len(world.engine.sessions)
    taken = await world.due(head_sha=sha, verdict_sha=sha)
    assert taken.rounds_post == 0
    after = await world.drive(taken, replace(world.repo, has_ci=False))
    assert (after.state, after.rounds_post, after.head_sha) == ("pr_open", 0, sha)
    gates = await world.events("gate")
    assert (gates[-1]["sha"], gates[-1]["findings"], gates[-1]["round"]) == (sha, 0, None)
    assert len(world.engine.sessions) == n  # no session
    assert await world.events("push") == []


async def test_a_failed_gate_only_pass_waits_for_the_next_poll(
    world: World, monkeypatch: pytest.MonkeyPatch
) -> None:
    which = shutil.which
    monkeypatch.setattr(shutil, "which", lambda n: None if n == "gitleaks" else which(n))
    run = await world.run()
    sha = world.push_outside(run.branch, "docs/owner.md", "the owner's change")
    taken = await world.due(head_sha=sha, verdict_sha=sha)
    after = await world.drive(taken, replace(world.repo, has_ci=False))
    assert (after.state, after.rounds_post, after.head_sha) == ("pr_open", 0, sha)
    [failed] = await world.events("failed")
    assert (failed["sha"], failed["round"]) == (sha, None) and "gitleaks" in str(failed["reason"])
    assert not str(failed["reason"]).startswith("The round stopped on an error")
    await world.not_due_until_judged()
    # the poll judges the head again: one try for each head, never a loop
    assert await world.store.change_run(
        run.id, "pr_open", "pr_open", None, verdict="has_issues", verdict_sha=sha
    )
    assert await world.store.take_waiting(5) is None


async def test_a_raising_reviewer_ends_the_round_with_nothing_pushed(world: World) -> None:
    async def breaks(ask: Ask) -> dict[str, object] | None:
        if ask.kind == "re_review":
            raise RuntimeError("the reviewer broke")
        return None

    world.engine.reviews[W1] = breaks
    run = await world.due(RED)
    after = await world.drive(run)
    assert (after.state, after.rounds_post, after.head_sha) == ("pr_open", 1, run.head_sha)
    assert world.remote_head(run.branch) == run.head_sha
    assert await world.events("push") == []
    [failed] = await world.events("failed")
    assert failed["round"] == 1
    assert failed["reason"] == "The round stopped on an error: the reviewer broke"
    await world.not_due_until_judged()


async def test_a_conflict_that_is_gone_is_merged_with_no_session(world: World) -> None:
    commit(world.remote, "docs/base.md", "the base moves, with no conflict")
    n = len(world.engine.sessions)
    conflict = NewFinding(
        "conflict", "important", "The branch conflicts with main in: tests/test_it.py",
        detail={"files": ["tests/test_it.py"]},
    )  # fmt: skip
    run = await world.due(conflict)
    after = await world.drive(run)
    assert len(world.engine.sessions) == n  # nothing for the agent to do
    assert (after.state, after.rounds_post) == ("pr_open", 1)
    assert world.remote_head(run.branch) == after.head_sha != run.head_sha
    parents = git(world.remote, "rev-list", "--parents", "-n1", after.head_sha or "").split()
    assert parents[1:] == [run.head_sha, world.remote_head("main")]
    [re_review] = [a for a in world.engine.asks if a.kind == "re_review"]
    assert "Meridian merged the base; the merge had no conflict." in re_review.prompt
    assert "docs/base.md" not in re_review.prompt


async def test_a_run_changed_elsewhere_writes_nothing(world: World) -> None:
    run = await world.due(RED)
    # a restart elsewhere put the run back before the session opens
    assert await world.store.change_run(run.id, "fixing", "pr_open", None)
    trail = len(await world.store.dev_events(run.id))
    with pytest.raises(RunGone):
        await world.drive(run)
    assert len(await world.store.dev_events(run.id)) == trail
    assert world.remote_head(run.branch) == run.head_sha
    assert (await world.run()).state == "pr_open"


async def test_the_owners_workflow_commit_on_the_pr_branch_is_not_a_weakened_check(
    world: World,
) -> None:
    run = await world.run()
    sha = world.push_outside(run.branch, ".github/workflows/ci.yml", "the owner edits CI")
    taken = await world.due(RED, head_sha=sha, verdict_sha=sha)
    after = await world.drive(taken)
    assert world.remote_head(run.branch) == after.head_sha != sha  # the round pushed its fix
    assert await world.findings("weakened-check") == []


async def test_a_local_commit_of_a_round_leaves_the_head_at_the_pr_head(world: World) -> None:
    run = await world.due(RED)
    seen: list[str | None] = []

    async def reviews(ask: Ask) -> dict[str, object] | None:
        if ask.kind == "re_review":  # after the session's commits, before the push
            seen.append((await world.run()).head_sha)
        return None

    world.engine.reviews[W1] = reviews
    after = await world.drive(run)
    assert seen == [run.head_sha]
    assert after.head_sha != run.head_sha  # pushed


async def test_a_head_the_owner_moved_before_the_round_ends_it_with_no_session(
    world: World,
) -> None:
    run = await world.due(RED)
    owner = world.push_outside(run.branch, "docs/owner.md", "the owner's change")
    n = len(world.engine.sessions)
    after = await world.drive(run)
    assert len(world.engine.sessions) == n
    assert (after.state, after.rounds_post, after.head_sha, after.verdict_sha) == (
        "pr_open", 0, run.head_sha, None,
    )  # fmt: skip
    assert after.asked is False  # under the cap: the finding alone gives the next round
    assert await world.events("failed") == [] and await world.events("push") == []
    assert world.remote_head(run.branch) == owner


async def test_a_head_the_owner_moved_asks_again(world: World) -> None:
    run = await world.run()
    assert await world.store.change_run(run.id, "pr_open", "pr_open", None, rounds_post=5)
    await world.store.ask_round(run.id, None)
    run = await world.due(RED)
    assert (run.rounds_post, run.asked) == (6, False)
    world.push_outside(run.branch, "docs/owner.md", "the owner's change")
    n = len(world.engine.sessions)
    after = await world.drive(run)
    assert len(world.engine.sessions) == n
    # no session went: the ask holds for the new head
    assert (after.state, after.rounds_post, after.asked) == ("pr_open", 5, True)


async def test_a_gate_only_pass_on_a_moved_head_asks_for_no_round(world: World) -> None:
    run = await world.run()
    sha = world.push_outside(run.branch, "docs/owner.md", "the owner's change")
    taken = await world.due(head_sha=sha, verdict_sha=sha)
    world.push_outside(run.branch, "docs/more.md", "one more change")
    after = await world.drive(taken, replace(world.repo, has_ci=False))
    assert (after.state, after.verdict_sha, after.asked) == ("pr_open", None, False)


NOTE = NewFinding("owner", "important", "Say basket in the text, not cart")


async def test_the_re_review_closes_an_owner_note(world: World) -> None:
    prompts: list[str] = []

    async def reviews(ask: Ask) -> dict[str, object] | None:
        if ask.kind != "re_review":
            return None
        prompts.append(ask.prompt)
        ids = IDS.findall(ask.prompt)
        return {
            "verdicts": [{"id": i, "verdict": "addressed", "note": "a.py:1"} for i in ids],
            "new": [],
        }

    world.engine.reviews[W1] = reviews
    run = await world.due(NOTE)
    after = await world.drive(run)
    [note] = await world.findings("owner")
    assert (note.state, note.closed_sha) == ("fixed", after.head_sha)
    assert NOTE.scenario in prompts[0]


def not_pushed(world: World, branch: str, ends: str) -> Script:
    """A fix whose push does not land: the owner pushed during the round, or the remote is gone
    (the test puts it back)."""

    async def script(t: Turn) -> EngineTurn:
        if ends == "rejected":
            world.push_outside(branch, "docs/owner.md", "the owner's change")
        else:
            world.remote.rename(world.remote.with_suffix(".gone"))
        return fix_answer(t)

    return script


GATE = NewFinding("gate:check", "important", "`make check` failed (exit 1):\n1 test failed")
SENT_BACK = NewFinding(
    "decision", "important", "no retry", path="a.py", line=1, quote="x",
    detail={"decision_id": str(uuid4()), "decision": "- x", "seen": [], "refused": True},
)  # fmt: skip
WEAK = NewFinding("weakened-check", "important", "a skip", path="tests/a.py", line=1, quote="skip")


async def test_a_green_gate_closes_its_disputed_finding(world: World) -> None:
    async def disputes(t: Turn) -> EngineTurn:
        return fix_answer(t, "disputed")

    world.engine.scripts[W1] = disputes
    run = await world.due(GATE)
    after = await world.drive(run, replace(world.repo, has_ci=False))  # the gate is green
    assert (after.state, after.head_sha) == ("pr_open", run.head_sha)  # nothing to push
    [f] = await world.findings("gate:check")
    assert (f.state, f.closed_sha, f.dispute) == ("fixed", run.head_sha, "src/a.py:1 holds it")


async def test_the_gate_of_a_round_has_docker_and_starts_with_nothing_of_the_session(
    world: World,
    docker: LocalDocker,  # noqa: F811
) -> None:
    run = await world.due(GATE)
    local = LocalServices(world.job.workspaces)
    local.on = True
    world.job = replace(world.job, services=local)
    await world.drive(run, replace(world.repo, has_ci=False))
    assert await world.events("gate")
    assert docker.order(run.id) == [
        "clean", "make check", "scripts/check.sh", "clean", PROVES, "clean", PROVES,
    ]  # fmt: skip
    commands = docker.commands(world.clone.parent)
    assert commands and all(
        network.get("allowUnixSockets") == [str(docker.socket)] for network, _ in commands
    )


@pytest.mark.parametrize("rounds", [0, 2])  # the round resumes the session, or it is a fresh one
async def test_a_round_of_an_old_pr_reads_if_it_has_docker_now(
    world: World,
    docker: LocalDocker,  # noqa: F811
    rounds: int,
) -> None:
    line = "Docker: no. Local services: no."
    brief = world.clone.parent / "brief.md"
    old = brief.read_text()
    assert line in old
    brief.write_text(old.replace(line, ""))  # an earlier release wrote no line
    local = LocalServices(world.job.workspaces)
    local.on = True
    world.job = replace(world.job, services=local)
    n = len(world.engine.sessions)
    after = await world.drive(await world.due(RED, rounds_post=rounds))
    assert after.state == "pr_open"
    prompt = " ".join(world.engine.sessions[n].prompts[0].split())
    assert "Docker: yes. Local services: yes. This replaces the line in the brief" in prompt


@pytest.mark.parametrize("ends", ["rejected", "failed"])
async def test_a_round_closes_its_findings_only_with_its_push(world: World, ends: str) -> None:
    no_ci = replace(world.repo, has_ci=False)  # the round runs the gate too: it is green
    run = await world.due(NOTE, GATE, WEAK)
    world.engine.scripts[W1] = not_pushed(world, run.branch, ends)
    after = await world.drive(run, no_ci)
    assert (after.state, after.head_sha) == ("pr_open", run.head_sha)
    rows = await world.store.findings(run.id)
    assert {f.source: (f.state, f.closed_sha) for f in rows} == {
        "owner": ("open", None), "gate:check": ("open", None), "weakened-check": ("open", None),
    }  # fmt: skip

    head = run.head_sha
    if ends == "failed":
        world.remote.with_suffix(".gone").rename(world.remote)
    else:  # the poll takes the owner's head
        head = world.remote_head(run.branch)
        assert await world.store.change_run(run.id, "pr_open", "pr_open", None, head_sha=head)
    world.engine.scripts[W1] = good
    after = await world.drive(await world.due(), no_ci)
    assert after.head_sha == world.remote_head(run.branch) != head
    rows = await world.store.findings(run.id)
    assert {(f.state, f.closed_sha) for f in rows} == {("fixed", after.head_sha)}


@pytest.mark.parametrize(
    ("ends", "finding", "rounds", "asked"),
    [
        ("rejected", NOTE, 5, True), ("rejected", NOTE, 4, True), ("rejected", NOTE, 3, False),
        ("rejected", RED, 5, True), ("rejected", RED, 4, False), ("failed", NOTE, 5, False),
        ("rejected", SENT_BACK, 4, True), ("rejected", SENT_BACK, 3, False),
    ],
)  # fmt: skip
async def test_only_a_rejected_push_at_the_cap_asks_again(
    world: World, ends: str, finding: NewFinding, rounds: int, asked: bool
) -> None:
    run = await world.run()
    assert await world.store.change_run(run.id, "pr_open", "pr_open", None, rounds_post=rounds)
    await world.store.ask_round(run.id, None)
    run = await world.due(finding)
    world.engine.scripts[W1] = not_pushed(world, run.branch, ends)
    after = await world.drive(run)
    # a lasting error must not ask without end
    assert (after.state, after.rounds_post, after.asked) == ("pr_open", rounds + 1, asked)
    # the poll judges the head again
    assert await world.store.change_run(
        run.id, "pr_open", "pr_open", None, verdict="has_issues", verdict_sha=run.head_sha
    )
    assert await world.store.fix_due(run.id) is (asked or rounds + 1 < CAP)


async def test_a_disputed_note_goes_to_the_owner(world: World) -> None:
    async def disputes(t: Turn) -> EngineTurn:
        return fix_answer(t, "disputed")

    world.engine.scripts[W1] = disputes
    await world.drive(await world.due(NOTE))
    [note] = await world.findings("owner")
    assert (note.state, note.dispute, note.answer) == ("disputed", "src/a.py:1 holds it", None)
    assert [a.kind for a in world.engine.asks if a.kind == "answer"] == []


async def test_a_round_past_the_cap_says_6_of_6(world: World) -> None:
    run = await world.run()
    assert await world.store.change_run(run.id, "pr_open", "pr_open", None, rounds_post=5)
    await world.store.ask_round(run.id, None)
    n = len(world.engine.opened)
    await world.drive(await world.due(RED))
    prompt = world.engine.sessions[n].prompts[0]
    assert "This is fix round 6 of 6. After round 6," in prompt


async def test_the_re_review_checks_the_open_lens_findings(world: World) -> None:
    seen: list[str] = []

    async def reviews(ask: Ask) -> dict[str, object] | None:
        if ask.kind != "re_review":
            return None
        seen.extend(IDS.findall(ask.prompt))
        return {
            "verdicts": [{"id": i, "verdict": "addressed", "note": "fixed"} for i in seen],
            "new": [],
        }

    world.engine.reviews[W1] = reviews
    lens = NewFinding("reviewer:security", "important", "SQL is built from input")
    old = NewFinding("reviewer:security", "pre_existing", "an old risk")
    run = await world.due(RED, lens, old)
    await world.drive(run)
    [sec, older] = sorted(await world.findings("reviewer:security"), key=lambda f: f.severity)
    assert (sec.severity, sec.state) == ("important", "fixed")
    assert (older.severity, older.state) == ("pre_existing", "open")
    assert str(sec.id) in seen and str(older.id) not in seen


NOTHING = "grep -q . tests/test_it.py"  # green on the old code too: the test files stay


async def with_list(world: World, *found: NewFinding, command: str) -> DevRunRow:
    """A due round; the run's report gives `command` for each test."""
    run = await world.run()
    assert isinstance(run.report, dict)
    tests = [{**t, "command": command} for t in run.report["tests"]]
    return await world.due(*found, report={**run.report, "tests": tests})


def proof_finding(run: DevRunRow, source: str) -> list[NewFinding]:
    assert isinstance(run.report, dict)
    return [
        NewFinding(
            source, "important", "the text of the last gate", path=t["path"],
            detail={"scenario": t["scenario"], "name": t["name"], "command": "x"},
        )
        for t in run.report["tests"]
    ]  # fmt: skip


async def renames(t: Turn) -> EngineTurn:
    git(t.cwd, "mv", "tests/test_it.py", "tests/test_renamed.py")
    git(t.cwd, "commit", "-q", "-m", "rename the test")
    proof = entries(t.proof, "tests/test_renamed.py")
    return all_fixed(t, git(t.cwd, "rev-parse", "HEAD"), proof)


def listed(run: DevRunRow) -> set[tuple[str, str]]:
    assert isinstance(run.report, dict)
    return {(t["path"], t["command"]) for t in run.report["tests"]}


@pytest.mark.parametrize("ends", ["pushed", "rejected"])
async def test_the_gate_of_a_round_uses_the_rounds_own_test_list(world: World, ends: str) -> None:
    found = proof_finding(await world.run(), "gate:red-proof")
    run = await with_list(world, *found, command=NOTHING)

    async def script(t: Turn) -> EngineTurn:
        if ends == "rejected":
            world.push_outside(run.branch, "docs/owner.md", "the owner's change")
        return await renames(t)

    world.engine.scripts[W1] = script
    after = await world.drive(run, replace(world.repo, has_ci=False))
    # the gate ran the new command: the old one fails at this head, its file is gone
    [gate] = await world.events("gate")
    assert gate["findings"] == 0
    assert "Red proof: 1 of 1 tests failed on the code before the change." in gate["notes"]  # type: ignore[operator]
    states = {(f.state, f.closed_sha) for f in await world.findings("gate:red-proof")}
    if ends == "pushed":
        assert after.head_sha == world.remote_head(run.branch) != run.head_sha
        assert listed(after) == {("tests/test_renamed.py", PROVES)}
        assert states == {("fixed", after.head_sha)}
    else:  # the PR has no renamed test
        assert after.head_sha == run.head_sha
        assert after.report == run.report
        assert states == {("open", None)}


async def test_a_rejected_dispute_after_the_pr_waits_for_the_owner(world: World) -> None:
    async def disputes(t: Turn) -> EngineTurn:
        return fix_answer(t, "disputed")

    world.engine.scripts[W1] = disputes
    found = proof_finding(await world.run(), "gate:red-proof")
    run = await with_list(world, *found, command=NOTHING)
    after = await world.drive(run, replace(world.repo, has_ci=False))
    assert (after.state, after.rounds_post, after.head_sha) == ("pr_open", 0, run.head_sha)
    [gate] = await world.events("gate")
    assert "Red proof: 0 of 1 tests failed on the code before the change." in gate["notes"]  # type: ignore[operator]
    [f] = await world.findings("gate:red-proof")  # no second one
    assert (f.state, f.answer, f.scenario) == (
        "dispute_rejected", "the defect stands", "the text of the last gate",
    )  # fmt: skip
    assert [a.kind for a in world.engine.asks].count("answer") == 1
    said = decide(
        ci=None, gate_passed=True, findings=[f], proof=[], tests=[], present=[], mergeable=True,
        mergeable_state="clean", reviewed=True, review_failed=None,
    )  # fmt: skip
    assert (said.value, [r["kind"] for r in said.reasons]) == ("has_issues", ["findings"])
    judged = {
        "verdict": said.value, "verdict_sha": after.head_sha, "verdict_reasons": said.reasons,
    }  # fmt: skip
    assert await world.store.change_run(run.id, "pr_open", "pr_open", None, **judged)
    assert not await world.store.fix_due(run.id)  # no round: the owner decides at the merge
    assert actions(await world.run(), fix_due=False, has_ci=False).merge == Button(True, None)


async def test_the_dispute_reviewer_gets_no_decisions_part(world: World) -> None:
    decided = _Decided([SimpleNamespace(decision_id="d1", outcome="Use X", scenario="s")])
    world.job = replace(world.job, **decided.parts)

    async def disputes(t: Turn) -> EngineTurn:
        return fix_answer(t, "disputed")

    world.engine.scripts[W1] = disputes
    found = proof_finding(await world.run(), "gate:red-proof")
    run = await with_list(world, *found, command=NOTHING)
    await world.drive(run, replace(world.repo, has_ci=False))
    [ask] = [a for a in world.engine.asks if a.kind == "answer"]
    assert "Decisions in force" not in ask.prompt


@pytest.mark.parametrize("source", [RED_PROOF, PLANTED_BUG])
async def test_the_dispute_after_a_base_merge_has_only_the_runs_own_change(
    world: World, source: str
) -> None:
    commit(world.remote, "docs/base_only.md", "the base moves")
    world.base_moves()

    async def resolves(t: Turn) -> EngineTurn:
        (t.cwd / "tests/test_it.py").write_text("# both\n")
        git(t.cwd, "add", "tests/test_it.py")
        git(t.cwd, "commit", "-q", "--no-edit")
        sha, [own] = git(t.cwd, "rev-parse", "HEAD"), await world.findings(source)
        return EngineTurn(True, {"tests": [], "proof": [], "changed_tests": [], "answers": [
            {"id": i, "action": "disputed", "commit": "", "evidence": "a refactor"}
            if i == str(own.id) else {"id": i, "action": "fixed", "commit": sha, "evidence": ""}
            for i in dict.fromkeys(IDS.findall(t.prompt))
        ]}, None, {"input_tokens": 10})  # fmt: skip

    world.engine.scripts[W1] = resolves
    conflict = NewFinding("conflict", "important", "It conflicts in: tests/test_it.py")
    await world.drive(await world.due(conflict, *proof_finding(await world.run(), source)))
    [ask] = [a for a in world.engine.asks if a.kind == "answer"]
    assert "+# both" in ask.prompt and "base_only.md" not in ask.prompt


async def test_a_dispute_answer_runs_at_the_head_during_a_merge(world: World) -> None:
    world.base_moves()
    merging: list[bool] = []
    seen: list[str] = []

    async def leaves(t: Turn) -> EngineTurn:
        # the branch's side kept and staged: a clean tree, the merge still in progress
        git(t.cwd, "checkout", "--ours", "tests/test_it.py")
        git(t.cwd, "add", "tests/test_it.py")
        return answer_all(t, "disputed")

    async def checks(ask: Ask) -> dict[str, object] | None:
        if ask.kind == "answer":
            assert ask.run is not None
            merging.append((ask.clone / ".git" / "MERGE_HEAD").exists())
            files = [{"path": "look.sh", "text": "cat tests/test_it.py; git status --short\n"}]
            seen.append(await ask.run(command="sh look.sh", files=files))
        return None

    world.engine.scripts[W1], world.engine.reviews[W1] = leaves, checks
    conflict = NewFinding("conflict", "important", "It conflicts in: tests/test_it.py")
    lens = NewFinding(
        "reviewer:correctness", "important", "S1 fails", path="tests/test_it.py", line=1
    )
    run = await world.due(conflict, lens)
    after = await world.drive(run)
    text = git(world.remote, "show", f"{run.head_sha}:tests/test_it.py")
    assert merging == [True]
    assert seen == [f"run 1: exit 0\n{text}\n?? look.sh"]  # the head, with no conflict marker
    assert (after.state, after.head_sha, after.rounds_post) == ("pr_open", run.head_sha, 0)
    assert not (world.clone / ".git" / "MERGE_HEAD").exists()
    assert git(world.clone, "rev-parse", "HEAD") == run.head_sha
    assert await world.events("push") == await world.events("failed") == []
    [c], [f] = await world.findings("conflict"), await world.findings("reviewer:correctness")
    assert (c.state, f.state, f.answer) == ("disputed", "dispute_rejected", "the defect stands")


async def test_a_command_corrected_after_the_pr_is_stored_with_no_push(world: World) -> None:
    found = proof_finding(await world.run(), "gate:proof-command")
    run = await with_list(world, *found, command="grep -q . tests/test_itt.py")

    async def corrects(t: Turn) -> EngineTurn:
        return all_fixed(t, proof=entries(t.proof))

    world.engine.scripts[W1] = corrects
    after = await world.drive(run, replace(world.repo, has_ci=False))
    assert (after.state, after.rounds_post, after.head_sha) == ("pr_open", 1, run.head_sha)
    assert await world.events("push") == []
    assert listed(after) == {("tests/test_it.py", PROVES)}
    states = {(f.state, f.closed_sha) for f in await world.findings("gate:proof-command")}
    assert states == {("fixed", run.head_sha)}


@pytest.mark.parametrize("decision", ["accept", "keep"])
async def test_a_dispute_of_a_planted_bug_after_the_pr_starts_no_round(
    world: World, decision: str, measured: MetricRecorder
) -> None:
    async def writes(t: Turn) -> EngineTurn:
        return all_fixed(t, commit(t.cwd, "src/it.py", "write the code"))

    async def answers(ask: Ask) -> dict[str, object] | None:
        return {"decision": decision, "reason": "R"} if ask.kind == "answer" else None

    async def disputes(t: Turn) -> EngineTurn:
        return fix_answer(t, "disputed")

    repo = replace(world.repo, has_ci=False)
    world.job = replace(world.job, adapters=(PlantedBugs("not_caught"),))
    world.engine.scripts[W1], world.engine.reviews[W1] = writes, answers
    await world.drive(await world.due(RED), repo)
    [ci] = await world.findings("ci")
    await world.store.set_finding(ci.id, "fixed")
    world.engine.scripts[W1] = disputes
    after = await world.drive(await world.due(), repo)

    [f] = await world.findings(PLANTED_BUG)  # the gate of the round has the same bug
    state = "dispute_accepted" if decision == "accept" else "dispute_rejected"
    assert (after.state, f.state, f.answer) == ("pr_open", state, "R")
    [gate] = await world.events("gate")
    assert gate["findings"] == 0
    [stats] = cast(list[dict[str, object]], gate["planted"])
    assert (stats["language"], stats["done"], stats["not_caught"]) == ("python", True, 1)
    # one gate for each of the two rounds
    assert planted_steps(measured) == {("python", "done"): 2}
    [ask] = [a for a in world.engine.asks if a.kind == "answer"]
    assert "+++ b/src/it.py" in ask.prompt
    said = decide(
        ci=None, gate_passed=True, findings=[f], proof=[], tests=[], present=[], mergeable=True,
        mergeable_state="clean", reviewed=True, review_failed=None,
    )  # fmt: skip
    assert said.value == ("passes" if decision == "accept" else "has_issues")
    judged = {"verdict": said.value, "verdict_sha": after.head_sha}
    assert await world.store.change_run(after.id, "pr_open", "pr_open", None, **judged)
    assert not await world.store.fix_due(after.id)


async def test_a_planted_bug_fixed_in_part_after_the_pr_is_due_again(world: World) -> None:
    async def writes(t: Turn) -> EngineTurn:
        return all_fixed(t, commit(t.cwd, "src/it.py", "write the code"))

    async def better_test(t: Turn) -> EngineTurn:
        assert "changed to `c`" in t.prompt
        return all_fixed(t, commit(t.cwd, message="a better test"))

    repo = replace(world.repo, has_ci=False)
    world.job = replace(world.job, adapters=(FewerBugs(),))
    world.engine.scripts[W1] = writes
    await world.drive(await world.due(RED), repo)
    [ci] = await world.findings("ci")
    await world.store.set_finding(ci.id, "fixed")
    world.engine.scripts[W1] = better_test
    await world.drive(await world.due(), repo)
    [f] = await world.findings(PLANTED_BUG)
    assert f.state == "open" and "to `b`" in f.scenario and "to `c`" not in f.scenario
    assert (await world.due()).state == "fixing"  # it gets a round


async def left_untried(world: World) -> DevRunRow:
    """The run at `pr_open`: its one open finding is a planted bug that a round answered `fixed`
    and that the gate of the round did not try again."""

    async def writes(t: Turn) -> EngineTurn:
        return all_fixed(t, commit(t.cwd, "src/it.py", "write the code"))

    world.engine.scripts[W1] = writes
    repo = replace(world.repo, has_ci=False)
    late = NotDone("time", "the time limit")
    world.job = replace(world.job, adapters=(PlantedBugs("not_caught", late),))
    await world.drive(await world.due(RED), repo)
    [f] = await world.findings(PLANTED_BUG)
    assert (f.state, f.stage, f.path) == ("open", "pr", "src/it.py")

    # the next round answers it, and its gate does not try the line
    async def better_test(t: Turn) -> EngineTurn:
        assert str(f.id) in t.prompt
        return all_fixed(t, commit(t.cwd, message="a better test"))

    world.engine.scripts[W1] = better_test
    after = await world.drive(await world.due(), repo)
    [kept] = await world.findings(PLANTED_BUG)
    assert (kept.id, kept.state, kept.closed_sha) == (f.id, "open", None)
    assert kept.scenario.endswith("\nNot tried again: the time limit")

    [ci] = await world.findings("ci")
    await world.store.set_finding(ci.id, "fixed")
    return after


async def test_a_planted_bug_after_the_pr_is_closed_only_when_it_was_tried(world: World) -> None:
    after = await left_untried(world)
    [f] = await world.findings(PLANTED_BUG)
    # it waits for the owner: the verdict counts it, and no round is due for it alone
    judged = {"verdict": "has_issues", "verdict_sha": after.head_sha}
    assert await world.store.change_run(after.id, "pr_open", "pr_open", None, **judged)
    assert not await world.store.fix_due(after.id)
    assert await world.store.take_waiting(5) is None

    # a round for another finding does not give it to the agent; its gate tries the line
    async def other(t: Turn) -> EngineTurn:
        assert str(f.id) not in t.prompt
        return all_fixed(t, commit(t.cwd, message="another test"))

    world.engine.scripts[W1] = other
    world.job = replace(world.job, adapters=(PlantedBugs("caught"),))
    due = await world.due(replace(RED, scenario="The CI job b failed"))
    after = await world.drive(due, replace(world.repo, has_ci=False))
    [closed] = await world.findings(PLANTED_BUG)
    assert (closed.state, closed.closed_sha) == ("fixed", after.head_sha)
    assert "Not tried again" not in closed.scenario


async def test_a_retry_of_the_owner_tries_a_planted_bug_that_was_left(
    world: World, make: Make,  # noqa: F811
) -> None:  # fmt: skip
    run = await left_untried(world)
    # a pass of the gate on this head failed, so the page offers the retry
    judged = {
        "verdict": "has_issues", "verdict_sha": run.head_sha,
        "verdict_reasons": [{"kind": "ci", "text": "The gate has not passed on the head"}],
    }  # fmt: skip
    assert await world.store.change_run(run.id, "pr_open", "pr_open", None, **judged)
    sessions, tool = len(world.engine.sessions), PlantedBugs("caught")
    dev = make(adapters=(tool,))
    await dev.retry(run.tdd_id, W1, operator())
    await dev.wait_idle()
    after = await world.run()
    assert (after.state, after.asked, after.rounds_post) == ("pr_open", False, run.rounds_post)
    assert (tool.gates, len(world.engine.sessions)) == (1, sessions)  # the gate only
    [f] = await world.findings(PLANTED_BUG)
    assert (f.state, f.closed_sha, f.detail) == ("fixed", run.head_sha, {})
    assert "Not tried again" not in f.scenario


async def test_a_round_of_a_repo_with_ci_stores_the_list_and_runs_no_red_proof(
    world: World,
) -> None:
    run = await with_list(world, RED, command=NOTHING)
    world.engine.scripts[W1] = renames
    after = await world.drive(run)
    assert after.head_sha == world.remote_head(run.branch) != run.head_sha
    assert listed(after) == {("tests/test_renamed.py", PROVES)}
    assert await world.events("gate") == []
    assert await world.findings("gate:red-proof") == []


async def test_the_gate_after_the_pull_request_counts_no_problem_outside_the_task(
    world: World, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    bin_dir = tmp_path / "semgrep-bin"
    bin_dir.mkdir()
    (bin_dir / "semgrep").write_text(
        """#!/bin/sh
printf '{"results": [{"check_id": "r", "path": "README.md", "start": {"line": 1}, "extra": {}}]}'
"""
    )
    (bin_dir / "semgrep").chmod(0o755)
    monkeypatch.setenv("PATH", f"{bin_dir}{os.pathsep}{os.environ['PATH']}")
    run = await world.run()
    other = world.tmp / "owner"
    git(world.tmp, "clone", "-q", "-b", run.branch, str(world.remote), str(other))
    with (other / "README.md").open("a") as readme:  # line 1 stays: the base has the result
        readme.write("more\n")
    git(other, "commit", "-q", "-am", "readme")
    git(other, "push", "-q", "origin", run.branch)
    sha = git(other, "rev-parse", "HEAD")
    taken = await world.due(head_sha=sha, verdict_sha=sha)
    await world.drive(taken, replace(world.repo, has_ci=False))
    [f] = await world.findings("gate:semgrep")
    assert f.severity == "pre_existing"
    assert (await world.events("gate"))[-1]["findings"] == 0
