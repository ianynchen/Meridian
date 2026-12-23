"""The PR verdict against the real GitHub API (MERIDIAN-155).

The owner runs it (docs/RUNBOOK.md, "The live test of the verdict"). It proves the GitHub side
for real: `GitHubPulls` (the PR, the Actions runs, the failed jobs, the job log through its 302
redirect, the commit statuses, the PR comment, the merge and the close) and `PrWatch`'s verdict on
top of it, and the end of a run whose PR is merged or closed. The git side of `PrWatch` (follow,
merge the base, push) is proven with real git in the integration tests, so this test uses no git and
no SSH: it writes the branch through the REST API.

The test repo has one workflow on `pull_request` that fails when a file `FAIL` is at the repo
root and passes otherwise; it allows squash merges. PR A gets two harmless commits: it waits for
`passes`, sees a merge at the first commit refused, merges at the head with `merge_pull` and expects
the run to end `merged`. PR B (from the head of the default branch after that merge) gets a harmless
file, then `FAIL`: it waits for `has_issues`. PR B is closed with `close_pull`, never merged (`FAIL`
must never reach the default branch), and its run ends `closed`. Both branches are deleted.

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
from meridian.adapters.integrations.ticket_systems import TICKET_SYSTEMS
from meridian.adapters.store import MeridianStore
from meridian.application.development.coding import Job
from meridian.application.development.decisionchanges import DecisionChanges
from meridian.application.development.ports import DevRunRow, MergeRefused, NewEvent, RunState
from meridian.application.development.prend import PrEnd
from meridian.application.development.verdict import MARK, OWN_STATUS
from meridian.application.development.watch import NO_LOG, PrWatch
from meridian.application.development.workspace import RunFolder, Workspaces
from meridian.application.ports import RepoRow
from meridian.application.trackers import TrackerSettings

#: This test has its own gate: the live conftest does not skip it on `MERIDIAN_RUN_AGENT_LIVE`.
OWN_GATE = True
REPO = os.environ.get("MERIDIAN_LIVE_GITHUB_REPO", "")
TOKEN = os.environ.get("MERIDIAN_LIVE_GITHUB_TOKEN", "")
API = "https://api.github.com"
LINK = "https://meridian.test/projects/live/plans"
STEP_SECONDS = 600
POLL_SECONDS = 10
END_TRIES = 12  # x 5 s: up to 60 s for GitHub to report the merge, the close or a new status
END_WAIT_SECONDS = 5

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
    """The workspaces of the run with only what `PrWatch` and `PrEnd` call here: a fresh PR (not
    behind) and no proof. Any other call fails loudly."""

    work: Path

    def folder(self, run_id: UUID) -> RunFolder:
        return Workspaces(self.work).folder(run_id)

    async def remove(self, run_id: UUID) -> None:
        await Workspaces(self.work).remove(run_id)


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


class Case:
    """One PR with its run row: a branch, a PR, and the polls of `PrWatch` on it."""

    def __init__(
        self, store: MeridianStore, gh: Repo, pulls: GitHubPulls, work: Path, default: str
    ) -> None:
        self.store, self.gh, self.pulls, self.work, self.default = store, gh, pulls, work, default
        self.owner, self.name = REPO.split("/")
        self.branch = ""
        self.number: int | None = None

    async def open(self, suffix: str, stamp: str) -> str:
        """Branch from the head of the default branch, one harmless commit, a PR, a run row.
        Returns the sha of the commit."""
        gh = self.gh
        base = str((await gh.call("GET", f"/git/ref/heads/{self.default}"))["object"]["sha"])
        self.branch = f"meridian-live-{stamp}-{suffix}"
        await gh.call("POST", "/git/refs", json={"ref": f"refs/heads/{self.branch}", "sha": base})
        first = await gh.put_file(self.branch, f"live/{self.branch}.txt", "a harmless change\n")
        self.pr = await self.pulls.open_pull(
            self.owner, self.name, head=self.branch, base=self.default,
            title=f"Meridian live test {self.branch}",
            body="The live test of the PR verdict. It never merges this PR to the default branch"
            " unless it is PR A.",
        )  # fmt: skip
        self.number = self.pr.number
        self.repo = RepoRow(
            id=uuid4(), name=self.name, url=f"git@github.com:{REPO}.git",
            branch=self.default, issues_url=None, has_ci=True,
        )  # fmt: skip
        tdd = await make_tdd(self.store)
        [made] = await self.store.start_development(
            tdd, 1,
            [replace(new_run("WO-1"), repo_id=self.repo.id, branch=self.branch,
                     base_ref=self.default)],
        )  # fmt: skip
        self.run_id = made.id
        opened = NewEvent("meridian", "pr_opened", first, {"number": self.number})
        assert await self.store.change_run(
            made.id, "waiting", "pr_open", opened, base_sha=base, head_sha=first,
            pr_number=self.number, pr_url=self.pr.url, report={"tests": []},
            pr_review_sha=first,  # reviewed: without it the verdict waits for the PR review
        )  # fmt: skip
        return first

    async def poll(self) -> DevRunRow:
        run = await self.store.dev_run(self.run_id)
        assert run is not None
        ws = NoGit(self.work)
        end = PrEnd(self.store, ws, None, run, None)  # type: ignore[arg-type]  # no ticket
        watch = PrWatch(
            self.store, self.pulls, ws, run, self.repo,  # type: ignore[arg-type]
            proof=[], link=LINK, end=end,
            changes=DecisionChanges(Job(None, None, ws, {})),  # type: ignore[arg-type]
        )  # fmt: skip
        await watch.poll()
        run = await self.store.dev_run(self.run_id)
        assert run is not None
        return run

    async def settle(self, sha: str) -> DevRunRow:
        """Poll as the service does until the verdict on `sha` is not `checking`."""
        deadline = asyncio.get_running_loop().time() + STEP_SECONDS
        while True:
            pull = await self.pulls.pull(self.owner, self.name, self.number or 0)
            if pull.mergeable_state in ("dirty", "behind"):
                pytest.fail(f"the fresh PR is {pull.mergeable_state}: this test does no merge")
            run = await self.store.dev_run(self.run_id)
            assert run is not None
            if pull.head_sha == sha:
                if run.head_sha != sha:  # as Meridian's own push records it: no follow
                    push = NewEvent("meridian", "push", sha, {"branch": self.branch})
                    await self.store.change_run(run.id, "pr_open", "pr_open", push, head_sha=sha)
                run = await self.poll()
                if run.verdict_sha == sha and run.verdict != "checking":
                    return run
            if asyncio.get_running_loop().time() > deadline:
                pytest.fail(
                    f"no verdict on {sha[:7]} in {STEP_SECONDS} s: the last is "
                    f"{run.verdict} on {(run.verdict_sha or '')[:7]}, {run.verdict_reasons}"
                )
            await asyncio.sleep(POLL_SECONDS)

    async def end(self, state: RunState) -> DevRunRow:
        """Poll until the run has the end `state`: GitHub may report the PR open for a moment."""
        for _ in range(END_TRIES):
            run = await self.poll()
            if run.state != "pr_open":
                break
            await asyncio.sleep(END_WAIT_SECONDS)
        assert run.state == state and run.ended_at is not None
        assert state in [e.kind for e in await self.store.dev_events(self.run_id)]
        return run

    async def own_status(self, sha: str, state: str) -> None:
        """Wait until GitHub reports Meridian's status on `sha` as `state`: a read right after the
        write can still give the older one."""
        for _ in range(END_TRIES):
            got = (await self.pulls.statuses(self.owner, self.name, sha)).get(OWN_STATUS)
            if got == state:
                return
            await asyncio.sleep(END_WAIT_SECONDS)
        pytest.fail(f"the status {OWN_STATUS} on {sha[:7]} is {got}, not {state}")

    async def comments(self) -> list[dict[str, Any]]:
        got = await self.gh.call(
            "GET", f"/issues/{self.number}/comments", params={"per_page": "100"}
        )
        return [c for c in got if str(c["body"]).startswith(MARK)]

    async def clean_up(self, close: bool) -> None:
        """Close the PR (PR B, when the test stopped before its own close) and delete the branch;
        one error must not stop the other."""
        log = logging.getLogger(__name__)
        if close and self.number is not None:
            try:
                await self.gh.call("PATCH", f"/pulls/{self.number}", json={"state": "closed"})
            except (Exception, pytest.fail.Exception):
                log.exception("could not close the test PR %s", self.number)
        if self.branch:  # PR A: the branch may be gone already, so a 404 is only logged
            try:
                await self.gh.call("DELETE", f"/git/refs/heads/{self.branch}")
            except (Exception, pytest.fail.Exception):
                log.exception("could not delete the branch %s", self.branch)


async def test_the_verdict_on_a_real_pr(
    live_store: MeridianStore, client: httpx.AsyncClient, tmp_path: Path
) -> None:
    if not REPO or not TOKEN:  # one of the two is set: a skip would look like a pass
        pytest.fail("set both MERIDIAN_LIVE_GITHUB_REPO and MERIDIAN_LIVE_GITHUB_TOKEN")
    gh = Repo(client, REPO)
    pulls = GitHubPulls(TrackerSettings("github.com", TICKET_SYSTEMS["github"], API, TOKEN), client)
    default = str((await gh.call("GET", ""))["default_branch"])
    stamp = f"{datetime.now(UTC):%Y%m%d%H%M%S}"
    a = Case(live_store, gh, pulls, tmp_path / "work-a", default)
    b = Case(live_store, gh, pulls, tmp_path / "work-b", default)
    try:
        # PR A, 1. two passing commits: passes, the status `meridian/review` is success, one comment
        first = await a.open("a", stamp)
        head = await gh.put_file(a.branch, f"live/{a.branch}-2.txt", "a second harmless change\n")
        run = await a.settle(head)
        assert (run.verdict, run.verdict_reasons) == ("passes", [])
        await a.own_status(head, "success")
        assert run.verdict_comment_id is not None
        assert [c["id"] for c in await a.comments()] == [run.verdict_comment_id]

        # PR A, 2. a merge at its first commit, which is not the head, is refused and merges nothing
        assert a.number is not None
        with pytest.raises(MergeRefused) as refused:
            await pulls.merge_pull(a.owner, a.name, a.number, sha=first)
        assert refused.value.moved
        assert not (await pulls.pull(a.owner, a.name, a.number)).merged

        # PR A, 3. merge it at its head: the next polls end the run as `merged`
        await pulls.merge_pull(a.owner, a.name, a.number, sha=head)
        run = await a.end("merged")
        assert run.merged_by is not None and run.merged_by.startswith("github:")
        assert run.merged_at is not None

        # PR B, from the default branch after the merge: a harmless commit passes; then a commit
        # that fails CI: has_issues with the CI reason, a CI finding with its log tail, and the
        # same comment, edited
        first = await b.open("b", stamp)
        run = await b.settle(first)
        assert run.verdict == "passes"
        comment_id = run.verdict_comment_id
        assert comment_id is not None
        second = await gh.put_file(b.branch, "FAIL", "the CI of the test repo fails on this file\n")
        run = await b.settle(second)
        assert run.verdict == "has_issues"
        assert run.verdict_reasons[0]["kind"] == "ci"
        ci = [
            f for f in await live_store.findings(b.run_id) if f.source == "ci" and f.stage == "pr"
        ]
        assert ci, "no CI finding of stage pr"
        logs = [f.detail.get("log") for f in ci]
        assert any(isinstance(x, str) and x.strip() and x != NO_LOG for x in logs), (
            "no CI finding has a log tail"
        )
        assert run.verdict_comment_id == comment_id
        [comment] = await b.comments()
        assert comment["id"] == comment_id and "has issues" in str(comment["body"])
        await b.own_status(second, "failure")

        # PR B is closed, not merged: the next polls end the run as `closed`
        assert b.number is not None
        await pulls.close_pull(b.owner, b.name, b.number)
        run = await b.end("closed")
        assert run.merged_at is None and run.merged_by is None
    finally:
        await b.clean_up(close=True)  # PR B is closed, never merged
        await a.clean_up(close=False)  # PR A is merged; its branch is deleted if it still exists
