"""The work queue of a TDD (docs/superpowers/specs/2026-12-06-work-queue-design.md, "The
design" and "Tests").

The documents are synthetic. The Converter (COMP-C) has the shape of the trial Converter plan:
9 work orders whose `depends_on` give 5 waves."""

from dataclasses import replace

import pytest

from meridian.application.docmodel import load_declaration
from meridian.application.docmodel.dependencies import ComponentDocs
from meridian.application.docmodel.queue import (
    Entry,
    MoveRefused,
    QueueCycle,
    Waiting,
    build_queue,
    move,
    refusal,
)

D = load_declaration()
Content = dict[str, list[dict[str, object]]]
NAMES = {"COMP-A": "Authoring", "COMP-C": "Converter", "COMP-R": "Runner", "COMP-S": "Store"}
NAMES |= {"COMP-X": "Extractor", "COMP-P": "Parser", "COMP-B": "Beta"}

#: The trial shape: work order -> its `depends_on`, in plan order (no WO-08).
CONVERTER = {
    "WO-01": [],
    "WO-02": ["WO-01"],
    "WO-03": ["WO-04"],
    "WO-04": ["WO-02"],
    "WO-05": ["WO-06"],
    "WO-06": ["WO-02"],
    "WO-07": ["WO-03", "WO-05"],
    "WO-09": ["WO-01"],
    "WO-10": ["WO-02"],
}


def contract(id: str, parties: list[str], provider: str, op: str = "op") -> dict[str, object]:
    return {
        "id": id,
        "name": id,
        "kind": "api",
        "op": "add",
        "parties": parties,
        "provider": provider,
        "description": "A.",
        "operations": [{"name": op}],
    }


def tdd(*contracts: dict[str, object]) -> Content:
    return {
        "components": [{"id": c, "name": n} for c, n in NAMES.items()],
        "contracts": list(contracts),
    }


def flow(id: str, implements: str | None = None, calls: str | None = None) -> dict[str, object]:
    return {
        "id": id,
        "name": id,
        "implements": [implements] if implements else [],
        "steps": [{"step": "s1", "calls": calls}] if calls else [],
    }


def low_level(*flows: dict[str, object]) -> Content:
    return {
        "internal-structure": [
            {"id": m, "module": m, "responsibility": "R."} for m in ("MOD-X", "MOD-Y")
        ],
        "data-model": [{"id": "ENT-Q", "entity": "Q", "fields": "F."}],
        "flows": list(flows),
    }


def plan(*orders: tuple[str, list[str], list[str]]) -> Content:
    return {
        "work-orders": [
            {"id": id, "title": f"Title {id}", "builds": builds, "depends_on": depends_on}
            for id, builds, depends_on in orders
        ]
    }


def converter(
    builds: dict[str, list[str]] | None = None, depends: dict[str, list[str]] | None = None
) -> ComponentDocs:
    depends = CONVERTER | (depends or {})
    return ComponentDocs(
        "COMP-C",
        low_level(flow("LF-C1")),
        plan(*((wo, (builds or {}).get(wo, ["LF-C1"]), d) for wo, d in depends.items())),
    )


def build(*parts: ComponentDocs, content: Content | None = None, **kw: object) -> list[Entry]:
    entries, notes = build_queue(
        D, content or tdd(), parts, {p.component: "queued" for p in parts}, NAMES, **kw
    )
    assert notes == []
    return entries


def waves(entries: list[Entry]) -> dict[str, int | None]:
    return {e.ref[1]: e.wave for e in entries}


def in_order(entries: list[Entry]) -> list[str]:
    placed = [e for e in entries if e.wave is not None]
    return [e.ref[1] for e in sorted(placed, key=lambda e: (e.wave, e.rank))]


def test_the_converter_plan_gives_its_five_waves() -> None:
    entries = build(converter())
    assert waves(entries) == {
        "WO-01": 1,
        "WO-02": 2,
        "WO-09": 2,
        "WO-04": 3,
        "WO-06": 3,
        "WO-10": 3,
        "WO-03": 4,
        "WO-05": 4,
        "WO-07": 5,
    }
    # in a wave: the plan's order
    assert in_order(entries) == [
        "WO-01", "WO-02", "WO-09", "WO-04", "WO-06", "WO-10", "WO-03", "WO-05", "WO-07",
    ]  # fmt: skip
    first = entries[0]
    assert (first.ref, first.title, first.rank, first.moved, first.waiting) == (
        ("COMP-C", "WO-01"), "Title WO-01", 1, False, None,
    )  # fmt: skip
    assert next(e for e in entries if e.ref[1] == "WO-07").needs == (
        ("COMP-C", "WO-03"), ("COMP-C", "WO-05"),
    )  # fmt: skip


