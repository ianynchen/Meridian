"""How far a project is (projects dashboard design, section 4). Pure: the service collects the
facts."""

from dataclasses import dataclass
from typing import Literal
from uuid import UUID

from meridian.application.development.standing import OrderStanding, Standing
from meridian.application.docmodel.queue import INTEGRATION
from meridian.application.projects.ports import Mark

State = Literal["done", "stopped", "in_progress", "not_started"]
StageState = Literal["ok", "work", "none"]
_WORDS = {
    "prd": "PRD",
    "frd": "FRD",
    "tdd": "TDD",
    "low-level-tdd": "low-level TDD",
    "plan": "plan",
    "integration-plan": "integration plan",
}
_STAGE_OF = {
    "prd": "PRD",
    "frd": "FRD",
    "tdd": "TDD",
    "low-level-tdd": "Low-level TDDs",
    "plan": "Plans",
    "integration-plan": "Plans",
}
_SHOWN = 3


@dataclass(frozen=True)
class DocFact:
    """A document of the project. `component`: of a low-level TDD; `waiting`: its open items;
    `running`: a run works on it."""

    id: UUID
    doc_type: str
    title: str
    state: Literal["draft", "ratified"]
    component: str | None
    has_text: bool
    waiting: int
    running: bool
    parent_id: UUID | None


@dataclass(frozen=True)
class Facts:
    """`components`: (id, name) of the latest TDD, None when there is no TDD. `standing`: None
    before the work queue is built."""

    documents: tuple[DocFact, ...]
    components: tuple[tuple[str, str], ...] | None
    standing: Standing | None
    mark: Mark | None


@dataclass(frozen=True)
class Place:
    """A text of the page and what it links to."""

    text: str
    document_id: UUID | None = None
    tdd_id: UUID | None = None
    work_order: str | None = None


@dataclass(frozen=True)
class Stage:
    label: str
    state: StageState
    text: str


@dataclass(frozen=True)
class Progress:
    """`more`: the orders that `where` leaves out; `not_complete`: the reason that a dependent
    project gets, None when done."""

    state: State
    stages: tuple[Stage, ...]
    where: tuple[Place, ...]
    more: int
    waits: tuple[Place, ...]
    waiting: int
    ready: Place | None
    agent_working: bool
    orders_done: int
    orders: int
    not_complete: str | None


@dataclass(frozen=True)
class _Open:
    """A document of the chain that is a draft (`doc`) or is not there (`parent` starts it)."""

    words: str
    doc: DocFact | None
    parent: DocFact | None = None


def progress(facts: Facts) -> Progress:
    open_ = [o for o in _chain(facts) if o.doc is None or o.doc.state != "ratified"]
    orders = facts.standing.orders if facts.standing else ()
    done = sum(o.complete for o in orders)
    working = any(d.running for d in facts.documents) or any(o.active for o in orders)
    state = _state(facts, open_, done, len(orders))
    stages = _stages(facts, done, len(orders))
    waits, waiting = ((), 0) if facts.mark else _waits(facts)
    ready = None
    if state in ("in_progress", "not_started") and not waiting and not working:
        ready = _ready(facts, open_)
    where, more = _where(facts, state, open_, stages)
    return Progress(
        state=state,
        stages=stages,
        where=where,
        more=more,
        waits=waits,
        waiting=waiting,
        ready=ready,
        agent_working=working,
        orders_done=done,
        orders=len(orders),
        not_complete=None if state == "done" else _why_not(facts, state, open_, done, len(orders)),
    )


def _chain(facts: Facts) -> list[_Open]:
    """Each document that the project needs, stage by stage: also the ones that are not there."""
    docs = facts.documents
    first = {d.doc_type: d for d in reversed(docs)}
    prd, frd, tdd = first.get("prd"), first.get("frd"), first.get("tdd")
    chain = [_Open("PRD", prd), _Open("FRD", frd, prd), _Open("TDD", tdd, frd)]
    lows = {d.component: d for d in docs if d.doc_type == "low-level-tdd"}
    plans = {d.parent_id: d for d in docs if d.doc_type == "plan"}
    components = facts.components or ()
    chain += [_Open(f"low-level TDD of {name}", lows.get(c), tdd) for c, name in components]
    chain += [
        _Open(f"plan of {name}", plans.get(low.id) if low else None, low)
        for c, name in components
        for low in [lows.get(c)]
    ]
    chain.append(_Open("integration plan", first.get("integration-plan"), tdd))
    return chain


def _state(facts: Facts, open_: list[_Open], done: int, orders: int) -> State:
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
    )
    return "done" if complete else "in_progress"


