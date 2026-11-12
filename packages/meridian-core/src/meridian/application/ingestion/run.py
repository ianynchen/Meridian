"""Apply an `IngestPlan` to a Binnacle store: record, link, verify, embed (spec §5, §7; D5d).

The one place ingestion touches the store. It only sequences calls to the public client;
every decision about what to write is made by `plan` (`classify`, `missing_links`, `verify`).
"""

from collections.abc import Mapping
from dataclasses import dataclass
from uuid import UUID

from binnacle_core import (
    Actor,
    Binnacle,
    EmbeddingDimensionMismatch,
    InvalidTransition,
)

from meridian.application.ingestion import decision_uuid
from meridian.application.ingestion.mapping import MappedRecord
from meridian.application.ingestion.plan import (
    IngestPlan,
    LinkKey,
    PlannedLink,
    RecordState,
    classify,
    missing_links,
    verify,
)
from meridian.application.ports import EmbedderError
from meridian.domain.decisions import Finding, GlobalId

DOMAIN_DESCRIPTION = "Fleet decision records"
# Far above any source's record count; `by_source` returns at most this many rows.
_COUNT_LIMIT = 10_000


@dataclass(frozen=True)
class IngestReport:
    """What one `ingest` run did and found."""

    plan: IngestPlan
    states: Mapping[str, RecordState]  # by global id; empty when the plan is blocked
    recorded: tuple[str, ...]  # global ids written this run
    linked: tuple[PlannedLink, ...]  # links written this run
    moved: tuple[str, ...]  # reported, not written (D2)
    embedded: int  # decisions embedded this run
    backlog_empty: bool  # True only when the embed phase ended with nothing left
    findings: tuple[
        Finding, ...
    ]  # plan findings + file-drift + oracle-disagreement + verify-* + embedding-failed

    def clean(self) -> bool:
        """True when the run has no finding (a `skipped-status` one included)."""
        return not self.findings


def _subject(record: MappedRecord) -> GlobalId:
    source, _, local = record.global_id.partition(":")
    return GlobalId(source, local)


async def ingest(
    plan: IngestPlan, store: Binnacle, actor: Actor, *, embed_batch: int = 100
) -> IngestReport:
    """Write `plan` to `store` in four phases and report what happened.

    1. A blocked plan returns at once with its findings; the store is not touched.
    2. Record: migrate, register missing domains, then write each `new` record with
       `record_long_term`. A `drifted` record gives one `file-drift` finding and is not
       written; a `moved` one is listed in `moved` and is not written (D2).
    3. Link: write each planned link the store does not already have, in plan order. The
       first `InvalidTransition` gives one `oracle-disagreement` finding and ends the run
       (no verification, no embed phase).
    4. Verify the stored statuses, links and per-source counts (`verify`), then embed the
       store's whole unembedded backlog in batches of `embed_batch` until a batch embeds
       nothing (E6). `EmbedderError` or `EmbeddingDimensionMismatch` gives one
       `embedding-failed` finding; records and links stay, and the next run embeds them.

    Re-running on the same plan is safe: ids are deterministic, nothing already stored is
    rewritten, and only absent links are added.

    Args:
        plan: the plan from `build_plan`.
        store: an open client; `migrate()` is called here.
        actor: the attesting human (`identity.operator()`); long-term writes need one.
        embed_batch: decisions per `backfill_embeddings` call.

    Returns:
        The report; `findings` is empty on a clean run.

    Raises:
        BinnacleError / psycopg.OperationalError: from the store (unreachable, a schema
            made with another dimension at `migrate`, ...). Not caught here: the caller
            decides that the run could not complete.
    """
    if plan.blocked():
        return IngestReport(plan, {}, (), (), (), 0, False, plan.findings)

    findings = list(plan.findings)
    await store.migrate()
    registered = {domain.name for domain in await store.domains()}
    for name in plan.domains:
        if name not in registered:
            await store.add_domain(name, DOMAIN_DESCRIPTION, actor)

    ids = [record.decision_id for record in plan.records]
    stored = {decision.decision_id: decision for decision in await store.get_many(ids)}
    states: dict[str, RecordState] = {}
    recorded: list[str] = []
    moved: list[str] = []
    for record in plan.records:
        state = classify(record, stored.get(record.decision_id))
        states[record.global_id] = state
        if state == "new":
            await store.record_long_term(record.new, actor)
            recorded.append(record.global_id)
        elif state == "moved":
            moved.append(record.global_id)
        elif state == "drifted":
            stored_hash = stored[record.decision_id].metadata.get("file_sha256")
            findings.append(
                Finding(
                    "file-drift",
                    "error",
                    _subject(record),
                    f"{record.global_id} changed since it was ingested: stored hash "
                    f"{stored_hash}, file hash {record.file_sha256} ({record.path}); not rewritten",
                    record.path,
                )
            )

    # Every planned record exists now: it was stored before, or recorded above.
    linked: list[PlannedLink] = []
    for link in missing_links(plan.links, await _links(store, ids)):
        try:
            new_id, old_id = decision_uuid(link.new), decision_uuid(link.old)
            if link.part is None:  # SUPERSEDES; a partial link always names its part
                await store.supersede(new_id, old_id, actor)
            else:
                await store.partially_supersede(new_id, old_id, link.part, actor)
        except InvalidTransition as refused:
            replacer = next(r for r in plan.records if r.global_id == link.new)
            findings.append(
                Finding(
                    "oracle-disagreement",
                    "error",
                    _subject(replacer),
                    f"the store refused {link.kind} {link.new} -> {link.old}: {refused}",
                    replacer.path,
                )
            )
            return IngestReport(
                plan,
                states,
                tuple(recorded),
                tuple(linked),
                tuple(moved),
                0,
                False,
                tuple(findings),
            )
        linked.append(link)

    statuses = {decision.decision_id: decision.status for decision in await store.get_many(ids)}
    sources = sorted({record.new.source for record in plan.records})
    counts = {
        source: len(await store.by_source(source, tier="long_term", limit=_COUNT_LIMIT))
        for source in sources
    }
    findings += verify(plan, statuses, await _links(store, ids), counts)

    embedded = 0
    backlog_empty = False
    while True:
        try:
            summary = await store.backfill_embeddings(embed_batch)
        except (EmbedderError, EmbeddingDimensionMismatch) as failed:
            findings.append(
                Finding(
                    "embedding-failed",
                    "error",
                    None,
                    f"embedding failed after {embedded} decisions this run: {failed}; "
                    "records and links are stored, the next run embeds the rest",
                    "",
                )
            )
            break
        embedded += summary.embedded
        if summary.embedded == 0:
            backlog_empty = True
            break

    return IngestReport(
        plan,
        states,
        tuple(recorded),
        tuple(linked),
        tuple(moved),
        embedded,
        backlog_empty,
        tuple(findings),
    )


async def _links(store: Binnacle, ids: list[UUID]) -> set[LinkKey]:
    """Every link touching one of `ids`, as `(kind, from_id, to_id, part)`."""
    keys: set[LinkKey] = set()
    for decision_id in ids:
        for link in (await store.history(decision_id)).links:
            keys.add((link.kind, link.from_id, link.to_id, link.part))
    return keys
