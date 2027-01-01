"""`MeridianStore`: the `DocumentStore` port over psycopg (async) with yoyo migrations."""

import asyncio
import logging
from collections.abc import AsyncIterator, Awaitable, Callable, Collection, Mapping, Sequence
from contextlib import asynccontextmanager, closing
from dataclasses import asdict, fields
from datetime import datetime
from pathlib import Path
from typing import Any, Literal, cast
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit
from uuid import UUID, uuid4

import psycopg
from psycopg import sql
from psycopg.pq import TransactionStatus
from psycopg.rows import DictRow, dict_row
from psycopg.types.json import Jsonb
from psycopg_pool import AsyncConnectionPool
from yoyo import get_backend, read_migrations

from meridian.application.decisions.ports import DeferralRow, NewDeferral
from meridian.application.development.ports import (
    ACTIVE,
    CAP,
    DevEventRow,
    DevQueueRow,
    DevRunRow,
    FindingRow,
    FindingState,
    IntegrationRecord,
    MergedTests,
    NewEvent,
    NewFinding,
    NewRun,
    ProblemRow,
    RunState,
    StartCheckRow,
    StartState,
    StepResult,
)
from meridian.application.ports import (
    AgentSessionRow,
    AppraisalRow,
    ChildExists,
    DecisionProposalRow,
    DocumentInfo,
    DocumentNotFound,
    DocumentRow,
    DocumentText,
    DomainProposalRow,
    DomainProposalState,
    EvidenceCheck,
    Json,
    LiveProposal,
    ModuleKind,
    ModuleRow,
    ModuleState,
    NameTaken,
    NewDocument,
    NewProposal,
    NewRatification,
    NewReviewRequest,
    NewRevision,
    NewSuggestion,
    NewThread,
    NewThreadMessage,
    PlannedModule,
    ProposalNotLive,
    ProposalPending,
    ProposalRow,
    QueueEntryRow,
    QueueRebuilt,
    QueueRow,
    RatificationRow,
    RepoRow,
    ReviewAlreadyComplete,
    ReviewRequestNotFound,
    ReviewRequestRow,
    RevisionRow,
    RunInProgress,
    RunRow,
    ScanActive,
    ScannedModule,
    ScanRow,
    ScopeProposal,
    StaleBase,
    StaleRevision,
    StaleThreads,
    SuggestionRow,
    SuggestionWaiting,
    SystemRow,
    ThreadClose,
    ThreadMessageRow,
    ThreadNotFound,
    ThreadReanchor,
    ThreadRow,
    TicketLinkRow,
    items_snapshot,
)
from meridian.application.request_cache import cached_read, forget_reads
from meridian.application.systems.model import is_plan, merge_modules, scan_kind
from meridian.domain.docmodel import type_name

logger = logging.getLogger(__name__)

type Conn = psycopg.AsyncConnection[DictRow]

MIGRATIONS_DIR = Path(__file__).resolve().parent / "migrations"

_REVISION = (
    "id, document_id, seq, content, content_hash, declaration_version, saved_by, created_at, note"
)
_PROPOSAL = (
    "id, document_id, base_revision_id, content, change_list, authored_by, state, state_reason,"
    " saved_revision_id, created_at, decided_at"
)
_THREAD = (
    "id, document_id, block_id, kind, severity, class AS class_, raised_against, state,"
    " state_reason, raised_on_proposal, raised_on_revision, decided_on_revision, anchor_meta,"
    " created_at, reopened_at, reopened_reason, origin_document_id, explanation,"
    " session_id, example"
)
_RATIFICATION = (
    "id, document_id, revision_id, content_hash, ratified_by, ratified_at, items_snapshot,"
    " parent_ratification_id"
)
_REVIEW = (
    "id, document_id, revision_id, reason, thread_id, requested_at, completed_at, completed_by"
)
_DOCUMENT = (
    "d.id, d.doc_type, d.stream, d.parent_id, d.prefix,"
    " d.title, d.brief_problem, d.brief_proposal, d.created_by, d.created_at,"
    " d.updated_at, s.state, d.component"
)
_DOCUMENT_FROM = "FROM {s}.document d JOIN {s}.document_state s ON s.document_id = d.id"
_SUGGESTION = (
    "id, document_id, run_id, base_revision_id, ordinal, reason, changes, read_hashes, state,"
    " state_reason, accepted_revision_id, created_at, decided_at"
)
_EVIDENCE = (
    "id, document_id, revision_id, run_id, evidence, kind, remote, commit_cited, path, lines,"
    " record_id, commit_checked, result, thread_id, block_hash, checked_at"
)
_RUN = (
    "id, document_id, verb, base_revision_id, state, reason, attempts, usage, started_at, ended_at,"
    " item_id, sources"
)


async def _one(cur: psycopg.AsyncCursor[DictRow]) -> DictRow:
    found = await cur.fetchone()
    assert found is not None  # only called on INSERT ... RETURNING and aggregates
    return found


def _json(value: Json) -> Jsonb | None:
    return None if value is None else Jsonb(value)


def _yoyo_uri(dsn: str, schema: str) -> str:
    """A yoyo URI whose connection has `schema` first on the search_path, so yoyo's own
    bookkeeping tables and the unqualified migration DDL land inside it."""
    parts = urlsplit(dsn)
    query = dict(parse_qsl(parts.query))
    query["schema"] = schema
    return urlunsplit(("postgresql+psycopg", parts.netloc, parts.path, urlencode(query), ""))


def _due_finding(run: str) -> str:
    """`run` (an alias of `dev_run`) has an open Important finding of stage `pr` that a round can take:
    one that its check did not test again waits for the owner."""
    return (
        f"EXISTS (SELECT 1 FROM {{s}}.dev_finding WHERE run_id = {run}.id AND state = 'open'"
        " AND severity = 'important' AND stage = 'pr' AND detail->>'not_tried' IS NULL)"
    )


def _due_review(run: str) -> str:
    """`run` (an alias of `dev_run`) is due for its one PR review: an open PR, no review yet, and
    no failed review on its head."""
    return (
        f"({run}.state = 'pr_open' AND {run}.pr_number IS NOT NULL AND {run}.pr_review_sha IS NULL"
        f" AND NOT EXISTS (SELECT 1 FROM {{s}}.dev_event WHERE run_id = {run}.id AND kind = 'failed'"
        f" AND sha = {run}.head_sha AND detail->>'pr_review' IS NOT NULL))"
    )


def _due_check(run: str) -> str:
    """`run` (an alias of `dev_run`) has an open PR and a check against the decisions is asked, and
    its PR review is not due first."""
    return (
        f"({run}.state = 'pr_open' AND {run}.pr_number IS NOT NULL AND {run}.check_asked"
        f" AND NOT {_due_review(run)})"
    )


def _due_fix(run: str) -> str:
    """`run` (an alias of `dev_run`) is due for a fix round (under `CAP`, an open Important
    finding of stage `pr`) or for the one gate-only pass of a head (no such finding, a repo with no
    CI, no gate event on the head; a failed pass, with no round, is tried once for each head), or
    the owner asked for a round (`asked`: none of these limits holds)."""
    return (
        f"({run}.state = 'pr_open' AND {run}.pr_number IS NOT NULL"
        f" AND {run}.verdict = 'has_issues' AND {run}.verdict_sha = {run}.head_sha"
        f" AND ({run}.asked OR {run}.rounds_post < {CAP} AND {_due_finding(run)}"
        f" OR NOT {_due_finding(run)} AND EXISTS (SELECT 1 FROM {{s}}.repo"
        f" WHERE id = {run}.repo_id AND has_ci = false) AND NOT EXISTS (SELECT 1"
        f" FROM {{s}}.dev_event WHERE run_id = {run}.id AND sha = {run}.head_sha AND (kind = 'gate'"
        " OR kind = 'failed' AND detail->>'round' IS NULL"
        " AND detail->>'pr_review' IS NULL AND detail->>'brief' IS NULL"
        " AND detail->>'decisions' IS NULL))))"
    )


def _due_brief(run: str) -> str:
    """`run` (an alias of `dev_run`) waits on the owner at its head, with nothing else due, and has
    no brief for the head and no failed brief on it."""
    return (
        f"({run}.state = 'pr_open' AND {run}.pr_number IS NOT NULL"
        f" AND {run}.verdict IN ('passes', 'has_issues') AND {run}.verdict_sha = {run}.head_sha"
        f" AND NOT {run}.check_asked AND NOT {_due_review(run)} AND NOT {_due_fix(run)}"
        f" AND {run}.brief_sha IS DISTINCT FROM {run}.head_sha"
        f" AND NOT EXISTS (SELECT 1 FROM {{s}}.dev_event WHERE run_id = {run}.id AND kind = 'failed'"
        f" AND sha = {run}.head_sha AND detail->>'brief' IS NOT NULL))"
    )


_DEV_RUN = (
    "id, tdd_id, plan_id, plan_revision_id, component, work_order, title, repo_id, branch,"
    " base_ref, base_sha, head_sha, state, tier_start, tier_now, session_id, report,"
    " gap_document_id, gap_thread_id, stop_reason, error, created_at, started_at, ended_at,"
    " rounds_pre, reviewed_sha, pr_number, pr_url, verdict, verdict_sha, verdict_reasons,"
    " verdict_comment_id, merged_by, merged_at, rounds_post, tier_pr, pr_review_sha, brief, brief_sha,"
    " asked, decisions_sha, check_asked, integration"
)
_DEFERRAL = (
    "x.id, x.decision_id, x.repo_id, x.module_id, x.path, x.line, x.quote, x.difference,"
    " x.reason, x.run_id, x.finding_id, x.tdd_id, x.work_order, r.title, x.deferred_by,"
    " x.deferred_at, x.closed_at"
)
_FINDING = (
    "id, run_id, stage, round, source, severity, path, line, quote, scenario, why, detail,"
    " state, raised_sha, closed_sha, dispute, answer"
)
#: The columns of a run that `change_run` may set; the name goes into SQL, so no other.
_RUN_FIELDS = frozenset(
    {
        "plan_revision_id", "base_sha", "head_sha", "tier_now", "session_id", "report",
        "gap_document_id", "gap_thread_id", "stop_reason", "error", "started_at", "ended_at",
        "rounds_pre", "reviewed_sha", "pr_number", "pr_url",
        "verdict", "verdict_sha", "verdict_reasons", "verdict_comment_id", "merged_by", "merged_at",
        "rounds_post", "tier_pr", "pr_review_sha", "brief", "brief_sha", "asked",
        "decisions_sha", "check_asked", "integration",
    }
)  # fmt: skip


def _run_row(row: DictRow) -> DevRunRow:
    if (stored := row["integration"]) is not None:
        row["integration"] = IntegrationRecord(
            tuple(stored["protected"]),
            UUID(stored["plan_revision_id"]),
            stored["head"],
            stored["corrector_session"],
            StepResult(**step) if (step := stored.get("step")) else None,
        )
    return DevRunRow(**row)


async def insert_system(
    store: "MeridianStore", conn: Conn, name: str, issues_url: str | None
) -> SystemRow:
    """`create_system` in the caller's transaction."""
    try:
        cur = await conn.execute(
            store.query(
                "INSERT INTO {s}.system (id, name, issues_url) VALUES (%s, %s, %s)"
                " RETURNING " + _SYSTEM_COLS
            ),
            (uuid4(), name, issues_url),
        )
    except psycopg.errors.UniqueViolation as exc:
        raise NameTaken(name) from exc
    return SystemRow(**await _one(cur))


