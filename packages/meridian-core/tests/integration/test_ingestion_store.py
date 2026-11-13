"""The ingest runner against a real Binnacle store (spec §5, §7; D5d, E5, E6).

Corpus, all in source `alpha` (as in the plan tests): A accepted; B accepted, partially
replaces A (part ` rule 2 `); C accepted, wholly replaces D; D superseded. Each test builds
its plan from in-memory records and runs in its own scratch schema.
"""

from collections.abc import Callable
from datetime import UTC, date, datetime
from typing import Protocol

from binnacle_core import Actor as StoreActor
from binnacle_core import Binnacle, BinnacleConfig

from meridian.application.decision_lint import LintReport, LintRun, LoadedRecord
from meridian.application.ingestion import decision_uuid
from meridian.application.ingestion.plan import IngestPlan, PlannedLink, build_plan
from meridian.application.ingestion.run import ingest
from meridian.domain.corpus import Corpus
from meridian.domain.decisions import Actor, DecisionRecord, GlobalId, PartialReplacement, Status
from meridian.domain.registry import Source

FULL_BODY = "## Scenario\nS\n\n## Outcome\nO\n\n## Reasoning\nR\n"
SOURCE = Source("alpha", "alpha/docs/decisions", r"DEC-\d{4}")
DECIDED = date(2026, 11, 6)


class Embedder(Protocol):
    """The conftest's `FakeEmbedder`, as the tests use it."""

    calls: list[list[str]]
    fail: bool
    width: int


def gid(n: int) -> GlobalId:
    return GlobalId("alpha", f"DEC-000{n}")


A, B, C, D, E = (str(gid(n)) for n in (1, 2, 3, 4, 5))
UA, UB, UC, UD = (decision_uuid(g) for g in (A, B, C, D))
PARTIAL_BA = PlannedLink("PARTIALLY_SUPERSEDES", B, A, "rule 2")
WHOLE_CD = PlannedLink("SUPERSEDES", C, D, None)


def entry(
    n: int,
    status: Status = Status.ACCEPTED,
    *,
    supersedes: tuple[GlobalId, ...] = (),
    partial: tuple[PartialReplacement, ...] = (),
    body: str = FULL_BODY,
    origin: str | None = None,
) -> LoadedRecord:
    record = DecisionRecord(
        id=gid(n),
        title=f"T{n}",
        status=status,
        date=DECIDED,
        deciders=(Actor("human", "yining"),),
        domain="governance",
        subjects=(),
        supersedes=supersedes,
        superseded_by=(),
        cites=(),
        origin=origin or f"alpha/docs/decisions/DEC-000{n}-x.md",
        supersedes_partial=partial,
    )
    return LoadedRecord(record, SOURCE, body)


def by_origin(origin: str) -> bytes:
    return origin.encode()


def plan_of(*entries: LoadedRecord, read_bytes: Callable[[str], bytes] = by_origin) -> IngestPlan:
    loaded = {str(e.record.id): e for e in entries}
    corpus = Corpus({k: v.record for k, v in loaded.items()})
    run = LintRun(LintReport((), {}), corpus, loaded)  # type: ignore[arg-type]
    return build_plan(run, read_bytes)


def four() -> IngestPlan:
    return plan_of(
        entry(1),
        entry(2, partial=(PartialReplacement(gid(1), " rule 2 "),)),
        entry(3, supersedes=(gid(4),)),
        entry(4, Status.SUPERSEDED),
    )


async def seed(store: Binnacle, plan: IngestPlan, actor: StoreActor) -> None:
    """Write `plan`'s records directly, as a run stopped before its link phase would."""
    await store.migrate()
    for domain in plan.domains:
        await store.add_domain(domain, "Fleet decision records", actor)
    for record in plan.records:
        await store.record_long_term(record.new, actor)


async def status_of(store: Binnacle) -> dict[str, str]:
    stored = await store.get_many([UA, UB, UC, UD])
    names = {UA: A, UB: B, UC: C, UD: D}
    return {names[d.decision_id]: d.status for d in stored}


async def link_keys(store: Binnacle) -> set[tuple[str, object, object, str | None]]:
    keys: set[tuple[str, object, object, str | None]] = set()
    for decision_id in (UA, UB, UC, UD):
        for link in (await store.history(decision_id)).links:
            keys.add((link.kind, link.from_id, link.to_id, link.part))
    return keys


# -- records and links --------------------------------------------------------