def test_a_shared_module_moves_the_later_work_order_and_its_dependents() -> None:
    entries = build(
        converter(
            builds={"WO-02": ["MOD-X", "LF-C1"], "WO-09": ["MOD-X"]},
            depends={"WO-10": ["WO-09"]},
        )
    )
    found = waves(entries)
    assert (found["WO-02"], found["WO-09"], found["WO-10"]) == (2, 3, 4)
    assert (found["WO-04"], found["WO-06"], found["WO-03"], found["WO-05"]) == (3, 3, 4, 4)
    # a flow in `builds` is not a module
    assert next(e for e in entries if e.ref[1] == "WO-02").modules == ("MOD-X",)


def test_in_a_wave_the_tdd_component_order_comes_first() -> None:
    # NAMES puts COMP-A before COMP-C, so the parts' order does not decide it
    other = ComponentDocs("COMP-A", low_level(), plan(("WO-A-01", [], [])))
    assert in_order(build(converter(), other))[:2] == ["WO-A-01", "WO-01"]


def _waiting_parts() -> tuple[Content, list[ComponentDocs], dict[str, str]]:
    content = tdd(
        contract("CON-S", ["COMP-A", "COMP-S"], "COMP-S", "put"),
        contract("CON-X", ["COMP-A", "COMP-X"], "COMP-X"),
        contract("CON-A", ["COMP-R", "COMP-A"], "COMP-A", "get"),
        contract("CON-P", ["COMP-R", "COMP-P"], "COMP-P"),
    )
    parts = [
        ComponentDocs(
            "COMP-A",
            low_level(
                flow("LF-A1", implements="CON-A.get", calls="CON-S.put"),
                flow("LF-A2", calls="CON-X.op"),
            ),
            plan(
                ("WO-A-01", ["LF-A1"], []),
                ("WO-A-02", ["LF-A2"], []),
                ("WO-A-03", [], ["WO-A-01"]),
            ),
        ),
        ComponentDocs("COMP-X", low_level(), plan(("WO-X-01", [], []))),
        ComponentDocs("COMP-P", low_level(flow("LF-P1", implements="CON-P.op")), None),
        ComponentDocs(
            "COMP-R",
            low_level(flow("LF-R1", calls="CON-A.get"), flow("LF-R2", calls="CON-P.op")),
            plan(("WO-R-01", ["LF-R1"], []), ("WO-R-02", ["LF-R2"], [])),
        ),
    ]
    status = {"COMP-A": "queued", "COMP-X": "queued", "COMP-R": "queued"}
    return content, parts, status | {"COMP-S": "no-low-level", "COMP-P": "plan-not-ratified"}


def test_waiting_first_causes() -> None:
    content, parts, status = _waiting_parts()
    entries, notes = build_queue(D, content, parts, status, NAMES)
    assert notes == []
    found = {e.ref[1]: e.waiting for e in entries}
    assert found == {
        "WO-A-01": Waiting("no-low-level", "COMP-S"),
        "WO-A-02": Waiting("gap", "no flow builds CON-X.op", "COMP-X"),
        "WO-A-03": Waiting("waits-on", "COMP-A/WO-A-01"),
        "WO-X-01": None,
        "WO-R-01": Waiting("waits-on", "COMP-A/WO-A-01"),
        "WO-R-02": Waiting("plan-not-ratified", "COMP-P"),
    }
    assert waves(entries) == {
        "WO-A-01": None,
        "WO-A-02": None,
        "WO-A-03": None,
        "WO-X-01": 1,
        "WO-R-01": None,
        "WO-R-02": None,
    }
    assert next(e for e in entries if e.ref[1] == "WO-R-01").needs == (("COMP-A", "WO-A-01"),)


