"""The problems outside the task on the work order page, and their two presses (MERIDIAN-296),
through the service: the real store and services, the fake GitHub, tracker and engine."""

from dataclasses import replace
from uuid import UUID, uuid4

import pytest
from test_development_presses import no_wait, opened, raised  # noqa: F401
from test_development_service import (  # noqa: F401
    ORIGIN,
    Host,
    Make,
    engine,
    gate_tools,
    host,
    make,
    merge_all,
    ready,
    remotes,
    reviewed_prs,
    run_of,
    tool,
    tools,
)
from test_integration_plan_checks import W1B, Integration, design  # noqa: F401
from test_low_level_state import service  # noqa: F401
from test_ticket_service import Hub, drop, hub, queued, shop, systems, tickets  # noqa: F401
from test_work_queue_service import W1, W2, W3

from meridian.adapters.store import MeridianStore
from meridian.application.authoring import AuthoringService
from meridian.application.authoring.queue import WorkQueueService
from meridian.application.development.ports import DevRunRow, FindingRow, NewFinding, NewRun
from meridian.application.development.service import (
    DevelopmentRefused,
    DevelopmentService,
    ProblemView,
    WorkOrderView,
)
from meridian.application.identity import operator
from meridian.application.systems.service import SystemsService
from meridian.application.tickets.service import TicketService

OUTSIDE = NewFinding(
    "coder", "pre_existing", "Tax is rounded before the sum.",
    path="billing/invoice.py", line=88, quote="total += round(tax)",
    why="The total can be wrong by some cents.",
)  # fmt: skip
NO_LINK = "no issues link for api"
NO_REPO = "The repo of the run is not in Systems now."


async def page(dev: DevelopmentService, tdd: UUID, wo: str = W1) -> WorkOrderView:
    view = await dev.work_order(tdd, wo)
    assert view is not None
    return view


async def one(dev: DevelopmentService, tdd: UUID, wo: str = W1) -> ProblemView:
    [problem] = (await page(dev, tdd, wo)).problems
    return problem


async def ticket(dev: DevelopmentService, tdd: UUID, finding: UUID, wo: str = W1) -> None:
    await dev.make_problem_ticket(tdd, wo, finding, operator())


async def dropped(dev: DevelopmentService, tdd: UUID, finding: UUID, wo: str = W1) -> None:
    await dev.drop_problem(tdd, wo, finding, operator())


async def seen(
    make: Make, ready: Integration, store: MeridianStore, host: Host,  # noqa: F811
    wo: str = W1,
) -> tuple[DevelopmentService, DevRunRow, list[FindingRow]]:  # fmt: skip
    """Wave 1 with each PR open; the coding agent and a reviewer saw one problem in `wo`."""
    dev, run = await opened(make, ready, store, host, wo)
    found = await raised(store, run, OUTSIDE, replace(OUTSIDE, source="reviewer", line=89))
    return dev, run, found


async def test_the_page_has_one_row_for_a_problem_and_a_press_makes_its_ticket(
    make: Make, ready: Integration, meridian_store: MeridianStore, host: Host,  # noqa: F811
    hub: Hub,  # noqa: F811
) -> None:  # fmt: skip
    dev, _, (first, second) = await seen(make, ready, meridian_store, host)
    before = await page(dev, ready.tdd)
    assert before.ticket_off is None and before.findings == ()
    [problem] = before.problems
    assert problem == ProblemView(
        first.id, "billing/invoice.py", 88, "Tax is rounded before the sum.",
        "The total can be wrong by some cents.", ("coder", "reviewer"), None, None, "open",
        None, None, None,
    )  # fmt: skip
    made = len(hub.tickets)

    await ticket(dev, ready.tdd, second.id)  # any finding of the problem
    after = await one(dev, ready.tdd)
    assert (after.id, after.state, after.error) == (first.id, "ticket", None)
    assert after.ticket_number and after.ticket_url and len(hub.tickets) == made + 1
    body = list(hub.tickets.values())[-1][1].markdown
    assert f"In Meridian: {ORIGIN}/projects/" in body
    assert f"/plans/work/{W1}?tdd={ready.tdd}\n" in body


async def test_only_a_problem_of_the_page_takes_a_press(
    make: Make, ready: Integration, meridian_store: MeridianStore, host: Host,  # noqa: F811
) -> None:  # fmt: skip
    dev, run = await opened(make, ready, meridian_store, host)
    [important] = await raised(meridian_store, run, NewFinding("reviewer", "important", "S1"))
    other = await run_of(meridian_store, ready.tdd, W1B)
    [elsewhere] = await raised(meridian_store, other, OUTSIDE)
    for press in (ticket, dropped):
        for wo, finding in ((W1, important.id), (W1, uuid4()), (W1, elsewhere.id), (W2, uuid4())):
            with pytest.raises(LookupError):
                await press(dev, ready.tdd, finding, wo)


async def test_the_row_has_the_proof_of_the_first_finding_that_has_one(
    make: Make, ready: Integration, meridian_store: MeridianStore, host: Host,  # noqa: F811
) -> None:  # fmt: skip
    dev, run = await opened(make, ready, meridian_store, host)
    proof = {"command": "python tax.py", "line": "10.01"}
    refused = replace(OUTSIDE, source="gate", detail={"proof_refused": "no such line"})
    await raised(meridian_store, run, OUTSIDE, refused)
    problem = await one(dev, ready.tdd)
    assert (problem.proof, problem.proof_refused) == (None, "no such line")
    await raised(meridian_store, run, replace(OUTSIDE, source="reviewer", detail={"proof": proof}))
    problem = await one(dev, ready.tdd)
    assert (problem.proof, problem.proof_refused) == (proof, None)


