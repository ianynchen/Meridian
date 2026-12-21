"""Domain proposals (migration 0050, MERIDIAN-220): one open proposal for each name."""

import asyncio
from uuid import uuid4

from yoyo import get_backend, read_migrations

from meridian.adapters.store import MeridianStore
from meridian.adapters.store.store import MIGRATIONS_DIR, _yoyo_uri


def _run(store: MeridianStore, action: str) -> None:
    backend = get_backend(_yoyo_uri(store._dsn, store.schema_name))
    last = read_migrations(str(MIGRATIONS_DIR)).filter(lambda m: m.id == "0050-domain-proposals")
    with backend.lock():
        if action == "rollback":
            backend.rollback_migrations(backend.to_rollback(last))
        else:
            backend.apply_migrations(backend.to_apply(last))


async def _add(store: MeridianStore, name: str, decision_id, definition: str = "d1"):
    return await store.add_domain_proposal(
        name=name, definition=definition, reason="no fit", decision_id=decision_id
    )


async def test_a_second_decision_joins_the_open_proposal(meridian_store: MeridianStore) -> None:
    a, b = uuid4(), uuid4()
    first = await _add(meridian_store, "security", a)
    joined = await _add(meridian_store, "Security", b, definition="other")
    assert joined.id == first.id
    assert (joined.definition, joined.state, joined.decisions) == ("d1", "open", (a, b))
    assert await meridian_store.domain_proposals() == [joined]


async def test_the_same_decision_twice_is_one_entry(meridian_store: MeridianStore) -> None:
    a = uuid4()
    await _add(meridian_store, "security", a)
    again = await _add(meridian_store, "security", a)
    assert again.decisions == (a,)


async def test_settle_closes_an_open_proposal_only(meridian_store: MeridianStore) -> None:
    made = await _add(meridian_store, "security", uuid4())
    settled = await meridian_store.settle_domain_proposal(
        made.id, state="approved", domain="security", name="security", definition="d2"
    )
    assert settled is not None
    assert (settled.state, settled.domain, settled.definition) == ("approved", "security", "d2")
    assert settled.settled_at is not None
    assert await meridian_store.domain_proposal(made.id) == settled
    assert await meridian_store.domain_proposals("open") == []
    assert await meridian_store.domain_proposals("approved") == [settled]
    again = await meridian_store.settle_domain_proposal(
        made.id, state="replaced", domain="x", name="security", definition="d3"
    )
    assert again is None


async def test_a_name_can_be_proposed_again_after_it_is_settled(
    meridian_store: MeridianStore,
) -> None:
    first = await _add(meridian_store, "security", uuid4())
    await meridian_store.settle_domain_proposal(
        first.id, state="replaced", domain="ops", name="security", definition="d"
    )
    second = await _add(meridian_store, "security", uuid4())
    assert second.id != first.id and second.state == "open"


async def test_proposals_of_maps_each_decision(meridian_store: MeridianStore) -> None:
    a, b, unknown = uuid4(), uuid4(), uuid4()
    one = await _add(meridian_store, "security", a)
    await _add(meridian_store, "security", b)
    two = await _add(meridian_store, "data", uuid4())
    found = await meridian_store.domain_proposals_of([a, b, unknown])
    assert set(found) == {a, b}
    assert found[a].id == found[b].id == one.id != two.id


async def test_0050_rolls_back_and_applies_again(meridian_store: MeridianStore) -> None:
    store = meridian_store
    await _add(store, "security", uuid4())
    await asyncio.to_thread(_run, store, "rollback")
    async with store._tx() as conn:
        cur = await conn.execute(
            "SELECT count(*) AS n FROM information_schema.tables"
            " WHERE table_schema = %s AND table_name LIKE 'domain_proposal%%'",
            (store.schema_name,),
        )
        assert (await cur.fetchone())["n"] == 0  # type: ignore[index]
    await asyncio.to_thread(_run, store, "apply")
    assert await store.domain_proposals() == []


async def test_a_decision_keeps_its_first_proposal(meridian_store: MeridianStore) -> None:
    a = uuid4()
    first = await _add(meridian_store, "security", a)
    await meridian_store.settle_domain_proposal(
        first.id, state="approved", domain="security", name="security", definition="d1"
    )
    again = await _add(meridian_store, "privacy", a)
    assert again.id == first.id
    assert await meridian_store.domain_proposals("open") == []
    second = await _add(meridian_store, "ops", uuid4())
    kept = await _add(meridian_store, "ops", a)
    assert (kept.id, kept.decisions) == (first.id, (a,))
    assert (await meridian_store.domain_proposal(second.id)).decisions == second.decisions  # type: ignore[union-attr]