class MeridianStore:
    """Implements `DocumentStore`. Each write is one transaction on one pooled connection; each
    read is a cached read with no transaction."""

    def __init__(
        self,
        dsn: str,
        schema_name: str = "meridian",
        configure: Callable[[Conn], Awaitable[None]] | None = None,
        connections: int = 4,
    ) -> None:
        """`connections`: the size of the pool."""
        self._dsn = dsn
        self.schema_name = schema_name
        self._pool: AsyncConnectionPool[Conn] = AsyncConnectionPool(
            dsn,
            min_size=connections,
            open=False,
            connection_class=psycopg.AsyncConnection[DictRow],
            kwargs={"row_factory": dict_row},
            configure=configure,
        )
        self._schema = sql.Identifier(schema_name)

    @property
    def pool(self) -> AsyncConnectionPool[Conn]:
        """The connection pool, for a module that shares it (Binnacle, DEC-0004)."""
        return self._pool

    def _q(self, template: str) -> sql.Composed:
        """`template` with `{s}` bound to the schema identifier (no other braces allowed)."""
        return sql.SQL(template).format(s=self._schema)

    @asynccontextmanager
    async def _tx(self) -> AsyncIterator[Conn]:
        """One pooled connection, one transaction: commit on exit, roll back on error. The end
        empties the cache of the request."""
        try:
            await self._pool.open()  # idempotent
            async with self._pool.connection() as conn:
                yield conn
        finally:
            forget_reads()

    @asynccontextmanager
    async def _read(self) -> AsyncIterator[Conn]:
        """One pooled connection in autocommit mode: a read sends no `BEGIN` and no `COMMIT`."""
        await self._pool.open()  # idempotent
        async with self._pool.connection() as conn:
            await conn.set_autocommit(True)
            try:
                yield conn
            finally:
                # A cancelled or lost connection is not IDLE: this call would raise and hide the
                # first error, and the pool discards the connection. No read sends `BEGIN`.
                if conn.info.transaction_status == TransactionStatus.IDLE:
                    await conn.set_autocommit(False)

    #: For a table that has a file of its own.
    query, transaction, reading = _q, _tx, _read

    # -- lifecycle ---------------------------------------------------------

    async def apply_migrations(self) -> None:
        await asyncio.to_thread(self._migrate)

    def _migrate(self) -> None:
        with psycopg.connect(self._dsn, autocommit=True) as conn:
            conn.execute(sql.SQL("CREATE SCHEMA IF NOT EXISTS {}").format(self._schema))
        backend = get_backend(_yoyo_uri(self._dsn, self.schema_name))
        with closing(backend.connection):  # yoyo leaves it open until the garbage collection
            migrations = read_migrations(str(MIGRATIONS_DIR))
            with backend.lock():
                missing = backend.to_apply(migrations)
                backend.apply_migrations(missing)
        if missing:
            logger.info("Applied %d migration(s) to %s", len(missing), self.schema_name)

    async def aclose(self) -> None:
        await self._pool.close()

    # -- documents ---------------------------------------------------------

    async def create_document(
        self, row: NewDocument, also: Callable[[Conn], Awaitable[None]] | None = None
    ) -> DocumentRow:
        """`also` writes more rows in the same transaction."""
        async with self._tx() as conn:
            await self._insert_document(conn, row)
            if also is not None:
                await also(conn)
            doc = await self._document(conn, row.id)
        assert doc is not None
        return doc

    async def _insert_document(self, conn: Conn, row: NewDocument) -> None:
        await conn.execute(
            self._q(
                "INSERT INTO {s}.document (id, doc_type, stream, parent_id, prefix,"
                " title, brief_problem, brief_proposal, created_by, component)"
                " VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s)"
            ),
            (
                row.id,
                row.doc_type,
                row.stream,
                row.parent_id,
                row.prefix,
                row.title,
                row.brief_problem,
                row.brief_proposal,
                row.created_by,
                row.component,
            ),
        )

    @cached_read
    async def get_document(self, document_id: UUID) -> DocumentRow | None:
        async with self._read() as conn:
            return await self._document(conn, document_id)

    @cached_read
    async def list_documents(self) -> list[DocumentRow]:
        async with self._read() as conn:
            cur = await conn.execute(
                self._q(f"SELECT {_DOCUMENT} {_DOCUMENT_FROM} ORDER BY d.created_at DESC, d.id")
            )
            return [DocumentRow(**r) for r in await cur.fetchall()]

    @cached_read
    async def children_of(self, parent_id: UUID) -> list[DocumentRow]:
        async with self._read() as conn:
            cur = await conn.execute(
                self._q(
                    f"SELECT {_DOCUMENT} {_DOCUMENT_FROM} WHERE d.parent_id = %s"
                    " ORDER BY d.created_at, d.id"
                ),
                (parent_id,),
            )
            return [DocumentRow(**r) for r in await cur.fetchall()]

    async def insert_extraction(
        self,
        document: NewDocument,
        revision: NewRevision,
        suggestions: Sequence[NewSuggestion],
        threads: Sequence[tuple[NewThread, NewThreadMessage]],
        *,
        run_id: UUID,
        attempts: int,
        usage: dict[str, object] | None,
    ) -> DocumentRow:
        assert document.parent_id is not None  # the run belongs to the parent
        async with self._tx() as conn:
            await self._lock(conn, document.parent_id)
            await self._refuse_foreign_run(conn, document.parent_id, run_id)
            try:
                await self._insert_document(conn, document)
            except psycopg.errors.UniqueViolation as e:
                if e.diag.constraint_name != "document_one_frd":
                    raise
                raise ChildExists(f"document {document.parent_id} already has an FRD") from e
            row = await self._write_revision(conn, revision, None, (), ())
            await self._insert_suggestions(conn, document.id, row.id, suggestions, run_id)
            for thread, first_message in threads:
                await self._insert_thread(conn, thread)
                await self._insert_message(conn, first_message)
            await self._succeed_run(conn, run_id, document.parent_id, attempts, usage)
            created = await self._document(conn, document.id)
        assert created is not None
        return created

    async def insert_child(self, document: NewDocument, revision: NewRevision) -> DocumentRow:
        assert document.parent_id is not None
        async with self._tx() as conn:
            await self._lock(conn, document.parent_id)
            try:
                await self._insert_document(conn, document)
            except psycopg.errors.UniqueViolation as e:
                if e.diag.constraint_name not in (
                    "document_one_frd",
                    "document_one_tdd",
                    "document_one_per_component",
                    "document_one_integration_plan",
                ):
                    raise
                item = f" for {document.component}" if document.component else ""
                raise ChildExists(
                    f"document {document.parent_id} already has its"
                    f" {type_name(document.doc_type)}{item}"
                ) from e
            await self._write_revision(conn, revision, None, (), ())
            created = await self._document(conn, document.id)
        assert created is not None
        return created

    async def _document(self, conn: Conn, document_id: UUID) -> DocumentRow | None:
        cur = await conn.execute(
            self._q(f"SELECT {_DOCUMENT} {_DOCUMENT_FROM} WHERE d.id = %s"),
            (document_id,),
        )
        found = await cur.fetchone()
        return None if found is None else DocumentRow(**found)

    async def _lock(self, conn: Conn, document_id: UUID) -> None:
        """Serialise every writer of one document (each write that touches its content,
        proposals, threads, review requests, ratifications or runs)."""
        cur = await conn.execute(
            self._q("SELECT 1 FROM {s}.document WHERE id = %s FOR UPDATE"), (document_id,)
        )
        if await cur.fetchone() is None:
            raise DocumentNotFound(str(document_id))

    async def _refuse_foreign_run(
        self, conn: Conn, document_id: UUID, allowed_run_id: UUID | None
    ) -> None:
        """The run lock (journey §2): refuse the write while a run other than
        `allowed_run_id` works on the document. Called right after `_lock`, so no run can
        start until the write commits (`start_run` takes the same lock)."""
        cur = await conn.execute(
            self._q("SELECT id FROM {s}.agent_run WHERE document_id = %s AND state = 'running'"),
            (document_id,),
        )
        running = await cur.fetchone()
        if running is not None and running["id"] != allowed_run_id:
            raise RunInProgress(f"run {running['id']} is working on document {document_id}")

    # -- proposals ---------------------------------------------------------

    async def insert_proposal(
        self,
        proposal: NewProposal,
        withdraw_orphans: Sequence[ThreadClose],
        threads: Sequence[tuple[NewThread, NewThreadMessage]] = (),
        reanchors: Sequence[ThreadReanchor] = (),
        *,
        run_id: UUID | None = None,
        attempts: int = 1,
        usage: dict[str, object] | None = None,
    ) -> ProposalRow:
        async with self._tx() as conn:
            await self._lock(conn, proposal.document_id)
            await self._refuse_foreign_run(conn, proposal.document_id, run_id)
            await conn.execute(
                self._q(
                    "UPDATE {s}.proposal SET state = 'superseded', decided_at = now()"
                    " WHERE document_id = %s AND state = 'live'"
                ),
                (proposal.document_id,),
            )
            for close in withdraw_orphans:
                await self._close(conn, close, settled_is_done=True)
            for move in reanchors:
                await self._reanchor(conn, move)
            cur = await conn.execute(
                self._q(
                    "INSERT INTO {s}.proposal (id, document_id, base_revision_id, content,"
                    " change_list, authored_by) VALUES (%s, %s, %s, %s, %s, %s)"
                    f" RETURNING {_PROPOSAL}"
                ),
                (
                    proposal.id,
                    proposal.document_id,
                    proposal.base_revision_id,
                    Jsonb(proposal.content),
                    _json(proposal.change_list),
                    proposal.authored_by,
                ),
            )
            row = ProposalRow(**await _one(cur))
            for thread, first_message in threads:
                await self._insert_thread(conn, thread)
                await self._insert_message(conn, first_message)
            if run_id is not None:
                await self._succeed_run(conn, run_id, proposal.document_id, attempts, usage)
            return row

    async def reject_proposal(
        self, proposal_id: UUID, reason: str, orphan_closes: Sequence[ThreadClose]
    ) -> None:
        async with self._tx() as conn:
            # The document lock first, as every other writer takes it, so none deadlock.
            cur = await conn.execute(
                self._q("SELECT document_id FROM {s}.proposal WHERE id = %s"), (proposal_id,)
            )
            if (found := await cur.fetchone()) is None:
                raise ProposalNotLive(str(proposal_id))
            await self._lock(conn, found["document_id"])
            await self._refuse_foreign_run(conn, found["document_id"], None)
            cur = await conn.execute(
                self._q(
                    "UPDATE {s}.proposal SET state = 'rejected', state_reason = %s,"
                    " decided_at = now() WHERE id = %s AND state = 'live'"
                ),
                (reason, proposal_id),
            )
            if cur.rowcount == 0:
                raise ProposalNotLive(str(proposal_id))
            for close in orphan_closes:
                await self._close(conn, close, settled_is_done=True)

    @cached_read
    async def live_proposal(self, document_id: UUID) -> ProposalRow | None:
        async with self._read() as conn:
            cur = await conn.execute(
                self._q(
                    f"SELECT {_PROPOSAL} FROM {{s}}.proposal"
                    " WHERE document_id = %s AND state = 'live'"
                ),
                (document_id,),
            )
            found = await cur.fetchone()
            return None if found is None else ProposalRow(**found)

    @cached_read
    async def get_proposal(self, proposal_id: UUID) -> ProposalRow | None:
        async with self._read() as conn:
            cur = await conn.execute(
                self._q(f"SELECT {_PROPOSAL} FROM {{s}}.proposal WHERE id = %s"), (proposal_id,)
            )
            found = await cur.fetchone()
            return None if found is None else ProposalRow(**found)

    # -- revisions ---------------------------------------------------------

    async def save_revision(
        self,
        revision: NewRevision,
        saved_proposal_id: UUID | None,
        thread_closes: Sequence[ThreadClose],
        thread_reanchors: Sequence[ThreadReanchor] = (),
        *,
        required_open: UUID | None = None,
    ) -> RevisionRow:
        async with self._tx() as conn:
            await self._lock(conn, revision.document_id)
            if required_open is not None:
                await self._require_open(conn, required_open)
                await self._refuse_waiting_answer(conn, required_open)
            await self._refuse_foreign_run(conn, revision.document_id, None)
            latest = await self._latest_seq_is_base(conn, revision)
            if saved_proposal_id is None:
                cur = await conn.execute(
                    self._q(
                        "SELECT id FROM {s}.proposal WHERE document_id = %s AND state = 'live'"
                    ),
                    (revision.document_id,),
                )
                if (live := await cur.fetchone()) is not None:
                    raise ProposalPending(f"proposal {live['id']} is live; name it or reject it")
            row = await self._write_revision(
                conn, revision, latest, thread_closes, thread_reanchors
            )
            if saved_proposal_id is not None:
                cur = await conn.execute(
                    self._q(
                        "UPDATE {s}.proposal SET state = 'saved', saved_revision_id = %s,"
                        " decided_at = now() WHERE id = %s AND document_id = %s"
                        " AND state = 'live'"
                    ),
                    (row.id, saved_proposal_id, revision.document_id),
                )
                if cur.rowcount == 0:
                    raise ProposalNotLive(str(saved_proposal_id))
            return row

    async def attach_revision(
        self, revision: NewRevision, run_id: UUID | None = None
    ) -> RevisionRow:
        async with self._tx() as conn:
            await self._lock(conn, revision.document_id)
            await self._refuse_foreign_run(conn, revision.document_id, run_id)
            latest = await self._latest_seq_is_base(conn, revision)
            return await self._write_revision(conn, revision, latest, (), ())

    async def _latest_seq_is_base(self, conn: Conn, revision: NewRevision) -> int | None:
        """The latest seq, which must be `revision.base_seq` (`StaleBase` otherwise)."""
        cur = await conn.execute(
            self._q("SELECT max(seq) AS seq FROM {s}.revision WHERE document_id = %s"),
            (revision.document_id,),
        )
        latest: int | None = (await _one(cur))["seq"]
        if latest != revision.base_seq:
            raise StaleBase(f"base {revision.base_seq} is not the latest seq {latest}")
        return latest

    async def _write_revision(
        self,
        conn: Conn,
        revision: NewRevision,
        latest: int | None,
        thread_closes: Sequence[ThreadClose],
        thread_reanchors: Sequence[ThreadReanchor],
    ) -> RevisionRow:
        """The revision after seq `latest`, its 'save' review request (none for an attach
        revision), the moves and the closes; the caller holds the document lock and checked the base."""
        cur = await conn.execute(
            self._q(
                "INSERT INTO {s}.revision (id, document_id, seq, content, content_hash,"
                " declaration_version, saved_by, item_hashes, cites, note)"
                " VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s)"
                f" RETURNING {_REVISION}"
            ),
            (
                revision.id,
                revision.document_id,
                (latest or 0) + 1,
                Jsonb(revision.content),
                revision.content_hash,
                revision.declaration_version,
                revision.saved_by,
                Jsonb(dict(revision.item_hashes)),
                Jsonb(list(revision.cites)),
                revision.note,
            ),
        )
        row = RevisionRow(**await _one(cur))
        if revision.review_request_id is not None:
            await self._insert_review(
                conn,
                NewReviewRequest(revision.review_request_id, row.document_id, row.id, "save"),
            )
        for move in thread_reanchors:
            await self._reanchor(conn, move)
        for close in thread_closes:
            await self._close(conn, close, settled_is_done=True)
        await conn.execute(
            self._q("UPDATE {s}.document SET updated_at = now() WHERE id = %s"),
            (revision.document_id,),
        )
        return row

    @cached_read
    async def latest_revision(self, document_id: UUID) -> RevisionRow | None:
        async with self._read() as conn:
            return await self._latest_revision(conn, document_id)

    async def _latest_revision(self, conn: Conn, document_id: UUID) -> RevisionRow | None:
        cur = await conn.execute(
            self._q(
                f"SELECT {_REVISION} FROM {{s}}.revision WHERE document_id = %s"
                " ORDER BY seq DESC LIMIT 1"
            ),
            (document_id,),
        )
        found = await cur.fetchone()
        return None if found is None else RevisionRow(**found)

    @cached_read
    async def revision(self, document_id: UUID, seq: int) -> RevisionRow | None:
        async with self._read() as conn:
            cur = await conn.execute(
                self._q(
                    f"SELECT {_REVISION} FROM {{s}}.revision WHERE document_id = %s AND seq = %s"
                ),
                (document_id, seq),
            )
            found = await cur.fetchone()
            return None if found is None else RevisionRow(**found)

    @cached_read
    async def used_item_ids(self, document_id: UUID) -> frozenset[str]:
        async with self._read() as conn:
            cur = await conn.execute(
                self._q(
                    "SELECT DISTINCT jsonb_object_keys(item_hashes) AS id FROM {s}.revision"
                    " WHERE document_id = %s"
                ),
                (document_id,),
            )
            return frozenset(row["id"] for row in await cur.fetchall())

    @cached_read
    async def revisions(self, document_id: UUID) -> list[RevisionRow]:
        async with self._read() as conn:
            cur = await conn.execute(
                self._q(
                    f"SELECT {_REVISION} FROM {{s}}.revision WHERE document_id = %s ORDER BY seq"
                ),
                (document_id,),
            )
            return [RevisionRow(**row) for row in await cur.fetchall()]

    @cached_read
    async def get_revision(self, revision_id: UUID) -> RevisionRow | None:
        async with self._read() as conn:
            cur = await conn.execute(
                self._q(f"SELECT {_REVISION} FROM {{s}}.revision WHERE id = %s"), (revision_id,)
            )
            found = await cur.fetchone()
            return None if found is None else RevisionRow(**found)

    # -- threads -----------------------------------------------------------

    async def insert_threads(
        self,
        threads: Sequence[NewThread],
        messages: Sequence[NewThreadMessage] = (),
        run_id: UUID | None = None,
        *,
        succeed_on: UUID | None = None,
        attempts: int = 1,
        usage: dict[str, object] | None = None,
    ) -> list[ThreadRow]:
        async with self._tx() as conn:
            locked = {t.document_id for t in threads} | ({succeed_on} if succeed_on else set())
            for document_id in sorted(locked):
                await self._lock(conn, document_id)
                await self._refuse_foreign_run(conn, document_id, run_id)
            rows = [await self._insert_thread(conn, t) for t in threads]
            for message in messages:
                await self._insert_message(conn, message)
            if succeed_on is not None:
                assert run_id is not None  # the run whose result the threads are
                await self._succeed_run(conn, run_id, succeed_on, attempts, usage)
            return rows

    async def _insert_thread(self, conn: Conn, t: NewThread) -> ThreadRow:
        cur = await conn.execute(
            self._q(
                "INSERT INTO {s}.thread (id, document_id, block_id, kind, severity,"
                " class, raised_against, raised_on_proposal, raised_on_revision,"
                " anchor_meta, origin_document_id, session_id, example)"
                " VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)"
                f" RETURNING {_THREAD}"
            ),
            (
                t.id,
                t.document_id,
                t.block_id,
                t.kind,
                t.severity,
                t.class_,
                t.raised_against,
                t.raised_on_proposal,
                t.raised_on_revision,
                _json(t.anchor_meta),
                t.origin_document_id,
                t.session_id,
                _json(t.example),
            ),
        )
        return ThreadRow(**await _one(cur))

    async def add_message(
        self, message: NewThreadMessage, run_id: UUID | None = None
    ) -> ThreadMessageRow:
        async with self._tx() as conn:
            cur = await conn.execute(
                self._q("SELECT document_id FROM {s}.thread WHERE id = %s"), (message.thread_id,)
            )
            if (found := await cur.fetchone()) is None:
                raise ThreadNotFound(str(message.thread_id))
            await self._lock(conn, found["document_id"])
            await self._refuse_foreign_run(conn, found["document_id"], run_id)
            return await self._insert_message(conn, message)

    async def _insert_message(self, conn: Conn, message: NewThreadMessage) -> ThreadMessageRow:
        cur = await conn.execute(
            self._q(
                "INSERT INTO {s}.thread_message (id, thread_id, body, author)"
                " VALUES (%s, %s, %s, %s) RETURNING id, thread_id, body, author, created_at"
            ),
            (message.id, message.thread_id, message.body, message.author),
        )
        return ThreadMessageRow(**await _one(cur))

    async def set_thread_state(
        self,
        thread_id: UUID,
        state: str,
        reason: str | None,
        decided_on: UUID | None,
        review: NewReviewRequest | None = None,
        also: Sequence[tuple[NewThread, NewThreadMessage]] = (),
    ) -> None:
        async with self._tx() as conn:
            # The document locks go first, before the thread's row lock
            # (the order a ratification takes them in, so the two never deadlock), and
            # the request is timed after them, so `requested_at` follows commit order with
            # saves (spec §6). With `also`, every document is locked in id order.
            if review is not None:
                document_id = review.document_id
            else:
                cur = await conn.execute(
                    self._q("SELECT document_id FROM {s}.thread WHERE id = %s"), (thread_id,)
                )
                if (found := await cur.fetchone()) is None:
                    raise ThreadNotFound(str(thread_id))
                document_id = found["document_id"]
            for locked in sorted({document_id, *(t.document_id for t, _ in also)}):
                await self._lock(conn, locked)
                await self._refuse_foreign_run(conn, locked, None)
            if review is not None:
                await self._insert_review(conn, review)
            await self._close(conn, ThreadClose(thread_id, state, reason, decided_on))
            for thread, message in also:
                await self._insert_thread(conn, thread)
                await self._insert_message(conn, message)

    async def _require_open(self, conn: Conn, thread_id: UUID) -> None:
        """Refuse a thread that is not open; the caller holds the document lock, which each
        change of a thread's state takes too."""
        cur = await conn.execute(
            self._q("SELECT state FROM {s}.thread WHERE id = %s"), (thread_id,)
        )
        if (found := await cur.fetchone()) is None:
            raise ThreadNotFound(str(thread_id))
        if found["state"] != "open":
            raise ValueError(f"thread {thread_id} is {found['state']}, not open")

    async def _refuse_waiting_answer(self, conn: Conn, thread_id: UUID) -> None:
        """Refuse while a suggestion of an answer run on the thread waits; the caller holds the
        document lock, which the store of a suggestion takes too."""
        cur = await conn.execute(
            self._q(
                "SELECT 1 FROM {s}.suggestion s JOIN {s}.agent_run r ON r.id = s.run_id"
                " WHERE r.item_id = %s AND s.state = 'waiting' LIMIT 1"
            ),
            (thread_id,),
        )
        if await cur.fetchone() is not None:
            raise ValueError("Accept or reject the waiting suggestion for this example first.")

    async def _close(
        self, conn: Conn, close: ThreadClose, *, settled_is_done: bool = False
    ) -> None:
        """Move one thread. `settled_is_done` is for the composites' closes, computed before
        their transaction: a thread settled meanwhile keeps that settlement and is skipped.
        A direct settle keeps the refusal, so two settles never overwrite each other."""
        cur = await conn.execute(
            self._q(
                "UPDATE {s}.thread SET state = %s, state_reason = %s, decided_on_revision = %s"
                " WHERE id = %s AND (state = 'open' OR %s = 'open')"
            ),
            (close.state, close.reason, close.decided_on, close.thread_id, close.state),
        )
        if cur.rowcount == 0:
            cur = await conn.execute(
                self._q("SELECT 1 FROM {s}.thread WHERE id = %s"), (close.thread_id,)
            )
            if await cur.fetchone() is None:
                raise ThreadNotFound(str(close.thread_id))
            if settled_is_done and close.state != "open":
                return
            # a closed thread is only ever reopened (a deferred item is reopenable, spec §5)
            raise ValueError(f"thread {close.thread_id} is not open")

    async def reopen_thread(
        self, evidence: NewThreadMessage, run_id: UUID | None = None
    ) -> ThreadRow:
        async with self._tx() as conn:
            cur = await conn.execute(
                self._q("SELECT document_id FROM {s}.thread WHERE id = %s"),
                (evidence.thread_id,),
            )
            if (found := await cur.fetchone()) is None:
                raise ThreadNotFound(str(evidence.thread_id))
            await self._lock(conn, found["document_id"])
            await self._refuse_foreign_run(conn, found["document_id"], run_id)
            return await self._reopen(conn, evidence)

    async def _reopen(self, conn: Conn, evidence: NewThreadMessage) -> ThreadRow:
        """Reopen one thread once, with `evidence` as a reply; the review run's composite
        write calls this too, under its own lock."""
        cur = await conn.execute(
            self._q(
                "UPDATE {s}.thread SET state = 'open', reopened_at = now(),"
                " reopened_reason = state_reason"
                " WHERE id = %s AND state IN ('rejected', 'deferred') AND reopened_at IS NULL"
                f" RETURNING {_THREAD}"
            ),
            (evidence.thread_id,),
        )
        if (found := await cur.fetchone()) is None:
            raise ValueError(
                f"thread {evidence.thread_id} is not a rejected or deferred item"
                " that was never reopened"
            )
        await self._insert_message(conn, evidence)
        return ThreadRow(**found)

    async def _reanchor(self, conn: Conn, move: ThreadReanchor) -> None:
        """Move an open thread and write its note; one settled meanwhile keeps its
        historical anchor and gets no note."""
        cur = await conn.execute(
            self._q("UPDATE {s}.thread SET block_id = %s WHERE id = %s AND state = 'open'"),
            (move.block_id, move.thread_id),
        )
        if cur.rowcount == 1:
            await self._insert_message(conn, move.note)
            if move.text_prefix:
                await conn.execute(
                    self._q(
                        "UPDATE {s}.thread_message SET body = %s || body WHERE id ="
                        " (SELECT id FROM {s}.thread_message WHERE thread_id = %s"
                        " ORDER BY created_at, id LIMIT 1)"
                    ),
                    (move.text_prefix, move.thread_id),
                )
        else:
            cur = await conn.execute(
                self._q("SELECT 1 FROM {s}.thread WHERE id = %s"), (move.thread_id,)
            )
            if await cur.fetchone() is None:
                raise ThreadNotFound(str(move.thread_id))

    @cached_read
    async def open_threads(self, document_id: UUID) -> list[ThreadRow]:
        async with self._read() as conn:
            cur = await conn.execute(
                self._q(
                    f"SELECT {_THREAD} FROM {{s}}.thread"
                    " WHERE document_id = %s AND state = 'open' ORDER BY created_at, id"
                ),
                (document_id,),
            )
            return [ThreadRow(**r) for r in await cur.fetchall()]

    @cached_read
    async def thread_messages(self, document_id: UUID) -> list[ThreadMessageRow]:
        async with self._read() as conn:
            return await self._thread_messages(conn, document_id)

    async def _thread_messages(self, conn: Conn, document_id: UUID) -> list[ThreadMessageRow]:
        cur = await conn.execute(
            self._q(
                "SELECT m.id, m.thread_id, m.body, m.author, m.created_at"
                " FROM {s}.thread_message m JOIN {s}.thread t ON t.id = m.thread_id"
                " WHERE t.document_id = %s ORDER BY m.created_at, m.id"
            ),
            (document_id,),
        )
        return [ThreadMessageRow(**r) for r in await cur.fetchall()]

    @cached_read
    async def threads(self, document_id: UUID) -> list[ThreadRow]:
        async with self._read() as conn:
            cur = await conn.execute(
                self._q(
                    f"SELECT {_THREAD} FROM {{s}}.thread"
                    " WHERE document_id = %s ORDER BY created_at, id"
                ),
                (document_id,),
            )
            return [ThreadRow(**r) for r in await cur.fetchall()]

    @cached_read
    async def get_thread(self, thread_id: UUID) -> ThreadRow | None:
        async with self._read() as conn:
            cur = await conn.execute(
                self._q(f"SELECT {_THREAD} FROM {{s}}.thread WHERE id = %s"), (thread_id,)
            )
            row = await cur.fetchone()
            return ThreadRow(**row) if row is not None else None

    @cached_read
    async def threads_by_id(self, thread_ids: Sequence[UUID]) -> dict[UUID, ThreadRow]:
        async with self._read() as conn:
            cur = await conn.execute(
                self._q(f"SELECT {_THREAD} FROM {{s}}.thread WHERE id = ANY(%s)"),
                (list(thread_ids),),
            )
            return {r["id"]: ThreadRow(**r) for r in await cur.fetchall()}

    @cached_read
    async def first_messages(self, thread_ids: Sequence[UUID]) -> dict[UUID, ThreadMessageRow]:
        async with self._read() as conn:
            cur = await conn.execute(
                self._q(
                    "SELECT DISTINCT ON (thread_id) id, thread_id, body, author, created_at"
                    " FROM {s}.thread_message WHERE thread_id = ANY(%s)"
                    " ORDER BY thread_id, created_at, id"
                ),
                (list(thread_ids),),
            )
            return {r["thread_id"]: ThreadMessageRow(**r) for r in await cur.fetchall()}

    # -- ratification ------------------------------------------------------

    async def record_ratification(
        self, ratification: NewRatification, outbox_payload: Json, *, amendment: bool = False
    ) -> RatificationRow:
        async with self._tx() as conn:
            await self._lock(conn, ratification.document_id)
            await self._refuse_foreign_run(conn, ratification.document_id, None)
            cur = await conn.execute(
                self._q("SELECT 1 FROM {s}.proposal WHERE document_id = %s AND state = 'live'"),
                (ratification.document_id,),
            )
            if await cur.fetchone() is not None:
                raise LiveProposal(str(ratification.document_id))
            # A run stores suggestions under this lock too, so none can appear before commit.
            cur = await conn.execute(
                self._q(
                    "SELECT 1 FROM {s}.suggestion WHERE document_id = %s AND state = 'waiting'"
                ),
                (ratification.document_id,),
            )
            if not amendment and await cur.fetchone() is not None:
                raise SuggestionWaiting(str(ratification.document_id))
            latest = await self._latest_revision(conn, ratification.document_id)
            if latest is None or latest.id != ratification.revision_id:
                raise StaleRevision(f"{ratification.revision_id} is not the latest revision")
            # A review request comes only with a save, a thread's rejection or deferral, or
            # the operator's Review, and the document lock above holds them all off (their
            # foreign keys need a share lock on the document), so what this reads stays true
            # until commit.
            cur = await conn.execute(
                self._q(
                    "SELECT 1 FROM {s}.review_request"
                    " WHERE document_id = %s AND completed_at IS NULL"
                ),
                (ratification.document_id,),
            )
            if await cur.fetchone() is not None:
                raise StaleThreads(f"a review of {ratification.document_id} is in progress")
            # FOR SHARE holds every settle off until commit, and the document lock above
            # holds off new threads (their foreign key needs a share lock on the document).
            cur = await conn.execute(
                self._q(
                    f"SELECT {_THREAD} FROM {{s}}.thread WHERE document_id = %s"
                    " ORDER BY created_at, id FOR SHARE"
                ),
                (ratification.document_id,),
            )
            threads = [ThreadRow(**r) for r in await cur.fetchall()]
            # A reply takes the document lock above too, so the messages stay as read.
            messages = await self._thread_messages(conn, ratification.document_id)
            if items_snapshot(threads, messages) != ratification.items_snapshot:
                raise StaleThreads(f"the threads of {ratification.document_id} changed")
            cur = await conn.execute(
                self._q(
                    "INSERT INTO {s}.ratification (id, document_id, revision_id, content_hash,"
                    " ratified_by, ratified_at, items_snapshot, parent_ratification_id)"
                    " VALUES (%s, %s, %s, %s, %s, %s, %s, %s)"
                    f" RETURNING {_RATIFICATION}"
                ),
                (
                    ratification.id,
                    ratification.document_id,
                    ratification.revision_id,
                    ratification.content_hash,
                    ratification.ratified_by,
                    ratification.ratified_at,
                    Jsonb(ratification.items_snapshot),
                    ratification.parent_ratification_id,
                ),
            )
            row = RatificationRow(**await _one(cur))
            await conn.execute(
                self._q(
                    "INSERT INTO {s}.outbox (event_kind, document_id, revision_id, occurred_at,"
                    " payload) VALUES ('document_ratified', %s, %s, %s, %s)"
                ),
                (row.document_id, row.revision_id, row.ratified_at, Jsonb(outbox_payload)),
            )
            return row

    @cached_read
    async def ratifications(self, document_id: UUID) -> list[RatificationRow]:
        async with self._read() as conn:
            cur = await conn.execute(
                self._q(
                    f"SELECT {_RATIFICATION} FROM {{s}}.ratification"
                    " WHERE document_id = %s ORDER BY seq"
                ),
                (document_id,),
            )
            return [RatificationRow(**r) for r in await cur.fetchall()]

    # -- review requests ---------------------------------------------------

    async def _insert_review(self, conn: Conn, review: NewReviewRequest) -> ReviewRequestRow:
        cur = await conn.execute(
            self._q(
                "INSERT INTO {s}.review_request (id, document_id, revision_id, reason,"
                " thread_id, requested_at) VALUES (%s, %s, %s, %s, %s, clock_timestamp())"
                f" RETURNING {_REVIEW}"
            ),
            (review.id, review.document_id, review.revision_id, review.reason, review.thread_id),
        )
        return ReviewRequestRow(**await _one(cur))

    async def request_review(self, review: NewReviewRequest) -> ReviewRequestRow:
        async with self._tx() as conn:
            await self._lock(conn, review.document_id)
            await self._refuse_foreign_run(conn, review.document_id, None)
            cur = await conn.execute(
                self._q(
                    f"SELECT {_REVIEW} FROM {{s}}.review_request"
                    " WHERE document_id = %s AND completed_at IS NULL"
                    " ORDER BY requested_at, id LIMIT 1"
                ),
                (review.document_id,),
            )
            if (found := await cur.fetchone()) is not None:
                return ReviewRequestRow(**found)
            return await self._insert_review(conn, review)

    async def add_review_request(self, review: NewReviewRequest) -> ReviewRequestRow:
        async with self._tx() as conn:
            await self._lock(conn, review.document_id)
            await self._refuse_foreign_run(conn, review.document_id, None)
            return await self._insert_review(conn, review)

    @cached_read
    async def review_requests(self, document_id: UUID) -> list[ReviewRequestRow]:
        async with self._read() as conn:
            cur = await conn.execute(
                self._q(
                    f"SELECT {_REVIEW} FROM {{s}}.review_request"
                    " WHERE document_id = %s ORDER BY requested_at, id"
                ),
                (document_id,),
            )
            return [ReviewRequestRow(**r) for r in await cur.fetchall()]

    async def complete_review(
        self, document_id: UUID, request_id: UUID, completed_by: str
    ) -> ReviewRequestRow:
        async with self._tx() as conn:
            await self._lock(conn, document_id)
            await self._refuse_foreign_run(conn, document_id, None)
            cur = await conn.execute(
                self._q(
                    "UPDATE {s}.review_request SET completed_at = now(), completed_by = %s"
                    " WHERE id = %s AND document_id = %s AND completed_at IS NULL"
                    f" RETURNING {_REVIEW}"
                ),
                (completed_by, request_id, document_id),
            )
            found = await cur.fetchone()
            if found is not None:
                # Only requests made no later than the named one: a request written while
                # the review ran (a rejection) was never seen by it.
                await self._complete_requests(
                    conn, document_id, completed_by, found["requested_at"], found["revision_id"]
                )
                return ReviewRequestRow(**found)
            cur = await conn.execute(
                self._q("SELECT 1 FROM {s}.review_request WHERE id = %s AND document_id = %s"),
                (request_id, document_id),
            )
            if await cur.fetchone() is None:
                raise ReviewRequestNotFound(str(request_id))
            raise ReviewAlreadyComplete(str(request_id))

    async def _complete_requests(
        self,
        conn: Conn,
        document_id: UUID,
        completed_by: str,
        requested_by: datetime,
        revision_id: UUID,
    ) -> None:
        """Complete every open request of the document on `revision_id` or an earlier
        revision, requested no later than `requested_by`."""
        await conn.execute(
            self._q(
                "UPDATE {s}.review_request AS q SET completed_at = now(),"
                " completed_by = %s FROM {s}.revision AS r, {s}.revision AS done"
                " WHERE q.document_id = %s AND q.completed_at IS NULL"
                " AND q.requested_at <= %s"
                " AND r.id = q.revision_id AND done.id = %s AND r.seq <= done.seq"
            ),
            (completed_by, document_id, requested_by, revision_id),
        )

    async def apply_review(
        self,
        document_id: UUID,
        base_revision_id: UUID,
        threads: Sequence[tuple[NewThread, NewThreadMessage]],
        replies: Sequence[NewThreadMessage],
        closes: Sequence[ThreadClose],
        reopens: Sequence[NewThreadMessage],
        *,
        run_id: UUID,
        attempts: int,
        usage: dict[str, object] | None,
        started_at: datetime,
        completed_by: str,
    ) -> None:
        async with self._tx() as conn:
            await self._lock(conn, document_id)
            await self._refuse_foreign_run(conn, document_id, run_id)
            latest = await self._latest_revision(conn, document_id)
            if latest is None or latest.id != base_revision_id:
                raise StaleBase(f"revision {base_revision_id} is not the latest revision")
            for thread, first_message in threads:
                await self._insert_thread(conn, thread)
                await self._insert_message(conn, first_message)
            for reply in replies:
                await self._insert_message(conn, reply)
            for close in closes:
                await self._close(conn, close)
            for evidence in reopens:
                await self._reopen(conn, evidence)
            await self._complete_requests(
                conn, document_id, completed_by, started_at, base_revision_id
            )
            await self._succeed_run(conn, run_id, document_id, attempts, usage)

    # -- agent runs --------------------------------------------------------

    async def start_run(
        self,
        document_id: UUID,
        verb: str,
        base_revision_id: UUID | None,
        item_id: UUID | None = None,
        sources: Mapping[str, object] | None = None,
    ) -> RunRow:
        async with self._tx() as conn:
            # The document lock makes a run wait for a write in flight, which checked for
            # no run before this one existed.
            await self._lock(conn, document_id)
            try:
                cur = await conn.execute(
                    self._q(
                        "INSERT INTO {s}.agent_run (id, document_id, verb, base_revision_id,"
                        f" item_id, sources, state) VALUES (%s, %s, %s, %s, %s, %s, 'running')"
                        f" RETURNING {_RUN}"
                    ),
                    (
                        uuid4(),
                        document_id,
                        verb,
                        base_revision_id,
                        item_id,
                        None if sources is None else Jsonb(dict(sources)),
                    ),
                )
            except psycopg.errors.UniqueViolation as exc:
                if exc.diag.constraint_name != "agent_run_lock":
                    raise
                raise RunInProgress(f"a run is already working on document {document_id}") from exc
            return RunRow(**await _one(cur))

    async def fail_run(
        self, run_id: UUID, reason: str, attempts: int, usage: dict[str, object] | None
    ) -> RunRow:
        async with self._tx() as conn:
            cur = await conn.execute(
                self._q(
                    "UPDATE {s}.agent_run SET state = 'failed', reason = %s, attempts = %s,"
                    " usage = %s, ended_at = now() WHERE id = %s AND state = 'running'"
                    f" RETURNING {_RUN}"
                ),
                (reason, attempts, _json(usage), run_id),
            )
            if (found := await cur.fetchone()) is not None:
                return RunRow(**found)
            await self._run(conn, run_id)  # raises LookupError for an unknown run
            raise ValueError(f"run {run_id} is not running")

    async def succeed_run(
        self, run_id: UUID, document_id: UUID, attempts: int, usage: dict[str, object] | None
    ) -> None:
        async with self._tx() as conn:
            await self._succeed_run(conn, run_id, document_id, attempts, usage)

    async def add_run_usage(self, run_id: UUID, usage: dict[str, object]) -> None:
        async with self._tx() as conn:
            cur = await conn.execute(
                self._q(
                    "UPDATE {s}.agent_run SET usage = coalesce(usage, '{{}}'::jsonb) || %s::jsonb"
                    " WHERE id = %s"
                ),
                (_json(usage), run_id),
            )
            if cur.rowcount == 0:
                raise LookupError(f"no run {run_id}")

    async def fail_running_runs(self, reason: str) -> int:
        async with self._tx() as conn:
            cur = await conn.execute(
                self._q(
                    "UPDATE {s}.agent_run SET state = 'failed', reason = %s, ended_at = now()"
                    " WHERE state = 'running'"
                ),
                (reason,),
            )
            return cur.rowcount

    async def _succeed_run(
        self,
        conn: Conn,
        run_id: UUID,
        document_id: UUID,
        attempts: int,
        usage: dict[str, object] | None,
    ) -> None:
        """Mark the run `succeeded`; `ValueError` when it is not running on the document. Call it
        after the inserts: `clock_timestamp()` puts the end after each item that the run stored."""
        cur = await conn.execute(
            self._q(
                "UPDATE {s}.agent_run SET state = 'succeeded', attempts = %s,"
                " usage = %s, ended_at = clock_timestamp()"
                " WHERE id = %s AND document_id = %s AND state = 'running'"
            ),
            (attempts, _json(usage), run_id, document_id),
        )
        if cur.rowcount == 0:
            raise ValueError(f"run {run_id} is not running on document {document_id}")

    @cached_read
    async def get_run(self, run_id: UUID) -> RunRow:
        async with self._read() as conn:
            return await self._run(conn, run_id)

    async def _run(self, conn: Conn, run_id: UUID) -> RunRow:
        cur = await conn.execute(
            self._q(f"SELECT {_RUN} FROM {{s}}.agent_run WHERE id = %s"), (run_id,)
        )
        if (found := await cur.fetchone()) is None:
            raise LookupError(f"no run {run_id}")
        return RunRow(**found)

    @cached_read
    async def runs_for(self, document_id: UUID) -> list[RunRow]:
        async with self._read() as conn:
            cur = await conn.execute(
                self._q(
                    f"SELECT {_RUN} FROM {{s}}.agent_run"
                    " WHERE document_id = %s ORDER BY started_at DESC, id"
                ),
                (document_id,),
            )
            return [RunRow(**r) for r in await cur.fetchall()]

    @cached_read
    async def runs_of(self, document_ids: Sequence[UUID]) -> list[RunRow]:
        async with self._read() as conn:
            cur = await conn.execute(
                self._q(
                    f"SELECT {_RUN} FROM {{s}}.agent_run"
                    " WHERE document_id = ANY(%s) ORDER BY started_at, id"
                ),
                (list(document_ids),),
            )
            return [RunRow(**r) for r in await cur.fetchall()]

    @cached_read
    async def running_runs(self) -> list[RunRow]:
        async with self._read() as conn:
            cur = await conn.execute(
                self._q(
                    f"SELECT {_RUN} FROM (SELECT DISTINCT ON (document_id) {_RUN}"
                    " FROM {s}.agent_run ORDER BY document_id, started_at DESC, id) newest"
                    " WHERE state = 'running'"
                )
            )
            return [RunRow(**r) for r in await cur.fetchall()]

    # -- evidence ----------------------------------------------------------

    async def insert_evidence_checks(self, rows: Sequence[EvidenceCheck]) -> None:
        async with self._tx() as conn:
            for r in rows:
                await conn.execute(
                    self._q(
                        "INSERT INTO {s}.evidence_check (id, document_id, revision_id, run_id,"
                        " evidence, kind, remote, commit_cited, path, lines, record_id,"
                        " commit_checked, result, thread_id, block_hash)"
                        " VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)"
                    ),
                    (
                        r.id, r.document_id, r.revision_id, r.run_id, r.evidence, r.kind,
                        r.remote, r.commit_cited, r.path,
                        None if r.lines is None else list(r.lines),
                        r.record_id, r.commit_checked, r.result, r.thread_id, r.block_hash,
                    ),
                )  # fmt: skip

    async def set_explanations(self, rows: Sequence[tuple[UUID, Json]]) -> None:
        async with self._tx() as conn:
            for thread_id, explanation in rows:
                await conn.execute(
                    self._q("UPDATE {s}.thread SET explanation = %s::jsonb WHERE id = %s"),
                    (_json(explanation), thread_id),
                )

    async def set_owner_brief(self, revision_id: UUID, brief: Json) -> None:
        async with self._tx() as conn:
            await conn.execute(
                self._q("UPDATE {s}.revision SET owner_brief = %s::jsonb WHERE id = %s"),
                (_json(brief), revision_id),
            )

    @cached_read
    async def owner_brief(self, document_id: UUID) -> tuple[int, Json] | None:
        async with self._read() as conn:
            cur = await conn.execute(
                self._q(
                    "SELECT seq, owner_brief FROM {s}.revision WHERE document_id = %s"
                    " AND owner_brief IS NOT NULL ORDER BY seq DESC LIMIT 1"
                ),
                (document_id,),
            )
            found = await cur.fetchone()
            return None if found is None else (found["seq"], found["owner_brief"])

    @cached_read
    async def verified_evidence(
        self, document_id: UUID
    ) -> dict[tuple[str, str | None], str | None]:
        async with self._read() as conn:
            cur = await conn.execute(
                self._q(
                    "SELECT DISTINCT ON (evidence, block_hash) evidence, block_hash,"
                    " commit_checked FROM {s}.evidence_check WHERE document_id = %s"
                    " AND result IN ('verified', 'changed-true')"
                    " ORDER BY evidence, block_hash, checked_at DESC, id"
                ),
                (document_id,),
            )
            return {
                (r["evidence"], r["block_hash"]): r["commit_checked"] for r in await cur.fetchall()
            }

    @cached_read
    async def open_evidence_findings(self, document_id: UUID) -> dict[tuple[str, str | None], UUID]:
        async with self._read() as conn:
            cur = await conn.execute(
                self._q(
                    "SELECT DISTINCT ON (e.evidence, e.block_hash) e.evidence, e.block_hash,"
                    " e.thread_id FROM {s}.evidence_check e"
                    " JOIN {s}.thread t ON t.id = e.thread_id"
                    " WHERE e.document_id = %s AND e.result = 'finding' AND t.state = 'open'"
                    " ORDER BY e.evidence, e.block_hash, e.checked_at DESC, e.id"
                ),
                (document_id,),
            )
            return {(r["evidence"], r["block_hash"]): r["thread_id"] for r in await cur.fetchall()}

    @cached_read
    async def latest_evidence_checks(self, document_id: UUID) -> list[EvidenceCheck]:
        async with self._read() as conn:
            cur = await conn.execute(
                self._q(
                    f"SELECT {_EVIDENCE} FROM {{s}}.evidence_check WHERE run_id = ("
                    " SELECT id FROM {s}.agent_run WHERE document_id = %s AND verb = 'review'"
                    " AND state = 'succeeded' ORDER BY ended_at DESC, id LIMIT 1)"
                    " ORDER BY evidence, id"
                ),
                (document_id,),
            )
            return [
                EvidenceCheck(**{**r, "lines": None if r["lines"] is None else tuple(r["lines"])})
                for r in await cur.fetchall()
            ]

    # -- work queue --------------------------------------------------------

    async def replace_queue(
        self, tdd_id: UUID, built_by: str, sources: Json, entries: Sequence[QueueEntryRow]
    ) -> QueueRow:
        async with self._tx() as conn:
            # the upsert takes the row lock: a second build waits here until the first commits
            await conn.execute(
                self._q(
                    "INSERT INTO {s}.work_queue (tdd_id, built_by, sources) VALUES (%s, %s, %s)"
                    " ON CONFLICT (tdd_id) DO UPDATE SET built_at = now(),"
                    " built_by = EXCLUDED.built_by, sources = EXCLUDED.sources"
                ),
                (tdd_id, built_by, _json(sources)),
            )
            await self._write_entries(conn, tdd_id, entries)
        found = await self.queue(tdd_id)
        assert found is not None
        return found

    async def save_queue_entries(
        self, tdd_id: UUID, entries: Sequence[QueueEntryRow], built_at: datetime
    ) -> QueueRow:
        async with self._tx() as conn:
            # the lock holds off a rebuild until the move commits
            cur = await conn.execute(
                self._q("SELECT built_at FROM {s}.work_queue WHERE tdd_id = %s FOR UPDATE"),
                (tdd_id,),
            )
            if (head := await cur.fetchone()) is None:
                raise LookupError(f"no work queue for {tdd_id}")
            if head["built_at"] != built_at:
                raise QueueRebuilt(str(tdd_id))
            await self._write_entries(conn, tdd_id, entries)
        found = await self.queue(tdd_id)
        assert found is not None
        return found

    async def _write_entries(
        self, conn: Conn, tdd_id: UUID, entries: Sequence[QueueEntryRow]
    ) -> None:
        await conn.execute(self._q("DELETE FROM {s}.work_queue_entry WHERE tdd_id = %s"), (tdd_id,))
        for e in entries:
            await conn.execute(
                self._q(
                    "INSERT INTO {s}.work_queue_entry (tdd_id, plan_id, plan_revision_id,"
                    " component, work_order, title, wave, rank, position, moved, waiting,"
                    " needs, modules, tier, tier_reason, tier_set)"
                    " VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)"
                ),
                (
                    tdd_id, e.plan_id, e.plan_revision_id, e.component, e.work_order, e.title,
                    e.wave, e.rank, e.order, e.moved, _json(e.waiting), _json(e.needs),
                    _json(e.modules), e.tier, e.tier_reason, e.tier_set,
                ),
            )  # fmt: skip

    @cached_read
    async def queue(self, tdd_id: UUID) -> QueueRow | None:
        async with self._read() as conn:
            cur = await conn.execute(
                self._q("SELECT built_at, built_by, sources FROM {s}.work_queue WHERE tdd_id = %s"),
                (tdd_id,),
            )
            head = await cur.fetchone()
            if head is None:
                return None
            cur = await conn.execute(
                self._q(
                    "SELECT plan_id, plan_revision_id, component, work_order, title, wave, rank,"
                    ' position AS "order", moved, waiting, needs, modules,'
                    " tier, tier_reason, tier_set"
                    " FROM {s}.work_queue_entry WHERE tdd_id = %s"
                    " ORDER BY wave NULLS LAST, position"
                ),
                (tdd_id,),
            )
            entries = tuple(QueueEntryRow(**r) for r in await cur.fetchall())
        return QueueRow(tdd_id=tdd_id, entries=entries, **head)

    # -- development runs --------------------------------------------------

    async def start_development(
        self, tdd_id: UUID, wave: int, runs: Sequence[NewRun], event: NewEvent | None = None
    ) -> list[DevRunRow]:
        async with self._tx() as conn:
            # the upsert takes the queue row lock: a second start waits here until the first commits
            await conn.execute(
                self._q(
                    "INSERT INTO {s}.dev_queue (tdd_id, started_from_wave) VALUES (%s, %s)"
                    " ON CONFLICT (tdd_id) DO UPDATE SET paused = false"
                ),
                (tdd_id, wave),
            )
            for r in runs:
                cur = await conn.execute(
                    self._q(
                        "INSERT INTO {s}.dev_run (id, tdd_id, plan_id, plan_revision_id, component,"
                        " work_order, title, repo_id, branch, base_ref, state, tier_start, tier_now)"
                        " VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, 'waiting', %s, %s)"
                        " ON CONFLICT (tdd_id, plan_id, work_order)"
                        " WHERE state NOT IN ('merged', 'closed') DO NOTHING RETURNING id"
                    ),
                    (
                        uuid4(), tdd_id, r.plan_id, r.plan_revision_id, r.component, r.work_order,
                        r.title, r.repo_id, r.branch, r.base_ref, r.tier, r.tier,
                    ),
                )  # fmt: skip
                made = await cur.fetchone()
                if event is not None and made is not None:  # only a run that this call made
                    await self._insert_event(conn, made["id"], event)
            cur = await conn.execute(
                self._q(
                    f"SELECT {_DEV_RUN} FROM {{s}}.dev_run WHERE tdd_id = %s"
                    " AND state NOT IN ('merged', 'closed') AND (plan_id, work_order)"
                    " IN (SELECT * FROM unnest(%s::uuid[], %s::text[]))"
                    " ORDER BY created_at, id"
                ),
                (tdd_id, [r.plan_id for r in runs], [r.work_order for r in runs]),
            )
            return [_run_row(r) for r in await cur.fetchall()]

    @cached_read
    async def dev_queue(self, tdd_id: UUID) -> DevQueueRow | None:
        async with self._read() as conn:
            cur = await conn.execute(
                self._q("SELECT * FROM {s}.dev_queue WHERE tdd_id = %s"), (tdd_id,)
            )
            found = await cur.fetchone()
        return None if found is None else DevQueueRow(**found)

    @cached_read
    async def started_queues(self) -> list[DevQueueRow]:
        async with self._read() as conn:
            cur = await conn.execute(self._q("SELECT * FROM {s}.dev_queue ORDER BY tdd_id"))
            return [DevQueueRow(**r) for r in await cur.fetchall()]

    async def set_paused(self, tdd_id: UUID, paused: bool) -> None:
        async with self._tx() as conn:
            await conn.execute(
                self._q("UPDATE {s}.dev_queue SET paused = %s WHERE tdd_id = %s"),
                (paused, tdd_id),
            )

    @cached_read
    async def dev_runs(self, tdd_id: UUID) -> list[DevRunRow]:
        async with self._read() as conn:
            cur = await conn.execute(
                self._q(
                    f"SELECT {_DEV_RUN} FROM {{s}}.dev_run WHERE tdd_id = %s ORDER BY created_at, id"
                ),
                (tdd_id,),
            )
            return [_run_row(r) for r in await cur.fetchall()]

    @cached_read
    async def dev_run(self, run_id: UUID) -> DevRunRow | None:
        async with self._read() as conn:
            cur = await conn.execute(
                self._q(f"SELECT {_DEV_RUN} FROM {{s}}.dev_run WHERE id = %s"), (run_id,)
            )
            found = await cur.fetchone()
        return None if found is None else _run_row(found)

    @cached_read
    async def merged_tests(self, repo_id: UUID) -> list[MergedTests]:
        async with self._read() as conn:
            cur = await conn.execute(
                self._q(
                    "SELECT r.id AS run_id, r.plan_id, r.component, r.merged_at,"
                    " COALESCE(r.report->'tests', '[]') AS tests,"
                    " COALESCE(e.results, '[]') AS places"
                    " FROM {s}.dev_run r LEFT JOIN LATERAL (SELECT detail->'results' AS results"
                    " FROM {s}.dev_event WHERE run_id = r.id AND kind = 'earlier_tests'"
                    " ORDER BY id DESC LIMIT 1) e ON true"
                    " WHERE r.repo_id = %s AND r.state = 'merged' AND r.merged_at IS NOT NULL"
                    " ORDER BY r.merged_at, r.id"
                ),
                (repo_id,),
            )
            return [MergedTests(**r) for r in await cur.fetchall()]

    @cached_read
    async def brief_due(self, run_id: UUID) -> bool:
        async with self._read() as conn:
            cur = await conn.execute(
                self._q(
                    f"SELECT EXISTS (SELECT 1 FROM {{s}}.dev_run d WHERE d.id = %s AND {_due_brief('d')})"
                ),
                (run_id,),
            )
            return bool((await _one(cur))["exists"])

    @cached_read
    async def fix_due(self, run_id: UUID) -> bool:
        async with self._read() as conn:
            cur = await conn.execute(
                self._q(
                    f"SELECT EXISTS (SELECT 1 FROM {{s}}.dev_run d WHERE d.id = %s AND {_due_fix('d')})"
                ),
                (run_id,),
            )
            return bool((await _one(cur))["exists"])

    async def ask_round(self, run_id: UUID, event: NewEvent | None) -> None:
        async with self._tx() as conn:
            await conn.execute(
                self._q("UPDATE {s}.dev_run SET asked = true WHERE id = %s"), (run_id,)
            )
            if event is not None:
                await self._insert_event(conn, run_id, event)

    async def ask_decision_check(self, run_id: UUID, seen: Mapping[UUID, Sequence[str]]) -> None:
        async with self._tx() as conn:
            for finding_id, tried in seen.items():
                await conn.execute(
                    self._q(
                        "UPDATE {s}.dev_finding SET detail = detail || jsonb_build_object('tried', %s)"
                        " WHERE id = %s AND run_id = %s"
                    ),
                    (Jsonb(list(tried)), finding_id, run_id),
                )
            await conn.execute(
                self._q("UPDATE {s}.dev_run SET check_asked = true WHERE id = %s"), (run_id,)
            )

    async def defer_finding(self, finding_id: UUID, deferral: NewDeferral, event: NewEvent) -> None:
        async with self._tx() as conn:
            await conn.execute(
                self._q("UPDATE {s}.dev_finding SET state = 'deferred' WHERE id = %s"),
                (finding_id,),
            )
            await conn.execute(
                self._q(
                    "INSERT INTO {s}.decision_deferral (id, decision_id, repo_id, module_id, path,"
                    " line, quote, difference, reason, run_id, finding_id, tdd_id, work_order,"
                    " deferred_by) VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)"
                ),
                (
                    uuid4(), deferral.decision_id, deferral.repo_id, deferral.module_id,
                    deferral.path, deferral.line, deferral.quote, deferral.difference,
                    deferral.reason, deferral.run_id, finding_id, deferral.tdd_id,
                    deferral.work_order, deferral.deferred_by,
                ),
            )  # fmt: skip
            await self._insert_event(conn, deferral.run_id, event)

    @cached_read
    async def open_deferrals(self, repo_id: UUID) -> list[DeferralRow]:
        return await self._deferrals("x.repo_id = %s", repo_id, "x.deferred_at, x.id")

    @cached_read
    async def deferrals_of(self, decision_ids: Sequence[UUID]) -> list[DeferralRow]:
        return await self._deferrals(
            "x.decision_id = ANY(%s)", list(decision_ids), "x.deferred_at DESC, x.id"
        )

    async def _deferrals(self, where: str, value: object, order: str) -> list[DeferralRow]:
        async with self._read() as conn:
            cur = await conn.execute(
                self._q(
                    f"SELECT {_DEFERRAL} FROM {{s}}.decision_deferral x JOIN {{s}}.dev_run r"
                    f" ON r.id = x.run_id WHERE x.closed_at IS NULL AND r.state <> 'closed'"
                    f" AND {where} ORDER BY {order}"
                ),
                (value,),
            )
            return [DeferralRow(**r) for r in await cur.fetchall()]

    async def close_deferral(self, deferral_id: UUID) -> None:
        async with self._tx() as conn:
            cur = await conn.execute(
                self._q(
                    "UPDATE {s}.decision_deferral SET closed_at = COALESCE(closed_at, now())"
                    " WHERE id = %s"
                ),
                (deferral_id,),
            )
            if cur.rowcount == 0:
                raise LookupError(f"no deferral {deferral_id}")

    async def halt_development(self, tdd_id: UUID) -> bool:
        async with self._tx() as conn:
            await self._lock_takers(conn)
            cur = await conn.execute(
                self._q("SELECT 1 FROM {s}.dev_run WHERE tdd_id = %s AND state = ANY(%s) LIMIT 1"),
                (tdd_id, list(ACTIVE)),
            )
            if await cur.fetchone() is not None:
                return False
            await conn.execute(
                self._q("UPDATE {s}.dev_queue SET paused = true WHERE tdd_id = %s"), (tdd_id,)
            )
        return True

    async def _lock_takers(self, conn: Conn) -> None:
        await conn.execute(
            "SELECT pg_advisory_xact_lock(hashtext(%s))", (f"dev_run:{self.schema_name}",)
        )

    async def take_waiting(self, parallel: int, *, skip: Collection[UUID] = ()) -> DevRunRow | None:
        # a round (or a gate-only pass) is taken only when no review, check or brief is due first
        other = f"NOT {_due_review('d')} AND NOT {_due_check('d')} AND NOT {_due_brief('d')}"
        async with self._tx() as conn:
            # The limit is a count over rows, which a row lock cannot hold: one lock for all takers.
            await self._lock_takers(conn)
            # A PR review, a decision check, a due PR run, a brief, a coded run, then a waiting
            # one: the nearer a run is to done, the sooner it frees its slot. The PR run's round
            # counts in this same UPDATE;
            # a due finding always makes a round (under `CAP`, or asked), the gate-only pass and
            # the PR review need none. `asked` ends with the take for `fixing`: one ask, one round.
            cur = await conn.execute(
                self._q(
                    "UPDATE {s}.dev_run d SET started_at = COALESCE(started_at, now()),"
                    " state = CASE d.state WHEN 'pr_open' THEN CASE"
                    f" WHEN {_due_review('d')} THEN 'pr_review'"
                    f" WHEN {_due_check('d')} THEN 'pr_decisions'"
                    f" WHEN {_due_brief('d')} THEN 'pr_brief' ELSE 'fixing' END"
                    " WHEN 'coded' THEN 'review' ELSE 'coding' END,"
                    " rounds_post = rounds_post + CASE WHEN d.state = 'pr_open'"
                    f" AND {other}"
                    f" AND (d.asked OR d.rounds_post < %s) AND {_due_finding('d')} THEN 1 ELSE 0 END,"
                    " asked = asked AND NOT (d.state = 'pr_open'"
                    f" AND {other}),"
                    f" check_asked = check_asked AND NOT {_due_check('d')}"
                    " WHERE id = (SELECT r.id FROM {s}.dev_run r JOIN {s}.dev_queue q USING (tdd_id)"
                    " WHERE NOT q.paused AND NOT r.id = ANY(%s) AND (r.state = ANY(%s)"
                    f" OR {_due_fix('r')} OR {_due_review('r')} OR {_due_check('r')} OR {_due_brief('r')})"
                    " AND (SELECT count(*) FROM {s}.dev_run"
                    " WHERE state = ANY(%s)) < %s"
                    f" ORDER BY CASE WHEN {_due_review('r')} THEN 0 WHEN {_due_check('r')} THEN 1"
                    f" WHEN {_due_fix('r')} THEN 2 WHEN {_due_brief('r')} THEN 3"
                    " WHEN r.state = 'coded' THEN 4 ELSE 5 END,"
                    " r.created_at, r.id LIMIT 1)"
                    f" RETURNING {_DEV_RUN}"
                ),
                (CAP, list(skip), ["coded", "waiting"], list(ACTIVE), parallel),
            )
            found = await cur.fetchone()
        return None if found is None else _run_row(found)

    async def change_run(
        self, run_id: UUID, expect: RunState, state: RunState, event: NewEvent | None,
        **fields: object,
    ) -> bool:  # fmt: skip
        if unknown := set(fields) - _RUN_FIELDS:
            raise ValueError(f"no such field: {', '.join(sorted(unknown))}")
        sets = [sql.SQL("state = %s")] + [
            sql.SQL("{} = %s").format(sql.Identifier(k)) for k in fields
        ]
        if record := fields.get("integration"):
            stored = asdict(cast(IntegrationRecord, record))
            stored["plan_revision_id"] = str(stored["plan_revision_id"])
            fields["integration"] = Jsonb(stored)
        values = [
            state,
            *(
                _json(v) if k in ("report", "verdict_reasons", "brief") else v
                for k, v in fields.items()
            ),
        ]
        async with self._tx() as conn:
            cur = await conn.execute(
                sql.SQL("UPDATE {s}.dev_run SET {sets} WHERE id = %s AND state = %s").format(
                    s=self._schema, sets=sql.SQL(", ").join(sets)
                ),
                (*values, run_id, expect),
            )
            if cur.rowcount == 0:
                return False
            if event is not None:
                await self._insert_event(conn, run_id, event)
        return True

    async def add_event(self, run_id: UUID, event: NewEvent) -> None:
        async with self._tx() as conn:
            await self._insert_event(conn, run_id, event)

    async def _insert_event(self, conn: Conn, run_id: UUID, event: NewEvent) -> None:
        await conn.execute(
            self._q(
                "INSERT INTO {s}.dev_event (run_id, actor, kind, sha, detail)"
                " VALUES (%s, %s, %s, %s, %s)"
            ),
            (run_id, event.actor, event.kind, event.sha, Jsonb(event.detail)),
        )

    @cached_read
    async def dev_events(self, run_id: UUID) -> list[DevEventRow]:
        async with self._read() as conn:
            cur = await conn.execute(
                self._q(
                    "SELECT id, run_id, at, actor, kind, sha, detail FROM {s}.dev_event"
                    " WHERE run_id = %s ORDER BY id"
                ),
                (run_id,),
            )
            return [DevEventRow(**r) for r in await cur.fetchall()]

    async def interrupt_runs(self, reason: str) -> int:
        # a round, a review or a brief after the PR: back to polling
        keep = (
            "(state = 'fixing' AND pr_number IS NOT NULL"
            " OR state IN ('pr_review', 'pr_brief', 'pr_decisions'))"
        )
        async with self._tx() as conn:
            cur = await conn.execute(
                self._q(
                    "WITH moved AS (UPDATE {s}.dev_run SET"
                    f" state = CASE WHEN {keep} THEN 'pr_open' ELSE 'interrupted' END,"
                    f" stop_reason = CASE WHEN {keep} THEN stop_reason ELSE %s END,"
                    f" ended_at = CASE WHEN {keep} THEN ended_at ELSE now() END,"
                    # the take cleared the ask: without it, no round past the cap is due, also not
                    # for a note or a sent-back finding of the last round under it
                    " check_asked = check_asked OR state = 'pr_decisions',"
                    " asked = asked OR state = 'fixing' AND pr_number IS NOT NULL"
                    " AND (rounds_post > %s OR rounds_post = %s AND EXISTS (SELECT 1"
                    " FROM {s}.dev_finding f WHERE f.run_id = dev_run.id AND f.state = 'open'"
                    " AND (f.source = 'owner' OR f.detail->>'refused' = 'true')))"
                    " WHERE state = ANY(%s) RETURNING id)"
                    " INSERT INTO {s}.dev_event (run_id, actor, kind, detail)"
                    " SELECT id, 'meridian', 'interrupted', %s FROM moved"
                ),
                (reason, CAP, CAP, list(ACTIVE), Jsonb({"reason": reason})),
            )
            await conn.execute(
                self._q(
                    "UPDATE {s}.start_check SET state = 'interrupted', ended_at = now()"
                    " WHERE state = 'running'"
                )
            )
            return cur.rowcount

    async def add_findings(
        self, run_id: UUID, findings: Sequence[NewFinding], *, round: int, sha: str | None,
        actor: str, stage: Literal["pre_pr", "pr"] = "pre_pr",
    ) -> list[FindingRow]:  # fmt: skip
        rows: list[FindingRow] = []
        async with self._tx() as conn:
            for f in findings:
                cur = await conn.execute(
                    self._q(
                        "INSERT INTO {s}.dev_finding (id, run_id, stage, round, source, severity,"
                        " path, line, quote, scenario, why, detail, state, raised_sha)"
                        " VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, 'open', %s)"
                        f" RETURNING {_FINDING}"
                    ),
                    (
                        uuid4(), run_id, stage, round, f.source, f.severity, f.path, f.line, f.quote,
                        f.scenario, f.why, Jsonb(f.detail), sha,
                    ),
                )  # fmt: skip
                row = await _one(cur)
                rows.append(FindingRow(**row))
                await self._insert_event(
                    conn, run_id,
                    NewEvent(actor, "finding", sha, {"finding": str(row["id"]), "round": round}),
                )  # fmt: skip
        return rows

    @cached_read
    async def findings(self, run_id: UUID) -> list[FindingRow]:
        async with self._read() as conn:
            cur = await conn.execute(
                self._q(
                    f"SELECT {_FINDING} FROM {{s}}.dev_finding WHERE run_id = %s"
                    " ORDER BY created_at, id"
                ),
                (run_id,),
            )
            return [FindingRow(**r) for r in await cur.fetchall()]

    async def set_finding(
        self, finding_id: UUID, state: FindingState, *, closed_sha: str | None = None,
        dispute: str | None = None, answer: str | None = None, stage: Literal["pr"] | None = None,
    ) -> None:  # fmt: skip
        async with self._tx() as conn:
            await conn.execute(
                self._q(
                    "UPDATE {s}.dev_finding SET state = %s, closed_sha = COALESCE(%s, closed_sha),"
                    " dispute = COALESCE(%s, dispute), answer = COALESCE(%s, answer),"
                    " stage = COALESCE(%s, stage) WHERE id = %s"
                ),
                (state, closed_sha, dispute, answer, stage, finding_id),
            )

    async def set_finding_detail(
        self, finding_id: UUID, scenario: str, detail: Mapping[str, object], *,
        place: tuple[str, int, str] | None = None,
    ) -> None:  # fmt: skip
        async with self._tx() as conn:
            await conn.execute(
                self._q(
                    "UPDATE {s}.dev_finding SET scenario = %s, detail = %s,"
                    " path = COALESCE(%s, path), line = COALESCE(%s, line),"
                    " quote = COALESCE(%s, quote) WHERE id = %s"
                ),
                (scenario, Jsonb(detail), *(place or (None, None, None)), finding_id),
            )

    # -- outside problems --------------------------------------------------

    @cached_read
    async def problems(self, keys: Collection[str]) -> dict[str, ProblemRow]:
        async with self._read() as conn:
            cur = await conn.execute(
                self._q("SELECT * FROM {s}.outside_problem WHERE key = ANY(%s)"), (list(keys),)
            )
            return {r["key"]: ProblemRow(**r) for r in await cur.fetchall()}

    async def write_problem(self, row: ProblemRow, event: NewEvent | None) -> None:
        values = {k: v for k, v in asdict(row).items() if k != "decided_at"}
        names = ", ".join(values)
        async with self._tx() as conn:
            await conn.execute(
                self._q(
                    f"INSERT INTO {{s}}.outside_problem ({names})"
                    f" VALUES ({', '.join(['%s'] * len(values))}) ON CONFLICT (key) DO UPDATE SET"
                    + ", ".join(f" {n} = EXCLUDED.{n}" for n in values if n != "key")
                    + ", decided_at = clock_timestamp()"
                ),
                tuple(values.values()),
            )
            if event is not None:
                await self._insert_event(conn, row.run_id, event)

    # -- start checks ------------------------------------------------------

    @cached_read
    async def start_checks(self, tdd_id: UUID) -> list[StartCheckRow]:
        async with self._read() as conn:
            cur = await conn.execute(
                self._q("SELECT * FROM {s}.start_check WHERE tdd_id = %s ORDER BY created_at, id"),
                (tdd_id,),
            )
            return [StartCheckRow(**r) for r in await cur.fetchall()]

    async def add_start_check(
        self, tdd_id: UUID, repo_id: UUID, actor: str
    ) -> StartCheckRow | None:
        async with self._tx() as conn:
            cur = await conn.execute(
                self._q(
                    "INSERT INTO {s}.start_check (id, tdd_id, repo_id, state, actor)"
                    " VALUES (%s, %s, %s, 'waiting', %s) ON CONFLICT (tdd_id, repo_id)"
                    " WHERE state IN ('waiting', 'running') DO NOTHING RETURNING *"
                ),
                (uuid4(), tdd_id, repo_id, actor),
            )
            found = await cur.fetchone()
        return None if found is None else StartCheckRow(**found)

    async def take_start_check(self) -> StartCheckRow | None:
        async with self._tx() as conn:
            # "none is running" is a read over rows, which a row lock cannot hold
            await self._lock_takers(conn)
            cur = await conn.execute(
                self._q(
                    "UPDATE {s}.start_check SET state = 'running', started_at = now()"
                    " WHERE id = (SELECT c.id FROM {s}.start_check c"
                    " JOIN {s}.dev_queue q USING (tdd_id)"
                    " WHERE c.state = 'waiting' AND NOT q.paused AND NOT EXISTS"
                    " (SELECT 1 FROM {s}.start_check WHERE state = 'running')"
                    " ORDER BY c.created_at, c.id LIMIT 1) RETURNING *"
                )
            )
            found = await cur.fetchone()
        return None if found is None else StartCheckRow(**found)

    async def end_start_check(
        self, check_id: UUID, state: StartState, *, sha: str | None, reason: str | None, output: str
    ) -> None:
        async with self._tx() as conn:
            await conn.execute(
                self._q(
                    "UPDATE {s}.start_check SET state = %s, sha = %s, reason = %s, output = %s,"
                    " ended_at = now() WHERE id = %s AND state = 'running'"
                ),
                (state, sha, reason, output, check_id),
            )

    async def skip_start_check(self, check_id: UUID, actor: str) -> bool:
        async with self._tx() as conn:
            cur = await conn.execute(
                self._q(
                    "UPDATE {s}.start_check SET state = 'skipped', skipped_by = %s"
                    " WHERE id = %s AND state = 'red'"
                ),
                (actor, check_id),
            )
            return cur.rowcount == 1

    async def lock_development(self) -> Callable[[], Awaitable[None]] | None:
        # A session lock on its own connection, out of the pool: the close releases it, also
        # when the process dies. The key is the schema's: another schema has other runs.
        conn = await psycopg.AsyncConnection.connect(self._dsn, autocommit=True)
        try:
            cur = await conn.execute(
                "SELECT pg_try_advisory_lock(hashtext(%s))", (f"{self.schema_name}.development",)
            )
            row = await cur.fetchone()
        except BaseException:
            await conn.close()
            raise
        if row is not None and row[0]:
            return conn.close
        await conn.close()
        return None

    # -- suggestions -------------------------------------------------------

    @cached_read
    async def suggestions(self, document_id: UUID) -> list[SuggestionRow]:
        async with self._read() as conn:
            cur = await conn.execute(
                self._q(
                    f"SELECT {_SUGGESTION} FROM {{s}}.suggestion WHERE document_id = %s"
                    " ORDER BY state <> 'waiting', created_at, ordinal, id"
                ),
                (document_id,),
            )
            return [SuggestionRow(**r) for r in await cur.fetchall()]

    @cached_read
    async def get_suggestion(self, suggestion_id: UUID) -> SuggestionRow | None:
        async with self._read() as conn:
            cur = await conn.execute(
                self._q(f"SELECT {_SUGGESTION} FROM {{s}}.suggestion WHERE id = %s"),
                (suggestion_id,),
            )
            found = await cur.fetchone()
            return None if found is None else SuggestionRow(**found)

    async def _insert_suggestions(
        self,
        conn: Conn,
        document_id: UUID,
        base_revision_id: UUID,
        suggestions: Sequence[NewSuggestion],
        run_id: UUID,
    ) -> list[SuggestionRow]:
        rows = []
        for suggestion in suggestions:
            cur = await conn.execute(
                self._q(
                    "INSERT INTO {s}.suggestion (id, document_id, run_id, base_revision_id,"
                    " ordinal, reason, changes, read_hashes)"
                    f" VALUES (%s, %s, %s, %s, %s, %s, %s, %s) RETURNING {_SUGGESTION}"
                ),
                (
                    suggestion.id,
                    document_id,
                    run_id,
                    base_revision_id,
                    suggestion.ordinal,
                    suggestion.reason,
                    Jsonb(suggestion.changes),
                    Jsonb(suggestion.read_hashes),
                ),
            )
            rows.append(SuggestionRow(**await _one(cur)))
        return rows

    async def insert_suggestions(
        self,
        document_id: UUID,
        base_revision_id: UUID,
        suggestions: Sequence[NewSuggestion],
        threads: Sequence[tuple[NewThread, NewThreadMessage]],
        closes: Sequence[ThreadClose] = (),
        replies: Sequence[NewThreadMessage] = (),
        *,
        run_id: UUID,
        attempts: int,
        usage: dict[str, object] | None,
    ) -> list[SuggestionRow]:
        async with self._tx() as conn:
            await self._lock(conn, document_id)
            await self._refuse_foreign_run(conn, document_id, run_id)
            latest = await self._latest_revision(conn, document_id)
            if latest is None or latest.id != base_revision_id:
                raise StaleBase(f"revision {base_revision_id} is not the latest revision")
            rows = await self._insert_suggestions(
                conn, document_id, base_revision_id, suggestions, run_id
            )
            for thread, first_message in threads:
                await self._insert_thread(conn, thread)
                await self._insert_message(conn, first_message)
            for reply in replies:
                await self._insert_message(conn, reply)
            for close in closes:  # computed before the transaction, as a composite's are
                await self._close(conn, close, settled_is_done=True)
            await self._succeed_run(conn, run_id, document_id, attempts, usage)
            return rows

    async def accept_suggestion(
        self,
        suggestion_id: UUID,
        revision: NewRevision,
        thread_closes: Sequence[ThreadClose],
        thread_reanchors: Sequence[ThreadReanchor] = (),
    ) -> RevisionRow:
        async with self._tx() as conn:
            await self._lock_suggestion_document(conn, suggestion_id)
            latest = await self._latest_seq_is_base(conn, revision)
            row = await self._write_revision(
                conn, revision, latest, thread_closes, thread_reanchors
            )
            await self._decide(
                conn, suggestion_id, "state = 'accepted', accepted_revision_id = %s", row.id
            )
            return row

    async def reject_suggestion(self, suggestion_id: UUID, reason: str) -> None:
        async with self._tx() as conn:
            await self._lock_suggestion_document(conn, suggestion_id)
            await self._decide(conn, suggestion_id, "state = 'rejected', state_reason = %s", reason)

    async def _lock_suggestion_document(self, conn: Conn, suggestion_id: UUID) -> None:
        """The document lock and the run lock for the suggestion's document."""
        cur = await conn.execute(
            self._q("SELECT document_id FROM {s}.suggestion WHERE id = %s"), (suggestion_id,)
        )
        if (found := await cur.fetchone()) is None:
            raise LookupError(f"no suggestion {suggestion_id}")
        await self._lock(conn, found["document_id"])
        await self._refuse_foreign_run(conn, found["document_id"], None)

    async def _decide(self, conn: Conn, suggestion_id: UUID, assign: str, value: object) -> None:
        """Set `assign` (one `%s`) on a waiting suggestion; `ValueError` when it is not."""
        cur = await conn.execute(
            self._q(
                f"UPDATE {{s}}.suggestion SET {assign}, decided_at = now()"
                " WHERE id = %s AND state = 'waiting'"
            ),
            (value, suggestion_id),
        )
        if cur.rowcount == 0:
            raise ValueError(f"suggestion {suggestion_id} is not waiting")

    # -- systems -----------------------------------------------------------

    async def create_system(self, name: str, issues_url: str | None) -> SystemRow:
        async with self._tx() as conn:
            return await insert_system(self, conn, name, issues_url)

    async def update_system(self, system_id: UUID, name: str, issues_url: str | None) -> SystemRow:
        async with self._tx() as conn:
            try:
                cur = await conn.execute(
                    self._q(
                        "UPDATE {s}.system SET name = %s, issues_url = %s WHERE id = %s"
                        " RETURNING " + _SYSTEM_COLS
                    ),
                    (name, issues_url, system_id),
                )
            except psycopg.errors.UniqueViolation as exc:
                raise NameTaken(name) from exc
            if (found := await cur.fetchone()) is None:
                raise LookupError(f"no system {system_id}")
            return SystemRow(**found)

    async def delete_system(self, system_id: UUID) -> None:
        async with self._tx() as conn:
            await conn.execute(self._q("DELETE FROM {s}.system WHERE id = %s"), (system_id,))

    @cached_read
    async def systems(self) -> list[SystemRow]:
        async with self._read() as conn:
            cur = await conn.execute(
                self._q("SELECT " + _SYSTEM_COLS + " FROM {s}.system ORDER BY name")
            )
            return [SystemRow(**r) for r in await cur.fetchall()]

    @cached_read
    async def system(self, system_id: UUID) -> SystemRow | None:
        async with self._read() as conn:
            cur = await conn.execute(
                self._q("SELECT " + _SYSTEM_COLS + " FROM {s}.system WHERE id = %s"),
                (system_id,),
            )
            found = await cur.fetchone()
            return None if found is None else SystemRow(**found)

    async def _url_taken(self, conn: Conn, url: str, own: UUID | None = None) -> None:
        """`NameTaken` when another repo has `url` and the repo `own` does not have it already:
        no index holds a URL unique, since the migration of 0048 can keep two rows of one URL."""
        cur = await conn.execute(
            self._q(
                "SELECT 1 FROM {s}.repo WHERE url = %s AND id IS DISTINCT FROM %s"
                " AND NOT EXISTS (SELECT 1 FROM {s}.repo WHERE id = %s AND url = %s)"
            ),
            (url, own, own, url),
        )
        if await cur.fetchone() is not None:
            raise NameTaken(url)

    async def add_repo(self, url: str, branch: str, issues_url: str | None, name: str) -> RepoRow:
        async with self._tx() as conn:
            await self._url_taken(conn, url)
            try:
                cur = await conn.execute(
                    self._q(
                        "INSERT INTO {s}.repo (id, url, branch, issues_url, name)"
                        " VALUES (%s, %s, %s, %s, %s) RETURNING " + _REPO_COLS
                    ),
                    (uuid4(), url, branch, issues_url, name),
                )
            except psycopg.errors.UniqueViolation as exc:
                raise NameTaken(name) from exc
            return RepoRow(**await _one(cur))

    async def update_repo(
        self, repo_id: UUID, url: str, branch: str, issues_url: str | None, name: str
    ) -> RepoRow:
        async with self._tx() as conn:
            await self._url_taken(conn, url, repo_id)
            try:
                cur = await conn.execute(
                    self._q(
                        "UPDATE {s}.repo SET url = %s, branch = %s, issues_url = %s, name = %s,"
                        # the check fields belong to the old URL: the right side sees the old row
                        " check_command = CASE WHEN url = %s THEN check_command END,"
                        " check_proposed = CASE WHEN url = %s THEN check_proposed END,"
                        " has_ci = CASE WHEN url = %s THEN has_ci END,"
                        " check_confirmed_at = CASE WHEN url = %s THEN check_confirmed_at END,"
                        " start_command = CASE WHEN url = %s THEN start_command END,"
                        " start_confirmed_at = CASE WHEN url = %s THEN start_confirmed_at END"
                        " WHERE id = %s RETURNING " + _REPO_COLS
                    ),
                    (url, branch, issues_url, name, url, url, url, url, url, url, repo_id),
                )
            except psycopg.errors.UniqueViolation as exc:
                raise NameTaken(name) from exc
            if (found := await cur.fetchone()) is None:
                raise LookupError(f"no repo {repo_id}")
            return RepoRow(**found)

    async def propose_check(self, repo_id: UUID, url: str, proposed: dict[str, object]) -> None:
        async with self._tx() as conn:
            await conn.execute(
                self._q("UPDATE {s}.repo SET check_proposed = %s WHERE id = %s AND url = %s"),
                (_json(proposed), repo_id, url),
            )

    async def confirm_check(
        self, repo_id: UUID, command: str, has_ci: bool, start_command: str | None = None
    ) -> RepoRow:
        async with self._tx() as conn:
            cur = await conn.execute(
                self._q(
                    "UPDATE {s}.repo SET check_command = %s, has_ci = %s,"
                    " check_confirmed_at = now(), start_command = %s::text,"
                    # the right side sees the old row
                    " start_confirmed_at = CASE WHEN %s::text IS NULL THEN NULL"
                    " WHEN start_command IS DISTINCT FROM %s::text THEN now()"
                    " ELSE start_confirmed_at END WHERE id = %s RETURNING " + _REPO_COLS
                ),
                (command, has_ci, start_command, start_command, start_command, repo_id),
            )
            if (found := await cur.fetchone()) is None:
                raise LookupError(f"no repo {repo_id}")
            return RepoRow(**found)

    async def remove_repo(self, repo_id: UUID) -> list[str]:
        async with self._tx() as conn:
            cur = await conn.execute(
                self._q(
                    "SELECT DISTINCT s.name FROM {s}.system_module sm"
                    " JOIN {s}.module m ON m.id = sm.module_id"
                    " JOIN {s}.system s ON s.id = sm.system_id"
                    " WHERE m.repo_id = %s ORDER BY s.name"
                ),
                (repo_id,),
            )
            if names := [r["name"] for r in await cur.fetchall()]:
                return names
            cur = await conn.execute(
                self._q(
                    "SELECT 1 FROM {s}.repo_scan WHERE repo_id = %s"
                    " AND state IN ('queued', 'running')"
                ),
                (repo_id,),
            )
            if await cur.fetchone() is not None:
                raise ScanActive(str(repo_id))
            await conn.execute(self._q("DELETE FROM {s}.repo WHERE id = %s"), (repo_id,))
            return []

    @cached_read
    async def repos(self) -> list[RepoRow]:
        async with self._read() as conn:
            cur = await conn.execute(
                self._q("SELECT " + _REPO_COLS + " FROM {s}.repo ORDER BY name")
            )
            return [RepoRow(**r) for r in await cur.fetchall()]

    @cached_read
    async def repo(self, repo_id: UUID) -> RepoRow | None:
        async with self._read() as conn:
            cur = await conn.execute(
                self._q("SELECT " + _REPO_COLS + " FROM {s}.repo WHERE id = %s"), (repo_id,)
            )
            found = await cur.fetchone()
            return None if found is None else RepoRow(**found)

    @cached_read
    async def modules(self, repo_ids: list[UUID]) -> list[ModuleRow]:
        async with self._read() as conn:
            cur = await conn.execute(
                self._q(
                    "SELECT " + _MODULE_COLS + " FROM {s}.module"
                    " WHERE repo_id = ANY(%s) ORDER BY repo_id, name"
                ),
                (repo_ids,),
            )
            return [ModuleRow(**r) for r in await cur.fetchall()]

    @cached_read
    async def systems_of_modules(self, module_ids: list[UUID]) -> dict[UUID, list[SystemRow]]:
        async with self._read() as conn:
            cur = await conn.execute(
                self._q(
                    "SELECT m.module_id, "
                    + ", ".join(f"s.{c}" for c in _SYSTEM_FIELDS)
                    + " FROM {s}.system_module m JOIN {s}.system s ON s.id = m.system_id"
                    " WHERE m.module_id = ANY(%s) ORDER BY s.name"
                ),
                (module_ids,),
            )
            found: dict[UUID, list[SystemRow]] = {m: [] for m in module_ids}
            for r in await cur.fetchall():
                found[r["module_id"]].append(SystemRow(**{c: r[c] for c in _SYSTEM_FIELDS}))
            return found

    @cached_read
    async def members(self, system_id: UUID) -> list[UUID]:
        async with self._read() as conn:
            cur = await conn.execute(
                self._q(
                    "SELECT m.id FROM {s}.system_module sm JOIN {s}.module m ON m.id = sm.module_id"
                    " WHERE sm.system_id = %s ORDER BY m.name"
                ),
                (system_id,),
            )
            return [r["id"] for r in await cur.fetchall()]

    @cached_read
    async def module(self, module_id: UUID) -> ModuleRow | None:
        async with self._read() as conn:
            cur = await conn.execute(
                self._q("SELECT " + _MODULE_COLS + " FROM {s}.module WHERE id = %s"), (module_id,)
            )
            found = await cur.fetchone()
            return None if found is None else ModuleRow(**found)

    async def _locked_module(self, conn: Conn, module_id: UUID) -> ModuleRow:
        """The module, locked until the transaction ends: two acts on it run one at a time."""
        cur = await conn.execute(
            self._q("SELECT " + _MODULE_COLS + " FROM {s}.module WHERE id = %s FOR UPDATE"),
            (module_id,),
        )
        if (found := await cur.fetchone()) is None:
            raise LookupError(f"No module {module_id}")
        return ModuleRow(**found)

    async def _set_module(
        self, conn: Conn, module_id: UUID, assign: str, params: tuple[object, ...], name: str
    ) -> ModuleRow:
        try:
            cur = await conn.execute(
                self._q(
                    f"UPDATE {{s}}.module SET {assign} WHERE id = %s RETURNING " + _MODULE_COLS
                ),
                (*params, module_id),
            )
        except psycopg.errors.UniqueViolation as exc:
            raise NameTaken(name) from exc
        return ModuleRow(**await _one(cur))

    async def insert_module(
        self, repo_id: UUID, name: str, path: str, kind: ModuleKind
    ) -> ModuleRow:
        async with self._tx() as conn:
            try:
                cur = await conn.execute(
                    self._q(
                        "INSERT INTO {s}.module (id, repo_id, name, path, kind, kind_source, state)"
                        " VALUES (%s, %s, %s, %s, %s, 'person', 'confirmed') RETURNING "
                        + _MODULE_COLS
                    ),
                    (uuid4(), repo_id, name, path, kind),
                )
            except psycopg.errors.UniqueViolation as exc:
                raise NameTaken(name) from exc
            return ModuleRow(**await _one(cur))

    async def update_module(
        self,
        module_id: UUID,
        *,
        name: str,
        kind: ModuleKind | None,
        kind_source: Literal["scan", "person"] | None,
        state: ModuleState,
        was: ModuleState,
    ) -> ModuleRow:
        async with self._tx() as conn:
            if (await self._locked_module(conn, module_id)).state != was:
                raise ValueError("The module changed meanwhile: read the page again")
            return await self._set_module(
                conn,
                module_id,
                "name = %s, kind = %s, kind_source = %s, state = %s",
                (name, kind, kind_source, state),
                name,
            )

    async def confirm_module(self, module_id: UUID, name: str | None) -> ModuleRow:
        async with self._tx() as conn:
            module = await self._locked_module(conn, module_id)
            if module.state != "proposed":
                raise ValueError("Only a proposed module can be confirmed")
            row = await self._set_module(
                conn,
                module_id,
                "name = %s, state = %s, proposed_system_id = NULL",
                (name or module.name, "planned" if is_plan(module) else "confirmed"),
                name or module.name,
            )
            if module.proposed_system_id is not None:  # a deleted system set it to NULL
                await conn.execute(
                    self._q(
                        "INSERT INTO {s}.system_module (system_id, module_id) VALUES (%s, %s)"
                        " ON CONFLICT DO NOTHING"
                    ),
                    (module.proposed_system_id, module_id),
                )
            return row

    async def link_module(self, module_id: UUID, to_module_id: UUID) -> ModuleRow:
        async with self._tx() as conn:
            module = await self._locked_module(conn, module_id)
            found = await self._locked_module(conn, to_module_id)
            if module.state not in ("not_found", "planned"):
                raise ValueError("Only a module not found in the last scan can be linked")
            if (
                found.state != "proposed"
                or module.repo_id is None
                or found.repo_id != module.repo_id
                or is_plan(found)
            ):
                raise ValueError("Link it to a proposed module of the same repo")
            await conn.execute(
                self._q("UPDATE {s}.repo_document SET module_id = %s WHERE module_id = %s"),
                (module_id, to_module_id),
            )
            # first: the key is unique in the repo
            await conn.execute(self._q("DELETE FROM {s}.module WHERE id = %s"), (to_module_id,))
            return await self._set_module(
                conn,
                module_id,
                "key = %s, path = %s, inbound = %s, scan_kind = %s, seen_at = %s,"
                " state = 'confirmed',"
                " kind = CASE WHEN kind_source = 'person' THEN kind ELSE %s END,"
                " kind_source = CASE WHEN kind_source = 'person' THEN 'person' ELSE 'scan' END",
                (
                    found.key, found.path, _json(found.inbound), found.scan_kind, found.seen_at,
                    found.scan_kind,
                ),
                module.name,
            )  # fmt: skip

    async def record_plan(
        self,
        ratification_id: UUID,
        planned_by: UUID,
        new_system: str | None,
        system_name: str | None,
        modules: Sequence[PlannedModule],
    ) -> int:
        async with self._tx() as conn:
            # the first writer holds the row until it commits: a second call waits, then reads it
            cur = await conn.execute(
                self._q(
                    "INSERT INTO {s}.plan_record (ratification_id, document_id, entries)"
                    " VALUES (%s, %s, 0) ON CONFLICT DO NOTHING RETURNING 1"
                ),
                (ratification_id, planned_by),
            )
            if await cur.fetchone() is None:
                cur = await conn.execute(
                    self._q("SELECT entries FROM {s}.plan_record WHERE ratification_id = %s"),
                    (ratification_id,),
                )
                return int((await _one(cur))["entries"])
            made = 0
            if new_system is not None:
                cur = await conn.execute(
                    self._q(
                        "INSERT INTO {s}.system (id, name, state, planned_by)"
                        " VALUES (%s, %s, 'planned', %s) ON CONFLICT (name) DO NOTHING"
                    ),
                    (uuid4(), new_system, planned_by),
                )
                made += cur.rowcount
            note: UUID | None = None
            if system_name is not None:
                cur = await conn.execute(
                    self._q("SELECT id FROM {s}.system WHERE name = %s"), (system_name,)
                )
                if (found := await cur.fetchone()) is not None:
                    note = found["id"]
            for planned in modules:
                cur = await conn.execute(
                    self._q(
                        "INSERT INTO {s}.module (id, repo_id, name, key, path, state,"
                        " proposed_system_id, planned_by, planned_repo)"
                        " SELECT %s, %s, %s, NULL, '', 'proposed', %s, %s, %s WHERE NOT EXISTS"
                        " (SELECT 1 FROM {s}.module WHERE name = %s AND"
                        " (state IN ('confirmed', 'not_found', 'planned') OR planned_by IS NOT NULL))"
                    ),
                    (
                        uuid4(), planned.repo_id, planned.name, note, planned_by,
                        planned.planned_repo, planned.name,
                    ),
                )  # fmt: skip
                made += cur.rowcount
            await conn.execute(
                self._q("UPDATE {s}.plan_record SET entries = %s WHERE ratification_id = %s"),
                (made, ratification_id),
            )
            return made

    @cached_read
    async def plan_record(self, ratification_id: UUID) -> int | None:
        async with self._read() as conn:
            cur = await conn.execute(
                self._q("SELECT entries FROM {s}.plan_record WHERE ratification_id = %s"),
                (ratification_id,),
            )
            found = await cur.fetchone()
            return None if found is None else found["entries"]

    async def confirm_system(self, system_id: UUID) -> SystemRow:
        async with self._tx() as conn:
            cur = await conn.execute(
                self._q(
                    "UPDATE {s}.system SET state = 'confirmed' WHERE id = %s RETURNING "
                    + _SYSTEM_COLS
                ),
                (system_id,),
            )
            if (found := await cur.fetchone()) is None:
                raise LookupError(f"No system {system_id}")
            return SystemRow(**found)

    async def set_module_repo(self, module_id: UUID, repo_id: UUID) -> ModuleRow:
        async with self._tx() as conn:
            module = await self._locked_module(conn, module_id)
            if module.repo_id is not None or not is_plan(module):
                raise ValueError("Only a planned module with no repo can get a repo")
            try:
                return await self._set_module(
                    conn, module_id, "repo_id = %s", (repo_id,), module.name
                )
            except psycopg.errors.ForeignKeyViolation as exc:
                raise LookupError(f"No repo {repo_id}") from exc

    @cached_read
    async def plan_rows(self) -> list[ModuleRow]:
        async with self._read() as conn:
            cur = await conn.execute(
                self._q(
                    "SELECT "
                    + _MODULE_COLS
                    + " FROM {s}.module WHERE repo_id IS NULL ORDER BY name"
                )
            )
            return [ModuleRow(**r) for r in await cur.fetchall()]

    async def retire_module(self, module_id: UUID) -> None:
        async with self._tx() as conn:
            state = (await self._locked_module(conn, module_id)).state
            if state not in ("confirmed", "planned", "not_found"):
                raise ValueError("Only a confirmed, planned or not found module can be retired")
            await conn.execute(
                self._q("UPDATE {s}.module SET state = 'retired' WHERE id = %s"), (module_id,)
            )
            await conn.execute(
                self._q("DELETE FROM {s}.system_module WHERE module_id = %s"), (module_id,)
            )

    async def add_members(self, system_id: UUID, module_ids: list[UUID]) -> None:
        async with self._tx() as conn:
            cur = await conn.execute(
                self._q("SELECT 1 FROM {s}.system WHERE id = %s FOR SHARE"), (system_id,)
            )
            if await cur.fetchone() is None:
                raise LookupError(f"No system {system_id}")
            for module_id in sorted(set(module_ids)):  # one lock order: no deadlock
                module = await self._locked_module(conn, module_id)
                if module.state not in ("confirmed", "not_found"):
                    raise ValueError(f"Confirm {module.name} first")
            await conn.execute(
                self._q(
                    "INSERT INTO {s}.system_module (system_id, module_id)"
                    " SELECT %s, unnest(%s::uuid[]) ON CONFLICT DO NOTHING"
                ),
                (system_id, module_ids),
            )

    async def remove_member(self, system_id: UUID, module_id: UUID) -> None:
        async with self._tx() as conn:
            await conn.execute(
                self._q("DELETE FROM {s}.system_module WHERE system_id = %s AND module_id = %s"),
                (system_id, module_id),
            )

    async def queue_scans(
        self, repo_ids: list[UUID], sextant_version: str | None = None
    ) -> list[ScanRow]:
        async with self._tx() as conn:
            # the lock makes check-then-insert atomic: two callers cannot both pass the check
            await conn.execute(self._q("LOCK TABLE {s}.repo_scan IN EXCLUSIVE MODE"))
            cur = await conn.execute(
                self._q("SELECT 1 FROM {s}.repo_scan WHERE state IN ('queued', 'running') LIMIT 1")
            )
            if await cur.fetchone() is not None:
                raise ScanActive("a scan is queued or running")
            scans: list[ScanRow] = []
            for repo_id in repo_ids:
                cur = await conn.execute(
                    self._q(
                        "INSERT INTO {s}.repo_scan (id, repo_id, state, sextant_version)"
                        " VALUES (%s, %s, 'queued', %s) RETURNING " + _SCAN_COLS
                    ),
                    (uuid4(), repo_id, sextant_version),
                )
                scans.append(ScanRow(**await _one(cur)))
            return scans

    async def start_scan(self, scan_id: UUID) -> None:
        await self._set_scan(
            scan_id, "state = 'running', started_at = now()", (), "state = 'queued'"
        )

    async def fail_scan(self, scan_id: UUID, error: str, commit: str | None = None) -> None:
        await self._set_scan(
            scan_id,
            "state = 'failed', error = %s, commit = %s, finished_at = now()",
            (error, commit),
            "state IN ('queued', 'running')",
        )

    async def _set_scan(
        self, scan_id: UUID, assign: str, params: tuple[object, ...], where: str
    ) -> None:
        async with self._tx() as conn:
            cur = await conn.execute(
                self._q(f"UPDATE {{s}}.repo_scan SET {assign} WHERE id = %s AND {where}"),
                (*params, scan_id),
            )
            if cur.rowcount == 0:
                raise ValueError(f"scan {scan_id} is not in the state this change needs")

    async def finish_scan(
        self,
        scan_id: UUID,
        commit: str,
        sextant_version: str,
        enrich: dict[str, object] | None,
        install_error: str | None,
        modules: list[ScannedModule],
    ) -> None:
        async with self._tx() as conn:
            cur = await conn.execute(
                self._q(
                    "UPDATE {s}.repo_scan SET state = 'succeeded', commit = %s,"
                    " sextant_version = %s, modules = %s, enrich = %s, install_error = %s,"
                    " facts = true, finished_at = now()"
                    " WHERE id = %s AND state = 'running' RETURNING repo_id"
                ),
                (commit, sextant_version, len(modules), _json(enrich), install_error, scan_id),
            )
            if (found := await cur.fetchone()) is None:
                raise ValueError(f"scan {scan_id} is not running")
            repo_id = found["repo_id"]
            cur = await conn.execute(
                self._q(
                    "SELECT " + _MODULE_COLS + " FROM {s}.module WHERE repo_id = %s FOR UPDATE"
                ),
                (repo_id,),
            )
            stored = [ModuleRow(**r) for r in await cur.fetchall()]
            changes = merge_modules(stored, modules)
            names = {m.id: m.name for m in stored}  # a document takes its module's stored name
            await conn.execute(
                self._q("DELETE FROM {s}.module WHERE id = ANY(%s)"), (list(changes.delete),)
            )
            await conn.execute(
                self._q("UPDATE {s}.module SET state = 'not_found' WHERE id = ANY(%s)"),
                (list(changes.not_found),),
            )
            module_ids: dict[str, UUID] = {}  # scanned key → stored row
            for module_id, module, state in changes.update:
                kind = scan_kind(module.inbound)
                await conn.execute(
                    self._q(
                        "UPDATE {s}.module SET key = %s, inbound = %s, scan_kind = %s,"
                        " seen_at = now(), state = %s,"
                        " kind = CASE WHEN kind_source = 'person' THEN kind ELSE %s END,"
                        " kind_source = CASE WHEN kind_source = 'person' THEN 'person'"
                        " ELSE 'scan' END WHERE id = %s"
                    ),
                    (module.key, _json(module.inbound), kind, state, kind, module_id),
                )
                module_ids[module.key] = module_id
            for module in changes.insert:
                module_ids[module.key] = uuid4()
                names[module_ids[module.key]] = module.name
                kind = scan_kind(module.inbound)
                await conn.execute(
                    self._q(
                        "INSERT INTO {s}.module (id, repo_id, name, key, path, kind, kind_source,"
                        " scan_kind, inbound, state, proposed_system_id, seen_at) VALUES"
                        " (%s, %s, %s, %s, %s, %s, 'scan', %s, %s, 'proposed', %s, now())"
                    ),
                    (
                        module_ids[module.key], repo_id, module.name, module.key, module.path,
                        kind, kind, _json(module.inbound), changes.proposed_system_id,
                    ),
                )  # fmt: skip
            await conn.execute(
                self._q("DELETE FROM {s}.repo_document WHERE repo_id = %s"), (repo_id,)
            )
            for position, module in enumerate(modules):
                await conn.execute(
                    self._q(
                        "INSERT INTO {s}.repo_document (id, repo_id, scan_id, module_id, name,"
                        " markdown, position) VALUES (%s, %s, %s, %s, %s, %s, %s)"
                    ),
                    (
                        uuid4(), repo_id, scan_id, module_ids[module.key],
                        names[module_ids[module.key]], module.markdown, position,
                    ),
                )  # fmt: skip

    async def fail_active_scans(self, error: str) -> int:
        async with self._tx() as conn:
            cur = await conn.execute(
                self._q(
                    "UPDATE {s}.repo_scan SET state = 'failed', error = %s, finished_at = now()"
                    " WHERE state IN ('queued', 'running')"
                ),
                (error,),
            )
            return cur.rowcount

    @cached_read
    async def last_scans(
        self, repo_ids: list[UUID]
    ) -> dict[UUID, tuple[ScanRow | None, ScanRow | None]]:
        async with self._read() as conn:
            found: dict[UUID, list[ScanRow | None]] = {r: [None, None] for r in repo_ids}
            for slot, where in ((0, "AND state = 'succeeded'"), (1, "")):
                cur = await conn.execute(
                    self._q(
                        "SELECT DISTINCT ON (repo_id) " + _SCAN_COLS + " FROM {s}.repo_scan"
                        f" WHERE repo_id = ANY(%s) {where} ORDER BY repo_id, queued_at DESC"
                    ),
                    (repo_ids,),
                )
                for r in await cur.fetchall():
                    found[r["repo_id"]][slot] = ScanRow(**r)
            return {repo: (pair[0], pair[1]) for repo, pair in found.items()}

    @cached_read
    async def active_scans(self) -> list[ScanRow]:
        async with self._read() as conn:
            cur = await conn.execute(
                self._q(
                    "SELECT " + _SCAN_COLS + " FROM {s}.repo_scan"
                    " WHERE state IN ('queued', 'running') ORDER BY queued_at"
                )
            )
            return [ScanRow(**r) for r in await cur.fetchall()]

    @cached_read
    async def documents(self, repo_ids: list[UUID]) -> list[DocumentInfo]:
        async with self._read() as conn:
            cur = await conn.execute(
                self._q(
                    "SELECT " + _DOC_COLS + " FROM {s}.repo_document"
                    " WHERE repo_id = ANY(%s) ORDER BY repo_id, position"
                ),
                (repo_ids,),
            )
            return [DocumentInfo(**r) for r in await cur.fetchall()]

    @cached_read
    async def document(self, doc_id: UUID) -> DocumentText | None:
        async with self._read() as conn:
            cur = await conn.execute(
                self._q(
                    "SELECT d.id, d.repo_id, d.scan_id, d.name, octet_length(d.markdown) AS size,"
                    " d.position, d.module_id, d.markdown, s.commit, s.sextant_version, s.finished_at"
                    " FROM {s}.repo_document d JOIN {s}.repo_scan s ON s.id = d.scan_id"
                    " WHERE d.id = %s"
                ),
                (doc_id,),
            )
            if (r := await cur.fetchone()) is None:
                return None
            info = DocumentInfo(**{k: r[k] for k in _DOC_FIELDS})
            return DocumentText(
                info, r["markdown"], r["commit"], r["sextant_version"], r["finished_at"]
            )

    # -- tickets -----------------------------------------------------------

    @cached_read
    async def ticket_links(self, tdd_id: UUID) -> list[TicketLinkRow]:
        async with self._read() as conn:
            cur = await conn.execute(
                self._q(
                    "SELECT " + _TICKET_COLS + " FROM {s}.ticket_link WHERE tdd_id = %s"
                    " ORDER BY work_order, target"
                ),
                (tdd_id,),
            )
            return [TicketLinkRow(**r) for r in await cur.fetchall()]

    async def begin_ticket(
        self, tdd_id: UUID, plan_id: UUID, work_order: str, target: str, tracker_host: str
    ) -> TicketLinkRow:
        key = f"{tdd_id}/{plan_id}/{work_order}@{target}"
        async with self._tx() as conn:
            await conn.execute(
                self._q(
                    "INSERT INTO {s}.ticket_link (tdd_id, plan_id, work_order, target, dedupe_key,"
                    " tracker_host) VALUES (%s, %s, %s, %s, %s, %s)"
                    " ON CONFLICT (dedupe_key) DO UPDATE SET state = 'pending', error = NULL"
                    " WHERE {s}.ticket_link.state = 'failed'"
                ),
                (tdd_id, plan_id, work_order, target, key, tracker_host),
            )
            cur = await conn.execute(
                self._q("SELECT " + _TICKET_COLS + " FROM {s}.ticket_link WHERE dedupe_key = %s"),
                (key,),
            )
            return TicketLinkRow(**await _one(cur))

    async def _set_ticket(self, dedupe_key: str, assign: str, params: tuple[object, ...]) -> None:
        async with self._tx() as conn:
            await conn.execute(
                self._q("UPDATE {s}.ticket_link SET " + assign + " WHERE dedupe_key = %s"),
                (*params, dedupe_key),
            )

    async def ticket_made(
        self, dedupe_key: str, external_id: str, number: str, url: str, plan_revision_id: UUID
    ) -> None:
        await self._set_ticket(
            dedupe_key,
            "state = 'made', error = NULL, left_open = false, made_at = now(), done_at = NULL,"
            " external_id = %s,"
            " number = %s, url = %s, plan_revision_id = %s",
            (external_id, number, url, plan_revision_id),
        )

    async def ticket_failed(self, dedupe_key: str, error: str) -> None:
        await self._set_ticket(dedupe_key, "state = 'failed', error = %s", (error,))

    async def ticket_done(self, dedupe_key: str) -> None:
        await self._set_ticket(dedupe_key, "done_at = COALESCE(done_at, now())", ())

    async def ticket_blocked(self, dedupe_key: str, need: str) -> None:
        await self._set_ticket(
            dedupe_key, "blocked_by_done = blocked_by_done || %s", (_json([need]),)
        )

    async def ticket_moved(self, dedupe_key: str, left_open: bool) -> None:
        await self._set_ticket(dedupe_key, "state = 'moved', left_open = %s", (left_open,))

    async def ticket_removed_noted(self, dedupe_key: str) -> None:
        await self._set_ticket(dedupe_key, "removed_noted_at = now()", ())

    async def ticket_revision(self, dedupe_key: str, plan_revision_id: UUID) -> None:
        await self._set_ticket(dedupe_key, "plan_revision_id = %s", (plan_revision_id,))

    async def start_ticket_run(self, tdd_id: UUID) -> bool:
        async with self._tx() as conn:
            cur = await conn.execute(
                self._q("INSERT INTO {s}.ticket_run (tdd_id) VALUES (%s) ON CONFLICT DO NOTHING"),
                (tdd_id,),
            )
            return cur.rowcount == 1

    async def end_ticket_run(self, tdd_id: UUID) -> None:
        async with self._tx() as conn:
            await conn.execute(self._q("DELETE FROM {s}.ticket_run WHERE tdd_id = %s"), (tdd_id,))

    async def clear_ticket_runs(self) -> int:
        async with self._tx() as conn:
            return (await conn.execute(self._q("DELETE FROM {s}.ticket_run"))).rowcount

    # -- domain proposals (MERIDIAN-220) ------------------------------------

    async def add_domain_proposal(
        self, *, name: str, definition: str, reason: str, decision_id: UUID
    ) -> DomainProposalRow:
        async with self._tx() as conn:
            cur = await conn.execute(
                self._q(
                    _DOMAIN_PROPOSAL_SELECT
                    + " WHERE p.id = (SELECT proposal_id FROM {s}.domain_proposal_decision"
                    " WHERE decision_id = %s) GROUP BY p.id"
                ),
                (decision_id,),
            )
            held = await cur.fetchone()
            if held is not None:  # a decision keeps its first proposal, in any state
                return _domain_proposal(held)
            cur = await conn.execute(
                self._q(
                    "INSERT INTO {s}.domain_proposal (id, name, definition, reason)"
                    " VALUES (%s, %s, %s, %s)"
                    " ON CONFLICT (lower(name)) WHERE state = 'open' DO NOTHING RETURNING id"
                ),
                (uuid4(), name, definition, reason),
            )
            made = await cur.fetchone()
            if made is None:
                cur = await conn.execute(
                    self._q(
                        "SELECT id FROM {s}.domain_proposal"
                        " WHERE lower(name) = lower(%s) AND state = 'open'"
                    ),
                    (name,),
                )
                made = await _one(cur)
            await conn.execute(
                self._q(
                    "INSERT INTO {s}.domain_proposal_decision (decision_id, proposal_id)"
                    " VALUES (%s, %s) ON CONFLICT (decision_id) DO NOTHING"
                ),
                (decision_id, made["id"]),
            )
            cur = await conn.execute(
                self._q(_DOMAIN_PROPOSAL_SELECT + " WHERE p.id = %s GROUP BY p.id"), (made["id"],)
            )
            return _domain_proposal(await _one(cur))

    @cached_read
    async def domain_proposals(
        self, state: DomainProposalState | None = None
    ) -> list[DomainProposalRow]:
        async with self._read() as conn:
            cur = await conn.execute(
                self._q(
                    _DOMAIN_PROPOSAL_SELECT + " WHERE (%s::text IS NULL OR p.state = %s)"
                    " GROUP BY p.id ORDER BY p.created_at, p.id"
                ),
                (state, state),
            )
            return [_domain_proposal(r) for r in await cur.fetchall()]

    @cached_read
    async def domain_proposal(self, proposal_id: UUID) -> DomainProposalRow | None:
        async with self._read() as conn:
            cur = await conn.execute(
                self._q(_DOMAIN_PROPOSAL_SELECT + " WHERE p.id = %s GROUP BY p.id"),
                (proposal_id,),
            )
            found = await cur.fetchone()
            return None if found is None else _domain_proposal(found)

    @cached_read
    async def domain_proposals_of(
        self, decision_ids: Sequence[UUID]
    ) -> dict[UUID, DomainProposalRow]:
        async with self._read() as conn:
            cur = await conn.execute(
                self._q(
                    _DOMAIN_PROPOSAL_SELECT
                    + " WHERE p.id IN (SELECT proposal_id FROM {s}.domain_proposal_decision"
                    " WHERE decision_id = ANY(%s)) GROUP BY p.id"
                ),
                (list(decision_ids),),
            )
            rows = [_domain_proposal(r) for r in await cur.fetchall()]
        wanted = set(decision_ids)
        return {d: row for row in rows for d in row.decisions if d in wanted}

    async def settle_domain_proposal(
        self,
        proposal_id: UUID,
        *,
        state: Literal["approved", "replaced"],
        domain: str,
        name: str,
        definition: str,
    ) -> DomainProposalRow | None:
        async with self._tx() as conn:
            cur = await conn.execute(
                self._q(
                    "UPDATE {s}.domain_proposal SET state = %s, domain = %s, name = %s,"
                    " definition = %s, settled_at = now() WHERE id = %s AND state = 'open'"
                    " RETURNING id"
                ),
                (state, domain, name, definition, proposal_id),
            )
            if await cur.fetchone() is None:
                return None
            cur = await conn.execute(
                self._q(_DOMAIN_PROPOSAL_SELECT + " WHERE p.id = %s GROUP BY p.id"),
                (proposal_id,),
            )
            return _domain_proposal(await _one(cur))

    # -- decision proposals (MERIDIAN-231) ----------------------------------

    async def put_decision_proposal(
        self, decision_id: UUID, proposal: ScopeProposal
    ) -> DecisionProposalRow:
        async with self._tx() as conn:
            cur = await conn.execute(
                self._q(
                    "INSERT INTO {s}.decision_proposal"
                    " (decision_id, systems, modules, relation, target, part, domain, reason)"
                    " VALUES (%s, %s, %s, %s, %s, %s, %s, %s)"
                    " ON CONFLICT (decision_id) DO UPDATE SET systems = EXCLUDED.systems,"
                    " modules = EXCLUDED.modules, relation = EXCLUDED.relation,"
                    " target = EXCLUDED.target, part = EXCLUDED.part, domain = EXCLUDED.domain,"
                    " reason = EXCLUDED.reason, created_at = now()"
                    " RETURNING " + _DECISION_PROPOSAL_COLS
                ),
                (
                    decision_id,
                    list(proposal.systems),
                    list(proposal.modules),
                    proposal.relation,
                    proposal.target,
                    proposal.part,
                    proposal.domain,
                    proposal.reason,
                ),
            )
            return _decision_proposal(await _one(cur))

    @cached_read
    async def decision_proposals_of(
        self, decision_ids: Sequence[UUID]
    ) -> dict[UUID, DecisionProposalRow]:
        async with self._read() as conn:
            cur = await conn.execute(
                self._q(
                    "SELECT " + _DECISION_PROPOSAL_COLS + " FROM {s}.decision_proposal"
                    " WHERE decision_id = ANY(%s)"
                ),
                (list(decision_ids),),
            )
            return {r["decision_id"]: _decision_proposal(r) for r in await cur.fetchall()}

    async def add_agent_session(self, row: AgentSessionRow) -> None:
        async with self._tx() as conn:
            await conn.execute(
                self._q(
                    f"INSERT INTO {{s}}.agent_session ({_SESSION_COLS})"
                    f" VALUES ({', '.join(['%s'] * len(_SESSION_FIELDS))})"
                ),
                [
                    Jsonb(getattr(row, f)) if f in ("prompts", "usage") else getattr(row, f)
                    for f in _SESSION_FIELDS
                ],
            )

    @cached_read
    async def agent_sessions(self, run_id: UUID) -> list[AgentSessionRow]:
        async with self._read() as conn:
            cur = await conn.execute(
                self._q(
                    f"SELECT {_SESSION_COLS} FROM {{s}}.agent_session WHERE run_id = %s"
                    " ORDER BY started_at, id"
                ),
                (run_id,),
            )
            return [AgentSessionRow(**r) for r in await cur.fetchall()]

    @cached_read
    async def sessions_by_id(self, session_ids: Sequence[str]) -> dict[str, AgentSessionRow]:
        async with self._read() as conn:
            cur = await conn.execute(
                self._q(
                    f"SELECT DISTINCT ON (session_id) {_SESSION_COLS} FROM {{s}}.agent_session"
                    " WHERE session_id = ANY(%s) ORDER BY session_id, started_at DESC, id DESC"
                ),
                (list(session_ids),),
            )
            return {r["session_id"]: AgentSessionRow(**r) for r in await cur.fetchall()}

    # -- appraisals (MERIDIAN-256) ------------------------------------------

    async def add_appraisals(self, rows: Sequence[AppraisalRow]) -> None:
        insert = self._q(
            f"INSERT INTO {{s}}.appraisal ({_APPRAISAL_COLS})"
            f" VALUES ({', '.join(['%s'] * len(_APPRAISAL_FIELDS))})"
            " ON CONFLICT DO NOTHING"
        )
        # The round row goes first: it decides for the rows of the round as a whole. A second
        # writer of the round waits on it. One order of the items: two writers cannot deadlock.
        ordered = sorted(rows, key=lambda r: (r.view != "round", str(r.thread_id), r.view))
        judged = False
        async with self._tx() as conn:
            for row in ordered:
                if judged and row.view in ("not-asked", "later-text"):
                    continue
                cur = await conn.execute(insert, _appraisal_values(row))
                if row.view == "round" and cur.rowcount == 0:
                    judged = True

    @cached_read
    async def appraisals(self, document_ids: Sequence[UUID]) -> list[AppraisalRow]:
        async with self._read() as conn:
            cur = await conn.execute(
                self._q(
                    f"SELECT {_APPRAISAL_COLS} FROM {{s}}.appraisal WHERE document_id = ANY(%s)"
                    " ORDER BY created_at, id"
                ),
                (list(document_ids),),
            )
            return [_appraisal(r) for r in await cur.fetchall()]

    @cached_read
    async def appraisal(self, appraisal_id: UUID) -> AppraisalRow | None:
        async with self._read() as conn:
            cur = await conn.execute(
                self._q(f"SELECT {_APPRAISAL_COLS} FROM {{s}}.appraisal WHERE id = %s"),
                (appraisal_id,),
            )
            found = await cur.fetchone()
            return None if found is None else _appraisal(found)

    async def correct_appraisal(
        self, appraisal_id: UUID, corrected: dict[str, str], actor: str
    ) -> AppraisalRow:
        async with self._tx() as conn:
            cur = await conn.execute(
                self._q(
                    "UPDATE {s}.appraisal SET corrected = %s, corrected_by = %s,"
                    f" corrected_at = now() WHERE id = %s RETURNING {_APPRAISAL_COLS}"
                ),
                (Jsonb(corrected), actor, appraisal_id),
            )
            if (found := await cur.fetchone()) is None:
                raise LookupError(f"no appraisal {appraisal_id}")
            return _appraisal(found)

    @cached_read
    async def ratified_documents(self) -> list[UUID]:
        async with self._read() as conn:
            cur = await conn.execute(
                self._q(
                    "SELECT document_id FROM {s}.document_state WHERE state = 'ratified'"
                    " ORDER BY document_id"
                )
            )
            return [r["document_id"] for r in await cur.fetchall()]