def _stages(facts: Facts, done: int, orders: int) -> tuple[Stage, ...]:
    of = {t: [d for d in facts.documents if d.doc_type == t] for t in _WORDS}

    def ratified(docs: list[DocFact]) -> int:
        return sum(d.state == "ratified" for d in docs)

    def one(doc_type: str) -> Stage:
        label, docs = _STAGE_OF[doc_type], of[doc_type]
        if not docs:
            return Stage(label, "none", "not started")
        state: StageState = "ok" if ratified(docs) == len(docs) else "work"
        text = docs[0].state if len(docs) == 1 else f"{ratified(docs)} of {len(docs)} ratified"
        return Stage(label, state, text)

    lows, plans = of["low-level-tdd"], of["plan"]
    total = len(facts.components or ())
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
    if orders:
        state: StageState = "ok" if done == orders else "work" if done else "none"
        work = Stage(work.label, state, f"{done} of {orders} done")
    return (Stage("Brief", "ok", "done"), one("prd"), one("frd"), one("tdd"), low, plan, work)


def _tdd_id(facts: Facts) -> UUID | None:
    return next((d.id for d in facts.documents if d.doc_type == "tdd"), None)


def _order_place(tdd_id: UUID | None, order: OrderStanding) -> Place:
    repo = f", repo {order.repo}" if order.repo else ""
    return Place(
        f"{order.work_order} {order.tag.text}{repo}", tdd_id=tdd_id, work_order=order.work_order
    )


def _stage_place(stage: Stage, tdd_id: UUID | None, draft: DocFact | None) -> Place:
    return Place(
        f"{stage.label}: {stage.text}",
        document_id=draft.id if draft and _STAGE_OF[draft.doc_type] == stage.label else None,
        tdd_id=tdd_id if stage.label in ("Plans", "Work orders") else None,
    )


def _where(
    facts: Facts, state: State, open_: list[_Open], stages: tuple[Stage, ...]
) -> tuple[tuple[Place, ...], int]:
    tdd_id = _tdd_id(facts)
    draft = next((o.doc for o in open_ if o.doc), None)
    if not facts.standing:
        stage = next(s for s in stages[1:] if s.state != "ok")  # no queue: the last one is "none"
        return (_stage_place(stage, tdd_id, draft),), 0
    orders = facts.standing.orders
    head = [_stage_place(stages[-1], tdd_id, None)]
    # With each order complete, the draft is what holds the project.
    if state == "in_progress" and draft and all(o.complete for o in orders):
        stage = next(s for s in stages if s.label == _STAGE_OF[draft.doc_type])
        head.insert(0, _stage_place(stage, tdd_id, draft))
    busy = [o for o in orders if o.active or o.tag.kind == "you"]
    shown = [_order_place(tdd_id, o) for o in busy[:_SHOWN]]
    return (*head, *shown), len(busy) - len(shown)


def _waits(facts: Facts) -> tuple[tuple[Place, ...], int]:
    """A place for each document with open items and each order for the owner, and the count of
    the items and those orders."""
    docs = [d for d in facts.documents if d.waiting]
    orders = [o for o in (facts.standing.orders if facts.standing else ()) if o.tag.kind == "you"]
    places = [Place(f"{d.title} ({_WORDS[d.doc_type]})", document_id=d.id) for d in docs]
    places += [_order_place(_tdd_id(facts), o) for o in orders]
    return tuple(places), sum(d.waiting for d in docs) + len(orders)


def _ready(facts: Facts, open_: list[_Open]) -> Place | None:
    """The next step that only the owner can start."""
    tdd_id = _tdd_id(facts)
    for item in open_:
        if item.doc:  # the PRD is first in the chain
            no_text = item.doc.doc_type == "prd" and not item.doc.has_text
            text = "Draft the PRD" if no_text else f"Ratify the {item.words}"
            return Place(text, document_id=item.doc.id)
    for item in open_:
        if item.parent:
            on_plans_page = item.words == "integration plan"
            return Place(
                f"Start the {item.words}",
                document_id=item.parent.id,
                tdd_id=tdd_id if on_plans_page else None,
            )
    standing = facts.standing
    if standing is None:
        return Place("Build the work queue", tdd_id=tdd_id)
    if standing.out_of_date:
        return Place("Build the work queue again", tdd_id=tdd_id)
    if standing.paused:
        return Place("Resume the development", tdd_id=tdd_id)
    start = standing.start
    if start.on:
        return Place(f"Start wave {start.wave}", tdd_id=tdd_id)
    for order in standing.orders:
        if order.component == INTEGRATION and order.wave == start.wave and not order.complete:
            text = f"Build {order.work_order} by hand"
            return Place(text, tdd_id=tdd_id, work_order=order.work_order)
    return Place(start.why, tdd_id=tdd_id) if start.why else None


def _why_not(facts: Facts, state: State, open_: list[_Open], done: int, orders: int) -> str:
    if state == "stopped":
        return f"stopped at {done} of {orders} work orders" if facts.standing else "stopped"
    if done < orders:
        return f"{done} of {orders} work orders are done"
    if open_:
        return f"the {open_[0].words} is not ratified"
    if facts.standing is None:
        return "the work queue is not built"
    return "the work queue is out of date"
