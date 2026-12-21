"""Start a low-level TDD per component of a ratified TDD (low-level TDD slice 1, Task 2)."""

import asyncio
from collections.abc import Sequence
from uuid import UUID, uuid4

import pytest
from psycopg.errors import CheckViolation
from test_frd import latest
from test_tdd_ratify import add, chain, complete_tdd, ratify
from yoyo import get_backend, read_migrations

from meridian.adapters.store import MeridianStore
from meridian.adapters.store.store import MIGRATIONS_DIR, _yoyo_uri
from meridian.application.authoring import AuthoringService
from meridian.application.authoring.content import new_revision
from meridian.application.docmodel import check_document, load_declaration
from meridian.application.identity import operator
from meridian.application.ports import ChildExists, NewDocument, NewRevision
from meridian.domain.authoring import build_first_draft

C1, C2 = "COMP-ACME-01", "COMP-ACME-02"


@pytest.fixture
def service(meridian_store: MeridianStore) -> AuthoringService:
    return AuthoringService(meridian_store, load_declaration())


async def ratified_tdd(
    service: AuthoringService, store: MeridianStore, store_realizes: Sequence[str] = ()
) -> tuple[UUID, UUID]:
    """(frd_id, tdd_id): a ratified TDD with two components, C1 "Api" and C2 "Store"; C2
    realizes `store_realizes`."""
    _, frd_id, tdd_id = await chain(service, store)
    await complete_tdd(service, store, tdd_id)
    await add(service, store, tdd_id, "components",
              {"label": "C2", "name": "Store", "op": "add", "responsibility": "Keeps.",
               "module": "Store", "module_op": "new", "repo": "store", **({"realizes": list(store_realizes)} if store_realizes else {})})  # fmt: skip
    await ratify(service, store, tdd_id)
    return frd_id, tdd_id


async def test_start_one_component(service: AuthoringService, meridian_store: MeridianStore):
    _, tdd_id = await ratified_tdd(service, meridian_store)
    low = await service.start_child(tdd_id, operator(), C1)
    assert (low.doc_type, low.component, low.title, low.stream, low.parent_id) == (
        "low-level-tdd",
        C1,
        "Api",
        "design",
        tdd_id,
    )
    content = await latest(meridian_store, low.id)
    [link] = content.structured["parent-tdd-link"]
    assert (link["tdd"], link["component"]) == (str(tdd_id), C1)
    codes = {f.code for f in check_document(load_declaration(), content.as_document_content())}
    assert "ref-malformed" not in codes


async def test_the_parent_link_holds_the_components_repo(
    service: AuthoringService, meridian_store: MeridianStore
):
    """The parent link copies the component's `repo`."""
    *_, tdd_id = await chain(service, meridian_store)
    await complete_tdd(service, meridian_store, tdd_id)
    await add(service, meridian_store, tdd_id, "components",
              {"label": "C2", "name": "Store", "op": "add", "responsibility": "Keeps.",
               "module": "Store", "module_op": "new", "repo": "orders",
               "repo_op": "new"})  # fmt: skip
    await ratify(service, meridian_store, tdd_id)
    with_repo = await service.start_child(tdd_id, operator(), C2)
    [link] = (await latest(meridian_store, with_repo.id)).structured["parent-tdd-link"]
    assert (link["tdd"], link["component"], link["repo"]) == (str(tdd_id), C2, "orders")
    assert link["module"] == "Store"


async def test_a_v26_component_gives_the_parent_link_no_repo(
    service: AuthoringService, meridian_store: MeridianStore
):
    """A component of a TDD ratified under v26 has no `repo` (Ratify under v27 needs one): the
    parent link gets no repo, and never the TDD's id (the field is not the `tdd` field)."""
    v26 = AuthoringService(meridian_store, load_declaration(26))
    *_, tdd_id = await chain(v26, meridian_store)
    await complete_tdd(v26, meridian_store, tdd_id, system=None, module=None, repo=None)
    await ratify(v26, meridian_store, tdd_id)
    without_repo = await service.start_child(tdd_id, operator(), C1)
    [link] = (await latest(meridian_store, without_repo.id)).structured["parent-tdd-link"]
    assert (link["tdd"], link["component"]) == (str(tdd_id), C1)
    assert "repo" not in link


async def test_a_low_level_tdd_has_its_own_prefix(
    service: AuthoringService, meridian_store: MeridianStore
):
    _, tdd_id = await ratified_tdd(service, meridian_store)
    first = await service.start_child(tdd_id, operator(), C1)
    second = await service.start_child(tdd_id, operator(), C2)
    assert (first.prefix, second.prefix) == ("ACME1", "ACME2")
    assert (await meridian_store.get_document(tdd_id)).prefix == "ACME"
    assert (await latest(meridian_store, first.id)).prefix == "ACME1"


async def test_a_low_level_tdd_numbers_its_items_under_its_prefix(
    service: AuthoringService, meridian_store: MeridianStore
):
    _, tdd_id = await ratified_tdd(service, meridian_store)
    low = await service.start_child(tdd_id, operator(), C1)
    await add(service, meridian_store, low.id, "design-decisions",
              {"label": "D1", "question": "Queue?", "state": "pending",
               "alternatives": "None."})  # fmt: skip
    content = await latest(meridian_store, low.id)
    [dd] = content.structured["design-decisions"]
    assert dd["id"] == "DD-ACME1-01"  # the TDD's own DD-ACME-01 is another item
    await add(service, meridian_store, low.id, "design-summary",
              {"summary": "Serves.", "realizes": ["REQ-ACME-001"], "follows": ["DD-ACME-01"]})  # fmt: skip
    content = await latest(meridian_store, low.id)
    codes = {f.code for f in check_document(load_declaration(), content.as_document_content())}
    assert not {c for c in codes if c.startswith("ref-")}


