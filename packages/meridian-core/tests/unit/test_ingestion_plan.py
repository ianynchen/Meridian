"""The ingest plan, the re-run classification and the verification rules (spec §5, §7).

Corpus used throughout, all in source `alpha`: A accepted; B accepted, partially replaces
A (part ` rule 2 `); C accepted, wholly replaces D; D superseded.
"""

from datetime import UTC, date, datetime
from uuid import UUID

from binnacle_core import Actor as StoreActor
from binnacle_core import Decision

from meridian.application.decision_lint import LintReport, LintRun, LoadedRecord
from meridian.application.ingestion import decision_uuid
from meridian.application.ingestion.mapping import MappedRecord
from meridian.application.ingestion.plan import (
    IngestPlan,
    PlannedLink,
    build_plan,
    classify,
    missing_links,
    verify,
)
from meridian.domain.corpus import Corpus
from meridian.domain.decisions import Actor, DecisionRecord, GlobalId, PartialReplacement, Status
from meridian.domain.registry import Source

FULL_BODY = "## Scenario\nS\n\n## Outcome\nO\n\n## Reasoning\nR\n"
SOURCE = Source("alpha", "alpha/docs/decisions", r"DEC-\d{4}")


def gid(n: int) -> GlobalId:
    return GlobalId("alpha", f"DEC-000{n}")


A, B, C, D = (str(gid(n)) for n in (1, 2, 3, 4))
UA, UB, UC, UD = (decision_uuid(g) for g in (A, B, C, D))


def entry(
    n: int,
    status: Status = Status.ACCEPTED,
    *,
    domain: str | None = "governance",
    supersedes: tuple[GlobalId, ...] = (),
    partial: tuple[PartialReplacement, ...] = (),
    body: str = FULL_BODY,
) -> LoadedRecord:
    record = DecisionRecord(
        id=gid(n),
        title=f"T{n}",
        status=status,
        date=date(2026, 11, 6),
        deciders=(Actor("human", "yining"),),
        domain=domain,
        subjects=(),
        supersedes=supersedes,
        superseded_by=(),
        cites=(),
        origin=f"alpha/docs/decisions/DEC-000{n}-x.md",
        supersedes_partial=partial,
    )
    return LoadedRecord(record, SOURCE, body)


def run_of(*entries: LoadedRecord) -> LintRun:
    loaded = {str(e.record.id): e for e in entries}
    corpus = Corpus({k: v.record for k, v in loaded.items()})
    return LintRun(LintReport((), {}), corpus, loaded)  # type: ignore[arg-type]


def four(**overrides: LoadedRecord) -> LintRun:
    entries = {
        "a": entry(1),
        "b": entry(2, partial=(PartialReplacement(gid(1), " rule 2 "),)),
        "c": entry(3, supersedes=(gid(4),)),
        "d": entry(4, Status.SUPERSEDED),
    }
    entries.update(overrides)
    return run_of(*entries.values())


def read_bytes(origin: str) -> bytes:
    return origin.encode()


def test_superseded_record_is_planned() -> None:
    plan = build_plan(four(), read_bytes)
    assert [r.global_id for r in plan.records] == [A, B, C, D]
    assert plan.findings == ()
    assert not plan.blocked()


def test_proposed_record_is_skipped_and_reported() -> None:
    plan = build_plan(run_of(entry(1), entry(5, Status.PROPOSED)), read_bytes)
    assert [r.global_id for r in plan.records] == [A]
    assert [(f.code, f.subject) for f in plan.findings] == [("skipped-status", gid(5))]
    assert plan.findings[0].severity == "error"
    assert plan.findings[0].origin == "alpha/docs/decisions/DEC-0005-x.md"


def test_links_sorted_by_replacer_then_target() -> None:
    plan = build_plan(four(), read_bytes)
    assert plan.links == (
        PlannedLink("PARTIALLY_SUPERSEDES", B, A, "rule 2"),
        PlannedLink("SUPERSEDES", C, D, None),
    )


def test_partial_link_part_is_stripped() -> None:
    plan = build_plan(four(), read_bytes)
    partial = plan.links[0]
    assert partial.part == "rule 2"
    assert missing_links(plan.links, {("PARTIALLY_SUPERSEDES", UB, UA, "rule 2")}) == [
        plan.links[1]
    ]
    assert missing_links([partial], {("PARTIALLY_SUPERSEDES", UB, UA, "rule 2")}) == []


