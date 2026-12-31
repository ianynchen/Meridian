"""The owner's presses on an open PR (merge, note, retry, close) through the real store, the real
services and real git; GitHub, the tracker and the engine are the fakes of the service's tests."""

import asyncio
import re
from collections.abc import Awaitable, Callable
from dataclasses import replace
from pathlib import Path

import pytest
from test_development_service import (  # noqa: F401
    FIX_SCHEMA,
    RUN_URL,
    RUNS_PROOF,
    FakeEngine,
    Host,
    Make,
    Turn,
    ci_at,
    commit,
    engine,
    fix_answer,
    gate_tools,
    git,
    good,
    green,
    host,
    kinds,
    make,
    make_due,
    merge_all,
    ready,
    remotes,
    reviewed_prs,
    run_of,
    run_wave,
    ticket_of,
    tickets_done,
    tool,
    tools,
    with_ci,
)
from test_integration_plan_checks import W1B, Integration, design  # noqa: F401
from test_low_level_state import edit, service  # noqa: F401
from test_tdd_ratify import ratify
from test_ticket_service import Hub, drop, hub, queued, shop, systems, tickets  # noqa: F401
from test_work_queue_service import W1, W2, W3

from meridian.adapters.store import MeridianStore
from meridian.application.assistants.engine import EngineTurn
from meridian.application.authoring import AuthoringService
from meridian.application.development.actions import Actions, Button
from meridian.application.development.ports import (
    CiRun,
    DevEventRow,
    DevRunRow,
    FindingRow,
    MergeRefused,
    NewFinding,
)
from meridian.application.development.readiness import NOT_SET_UP
from meridian.application.development.service import DevelopmentRefused, DevelopmentService
from meridian.application.identity import operator
from meridian.application.systems.service import SystemsService
from meridian.application.tickets.ports import TrackerError
from meridian.application.tickets.service import TicketService

ME = operator().as_str()
ON = Button(True, None)
MOVED = "The PR changed after you opened this page. Read it again."
IMPORTANT = NewFinding("reviewer", "important", "S1 fails")


