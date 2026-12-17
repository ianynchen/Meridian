"""One work order from the start of its wave to the merge, on real GitHub (MERIDIAN-203).

The real path: `DevelopmentService` with its poll, the real `TradewindEngine` (Sonnet coder, Opus
reviewer), real clones and pushes over SSH, the real `srt`, `gitleaks` and `semgrep`, the real
GitHub API with the CI of the test repo, and the owner's "Merge" press. Only the tickets are fake.
The work order is the small `read_orders` of test_proven_findings_live.py, with no planted bug.
No assertion reads the words of a model.

The PR goes to a base branch of this test, made from the default branch and deleted at the end, so
the default branch does not change and each run starts from the same code.

It needs `MERIDIAN_RUN_AGENT_LIVE=1`, `MERIDIAN_TEST_DSN`, and the repo and the token of
test_pr_verdict_live.py. The SSH key of the machine must be able to push to the repo.
"""

import asyncio
import logging
from collections.abc import AsyncIterator
from datetime import UTC, datetime
from pathlib import Path
from uuid import UUID

import httpx
import pytest
from test_pr_verdict_live import API, REPO, TOKEN, Repo
from test_proven_findings_live import (  # noqa: F401
    CHECK,
    MODULE,
    RIGHT,
    W1,
    Integration,
    Make,
    OnlyW1,
    base_design,
    design,
    embedder,
    engine,
    evidence,
    hub,
    make,
    meridian_store,
    migrated_schema,
    queued,
    ready,
    real,
    remotes,
    reviewed_prs,
    run_of,
    service,
    shop,
    systems,
    tickets,
    uses,
)

from meridian.adapters.integrations.github_pulls import GitHubPulls
from meridian.adapters.integrations.ticket_systems import TICKET_SYSTEMS
from meridian.adapters.store import MeridianStore
from meridian.application.assistants.tradewind_engine import TradewindEngine
from meridian.application.development.ports import ACTIVE
from meridian.application.development.verdict import MARK, OWN_STATUS
from meridian.application.development.workspace import Workspaces
from meridian.application.identity import operator
from meridian.application.systems.service import SystemsService
from meridian.application.trackers import TrackerSettings

# ruff: noqa: F811 (a fixture as a parameter)

TIME_CAP_SECONDS = 2 * 3600
POLL_SECONDS = 15
#: The states in which Meridian still works on the run, or waits for GitHub.
GOING = ACTIVE | {"waiting", "coded", "pr_open"}

pytestmark = pytest.mark.skipif(
    not REPO and not TOKEN,
    reason="the whole flow: set MERIDIAN_LIVE_GITHUB_REPO and MERIDIAN_LIVE_GITHUB_TOKEN",
)


async def drop_branch(gh: Repo, name: str) -> None:
    """Delete a branch that can be gone already; an error is logged and stops nothing."""
    try:
        await gh.call("DELETE", f"/git/refs/heads/{name}")
    except (Exception, pytest.fail.Exception):
        logging.getLogger(__name__).info("did not delete the branch %s", name, exc_info=True)


async def settled(store: MeridianStore, tdd: UUID) -> None:
    """Returns when the PR of W1 has its review, its brief and its verdict at the head and no fix is
    due, or when a step stopped for good."""
    while True:
        await asyncio.sleep(POLL_SECONDS)
        run = await run_of(store, tdd, W1)
        if run.state not in GOING:
            return
        if run.state != "pr_open":
            continue
        events = await store.dev_events(run.id)
        if any(e.kind == "failed" and e.sha == run.head_sha for e in events):
            return
        # the PR review is done one time for each PR: after a fix round its sha is an older head
        done = run.pr_review_sha is not None and run.head_sha == run.verdict_sha == run.brief_sha
        if done and run.verdict != "checking" and not await store.fix_due(run.id):
            return


@pytest.fixture
async def gh(monkeypatch: pytest.MonkeyPatch) -> AsyncIterator[Repo]:
    if not REPO or not TOKEN:  # one of the two is set: a skip would look like a pass
        pytest.fail("set both MERIDIAN_LIVE_GITHUB_REPO and MERIDIAN_LIVE_GITHUB_TOKEN")
    # no agent session of this test has the owner's token in its environment
    monkeypatch.delenv("MERIDIAN_LIVE_GITHUB_TOKEN")
    async with httpx.AsyncClient(timeout=30) as client:
        yield Repo(client, REPO)


