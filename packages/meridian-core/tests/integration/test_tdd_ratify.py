"""A TDD against all its ratified ancestors (TDD slice 3, Task 3): the chain PRD -> FRD -> TDD,
the gate and Ratify over the v9 rules, and the generic coverage list."""

from uuid import UUID

import pytest
from test_frd import accept_all, change, extract, latest, prd, reviewed

from meridian.adapters.store import MeridianStore
from meridian.application.authoring import (
    AuthoringService,
    BlockEdit,
    ChecksFailed,
    RatificationRefused,
)
from meridian.application.docmodel import load_declaration
from meridian.application.identity import agent, operator

REQS = ["REQ-ACME-001", "REQ-ACME-002"]
CRITERIA = ["AC-ACME-001.1", "AC-ACME-002.1"]  # the acceptance criteria of `chain`
PRD_NFRS = ["NFR-ACME-001", "NFR-ACME-002"]


@pytest.fixture
def service(meridian_store: MeridianStore) -> AuthoringService:
    return AuthoringService(meridian_store, load_declaration())


async def add(service: AuthoringService, store: MeridianStore, doc_id: UUID, section: str,
              item: dict[str, object]) -> None:  # fmt: skip
    seq = (await store.latest_revision(doc_id)).seq  # type: ignore[union-attr]
    await service.add_item(doc_id, section, item, base_seq=seq, actor=operator())


async def add_cross_cutting(service: AuthoringService, store: MeridianStore, doc_id: UUID) -> None:
    """One entry for each quality area, as a complete TDD needs."""
    for area in load_declaration().quality_areas:
        await add(service, store, doc_id, "cross-cutting-concerns",
                  {"area": area.id, "entry": "Not affected: test fixture"})  # fmt: skip


async def ratify(service: AuthoringService, store: MeridianStore, doc_id: UUID) -> None:
    await reviewed(service, doc_id)
    seq = (await store.latest_revision(doc_id)).seq  # type: ignore[union-attr]
    await service.ratify(doc_id, revision_seq=seq, actor=operator())


async def chain(
    service: AuthoringService, store: MeridianStore, *, nfrs: bool = True
) -> tuple[UUID, UUID, UUID]:
    """A ratified PRD with two NFRs, a ratified FRD (two features, a REQ each, one feature NFR
    that tightens NFR-ACME-001) and a started TDD. `ratified_frd` of test_store_parent_state,
    with the NFRs added before the FRD pins the PRD. `nfrs` False: neither parent has an NFR."""
    prd_id = await prd(service, ratify=False)
    for n in (1, 2) if nfrs else ():
        await add(service, store, prd_id, "nfrs",
                  {"label": f"N{n}", "statement": f"Quality {n}.", "target": f"Target {n}"})  # fmt: skip
    await ratify(service, store, prd_id)
    frd = await extract(service, store, prd_id)
    await accept_all(service, frd.id)
    base = await store.latest_revision(frd.id)
    assert base is not None
    run = await service.start_run(frd.id, "detail", base.id)
    details = [
        (f"Details of FEAT-ACME-0{n}.", [
            change("functional-requirements",
                   {"label": "R1", "statement": f"It does {n}.", "feature": f"FEAT-ACME-0{n}"}),
            change("acceptance-criteria",
                   {"requirement": "R1", "criterion": {"shape": "invariant", "always": f"{n}"}}),
        ] + ([change("feature-nfrs", {"label": "N1", "statement": "Tighter.", "target": "Less",
                                      "feature": "FEAT-ACME-01", "tightens": "NFR-ACME-001"})]
             if n == 1 and nfrs else []))
        for n in (1, 2)
    ]  # fmt: skip
    await service.submit_suggestions(
        frd.id, details, [], agent(), run_id=run.id, attempts=1, usage=None
    )
    await accept_all(service, frd.id)
    await ratify(service, store, frd.id)
    return prd_id, frd.id, (await service.start_child(frd.id, operator())).id


NFR_IDS = ["NFR-ACME-001", "NFR-ACME-002", "NFR-ACME-001.1"]
#: The one operation of CON-ACME-01 (design-review-loop §2a); no key flow uses it.
READ_ORDERS = {"name": "read_orders", "input": "A customer id.", "output": "The orders.",
               "errors": "none", "outside_flows": "A test fixture: no key flow."}  # fmt: skip


