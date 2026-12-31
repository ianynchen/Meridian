"""The progress of a project (projects dashboard design, section 4): one case for each rule."""

from uuid import NAMESPACE_OID, uuid5

import pytest

from meridian.application.development.standing import (
    OrderStanding,
    Standing,
    StartButton,
    StartView,
)
from meridian.application.docmodel.placement import Step
from meridian.application.projects.progress import DocFact, Facts, Place, progress
from meridian.application.systems.service import Tag

COMPONENTS = (("COMP-1", "Web"), ("COMP-2", "Mobile"))


def uid(key):
    return uuid5(NAMESPACE_OID, key)


def doc(key, doc_type=None, state="ratified", component=None, parent=None, **more):
    facts = {"has_text": True, "waiting": 0, "running": False, "title": key} | more
    return DocFact(
        id=uid(key), doc_type=doc_type or key, state=state, component=component,
        parent_id=uid(parent) if parent else None, **facts,
    )  # fmt: skip


def documents(*without, **changes):
    """A complete project; `changes`: a document key with the fields to change."""
    specs = [
        ("prd", None, None, None),
        ("frd", None, None, "prd"),
        ("tdd", None, None, "frd"),
        ("low1", "low-level-tdd", "COMP-1", "tdd"),
        ("low2", "low-level-tdd", "COMP-2", "tdd"),
        ("plan1", "plan", None, "low1"),
        ("plan2", "plan", None, "low2"),
        ("integration", "integration-plan", None, "tdd"),
    ]
    return tuple(
        doc(key, kind, component=comp, parent=parent, **changes.get(key, {}))
        for key, kind, comp, parent in specs
        if key not in without
    )


def order(
    n, *, complete=False, active=False, tag=None, wave=1, component="COMP-1", repo="api", **more
):
    default = Tag("ok", "merged") if complete else Tag("none", "not started")
    return OrderStanding(
        uid("plan1"),
        component,
        f"WO-{n}",
        "t",
        wave,
        repo,
        tag or default,
        complete,
        active,
        **more,
    )


def standing(done=0, *rest, out_of_date=False, paused=False, start=None, starts=()):
    orders = tuple(order(n, complete=True) for n in range(1, done + 1)) + rest
    return Standing(orders, out_of_date, paused, start or StartButton(1, True, None), starts)


def check(state, repo="shop"):
    return StartView(uid(repo), repo, state, "", None, "", None, "main")


def waved(*orders, why, wave=1, **more):
    return facts(queue=standing(0, *orders, start=StartButton(wave, False, why), **more))


def extra_component():
    return facts(queue=DONE, components=(*COMPONENTS, ("COMP-3", "Admin")))


def left_component():
    """A component that is not in the TDD now still has its documents."""
    old = (
        doc("low3", "low-level-tdd", component="COMP-9", parent="tdd"),
        doc("plan3", "plan", parent="low3"),
    )
    return facts(documents() + old, DONE)


CI = Tag("work", "checking", "CI is running")
EMPTY = {"state": "draft", "has_text": False}
GONE = "it waits for WO-9 of the Api, which is not in the queue"
RUNS = "Each work order of wave 1 has a run"


def facts(docs=None, queue=None, mark=None, components=COMPONENTS):
    return Facts(documents() if docs is None else docs, components, queue, mark)


def only_prd(**more):
    return facts((doc("prd", state="draft", **more),), components=None)


DONE = standing(7, start=StartButton(None, False, "Each wave is complete"))
FOUR_OF_SEVEN = standing(4, order(5), order(6), order(7, wave=None))
DRAFT = {"state": "draft"}
ALL = documents()


def place(text, key=None, tdd=True, wo=None, count=0, **more):
    ids = uid(key) if key else None, uid("tdd") if tdd else None
    return Place(text, *ids, wo, count, **more)


def step(*args, **more):
    return place(*args, kind="step", **more)


def of_order(wo, tag, repo="api", count=0):
    """The place of a work order: its text, and the parts of the text."""
    text = f"{wo} {tag}" + (f", repo {repo}" if repo else "")
    return place(text, wo=wo, count=count, tag=tag, repo=repo)


def after_the_last_wave(*checks, **more):
    button = StartButton(None, False, "Each wave is complete")
    return facts(queue=standing(2, start=button, starts=checks, **more))


def between_waves(*checks):
    button = StartButton(2, False, Step("shop does not start on main (abc1234)"))
    rest = order(2, wave=2, unstarted=True)
    return facts(queue=standing(1, rest, start=button, starts=checks))