def test_link_to_skipped_record_blocks() -> None:
    plan = build_plan(four(a=entry(1, Status.PROPOSED)), read_bytes)
    assert [f.code for f in plan.findings] == ["skipped-status", "link-end-not-ingested"]
    assert plan.findings[1].subject == gid(2)
    assert A in plan.findings[1].message
    assert plan.links == (PlannedLink("SUPERSEDES", C, D, None),)
    assert plan.blocked()


def test_gap_blocks_and_skipped_status_does_not() -> None:
    skipped = build_plan(run_of(entry(1), entry(5, Status.PROPOSED)), read_bytes)
    assert [f.code for f in skipped.findings] == ["skipped-status"]
    assert not skipped.blocked()
    gap = build_plan(four(a=entry(1, body="## Scenario\nS\n")), read_bytes)
    assert {f.code for f in gap.findings} == {"mapping-gap"}
    assert gap.blocked()


def test_invalid_subject_blocks() -> None:
    bad = entry(1)
    bad = LoadedRecord(
        DecisionRecord(**{**bad.record.__dict__, "subjects": ("nocolon",)}), SOURCE, FULL_BODY
    )
    plan = build_plan(run_of(bad), read_bytes)
    assert [f.code for f in plan.findings] == ["invalid-subject"]
    assert plan.blocked()


def test_link_to_a_record_with_a_gap_is_still_planned() -> None:
    plan = build_plan(
        four(d=entry(4, Status.SUPERSEDED, body="## Scenario\nS\n\n## Outcome\nO\n")), read_bytes
    )
    assert [f.code for f in plan.findings] == ["mapping-gap"]
    assert [r.global_id for r in plan.records] == [A, B, C]
    assert PlannedLink("SUPERSEDES", C, D, None) in plan.links
    assert plan.blocked()


def test_domains_are_distinct_and_sorted() -> None:
    plan = build_plan(
        run_of(
            entry(1, domain="governance"),
            entry(2, domain="architecture"),
            entry(3, domain="governance"),
            entry(4, domain=None),
        ),
        read_bytes,
    )
    assert plan.domains == ("architecture", "governance")


def mapped_record() -> MappedRecord:
    result = build_plan(run_of(entry(1)), read_bytes).records[0]
    return result


def stored(metadata: dict[str, object], status: str = "current") -> Decision:
    return Decision(
        decision_id=UA,
        domain="governance",
        tier="long_term",
        status=status,  # type: ignore[arg-type]
        scenario="S",
        outcome="O",
        reasoning="R",
        source="alpha",
        recorded_by=StoreActor("human", "yining"),
        recorded_at=datetime(2026, 11, 6, tzinfo=UTC),
        metadata=metadata,
    )


def test_classify_new_unchanged_moved_drifted() -> None:
    m = mapped_record()
    same = {"file_sha256": m.file_sha256, "path": m.path}
    assert classify(m, None) == "new"
    assert classify(m, stored(same)) == "unchanged"
    assert classify(m, stored({**same, "path": "docs/elsewhere.md"})) == "moved"
    assert classify(m, stored({**same, "file_sha256": "0" * 64})) == "drifted"


def test_stored_row_without_hash_is_drift() -> None:
    # Something else wrote this UUID: never overwritten, never a crash.
    m = mapped_record()
    assert classify(m, stored({})) == "drifted"
    assert classify(m, stored({"path": m.path})) == "drifted"


def test_missing_links_returns_only_absent() -> None:
    plan = build_plan(four(), read_bytes)
    present = {("SUPERSEDES", UC, UD, None)}
    assert missing_links(plan.links, present) == [plan.links[0]]
    assert missing_links(plan.links, set()) == list(plan.links)


def test_link_stored_with_another_part_is_present() -> None:
    # An edited `part:` must not re-fire the link on every run: Binnacle keeps one link per
    # (from, kind, to) and its part never changes, so a second call would only append
    # transitions. The mismatch is verify's to report, not the link phase's to "repair".
    plan = build_plan(four(), read_bytes)
    present = {("PARTIALLY_SUPERSEDES", UB, UA, "rule 3"), ("SUPERSEDES", UC, UD, None)}
    assert missing_links(plan.links, present) == []
    statuses = {UA: "current", UB: "current", UC: "current", UD: "superseded"}
    findings = verify(plan, statuses, present, {"alpha": 4})
    assert [(f.code, f.subject) for f in findings] == [
        ("verify-link-missing", gid(2)),
        ("verify-link-extra", gid(2)),
    ]


