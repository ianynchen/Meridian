"""The PR verdict against the real GitHub API (MERIDIAN-155).

The owner runs it (docs/RUNBOOK.md, "The live test of the verdict"). It proves the GitHub side
for real: `GitHubPulls` (the PR, the Actions runs, the failed jobs, the job log through its 302
redirect, the commit statuses, the PR comment) and `PrWatch`'s verdict on top of it. The git side
of `PrWatch` (follow, merge the base, push) is proven with real git in the integration tests, so
this test uses no git and no SSH: it writes the branch through the REST API.

The test repo has one workflow on `pull_request` that fails when a file `FAIL` is at the repo
root and passes otherwise. Step 1 commits a harmless file and waits for `passes`; step 2 commits
`FAIL` and waits for `has_issues`. At the end the PR is closed and the branch deleted.

The environment (it needs no `MERIDIAN_RUN_AGENT_LIVE`; it calls no model):
  MERIDIAN_LIVE_GITHUB_REPO   `owner/name` of the private test repo
  MERIDIAN_LIVE_GITHUB_TOKEN  a fine-grained token on that repo (the RUNBOOK's permissions)
  MERIDIAN_TEST_DSN           the throwaway test database
"""

import asyncio
import base64
import logging
import os
import sys
from collections.abc import AsyncIterator
from dataclasses import dataclass, replace
from datetime import UTC, datetime
from pathlib import Path
from typing import Any
from uuid import UUID, uuid4

import httpx
import pytest

# shortcut: borrows the fixtures of the integration tests by path, as test_tickets_live.py does.
sys.path.insert(0, str(Path(__file__).parent.parent / "integration"))

from test_development_store import make_tdd, new_run

from meridian.adapters.integrations.github import API_VERSION
from meridian.adapters.integrations.github_pulls import GitHubPulls
from meridian.adapters.store import MeridianStore
from meridian.application.development.ports import DevRunRow, NewEvent
from meridian.application.development.verdict import MARK, OWN_STATUS
from meridian.application.development.watch import NO_LOG, PrWatch
from meridian.application.development.workspace import RunFolder, Workspaces
from meridian.application.ports import RepoRow
from meridian.application.tickets.model import TrackerSettings

#: This test has its own gate: the live conftest does not skip it on `MERIDIAN_RUN_AGENT_LIVE`.
OWN_GATE = True
REPO = os.environ.get("MERIDIAN_LIVE_GITHUB_REPO", "")
TOKEN = os.environ.get("MERIDIAN_LIVE_GITHUB_TOKEN", "")
API = "https://api.github.com"
LINK = "https://meridian.test/projects/live/plans"
STEP_SECONDS = 600
POLL_SECONDS = 10

pytestmark = [
    pytest.mark.skipif(
        not REPO and not TOKEN,
        reason="the live verdict test: set MERIDIAN_LIVE_GITHUB_REPO and MERIDIAN_LIVE_GITHUB_TOKEN",
    ),
    pytest.mark.skipif(
        not os.environ.get("MERIDIAN_TEST_DSN"),
        reason="the live verdict test needs MERIDIAN_TEST_DSN (the throwaway test database)",
    ),
]


@dataclass
class NoGit:
    """The workspaces of the run with only what `PrWatch` calls here: a fresh PR (not behind)
    and no proof. Any other call fails loudly."""

    work: Path

    def folder(self, run_id: UUID) -> RunFolder:
        return Workspaces(self.work).folder(run_id)


class Repo:
    """The REST calls that write the test branch. The token is only in the headers."""

    def __init__(self, client: httpx.AsyncClient, path: str) -> None:
        self._client = client
        self.path = path
        self._headers = {
            "Authorization": f"Bearer {TOKEN}",
            "Accept": "application/vnd.github+json",
            "X-GitHub-Api-Version": API_VERSION,
        }

    async def call(self, method: str, path: str, **kwargs: Any) -> Any:
        reply = await self._client.request(
            method, f"{API}/repos/{self.path}{path}", headers=self._headers, **kwargs
        )
        if reply.is_error:  # the status and the path only: no header, no body
            pytest.fail(f"GitHub answered {reply.status_code} to {method} {path}")
        return reply.json() if reply.content else None

    async def put_file(self, branch: str, name: str, text: str) -> str:
        """One commit on the branch; returns its sha."""
        reply = await self.call(
            "PUT",
            f"/contents/{name}",
            json={
                "message": f"live test: {name}",
                "content": base64.b64encode(text.encode()).decode(),
                "branch": branch,
            },
        )
        return str(reply["commit"]["sha"])


@pytest.fixture
async def client() -> AsyncIterator[httpx.AsyncClient]:
    async with httpx.AsyncClient(timeout=30) as made:
        yield made