async def complete_tdd(
    service: AuthoringService,
    store: MeridianStore,
    tdd_id: UUID,
    *,
    realizes: list[str] = REQS,
    nfrs: list[str] = NFR_IDS,
    state: str = "decided",
    contract: bool = True,
    system: str | None = "Shop",
    system_op: str | None = None,
    module: str | None = "Api",
    module_op: str | None = "new",
    repo: str | None = "api",
) -> None:
    """The TDD fields of a complete design, minus the one each keyword drops (`system` and
    `repo` are v27 fields, `system_op`, `module` and `module_op` v29 ones: None for an older
    declaration)."""
    option = {"summary": "S.", "components": "C.", "decisions": "D.", "nfr_fit": "F.",
              "risks": "R.", "current_cost": "None."}  # fmt: skip
    await add(service, store, tdd_id, "solution-options",
              {"label": "A", "name": "A", **option, "state": "chosen"})  # fmt: skip
    await add(service, store, tdd_id, "solution-options",
              {"label": "B", "name": "B", **option, "state": "rejected", "why_rejected": "Slower."})  # fmt: skip
    await add(service, store, tdd_id, "design-summary",
              {"summary": "One service.", "realizes": realizes,
               **({"system": system} if system else {}),
               **({"system_op": system_op} if system_op else {})})  # fmt: skip
    await add(service, store, tdd_id, "components",
              {"label": "C1", "name": "Api", "op": "add", "responsibility": "Serves.",
               **({"module": module} if module else {}),
               **({"module_op": module_op} if module and module_op else {}),
               **({"repo": repo} if repo else {})})  # fmt: skip
    await add(service, store, tdd_id, "contracts",
              {"label": "K1", "name": "Orders API", "kind": "api", "op": "add",
               "parties": ["COMP-ACME-01"], "description": "Reads orders.",
               "operations": [READ_ORDERS]})  # fmt: skip
    decision = {"label": "D1", "question": "Which queue?", "state": state, "alternatives": "None."}
    if state == "decided":
        decision |= {"choice": "SQS", "rationale": "Managed."}
    await add(service, store, tdd_id, "design-decisions", decision)
    for nfr in nfrs:
        await add(service, store, tdd_id, "nfr-conformance",
                  {"nfr": nfr, "how": "By design.", "components": "Api"})  # fmt: skip
    await add_cross_cutting(service, store, tdd_id)
    delta = {"label": "X1", "op": "add", "kind": "component", "subject": "Api",
             "driven_by": REQS[:1], "verification": "review-only"}  # fmt: skip
    if contract:
        delta["contract"] = "CON-ACME-01"
    await add(service, store, tdd_id, "architecture-delta", delta)


async def test_ancestors_of_the_tdd_are_the_frd_and_the_prd_the_frd_pinned(
    service: AuthoringService, meridian_store: MeridianStore
):
    prd_id, _, tdd_id = await chain(service, meridian_store)
    found = await service.ancestors(tdd_id)
    assert list(found) == ["frd", "prd"]
    assert [i["id"] for i in found["prd"].structured["nfrs"]] == PRD_NFRS
    assert [i["id"] for i in found["frd"].structured["feature-nfrs"]] == ["NFR-ACME-001.1"]
    # The PRD is ratified again after the FRD; the TDD still reads the pinned revision.
    block = str((await latest(meridian_store, prd_id)).structured["nfrs"][0]["block_id"])
    await service.save(
        prd_id, base_seq=(await meridian_store.latest_revision(prd_id)).seq,  # type: ignore[union-attr]
        proposal_id=None, actor=operator(),
        edits=[BlockEdit(block_id=block, fields={"statement": "Quality 1.", "target": "New"})],
    )  # fmt: skip
    await ratify(service, meridian_store, prd_id)
    again = await service.ancestors(tdd_id)
    assert again["prd"].structured["nfrs"][0]["target"] == "Target 1"
    assert await service.ancestors(prd_id) == {}


async def test_a_complete_tdd_ratifies(service: AuthoringService, meridian_store: MeridianStore):
    _, _, tdd_id = await chain(service, meridian_store)
    await complete_tdd(service, meridian_store, tdd_id)
    await reviewed(service, tdd_id)
    status = await service.gate(tdd_id)
    assert status.reasons == ()
    await ratify(service, meridian_store, tdd_id)


