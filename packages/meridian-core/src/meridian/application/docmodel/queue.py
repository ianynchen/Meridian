"""The work queue of a TDD (docs/superpowers/specs/2026-12-06-work-queue-design.md): the work
orders of the queued plans in waves (what can run at the same time), or waiting with a reason.
Pure: the caller reads the documents and stores the result.

The needs of a work order are its `depends_on` and `work_order_needs` (dependencies.py). It
waits on the first cause: a need on a component that is not queued, a gap, or a need on a
waiting work order. Else its wave is 1 + the highest wave of its needs; two work orders of one
component in one wave that build the same module or data entity (an item of a section that a
plan's `builds` targets and whose item has no ref field: Internal Structure, Data Model) cannot
run at the same time, so the later one in plan order moves one wave down with its dependents.
Each entry has a fixed `order`: its place in the whole queue (the TDD's component order, then
plan order). `rank` is its place in its wave by `order`, whatever the order of the list given
to `move`. Wave numbers have no gap after a build or a move.

The ratified integration plan's work orders (integration plan spec, "The work queue") are
entries of the component `integration`, after the component work orders in a wave. Their needs
are their `waits` (component work orders) and `depends_on`; they build no module. One waits on
a waiting need, or on a wait that is not in the queue (`wait-not-queued`).

The tier of a component work order comes from its plan; the owner can set another one, and a
rebuild keeps it. It never changes a wave, a rank or `moved`.
"""

from collections import Counter
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, replace
from typing import Literal, get_args

from meridian.application.docmodel.dependencies import (
    ComponentDocs,
    Content,
    Need,
    find_cycles,
    work_order_needs,
)
from meridian.application.docmodel.integration import integration_work_order_section
from meridian.application.docmodel.work_orders import Item, refs, with_ids, work_order_section
from meridian.domain.docmodel import Declaration, DocumentType

#: A work order in the queue: (component id, work order id).
WoRef = tuple[str, str]
Status = Literal["queued", "no-low-level", "low-level-not-ratified", "no-plan", "plan-not-ratified"]
Direction = Literal["earlier", "later"]
Tier = Literal["small", "standard", "complex"]
TIERS: tuple[Tier, ...] = get_args(Tier)
#: The stored component of an integration work order (not a `COMP-` id, so it cannot clash).
INTEGRATION = "integration"


@dataclass(frozen=True)
class Waiting:
    """Why a work order waits: the component (`no-low-level`, `low-level-not-ratified`,
    `no-plan`, `plan-not-ratified`), the gap text (`gap`) or `component/WO` of the waiting work
    order it needs (`waits-on`), or the wait of an integration work order that is not in the
    queue (`wait-not-queued`). For a gap, `component` is the provider that must build the
    flow ("" when it is not known; the default reads a queue stored without it); for
    `wait-not-queued`, the wait's component."""

    kind: Literal[
        "no-low-level",
        "low-level-not-ratified",
        "no-plan",
        "plan-not-ratified",
        "gap",
        "waits-on",
        "wait-not-queued",
    ]
    subject: str
    component: str = ""


@dataclass(frozen=True)
class Entry:
    """One work order of the queue: in `wave` (None when `waiting`), at `rank` in it; `order`
    is its place in the whole queue, set at the build. `tier` is None for an integration work
    order; `tier_reason` is the plan's, None when the owner set the tier (`tier_set`)."""

    ref: WoRef
    title: str
    wave: int | None
    rank: int
    order: int
    moved: bool
    waiting: Waiting | None
    needs: tuple[WoRef, ...]
    modules: tuple[str, ...]
    tier: Tier | None = None
    tier_reason: str | None = None
    tier_set: bool = False


class QueueCycle(Exception):
    """The needs of the work orders hold a cycle; the message is the cycle text."""


class MoveRefused(Exception):
    """A move or a change of the tier breaks a rule; the message is the refusal text."""


def tier_of(item: Item, owner: Tier | None) -> tuple[Tier, str | None, bool]:
    """`tier`, `tier_reason` and `tier_set` of the component work order `item` when the owner
    chose `owner` (None: no choice). A choice that equals the plan's tier is no choice. A plan
    with no tier, or a value that is not a tier, gives `standard` with no reason."""
    given = next((t for t in TIERS if t == item.get("tier")), None)
    if owner is not None and owner != (given or "standard"):
        return owner, None, True
    reason = item.get("tier_reason") if given else None
    return given or "standard", str(reason) if reason else None, False