@pytest.fixture(autouse=True)
def no_wait(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("meridian.application.development.watch.SETTLE_SECONDS", 0)


async def opened(
    make: Make, ready: Integration, store: MeridianStore, host: Host,  # noqa: F811
    wo: str = W1,
) -> tuple[DevelopmentService, DevRunRow]:  # fmt: skip
    """Wave 1 with each PR open; the PR of `wo` can merge (its repo has no CI, its gate passed)."""
    dev = await run_wave(make, ready)
    run = await run_of(store, ready.tdd, wo)
    assert run.state == "pr_open" and run.pr_number is not None and run.head_sha is not None
    host.states[run.pr_number] = green(run)
    return dev, run


async def raised(store: MeridianStore, run: DevRunRow, *found: NewFinding) -> list[FindingRow]:
    return await store.add_findings(
        run.id, found, round=0, sha=run.head_sha, actor="agent:opus", stage="pr"
    )


async def of_kind(store: MeridianStore, run: DevRunRow, kind: str) -> list[DevEventRow]:
    return [e for e in await store.dev_events(run.id) if e.kind == kind]


async def found_states(store: MeridianStore, run: DevRunRow) -> dict[str, str]:
    return {f.source: f.state for f in await store.findings(run.id)}


async def judged(store: MeridianStore, run: DevRunRow, *kinds: str) -> None:
    """The verdict of the head: `has_issues` for a reason of each kind."""
    reasons = [{"kind": k, "text": f"a {k} reason"} for k in kinds]
    assert await store.change_run(
        run.id, "pr_open", "pr_open", None, verdict="has_issues", verdict_sha=run.head_sha,
        verdict_reasons=reasons,
    )  # fmt: skip


async def nothing_merged(store: MeridianStore, hub: Hub, run: DevRunRow) -> None:  # noqa: F811
    """A refusal changes nothing in Meridian and nothing on the ticket."""
    now = await store.dev_run(run.id)
    assert now is not None and now.state == "pr_open"
    assert await of_kind(store, run, "merge") == [] and hub.of("complete") == []
    assert "overruled" not in (await found_states(store, run)).values()


# -- merge


async def test_a_passing_pr_merges(
    make: Make, ready: Integration, meridian_store: MeridianStore, host: Host,  # noqa: F811
    tickets: TicketService, hub: Hub,  # noqa: F811
) -> None:  # fmt: skip
    dev, run = await opened(make, ready, meridian_store, host)
    await tickets_done(tickets, hub, ready.tdd, W1B, W3)
    assert run.head_sha is not None
    host.unsettled = 2  # another PR of the repo merged just now
    await dev.merge(ready.tdd, W1, sha=run.head_sha, overrule=False, actor=operator())
    assert host.named("merge_pull") == [("merge_pull", run.pr_number, run.head_sha)]
    now = await run_of(meridian_store, ready.tdd, W1)
    assert (now.state, now.merged_by) == ("merged", "github:me")
    url = await ticket_of(tickets, ready.tdd, W1)
    assert hub.of("complete") == [("complete", url, f"Merged in {run.pr_url}")]
    [event] = await of_kind(meridian_store, run, "merge")
    assert (event.actor, event.sha, event.detail) == (
        ME, run.head_sha, {"overruled": [], "reasons": []},
    )  # fmt: skip
    await dev.wait_idle()  # the merge completed wave 1
    assert (await run_of(meridian_store, ready.tdd, W2)).state == "pr_open"


async def test_a_moved_head_is_refused(
    make: Make, ready: Integration, meridian_store: MeridianStore, host: Host,  # noqa: F811
    hub: Hub, remotes: Path, tmp_path: Path,  # noqa: F811
) -> None:  # fmt: skip
    dev, run = await opened(make, ready, meridian_store, host)
    await raised(meridian_store, run, IMPORTANT)
    other = tmp_path / "other"  # the owner pushes from another clone
    git(tmp_path, "clone", "-q", "-b", run.branch, str(remotes / "api.git"), str(other))
    new = commit(other, "by_hand.py", "by hand")
    git(other, "push", "-q", "origin", run.branch)
    assert run.pr_number is not None and run.head_sha is not None
    host.states[run.pr_number] = replace(green(run), head_sha=new)
    with pytest.raises(DevelopmentRefused) as refused:
        await dev.merge(ready.tdd, W1, sha=run.head_sha, overrule=True, actor=operator())
    assert str(refused.value) == MOVED and host.named("merge_pull") == []
    await nothing_merged(meridian_store, hub, run)


async def test_githubs_moved_head_has_the_same_text(
    make: Make, ready: Integration, meridian_store: MeridianStore, host: Host,  # noqa: F811
    hub: Hub,  # noqa: F811
) -> None:  # fmt: skip
    dev, run = await opened(make, ready, meridian_store, host)
    await raised(meridian_store, run, IMPORTANT)
    host.refusal = MergeRefused("Head branch was modified. Review and try again.", moved=True)
    assert run.head_sha is not None
    with pytest.raises(DevelopmentRefused) as refused:
        await dev.merge(ready.tdd, W1, sha=run.head_sha, overrule=True, actor=operator())
    assert str(refused.value) == MOVED and len(host.named("merge_pull")) == 1
    await nothing_merged(meridian_store, hub, run)


async def test_ci_red_since_the_page_was_read_is_refused(
    make: Make, ready: Integration, meridian_store: MeridianStore, host: Host,  # noqa: F811
    hub: Hub, systems: SystemsService,  # noqa: F811
) -> None:  # fmt: skip
    dev, run = await opened(make, ready, meridian_store, host)
    await with_ci(systems)
    ci_at(host, run, "success")
    await dev.poll_once()
    assert (await run_of(meridian_store, ready.tdd, W1)).verdict == "passes"  # as on the page
    assert run.head_sha is not None
    host.ci[run.head_sha].append(CiRun(2, "nightly", "completed", "failure", RUN_URL))
    with pytest.raises(DevelopmentRefused, match=r"^The agent fixes the CI first\.$"):
        await dev.merge(ready.tdd, W1, sha=run.head_sha, overrule=True, actor=operator())
    assert host.named("merge_pull") == []
    await nothing_merged(meridian_store, hub, run)


async def test_issues_without_overrule_are_refused(
    make: Make, ready: Integration, meridian_store: MeridianStore, host: Host,  # noqa: F811
    hub: Hub,  # noqa: F811
) -> None:  # fmt: skip
    dev, run = await opened(make, ready, meridian_store, host)
    await raised(meridian_store, run, IMPORTANT)
    assert run.head_sha is not None
    with pytest.raises(DevelopmentRefused) as refused:
        await dev.merge(ready.tdd, W1, sha=run.head_sha, overrule=False, actor=operator())
    assert str(refused.value) == "The PR has issues now. Read the page again."
    assert host.named("merge_pull") == []
    await nothing_merged(meridian_store, hub, run)


async def test_an_overruled_merge_records_the_findings(
    make: Make, ready: Integration, meridian_store: MeridianStore, host: Host,  # noqa: F811
) -> None:  # fmt: skip
    dev, run = await opened(make, ready, meridian_store, host)
    first, second, nit, fixed = await raised(
        meridian_store, run, IMPORTANT, replace(IMPORTANT, scenario="S2 fails"),
        NewFinding("reviewer", "nit", "a name"), replace(IMPORTANT, scenario="S3 fails"),
    )  # fmt: skip
    await meridian_store.set_finding(second.id, "dispute_rejected")
    await meridian_store.set_finding(fixed.id, "fixed")
    assert run.head_sha is not None
    await dev.merge(ready.tdd, W1, sha=run.head_sha, overrule=True, actor=operator())
    assert (await run_of(meridian_store, ready.tdd, W1)).state == "merged"
    [event] = await of_kind(meridian_store, run, "merge")
    assert (event.actor, event.detail) == (ME, {
        "overruled": [str(first.id), str(second.id)],
        "reasons": ["2 Important findings are not closed"],
    })  # fmt: skip
    after = {f.id: f.state for f in await meridian_store.findings(run.id)}
    assert after == {
        first.id: "overruled", second.id: "overruled", nit.id: "open", fixed.id: "fixed",
    }  # fmt: skip
    view = await dev.work_order(ready.tdd, W1)
    assert view is not None
    history = {f.id: [(h.kind, h.actor, h.text) for h in f.history] for f in view.findings}
    assert history[first.id][-1] == ("merge", ME, "overruled at the merge")
    assert [k for k, _, _ in history[nit.id]] == ["finding"]


async def test_githubs_refusal_is_shown_and_changes_nothing(
    make: Make, ready: Integration, meridian_store: MeridianStore, host: Host,  # noqa: F811
    hub: Hub,  # noqa: F811
) -> None:  # fmt: skip
    dev, run = await opened(make, ready, meridian_store, host)
    await raised(meridian_store, run, IMPORTANT)
    host.refusal = MergeRefused(
        'Repository rule violations found\n\nRequired status check "ci" is expected.', moved=False
    )
    assert run.head_sha is not None
    with pytest.raises(DevelopmentRefused) as refused:
        await dev.merge(ready.tdd, W1, sha=run.head_sha, overrule=True, actor=operator())
    assert str(refused.value) == (
        'Repository rule violations found Required status check "ci" is expected.'
    )
    await nothing_merged(meridian_store, hub, run)


LOST = TrackerError("GitHub could not be reached (ReadTimeout)")


async def test_a_lost_merge_answer_is_a_merge(
    make: Make, ready: Integration, meridian_store: MeridianStore, host: Host,  # noqa: F811
) -> None:  # fmt: skip
    dev, run = await opened(make, ready, meridian_store, host)
    host.lost = LOST
    assert run.head_sha is not None
    await dev.merge(ready.tdd, W1, sha=run.head_sha, overrule=False, actor=operator())
    assert (await run_of(meridian_store, ready.tdd, W1)).state == "merged"
    assert len(await of_kind(meridian_store, run, "merge")) == 1


async def test_a_lost_answer_with_the_pr_open_is_refused(
    make: Make, ready: Integration, meridian_store: MeridianStore, host: Host,  # noqa: F811
    hub: Hub,  # noqa: F811
) -> None:  # fmt: skip
    dev, run = await opened(make, ready, meridian_store, host)
    host.refusal = LOST
    assert run.head_sha is not None
    with pytest.raises(DevelopmentRefused) as refused:
        await dev.merge(ready.tdd, W1, sha=run.head_sha, overrule=False, actor=operator())
    assert str(refused.value) == str(LOST)
    await nothing_merged(meridian_store, hub, run)


async def test_a_poll_error_of_a_merge_is_a_refusal(
    make: Make, ready: Integration, meridian_store: MeridianStore, host: Host,  # noqa: F811
    hub: Hub, monkeypatch: pytest.MonkeyPatch,  # noqa: F811
) -> None:  # fmt: skip
    dev, run = await opened(make, ready, meridian_store, host)

    async def down(*args: object) -> None:
        raise LOST

    monkeypatch.setattr(host, "pull", down)
    assert run.head_sha is not None
    with pytest.raises(DevelopmentRefused) as refused:
        await dev.merge(ready.tdd, W1, sha=run.head_sha, overrule=False, actor=operator())
    assert str(refused.value) == str(LOST) and host.named("merge_pull") == []
    await nothing_merged(meridian_store, hub, run)


@pytest.mark.parametrize("state", ["merged", "closed"])
async def test_a_pr_ended_on_github_before_the_press_ends_so(
    make: Make, ready: Integration, meridian_store: MeridianStore, host: Host,  # noqa: F811
    tickets: TicketService, hub: Hub, state: str,  # noqa: F811
) -> None:  # fmt: skip
    dev, run = await opened(make, ready, meridian_store, host)
    await tickets_done(tickets, hub, ready.tdd, W1B, W3)
    assert run.pr_number is not None and run.head_sha is not None
    host.states[run.pr_number] = replace(green(run), state="closed", merged=state == "merged")
    await dev.merge(ready.tdd, W1, sha=run.head_sha, overrule=False, actor=operator())
    assert (await run_of(meridian_store, ready.tdd, W1)).state == state
    assert host.named("merge_pull") == [] and await of_kind(meridian_store, run, "merge") == []
    await dev.wait_idle()
    started = W2 in [r.work_order for r in await meridian_store.dev_runs(ready.tdd)]
    assert started == (state == "merged")
    with pytest.raises(DevelopmentRefused, match=f"^The run is {state}$"):  # a second press
        await dev.merge(ready.tdd, W1, sha=run.head_sha, overrule=False, actor=operator())


async def test_a_pr_merged_by_another_during_the_press_has_no_merge_event(
    make: Make, ready: Integration, meridian_store: MeridianStore, host: Host,  # noqa: F811
) -> None:  # fmt: skip
    dev, run = await opened(make, ready, meridian_store, host)
    await raised(meridian_store, run, IMPORTANT)
    host.lost = MergeRefused("Pull Request is not mergeable", moved=False)
    assert run.head_sha is not None
    await dev.merge(ready.tdd, W1, sha=run.head_sha, overrule=True, actor=operator())
    assert (await run_of(meridian_store, ready.tdd, W1)).state == "merged"
    assert await of_kind(meridian_store, run, "merge") == []
    assert await found_states(meridian_store, run) == {"reviewer": "open"}


@pytest.mark.parametrize("after", ["the read fails", "the read is late"])
async def test_an_error_after_githubs_merge_is_healed_by_the_next_poll(
    make: Make, ready: Integration, meridian_store: MeridianStore, host: Host,  # noqa: F811
    monkeypatch: pytest.MonkeyPatch, after: str,
) -> None:  # fmt: skip
    dev, run = await opened(make, ready, meridian_store, host)
    await raised(meridian_store, run, IMPORTANT)
    assert run.pr_number is not None and run.head_sha is not None
    number, merge = run.pr_number, host.merge_pull

    async def then(*args: str, sha: str) -> None:
        await merge(*args, sha=sha)  # type: ignore[arg-type]
        if after == "the read fails":
            host.broken.add(number)
        else:
            host.states[number] = green(run)

    monkeypatch.setattr(host, "merge_pull", then)
    await dev.merge(ready.tdd, W1, sha=run.head_sha, overrule=True, actor=operator())
    assert (await run_of(meridian_store, ready.tdd, W1)).state == "pr_open"
    assert await found_states(meridian_store, run) == {"reviewer": "overruled"}
    host.broken.clear()
    host.states[number] = replace(green(run), state="closed", merged=True)
    await dev.wait_idle()
    await dev.poll_once()
    assert (await run_of(meridian_store, ready.tdd, W1)).state == "merged"
    assert len(await of_kind(meridian_store, run, "merge")) == 1


async def test_the_taker_cannot_take_the_run_during_a_merge(
    make: Make, ready: Integration, meridian_store: MeridianStore, host: Host,  # noqa: F811
) -> None:  # fmt: skip
    dev, run = await opened(make, ready, meridian_store, host)
    await raised(meridian_store, run, IMPORTANT)
    host.gate = asyncio.Event()
    assert run.head_sha is not None
    press = asyncio.create_task(
        dev.merge(ready.tdd, W1, sha=run.head_sha, overrule=True, actor=operator())
    )
    await asyncio.wait_for(host.merging.wait(), 30)
    assert await meridian_store.fix_due(run.id)  # the taker would take it now
    fill = asyncio.create_task(dev._fill())
    done, _ = await asyncio.wait({fill}, timeout=0.5)
    assert not done
    assert (await run_of(meridian_store, ready.tdd, W1)).state == "pr_open"
    host.gate.set()
    await press
    await fill
    await dev.wait_idle()
    after = await run_of(meridian_store, ready.tdd, W1)
    assert (after.state, after.rounds_post) == ("merged", 0)


async def test_a_merge_waits_for_the_agent(
    make: Make, ready: Integration, meridian_store: MeridianStore, host: Host,  # noqa: F811
) -> None:  # fmt: skip
    dev, run = await opened(make, ready, meridian_store, host)
    assert await meridian_store.change_run(run.id, "pr_open", "fixing", None)
    host.calls.clear()
    assert run.head_sha is not None
    with pytest.raises(DevelopmentRefused, match=r"^The agent works on this PR now\.$"):
        await dev.merge(ready.tdd, W1, sha=run.head_sha, overrule=True, actor=operator())
    with pytest.raises(DevelopmentRefused, match=r"^The agent works on this PR now\.$"):
        await dev.close_pr(ready.tdd, W1, "No.", operator())
    assert host.calls == []


type Press = Callable[[DevelopmentService, Integration, str], Awaitable[None]]


@pytest.mark.parametrize(
    "press",
    [
        lambda d, r, wo: d.merge(r.tdd, wo, sha="x", overrule=False, actor=operator()),
        lambda d, r, wo: d.add_note(r.tdd, wo, "Use a set.", operator()),
        lambda d, r, wo: d.retry(r.tdd, wo, operator()),
        lambda d, r, wo: d.close_pr(r.tdd, wo, "Not now.", operator()),
    ],
    ids=["merge", "note", "retry", "close"],
)
async def test_a_press_needs_a_run_and_a_set_up_development(
    make: Make, ready: Integration, press: Press  # noqa: F811
) -> None:  # fmt: skip
    with pytest.raises(LookupError, match="^no run of WO-NONE$"):
        await press(make(), ready, "WO-NONE")
    await run_wave(make, ready)
    with pytest.raises(DevelopmentRefused, match=f"^{NOT_SET_UP}$"):
        await press(make(set_up=False), ready, W1)


# -- a note


async def test_a_note_on_a_passing_pr_starts_a_round(
    make: Make, ready: Integration, meridian_store: MeridianStore, host: Host,  # noqa: F811
    engine: FakeEngine,  # noqa: F811
) -> None:  # fmt: skip
    dev, run = await opened(make, ready, meridian_store, host)
    await dev.poll_once()
    assert (await run_of(meridian_store, ready.tdd, W1)).verdict == "passes"
    engine.entered.pop(W1)  # the coding session entered: wait for the round's
    gate = engine.hold(W1)
    await dev.add_note(ready.tdd, W1, "  Use a set,\nnot a list. ", operator())
    await engine.started(W1)
    now = await run_of(meridian_store, ready.tdd, W1)
    assert (now.state, now.verdict, now.rounds_post) == ("fixing", "has_issues", 1)
    assert now.verdict_reasons == [
        {"kind": "findings", "text": "1 Important finding is not closed"}
    ]
    [note] = await meridian_store.findings(run.id)
    assert (note.source, note.severity, note.stage, note.scenario, note.path, note.state) == (
        "owner", "important", "pr", "Use a set,\nnot a list.", None, "open",
    )  # fmt: skip
    assert (note.round, note.raised_sha) == (0, run.head_sha)
    [event] = await of_kind(meridian_store, run, "finding")
    assert (event.actor, event.detail["finding"]) == (ME, str(note.id))
    [session] = [s for s in engine.of(W1) if s.schema is FIX_SCHEMA]
    assert "Use a set,\\nnot a list." in session.prompts[0]
    gate.set()
    await dev.wait_idle()
    assert await found_states(meridian_store, run) == {"owner": "fixed"}  # by the re-review


@pytest.mark.parametrize("ends", ["rejected", "failed"])
async def test_a_note_whose_fix_is_not_in_the_pr_keeps_it_from_passes(
    make: Make, ready: Integration, meridian_store: MeridianStore, host: Host,  # noqa: F811
    engine: FakeEngine, systems: SystemsService, remotes: Path, tmp_path: Path,  # noqa: F811
    ends: str,
) -> None:  # fmt: skip
    dev, run = await opened(make, ready, meridian_store, host)
    await with_ci(systems)
    ci_at(host, run, "success")
    api = remotes / "api.git"

    async def races(t: Turn) -> EngineTurn:
        if ends == "rejected":  # the owner pushes during the round
            other = tmp_path / "other"
            git(tmp_path, "clone", "-q", "-b", run.branch, str(api), str(other))
            commit(other, "by_hand.py", "by hand")
            git(other, "push", "-q", "origin", run.branch)
        else:  # GitHub cannot be reached at the push
            api.rename(remotes / "gone")
        return fix_answer(t)

    engine.scripts[W1] = races
    await dev.add_note(ready.tdd, W1, "Use a set.", operator())
    await dev.wait_idle()
    if ends == "failed":
        (remotes / "gone").rename(api)
    now = await run_of(meridian_store, ready.tdd, W1)
    assert (now.state, now.rounds_post, now.verdict_sha) == ("pr_open", 1, None)
    assert await found_states(meridian_store, run) == {"owner": "open"}
    await dev.pause(ready.tdd, operator())  # the next round waits: look at the verdict
    ci_at(host, replace(now, head_sha=git(api, "rev-parse", run.branch)), "success")
    await dev.poll_once()
    now = await run_of(meridian_store, ready.tdd, W1)
    assert (now.verdict, now.verdict_sha) == ("has_issues", now.head_sha)
    assert now.verdict_reasons == [
        {"kind": "findings", "text": "1 Important finding is not closed"}
    ]


async def test_a_note_while_the_agent_works_waits_for_the_next_round(
    make: Make, ready: Integration, meridian_store: MeridianStore, host: Host,  # noqa: F811
) -> None:  # fmt: skip
    dev, run = await opened(make, ready, meridian_store, host)
    assert await meridian_store.change_run(run.id, "pr_open", "fixing", None, rounds_post=5)
    host.calls.clear()
    await dev.add_note(ready.tdd, W1, "Use a set.", operator())
    await dev.wait_idle()
    now = await run_of(meridian_store, ready.tdd, W1)
    assert (now.state, now.asked) == ("fixing", True) and host.calls == []
    [note] = await meridian_store.findings(run.id)
    assert (note.state, note.round) == ("open", 5)
    # the round ends: the next poll judges the head, and the note gets its round past the cap
    assert await meridian_store.change_run(run.id, "fixing", "pr_open", None)
    await dev.poll_once()
    await dev.wait_idle()
    now = await run_of(meridian_store, ready.tdd, W1)
    assert (now.rounds_post, now.asked) == (6, False)


async def test_a_blank_or_too_long_text_is_refused(
    make: Make, ready: Integration, meridian_store: MeridianStore, host: Host,  # noqa: F811
) -> None:  # fmt: skip
    dev, run = await opened(make, ready, meridian_store, host)
    for text in (" \n ", "x" * 4001):
        with pytest.raises(ValueError):
            await dev.add_note(ready.tdd, W1, text, operator())
    for text in ("", "x" * 1001):
        with pytest.raises(ValueError):
            await dev.close_pr(ready.tdd, W1, text, operator())
    assert await meridian_store.findings(run.id) == [] and host.named("close_pull") == []


# -- a retry


@pytest.mark.parametrize("has_ci", [False, True])
async def test_retry_opens_the_disputed_findings_and_asks(
    make: Make, ready: Integration, meridian_store: MeridianStore, host: Host,  # noqa: F811
    systems: SystemsService, has_ci: bool,  # noqa: F811
) -> None:  # fmt: skip
    dev, run = await opened(make, ready, meridian_store, host)
    if has_ci:
        await with_ci(systems)
    sources = ("conflict", "ci", "gate:check", "owner", "reviewer")
    for row in await raised(
        meridian_store, run, *(NewFinding(s, "important", f"{s} says no") for s in sources)
    ):
        await meridian_store.set_finding(row.id, "disputed", dispute="it fails on main too")
    await judged(meridian_store, run, "ci")
    await dev.pause(ready.tdd, operator())  # no slot takes it: the rows stay as the press made them
    await dev.retry(ready.tdd, W1, operator())
    await dev.wait_idle()
    assert await found_states(meridian_store, run) == {
        "conflict": "open", "ci": "open", "gate:check": "disputed" if has_ci else "open",
        "owner": "disputed", "reviewer": "disputed",
    }  # fmt: skip
    [event] = await of_kind(meridian_store, run, "again")
    assert (event.actor, event.sha) == (ME, run.head_sha)
    assert (await run_of(meridian_store, ready.tdd, W1)).asked
    due = "The agent fixes the CI first." if has_ci else "The agent fixes the checks first."
    with pytest.raises(DevelopmentRefused, match=f"^{re.escape(due)}$"):
        await dev.retry(ready.tdd, W1, operator())  # the round is due: one ask


async def test_a_red_check_of_a_repo_with_no_ci_has_a_way_out(
    make: Make, ready: Integration, meridian_store: MeridianStore, host: Host,  # noqa: F811
    engine: FakeEngine, tmp_path: Path, remotes: Path,  # noqa: F811
) -> None:  # fmt: skip
    # `make check` is red until the agent's fix is there; before the PR the agent disputes it
    # (no `brief.md` yet: the check of the base before the coding, which is green)
    red = '[ ! -f ../brief.md ] || [ -f src/fix.py ] || { echo "1 test failed"; exit 1; }\n'
    tool(tmp_path / "bin", "srt", RUNS_PROOF + red)

    async def disputes(t: Turn) -> EngineTurn:
        return fix_answer(t, "disputed") if t.session.schema is FIX_SCHEMA else await good(t)

    engine.scripts[W1] = disputes
    dev, run = await opened(make, ready, meridian_store, host)
    rows = await meridian_store.findings(run.id)
    assert {(f.source, f.stage, f.state) for f in rows} == {("gate:check", "pre_pr", "disputed")}
    await dev.poll_once()
    now = await run_of(meridian_store, ready.tdd, W1)
    assert now.verdict == "has_issues" and {r["kind"] for r in now.verdict_reasons} == {"ci"}
    left = "The agent did not fix the checks. Fix them first."
    assert run.head_sha is not None
    with pytest.raises(DevelopmentRefused, match=f"^{re.escape(left)}$"):
        await dev.merge(ready.tdd, W1, sha=run.head_sha, overrule=True, actor=operator())
    view = await dev.work_order(ready.tdd, W1)
    assert view is not None
    assert view.actions == Actions(Button(False, left), ON, ON, "Fix the checks")

    engine.scripts[W1] = good
    before = len(engine.of(W1))
    await dev.retry(ready.tdd, W1, operator())
    await dev.wait_idle()
    [session] = engine.of(W1)[before:]
    assert all(str(f.id) in session.prompts[0] for f in rows)
    now = await run_of(meridian_store, ready.tdd, W1)
    assert (now.state, now.rounds_post, now.asked) == ("pr_open", 1, False)
    assert now.head_sha == git(remotes / "api.git", "rev-parse", run.branch) != run.head_sha
    assert await found_states(meridian_store, run) == {"gate:check": "fixed"}
    assert now.pr_number is not None
    host.states[now.pr_number] = green(now)
    await dev.poll_once()
    assert (await run_of(meridian_store, ready.tdd, W1)).verdict == "passes"


async def test_a_retry_after_a_dispute_gives_the_log_of_the_head(
    make: Make, ready: Integration, meridian_store: MeridianStore, host: Host,  # noqa: F811
    engine: FakeEngine, systems: SystemsService, remotes: Path, tmp_path: Path,  # noqa: F811
) -> None:  # fmt: skip
    dev, run = await opened(make, ready, meridian_store, host)
    await with_ci(systems)

    async def disputes(t: Turn) -> EngineTurn:
        return fix_answer(t, "disputed")

    engine.scripts[W1] = disputes
    ci_at(host, run, "failure")
    host.logs[11] = "the log of H1"
    await dev.poll_once()
    await dev.wait_idle()
    assert await found_states(meridian_store, run) == {"ci": "disputed"}

    other = tmp_path / "other"  # the owner pushes H2: the same job fails in another way
    git(tmp_path, "clone", "-q", "-b", run.branch, str(remotes / "api.git"), str(other))
    h2 = commit(other, "by_hand.py", "by hand")
    git(other, "push", "-q", "origin", run.branch)
    ci_at(host, replace(run, head_sha=h2), "failure")
    host.logs[11] = "the log of H2"
    await dev.poll_once()
    await dev.wait_idle()
    assert await found_states(meridian_store, run) == {"ci": "disputed"}

    engine.scripts[W1] = good
    before = len(engine.of(W1))
    await dev.retry(ready.tdd, W1, operator())
    await dev.wait_idle()
    [session] = engine.of(W1)[before:]
    assert "the log of H2" in session.prompts[0] and "the log of H1" not in session.prompts[0]


async def test_a_conflict_at_the_cap_gets_one_round_at_the_press(
    make: Make, ready: Integration, meridian_store: MeridianStore, host: Host,  # noqa: F811
    engine: FakeEngine, remotes: Path,  # noqa: F811
) -> None:  # fmt: skip
    dev, run = await opened(make, ready, meridian_store, host)
    api = remotes / "api.git"
    commit(api, "tests/test_it.py", "the base changes the test")
    assert await meridian_store.change_run(run.id, "pr_open", "pr_open", None, rounds_post=5)
    assert run.pr_number is not None
    host.states[run.pr_number] = replace(green(run), mergeable=False, mergeable_state="dirty")

    async def resolves(t: Turn) -> EngineTurn:
        (t.cwd / "tests/test_it.py").write_text("# both\n")
        git(t.cwd, "add", "tests/test_it.py")
        git(t.cwd, "commit", "-q", "--no-edit")
        sha = git(t.cwd, "rev-parse", "HEAD")
        ids = re.findall(r'"id": "([0-9a-f-]{36})"', t.prompt)
        answers = [{"id": i, "action": "fixed", "commit": sha, "evidence": ""} for i in ids]
        return EngineTurn(
            True,
            {"answers": answers, "tests": [], "proof": [], "changed_tests": []},
            None,
            {"input_tokens": 10},
        )

    engine.scripts[W1] = resolves
    await dev.poll_once()
    await dev.wait_idle()
    now = await run_of(meridian_store, ready.tdd, W1)
    assert (now.rounds_post, now.head_sha) == (5, run.head_sha)  # the cap: no round by itself
    view = await dev.work_order(ready.tdd, W1)
    assert view is not None and view.actions.retry == "Resolve the conflict"
    await dev.retry(ready.tdd, W1, operator())
    await dev.wait_idle()
    now = await run_of(meridian_store, ready.tdd, W1)
    assert (now.state, now.rounds_post, now.asked) == ("pr_open", 6, False)
    assert len([s for s in engine.of(W1) if s.schema is FIX_SCHEMA]) == 1
    parents = git(api, "rev-list", "--parents", "-n1", run.branch).split()
    assert parents == [now.head_sha, run.head_sha, git(api, "rev-parse", "main")]


async def test_a_retry_at_the_cap_gives_one_round(
    make: Make, ready: Integration, meridian_store: MeridianStore, host: Host,  # noqa: F811
    engine: FakeEngine,  # noqa: F811
) -> None:  # fmt: skip
    dev, run = await opened(make, ready, meridian_store, host)
    await make_due(meridian_store, run)
    await judged(meridian_store, run, "ci")
    assert await meridian_store.change_run(run.id, "pr_open", "pr_open", None, rounds_post=5)
    await dev.retry(ready.tdd, W1, operator())
    await dev.wait_idle()
    now = await run_of(meridian_store, ready.tdd, W1)
    assert (now.state, now.rounds_post, now.asked) == ("pr_open", 6, False)
    assert len([s for s in engine.of(W1) if s.schema is FIX_SCHEMA]) == 1


@pytest.mark.parametrize("why", ["it passes", "the agent works", "a finding is the only reason"])
async def test_retry_is_refused_when_it_is_not_offered(
    make: Make, ready: Integration, meridian_store: MeridianStore, host: Host,  # noqa: F811
    why: str,
) -> None:  # fmt: skip
    dev, run = await opened(make, ready, meridian_store, host)
    text = "The PR has no conflict and no red check."
    if why == "the agent works":
        assert await meridian_store.change_run(run.id, "pr_open", "fixing", None)
        text = "The agent works on this PR now."
    elif why == "it passes":
        assert await meridian_store.change_run(
            run.id, "pr_open", "pr_open", None, verdict="passes", verdict_sha=run.head_sha
        )
    else:
        await judged(meridian_store, run, "findings")
    with pytest.raises(DevelopmentRefused) as refused:
        await dev.retry(ready.tdd, W1, operator())
    assert str(refused.value) == text
    assert await of_kind(meridian_store, run, "again") == []
    assert not (await run_of(meridian_store, ready.tdd, W1)).asked


# -- close


async def test_close_comments_closes_and_ends(
    make: Make, ready: Integration, meridian_store: MeridianStore, host: Host,  # noqa: F811
    tickets: TicketService, hub: Hub,  # noqa: F811
) -> None:  # fmt: skip
    dev, run = await opened(make, ready, meridian_store, host)
    await tickets_done(tickets, hub, ready.tdd, W1B, W3)
    host.calls.clear()
    await dev.close_pr(ready.tdd, W1, " PR 9 does the work \n", operator())
    writes = [c for c in host.calls if c[0] != "pull"]
    assert writes == [
        ("add_comment", run.pr_number, "Closed in Meridian: PR 9 does the work"),
        ("close_pull", run.pr_number),
    ]
    now = await run_of(meridian_store, ready.tdd, W1)
    assert now.state == "closed" and now.ended_at is not None
    assert (await kinds(meridian_store, run.id))[-2:] == ["close", "closed"]
    [event] = await of_kind(meridian_store, run, "close")
    assert (event.actor, event.sha, event.detail) == (
        ME, run.head_sha, {"reason": "PR 9 does the work"},
    )  # fmt: skip
    text = (
        f"The PR was closed without a merge: {run.pr_url}. Reason: PR 9 does the work."
        " Close this ticket when the work is merged in another PR."
    )
    assert hub.of("comment")[-1] == ("comment", await ticket_of(tickets, ready.tdd, W1), text)
    await dev.wait_idle()
    runs = await meridian_store.dev_runs(ready.tdd)
    assert [r.state for r in runs if r.work_order == W1] == ["closed"]
    assert W2 not in [r.work_order for r in runs]


async def test_close_of_a_merged_pr_ends_as_merged(
    make: Make, ready: Integration, meridian_store: MeridianStore, host: Host,  # noqa: F811
) -> None:  # fmt: skip
    dev, run = await opened(make, ready, meridian_store, host)
    await merge_all(meridian_store, host, ready.tdd)
    host.calls.clear()
    await dev.close_pr(ready.tdd, W1, "Not now.", operator())
    assert (await run_of(meridian_store, ready.tdd, W1)).state == "merged"
    assert {c[0] for c in host.calls} == {"pull"}
    assert await of_kind(meridian_store, run, "close") == []


async def test_a_stopped_run_can_be_closed(
    make: Make, ready: Integration, meridian_store: MeridianStore, host: Host,  # noqa: F811
    service: AuthoringService,  # noqa: F811
) -> None:  # fmt: skip
    dev, run = await opened(make, ready, meridian_store, host, W1B)
    await drop(service, meridian_store, ready.api_plan, W1B)
    await dev.poll_once()
    assert (await run_of(meridian_store, ready.tdd, W1B)).state == "stopped"
    with pytest.raises(DevelopmentRefused, match=r"^The work order left the plan\.$"):
        await dev.add_note(ready.tdd, W1B, "Use a set.", operator())
    await dev.close_pr(ready.tdd, W1B, "It left the plan.", operator())
    assert (await run_of(meridian_store, ready.tdd, W1B)).state == "closed"
    assert host.named("close_pull") == [("close_pull", run.pr_number)]


async def test_a_refused_close_changes_nothing(
    make: Make, ready: Integration, meridian_store: MeridianStore, host: Host,  # noqa: F811
) -> None:  # fmt: skip
    dev, run = await opened(make, ready, meridian_store, host)
    host.refusal = TrackerError("GitHub said 403: Resource not accessible")
    with pytest.raises(DevelopmentRefused) as refused:
        await dev.close_pr(ready.tdd, W1, "Not now.", operator())
    assert str(refused.value) == "GitHub said 403: Resource not accessible"
    assert (await run_of(meridian_store, ready.tdd, W1)).state == "pr_open"
    assert await of_kind(meridian_store, run, "close") == []


async def test_a_lost_close_answer_is_a_close(
    make: Make, ready: Integration, meridian_store: MeridianStore, host: Host,  # noqa: F811
    tickets: TicketService, hub: Hub,  # noqa: F811
) -> None:  # fmt: skip
    dev, run = await opened(make, ready, meridian_store, host)
    host.lost = LOST
    await dev.close_pr(ready.tdd, W1, "PR 9 does the work", operator())
    assert (await run_of(meridian_store, ready.tdd, W1)).state == "closed"
    [event] = await of_kind(meridian_store, run, "close")
    assert (event.actor, event.detail) == (ME, {"reason": "PR 9 does the work"})
    _, url, text = hub.of("comment")[-1]
    assert url == await ticket_of(tickets, ready.tdd, W1)
    assert "Reason: PR 9 does the work." in text


@pytest.mark.parametrize("then", ["open", "merged", "the read fails"])
async def test_a_failed_close_of_a_pr_that_is_not_closed_is_refused(
    make: Make, ready: Integration, meridian_store: MeridianStore, host: Host,  # noqa: F811
    monkeypatch: pytest.MonkeyPatch, then: str,
) -> None:  # fmt: skip
    dev, run = await opened(make, ready, meridian_store, host)
    pull = host.pull

    async def fails(*args: object) -> None:
        if then == "merged":  # another person merged it at the same time
            await merge_all(meridian_store, host, ready.tdd)
        if then == "the read fails":
            monkeypatch.setattr(host, "pull", fails)
        raise LOST

    monkeypatch.setattr(host, "close_pull", fails)
    with pytest.raises(DevelopmentRefused) as refused:
        await dev.close_pr(ready.tdd, W1, "Not now.", operator())
    assert str(refused.value) == str(LOST)
    await nothing_closed(meridian_store, run)
    monkeypatch.setattr(host, "pull", pull)
    if then == "merged":  # the next poll ends it as what it is
        await dev.poll_once()
        assert (await run_of(meridian_store, ready.tdd, W1)).state == "merged"


async def nothing_closed(store: MeridianStore, run: DevRunRow) -> None:
    now = await store.dev_run(run.id)
    assert now is not None and now.state == "pr_open"
    assert await of_kind(store, run, "close") == []


# -- the page


async def test_the_view_holds_the_ticket_its_error_and_the_changed_plan(
    make: Make, ready: Integration, meridian_store: MeridianStore, host: Host,  # noqa: F811
    service: AuthoringService, tickets: TicketService, hub: Hub,  # noqa: F811
) -> None:  # fmt: skip
    dev, run = await opened(make, ready, meridian_store, host)
    await judged(meridian_store, run, "ci")
    view = await dev.work_order(ready.tdd, W1)
    assert view is not None
    assert view.actions == Actions(
        Button(False, "The agent did not fix the checks. Fix them first."), ON, ON,
        "Fix the checks",
    )  # fmt: skip
    url = await ticket_of(tickets, ready.tdd, W1)
    assert view.ticket_url == url and view.ticket_number == f"#{url.rsplit('/', 1)[-1]}"
    assert (view.ticket_error, view.changed) == (None, None)

    await edit(service, meridian_store, ready.api_plan, "work-orders", 0, goal="It serves all.")
    await ratify(service, meridian_store, ready.api_plan)
    latest = await meridian_store.latest_revision(ready.api_plan)
    view = await dev.work_order(ready.tdd, W1)
    assert view is not None and latest is not None and view.changed == latest.seq

    hub.refuse.add("github.com")
    assert run.head_sha is not None
    await dev.merge(ready.tdd, W1, sha=run.head_sha, overrule=False, actor=operator())
    view = await dev.work_order(ready.tdd, W1)
    assert view is not None and view.state == "merged"
    assert view.ticket_error == "TrackerError: GitHub refused the token (401)"
    assert view.ticket_url == url and view.changed is None
    assert view.actions == Actions(None, None, None, None)
