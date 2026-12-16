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
import contextlib
import logging
from collections.abc import AsyncIterator
from datetime import UTC, datetime
from pathlib import Path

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
from meridian.adapters.store import MeridianStore
from meridian.application.assistants.tradewind_engine import TradewindEngine
from meridian.application.development.ports import ACTIVE
from meridian.application.development.verdict import MARK, OWN_STATUS
from meridian.application.development.workspace import Workspaces
from meridian.application.identity import operator
from meridian.application.systems.service import SystemsService
from meridian.application.tickets.model import TrackerSettings

# ruff: noqa: F811 (a fixture as a parameter)

TIME_CAP_SECONDS = 2 * 3600
POLL_SECONDS = 15
#: The states in which Meridian still works on the run, or waits for GitHub.
GOING = ACTIVE | {"waiting", "coded", "pr_open"}

pytestmark = pytest.mark.skipif(
    not REPO or not TOKEN,
    reason="the whole flow: set MERIDIAN_LIVE_GITHUB_REPO and MERIDIAN_LIVE_GITHUB_TOKEN",
)


@pytest.fixture
async def gh(monkeypatch: pytest.MonkeyPatch) -> AsyncIterator[Repo]:
    # no agent session of this test has the owner's token in its environment
    monkeypatch.delenv("MERIDIAN_LIVE_GITHUB_TOKEN")
    async with httpx.AsyncClient(timeout=30) as client:
        yield Repo(client, REPO)


@pytest.fixture
def host(gh: Repo) -> GitHubPulls:
    return GitHubPulls(TrackerSettings("github.com", "github", API, TOKEN), gh._client)


@pytest.fixture
async def base(gh: Repo) -> AsyncIterator[str]:
    """The base branch of this run."""
    default = str((await gh.call("GET", ""))["default_branch"])
    sha = str((await gh.call("GET", f"/git/ref/heads/{default}"))["object"]["sha"])
    name = f"meridian-flow-{datetime.now(UTC):%Y%m%d%H%M%S}"
    await gh.call("POST", "/git/refs", json={"ref": f"refs/heads/{name}", "sha": sha})
    try:
        yield name
    finally:
        await gh.call("DELETE", f"/git/refs/heads/{name}")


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
    try:
        async with asyncio.timeout(TIME_CAP_SECONDS):
            await dev.start()
            await dev.start_wave(ready.tdd, 1, operator())
            while True:
                await asyncio.sleep(POLL_SECONDS)
                run = await run_of(meridian_store, ready.tdd, W1)
                done = run.state == "pr_open" and run.verdict in ("passes", "has_issues")
                fresh = run.head_sha == run.verdict_sha == run.pr_review_sha == run.brief_sha
                if run.state not in GOING or (
                    done and fresh and not await meridian_store.fix_due(run.id)
                ):
                    break
        shown = await evidence(meridian_store, run, await meridian_store.findings(run.id), tmp_path)
        assert (run.state, run.verdict) == ("pr_open", "passes"), shown
        assert run.pr_number is not None and run.head_sha is not None, shown
        assert await uses(Workspaces(tmp_path / "work"), run, tmp_path) == (0, RIGHT), shown

        # GitHub shows what Meridian says: the status, one comment, and the brief in the text
        assert (await host.statuses(owner, name, run.head_sha)).get(OWN_STATUS) == "success", shown
        text = await host.pull_text(owner, name, run.pr_number)
        assert len([c for c in text.comments if c.startswith(MARK)]) == 1, shown

        await dev.merge(ready.tdd, W1, sha=run.head_sha, overrule=False, actor=operator())
        for _ in range(12):  # GitHub can report the merged PR open for a moment
            run = await run_of(meridian_store, ready.tdd, W1)
            if run.state == "merged":
                break
            await asyncio.sleep(POLL_SECONDS)
        assert run.state == "merged" and run.merged_at is not None, shown
        assert (await host.pull(owner, name, run.pr_number or 0)).merged, shown
        await gh.call("GET", f"/contents/{MODULE}", params={"ref": base})
    finally:
        await dev.aclose()
        run = await run_of(meridian_store, ready.tdd, W1) if run is not None else None
        log = logging.getLogger(__name__)
        if run is not None and run.state != "merged" and run.pr_number is not None:
            await host.close_pull(owner, name, run.pr_number)
        if run is not None:  # after a merge, Meridian or GitHub can have deleted it
            with contextlib.suppress(pytest.fail.Exception):
                await gh.call("DELETE", f"/git/refs/heads/{run.branch}")
                log.info("deleted the branch %s", run.branch)