def build_queue(
    declaration: Declaration,
    tdd: Content,
    parts: Sequence[ComponentDocs],
    status: Mapping[str, Status],
    names: Mapping[str, str],
    previous: Sequence[Entry] = (),
    integration: Content | None = None,
    prefixes: Mapping[str, str] | None = None,
) -> tuple[list[Entry], list[str]]:
    """The queue of the plans of the `queued` components of `parts` and of the ratified
    `integration` plan, and the rebuild notes: a work order moved by hand in `previous` keeps
    its wave when the move rules still allow it, else takes its computed wave with a note; a
    tier that the owner set in `previous` stays.
    `names` (component id -> name) is in the TDD's order; `prefixes` (low-level TDD prefix ->
    component) gives the component of a wait that no plan in `parts` holds. Raises
    `QueueCycle`."""
    order = {c: n for n, c in enumerate(names)}
    queued = sorted(
        (p for p in parts if status.get(p.component) == "queued" and p.plan is not None),
        key=lambda p: (order.get(p.component, len(order)), p.component),
    )
    plan_type = next(t for t in declaration.document_types if work_order_section(t) is not None)
    section = work_order_section(plan_type)
    assert section is not None
    module_sections = _module_sections(declaration, plan_type)
    items = {
        (part.component, wo_id): item
        for part in queued
        for wo_id, item in with_ids((part.plan or {}).get(section.id, ())).items()
    }
    integration_items = _integration_items(declaration, integration)
    items |= {(INTEGRATION, wo_id): item for wo_id, item in integration_items.items()}
    needs: dict[WoRef, tuple[WoRef, ...]] = {}
    direct: dict[WoRef, Waiting | None] = {}
    modules: dict[WoRef, tuple[str, ...]] = {}
    for part in queued:
        found = work_order_needs(declaration, tdd, parts, part.component)
        own = {
            item_id
            for s in module_sections
            for item_id in with_ids((part.low_level or {}).get(s, ()))
        }
        for ref in (r for r in items if r[0] == part.component):
            item, wo_needs = items[ref], found.get(ref[1], ())
            deps = [(part.component, d) for d in refs(item, "depends_on") if d != ref[1]]
            cross = [(n.component, o) for n in wo_needs for o in n.work_orders]
            needs[ref] = tuple(r for r in dict.fromkeys([*deps, *cross]) if r in items)
            direct[ref] = next(filter(None, (_cause(n, status) for n in wo_needs)), None)
            modules[ref] = tuple(b for b in refs(item, "builds") if b in own)
    owner = {
        wo_id: part.component
        for part in parts
        for wo_id in with_ids((part.plan or {}).get(section.id, ()))
    }
    for wo_id, item in integration_items.items():
        ref = (INTEGRATION, wo_id)
        # the id's middle part is the prefix of its low-level TDD: WO-PRI4-02 -> PRI4
        waits = [
            (owner.get(w) or (prefixes or {}).get(w.partition("-")[2].rpartition("-")[0], ""), w)
            for w in refs(item, "waits")
        ]
        deps = [(INTEGRATION, d) for d in refs(item, "depends_on") if d != wo_id]
        needs[ref] = tuple(r for r in dict.fromkeys([*waits, *deps]) if r in items)
        direct[ref] = next(
            (Waiting("wait-not-queued", w, c) for c, w in waits if (c, w) not in items), None
        )
        modules[ref] = ()
    if cycles := find_cycles((ref, n) for ref, its in needs.items() for n in its):
        raise QueueCycle(_cycle_text(cycles[0], names))
    waiting: dict[WoRef, Waiting | None] = {}
    level = _levels(needs, {})
    for ref in sorted(needs, key=level.__getitem__):
        waiting[ref] = direct[ref] or next(
            (Waiting("waits-on", "/".join(n)) for n in needs[ref] if waiting[n]), None
        )
    computed = _waves({r: n for r, n in needs.items() if not waiting[r]}, modules)
    kept = {e.ref: e.wave for e in previous if e.moved and e.wave is not None}
    # a move back in its computed wave is no longer a move
    back = {r: "the plans put it there" for r, w in kept.items() if computed.get(r) == w}
    notes = [
        f"{ref[1]} waits now: {waiting_text(w, names, status)}"
        for ref in items
        if ref in kept and (w := waiting[ref]) is not None
    ]
    chosen = {e.ref: e.tier for e in previous if e.tier_set}
    tiers = {r: tier_of(i, chosen.get(r)) for r, i in items.items() if r[0] != INTEGRATION}
    entries = [
        Entry(
            ref=ref,
            title=str(items[ref].get("title", "")),
            wave=kept[ref] if ref in kept and ref in computed else computed.get(ref),
            rank=0,  # set by `_settled` at the end
            order=n,
            moved=ref in kept and ref in computed and ref not in back,
            waiting=waiting[ref],
            needs=needs[ref],
            modules=modules[ref],
            tier=tier,
            tier_reason=reason,
            tier_set=by_owner,
        )
        for n, ref in enumerate(items)
        for tier, reason, by_owner in [tiers.get(ref, (None, None, False))]
    ]
    # a move that is no longer allowed goes back; that can make another one not allowed
    while bad := [(e, why) for e in entries if e.moved and (why := _blocker(entries, e, e.wave))]:
        back |= {e.ref: why for e, why in bad}
        entries = [
            replace(e, wave=computed[e.ref], moved=False) if e.ref in back else e for e in entries
        ]
    entries = _settled(entries)
    final = {e.ref: e.wave for e in entries}
    notes += [f"{ref[1]} went back to wave {final[ref]}: {why}" for ref, why in back.items()]
    return entries, notes


