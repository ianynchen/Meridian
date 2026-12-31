"""The next step of a project that only the owner can start. Pure."""

from functools import partial
from typing import Literal
from uuid import UUID

from meridian.application.development.standing import OrderStanding, Standing, StartView
from meridian.application.docmodel.placement import Step
from meridian.application.docmodel.queue import INTEGRATION
from meridian.application.projects.facts import Open, Place

_step = partial(Place, kind="step")


def ready(standing: Standing | None, open_: list[Open], tdd_id: UUID | None) -> Place | None:
    """`open_`: the documents of the chain that are a draft or are not there."""
    for item in open_:
        if item.doc:  # an empty draft is the parent link only: it cannot be ratified
            verb = "Ratify" if item.doc.has_text else "Draft"
            return _step(f"{verb} the {item.words}", document_id=item.doc.id)
    for item in open_:
        if item.parent:
            on_plans_page = item.doc_type == "integration-plan"
            return _step(
                f"Start the {item.words}",
                document_id=item.parent.id,
                tdd_id=tdd_id if on_plans_page else None,
            )
    if standing is None:
        return _step("Build the work queue", tdd_id=tdd_id)
    if standing.out_of_date:
        return _step("Build the work queue again", tdd_id=tdd_id)
    if standing.paused:
        return _step("Resume the development", tdd_id=tdd_id)
    if held := holding_start(standing):
        if held.state != "red":  # Meridian still works on it
            return None
        return _step(f"Repair {held.branch}: {held.repo} does not start", tdd_id=tdd_id)
    if any(o.moving and not o.complete for o in standing.orders):
        return None
    start = standing.start
    if start.on:
        return _step(f"Start wave {start.wave}", tdd_id=tdd_id)
    if start.wave is None:  # nothing to start: what is built by hand, then an order in no wave
        for order in standing.orders:
            if order.wave is not None and _for_owner(order):
                return _by_hand(order, tdd_id)
        stuck = next((o for o in standing.orders if not o.complete), None)
        if stuck is None:
            return None
        text = f"{stuck.work_order} waits: {stuck.waits}"
        return Place(text, tdd_id=tdd_id, work_order=stuck.work_order, kind="reason")
    wave = [o for o in standing.orders if o.wave == start.wave and not o.complete]
    for order in wave:
        if order.closed:  # it is not started again: the wave waits for its ticket
            text = f"Close the ticket of {order.work_order}"
            return _step(text, tdd_id=tdd_id, work_order=order.work_order)
    # With an order that an agent can still start, `why` is what the owner removes first (a check
    # command, a repo, a ticket). Without one it only tells how the wave stands.
    if start.why and any(o.unstarted and not _for_owner(o) for o in wave):
        kind: Literal["step", "reason"] = "step" if isinstance(start.why, Step) else "reason"
        return Place(start.why, tdd_id=tdd_id, kind=kind)
    return next((_by_hand(o, tdd_id) for o in wave if _for_owner(o)), None)


def holding_start(standing: Standing) -> StartView | None:
    """The start check that keeps the project from done; a red one first: the owner acts on it."""
    held = [s for s in standing.starts if s.state not in ("passed", "skipped")]
    return next((s for s in held if s.state == "red"), held[0] if held else None)


def _for_owner(order: OrderStanding) -> bool:
    """An integration work order that the owner builds: it has no repo and no run."""
    no_repo = order.component == INTEGRATION and order.repo is None
    return no_repo and order.unstarted and not order.complete


def _by_hand(order: OrderStanding, tdd_id: UUID | None) -> Place:
    text = f"Build {order.work_order} by hand"
    return _step(text, tdd_id=tdd_id, work_order=order.work_order)