REPAIR = step("Repair main: shop does not start")
NOT_COMPLETE = "the start check of shop is not complete"

# id: (facts, expected fields of the progress)
CASES = {
    # rule 1: the state
    "complete": (facts(queue=DONE), {"state": "done", "not_complete": None, "ready": None}),
    "only-prd-no-text": (
        only_prd(has_text=False),
        {"state": "not_started", "ready": step("Draft the PRD", "prd", tdd=False),
         "not_complete": "the PRD is not ratified"},
    ),
    "prd-research-runs": (
        only_prd(has_text=False, running=True),
        {"state": "in_progress", "agent_working": True, "ready": None},
    ),
    "only-prd-with-text": (
        only_prd(),
        {"state": "in_progress", "where": (place("PRD: draft", "prd", tdd=False),),
         "ready": step("Ratify the PRD", "prd", tdd=False), "orders": 0},
    ),
    "low-level-back-to-draft": (
        facts(documents(low1=DRAFT), DONE),
        {"state": "in_progress", "not_complete": "the low-level TDD of Web is not ratified"},
    ),
    "one-plan-missing": (
        facts(documents("plan2"), DONE),
        {"state": "in_progress", "not_complete": "the plan of Mobile is not ratified",
         "ready": step("Start the plan of Mobile", "low2", tdd=False)},
    ),
    "out-of-date": (
        facts(queue=standing(7, out_of_date=True)),
        {"state": "in_progress", "not_complete": "the work queue is out of date",
         "ready": step("Build the work queue again")},
    ),
    "integration-draft": (
        facts(documents(integration=DRAFT), DONE),
        {"state": "in_progress", "not_complete": "the integration plan is not ratified",
         "ready": step("Ratify the integration plan", "integration", tdd=False)},
    ),
    **{
        f"{key}-back-to-draft": (
            facts(documents(**{key: DRAFT}), DONE),
            {"state": "in_progress", "not_complete": f"the {word} is not ratified",
             "where": (place(f"{word}: draft", key, tdd=False), place("Work orders: 7 of 7 done", kind="count")),
             "ready": step(f"Ratify the {word}", key, tdd=False)},
        )
        for key, word in (("prd", "PRD"), ("frd", "FRD"), ("tdd", "TDD"))
    },
    "integration-draft-where": (
        facts(documents(integration=DRAFT), DONE),
        {"where": (
            place("Plans: 2 of 2, 2 ratified; integration plan draft", "integration"),
            place("Work orders: 7 of 7 done", kind="count"),
        )},
    ),
    "draft-parent-with-open-orders": (
        facts(documents(tdd=DRAFT), FOUR_OF_SEVEN),
        {"state": "in_progress", "not_complete": "4 of 7 work orders are done",
         "where": (place("Work orders: 4 of 7 done", kind="count"),)},
    ),
    # where and the orders
    "no-wave-order-counts": (
        facts(queue=FOUR_OF_SEVEN),
        {"orders": 7, "orders_done": 4, "not_complete": "4 of 7 work orders are done",
         "where": (place("Work orders: 4 of 7 done", kind="count"),), "more": 0},
    ),
    "three-shown-two-more": (
        facts(queue=standing(
            0,
            order(1, active=True, tag=Tag("work", "review")),
            order(2, tag=Tag("you", "passes"), repo=None),
            order(3, active=True, tag=Tag("work", "coding")),
            order(4, tag=Tag("you", "failed")),
            order(5, active=True, tag=Tag("work", "gate")),
        )),
        {"where": (
            place("Work orders: 0 of 5 done", kind="count"),
            of_order("WO-1", "review"),
            of_order("WO-2", "passes", repo=None),
            of_order("WO-3", "coding"),
        ), "more": 2, "waiting": 2, "agent_working": True, "ready": None,
         "waits": (of_order("WO-2", "passes", repo=None, count=1),
                   of_order("WO-4", "failed", count=1))},
    ),
    "open-items-wait": (
        facts(documents(tdd={"state": "draft", "waiting": 2, "title": "Refunds"}), None),
        {"waiting": 2, "waits": (place("Refunds (TDD)", "tdd", tdd=False, count=2),), "ready": None},
    ),
    # ready
    "ratify-first-draft-before-missing": (
        facts(documents("plan1", low2=DRAFT)),
        {"ready": step("Ratify the low-level TDD of Mobile", "low2", tdd=False)},
    ),
    "start-frd": (
        facts((doc("prd"),), components=None),
        {"ready": step("Start the FRD", "prd", tdd=False)},
    ),
    "start-tdd": (
        facts((doc("prd"), doc("frd", parent="prd")), components=None),
        {"ready": step("Start the TDD", "frd", tdd=False)},
    ),
    "start-low-level": (
        facts(documents("low2", "plan2")),
        {"ready": step("Start the low-level TDD of Mobile", "tdd", tdd=False)},
    ),
    "start-integration": (
        facts(documents("integration")),
        {"ready": step("Start the integration plan", "tdd")},
    ),
    "build-queue": (
        facts(),
        {"ready": step("Build the work queue"), "not_complete": "the work queue is not built",
         "where": (place("Work orders: not started"),)},
    ),
    "resume": (
        facts(queue=standing(1, order(2), paused=True)),
        {"ready": step("Resume the development")},
    ),
    "start-wave": (
        facts(queue=standing(1, order(2, wave=2), start=StartButton(2, True, None))),
        {"ready": step("Start wave 2")},
    ),
    "integration-by-hand": (
        facts(queue=standing(
            6, order("INT-01", component="integration", wave=3, repo=None, unstarted=True),
            start=StartButton(None, False, "Each work order that an agent can build is complete"),
        )),
        {"ready": step("Build WO-INT-01 by hand", wo="WO-INT-01"), "orders": 7,
         "orders_done": 6},
    ),
    "by-hand-does-not-hold-the-next-wave": (
        facts(queue=standing(
            0, order("INT-01", component="integration", wave=3, repo=None, unstarted=True),
            order(2, wave=4, unstarted=True), start=StartButton(4, True, None),
        )),
        {"ready": step("Start wave 4")},
    ),
    "the-step-of-the-wave-before-by-hand": (
        waved(
            order("INT-01", component="integration", repo=None, unstarted=True),
            order(2, unstarted=True), why=Step("Confirm the check command of mobile"),
        ),
        {"ready": step("Confirm the check command of mobile")},
    ),
    "the-reason-of-the-wave-before-by-hand": (
        waved(
            order("INT-01", component="integration", repo=None, unstarted=True),
            order(2, unstarted=True), why="Build server names no repo",
        ),
        {"ready": place("Build server names no repo", kind="reason")},
    ),
    "closed-before-by-hand": (
        waved(
            order("INT-01", component="integration", repo=None, unstarted=True),
            order(2, closed=True), why=RUNS,
        ),
        {"ready": step("Close the ticket of WO-2", wo="WO-2")},
    ),
    "by-hand-beside-a-run": (
        waved(
            order("INT-01", component="integration", repo=None, unstarted=True),
            order(2), why="Each work order of wave 1 that an agent can build has a run",
        ),
        {"ready": step("Build WO-INT-01 by hand", wo="WO-INT-01")},
    ),
    "by-hand-before-in-no-wave": (
        facts(queue=standing(
            0, order(2, wave=None, unstarted=True, waits=GONE),
            order("INT-01", component="integration", wave=3, repo=None, unstarted=True),
            start=StartButton(None, False, "Each work order that an agent can build is complete"),
        )),
        {"ready": step("Build WO-INT-01 by hand", wo="WO-INT-01")},
    ),
    # its components moved to a second repo after the start: an agent built it
    "by-hand-with-a-run": (
        facts(queue=standing(
            0, order("INT-01", component="integration", repo=None),
            start=StartButton(1, False, "Each work order of wave 1 has a run"),
        )),
        {"ready": None},
    ),
    "integration-with-repo": (
        facts(queue=standing(
            0, order("INT-01", component="integration", unstarted=True),
            start=StartButton(1, False, Step("Confirm the check")),
        )),
        {"ready": step("Confirm the check")},
    ),
    "start-why": (
        facts(queue=standing(0, order(1, unstarted=True), start=StartButton(1, False, Step("Confirm the check")))),
        {"ready": step("Confirm the check")},
    ),
    "start-reason": (  # the name of a component can start with a verb
        facts(queue=standing(
            0, order(1, unstarted=True), start=StartButton(1, False, "Build server names no repo"),
        )),
        {"ready": place("Build server names no repo", kind="reason")},
    ),
    # an empty draft
    "empty-frd": (
        facts((doc("prd"), doc("frd", parent="prd", **EMPTY)), components=None),
        {"ready": step("Draft the FRD", "frd", tdd=False)},
    ),
    "empty-component-plan": (
        facts(documents(plan2=EMPTY)),
        {"ready": step("Draft the plan of Mobile", "plan2", tdd=False)},
    ),
    # the work goes on without the owner
    "ci-runs": (
        waved(order(1, tag=CI, moving=True), why=RUNS),
        {"ready": None, "agent_working": False},
    ),
    "waits-for-a-slot": (
        waved(order(1, moving=True), why="A run of wave 1 is going"),
        {"ready": None},
    ),
    "moving-run-and-start-on": (
        facts(queue=standing(0, order(1, moving=True), order(2, unstarted=True))),
        {"ready": None},
    ),
    "waiting-run-paused": (
        waved(order(1, moving=True), why=RUNS, paused=True),
        {"ready": step("Resume the development")},
    ),
    # a why-text that names no step
    "each-wave-complete-order-in-no-wave": (
        facts(queue=standing(
            1, order(2, wave=None, unstarted=True, waits=GONE),
            start=StartButton(None, False, "Each wave is complete"),
        )),
        {"ready": place(f"WO-2 waits: {GONE}", wo="WO-2", kind="reason")},
    ),
    "in-no-wave-and-done": (
        facts(queue=standing(
            1, order(2, wave=None, complete=True, waits=GONE),
            start=StartButton(None, False, "Each wave is complete"),
        )),
        {"ready": None},
    ),
    "in-no-wave-while-a-wave-can-start": (
        facts(queue=standing(0, order(1, unstarted=True), order(2, wave=None, waits=GONE))),
        {"ready": step("Start wave 1")},
    ),
    "closed-run": (
        waved(order(1, closed=True), why=RUNS),
        {"ready": step("Close the ticket of WO-1", wo="WO-1")},
    ),
    "closed-run-while-another-goes": (
        waved(order(1, closed=True), order(2, moving=True), why=RUNS),
        {"ready": None},
    ),
    "closed-run-with-a-done-ticket": (
        waved(order(1, closed=True, complete=True), order(2), why=RUNS),
        {"ready": None},
    ),
    # the words for one
    "one-order": (
        facts(queue=standing(0, order(1))),
        {"not_complete": "0 of 1 work order is done"},
    ),
    "stopped-one-order": (
        facts(queue=standing(0, order(1)), mark="stopped"),
        {"not_complete": "stopped at 0 of 1 work order"},
    ),
    # the start of the app on main
    "red-after-the-last-wave": (
        after_the_last_wave(check("red")),
        {"state": "in_progress", "ready": REPAIR,
         "not_complete": "shop does not start on main",
         "where": (place("Work orders: 2 of 2 done", kind="count"),)},
    ),
    **{
        f"{state}-after-the-last-wave": (
            after_the_last_wave(check(state)),
            {"state": "in_progress", "ready": None, "not_complete": NOT_COMPLETE},
        )
        for state in ("due", "waiting", "running", "interrupted")
    },
    **{
        f"{state}-after-the-last-wave": (
            after_the_last_wave(check(state)),
            {"state": "done", "ready": None, "not_complete": None},
        )
        for state in ("passed", "skipped")
    },
    "red-while-another-check-runs": (
        after_the_last_wave(check("running", "api"), check("red")),
        {"ready": REPAIR, "not_complete": "shop does not start on main"},
    ),
    "red-between-two-waves": (
        between_waves(check("red")),
        {"ready": REPAIR, "not_complete": "1 of 2 work orders are done"},
    ),
    "check-runs-between-two-waves": (between_waves(check("running")), {"ready": None}),
    "check-before-the-step-by-hand": (
        facts(queue=standing(
            1, order("INT-01", component="integration", wave=2, repo=None, unstarted=True),
            start=StartButton(None, False, "Each work order that an agent can build is complete"),
            starts=(check("running"),),
        )),
        {"ready": None},
    ),
    "red-and-paused": (
        after_the_last_wave(check("red"), paused=True),
        {"ready": step("Resume the development")},
    ),
    # components that came and went
    "component-added-after-done": (
        extra_component(),
        {"state": "in_progress", "where": (
            place("Low-level TDDs: 2 of 3, 2 ratified", tdd=False),
            place("Work orders: 7 of 7 done", kind="count"),
        ), "ready": step("Start the low-level TDD of Admin", "tdd", tdd=False)},
    ),
    # not_complete of a stopped project
    "stopped-with-orders": (
        facts(queue=FOUR_OF_SEVEN, mark="stopped"),
        {"state": "stopped", "not_complete": "stopped at 4 of 7 work orders"},
    ),
    "stopped-before-queue": (
        facts((doc("prd"),), components=None, mark="stopped"),
        {"state": "stopped", "not_complete": "stopped"},
    ),
}  # fmt: skip