def test_a_cycle_refuses_the_build() -> None:
    content = tdd(
        contract("CON-A", ["COMP-A", "COMP-B"], "COMP-A"),
        contract("CON-B", ["COMP-A", "COMP-B"], "COMP-B"),
    )
    parts = [
        ComponentDocs(
            "COMP-A",
            low_level(flow("LF-A1", implements="CON-A.op", calls="CON-B.op")),
            plan(("WO-A-01", ["LF-A1"], [])),
        ),
        ComponentDocs(
            "COMP-B",
            low_level(flow("LF-B1", implements="CON-B.op", calls="CON-A.op")),
            plan(("WO-B-01", [], []), ("WO-B-02", ["LF-B1"], ["WO-B-01"])),
        ),
    ]
    with pytest.raises(QueueCycle) as raised:
        build(*parts, content=content)
    assert str(raised.value) == "Cycle: Authoring → Beta → Authoring. Fix it in the TDD."


def test_moves_and_refusals() -> None:
    entries = build(converter(builds={"WO-10": ["ENT-Q"], "WO-03": ["ENT-Q", "MOD-Y"]}))
    c = "COMP-C"

    later = move(entries, (c, "WO-09"), "later")
    moved = next(e for e in later if e.ref[1] == "WO-09")
    assert (moved.wave, moved.moved) == (3, True)
    assert in_order(later)[:6] == ["WO-01", "WO-02", "WO-04", "WO-06", "WO-09", "WO-10"]
    assert [e.rank for e in later if e.wave == 3] == [1, 2, 3, 4]
    assert [e.rank for e in later if e.wave == 2] == [1]
    back = move(later, (c, "WO-09"), "earlier")
    assert waves(back)["WO-09"] == 2

    assert refusal(entries, (c, "WO-02"), "earlier") == "WO-01 must come first"
    assert refusal(entries, (c, "WO-02"), "later") == "WO-04 needs it"
    assert refusal(entries, (c, "WO-10"), "later") == "WO-03 builds ENT-Q too"
    assert refusal(entries, (c, "WO-01"), "earlier") == "WO-01 is in the first wave"
    assert refusal(entries, (c, "WO-99"), "later") == "WO-99 is not in the queue"
    assert refusal(entries, (c, "WO-09"), "later") is None
    with pytest.raises(MoveRefused, match="^WO-04 needs it$"):
        move(entries, (c, "WO-02"), "later")

    # "Later" from the last wave makes a new wave; the only one of the last wave is refused
    assert refusal(entries, (c, "WO-07"), "later") == "WO-07 is already last"
    two = ComponentDocs(
        c, low_level(), plan(("WO-01", [], []), ("WO-02", [], ["WO-01"]), ("WO-03", [], ["WO-01"]))
    )
    assert waves(move(build(two), (c, "WO-03"), "later")) == {"WO-01": 1, "WO-02": 2, "WO-03": 3}

    content, parts, status = _waiting_parts()
    waiting, _ = build_queue(D, content, parts, status, NAMES)
    assert refusal(waiting, ("COMP-A", "WO-A-01"), "later") == "A waiting work order cannot move"


def test_rebuild_keeps_a_valid_move_and_returns_an_impossible_one() -> None:
    c = "COMP-C"
    previous = move(move(build(converter()), (c, "WO-09"), "later"), (c, "WO-09"), "later")
    assert waves(previous)["WO-09"] == 4

    again = build(converter(), previous=previous)
    kept = next(e for e in again if e.ref[1] == "WO-09")
    assert (kept.wave, kept.moved) == (4, True)
    assert in_order(again)[-4:] == ["WO-03", "WO-05", "WO-09", "WO-07"]

    # WO-03 now needs WO-09, WO-11 is new and WO-10 is gone
    changed = converter(depends={"WO-03": ["WO-04", "WO-09"], "WO-11": ["WO-07"]})
    assert changed.plan is not None
    changed = replace(
        changed,
        plan={"work-orders": [o for o in changed.plan["work-orders"] if o["id"] != "WO-10"]},
    )
    entries, notes = build_queue(D, tdd(), [changed], {c: "queued"}, NAMES, previous)
    assert notes == ["WO-09 went back to wave 2: WO-03 needs it"]
    back = next(e for e in entries if e.ref[1] == "WO-09")
    assert (back.wave, back.moved) == (2, False)
    assert waves(entries)["WO-11"] == 6
    assert "WO-10" not in waves(entries)


def test_ranks_come_from_the_queue_order_not_the_list_order() -> None:
    entries = build(converter())
    assert [e.order for e in entries] == list(range(len(entries)))
    # as the store gives them back: by wave, then rank
    stored = sorted(entries, key=lambda e: (e.wave or 0, e.rank))
    later = move(stored, ("COMP-C", "WO-09"), "later")
    assert later == move(entries, ("COMP-C", "WO-09"), "later")
    assert later == move(list(reversed(entries)), ("COMP-C", "WO-09"), "later")
    assert [e.ref[1] for e in later if e.wave == 3] == ["WO-04", "WO-06", "WO-09", "WO-10"]


