"""The table `improvements` (migrations 0056 and 0057)."""

from collections.abc import Mapping
from dataclasses import fields
from datetime import datetime
from typing import Any
from uuid import UUID

from psycopg.errors import UniqueViolation
from psycopg.types.json import Jsonb

from meridian.adapters.store.store import MeridianStore
from meridian.application.improvement.ports import (
    EndState,
    Improvement,
    ImprovementRuns,
    JudgedDocument,
    RunningStep,
    State,
)
from meridian.application.improvement.report import (
    ImprovementReport,
    report_from_json,
    report_to_json,
)

_FIELDS = tuple(f.name for f in fields(Improvement))
_COLUMNS = ", ".join(_FIELDS)


class ImprovementTable:
    """Implements `ImprovementStore` and `JudgedDocuments`, on the pool and the schema of `store`."""

    def __init__(self, store: MeridianStore) -> None:
        self._store = store

    async def add(self, row: Improvement) -> None:
        values = {f: getattr(row, f) for f in _FIELDS}
        values |= {
            "start_texts": Jsonb(row.start_texts),
            "base_texts": Jsonb(row.base_texts),
            "best_texts": _texts(row.best_texts),
            "report": Jsonb(report_to_json(row.report)),
        }
        insert = f"INSERT INTO {{s}}.improvements ({_COLUMNS}) VALUES ({_marks(len(_FIELDS))})"
        try:
            async with self._store.transaction() as conn:
                await conn.execute(self._store.query(insert), list(values.values()))
        except UniqueViolation as error:
            raise ImprovementRuns("An improvement runs already") from error

    async def save_report(self, improvement_id: UUID, report: ImprovementReport) -> None:
        async with self._store.transaction() as conn:
            await conn.execute(
                self._store.query(
                    "UPDATE {s}.improvements SET report = %s, best_texts = %s"
                    " WHERE id = %s AND state = 'running'"
                ),
                (Jsonb(report_to_json(report)), _texts(report.best_texts), improvement_id),
            )

    async def end(
        self,
        improvement_id: UUID,
        state: EndState,
        at: datetime,
        *,
        report: ImprovementReport | None = None,
        outcome: str | None = None,
        error: str | None = None,
    ) -> bool:
        saved = None if report is None else Jsonb(report_to_json(report))
        best = None if report is None else _texts(report.best_texts)
        async with self._store.transaction() as conn:
            cur = await conn.execute(
                self._store.query(
                    "UPDATE {s}.improvements SET state = %s, ended_at = %s, outcome = %s,"
                    " error = %s, report = COALESCE(%s, report),"
                    " best_texts = COALESCE(%s, best_texts) WHERE id = %s AND state = 'running'"
                ),
                (state, at, outcome, error, saved, best, improvement_id),
            )
            return cur.rowcount == 1

    async def stop_running(self, at: datetime, error: str) -> int:
        async with self._store.transaction() as conn:
            cur = await conn.execute(
                self._store.query(
                    "UPDATE {s}.improvements SET state = 'stopped', ended_at = %s, error = %s"
                    " WHERE state = 'running'"
                ),
                (at, error),
            )
            return cur.rowcount

    async def running(self) -> RunningStep | None:
        async with self._store.reading() as conn:
            cur = await conn.execute(
                self._store.query(
                    "SELECT report->>'step' AS step, (report->>'round')::int AS round, rounds"
                    " FROM {s}.improvements WHERE state = 'running'"
                )
            )
            found = await cur.fetchone()
            return None if found is None else RunningStep(**found)

    async def newest_state(self) -> State | None:
        async with self._store.reading() as conn:
            cur = await conn.execute(
                self._store.query(
                    "SELECT state FROM {s}.improvements ORDER BY started_at DESC, id LIMIT 1"
                )
            )
            found = await cur.fetchone()
            return None if found is None else found["state"]

    async def new_reviews(self) -> tuple[int, list[tuple[Mapping[str, str], int]]]:
        """One query: the count of the reviews is the row with no answers."""
        async with self._store.reading() as conn:
            cur = await conn.execute(
                self._store.query(
                    "WITH judged AS (SELECT run_id FROM {s}.appraisal a"
                    " JOIN {s}.agent_run r ON r.id = a.run_id WHERE view = 'round'"
                    " AND a.created_at > COALESCE((SELECT max(ended_at) FROM {s}.improvements"
                    " WHERE state = 'ended'), '-infinity')"
                    # a review can be judged long after it ran, so its start shows its text
                    " AND r.started_at > COALESCE((SELECT max(decided_at) FROM {s}.improvements"
                    " WHERE decision = 'approved'), '-infinity'))"
                    " SELECT NULL::jsonb AS answers, count(*) AS n FROM judged"
                    " UNION ALL"
                    " SELECT COALESCE(corrected, jsonb_build_object('need', need, 'form', form)),"
                    " count(*) FROM {s}.appraisal"
                    " WHERE view = 'raised' AND run_id IN (SELECT run_id FROM judged) GROUP BY 1"
                )
            )
            rows = await cur.fetchall()
        reviews = sum(row["n"] for row in rows if row["answers"] is None)
        return reviews, [(row["answers"], row["n"]) for row in rows if row["answers"] is not None]

    async def first_judged(self) -> list[JudgedDocument]:
        async with self._store.reading() as conn:
            cur = await conn.execute(
                self._store.query(
                    "WITH RECURSIVE family AS ("
                    "SELECT id, id AS root_id, doc_type FROM {s}.document WHERE parent_id IS NULL"
                    " UNION ALL SELECT d.id, f.root_id, d.doc_type FROM {s}.document d"
                    " JOIN family f ON f.id = d.parent_id),"
                    " first AS (SELECT DISTINCT ON (a.document_id) a.document_id, a.run_id,"
                    " a.created_at AS judged_at FROM {s}.appraisal a"
                    " JOIN {s}.agent_run r ON r.id = a.run_id"
                    # a narrow review has a row too
                    " WHERE a.view = 'round' AND r.usage->>'review_scope' = 'full'"
                    " ORDER BY a.document_id, a.created_at, a.id)"
                    " SELECT document_id, root_id, doc_type, run_id, judged_at"
                    " FROM first JOIN family ON family.id = document_id"
                    " ORDER BY judged_at, document_id"
                )
            )
            return [JudgedDocument(**row) for row in await cur.fetchall()]

    async def all(self) -> list[Improvement]:
        async with self._store.reading() as conn:
            cur = await conn.execute(
                self._store.query(
                    f"SELECT {_COLUMNS} FROM {{s}}.improvements ORDER BY started_at DESC, id"
                )
            )
            return [_from_row(row) for row in await cur.fetchall()]


def _marks(count: int) -> str:
    return ", ".join(["%s"] * count)


def _texts(texts: dict[str, str] | None) -> Jsonb | None:
    return None if texts is None else Jsonb(texts)


def _from_row(row: Mapping[str, Any]) -> Improvement:
    return Improvement(**{**row, "report": report_from_json(row["report"])})