def refusal(entries: Sequence[Entry], ref: WoRef, direction: Direction) -> str | None:
    """Why the work order `ref` cannot move one wave `direction`, or None when it can."""
    entry = next((e for e in entries if e.ref == ref), None)
    if entry is None:
        return f"{ref[1]} is not in the queue"
    if entry.wave is None:
        return "A waiting work order cannot move"
    if direction == "earlier" and entry.wave == 1:
        return f"{ref[1]} is in the first wave"
    in_wave = [e for e in entries if e.wave == entry.wave]
    last = max(e.wave for e in entries if e.wave is not None)
    if direction == "later" and entry.wave == last and len(in_wave) == 1:
        return f"{ref[1]} is already last"  # a new wave alone closes up to the same number
    return _blocker(entries, entry, entry.wave + (1 if direction == "later" else -1))


def move(entries: Sequence[Entry], ref: WoRef, direction: Direction) -> list[Entry]:
    """`entries` with `ref` one wave `direction` and marked moved. Raises `MoveRefused`."""
    if (why := refusal(entries, ref, direction)) is not None:
        raise MoveRefused(why)
    step = 1 if direction == "later" else -1
    # the computed waves are taken in queue order, as the build takes them
    placed = sorted((e for e in entries if e.wave is not None), key=lambda e: e.order)
    computed = _waves({e.ref: e.needs for e in placed}, {e.ref: e.modules for e in placed})
    moved = _settled(
        [
            replace(e, wave=e.wave + step, moved=True) if e.ref == ref and e.wave else e
            for e in entries
        ]
    )
    # an entry back in its computed wave (an undo) is not moved
    return [replace(e, moved=e.moved and e.wave != computed.get(e.ref)) for e in moved]


def _cause(need: Need, status: Mapping[str, Status]) -> Waiting | None:
    kind = status.get(need.component)
    if kind is not None and kind != "queued":
        return Waiting(kind, need.component)
    if need.gap is None:
        return None
    if not need.component:  # the operation, for the owner to set its provider in the TDD
        return Waiting("gap", f"no flow builds {', '.join(need.operations)}: provider not known")
    return Waiting("gap", need.gap, need.component)


def _integration_items(declaration: Declaration, integration: Content | None) -> dict[str, Item]:
    """The integration work orders of `integration` by id; `{}` for None."""
    section = next(
        filter(None, map(integration_work_order_section, declaration.document_types)), None
    )
    if integration is None or section is None:
        return {}
    return with_ids(integration.get(section.id, ()))


def _module_sections(declaration: Declaration, plan_type: DocumentType) -> set[str]:
    """The sections that `builds` targets whose item has no ref field (modules, entities)."""
    section = work_order_section(plan_type)
    assert section is not None and section.item is not None
    builds = next(f for f in section.item.fields if f.name == "builds")
    found = set()
    for target in builds.targets:
        ancestor, section_id, _ = plan_type.ref_target(target)
        if ancestor is None:
            continue
        item = declaration.document_type(ancestor).section(section_id).item
        if item is not None and all(f.type != "ref" for f in item.fields):
            found.add(section_id)
    return found


def _levels(needs: Mapping[WoRef, Sequence[WoRef]], floor: Mapping[WoRef, int]) -> dict[WoRef, int]:
    """Each work order -> 1 + the highest level of its needs, at least its `floor`."""
    found: dict[WoRef, int] = {}
    while todo := [r for r in needs if r not in found and set(needs[r]) <= found.keys()]:
        for r in todo:
            found[r] = max(floor.get(r, 1), 1 + max((found[n] for n in needs[r]), default=0))
    return found


