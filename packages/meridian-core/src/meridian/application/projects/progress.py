"""How far a project is (projects dashboard design, section 4). Pure: the service collects the
facts."""

from collections.abc import Sequence
from dataclasses import dataclass, replace
from typing import Literal
from uuid import UUID

from meridian.application.development.standing import OrderStanding
from meridian.application.projects.facts import (
    WORDS,
    DocFact,
    Facts,
    Open,
    Place,
    chain,
    tdd_id,
)
from meridian.application.projects.ready import holding_start, ready

State = Literal["done", "stopped", "in_progress", "not_started"]
StageState = Literal["ok", "work", "none"]
_STAGE_OF = {
    "prd": "PRD",
    "frd": "FRD",
    "tdd": "TDD",
    "low-level-tdd": "Low-level TDDs",
    "plan": "Plans",
    "integration-plan": "Plans",
}
_SHOWN = 3
__all__ = ["DocFact", "Facts", "Place", "Progress", "Stage", "State", "progress"]


@dataclass(frozen=True)
class Stage:
    label: str
    state: StageState
    text: str


@dataclass(frozen=True)
class ComponentOrders:
    id: str
    state: StageState
    done: int
    orders: int


@dataclass(frozen=True)
class Progress:
    """`more`: the orders that `where` leaves out; `paused`: the development began and is paused;
    `not_complete`: the reason that a dependent project gets, None when done."""

    state: State
    stages: tuple[Stage, ...]
    where: tuple[Place, ...]
    more: int
    waits: tuple[Place, ...]
    waiting: int
    ready: Place | None
    agent_working: bool
    paused: bool
    orders_done: int
    orders: int
    by_component: tuple[ComponentOrders, ...]  # in the order of the queue
    not_complete: str | None


def progress(facts: Facts) -> Progress:
    open_ = [o for o in chain(facts) if o.doc is None or o.doc.state != "ratified"]
    orders = facts.standing.orders if facts.standing else ()
    done = sum(o.complete for o in orders)
    working = any(d.running for d in facts.documents) or any(o.active for o in orders)
    state = _state(facts, open_, done, len(orders))
    stages = _stages(facts, done, len(orders))
    waits, waiting = ((), 0) if facts.mark else _waits(facts)
    step = None
    if state in ("in_progress", "not_started") and not waiting and not working:
        step = ready(facts.standing, open_, tdd_id(facts))
    where, more = _where(facts, state, open_, stages)
    return Progress(
        state=state,
        stages=stages,
        where=where,
        more=more,
        waits=waits,
        waiting=waiting,
        ready=step,
        agent_working=working,
        paused=facts.standing is not None and facts.standing.paused,
        orders_done=done,
        orders=len(orders),
        by_component=_by_component(orders),
        not_complete=None if state == "done" else _why_not(facts, state, open_, done, len(orders)),
    )


def _orders_state(orders: Sequence[OrderStanding]) -> StageState:
    """Of at least one work order: in work from the start of the first run."""
    if all(o.complete for o in orders):
        return "ok"
    return "work" if any(o.complete or not o.unstarted for o in orders) else "none"


def _by_component(orders: Sequence[OrderStanding]) -> tuple[ComponentOrders, ...]:
    of: dict[str, list[OrderStanding]] = {}
    for order in orders:
        of.setdefault(order.component, []).append(order)
    return tuple(
        ComponentOrders(c, _orders_state(found), sum(o.complete for o in found), len(found))
        for c, found in of.items()
    )


def _state(facts: Facts, open_: list[Open], done: int, orders: int) -> State:
    if facts.mark:
        return facts.mark
    if not any(d.has_text for d in facts.documents if d.doc_type == "prd") and not any(
        d.running for d in facts.documents
    ):
        return "not_started"
    complete = (
        facts.components is not None
        and facts.standing is not None
        and not facts.standing.out_of_date
        and done == orders
        and not open_
        and holding_start(facts.standing) is None
    )
    return "done" if complete else "in_progress"