@pytest.mark.parametrize(("given", "expected"), CASES.values(), ids=CASES.keys())
def test_progress(given, expected):
    got = progress(given)
    assert {name: getattr(got, name) for name in expected} == expected


BEFORE = {
    "not-started": only_prd(has_text=False),
    "in-progress": facts(documents(tdd={"state": "draft", "waiting": 1}), FOUR_OF_SEVEN),
    "done": facts(queue=DONE),
}


@pytest.mark.parametrize("mark", ["done", "stopped"])
@pytest.mark.parametrize("name", BEFORE)
def test_a_mark_wins(name, mark):
    given = BEFORE[name]
    got = progress(Facts(given.documents, given.components, given.standing, mark))
    assert (got.state, got.waiting, got.waits, got.ready) == (mark, 0, (), None)
    assert (got.not_complete is None) == (mark == "done")


def stage_texts(given):
    return [(s.state, s.text) for s in progress(given).stages]


STAGES = {
    "component-left": (
        left_component(),
        [("ok", "done")] + [("ok", "ratified")] * 3
        + [("ok", "2 of 2, 2 ratified")] * 2 + [("ok", "7 of 7 done")],
    ),
    "nothing": (
        only_prd(),
        [("ok", "done"), ("work", "draft")] + [("none", "not started")] * 5,
    ),
    "complete": (
        facts(queue=DONE),
        [("ok", "done")] + [("ok", "ratified")] * 3
        + [("ok", "2 of 2, 2 ratified")] * 2 + [("ok", "7 of 7 done")],
    ),
    "partial": (
        facts(documents("low2", "plan2", "integration"), standing(0, order(1, unstarted=True))),
        [("ok", "done")] + [("ok", "ratified")] * 3
        + [("work", "1 of 2, 1 ratified"), ("work", "1 of 1, 1 ratified"),
           ("none", "0 of 1 done")],
    ),
    "wave-1-runs": (
        facts(queue=standing(0, order(1, active=True), order(2, unstarted=True))),
        [("ok", "done")] + [("ok", "ratified")] * 3
        + [("ok", "2 of 2, 2 ratified")] * 2 + [("work", "0 of 2 done")],
    ),
    "no-integration-plan": (
        facts(documents("integration"), FOUR_OF_SEVEN),
        [("ok", "done")] + [("ok", "ratified")] * 3 + [("ok", "2 of 2, 2 ratified"),
           ("work", "2 of 2, 2 ratified; integration plan not written"),
           ("work", "4 of 7 done")],
    ),
}  # fmt: skip