@pytest.mark.parametrize(
    ("drop", "reason"),
    [
        ({"realizes": REQS[:1]}, "Design Summary: no design-summary.realizes names REQ-ACME-002"),
        ({"nfrs": NFR_IDS[1:]}, "NFR Conformance: no nfr-conformance.nfr names NFR-ACME-001"),
        ({"nfrs": NFR_IDS[:2]}, "NFR Conformance: no nfr-conformance.nfr names NFR-ACME-001.1"),
        ({"state": "pending"}, "Design Decisions: DD-ACME-01 is pending"),
        ({"contract": False}, "Contracts: no architecture-delta.contract names CON-ACME-01"),
    ],
)
async def test_the_gate_names_each_gap_and_ratify_is_refused(
    service: AuthoringService, meridian_store: MeridianStore, drop: dict[str, object], reason: str
):
    _, _, tdd_id = await chain(service, meridian_store)
    await complete_tdd(service, meridian_store, tdd_id, **drop)  # type: ignore[arg-type]
    await reviewed(service, tdd_id)
    status = await service.gate(tdd_id)
    assert reason in status.reasons
    seq = (await meridian_store.latest_revision(tdd_id)).seq  # type: ignore[union-attr]
    with pytest.raises(RatificationRefused):
        await service.ratify(tdd_id, revision_seq=seq, actor=operator())


async def test_a_contract_with_no_provider_is_refused_at_ratify(meridian_store: MeridianStore):
    """A TDD drafted under v24 with a two-party contract moves to v25 at an unrelated save; the
    save keeps the known failure, and the gate refuses Ratify for it (component-dependencies
    spec, "Declaration v25")."""
    v24 = AuthoringService(meridian_store, load_declaration(24))
    _, _, tdd_id = await chain(v24, meridian_store)
    await complete_tdd(v24, meridian_store, tdd_id, system=None, module=None, repo=None)
    await add(v24, meridian_store, tdd_id, "components",
              {"label": "C2", "name": "Store", "op": "add", "responsibility": "Keeps."})  # fmt: skip
    contract = (await latest(meridian_store, tdd_id)).structured["contracts"][0]
    kept = {k: v for k, v in contract.items() if k not in ("id", "block_id", "authored_by")}
    await v24.save(
        tdd_id, base_seq=(await meridian_store.latest_revision(tdd_id)).seq,  # type: ignore[union-attr]
        proposal_id=None, actor=operator(),
        edits=[BlockEdit(block_id=str(contract["block_id"]),
                         fields=kept | {"parties": ["COMP-ACME-01", "COMP-ACME-02"]})],
    )  # fmt: skip
    v25 = AuthoringService(meridian_store, load_declaration(25))
    await add(v25, meridian_store, tdd_id, "risks", {"risk": "Load.", "mitigation": "Cache."})
    assert (await meridian_store.latest_revision(tdd_id)).declaration_version == 25  # type: ignore[union-attr]
    await reviewed(v25, tdd_id)
    status = await v25.gate(tdd_id)
    assert [r for r in status.reasons if "CON-ACME-01" in r and "provider" in r], status.reasons
    seq = (await meridian_store.latest_revision(tdd_id)).seq  # type: ignore[union-attr]
    with pytest.raises(RatificationRefused):
        await v25.ratify(tdd_id, revision_seq=seq, actor=operator())


async def test_a_driven_by_that_names_no_item_is_refused_at_save(
    service: AuthoringService, meridian_store: MeridianStore
):
    _, _, tdd_id = await chain(service, meridian_store)
    delta = {"label": "X1", "op": "add", "kind": "component", "subject": "Api",
             "driven_by": ["REQ-ACME-099"], "verification": "review-only"}  # fmt: skip
    with pytest.raises(ChecksFailed) as caught:
        await add(service, meridian_store, tdd_id, "architecture-delta", delta)
    assert [(f.code, f.message) for f in caught.value.findings] == [
        ("ref-unresolved",
         ("REQ-ACME-099 names no item in the parent's Functional Requirements or the parent's"
          " Feature-specific NFRs or the PRD's Product-wide NFRs"))
    ]  # fmt: skip


async def test_coverage_of_the_tdd_lists_each_req_and_nfr_with_the_entries_that_name_it(
    service: AuthoringService, meridian_store: MeridianStore
):
    _, frd_id, tdd_id = await chain(service, meridian_store)
    await complete_tdd(service, meridian_store, tdd_id)
    # A second entry naming the same NFR does not repeat the section's name.
    await add(service, meridian_store, tdd_id, "nfr-conformance",
              {"nfr": "NFR-ACME-001", "how": "Again.", "components": "Api"})  # fmt: skip
    found = await service.coverage(tdd_id)
    assert [(c.section, c.target_id, c.claimed_by) for c in found] == [
        ("Functional Requirements", "REQ-ACME-001", ("Design Summary",)),
        ("Functional Requirements", "REQ-ACME-002", ("Design Summary",)),
        ("Product-wide NFRs", "NFR-ACME-001", ("NFR Conformance",)),
        ("Product-wide NFRs", "NFR-ACME-002", ("NFR Conformance",)),
        ("Feature-specific NFRs", "NFR-ACME-001.1", ("NFR Conformance",)),
    ]  # fmt: skip
    frd = await service.coverage(frd_id)
    assert {c.section for c in frd} == {"Goals & Success Metrics"}
    assert [c.claimed_by for c in frd] == [("FEAT-ACME-01",), ("FEAT-ACME-02",)]