def test_a_moved_work_order_that_waits_now_gets_a_note() -> None:
    content = tdd(contract("CON-S", ["COMP-C", "COMP-S"], "COMP-S", "put"))
    c = "COMP-C"
    previous = move(build(converter(), content=content), (c, "WO-09"), "later")
    changed = replace(
        converter(builds={"WO-09": ["LF-C2"]}),
        low_level=low_level(flow("LF-C1"), flow("LF-C2", calls="CON-S.put")),
    )
    status = {c: "queued", "COMP-S": "no-low-level"}
    entries, notes = build_queue(D, content, [changed], status, NAMES, previous)
    assert notes == ["WO-09 waits now: Store has no low-level TDD"]
    assert waves(entries)["WO-09"] is None


def test_waves_have_no_gap_after_a_move_or_a_build() -> None:
    c = "COMP-C"
    small = ComponentDocs(
        c, low_level(), plan(("WO-01", [], []), ("WO-02", [], []), ("WO-03", [], ["WO-01"]))
    )
    entries = build(small)
    for wo in ("WO-02", "WO-03", "WO-02"):  # the last one leaves wave 2 empty
        entries = move(entries, (c, wo), "later")
    assert waves(entries) == {"WO-01": 1, "WO-02": 2, "WO-03": 2}

    chain = [("WO-01", [], []), ("WO-02", [], ["WO-01"]), ("WO-04", [], [])]
    previous = build(
        ComponentDocs(c, low_level(), plan(*chain[:2], ("WO-03", [], ["WO-02"]), chain[2]))
    )
    for _ in range(3):
        previous = move(previous, (c, "WO-04"), "later")
    assert waves(previous)["WO-04"] == 4
    # WO-03 is gone, so wave 3 would be empty
    entries = build(ComponentDocs(c, low_level(), plan(*chain)), previous=previous)
    assert waves(entries) == {"WO-01": 1, "WO-02": 2, "WO-04": 3}
    assert next(e for e in entries if e.ref[1] == "WO-04").moved


def test_a_cycle_inside_one_plan_names_the_work_orders() -> None:
    cyclic = ComponentDocs(
        "COMP-C", low_level(), plan(("WO-01", [], ["WO-02"]), ("WO-02", [], ["WO-01"]))
    )
    with pytest.raises(QueueCycle) as raised:
        build(cyclic)
    assert str(raised.value) == "Cycle: WO-01 → WO-02 → WO-01. Fix it in the plan."


def test_a_gap_names_the_component_that_must_build_the_flow() -> None:
    """The provider, so the link opens the document where the flow is missing; "" when the TDD
    does not name it (three parties and no flow that builds the operation)."""
    unknown = contract("CON-U", ["COMP-A", "COMP-S", "COMP-X"], "")
    del unknown["provider"]
    caller = ComponentDocs(
        "COMP-A", low_level(flow("LF-A1", calls="CON-U.op")), plan(("WO-A-01", ["LF-A1"], []))
    )
    entries, _ = build_queue(D, tdd(unknown), [caller], {"COMP-A": "queued"}, NAMES)
    assert entries[0].waiting == Waiting("gap", "no flow builds CON-U.op: provider not known")
    # a queue stored before the provider was kept still reads
    assert Waiting(kind="gap", subject="no flow builds CON-U.op").component == ""


def test_an_undone_move_is_not_moved() -> None:
    c = "COMP-C"
    entries = build(converter())
    undone = move(move(entries, (c, "WO-09"), "later"), (c, "WO-09"), "earlier")
    assert undone == entries
    assert build(converter(), previous=undone) == entries


def test_a_moved_work_order_back_in_its_computed_wave_goes_back_with_a_note() -> None:
    """A stored move whose wave is its computed wave again (a queue moved before undo cleared
    the tag, or "Later" into a wave that then closed up) is no longer a move."""
    c = "COMP-C"
    entries = build(converter())
    stored = [replace(e, moved=True) if e.ref[1] == "WO-09" else e for e in entries]
    again, notes = build_queue(D, tdd(), [converter()], {c: "queued"}, NAMES, stored)
    assert notes == ["WO-09 went back to wave 2: the plans put it there"]
    assert again == entries