async def test_a_finding_of_an_older_run_takes_no_press(
    make: Make, ready: Integration, meridian_store: MeridianStore, host: Host,  # noqa: F811
) -> None:  # fmt: skip
    dev, run, (first, _) = await seen(make, ready, meridian_store, host)
    await dev.close_pr(ready.tdd, W1, "not now", operator())
    [newer] = await meridian_store.start_development(
        ready.tdd, 1,
        [NewRun(run.plan_id, run.plan_revision_id, run.component, W1, run.title, run.repo_id,
                run.branch, run.base_ref, run.tier_start)],
    )  # fmt: skip
    assert newer.id != run.id
    for press in (ticket, dropped):
        with pytest.raises(LookupError):
            await press(dev, ready.tdd, first.id)


async def test_a_ticket_on_one_work_order_hides_the_problem_on_another(
    make: Make, ready: Integration, meridian_store: MeridianStore, host: Host,  # noqa: F811
) -> None:  # fmt: skip
    dev, run, (first, _) = await seen(make, ready, meridian_store, host)
    other = await run_of(meridian_store, ready.tdd, W1B)
    assert other.repo_id == run.repo_id
    await raised(meridian_store, other, OUTSIDE)
    assert len((await page(dev, ready.tdd, W1B)).problems) == 1
    await ticket(dev, ready.tdd, first.id)
    assert (await page(dev, ready.tdd, W1B)).problems == ()


async def test_without_an_issues_link_the_button_is_off_and_drop_works(
    make: Make, ready: Integration, meridian_store: MeridianStore, host: Host,  # noqa: F811
    systems: SystemsService, shop: UUID, hub: Hub,  # noqa: F811
) -> None:  # fmt: skip
    dev, run, (first, _) = await seen(make, ready, meridian_store, host)
    await systems.update_repo(run.repo_id, "git@github.com:acme/api.git", "main", None)
    await systems.update_system(shop, "Shop", None)
    assert (await page(dev, ready.tdd)).ticket_off == NO_LINK
    made = len(hub.tickets)
    with pytest.raises(DevelopmentRefused, match=f"^{NO_LINK}$"):
        await ticket(dev, ready.tdd, first.id)
    assert len(hub.tickets) == made

    await systems.update_system(shop, "Other", None)  # the TDD's system is gone, so is the repo
    assert (await page(dev, ready.tdd)).ticket_off == NO_REPO
    with pytest.raises(DevelopmentRefused, match=f"^{NO_REPO}$"):
        await ticket(dev, ready.tdd, first.id)
    await dropped(dev, ready.tdd, first.id)
    assert (await one(dev, ready.tdd)).state == "dropped"


async def test_a_failed_tracker_shows_on_the_row_and_the_next_press_works(
    make: Make, ready: Integration, meridian_store: MeridianStore, host: Host,  # noqa: F811
    hub: Hub,  # noqa: F811
) -> None:  # fmt: skip
    dev, _, (first, _) = await seen(make, ready, meridian_store, host)
    hub.refuse.add("github.com")
    await ticket(dev, ready.tdd, first.id)
    failed = await one(dev, ready.tdd)
    assert (failed.state, failed.error) == ("open", "GitHub refused the token (401)")
    assert failed.ticket_url is None
    hub.refuse.clear()
    await ticket(dev, ready.tdd, first.id)
    assert (await one(dev, ready.tdd)).state == "ticket"


@pytest.mark.parametrize("end", ["merged", "closed", "left the queue"])
@pytest.mark.parametrize("press", ["ticket", "drop"])
async def test_both_presses_work_after_the_end_of_the_run(
    make: Make, ready: Integration, meridian_store: MeridianStore, host: Host,  # noqa: F811
    service: AuthoringService, queue: WorkQueueService, end: str, press: str,  # noqa: F811
) -> None:  # fmt: skip
    dev, run, (first, _) = await seen(make, ready, meridian_store, host, W1B)
    assert run.head_sha is not None
    if end == "closed":
        await dev.close_pr(ready.tdd, W1B, "not now", operator())
    else:
        await dev.merge(ready.tdd, W1B, sha=run.head_sha, overrule=True, actor=operator())
    if end == "left the queue":
        await drop(service, meridian_store, run.plan_id, W1B)
        await queue.build(ready.tdd, operator())
    await dev.wait_idle()
    await {"ticket": ticket, "drop": dropped}[press](dev, ready.tdd, first.id, W1B)
    view = await page(dev, ready.tdd, W1B)
    assert view.ticket_off is None
    assert [p.state for p in view.problems] == [{"ticket": "ticket", "drop": "dropped"}[press]]


async def test_problems_do_not_change_the_verdict_the_merge_or_the_next_wave(
    make: Make, ready: Integration, meridian_store: MeridianStore, host: Host,  # noqa: F811
    tickets: TicketService, hub: Hub,  # noqa: F811
) -> None:  # fmt: skip
    dev, run = await opened(make, ready, meridian_store, host)
    await dev.poll_once()
    before = await page(dev, ready.tdd)
    await raised(meridian_store, run, OUTSIDE)
    await dev.poll_once()
    after = await page(dev, ready.tdd)
    assert len(after.problems) == 1
    for field in ("verdict", "verdict_reasons", "actions", "findings", "state", "tag"):
        assert getattr(after, field) == getattr(before, field), field

    read = await tickets.read(ready.tdd)
    assert read is not None
    for link in read.links:
        if link.work_order in (W1, W1B, W3) and link.url:
            hub.status[link.url] = "done"
    await merge_all(meridian_store, host, ready.tdd)
    await dev.poll_once()
    await dev.wait_idle()
    assert (await run_of(meridian_store, ready.tdd, W2)).state == "pr_open"