@pytest.fixture
def host(gh: Repo) -> GitHubPulls:
    return GitHubPulls(
        TrackerSettings("github.com", TICKET_SYSTEMS["github"], API, TOKEN), gh._client
    )


@pytest.fixture
async def base(gh: Repo) -> AsyncIterator[str]:
    """The base branch of this run."""
    default = str((await gh.call("GET", ""))["default_branch"])
    sha = str((await gh.call("GET", f"/git/ref/heads/{default}"))["object"]["sha"])
    name = f"meridian-flow-{datetime.now(UTC):%Y%m%d%H%M%S}"
    await gh.call("POST", "/git/refs", json={"ref": f"refs/heads/{name}", "sha": sha})
    yield name
    await drop_branch(gh, name)


@pytest.mark.unreviewed
@pytest.mark.unbriefed
async def test_a_work_order_goes_from_the_wave_to_the_merge(
    make: Make,
    ready: Integration,
    real: TradewindEngine,
    meridian_store: MeridianStore,
    host: GitHubPulls,
    gh: Repo,
    base: str,
    systems: SystemsService,
    tmp_path: Path,
) -> None:
    owner, name = REPO.split("/")
    found = await systems.system_named("Shop")
    assert found is not None
    for repo in found[1]:
        if repo.name == "api":
            await systems.update_repo(
                found[0].id, repo.id, f"git@github.com:{REPO}.git", base, repo.issues_url
            )
        # no check on the base, which has no test; the gate runs CHECK as the check of the plan
        await meridian_store.confirm_check(repo.id, " ", True)

    dev = make(engine=OnlyW1(real), limits={}, poll=POLL_SECONDS)
    run = None

    async def shown() -> str:
        now = await run_of(meridian_store, ready.tdd, W1)
        return await evidence(meridian_store, now, await meridian_store.findings(now.id), tmp_path)

    try:
        await dev.start()
        await dev.start_wave(ready.tdd, 1, operator())
        run = await run_of(meridian_store, ready.tdd, W1)
        await drop_branch(gh, run.branch)  # of a run whose clean-up failed: the name is the same
        try:
            async with asyncio.timeout(TIME_CAP_SECONDS):
                await settled(meridian_store, ready.tdd)
        except TimeoutError:
            pytest.fail(f"no end after {TIME_CAP_SECONDS} s: {await shown()}")
        run = await run_of(meridian_store, ready.tdd, W1)
        before = await shown()
        assert (run.state, run.verdict) == ("pr_open", "passes"), before
        assert run.pr_number is not None and run.head_sha is not None, before
        assert await uses(Workspaces(tmp_path / "work"), run, tmp_path) == (0, RIGHT), before

        # each step was done: the review and the gate before the PR, the CI of the head, the brief
        events = await meridian_store.dev_events(run.id)
        opened = next(i for i, e in enumerate(events) if e.kind == "pr_opened")
        assert {"review", "gate", "push"} <= {e.kind for e in events[:opened]}, before
        ci = [e.detail["result"] for e in events if e.kind == "ci" and e.sha == run.head_sha]
        assert ci and ci[-1] == "green", before
        assert run.brief and run.brief_sha == run.head_sha, before

        # GitHub shows what Meridian says: the status, one comment, and the base branch
        assert (await host.statuses(owner, name, run.head_sha)).get(OWN_STATUS) == "success", before
        text = await host.pull_text(owner, name, run.pr_number)
        assert len([c for c in text.comments if c.startswith(MARK)]) == 1, before
        pull = await gh.call("GET", f"/pulls/{run.pr_number}")
        assert pull["base"]["ref"] == base, before

        await dev.merge(ready.tdd, W1, sha=run.head_sha, overrule=False, actor=operator())
        for _ in range(12):  # GitHub can report the merged PR open for a moment
            run = await run_of(meridian_store, ready.tdd, W1)
            if run.state == "merged":
                break
            await asyncio.sleep(POLL_SECONDS)
        assert run.state == "merged" and run.merged_at is not None, await shown()
        assert (await host.pull(owner, name, run.pr_number or 0)).merged, await shown()
        await gh.call("GET", f"/contents/{MODULE}", params={"ref": base})
    finally:
        await dev.aclose()
        if run is not None:  # GitHub closes the PR of a deleted branch
            await drop_branch(gh, run.branch)