async def test_the_verdict_on_a_real_pr(
    live_store: MeridianStore, client: httpx.AsyncClient, tmp_path: Path
) -> None:
    if not REPO or not TOKEN:  # one of the two is set: a skip would look like a pass
        pytest.fail("set both MERIDIAN_LIVE_GITHUB_REPO and MERIDIAN_LIVE_GITHUB_TOKEN")
    owner, name = REPO.split("/")
    store = live_store
    gh = Repo(client, REPO)
    pulls = GitHubPulls(TrackerSettings("github.com", "github", API, TOKEN), client)
    default = str((await gh.call("GET", ""))["default_branch"])
    base = str((await gh.call("GET", f"/git/ref/heads/{default}"))["object"]["sha"])
    branch = f"meridian-live-{datetime.now(UTC):%Y%m%d%H%M%S}"
    number: int | None = None
    try:
        await gh.call("POST", "/git/refs", json={"ref": f"refs/heads/{branch}", "sha": base})
        first = await gh.put_file(branch, f"live/{branch}.txt", "a harmless change\n")
        pr = await pulls.open_pull(
            owner, name, head=branch, base=default, title=f"Meridian live test {branch}",
            body="The live test of the PR verdict. It closes this PR at its end.",
        )  # fmt: skip
        number = pr.number

        repo = RepoRow(
            id=uuid4(), system_id=uuid4(), name=name, url=f"git@github.com:{REPO}.git",
            branch=default, issues_url=None, position=0, has_ci=True,
        )  # fmt: skip
        tdd = await make_tdd(store)
        [made] = await store.start_development(
            tdd, 1, [replace(new_run("WO-1"), repo_id=repo.id, branch=branch, base_ref=default)]
        )
        opened = NewEvent("meridian", "pr_opened", first, {"number": number})
        assert await store.change_run(
            made.id, "waiting", "pr_open", opened, base_sha=base, head_sha=first,
            pr_number=number, pr_url=pr.url, report={"tests": []},
        )  # fmt: skip

        async def settle(sha: str) -> DevRunRow:
            """Poll as the service does until the verdict on `sha` is not `checking`."""
            deadline = asyncio.get_running_loop().time() + STEP_SECONDS
            while True:
                pull = await pulls.pull(owner, name, pr.number)
                if pull.mergeable_state in ("dirty", "behind"):
                    pytest.fail(f"the fresh PR is {pull.mergeable_state}: this test does no merge")
                run = await store.dev_run(made.id)
                assert run is not None
                if pull.head_sha == sha:
                    if run.head_sha != sha:  # as Meridian's own push records it: no follow
                        push = NewEvent("meridian", "push", sha, {"branch": branch})
                        await store.change_run(run.id, "pr_open", "pr_open", push, head_sha=sha)
                        run = await store.dev_run(made.id)
                        assert run is not None
                    watch = PrWatch(
                        store, pulls, NoGit(tmp_path / "work"), run, repo,  # type: ignore[arg-type]
                        proof=[], link=LINK,
                    )  # fmt: skip
                    await watch.poll()
                    run = await store.dev_run(made.id)
                    assert run is not None
                    if run.verdict_sha == sha and run.verdict != "checking":
                        return run
                if asyncio.get_running_loop().time() > deadline:
                    pytest.fail(
                        f"no verdict on {sha[:7]} in {STEP_SECONDS} s: the last is "
                        f"{run.verdict} on {(run.verdict_sha or '')[:7]}, {run.verdict_reasons}"
                    )
                await asyncio.sleep(POLL_SECONDS)

        async def verdict_comments() -> list[dict[str, Any]]:
            got = await gh.call("GET", f"/issues/{pr.number}/comments", params={"per_page": "100"})
            return [c for c in got if str(c["body"]).startswith(MARK)]

        # 1. a passing commit: passes, the status `meridian/review` is success, one comment
        run = await settle(first)
        assert (run.verdict, run.verdict_reasons) == ("passes", [])
        assert (await pulls.statuses(owner, name, first)).get(OWN_STATUS) == "success"
        comment_id = run.verdict_comment_id
        assert comment_id is not None
        assert [c["id"] for c in await verdict_comments()] == [comment_id]

        # 2. a commit that fails CI: has_issues with the CI reason, a CI finding with its log
        # tail, and the same comment, edited
        second = await gh.put_file(branch, "FAIL", "the CI of the test repo fails on this file\n")
        run = await settle(second)
        assert run.verdict == "has_issues"
        assert run.verdict_reasons[0]["kind"] == "ci"
        ci = [f for f in await store.findings(made.id) if f.source == "ci" and f.stage == "pr"]
        assert ci, "no CI finding of stage pr"
        logs = [f.detail.get("log") for f in ci]
        assert any(isinstance(x, str) and x.strip() and x != NO_LOG for x in logs), (
            "no CI finding has a log tail"
        )
        assert run.verdict_comment_id == comment_id
        [comment] = await verdict_comments()
        assert comment["id"] == comment_id and "has issues" in str(comment["body"])
        assert (await pulls.statuses(owner, name, second)).get(OWN_STATUS) == "failure"
    finally:
        # 3. close the PR and delete the branch; one error must not stop the other
        if number is not None:
            try:
                await gh.call("PATCH", f"/pulls/{number}", json={"state": "closed"})
            except (Exception, pytest.fail.Exception):
                logging.getLogger(__name__).exception("could not close the test PR %s", number)
        try:
            await gh.call("DELETE", f"/git/refs/heads/{branch}")
        except (Exception, pytest.fail.Exception):
            logging.getLogger(__name__).exception("could not delete the branch %s", branch)