def test_a_moved_work_order_whose_provider_lost_its_ratification_gets_a_note() -> None:
    content = tdd(contract("CON-S", ["COMP-C", "COMP-S"], "COMP-S", "put"))
    c = "COMP-C"
    previous = move(build(converter(), content=content), (c, "WO-09"), "later")
    changed = replace(
        converter(builds={"WO-09": ["LF-C2"]}),
        low_level=low_level(flow("LF-C1"), flow("LF-C2", calls="CON-S.put")),
    )
    status = {c: "queued", "COMP-S": "low-level-not-ratified"}
    _, notes = build_queue(D, content, [changed], status, NAMES, previous)
    assert notes == ["WO-09 waits now: the low-level TDD of Store is not ratified"]


#: The work orders of an integration plan (integration plan spec, "The work queue").
I = "integration"


def integration(*orders: tuple[str, list[str], list[str]]) -> Content:
    return {
        "integration-work-orders": [
            {"id": id, "title": f"Title {id}", "goal": "G.", "proof": ["SYS-T-01"],
             "waits": waits, "depends_on": depends_on}
            for id, waits, depends_on in orders
        ]
    }  # fmt: skip


def test_an_integration_work_order_comes_after_its_last_wait() -> None:
    entries = build(
        converter(),
        integration=integration(
            ("IWO-T-01", ["WO-01", "WO-04"], []),
            ("IWO-T-02", ["WO-01"], ["IWO-T-01"]),
            ("IWO-T-03", ["WO-01"], []),
        ),
    )
    assert {k: w for k, w in waves(entries).items() if k.startswith("IWO")} == {
        "IWO-T-01": 4,
        "IWO-T-02": 5,
        "IWO-T-03": 2,
    }
    # after the component work orders in a wave
    assert in_order(entries)[1:4] == ["WO-02", "WO-09", "IWO-T-03"]
    first = next(e for e in entries if e.ref == (I, "IWO-T-01"))
    assert (first.title, first.needs, first.modules, first.waiting) == (
        "Title IWO-T-01", (("COMP-C", "WO-01"), ("COMP-C", "WO-04")), (), None,
    )  # fmt: skip
    assert next(e for e in entries if e.ref == (I, "IWO-T-02")).needs == (
        ("COMP-C", "WO-01"), (I, "IWO-T-01"),
    )  # fmt: skip
    # it builds no module: the move rules are the needs only
    assert refusal(entries, (I, "IWO-T-01"), "earlier") == "WO-04 must come first"
    assert refusal(entries, (I, "IWO-T-01"), "later") == "IWO-T-02 needs it"


def test_a_moved_integration_work_order_goes_back_on_rebuild() -> None:
    """A move by hand of an integration work order is kept by a rebuild while the move rules
    allow it; a change of its waits that breaks the move sends it back, with a note."""
    first = integration(("IWO-T-01", ["WO-01"], []))
    previous = move(build(converter(), integration=first), (I, "IWO-T-01"), "later")
    assert waves(previous)["IWO-T-01"] == 3

    kept = next(
        e for e in build(converter(), integration=first, previous=previous) if e.ref[0] == I
    )
    assert (kept.wave, kept.moved) == (3, True)

    # it waits for WO-03 now, which is in wave 4
    later = integration(("IWO-T-01", ["WO-03"], []))
    entries, notes = build_queue(
        D, tdd(), [converter()], {"COMP-C": "queued"}, NAMES, previous, integration=later
    )
    assert notes == ["IWO-T-01 went back to wave 5: WO-03 must come first"]
    back = next(e for e in entries if e.ref == (I, "IWO-T-01"))
    assert (back.wave, back.moved) == (5, False)


def test_it_waits_when_a_wait_waits() -> None:
    content, parts, status = _waiting_parts()
    plan_ = integration(("IWO-T-01", ["WO-X-01", "WO-A-03"], []), ("IWO-T-02", [], ["IWO-T-01"]))
    entries, _ = build_queue(D, content, parts, status, NAMES, integration=plan_)
    found = {e.ref[1]: (e.wave, e.waiting) for e in entries if e.ref[0] == I}
    assert found == {
        "IWO-T-01": (None, Waiting("waits-on", "COMP-A/WO-A-03")),
        "IWO-T-02": (None, Waiting("waits-on", f"{I}/IWO-T-01")),
    }