#: A second contract whose one operation no flow uses and that gives no `outside_flows`.
UNUSED = {"label": "K2", "name": "Stock API", "kind": "api", "op": "add",
          "parties": ["COMP-ACME-01"], "description": "Reads stock.",
          "operations": [{"name": "read_stock", "input": "An item id.", "output": "The stock.",
                          "errors": "none"}]}  # fmt: skip
UNUSED_REASON = (
    "Contracts: no flow uses CON-ACME-02.read_stock: name it in the uses of a flow, or say in"
    " outside_flows why no flow uses it"
)


async def test_the_owner_saves_a_contract_before_its_flow_and_the_gate_names_it(
    service: AuthoringService, meridian_store: MeridianStore
):
    """Fix ruling a: `contract-op-unused` never refuses the owner's own edit; Ratify waits."""
    _, _, tdd_id = await chain(service, meridian_store)
    await complete_tdd(service, meridian_store, tdd_id)
    await add(service, meridian_store, tdd_id, "contracts", UNUSED)
    await reviewed(service, tdd_id)
    assert UNUSED_REASON in (await service.gate(tdd_id)).reasons


async def test_an_agent_is_not_refused_for_an_unused_operation_that_the_owner_left(
    service: AuthoringService, meridian_store: MeridianStore
):
    from meridian.domain.authoring import InsertAfter

    _, _, tdd_id = await chain(service, meridian_store)
    await complete_tdd(service, meridian_store, tdd_id)
    await add(service, meridian_store, tdd_id, "contracts", UNUSED)
    risk = {"risk": "Lag.", "mitigation": "Alert."}
    base = await meridian_store.latest_revision(tdd_id)
    assert base is not None
    run = await service.start_run(tdd_id, "revise", base.id)
    await service.submit_suggestions(
        tdd_id, [("A risk.", [change("risks", risk)])], [], agent(), run_id=run.id, attempts=1,
        usage=None,
    )  # fmt: skip
    await service.submit_changes(
        tdd_id, [InsertAfter(section_id="risks", fields=risk)], [], agent()
    )


async def test_an_agent_that_adds_an_unused_operation_is_refused(
    service: AuthoringService, meridian_store: MeridianStore
):
    _, _, tdd_id = await chain(service, meridian_store)
    await complete_tdd(service, meridian_store, tdd_id)
    base = await meridian_store.latest_revision(tdd_id)
    assert base is not None
    run = await service.start_run(tdd_id, "revise", base.id)
    with pytest.raises(ChecksFailed) as caught:
        await service.submit_suggestions(
            tdd_id, [("Stock.", [change("contracts", UNUSED)])], [], agent(), run_id=run.id,
            attempts=1, usage=None,
        )  # fmt: skip
    assert [f.code for f in caught.value.findings] == ["contract-op-unused"]


async def test_the_owner_saves_an_uncited_fact_about_today_and_the_gate_names_it(
    service: AuthoringService, meridian_store: MeridianStore
):
    """design-review-loop §6: `evidence-required` never refuses the owner's own edit (the
    evidence checks read only an agent's cites); Ratify waits for the cite."""
    _, _, tdd_id = await chain(service, meridian_store)
    await complete_tdd(service, meridian_store, tdd_id)
    await add(service, meridian_store, tdd_id, "contracts", {**UNUSED, "op": "change"})
    await reviewed(service, tdd_id)
    assert (
        "Contracts: CON-ACME-02 description states a fact about today: cite it with [evidence: …]"
    ) in (await service.gate(tdd_id)).reasons


async def test_the_owner_saves_a_current_architecture_entry_with_no_cite_and_the_gate_names_it(
    service: AuthoringService, meridian_store: MeridianStore
):
    _, _, tdd_id = await chain(service, meridian_store)
    await complete_tdd(service, meridian_store, tdd_id)
    await add(service, meridian_store, tdd_id, "current-architecture",
              {"entity": "#web", "kind": "component", "description": "The web shop.",
               "as_of": "2026-11-27"})  # fmt: skip
    await reviewed(service, tdd_id)
    assert (
        "Current Architecture: #1 evidence states a fact about today: cite it with [evidence: …]"
    ) in (await service.gate(tdd_id)).reasons
