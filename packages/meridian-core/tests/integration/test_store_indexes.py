"""Every read of one document, or of one development run, can use an index (MERIDIAN-202).

The real store methods run and their SQL is planned again with sequential scans switched off:
a table that the plan still reads in full, also through an index that only gives the order, has
no index for that read. So the answer does not depend on how many rows the test database has.
"""

from typing import Any
from uuid import uuid4

import psycopg
import pytest
from psycopg import sql

from meridian.adapters.store import MeridianStore

# Not here: `children_of` (an index on `document.parent_id` gave no gain when measured), and
# `brief_due` and `fix_due` (their subqueries use the indexes only when the tables have rows).
# `queue` ends at its first query, as there is no queue; the primary key serves the second one.
READS = (
    "get_document",
    "live_proposal",
    "latest_revision",
    "revisions",
    "used_item_ids",
    "open_threads",
    "threads",
    "thread_messages",
    "ratifications",
    "review_requests",
    "runs_for",
    "owner_brief",
    "verified_evidence",
    "open_evidence_findings",
    "latest_evidence_checks",
    "suggestions",
    "queue",
    "ticket_links",
    "dev_queue",
    "dev_runs",
    "dev_events",
    "findings",
)


# The open threads of all documents: a small partial index, which the planner takes only because
# the tables are empty.
ALLOWED = {"open_evidence_findings": {"thread_open_idx"}}


def full_reads(node: dict[str, Any]) -> set[str]:
    """The tables and indexes that a plan node and the nodes below it read from end to end."""
    kind, found = node["Node Type"], set[str]()
    if kind == "Seq Scan":
        found = {node["Relation Name"]}
    elif "Index Name" in node and "Index Cond" not in node:
        found = {node["Index Name"]}
    return found.union(*(full_reads(child) for child in node.get("Plans", ())))


@pytest.mark.parametrize("read", READS)
async def test_a_read_by_id_reads_no_table_in_full(
    meridian_store: MeridianStore, monkeypatch: pytest.MonkeyPatch, read: str
) -> None:
    sent: list[tuple[sql.Composed, Any]] = []
    execute = psycopg.AsyncConnection.execute

    async def recorded(self: Any, query: Any, params: Any = None, **kwargs: Any) -> Any:
        sent.append((query, params))
        return await execute(self, query, params, **kwargs)

    monkeypatch.setattr(psycopg.AsyncConnection, "execute", recorded)
    await getattr(meridian_store, read)(uuid4())
    monkeypatch.undo()

    assert sent
    async with meridian_store.pool.connection() as conn:
        await conn.execute("SET LOCAL enable_seqscan = off")
        for query, params in sent:
            cur = await conn.execute(sql.SQL("EXPLAIN (FORMAT JSON) ") + query, params)
            row = await cur.fetchone()
            assert row is not None
            assert full_reads(row["QUERY PLAN"][0]["Plan"]) <= ALLOWED.get(read, set())


async def test_the_check_reports_a_read_through_an_index_that_only_orders(
    meridian_store: MeridianStore,
) -> None:
    await meridian_store.pool.open()
    async with meridian_store.pool.connection() as conn:
        await conn.execute("SET LOCAL enable_seqscan = off")
        await conn.execute("CREATE TEMP TABLE probe (id int PRIMARY KEY, run_id int)")
        cur = await conn.execute(
            "EXPLAIN (FORMAT JSON) SELECT id FROM probe WHERE run_id = 1 ORDER BY id"
        )
        row = await cur.fetchone()
        await conn.rollback()
    assert row is not None
    assert full_reads(row["QUERY PLAN"][0]["Plan"]) == {"probe_pkey"}