def clean_state() -> tuple[IngestPlan, dict[UUID, str], set[tuple[str, UUID, UUID, str | None]]]:
    plan = build_plan(four(), read_bytes)
    statuses = {UA: "current", UB: "current", UC: "current", UD: "superseded"}
    links = {("PARTIALLY_SUPERSEDES", UB, UA, "rule 2"), ("SUPERSEDES", UC, UD, None)}
    return plan, statuses, links


def test_verify_clean_on_matching_state() -> None:
    plan, statuses, links = clean_state()
    assert verify(plan, statuses, links, {"alpha": 4}) == []


def test_verify_status_for_replaced_record_still_current() -> None:
    plan, statuses, links = clean_state()
    statuses[UD] = "current"
    findings = verify(plan, statuses, links, {"alpha": 4})
    assert [(f.code, f.subject) for f in findings] == [("verify-status", gid(4))]
    assert findings[0].severity == "error"


def test_verify_status_for_partially_replaced_record_not_current() -> None:
    plan, statuses, links = clean_state()
    statuses[UA] = "superseded"
    findings = verify(plan, statuses, links, {"alpha": 4})
    assert [(f.code, f.subject) for f in findings] == [("verify-status", gid(1))]


def test_verify_status_for_record_missing_from_store() -> None:
    plan, statuses, links = clean_state()
    del statuses[UB]
    findings = verify(plan, statuses, links, {"alpha": 4})
    assert [(f.code, f.subject) for f in findings] == [("verify-status", gid(2))]


def test_verify_link_missing() -> None:
    plan, statuses, links = clean_state()
    links.discard(("SUPERSEDES", UC, UD, None))
    findings = verify(plan, statuses, links, {"alpha": 4})
    assert [(f.code, f.subject) for f in findings] == [("verify-link-missing", gid(3))]


def test_verify_link_extra() -> None:
    # The operator reads global ids, not UUIDs: each planned end is named, and the finding
    # is filed under a planned end even when the link comes from a record not in the run.
    plan, statuses, links = clean_state()
    stranger = UUID("00000000-0000-4000-8000-000000000001")
    links.add(("SUPERSEDES", UB, UC, None))
    links.add(("PARTIALLY_SUPERSEDES", stranger, UA, "rule 9"))
    findings = verify(plan, statuses, links, {"alpha": 4})
    assert sorted((f.code, str(f.subject)) for f in findings) == [
        ("verify-link-extra", A),
        ("verify-link-extra", B),
    ]
    by_subject = {f.subject: f for f in findings}
    assert f"SUPERSEDES link {B} -> {C}" in by_subject[gid(2)].message
    assert by_subject[gid(2)].origin == "docs/decisions/DEC-0002-x.md"
    assert f"{stranger} -> {A} (rule 9)" in by_subject[gid(1)].message
    assert by_subject[gid(1)].origin == "docs/decisions/DEC-0001-x.md"


def test_verify_compares_parts_stripped() -> None:
    plan, statuses, links = clean_state()
    links.discard(("PARTIALLY_SUPERSEDES", UB, UA, "rule 2"))
    links.add(("PARTIALLY_SUPERSEDES", UB, UA, " rule 2 "))
    assert verify(plan, statuses, links, {"alpha": 4}) == []


def test_verify_ignores_other_link_kinds() -> None:
    plan, statuses, links = clean_state()
    links.add(("SUPPLEMENTS", UB, UC, None))
    assert verify(plan, statuses, links, {"alpha": 4}) == []


def test_verify_count() -> None:
    plan, statuses, links = clean_state()
    findings = verify(plan, statuses, links, {"alpha": 5})
    assert [(f.code, f.source) for f in findings] == [("verify-count", "alpha")]
    assert "5" in findings[0].message and "4" in findings[0].message
    absent = verify(plan, statuses, links, {})
    assert [f.code for f in absent] == ["verify-count"]