@pytest.mark.parametrize(("given", "expected"), STAGES.values(), ids=STAGES.keys())
def test_stages(given, expected):
    assert [s.label for s in progress(given).stages] == [
        "Brief", "PRD", "FRD", "TDD", "Low-level TDDs", "Plans", "Work orders"
    ]  # fmt: skip
    assert stage_texts(given) == expected


def test_each_place_that_waits_has_its_count():
    you = Tag("you", "passes")
    got = progress(facts(documents(tdd={"waiting": 2}), standing(1, order(2, tag=you))))
    assert [(p.document_id, p.work_order, p.count) for p in got.waits] == [
        (uid("tdd"), None, 2), (None, "WO-2", 1),
    ]  # fmt: skip
    assert got.waiting == 3
    assert {p.count for p in got.where} == {0}


def test_paused_is_that_of_the_queue():
    assert progress(facts(queue=standing(1, order(2), paused=True), mark="stopped")).paused
    assert not progress(facts(queue=standing(1, order(2)))).paused
    assert not progress(only_prd()).paused


def test_the_orders_of_each_component():
    rest = (
        order(1, complete=True, component="COMP-1"),
        order(2, component="COMP-1", wave=None, unstarted=True),
        order(3, active=True, component="COMP-2"),  # its first run started
        order(4, component="integration", unstarted=True),
        order(5, complete=True, component="COMP-3"),
    )
    found = progress(facts(queue=standing(0, *rest))).by_component
    assert [(c.id, c.state, c.done, c.orders) for c in found] == [
        ("COMP-1", "work", 1, 2), ("COMP-2", "work", 0, 1), ("integration", "none", 0, 1),
        ("COMP-3", "ok", 1, 1),
    ]  # fmt: skip
    assert progress(only_prd()).by_component == ()