async def test_start_two_components(service: AuthoringService, meridian_store: MeridianStore):
    _, tdd_id = await ratified_tdd(service, meridian_store)
    first = await service.start_child(tdd_id, operator(), C1)
    second = await service.start_child(tdd_id, operator(), C2)
    assert second.title == "Store"
    assert [d.id for d in await service.children_of(tdd_id)] == [first.id, second.id]


async def test_start_the_same_component_twice_refuses(
    service: AuthoringService, meridian_store: MeridianStore
):
    _, tdd_id = await ratified_tdd(service, meridian_store)
    await service.start_child(tdd_id, operator(), C1)
    with pytest.raises(ChildExists, match=f"already has its low-level TDD for {C1}$"):
        await service.start_child(tdd_id, operator(), C1)


async def test_start_a_wrong_item_refuses(service: AuthoringService, meridian_store: MeridianStore):
    _, tdd_id = await ratified_tdd(service, meridian_store)
    with pytest.raises(
        ValueError, match="^CON-ACME-01 is not an item of the TDD's New & Changed Components$"
    ):
        await service.start_child(tdd_id, operator(), "CON-ACME-01")
    with pytest.raises(
        ValueError,
        match="^Start the low-level TDD needs an item of the TDD's New & Changed Components$",
    ):
        await service.start_child(tdd_id, operator())
    assert await service.children_of(tdd_id) == []


async def test_an_frd_child_takes_no_item(service: AuthoringService, meridian_store: MeridianStore):
    _, frd_id, _ = await chain(service, meridian_store)
    with pytest.raises(ValueError, match="^Only a child started from an item takes an item$"):
        await service.start_child(frd_id, operator(), "X")
    with pytest.raises(ChildExists):
        await service.start_child(frd_id, operator())


async def test_start_on_a_draft_tdd_refuses(
    service: AuthoringService, meridian_store: MeridianStore
):
    _, tdd_id = await ratified_tdd(service, meridian_store)
    await add(service, meridian_store, tdd_id, "components",
              {"label": "C3", "name": "Web", "op": "add", "responsibility": "Shows."})  # fmt: skip
    with pytest.raises(
        ValueError, match="^Start the low-level TDD needs the TDD's latest revision ratified$"
    ):
        await service.start_child(tdd_id, operator(), C1)


async def test_the_gate_sees_a_run_on_any_child(
    service: AuthoringService, meridian_store: MeridianStore
):
    _, tdd_id = await ratified_tdd(service, meridian_store)
    await service.start_child(tdd_id, operator(), C1)
    second = await service.start_child(tdd_id, operator(), C2)
    await service.start_run(second.id, "revise", None)
    status = await service.gate(tdd_id)
    assert status.reasons[0] == "The low-level TDD has a run working; wait for it to finish"


@pytest.mark.fresh_schema
async def test_migration_0011_rolls_back_and_applies_again(
    service: AuthoringService, meridian_store: MeridianStore
):
    _, tdd_id = await ratified_tdd(service, meridian_store)
    await service.start_child(tdd_id, operator(), C1)

    def run(action: str) -> None:
        backend = get_backend(_yoyo_uri(meridian_store._dsn, meridian_store.schema_name))
        last = read_migrations(str(MIGRATIONS_DIR)).filter(lambda m: m.id == "0011-low-level-tdd")
        with backend.lock():
            if action == "rollback":
                backend.rollback_migrations(backend.to_rollback(last))
            else:
                backend.apply_migrations(backend.to_apply(last))

    async def insert_low_level() -> None:
        async with meridian_store._tx() as conn:
            await conn.execute(
                meridian_store._q(
                    "INSERT INTO {s}.document (id, doc_type, stream, parent_id, prefix, title,"
                    " created_by) VALUES (%s, 'low-level-tdd', 'design', %s, 'ACME', 'Other', %s)"
                ),
                (uuid4(), tdd_id, operator().as_str()),
            )

    await asyncio.to_thread(run, "rollback")
    with pytest.raises(CheckViolation):
        await insert_low_level()
    await asyncio.to_thread(run, "apply")
    await insert_low_level()
    # The column and the index are back: a second Start of one component is refused.
    await service.start_child(tdd_id, operator(), C2)
    with pytest.raises(ChildExists):
        await service.start_child(tdd_id, operator(), C2)


async def test_one_integration_plan_for_each_tdd(
    service: AuthoringService, meridian_store: MeridianStore
):
    """Migration 0032: the doc_type CHECK allows the type; a partial unique index keeps one."""
    _, tdd_id = await ratified_tdd(service, meridian_store)

    def new() -> tuple[NewDocument, NewRevision]:
        doc_id = uuid4()
        content, _ = build_first_draft(
            load_declaration(), "integration-plan", "ACME",
            {"narrative": {}, "structured": {}, "review_items": []}, "agent:x",
        )  # fmt: skip
        return (
            NewDocument(
                id=doc_id, doc_type="integration-plan", stream="design", prefix="ACME",
                title="Integration plan", created_by=operator().as_str(), parent_id=tdd_id,
            ),
            new_revision(
                service._declaration, uuid4(), doc_id, "integration-plan", None, content, operator()
            ),
        )  # fmt: skip

    created = await meridian_store.insert_child(*new())
    assert created.doc_type == "integration-plan"
    with pytest.raises(ChildExists, match="already has its integration plan$"):
        await meridian_store.insert_child(*new())