def _waves(
    needs: Mapping[WoRef, Sequence[WoRef]], modules: Mapping[WoRef, Sequence[str]]
) -> dict[WoRef, int]:
    """The waves, with the later of two same-component work orders that build the same module
    in one wave moved one wave down (its dependents follow), lowest wave first, until none."""
    refs_ = list(needs)
    pairs = [
        (a, b)
        for i, a in enumerate(refs_)
        for b in refs_[i + 1 :]
        if a[0] == b[0] and set(modules[a]) & set(modules[b])
    ]
    floor: dict[WoRef, int] = {}
    while True:
        wave = _levels(needs, floor)
        clashes = [(wave[a], b) for a, b in pairs if wave[a] == wave[b]]
        if not clashes:
            return wave
        at, later = min(clashes, key=lambda c: c[0])
        floor[later] = at + 1


def _blocker(entries: Sequence[Entry], entry: Entry, target: int | None) -> str | None:
    """The first move rule that `entry` in wave `target` breaks, as its refusal text."""
    if target is None:
        return None
    waves = {e.ref: e.wave for e in entries}
    for n in entry.needs:
        if (w := waves.get(n)) is not None and w >= target:
            return f"{n[1]} must come first"
    for e in entries:
        if entry.ref in e.needs and e.wave is not None and e.wave <= target:
            return f"{e.ref[1]} needs it"
    for e in entries:
        same = e.ref != entry.ref and e.ref[0] == entry.ref[0] and e.wave == target
        if same and (shared := [m for m in entry.modules if m in e.modules]):
            return f"{e.ref[1]} builds {shared[0]} too"
    return None


def _settled(entries: Sequence[Entry]) -> list[Entry]:
    """`entries` by `order`, the waves numbered 1.. with no gap, and `rank` = the place in the
    wave (or among the waiting) by `order`."""
    used = sorted({e.wave for e in entries if e.wave is not None})
    number = {w: n for n, w in enumerate(used, 1)}
    seen: Counter[int | None] = Counter()
    found = []
    for e in sorted(entries, key=lambda e: e.order):
        wave = None if e.wave is None else number[e.wave]
        seen[wave] += 1
        found.append(replace(e, wave=wave, rank=seen[wave]))
    return found


def not_queued_text(waiting: Waiting, names: Mapping[str, str], status: Mapping[str, str]) -> str:
    """The wait of a `wait-not-queued` in words: "<WO> of the <component>, which is not in the
    queue (<why>)"."""
    kind = status.get(waiting.component)
    why = (
        "the TDD has no such component now"
        if kind is None
        else "the plan has no such work order now"
        if kind == "queued"
        else "the plan is not ratified"
    )
    return (
        f"{waiting.subject} of the {names.get(waiting.component, waiting.component)},"
        f" which is not in the queue ({why})"
    )


def waiting_text(waiting: Waiting, names: Mapping[str, str], status: Mapping[str, str]) -> str:
    """The reason of `waiting` in words."""
    name = names.get(waiting.subject, waiting.subject)
    if waiting.kind == "wait-not-queued":
        return f"it waits for {not_queued_text(waiting, names, status)}"
    if waiting.kind == "no-low-level":
        return f"{name} has no low-level TDD"
    if waiting.kind == "low-level-not-ratified":
        return f"the low-level TDD of {name} is not ratified"
    if waiting.kind == "no-plan":
        return f"{name} has no plan"
    if waiting.kind == "plan-not-ratified":
        return f"the plan of {name} is not ratified"
    if waiting.kind == "waits-on":
        return f"it needs {waiting.subject.partition('/')[2]}, which waits"
    if not waiting.component:
        return waiting.subject
    return f"{waiting.subject} in {names.get(waiting.component, waiting.component)}"


def _cycle_text(cycle: Sequence[WoRef], names: Mapping[str, str]) -> str:
    """`Cycle: A → B → A. Fix it in the TDD.`, a component named once for each run of it; a
    cycle inside one plan names its work orders and says `Fix it in the plan.`"""
    comps = [c for c, _ in cycle]
    if len(set(comps)) == 1:
        return f"Cycle: {' → '.join(wo for _, wo in (*cycle, cycle[0]))}. Fix it in the plan."
    path = [c for i, c in enumerate(comps) if c != comps[i - 1]] or comps[:1]
    return f"Cycle: {' → '.join(names.get(c, c) for c in (*path, path[0]))}. Fix it in the TDD."