def test_it_waits_when_a_wait_is_not_in_the_queue() -> None:
    """Review Focus 3: the Parser's plan is not ratified; the Extractor's plan is queued but
    has no WO-X-09 now. The component of a wait that no plan holds comes from its prefix."""
    content, parts, status = _waiting_parts()
    plan_ = integration(("IWO-T-01", ["WO-X-01", "WO-P-01"], []), ("IWO-T-02", ["WO-X-09"], []))
    previous = [
        Entry((I, wo), "T", 2, 1, n, True, None, (), ()) for n, wo in enumerate(("IWO-T-01", "IWO-T-02"))
    ]  # fmt: skip
    prefixes = {"P": "COMP-P", "X": "COMP-X"}
    entries, notes = build_queue(
        D, content, parts, status, NAMES, previous, integration=plan_, prefixes=prefixes
    )
    found = {e.ref[1]: (e.wave, e.waiting) for e in entries if e.ref[0] == I}
    assert found == {
        "IWO-T-01": (None, Waiting("wait-not-queued", "WO-P-01", "COMP-P")),
        "IWO-T-02": (None, Waiting("wait-not-queued", "WO-X-09", "COMP-X")),
    }
    assert next(e for e in entries if e.ref == (I, "IWO-T-01")).needs == (("COMP-X", "WO-X-01"),)
    not_queued = "IWO-T-0{} waits now: it waits for {} of the {}, which is not in the queue ({})"
    assert notes == [
        not_queued.format(1, "WO-P-01", "Parser", "the plan is not ratified"),
        not_queued.format(2, "WO-X-09", "Extractor", "the plan has no such work order now"),
    ]


def tiered(**orders: dict[str, object]) -> ComponentDocs:
    """The Converter with the given fields on its work orders (`WO_01={"tier": ...}`)."""
    part = converter()
    assert part.plan is not None
    more = {k.replace("_", "-"): v for k, v in orders.items()}
    return replace(
        part, plan={"work-orders": [o | more.get(o["id"], {}) for o in part.plan["work-orders"]]}
    )


def tiers(entries: list[Entry]) -> dict[str, tuple[str | None, str | None, bool]]:
    return {e.ref[1]: (e.tier, e.tier_reason, e.tier_set) for e in entries}


def test_an_entry_has_the_tier_and_the_reason_of_the_plan() -> None:
    entries = build(
        tiered(
            WO_01={"tier": "complex", "tier_reason": "Two writers."},
            WO_02={"tier": "small"},
            WO_03={"tier": "huge", "tier_reason": "Big."},
            WO_04={"tier_reason": "No tier."},
            WO_05={"tier": ["small"], "tier_reason": "A list."},
        ),
        integration=integration(("IWO-T-01", ["WO-01"], [])),
    )
    found = tiers(entries)
    assert found["WO-01"] == ("complex", "Two writers.", False)
    assert found["WO-02"] == ("small", None, False)
    # no tier, or a value that is not a tier
    for wo in ("WO-03", "WO-04", "WO-05", "WO-06"):
        assert found[wo] == ("standard", None, False)
    assert found["IWO-T-01"] == (None, None, False)


def test_a_rebuild_keeps_the_owners_tier_until_the_plan_gives_the_same() -> None:
    def rebuilt(tier: str) -> list[Entry]:
        return build(tiered(WO_09={"tier": tier, "tier_reason": "The plan."}), previous=previous)

    previous = [
        replace(e, tier="complex", tier_reason=None, tier_set=True) if e.ref[1] == "WO-09" else e
        for e in build(tiered(WO_01={"tier": "complex", "tier_reason": "Old."}))
    ]
    # the plan's new reason does not contradict the owner's tier
    kept = rebuilt("small")
    assert tiers(kept)["WO-09"] == ("complex", None, True)
    assert [(e.wave, e.rank, e.moved) for e in kept] == [
        (e.wave, e.rank, e.moved) for e in previous
    ]
    assert tiers(rebuilt("complex"))["WO-09"] == ("complex", "The plan.", False)
    # a tier that the owner did not set follows the plan
    assert tiers(rebuilt("small"))["WO-01"] == ("standard", None, False)


def test_a_move_keeps_the_tiers() -> None:
    entries = build(tiered(WO_01={"tier": "small", "tier_reason": "One more refusal."}))
    entries = [
        replace(e, tier="complex", tier_set=True) if e.ref[1] == "WO-09" else e for e in entries
    ]
    assert tiers(move(entries, ("COMP-C", "WO-09"), "later")) == tiers(entries)
