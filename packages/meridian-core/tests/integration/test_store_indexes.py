"""Every read of one document, or of one development run, can use an index (MERIDIAN-202).

The real store methods run and their SQL is planned again with sequential scans switched off:
a table that the plan still scans in full has no index for that read. So the answer does not
depend on how many rows the test database has.
"""

from typing import Any
from uuid import uuid4

import psycopg
import pytest
from psycopg import sql

from meridian.adapters.store import MeridianStore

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


def full_scans(node: dict[str, Any]) -> set[str]:
    """The tables that a plan node and the nodes below it read from the first row to the last."""
    found = {node["Relation Name"]} if node["Node Type"] == "Seq Scan" else set()
    return found.union(*(full_scans(child) for child in node.get("Plans", ())))


@pytest.mark.parametrize("read", READS)
async def test_a_read_by_id_scans_no_table(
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
            assert full_scans(row["QUERY PLAN"][0]["Plan"]) == set()