def _stages(facts: Facts, done: int, orders: int) -> tuple[Stage, ...]:
    of = {t: [d for d in facts.documents if d.doc_type == t] for t in WORDS}

    def ratified(docs: list[DocFact]) -> int:
        return sum(d.state == "ratified" for d in docs)

    def one(doc_type: str) -> Stage:
        label, docs = _STAGE_OF[doc_type], of[doc_type]
        if not docs:
            return Stage(label, "none", "not started")
        state: StageState = "ok" if ratified(docs) == len(docs) else "work"
        text = docs[0].state if len(docs) == 1 else f"{ratified(docs)} of {len(docs)} ratified"
        return Stage(label, state, text)

    present = {c for c, _ in facts.components or ()}
    lows = [d for d in of["low-level-tdd"] if d.component in present]
    low_ids = {d.id for d in lows}
    plans = [d for d in of["plan"] if d.parent_id in low_ids]
    of |= {"low-level-tdd": lows, "plan": plans}
    total = len(present)
    low = Stage("Low-level TDDs", "none", "not started")
    if lows:
        all_low = total == len(lows) == ratified(lows)
        text = f"{len(lows)} of {total}, {ratified(lows)} ratified"
        low = Stage(low.label, "ok" if all_low else "work", text)
    plan = Stage("Plans", "none", "not started")
    if plans:
        all_plans = total == len(lows) == ratified(plans)
        text = f"{len(plans)} of {len(lows)}, {ratified(plans)} ratified"
        integration = of["integration-plan"]
        if all_plans and not ratified(integration):
            all_plans = False
            text += f"; integration plan {integration[0].state if integration else 'not written'}"
        plan = Stage(plan.label, "ok" if all_plans else "work", text)
    work = Stage("Work orders", "none", "not started")
    if facts.standing and orders:
        state = _orders_state(facts.standing.orders)
        work = Stage(work.label, state, f"{done} of {orders} done")
    return (Stage("Brief", "ok", "done"), one("prd"), one("frd"), one("tdd"), low, plan, work)


def _order_place(tdd_id: UUID | None, order: OrderStanding) -> Place:
    repo = f", repo {order.repo}" if order.repo else ""
    return Place(
        f"{order.work_order} {order.tag.text}{repo}",
        tdd_id=tdd_id,
        work_order=order.work_order,
        tag=order.tag.text,
        repo=order.repo,
    )


def _stage_place(stage: Stage, tdd_id: UUID | None, draft: DocFact | None) -> Place:
    return Place(
        f"{stage.label}: {stage.text}",
        document_id=draft.id if draft and _STAGE_OF[draft.doc_type] == stage.label else None,
        tdd_id=tdd_id if stage.label in ("Plans", "Work orders") else None,
    )


def _where(
    facts: Facts, state: State, open_: list[Open], stages: tuple[Stage, ...]
) -> tuple[tuple[Place, ...], int]:
    tdd = tdd_id(facts)
    draft = next((o.doc for o in open_ if o.doc), None)
    if not facts.standing:
        stage = next(s for s in stages[1:] if s.state != "ok")  # no queue: the last one is "none"
        return (_stage_place(stage, tdd, draft),), 0
    orders = facts.standing.orders
    head = [replace(_stage_place(stages[-1], tdd, None), kind="count" if orders else None)]
    # With each order complete, the open document is what holds the project.
    if state == "in_progress" and open_ and all(o.complete for o in orders):
        stage = next(s for s in stages if s.label == _STAGE_OF[open_[0].doc_type])
        head.insert(0, _stage_place(stage, tdd, open_[0].doc))
    busy = [o for o in orders if o.active or o.tag.kind == "you"]
    shown = [_order_place(tdd, o) for o in busy[:_SHOWN]]
    return (*head, *shown), len(busy) - len(shown)


def _waits(facts: Facts) -> tuple[tuple[Place, ...], int]:
    """A place for each document with open items and each order for the owner, and the count of
    the items and those orders."""
    docs = [d for d in facts.documents if d.waiting]
    orders = [o for o in (facts.standing.orders if facts.standing else ()) if o.tag.kind == "you"]
    places = [
        Place(f"{d.title} ({WORDS[d.doc_type]})", document_id=d.id, count=d.waiting) for d in docs
    ]
    places += [replace(_order_place(tdd_id(facts), o), count=1) for o in orders]
    return tuple(places), sum(p.count for p in places)


def _why_not(facts: Facts, state: State, open_: list[Open], done: int, orders: int) -> str:
    if state == "stopped":
        many = "" if orders == 1 else "s"
        return f"stopped at {done} of {orders} work order{many}" if facts.standing else "stopped"
    if done < orders:
        many = " is" if orders == 1 else "s are"
        return f"{done} of {orders} work order{many} done"
    if open_:
        return f"the {open_[0].words} is not ratified"
    if facts.standing is None:
        return "the work queue is not built"
    if facts.standing.out_of_date:
        return "the work queue is out of date"
    held = holding_start(facts.standing)
    assert held is not None  # nothing else is left that keeps a project from done
    if held.state == "red":
        return f"{held.repo} does not start on {held.branch}"
    return f"the start check of {held.repo} is not complete"