async def test_first_run_records_and_links(store: Binnacle, actor: StoreActor) -> None:
    report = await ingest(four(), store, actor)
    assert report.recorded == (A, B, C, D)
    assert report.linked == (PARTIAL_BA, WHOLE_CD)
    # Whole replacement retires D; a partial one leaves A the authority for its other rulings.
    assert await status_of(store) == {A: "current", B: "current", C: "current", D: "superseded"}
    assert (await store.history(UA)).partial_replacers[0].part == "rule 2"
    assert report.findings == ()
    assert report.clean()


async def test_second_run_is_a_no_op(store: Binnacle, actor: StoreActor) -> None:
    await ingest(four(), store, actor)
    again = await ingest(four(), store, actor)
    # Ids are deterministic and stored content never changes: a re-run writes nothing.
    assert again.recorded == ()
    assert again.linked == ()
    assert set(again.states.values()) == {"unchanged"}
    assert again.clean()


async def test_edited_part_is_reported_not_linked_again(store: Binnacle, actor: StoreActor) -> None:
    # Spec §5: links are reconciled, not re-fired. Binnacle keeps the first part and would
    # only append transitions on each call, so an edited `part:` is a verify finding.
    await ingest(four(), store, actor)
    edited = plan_of(
        entry(1),
        entry(2, partial=(PartialReplacement(gid(1), "rule 3"),)),
        entry(3, supersedes=(gid(4),)),
        entry(4, Status.SUPERSEDED),
    )
    transitions = [len((await store.history(u)).transitions) for u in (UA, UB)]
    for _ in range(2):
        report = await ingest(edited, store, actor)
        assert report.linked == ()
        assert [(f.code, f.subject) for f in report.findings] == [
            ("verify-link-missing", gid(2)),
            ("verify-link-extra", gid(2)),
        ]
        assert (await store.history(UA)).partial_replacers[0].part == "rule 2"
        assert [len((await store.history(u)).transitions) for u in (UA, UB)] == transitions


async def test_dates_survive(store: Binnacle, actor: StoreActor) -> None:
    await ingest(four(), store, actor)
    [stored] = await store.get_many([UA])
    # The record's own date, not the ingestion time: the store's history must read true.
    assert stored.decided_at == datetime(2026, 11, 6, tzinfo=UTC)


async def test_blocked_plan_touches_nothing(embedder: Embedder, actor: StoreActor) -> None:
    gap = plan_of(entry(1, body="## Scenario\nS\n"))
    assert gap.blocked()
    # Nothing listens on port 1: any store call would raise.
    unreachable = Binnacle(
        BinnacleConfig(
            dsn="postgresql://localhost:1/meridian_test",
            embedder=embedder,  # type: ignore[arg-type]
            embedding_dim=8,
        )
    )
    report = await ingest(gap, unreachable, actor)
    await unreachable.aclose()
    assert report.findings == gap.findings
    assert report.states == {}
    assert report.recorded == ()
    assert not report.clean()


async def test_interrupted_run_completes(
    store: Binnacle, embedder: Embedder, actor: StoreActor
) -> None:
    # Review Focus 3: records present, links absent (a run stopped between the phases).
    plan = four()
    await seed(store, plan, actor)
    report = await ingest(plan, store, actor)
    assert report.recorded == ()
    assert report.linked == (PARTIAL_BA, WHOLE_CD)
    assert report.embedded == 4
    assert report.clean()


async def test_drift_skips_one_record_and_continues(store: Binnacle, actor: StoreActor) -> None:
    first = plan_of(entry(1))
    await ingest(first, store, actor)

    def edited(origin: str) -> bytes:
        return b"edited after ingestion" if "DEC-0001" in origin else origin.encode()

    report = await ingest(plan_of(entry(1), entry(5), read_bytes=edited), store, actor)
    assert report.recorded == (E,)
    assert report.states[A] == "drifted"
    assert [(f.code, f.subject) for f in report.findings] == [("file-drift", gid(1))]
    # Stored content never changes: the drifted row keeps the first run's hash.
    [stored] = await store.get_many([UA])
    assert stored.metadata["file_sha256"] == first.records[0].file_sha256