_APPRAISAL_FIELDS = tuple(f.name for f in fields(AppraisalRow))
_APPRAISAL_COLS = ", ".join(_APPRAISAL_FIELDS)


def _appraisal_values(row: AppraisalRow) -> list[object]:
    values = {f: getattr(row, f) for f in _APPRAISAL_FIELDS}
    values["threads"] = list(row.threads)
    values["corrected"] = None if row.corrected is None else Jsonb(row.corrected)
    return list(values.values())


def _appraisal(found: DictRow) -> AppraisalRow:
    return AppraisalRow(**{**found, "threads": tuple(found["threads"])})


_SESSION_FIELDS = tuple(f.name for f in fields(AgentSessionRow))
_SESSION_COLS = ", ".join(_SESSION_FIELDS)

_TICKET_COLS = (
    "tdd_id, plan_id, work_order, target, dedupe_key, tracker_host, external_id, number, url,"
    " state, error, plan_revision_id, made_at, removed_noted_at, blocked_by_done, left_open,"
    " done_at"
)
_SYSTEM_FIELDS = ("id", "name", "issues_url", "created_at", "state", "planned_by")
_SYSTEM_COLS = ", ".join(_SYSTEM_FIELDS)
_REPO_COLS = (
    "id, name, url, branch, issues_url, check_command, check_proposed, has_ci, check_confirmed_at,"
    " start_command, start_confirmed_at"
)
_MODULE_COLS = (
    "id, repo_id, name, key, path, kind, kind_source, scan_kind, inbound, state,"
    " proposed_system_id, seen_at, planned_by, planned_repo"
)
_SCAN_COLS = (
    "id, repo_id, state, commit, sextant_version, started_at, finished_at, error, modules,"
    " enrich, install_error, facts"
)
_DOC_FIELDS = ("id", "repo_id", "scan_id", "name", "size", "position", "module_id")
_DOC_COLS = "id, repo_id, scan_id, name, octet_length(markdown) AS size, position, module_id"


_DOMAIN_PROPOSAL_SELECT = (
    "SELECT p.id, p.name, p.definition, p.reason, p.state, p.domain, p.created_at, p.settled_at,"
    " COALESCE(array_agg(d.decision_id ORDER BY d.added_at, d.decision_id)"
    " FILTER (WHERE d.decision_id IS NOT NULL), '{{}}') AS decisions"
    " FROM {s}.domain_proposal p LEFT JOIN {s}.domain_proposal_decision d ON d.proposal_id = p.id"
)


def _domain_proposal(row: Mapping[str, Any]) -> DomainProposalRow:
    return DomainProposalRow(**{**row, "decisions": tuple(row["decisions"])})


_DECISION_PROPOSAL_COLS = (
    "decision_id, systems, modules, relation, target, part, domain, reason, created_at"
)


def _decision_proposal(row: Mapping[str, Any]) -> DecisionProposalRow:
    return DecisionProposalRow(
        decision_id=row["decision_id"],
        proposal=ScopeProposal(
            systems=tuple(row["systems"]),
            modules=tuple(row["modules"]),
            relation=row["relation"],
            target=row["target"],
            part=row["part"],
            domain=row["domain"],
            reason=row["reason"],
        ),
        created_at=row["created_at"],
    )