async def test_moved_file_is_reported_not_written(store: Binnacle, actor: StoreActor) -> None:
    def same(_origin: str) -> bytes:
        return b"same bytes"

    await ingest(plan_of(entry(1), read_bytes=same), store, actor)
    moved = plan_of(entry(1, origin="alpha/docs/elsewhere/DEC-0001-x.md"), read_bytes=same)
    report = await ingest(moved, store, actor)
    assert report.states[A] == "moved"
    assert report.moved == (A,)
    assert report.recorded == ()
    [stored] = await store.get_many([UA])
    assert stored.metadata["path"] == "docs/decisions/DEC-0001-x.md"
    assert report.clean()


async def test_engine_refusal_is_an_oracle_disagreement(
    store: Binnacle, embedder: Embedder, actor: StoreActor
) -> None:
    plan = four()
    await seed(store, plan, actor)
    await store.partially_supersede(UC, UD, "x", actor)
    # The files say C wholly replaces D; the store already says partly. Binnacle refuses
    # a whole-and-partial pair, and the run stops rather than guess which is true.
    report = await ingest(plan, store, actor)
    assert [f.code for f in report.findings] == ["oracle-disagreement"]
    finding = report.findings[0]
    assert C in finding.message and D in finding.message and "SUPERSEDES" in finding.message
    assert not any(f.code.startswith("verify-") for f in report.findings)
    assert embedder.calls == []


async def test_extra_store_row_fails_the_count(store: Binnacle, actor: StoreActor) -> None:
    await seed(store, plan_of(entry(5)), actor)
    report = await ingest(four(), store, actor)
    assert [(f.code, f.source) for f in report.findings] == [("verify-count", "alpha")]
    # E6: a verify finding does not stop the embed phase; the extra row is embedded too.
    assert report.embedded == 5
    assert report.backlog_empty


# -- embed phase --------------------------------------------------------------


async def test_first_run_embeds_each_record(store: Binnacle, actor: StoreActor) -> None:
    report = await ingest(four(), store, actor)
    assert report.embedded == 4
    assert report.backlog_empty


async def test_run_with_no_backlog_does_not_call_the_embedder(
    store: Binnacle, embedder: Embedder, actor: StoreActor
) -> None:
    await ingest(four(), store, actor)
    calls = len(embedder.calls)
    again = await ingest(four(), store, actor)
    assert again.embedded == 0
    assert again.backlog_empty
    assert len(embedder.calls) == calls


async def test_embed_repeats_until_the_backlog_is_empty(
    store: Binnacle, embedder: Embedder, actor: StoreActor
) -> None:
    report = await ingest(four(), store, actor, embed_batch=3)
    assert report.embedded == 4
    assert report.backlog_empty
    assert [len(call) for call in embedder.calls] == [3, 1]


async def test_embedder_failure_keeps_records_and_links(
    store: Binnacle, embedder: Embedder, actor: StoreActor
) -> None:
    # Review Focus 1: an embedding is derived data; its failure must not undo the records.
    embedder.fail = True
    report = await ingest(four(), store, actor)
    assert [f.code for f in report.findings] == ["embedding-failed"]
    assert "down" in report.findings[0].message
    assert report.embedded == 0
    assert not report.backlog_empty
    assert len(await store.get_many([UA, UB, UC, UD])) == 4
    assert {PARTIAL_BA.key(), WHOLE_CD.key()} <= await link_keys(store)

    embedder.fail = False
    again = await ingest(four(), store, actor)
    assert again.recorded == ()
    assert again.embedded == 4
    assert again.clean()


async def test_wrong_vector_width_is_an_embedding_failure(
    store: Binnacle, embedder: Embedder, actor: StoreActor
) -> None:
    # E5: an embedder whose vectors do not fit the schema's width is a finding, not a crash,
    # and it must not undo the records and links already written.
    embedder.width = 7
    report = await ingest(four(), store, actor)
    assert [f.code for f in report.findings] == ["embedding-failed"]
    assert "7-dim" in report.findings[0].message
    assert report.embedded == 0
    assert not report.backlog_empty
    assert len(await store.get_many([UA, UB, UC, UD])) == 4
    assert {PARTIAL_BA.key(), WHOLE_CD.key()} <= await link_keys(store)


async def test_ingested_records_answer_precedent(store: Binnacle, actor: StoreActor) -> None:
    # The spec's "done": the ingested records are reachable by precedent search.
    report = await ingest(four(), store, actor)
    assert report.clean()
    hits = await store.precedent("any question")
    assert len(hits) == 4
    assert {hit.decision.id for hit in hits} == {UA, UB, UC, UD}
