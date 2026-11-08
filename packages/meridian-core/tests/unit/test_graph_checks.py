"""Supersession graph checks and the stale-citation rule: one test per branch."""

import threading
from collections.abc import Callable
from dataclasses import replace
from datetime import date

import pytest

from meridian.domain.checks import (
    ALL_GRAPH_CHECKS,
    check_chain_depth,
    check_no_mutual_partial_replacement,
    check_no_supersession_cycles,
    check_partially_superseded_citations,
    check_replacement_ordering,
    check_stale_citations,
    check_status_consistency,
    check_supersession_symmetry,
)
from meridian.domain.corpus import Corpus, build_corpus
from meridian.domain.decisions import (
    Citation,
    DecisionRecord,
    Finding,
    GlobalId,
    PartialReplacement,
    Status,
)

# A citing record is written before the replacements it must acknowledge; a record that
# cites nothing defaults to later. Tests about dates pass `on=` explicitly.
EARLY, LATE = date(2026, 1, 1), date(2026, 11, 6)


def gid(raw: str, source: str = "meridian") -> GlobalId:
    return GlobalId.parse(raw, default_source=source)


def _acks(raw: str | tuple[str, ...] | None) -> tuple[GlobalId, ...]:
    if raw is None:
        return ()
    return tuple(gid(r) for r in ((raw,) if isinstance(raw, str) else raw))


def rec(
    raw_id: str,
    *,
    source: str = "meridian",
    status: Status = Status.ACCEPTED,
    supersedes: tuple[str, ...] = (),
    partial: tuple[tuple[str, str], ...] = (),
    superseded_by: tuple[str, ...] = (),
    on: date | None = None,
    cites: tuple[tuple[str, str | tuple[str, ...] | None], ...] = (),
) -> DecisionRecord:
    return DecisionRecord(
        id=gid(raw_id, source),
        title="A decision",
        status=status,
        date=on or (EARLY if cites else LATE),
        deciders=(),
        domain=None,
        subjects=(),
        supersedes=tuple(gid(s) for s in supersedes),
        superseded_by=tuple(gid(s) for s in superseded_by),
        cites=tuple(Citation(gid(t), _acks(r)) for t, r in cites),
        origin=f"{source}/{raw_id}.md",
        supersedes_partial=tuple(PartialReplacement(gid(t, source), p) for t, p in partial),
    )


def corpus_of(*records: DecisionRecord) -> Corpus:
    corpus, findings = build_corpus(list(records))
    assert findings == []
    return corpus


def codes(findings: list[Finding]) -> list[str]:
    return [f.code for f in findings]


def run_with_timeout(fn: Callable[[], list[Finding]]) -> list[Finding]:
    """Fail rather than hang if a check does not terminate."""
    out: list[list[Finding]] = []
    thread = threading.Thread(target=lambda: out.append(fn()), daemon=True)
    thread.start()
    thread.join(timeout=5)
    assert not thread.is_alive(), "check did not terminate"
    return out[0]


# --- symmetry ---------------------------------------------------------------


def test_symmetry_clean_pair() -> None:
    corpus = corpus_of(
        rec("DEC-0001", status=Status.SUPERSEDED, superseded_by=("DEC-0002",)),
        rec("DEC-0002", supersedes=("DEC-0001",)),
    )
    assert check_supersession_symmetry(corpus) == []


def test_symmetry_missing_superseded_by() -> None:
    corpus = corpus_of(rec("DEC-0001"), rec("DEC-0002", supersedes=("DEC-0001",)))
    [f] = check_supersession_symmetry(corpus)
    assert (f.code, f.severity, f.subject, f.origin) == (
        "asymmetric-supersession",
        "error",
        gid("DEC-0001"),
        "meridian/DEC-0001.md",
    )
    assert "meridian:DEC-0001" in f.message
    assert "meridian:DEC-0002" in f.message


def test_symmetry_missing_supersedes() -> None:
    corpus = corpus_of(
        rec("DEC-0001", status=Status.SUPERSEDED, superseded_by=("DEC-0002",)),
        rec("DEC-0002"),
    )
    [f] = check_supersession_symmetry(corpus)
    assert (f.code, f.severity, f.subject, f.origin) == (
        "asymmetric-supersession",
        "error",
        gid("DEC-0002"),
        "meridian/DEC-0002.md",
    )
    assert "meridian:DEC-0001" in f.message
    assert "meridian:DEC-0002" in f.message


def test_symmetry_ignores_targets_absent_from_corpus() -> None:
    corpus = corpus_of(rec("DEC-0002", supersedes=("DEC-0001",)))
    assert check_supersession_symmetry(corpus) == []


def test_symmetry_order_is_by_subject_then_direction() -> None:
    corpus = corpus_of(
        rec("DEC-0003", supersedes=("DEC-0001",)),
        rec("DEC-0002", supersedes=("DEC-0001",)),
        rec("DEC-0001"),
    )
    findings = check_supersession_symmetry(corpus)
    assert [(f.code, str(f.subject)) for f in findings] == [
        ("asymmetric-supersession", "meridian:DEC-0001"),
        ("asymmetric-supersession", "meridian:DEC-0001"),
    ]
    assert "DEC-0002" in findings[0].message
    assert "DEC-0003" in findings[1].message


# --- status consistency -----------------------------------------------------


def test_status_consistent() -> None:
    corpus = corpus_of(
        rec("DEC-0001", status=Status.SUPERSEDED, superseded_by=("DEC-0002",)),
        rec("DEC-0002", supersedes=("DEC-0001",)),
        rec("DEC-0003", status=Status.PROPOSED),
        rec("DEC-0004", status=Status.WITHDRAWN),
    )
    assert check_status_consistency(corpus) == []


def test_status_superseded_by_without_superseded_status() -> None:
    corpus = corpus_of(rec("DEC-0001", superseded_by=("DEC-0002",)), rec("DEC-0002"))
    [f] = check_status_consistency(corpus)
    assert (f.code, f.severity, f.subject, f.origin) == (
        "status-inconsistent",
        "error",
        gid("DEC-0001"),
        "meridian/DEC-0001.md",
    )
    assert "accepted" in f.message


def test_status_superseded_without_superseded_by() -> None:
    corpus = corpus_of(rec("DEC-0001", status=Status.SUPERSEDED))
    [f] = check_status_consistency(corpus)
    assert (f.code, f.severity, f.subject) == ("status-inconsistent", "error", gid("DEC-0001"))
    assert "superseded_by" in f.message


def test_status_findings_follow_record_order() -> None:
    corpus = corpus_of(
        rec("DEC-0002", status=Status.SUPERSEDED),
        rec("DEC-0001", status=Status.SUPERSEDED),
    )
    assert [str(f.subject) for f in check_status_consistency(corpus)] == [
        "meridian:DEC-0001",
        "meridian:DEC-0002",
    ]


# --- cycles -----------------------------------------------------------------


def test_cycles_none_in_chain() -> None:
    corpus = corpus_of(
        rec("DEC-0001"),
        rec("DEC-0002", supersedes=("DEC-0001",)),
        rec("DEC-0003", supersedes=("DEC-0002",)),
    )
    assert check_no_supersession_cycles(corpus) == []


def test_cycles_diamond_is_not_a_cycle() -> None:
    corpus = corpus_of(
        rec("DEC-0001"),
        rec("DEC-0002", supersedes=("DEC-0001",)),
        rec("DEC-0003", supersedes=("DEC-0001",)),
        rec("DEC-0004", supersedes=("DEC-0002", "DEC-0003")),
    )
    assert check_no_supersession_cycles(corpus) == []


def test_cycles_two_cycle_terminates_and_names_members() -> None:
    corpus = corpus_of(
        rec("DEC-0001", supersedes=("DEC-0002",)),
        rec("DEC-0002", supersedes=("DEC-0001",)),
    )
    [f] = run_with_timeout(lambda: check_no_supersession_cycles(corpus))
    assert (f.code, f.severity, f.subject, f.origin) == (
        "supersession-cycle",
        "error",
        gid("DEC-0001"),
        "meridian/DEC-0001.md",
    )
    assert "meridian:DEC-0001" in f.message
    assert "meridian:DEC-0002" in f.message


def test_cycles_self_loop() -> None:
    corpus = corpus_of(rec("DEC-0001", supersedes=("DEC-0001",)))
    [f] = run_with_timeout(lambda: check_no_supersession_cycles(corpus))
    assert (f.code, f.subject) == ("supersession-cycle", gid("DEC-0001"))


def test_cycles_three_cycle_reported_once_with_tail_excluded() -> None:
    corpus = corpus_of(
        rec("DEC-0000", supersedes=("DEC-0001",)),  # leads into the cycle, not part of it
        rec("DEC-0001", supersedes=("DEC-0002",)),
        rec("DEC-0002", supersedes=("DEC-0003",)),
        rec("DEC-0003", supersedes=("DEC-0001",)),
    )
    [f] = run_with_timeout(lambda: check_no_supersession_cycles(corpus))
    assert f.subject == gid("DEC-0001")
    assert "DEC-0000" not in f.message
    for member in ("DEC-0001", "DEC-0002", "DEC-0003"):
        assert f"meridian:{member}" in f.message


def test_cycles_two_disjoint_cycles_ordered_by_smallest_member() -> None:
    corpus = corpus_of(
        rec("DEC-0003", supersedes=("DEC-0004",)),
        rec("DEC-0004", supersedes=("DEC-0003",)),
        rec("DEC-0001", supersedes=("DEC-0002",)),
        rec("DEC-0002", supersedes=("DEC-0001",)),
    )
    findings = run_with_timeout(lambda: check_no_supersession_cycles(corpus))
    assert [str(f.subject) for f in findings] == ["meridian:DEC-0001", "meridian:DEC-0003"]


def test_cycles_many_disjoint_are_sorted_not_in_hash_order() -> None:
    # Eight cycles: an unsorted set of tuples would come out in hash order.
    recs = []
    for i in range(8, 0, -1):
        a, b = f"DEC-{2 * i - 1:04d}", f"DEC-{2 * i:04d}"
        recs += [rec(a, supersedes=(b,)), rec(b, supersedes=(a,))]
    findings = check_no_supersession_cycles(corpus_of(*recs))
    assert [str(f.subject) for f in findings] == [
        f"meridian:DEC-{2 * i - 1:04d}" for i in range(1, 9)
    ]


def test_cycles_ignore_dangling_targets() -> None:
    corpus = corpus_of(rec("DEC-0001", supersedes=("DEC-0099",)))
    assert check_no_supersession_cycles(corpus) == []


# --- stale citations --------------------------------------------------------


def stale_fixture(
    *,
    reviewed_against: str | None = None,
    further: bool = False,
) -> Corpus:
    """portolan:0002 cites meridian:DEC-0001, which DEC-0003 superseded."""
    dec3_superseded_by = ("DEC-0004",) if further else ()
    records = [
        rec("DEC-0001", status=Status.SUPERSEDED, superseded_by=("DEC-0003",)),
        rec(
            "DEC-0003",
            status=Status.SUPERSEDED if further else Status.ACCEPTED,
            supersedes=("DEC-0001",),
            superseded_by=dec3_superseded_by,
        ),
        rec(
            "0002",
            source="portolan",
            cites=(("meridian:DEC-0001", reviewed_against),),
        ),
    ]
    if further:
        records.append(rec("DEC-0004", supersedes=("DEC-0003",)))
    return corpus_of(*records)


def test_stale_citation_regression_unacknowledged() -> None:
    [f] = check_stale_citations(stale_fixture())
    assert (f.code, f.severity, f.subject, f.origin) == (
        "stale-citation",
        "review",
        gid("0002", "portolan"),
        "portolan/0002.md",
    )
    assert "portolan:0002" in f.message
    assert "meridian:DEC-0001" in f.message
    assert "meridian:DEC-0003" in f.message


def test_stale_citation_cleared_by_acknowledging_current_superseder() -> None:
    assert check_stale_citations(stale_fixture(reviewed_against="meridian:DEC-0003")) == []


def test_stale_citation_reraised_by_further_supersession() -> None:
    [f] = check_stale_citations(stale_fixture(reviewed_against="meridian:DEC-0003", further=True))
    assert (f.code, f.severity, f.subject) == ("stale-citation", "review", gid("0002", "portolan"))
    assert "meridian:DEC-0001" in f.message
    assert "meridian:DEC-0004" in f.message
    assert (
        check_stale_citations(stale_fixture(reviewed_against="meridian:DEC-0004", further=True))
        == []
    )


def test_stale_citation_reviewed_against_something_else_does_not_clear() -> None:
    [f] = check_stale_citations(stale_fixture(reviewed_against="meridian:DEC-0001"))
    assert f.code == "stale-citation"


def chain_corpus(reviewed: str | None) -> Corpus:
    return corpus_of(
        rec("DEC-0001", status=Status.SUPERSEDED, superseded_by=("DEC-0002",)),
        rec(
            "DEC-0002",
            status=Status.SUPERSEDED,
            supersedes=("DEC-0001",),
            superseded_by=("DEC-0003",),
        ),
        rec("DEC-0003", supersedes=("DEC-0002",)),
        rec("0002", source="portolan", cites=(("meridian:DEC-0001", reviewed),)),
    )


def test_stale_citation_two_step_chain_intermediate_goes_stale() -> None:
    [f] = check_stale_citations(chain_corpus("meridian:DEC-0002"))
    assert f.code == "stale-citation"
    assert "meridian:DEC-0003" in f.message


def test_stale_citation_two_step_chain_head_clears() -> None:
    assert check_stale_citations(chain_corpus("meridian:DEC-0003")) == []


def test_stale_citation_cycle_in_chain_emits_nothing() -> None:
    corpus = corpus_of(
        rec("DEC-0001", status=Status.SUPERSEDED, superseded_by=("DEC-0002",)),
        rec("DEC-0002", status=Status.SUPERSEDED, superseded_by=("DEC-0001",)),
        rec("0002", source="portolan", cites=(("meridian:DEC-0001", None),)),
    )
    assert run_with_timeout(lambda: check_stale_citations(corpus)) == []


def divergent_corpus(reviewed: str | tuple[str, ...] | None) -> Corpus:
    return corpus_of(
        rec("DEC-0001", status=Status.SUPERSEDED, superseded_by=("DEC-0002", "DEC-0003")),
        rec("DEC-0002", supersedes=("DEC-0001",)),
        rec("DEC-0003", supersedes=("DEC-0001",)),
        rec("0002", source="portolan", cites=(("meridian:DEC-0001", reviewed),)),
    )


def test_two_heads_unacknowledged_names_both() -> None:
    [f] = check_stale_citations(divergent_corpus(None))
    assert f.code == "stale-citation"
    assert "meridian:DEC-0002" in f.message
    assert "meridian:DEC-0003" in f.message


def test_two_heads_one_acknowledged_fires_naming_only_the_uncovered_head() -> None:
    [f] = check_stale_citations(divergent_corpus("meridian:DEC-0002"))
    assert (f.code, f.severity) == ("stale-citation", "review")
    assert "meridian:DEC-0003" in f.message
    assert "meridian:DEC-0002" not in f.message


def test_two_heads_both_acknowledged_clears() -> None:
    both = ("meridian:DEC-0002", "meridian:DEC-0003")
    assert check_stale_citations(divergent_corpus(both)) == []


def test_covering_acknowledgement_with_extra_ids_still_clears() -> None:
    extra = ("meridian:DEC-0002", "meridian:DEC-0003", "meridian:DEC-0001")
    assert check_stale_citations(divergent_corpus(extra)) == []


def test_covering_acknowledgement_stops_covering_after_further_supersession() -> None:
    both = ("meridian:DEC-0002", "meridian:DEC-0003")
    corpus = corpus_of(
        rec("DEC-0001", status=Status.SUPERSEDED, superseded_by=("DEC-0002", "DEC-0003")),
        rec(
            "DEC-0002",
            status=Status.SUPERSEDED,
            supersedes=("DEC-0001",),
            superseded_by=("DEC-0004",),
        ),
        rec("DEC-0003", supersedes=("DEC-0001",)),
        rec("DEC-0004", supersedes=("DEC-0002",)),
        rec("0002", source="portolan", cites=(("meridian:DEC-0001", both),)),
    )
    [f] = check_stale_citations(corpus)
    assert "meridian:DEC-0004" in f.message
    assert "meridian:DEC-0003" not in f.message


def test_superseded_target_with_no_heads_emits_only_status_inconsistent() -> None:
    corpus = corpus_of(
        rec("DEC-0001", status=Status.SUPERSEDED),
        rec("0002", source="portolan", cites=(("meridian:DEC-0001", None),)),
    )
    assert check_stale_citations(corpus) == []
    assert codes(check_status_consistency(corpus)) == ["status-inconsistent"]


def test_stale_citation_only_for_accepted_citers() -> None:
    for status in (Status.PROPOSED, Status.SUPERSEDED, Status.WITHDRAWN):
        base = stale_fixture()
        citer = replace(base.records["portolan:0002"], status=status)
        corpus = Corpus({**base.records, "portolan:0002": citer})
        assert check_stale_citations(corpus) == [], status


def test_stale_citation_ignores_unsuperseded_targets() -> None:
    for status in (Status.ACCEPTED, Status.PROPOSED, Status.WITHDRAWN):
        corpus = corpus_of(
            rec("DEC-0001", status=status),
            rec("0002", source="portolan", cites=(("meridian:DEC-0001", None),)),
        )
        assert check_stale_citations(corpus) == [], status


def test_stale_citation_dangling_target_does_not_crash() -> None:
    corpus = corpus_of(rec("0002", source="portolan", cites=(("meridian:DEC-0099", None),)))
    assert check_stale_citations(corpus) == []


def test_stale_citation_order_is_by_citer_then_target() -> None:
    corpus = corpus_of(
        rec("DEC-0001", status=Status.SUPERSEDED, superseded_by=("DEC-0009",)),
        rec("DEC-0002", status=Status.SUPERSEDED, superseded_by=("DEC-0009",)),
        rec("DEC-0009", supersedes=("DEC-0001", "DEC-0002")),
        rec(
            "0002",
            source="portolan",
            cites=(("meridian:DEC-0002", None), ("meridian:DEC-0001", None)),
        ),
        rec("0001", source="portolan", cites=(("meridian:DEC-0002", None),)),
    )
    findings = check_stale_citations(corpus)
    assert [str(f.subject) for f in findings] == [
        "portolan:0001",
        "portolan:0002",
        "portolan:0002",
    ]
    assert "meridian:DEC-0002" in findings[0].message
    assert "cites meridian:DEC-0001" in findings[1].message
    assert "cites meridian:DEC-0002" in findings[2].message


# --- registry ---------------------------------------------------------------


def test_all_graph_checks_order_is_fixed() -> None:
    assert ALL_GRAPH_CHECKS == (
        check_supersession_symmetry,
        check_status_consistency,
        check_no_supersession_cycles,
        check_stale_citations,
        check_partially_superseded_citations,
        check_no_mutual_partial_replacement,
        check_replacement_ordering,
        check_chain_depth,
    )


def test_clean_corpus_passes_every_check() -> None:
    corpus = corpus_of(
        rec("DEC-0001", status=Status.SUPERSEDED, superseded_by=("DEC-0002",)),
        rec("DEC-0002", supersedes=("DEC-0001",)),
        rec("0001", source="portolan", cites=(("meridian:DEC-0001", "meridian:DEC-0002"),)),
    )
    assert [f for check in ALL_GRAPH_CHECKS for f in check(corpus)] == []


# --- mutation-pinning additions ----------------------------------------------


def test_head_walk_dangling_superseded_by_alone_yields_no_finding() -> None:
    corpus = corpus_of(
        rec("DEC-0001", status=Status.SUPERSEDED, superseded_by=("DEC-0099",)),
        rec("0002", source="portolan", cites=(("meridian:DEC-0001", None),)),
    )
    assert check_stale_citations(corpus) == []


def test_head_walk_skips_dangling_id_but_keeps_real_head() -> None:
    corpus = corpus_of(
        rec("DEC-0001", status=Status.SUPERSEDED, superseded_by=("DEC-0099", "DEC-0002")),
        rec("DEC-0002", supersedes=("DEC-0001",)),
        rec("0002", source="portolan", cites=(("meridian:DEC-0001", None),)),
    )
    [f] = check_stale_citations(corpus)
    assert f.message.endswith(
        "superseded by meridian:DEC-0002; review the citation and add it to reviewed_against"
    )


def test_cyclic_chain_with_a_live_head_still_emits_nothing() -> None:
    # The head DEC-0004 is found before the cycle DEC-0001 <-> DEC-0002 is hit.
    corpus = corpus_of(
        rec("DEC-0001", status=Status.SUPERSEDED, superseded_by=("DEC-0004", "DEC-0002")),
        rec("DEC-0002", status=Status.SUPERSEDED, superseded_by=("DEC-0001",)),
        rec("DEC-0004"),
        rec("0002", source="portolan", cites=(("meridian:DEC-0001", None),)),
    )
    assert run_with_timeout(lambda: check_stale_citations(corpus)) == []


def test_uncovered_heads_listed_sorted_and_comma_separated() -> None:
    corpus = corpus_of(
        rec(
            "DEC-0001", status=Status.SUPERSEDED, superseded_by=("DEC-0004", "DEC-0002", "DEC-0003")
        ),
        rec("DEC-0002", supersedes=("DEC-0001",)),
        rec("DEC-0003", supersedes=("DEC-0001",)),
        rec("DEC-0004", supersedes=("DEC-0001",)),
        rec("0002", source="portolan", cites=(("meridian:DEC-0001", "meridian:DEC-0003"),)),
    )
    [f] = check_stale_citations(corpus)
    assert f.message == (
        "portolan:0002 cites meridian:DEC-0001, which is superseded by "
        "meridian:DEC-0002, meridian:DEC-0004; review the citation and add it to reviewed_against"
    )


def test_same_target_cited_twice_yields_one_finding() -> None:
    corpus = corpus_of(
        rec("DEC-0001", status=Status.SUPERSEDED, superseded_by=("DEC-0002",)),
        rec("DEC-0002", supersedes=("DEC-0001",)),
        rec(
            "0002",
            source="portolan",
            cites=(("meridian:DEC-0001", None), ("meridian:DEC-0001", None)),
        ),
    )
    assert codes(check_stale_citations(corpus)) == ["stale-citation"]


def test_symmetry_forward_findings_precede_reverse_ones_for_one_subject() -> None:
    corpus = corpus_of(
        rec("DEC-0001"),
        rec("DEC-0002", status=Status.SUPERSEDED, superseded_by=("DEC-0001",)),  # reverse
        rec("DEC-0003", supersedes=("DEC-0001",)),  # forward
    )
    first, second = check_supersession_symmetry(corpus)
    assert first.message.startswith("meridian:DEC-0003 supersedes")
    assert second.message.startswith("meridian:DEC-0002 is superseded_by")
    assert first.subject == second.subject == gid("DEC-0001")


def test_symmetry_findings_sorted_by_subject_not_by_declaring_record() -> None:
    corpus = corpus_of(
        rec("DEC-0001", supersedes=("DEC-0005",)),
        rec("DEC-0002", supersedes=("DEC-0003",)),
        rec("DEC-0003"),
        rec("DEC-0005"),
    )
    assert [str(f.subject) for f in check_supersession_symmetry(corpus)] == [
        "meridian:DEC-0003",
        "meridian:DEC-0005",
    ]


def test_cycle_is_rotated_to_smallest_member_and_closed() -> None:
    corpus = corpus_of(
        rec("DEC-0000", supersedes=("DEC-0003",)),  # tail entering at a non-minimal node
        rec("DEC-0001", supersedes=("DEC-0003",)),
        rec("DEC-0002", supersedes=("DEC-0001",)),
        rec("DEC-0003", supersedes=("DEC-0002",)),
    )
    [f] = check_no_supersession_cycles(corpus)
    assert f.subject == gid("DEC-0001")
    assert f.message == (
        "supersession cycle: meridian:DEC-0001 -> meridian:DEC-0003 -> meridian:DEC-0002 "
        "-> meridian:DEC-0001"
    )


def test_overlapping_cycles_are_found_in_sorted_successor_order() -> None:
    corpus = corpus_of(
        rec("DEC-0001", supersedes=("DEC-0003", "DEC-0002")),
        rec("DEC-0002", supersedes=("DEC-0003",)),
        rec("DEC-0003", supersedes=("DEC-0002", "DEC-0001")),
    )
    findings = run_with_timeout(lambda: check_no_supersession_cycles(corpus))
    assert [f.message for f in findings] == [
        (
            "supersession cycle: meridian:DEC-0001 -> meridian:DEC-0002 -> meridian:DEC-0003 "
            "-> meridian:DEC-0001"
        ),
        "supersession cycle: meridian:DEC-0002 -> meridian:DEC-0003 -> meridian:DEC-0002",
    ]


def test_superseded_by_only_cycle_surfaces_as_asymmetry_not_a_cycle() -> None:
    corpus = corpus_of(
        rec("DEC-0001", status=Status.SUPERSEDED, superseded_by=("DEC-0002",)),
        rec("DEC-0002", status=Status.SUPERSEDED, superseded_by=("DEC-0001",)),
        rec("0002", source="portolan", cites=(("meridian:DEC-0001", None),)),
    )
    assert codes(run_with_timeout(lambda: check_supersession_symmetry(corpus))) == [
        "asymmetric-supersession",
        "asymmetric-supersession",
    ]
    assert run_with_timeout(lambda: check_no_supersession_cycles(corpus)) == []
    assert run_with_timeout(lambda: check_stale_citations(corpus)) == []


# --- whole and partial replacement (binnacle ADR 0002) ----------------------
#
# Real cases: meridian DEC-0003 partially replaces DEC-0001 (the projection ruling only;
# the custody framing stands), and portolan 0002 and 0004 each partially replace 0001.

PROJECTION = "the projection ruling"


def test_symmetry_does_not_ask_for_a_mirror_of_a_partial_replacement() -> None:
    corpus = corpus_of(rec("DEC-0001"), rec("DEC-0003", partial=(("DEC-0001", PROJECTION),)))
    assert check_supersession_symmetry(corpus) == []


def test_symmetry_reports_a_superseded_by_naming_a_merely_partial_replacer() -> None:
    corpus = corpus_of(
        rec("DEC-0001", status=Status.SUPERSEDED, superseded_by=("DEC-0003",)),
        rec("DEC-0003", partial=(("DEC-0001", PROJECTION),)),
    )
    [f] = check_supersession_symmetry(corpus)
    assert (f.code, f.subject) == ("asymmetric-supersession", gid("DEC-0003"))


def test_whole_claim_on_an_accepted_record_is_status_inconsistent() -> None:
    corpus = corpus_of(rec("DEC-0001"), rec("DEC-0002", supersedes=("DEC-0001",)))
    [f] = check_status_consistency(corpus)
    assert (f.code, f.severity, f.subject, f.origin) == (
        "status-inconsistent",
        "error",
        gid("DEC-0001"),
        "meridian/DEC-0001.md",
    )
    assert "meridian:DEC-0002" in f.message


def test_whole_claim_on_a_withdrawn_record_is_status_inconsistent() -> None:
    corpus = corpus_of(
        rec("DEC-0001", status=Status.WITHDRAWN), rec("DEC-0002", supersedes=("DEC-0001",))
    )
    assert [(f.code, f.subject) for f in check_status_consistency(corpus)] == [
        ("status-inconsistent", gid("DEC-0001"))
    ]


def test_whole_claim_on_a_superseded_record_is_consistent() -> None:
    corpus = corpus_of(
        rec("DEC-0001", status=Status.SUPERSEDED, superseded_by=("DEC-0002",)),
        rec("DEC-0002", supersedes=("DEC-0001",)),
    )
    assert check_status_consistency(corpus) == []


def test_partial_claim_leaves_the_target_accepted_and_is_consistent() -> None:
    corpus = corpus_of(rec("DEC-0001"), rec("DEC-0003", partial=(("DEC-0001", PROJECTION),)))
    assert check_status_consistency(corpus) == []


def test_two_partial_claims_on_one_target_leave_it_accepted_and_consistent() -> None:
    corpus = corpus_of(
        rec("0001", source="portolan"),
        rec("0002", source="portolan", partial=(("0001", "the Claim inclusion"),)),
        rec("0004", source="portolan", partial=(("0001", "the projection expectation"),)),
    )
    assert check_status_consistency(corpus) == []


def test_only_partially_claimed_record_must_not_be_superseded() -> None:
    # superseded_by is non-empty, so the original rule is satisfied; only the new one fires.
    corpus = corpus_of(
        rec("DEC-0001", status=Status.SUPERSEDED, superseded_by=("DEC-0009",)),
        rec("DEC-0003", partial=(("DEC-0001", PROJECTION),)),
        rec("DEC-0009"),
    )
    [f] = check_status_consistency(corpus)
    assert (f.code, f.severity, f.subject) == ("status-inconsistent", "error", gid("DEC-0001"))
    assert "meridian:DEC-0003" in f.message


def test_named_in_both_kinds_of_claim_is_superseded_and_consistent() -> None:
    corpus = corpus_of(
        rec("DEC-0001", status=Status.SUPERSEDED, superseded_by=("DEC-0002",)),
        rec("DEC-0002", supersedes=("DEC-0001",)),
        rec("DEC-0003", partial=(("DEC-0001", PROJECTION),)),
    )
    assert check_status_consistency(corpus) == []


def test_named_in_both_kinds_of_claim_but_accepted_is_one_finding() -> None:
    corpus = corpus_of(
        rec("DEC-0001"),
        rec("DEC-0002", supersedes=("DEC-0001",)),
        rec("DEC-0003", partial=(("DEC-0001", PROJECTION),)),
    )
    [f] = check_status_consistency(corpus)
    assert f.subject == gid("DEC-0001")


def test_superseded_without_superseder_and_only_partially_claimed_is_one_finding() -> None:
    # Both the original and the new rule are violated; one record, one finding.
    corpus = corpus_of(
        rec("DEC-0001", status=Status.SUPERSEDED),
        rec("DEC-0003", partial=(("DEC-0001", PROJECTION),)),
    )
    [f] = check_status_consistency(corpus)
    assert f.subject == gid("DEC-0001")


def test_superseded_by_on_an_accepted_record_with_a_whole_claim_is_one_finding() -> None:
    corpus = corpus_of(
        rec("DEC-0001", superseded_by=("DEC-0002",)), rec("DEC-0002", supersedes=("DEC-0001",))
    )
    [f] = check_status_consistency(corpus)
    assert f.subject == gid("DEC-0001")


def test_claims_on_records_absent_from_the_corpus_are_ignored_by_status() -> None:
    corpus = corpus_of(
        rec("DEC-0003", supersedes=("DEC-0090",), partial=(("DEC-0091", PROJECTION),))
    )
    assert check_status_consistency(corpus) == []


def test_claim_based_status_findings_are_sorted_by_subject() -> None:
    corpus = corpus_of(
        *[rec(f"DEC-00{n}") for n in (11, 12, 13, 14, 15, 16)],
        rec("DEC-0099", supersedes=tuple(f"DEC-00{n}" for n in (16, 12, 15, 11, 14, 13))),
    )
    assert [str(f.subject) for f in check_status_consistency(corpus)] == [
        f"meridian:DEC-00{n}" for n in (11, 12, 13, 14, 15, 16)
    ]


def partial_fixture(
    *, reviewed: str | tuple[str, ...] | None = None, extra: tuple[DecisionRecord, ...] = ()
) -> Corpus:
    return corpus_of(
        rec("DEC-0001"),
        rec("DEC-0003", partial=(("DEC-0001", PROJECTION),)),
        rec("0002", source="portolan", cites=(("meridian:DEC-0001", reviewed),)),
        *extra,
    )


def test_partial_citation_unacknowledged_names_the_replacer_and_the_part() -> None:
    [f] = check_partially_superseded_citations(partial_fixture())
    assert (f.code, f.severity, f.subject, f.origin) == (
        "partially-superseded-citation",
        "review",
        gid("0002", "portolan"),
        "portolan/0002.md",
    )
    assert "portolan:0002" in f.message
    assert "meridian:DEC-0001" in f.message
    assert f"meridian:DEC-0003 ({PROJECTION})" in f.message
    assert "partially" in f.message


def test_partial_citation_cleared_by_acknowledging_the_replacer() -> None:
    assert check_partially_superseded_citations(partial_fixture(reviewed="meridian:DEC-0003")) == []


def test_partial_citation_acknowledging_the_target_itself_does_not_clear() -> None:
    [f] = check_partially_superseded_citations(partial_fixture(reviewed="meridian:DEC-0001"))
    assert f.code == "partially-superseded-citation"


def test_partial_citation_ignores_unreplaced_targets() -> None:
    corpus = corpus_of(
        rec("DEC-0001"), rec("0002", source="portolan", cites=(("meridian:DEC-0001", None),))
    )
    assert check_partially_superseded_citations(corpus) == []


def test_partial_citation_ignores_a_citation_of_the_replacer_itself() -> None:
    corpus = corpus_of(
        rec("DEC-0001"),
        rec("DEC-0003", partial=(("DEC-0001", PROJECTION),)),
        rec("0002", source="portolan", cites=(("meridian:DEC-0003", None),)),
    )
    assert check_partially_superseded_citations(corpus) == []


def test_partial_citation_only_for_accepted_citers() -> None:
    for status in (Status.PROPOSED, Status.WITHDRAWN, Status.SUPERSEDED):
        corpus = corpus_of(
            rec("DEC-0001"),
            rec("DEC-0003", partial=(("DEC-0001", PROJECTION),)),
            rec("0002", source="portolan", status=status, cites=(("meridian:DEC-0001", None),)),
        )
        assert check_partially_superseded_citations(corpus) == [], status


def test_partial_citation_dangling_target_does_not_crash() -> None:
    corpus = corpus_of(rec("0002", source="portolan", cites=(("meridian:DEC-0404", None),)))
    assert check_partially_superseded_citations(corpus) == []


def portolan_fixture(reviewed: tuple[str, ...], *, third: bool = False) -> Corpus:
    records = [
        rec("0001", source="portolan"),
        rec("0002", source="portolan", partial=(("0001", "the Claim inclusion"),)),
        rec("0004", source="portolan", partial=(("0001", "the projection expectation"),)),
        rec("DEC-0009", cites=(("portolan:0001", reviewed),)),
    ]
    if third:
        records.append(rec("0005", source="portolan", partial=(("0001", "the object set"),)))
    return corpus_of(*records)


def test_two_partial_replacers_both_named_with_their_own_parts() -> None:
    [f] = check_partially_superseded_citations(portolan_fixture(()))
    assert "portolan:0002 (the Claim inclusion)" in f.message
    assert "portolan:0004 (the projection expectation)" in f.message
    assert f.message.index("portolan:0002") < f.message.index("portolan:0004")


def test_partial_citation_acknowledging_one_of_two_names_only_the_other() -> None:
    [f] = check_partially_superseded_citations(portolan_fixture(("portolan:0002",)))
    assert "portolan:0004 (the projection expectation)" in f.message
    assert "portolan:0002 (" not in f.message
    [g] = check_partially_superseded_citations(portolan_fixture(("portolan:0004",)))
    assert "portolan:0002 (the Claim inclusion)" in g.message
    assert "portolan:0004 (" not in g.message


def test_partial_citation_cleared_only_when_every_replacer_is_acknowledged() -> None:
    both = ("portolan:0002", "portolan:0004")
    assert check_partially_superseded_citations(portolan_fixture(both)) == []
    assert (
        check_partially_superseded_citations(portolan_fixture(both + ("meridian:DEC-0001",))) == []
    )


def test_a_new_partial_replacement_grows_the_set_and_reraises() -> None:
    both = ("portolan:0002", "portolan:0004")
    [f] = check_partially_superseded_citations(portolan_fixture(both, third=True))
    assert "portolan:0005 (the object set)" in f.message
    assert "portolan:0002 (" not in f.message
    assert "portolan:0004 (" not in f.message
    assert (
        check_partially_superseded_citations(portolan_fixture((*both, "portolan:0005"), third=True))
        == []
    )


def test_one_replacer_with_two_parts_names_both_parts_and_needs_one_acknowledgement() -> None:
    corpus = corpus_of(
        rec("0001", source="portolan"),
        rec(
            "0004",
            source="portolan",
            partial=(("0001", "the projection expectation"), ("0001", "the Claim inclusion")),
        ),
        rec("DEC-0009", cites=(("portolan:0001", None),)),
    )
    [f] = check_partially_superseded_citations(corpus)
    assert "the projection expectation" in f.message
    assert "the Claim inclusion" in f.message
    assert f.message.index("the Claim inclusion") < f.message.index("the projection expectation")
    cleared = corpus_of(
        rec("0001", source="portolan"),
        rec(
            "0004",
            source="portolan",
            partial=(("0001", "the projection expectation"), ("0001", "the Claim inclusion")),
        ),
        rec("DEC-0009", cites=(("portolan:0001", "portolan:0004"),)),
    )
    assert check_partially_superseded_citations(cleared) == []


def replaced_replacer(
    *, chain: bool = False, two_heads: bool = False, cyclic: bool = False
) -> tuple[DecisionRecord, ...]:
    """DEC-0003 partially replaces DEC-0001 and has itself been wholly replaced."""
    if cyclic:
        return (
            rec(
                "DEC-0003",
                status=Status.SUPERSEDED,
                partial=(("DEC-0001", PROJECTION),),
                supersedes=("DEC-0005",),
                superseded_by=("DEC-0005",),
            ),
            rec(
                "DEC-0005",
                status=Status.SUPERSEDED,
                supersedes=("DEC-0003",),
                superseded_by=("DEC-0003",),
            ),
        )
    heads = ("DEC-0005", "DEC-0006") if two_heads else ("DEC-0005",)
    out = [
        rec(
            "DEC-0003",
            status=Status.SUPERSEDED,
            partial=(("DEC-0001", PROJECTION),),
            superseded_by=("DEC-0004",) if chain else heads,
        )
    ]
    if chain:
        out.append(
            rec("DEC-0004", status=Status.SUPERSEDED, supersedes=("DEC-0003",), superseded_by=heads)
        )
    out += [rec(h, supersedes=("DEC-0004",) if chain else ("DEC-0003",)) for h in heads]
    return tuple(out)


def replaced_corpus(reviewed: tuple[str, ...], **kw: bool) -> Corpus:
    return corpus_of(
        rec("DEC-0001"),
        rec("0002", source="portolan", cites=(("meridian:DEC-0001", reviewed),)),
        *replaced_replacer(**kw),
    )


def test_wholly_replaced_replacer_is_substituted_by_its_head() -> None:
    [f] = check_partially_superseded_citations(replaced_corpus(("meridian:DEC-0003",)))
    assert f"meridian:DEC-0003 ({PROJECTION}; now replaced by meridian:DEC-0005)" in f.message
    assert check_partially_superseded_citations(replaced_corpus(("meridian:DEC-0005",))) == []


def test_replacer_replaced_through_a_chain_needs_the_final_head() -> None:
    [f] = check_partially_superseded_citations(replaced_corpus(("meridian:DEC-0004",), chain=True))
    assert "meridian:DEC-0005" in f.message
    assert (
        check_partially_superseded_citations(replaced_corpus(("meridian:DEC-0005",), chain=True))
        == []
    )


def test_replacer_with_two_heads_needs_both() -> None:
    [f] = check_partially_superseded_citations(
        replaced_corpus(("meridian:DEC-0005",), two_heads=True)
    )
    assert "meridian:DEC-0006" in f.message
    assert f.message.rsplit(" add ", 1)[1] == "meridian:DEC-0006 to reviewed_against"
    both = ("meridian:DEC-0005", "meridian:DEC-0006")
    assert check_partially_superseded_citations(replaced_corpus(both, two_heads=True)) == []


def test_replacer_with_a_cyclic_chain_falls_back_to_itself() -> None:
    assert (
        check_partially_superseded_citations(replaced_corpus(("meridian:DEC-0003",), cyclic=True))
        == []
    )
    [f] = check_partially_superseded_citations(replaced_corpus((), cyclic=True))
    assert f"meridian:DEC-0003 ({PROJECTION})" in f.message


def test_replacer_replaced_in_part_only_is_not_substituted() -> None:
    corpus = corpus_of(
        rec("DEC-0001"),
        rec("DEC-0003", partial=(("DEC-0001", PROJECTION),)),
        rec("DEC-0004", partial=(("DEC-0003", "its scope"),)),
        rec("0002", source="portolan", cites=(("meridian:DEC-0001", "meridian:DEC-0003"),)),
    )
    assert check_partially_superseded_citations(corpus) == []


def test_wholly_replaced_target_is_reported_by_stale_only() -> None:
    corpus = corpus_of(
        rec("DEC-0001", status=Status.SUPERSEDED, superseded_by=("DEC-0002",)),
        rec("DEC-0002", supersedes=("DEC-0001",)),
        rec("DEC-0003", partial=(("DEC-0001", PROJECTION),)),
        rec("0002", source="portolan", cites=(("meridian:DEC-0001", None),)),
    )
    assert check_partially_superseded_citations(corpus) == []
    assert codes(check_stale_citations(corpus)) == ["stale-citation"]


def test_different_targets_may_each_fire_their_own_finding() -> None:
    corpus = corpus_of(
        rec("DEC-0001", status=Status.SUPERSEDED, superseded_by=("DEC-0002",)),
        rec("DEC-0002", supersedes=("DEC-0001",)),
        rec("DEC-0005"),
        rec("DEC-0006", partial=(("DEC-0005", PROJECTION),)),
        rec(
            "0002",
            source="portolan",
            cites=(("meridian:DEC-0001", None), ("meridian:DEC-0005", None)),
        ),
    )
    [stale] = check_stale_citations(corpus)
    [partial] = check_partially_superseded_citations(corpus)
    assert "cites meridian:DEC-0001" in stale.message
    assert "cites meridian:DEC-0005" in partial.message
    assert (stale.code, partial.code) == ("stale-citation", "partially-superseded-citation")


def test_same_target_cited_twice_yields_one_partial_finding() -> None:
    corpus = corpus_of(
        rec("DEC-0001"),
        rec("DEC-0003", partial=(("DEC-0001", PROJECTION),)),
        rec(
            "0002",
            source="portolan",
            cites=(("meridian:DEC-0001", None), ("meridian:DEC-0001", None)),
        ),
    )
    assert len(check_partially_superseded_citations(corpus)) == 1


def test_partial_citation_order_is_by_citer_then_target() -> None:
    corpus = corpus_of(
        *[rec(f"DEC-000{n}") for n in (1, 2)],
        rec("DEC-0009", partial=(("DEC-0001", "a"), ("DEC-0002", "b"))),
        rec(
            "0002",
            source="portolan",
            cites=(("meridian:DEC-0002", None), ("meridian:DEC-0001", None)),
        ),
        rec("0001", source="portolan", cites=(("meridian:DEC-0002", None),)),
        rec("DEC-0007", cites=(("meridian:DEC-0001", None),)),
    )
    findings = check_partially_superseded_citations(corpus)
    assert [(str(f.subject), f.message.split(" cites ")[1].split(",")[0]) for f in findings] == [
        ("meridian:DEC-0007", "meridian:DEC-0001"),
        ("portolan:0001", "meridian:DEC-0002"),
        ("portolan:0002", "meridian:DEC-0001"),
        ("portolan:0002", "meridian:DEC-0002"),
    ]


def test_partial_replacers_are_named_sorted_by_id_not_by_discovery() -> None:
    ids = (16, 12, 15, 11, 14, 13)
    corpus = corpus_of(
        rec("DEC-0001"),
        *[rec(f"DEC-00{n}", partial=(("DEC-0001", f"part {n}"),)) for n in ids],
        rec("0002", source="portolan", cites=(("meridian:DEC-0001", None),)),
    )
    [f] = check_partially_superseded_citations(corpus)
    positions = [
        f.message.index(f"meridian:DEC-00{n} (part {n})") for n in (11, 12, 13, 14, 15, 16)
    ]
    assert positions == sorted(positions)


def test_substituted_heads_are_listed_sorted() -> None:
    heads = tuple(f"DEC-00{n}" for n in (26, 22, 25, 21, 24, 23))
    corpus = corpus_of(
        rec("DEC-0001"),
        rec(
            "DEC-0003",
            status=Status.SUPERSEDED,
            partial=(("DEC-0001", PROJECTION),),
            superseded_by=heads,
        ),
        *[rec(h, supersedes=("DEC-0003",)) for h in heads],
        rec("0002", source="portolan", cites=(("meridian:DEC-0001", None),)),
    )
    [f] = check_partially_superseded_citations(corpus)
    positions = [f.message.index(f"meridian:DEC-00{n}") for n in (21, 22, 23, 24, 25, 26)]
    assert positions == sorted(positions)


def test_clean_corpus_with_a_partial_replacement_passes_every_check() -> None:
    corpus = partial_fixture(reviewed="meridian:DEC-0003")
    for check in ALL_GRAPH_CHECKS:
        assert check(corpus) == [], check.__name__


def test_unacknowledged_partial_replacement_is_found_only_by_the_partial_check() -> None:
    corpus = partial_fixture()
    assert {check.__name__: codes(check(corpus)) for check in ALL_GRAPH_CHECKS} == {
        "check_supersession_symmetry": [],
        "check_status_consistency": [],
        "check_no_supersession_cycles": [],
        "check_stale_citations": [],
        "check_partially_superseded_citations": ["partially-superseded-citation"],
        "check_no_mutual_partial_replacement": [],
        "check_replacement_ordering": [],
        "check_chain_depth": [],
    }


def test_a_record_is_not_asked_to_acknowledge_its_own_partial_replacement() -> None:
    corpus = corpus_of(
        rec("0001", source="portolan"),
        rec(
            "0004",
            source="portolan",
            partial=(("0001", "the projection expectation"),),
            cites=(("portolan:0001", None),),
        ),
    )
    assert check_partially_superseded_citations(corpus) == []


def test_self_replacement_does_not_make_a_record_cite_itself_into_a_finding() -> None:
    corpus = corpus_of(
        rec("0001", source="portolan", partial=(("0001", "a part"),)),
        rec("DEC-0009", cites=(("portolan:0001", None),)),
    )
    assert check_partially_superseded_citations(corpus) == []


def test_acknowledgements_to_add_are_listed_sorted_across_replacers() -> None:
    # DEC-0002 is discovered first but its head sorts last.
    corpus = corpus_of(
        rec("DEC-0001"),
        rec(
            "DEC-0002",
            status=Status.SUPERSEDED,
            partial=(("DEC-0001", "a"),),
            superseded_by=("DEC-0030",),
        ),
        rec(
            "DEC-0003",
            status=Status.SUPERSEDED,
            partial=(("DEC-0001", "b"),),
            superseded_by=("DEC-0020",),
        ),
        rec("DEC-0030", supersedes=("DEC-0002",)),
        rec("DEC-0020", supersedes=("DEC-0003",)),
        rec("0002", source="portolan", cites=(("meridian:DEC-0001", None),)),
    )
    [f] = check_partially_superseded_citations(corpus)
    assert (
        f.message.rsplit(" add ", 1)[1]
        == "meridian:DEC-0020, meridian:DEC-0030 to reviewed_against"
    )


def head_citer_corpus() -> Corpus:
    # A is partially replaced by B; B is wholly replaced by C; C and D both cite A.
    return corpus_of(
        rec("DEC-0001", on=d(1)),
        rec(
            "DEC-0002",
            status=Status.SUPERSEDED,
            partial=(("DEC-0001", PROJECTION),),
            superseded_by=("DEC-0003",),
            on=d(5),
        ),
        rec("DEC-0003", supersedes=("DEC-0002",), on=d(8), cites=(("meridian:DEC-0001", None),)),
        rec("DEC-0004", on=d(6), cites=(("meridian:DEC-0001", None),)),
    )


def test_a_citer_that_is_the_substituted_head_is_not_asked_to_acknowledge_itself() -> None:
    findings = check_partially_superseded_citations(head_citer_corpus())
    assert [str(f.subject) for f in findings] == ["meridian:DEC-0004"]


def test_the_exclusion_is_scoped_to_the_citer_so_others_still_acknowledge_the_head() -> None:
    [f] = check_partially_superseded_citations(head_citer_corpus())
    assert f.message.rsplit(" add ", 1)[1] == "meridian:DEC-0003 to reviewed_against"
    assert (
        "meridian:DEC-0002 (the projection ruling; now replaced by meridian:DEC-0003)" in f.message
    )


# --- acknowledgement follows the record's date (Task 6c) ---------------------------


def d(day: int) -> date:
    return date(2026, 11, day)


def test_the_real_portolan_pair_each_cite_and_partially_replace_0001() -> None:
    # 0002 (earlier) is asked to acknowledge 0004 (later); 0004 is not asked for 0002.
    corpus = corpus_of(
        rec("0001", source="portolan", on=d(1)),
        rec(
            "0002",
            source="portolan",
            on=d(2),
            partial=(("0001", "the Claim inclusion"),),
            cites=(("portolan:0001", None),),
        ),
        rec(
            "0004",
            source="portolan",
            on=d(4),
            partial=(("0001", "the projection expectation"),),
            cites=(("portolan:0001", None),),
        ),
    )
    [f] = check_partially_superseded_citations(corpus)
    assert f.subject == gid("0002", "portolan")
    assert f.message.rsplit(" add ", 1)[1] == "portolan:0004 to reviewed_against"
    assert "portolan:0004 (the projection expectation)" in f.message
    assert "portolan:0002 (" not in f.message


@pytest.mark.parametrize(("replacer_day", "fires"), [(9, False), (10, False), (11, True)])
def test_partial_replacer_must_be_strictly_after_the_citer(replacer_day: int, fires: bool) -> None:
    corpus = corpus_of(
        rec("DEC-0001", on=d(1)),
        rec("DEC-0003", on=d(replacer_day), partial=(("DEC-0001", PROJECTION),)),
        rec("0002", source="portolan", on=d(10), cites=(("meridian:DEC-0001", None),)),
    )
    assert codes(check_partially_superseded_citations(corpus)) == (
        ["partially-superseded-citation"] if fires else []
    )


@pytest.mark.parametrize(("head_day", "fires"), [(9, False), (10, False), (11, True)])
def test_whole_replacer_must_be_strictly_after_the_citer(head_day: int, fires: bool) -> None:
    corpus = corpus_of(
        rec("DEC-0001", status=Status.SUPERSEDED, superseded_by=("DEC-0002",), on=d(1)),
        rec("DEC-0002", supersedes=("DEC-0001",), on=d(head_day)),
        rec("0002", source="portolan", on=d(10), cites=(("meridian:DEC-0001", None),)),
    )
    assert codes(check_stale_citations(corpus)) == (["stale-citation"] if fires else [])


def test_stale_names_only_the_heads_that_postdate_the_citer() -> None:
    corpus = corpus_of(
        rec("DEC-0001", status=Status.SUPERSEDED, superseded_by=("DEC-0002", "DEC-0003"), on=d(1)),
        rec("DEC-0002", supersedes=("DEC-0001",), on=d(5)),
        rec("DEC-0003", supersedes=("DEC-0001",), on=d(15)),
        rec("0002", source="portolan", on=d(10), cites=(("meridian:DEC-0001", None),)),
    )
    [f] = check_stale_citations(corpus)
    assert "superseded by meridian:DEC-0003;" in f.message


def head_dates_corpus(citer_day: int) -> Corpus:
    # DEC-0003 (day 5) partially replaces DEC-0001; DEC-0005 (day 12) wholly replaces DEC-0003.
    return corpus_of(
        rec("DEC-0001", on=d(1)),
        rec(
            "DEC-0003",
            status=Status.SUPERSEDED,
            superseded_by=("DEC-0005",),
            partial=(("DEC-0001", PROJECTION),),
            on=d(5),
        ),
        rec("DEC-0005", supersedes=("DEC-0003",), on=d(12)),
        rec("0002", source="portolan", on=d(citer_day), cites=(("meridian:DEC-0001", None),)),
    )


def test_a_replacer_that_predates_the_citer_still_requires_a_later_head() -> None:
    [f] = check_partially_superseded_citations(head_dates_corpus(8))
    assert f.message.rsplit(" add ", 1)[1] == "meridian:DEC-0005 to reviewed_against"


def test_a_replacer_and_head_that_both_predate_the_citer_require_nothing() -> None:
    assert check_partially_superseded_citations(head_dates_corpus(12)) == []
    assert check_partially_superseded_citations(head_dates_corpus(20)) == []


def test_acknowledgement_compares_the_whole_global_id_not_the_local_part() -> None:
    corpus = corpus_of(
        rec("0001", source="portolan", on=d(1)),
        rec("0002", source="portolan", on=d(5), partial=(("0001", "a part"),)),
        rec("DEC-0009", on=d(2), cites=(("portolan:0001", "meridian:0002"),)),
    )
    [f] = check_partially_superseded_citations(corpus)
    assert f.subject == gid("DEC-0009")


def test_replacers_are_named_by_id_even_when_their_parts_sort_the_other_way() -> None:
    corpus = corpus_of(
        rec("DEC-0001"),
        rec("DEC-0002", partial=(("DEC-0001", "zeta"),)),
        rec("DEC-0003", partial=(("DEC-0001", "alpha"),)),
        rec("0002", source="portolan", cites=(("meridian:DEC-0001", None),)),
    )
    [f] = check_partially_superseded_citations(corpus)
    assert f.message.index("meridian:DEC-0002 (zeta)") < f.message.index(
        "meridian:DEC-0003 (alpha)"
    )


def test_every_unacknowledged_head_of_a_replacer_is_listed_to_add() -> None:
    [f] = check_partially_superseded_citations(replaced_corpus((), two_heads=True))
    assert f.message.rsplit(" add ", 1)[1] == (
        "meridian:DEC-0005, meridian:DEC-0006 to reviewed_against"
    )


@pytest.mark.parametrize("status", [Status.PROPOSED, Status.WITHDRAWN])
def test_partial_citation_also_fires_for_proposed_and_withdrawn_targets(status: Status) -> None:
    corpus = corpus_of(
        rec("DEC-0001", status=status),
        rec("DEC-0003", partial=(("DEC-0001", PROJECTION),)),
        rec("0002", source="portolan", cites=(("meridian:DEC-0001", None),)),
    )
    assert codes(check_partially_superseded_citations(corpus)) == ["partially-superseded-citation"]


# --- stale-citation only owns *superseded* targets ---------------------------------------


def test_stale_citation_ignores_a_target_that_is_not_superseded_even_with_a_chain() -> None:
    """An accepted target with a (status-inconsistent) superseded_by chain belongs to
    check_status_consistency; reporting it as stale as well would double-report it."""
    corpus = corpus_of(
        rec("DEC-0001", superseded_by=("DEC-0003",)),
        rec("DEC-0003", supersedes=("DEC-0001",)),
        rec("DEC-0009", cites=(("DEC-0001", None),)),
    )
    assert check_stale_citations(corpus) == []


# --- replacement ordering ----------------------------------------------------------------

T_EARLY, T_MID, T_LATE = date(2026, 1, 1), date(2026, 6, 1), date(2026, 11, 7)


def test_a_whole_replacement_dated_before_its_target_is_an_error() -> None:
    corpus = corpus_of(
        rec("DEC-0001", status=Status.SUPERSEDED, superseded_by=("DEC-0003",), on=T_LATE),
        rec("DEC-0003", supersedes=("DEC-0001",), on=T_EARLY),
    )
    (f,) = check_replacement_ordering(corpus)
    assert (f.code, f.severity, str(f.subject)) == (
        "replacement-predates-target",
        "error",
        "meridian:DEC-0003",
    )
    for needle in ("meridian:DEC-0003", "meridian:DEC-0001", "2026-01-01", "2026-11-07"):
        assert needle in f.message


def test_a_partial_replacement_dated_before_its_target_is_an_error() -> None:
    corpus = corpus_of(
        rec("DEC-0001", on=T_LATE),
        rec("DEC-0003", partial=(("DEC-0001", PROJECTION),), on=T_EARLY),
    )
    assert codes(check_replacement_ordering(corpus)) == ["replacement-predates-target"]


def test_a_same_day_replacement_is_allowed() -> None:
    corpus = corpus_of(
        rec("DEC-0001", status=Status.SUPERSEDED, superseded_by=("DEC-0003",), on=T_MID),
        rec("DEC-0003", supersedes=("DEC-0001",), on=T_MID),
    )
    assert check_replacement_ordering(corpus) == []


def test_a_later_replacement_is_allowed() -> None:
    corpus = corpus_of(
        rec("DEC-0001", status=Status.SUPERSEDED, superseded_by=("DEC-0003",), on=T_EARLY),
        rec("DEC-0003", supersedes=("DEC-0001",), on=T_LATE),
    )
    assert check_replacement_ordering(corpus) == []


def test_one_day_before_is_flagged() -> None:
    corpus = corpus_of(
        rec("DEC-0001", status=Status.SUPERSEDED, superseded_by=("DEC-0003",), on=date(2026, 6, 2)),
        rec("DEC-0003", supersedes=("DEC-0001",), on=date(2026, 6, 1)),
    )
    assert codes(check_replacement_ordering(corpus)) == ["replacement-predates-target"]


def test_a_target_both_whole_and_partial_is_reported_once() -> None:
    corpus = build_corpus(
        [
            rec("DEC-0001", on=T_LATE),
            rec(
                "DEC-0003",
                supersedes=("DEC-0001",),
                partial=(("DEC-0001", PROJECTION),),
                on=T_EARLY,
            ),
        ]
    )[0]
    assert codes(check_replacement_ordering(corpus)) == ["replacement-predates-target"]


def test_a_target_absent_from_the_corpus_is_skipped() -> None:
    corpus = corpus_of(rec("DEC-0003", supersedes=("DEC-0001",), on=T_EARLY))
    assert check_replacement_ordering(corpus) == []


def test_ordering_findings_are_sorted_by_replacer_then_target() -> None:
    corpus = corpus_of(
        rec("DEC-0001", on=T_LATE),
        rec("DEC-0002", on=T_LATE),
        rec("DEC-0009", supersedes=("DEC-0002", "DEC-0001"), on=T_EARLY),
        rec("DEC-0005", supersedes=("DEC-0001",), on=T_EARLY),
    )
    found = check_replacement_ordering(corpus)
    assert [str(f.subject) for f in found] == [
        "meridian:DEC-0005",
        "meridian:DEC-0009",
        "meridian:DEC-0009",
    ]
    assert "DEC-0001" in found[1].message and "DEC-0002" in found[2].message


CYCLE_DATES = (T_EARLY, T_MID, T_LATE)


def cycle_corpus(*dates: date) -> Corpus:
    a, b, c = dates
    return corpus_of(
        rec(
            "DEC-0001",
            status=Status.SUPERSEDED,
            supersedes=("DEC-0003",),
            superseded_by=("DEC-0002",),
            on=a,
        ),
        rec(
            "DEC-0002",
            status=Status.SUPERSEDED,
            supersedes=("DEC-0001",),
            superseded_by=("DEC-0003",),
            on=b,
        ),
        rec(
            "DEC-0003",
            status=Status.SUPERSEDED,
            supersedes=("DEC-0002",),
            superseded_by=("DEC-0001",),
            on=c,
        ),
    )


@pytest.mark.parametrize("dates", [CYCLE_DATES, CYCLE_DATES[::-1], (T_MID, T_LATE, T_EARLY)])
def test_a_supersession_cycle_is_left_to_the_cycle_check_whatever_its_dates(
    dates: tuple[date, ...],
) -> None:
    """A cycle has a backwards edge under every ordering, so no date can clear it."""
    corpus = cycle_corpus(*dates)
    assert codes(check_no_supersession_cycles(corpus)) == ["supersession-cycle"]
    assert check_replacement_ordering(corpus) == []


def test_a_non_cycle_edge_off_a_cycle_is_still_checked() -> None:
    """B replaces A (outside the cycle) but predates it; the cycle exemption is per edge."""
    corpus = corpus_of(
        rec("DEC-0001", on=T_LATE),
        rec(
            "DEC-0002", supersedes=("DEC-0003", "DEC-0001"), superseded_by=("DEC-0003",), on=T_EARLY
        ),
        rec("DEC-0003", supersedes=("DEC-0002",), superseded_by=("DEC-0002",), on=T_MID),
    )
    found = check_replacement_ordering(corpus)
    assert [(str(f.subject), "DEC-0001" in f.message) for f in found] == [
        ("meridian:DEC-0002", True)
    ]


def test_a_backwards_partial_edge_whose_target_wholly_supersedes_it_is_still_reported() -> None:
    """The exemption holds only for the edges the cycle check can report, and that check
    walks whole `supersedes`. DEC-0003 wholly supersedes DEC-0001, so DEC-0001's *partial*
    claim on DEC-0003 closes no reportable cycle: were it exempted, a replacement recorded
    two months backwards on the wrong record would leave the corpus reading clean."""
    corpus = corpus_of(
        rec("DEC-0003", supersedes=("DEC-0001",), on=T_LATE),
        rec(
            "DEC-0001",
            status=Status.SUPERSEDED,
            superseded_by=("DEC-0003",),
            partial=(("DEC-0003", PROJECTION),),
            on=T_EARLY,
        ),
    )
    assert check_no_supersession_cycles(corpus) == []
    (f,) = check_replacement_ordering(corpus)
    assert (f.code, str(f.subject)) == ("replacement-predates-target", "meridian:DEC-0001")


# --- mutual partial replacement ----------------------------------------------------------

THRESHOLD, FRAMING = "its threshold", "its framing"


def mutual_pair(first: date, second: date) -> Corpus:
    """DEC-0001 and DEC-0002 each declare a partial replacement of the other."""
    return corpus_of(
        rec("DEC-0001", partial=(("DEC-0002", THRESHOLD),), on=first),
        rec("DEC-0002", partial=(("DEC-0001", FRAMING),), on=second),
    )


@pytest.mark.parametrize(
    "dates",
    [(T_MID, T_MID), (T_EARLY, T_LATE), (T_LATE, T_EARLY)],
    ids=["same-day", "smaller-id-earlier", "smaller-id-later"],
)
def test_a_mutual_partial_pair_is_one_error_whatever_its_dates(dates: tuple[date, date]) -> None:
    """Replacement is defined over primitives (binnacle ADR 0002): a ruling that **was in
    force**, and a later decision taking a different position on the question it answered.
    Neither half of a mutual pair was ever in force before the other, so replacement
    between them is undefined, not rare -- records written together partition scope. Dates
    are therefore not in the condition: the same-day case is reported exactly like the two
    differing-dates orderings, so a check that fires only when dates match, or only when
    they differ, turns one of these three red. `(f,)` is the other half of the pinning: the
    pair is one defect, so reporting it once per direction is also wrong."""
    corpus = mutual_pair(*dates)
    (f,) = check_no_mutual_partial_replacement(corpus)
    assert (f.code, f.severity, str(f.subject), f.origin) == (
        "mutual-partial-replacement",
        "error",
        "meridian:DEC-0001",  # the lexicographically smaller id: determinism, not blame
        "meridian/DEC-0001.md",
    )


def test_the_mutual_pair_finding_names_both_records_and_both_parts() -> None:
    """The repair is to delete one of the two declarations, so the reader has to see which
    two they are. Neither half is individually at fault, so the message cannot just name
    the subject."""
    (f,) = check_no_mutual_partial_replacement(mutual_pair(T_EARLY, T_LATE))
    for needle in ("meridian:DEC-0001", "meridian:DEC-0002", THRESHOLD, FRAMING):
        assert needle in f.message, needle


@pytest.mark.parametrize(
    "dates", [(T_MID, T_MID), (T_EARLY, T_LATE)], ids=["same-day", "differing"]
)
def test_a_mutual_partial_pair_is_reported_by_that_check_alone(dates: tuple[date, date]) -> None:
    """One defect, one finding. On differing dates the earlier half also predates its
    target, so `check_replacement_ordering` would report it too -- a double report whose
    remedy ("one of the two dates is wrong") points at the wrong fix, since the repair is
    to delete a declaration. The mutual-pair finding owns the case, exactly as the cycle
    check owns cycles. Dropping that deferral turns the `differing` case red."""
    corpus = mutual_pair(*dates)
    assert {check.__name__: codes(check(corpus)) for check in ALL_GRAPH_CHECKS} == {
        "check_supersession_symmetry": [],
        "check_status_consistency": [],
        "check_no_supersession_cycles": [],
        "check_stale_citations": [],
        "check_partially_superseded_citations": [],
        "check_no_mutual_partial_replacement": ["mutual-partial-replacement"],
        "check_replacement_ordering": [],
        "check_chain_depth": [],
    }


def test_a_one_directional_same_day_partial_replacement_is_clean() -> None:
    """Writing a decision in the morning and replacing part of it in a new record that
    afternoon is real, and `date` has no finer resolution to order the two by. Only the
    reciprocal case is impossible, so this must stay clean under every check."""
    corpus = corpus_of(
        rec("DEC-0001", on=T_MID),
        rec("DEC-0002", partial=(("DEC-0001", THRESHOLD),), on=T_MID),
    )
    for check in ALL_GRAPH_CHECKS:
        assert check(corpus) == [], check.__name__


def test_a_backwards_partial_edge_touching_a_mutual_pair_is_still_reported() -> None:
    """The deferral is that one reciprocal condition on that one edge -- not "either record
    appears in some mutual pair", and not a reachability walk. Round 3 of this plan keyed a
    guard on a broad notion, over-skipped, and silently deleted a legitimate finding; it
    took a full review round to find, because the suite stayed green.

    Both ends are covered. DEC-0001 -> DEC-0003 is a backwards edge whose *replacer* is half
    of the pair; DEC-0004 -> DEC-0002 is one whose *target* is the other half. Only
    DEC-0001 <-> DEC-0002, the reciprocal edge itself, is exempt.
    """
    corpus = corpus_of(
        rec("DEC-0001", partial=(("DEC-0002", FRAMING), ("DEC-0003", PROJECTION)), on=T_MID),
        rec("DEC-0002", partial=(("DEC-0001", THRESHOLD),), on=T_LATE),
        rec("DEC-0003", on=T_LATE),
        rec("DEC-0004", partial=(("DEC-0002", PROJECTION),), on=T_EARLY),
    )
    assert codes(check_no_mutual_partial_replacement(corpus)) == ["mutual-partial-replacement"]
    assert [(str(f.subject), f.code) for f in check_replacement_ordering(corpus)] == [
        ("meridian:DEC-0001", "replacement-predates-target"),
        ("meridian:DEC-0004", "replacement-predates-target"),
    ]


# --- chain depth ---------------------------------------------------------------------------


def chain(n: int) -> Corpus:
    """DEC-1 superseded by DEC-2 ... by DEC-n, newest last, plus a record citing DEC-1.

    The citing record is load-bearing, not scenery: `_heads` is reached only from the two
    citation checks, both of which iterate citations, so a chain nobody cites never enters
    the walk and leaves its depth guard unexercised (re-review 3, NEW-2).
    """
    records = [rec("DEC-CITER", cites=(("DEC-1", None),))]
    for i in range(1, n + 1):
        records.append(
            rec(
                f"DEC-{i}",
                status=Status.SUPERSEDED if i < n else Status.ACCEPTED,
                supersedes=(f"DEC-{i - 1}",) if i > 1 else (),
                superseded_by=(f"DEC-{i + 1}",) if i < n else (),
            )
        )
    return corpus_of(*records)


def test_a_runaway_chain_is_a_finding_naming_the_depth_not_a_recursion_error() -> None:
    corpus = chain(1500)
    [f] = check_chain_depth(corpus)
    assert (f.code, f.severity, "1500" in f.message) == (
        "supersession-chain-too-deep",
        "error",
        True,
    )
    # DEC-CITER's citation sends `check_stale_citations` into the chain: the guard must stop
    # the walk and silence the check, rather than recursing to a RecursionError.
    assert check_stale_citations(corpus) == []
    # and no check that walks heads leaves the interpreter's limit
    for check in ALL_GRAPH_CHECKS:
        check(corpus)


def test_a_long_but_reasonable_chain_is_clean() -> None:
    corpus = chain(300)
    assert check_chain_depth(corpus) == []
    # the walk really runs on a chain this long -- otherwise the runaway test proves nothing
    assert codes(check_stale_citations(corpus)) == ["stale-citation"]


def test_a_chain_at_the_limit_is_walked_and_not_reported() -> None:
    """400 == `_MAX_CHAIN_DEPTH`, written out so lowering the limit turns this red."""
    corpus = chain(400)
    assert check_chain_depth(corpus) == []
    assert codes(check_stale_citations(corpus)) == ["stale-citation"]


def test_a_chain_one_over_the_limit_is_reported_and_not_walked() -> None:
    """The finding says the chain "cannot be walked, so staleness through it is not
    checked". At 401 the two thresholds disagreed, so it was reported *and* walked, with
    `stale-citation` alongside (re-review 3, nit 1)."""
    corpus = chain(401)
    assert codes(check_chain_depth(corpus)) == ["supersession-chain-too-deep"]
    assert check_stale_citations(corpus) == []


def test_a_cycle_longer_than_the_limit_is_left_to_the_cycle_check() -> None:
    """A cycle's depth is an artefact of where the walk cut it, and no length or date can
    clear it, so reporting it here too would be the double report the standing rule
    forbids -- and `check_chain_depth`'s own docstring says cycles are reported elsewhere.

    402 members, not 401: at exactly 401 an off-by-one in the taint set leaves the suite
    green, because the cycle is reported either way. Two over the limit is the shortest
    length that tells a correct taint from one that is one member short (re-review 4,
    R4)."""
    members = [
        rec(
            f"DEC-{i}",
            status=Status.SUPERSEDED,
            supersedes=(f"DEC-{(i - 2) % 402 + 1}",),
            superseded_by=(f"DEC-{i % 402 + 1}",),
        )
        for i in range(1, 403)
    ]
    corpus = corpus_of(*members)
    assert codes(check_no_supersession_cycles(corpus)) == ["supersession-cycle"]
    assert check_chain_depth(corpus) == []


def test_a_deep_chain_beside_a_cycle_is_still_reported() -> None:
    """Deferring to the cycle check must not silence an unrelated runaway chain."""
    cyclic = (
        rec("CY-1", status=Status.SUPERSEDED, supersedes=("CY-2",), superseded_by=("CY-2",)),
        rec("CY-2", status=Status.SUPERSEDED, supersedes=("CY-1",), superseded_by=("CY-1",)),
    )
    corpus = corpus_of(*cyclic, *chain(500).records.values())
    assert codes(check_no_supersession_cycles(corpus)) == ["supersession-cycle"]
    assert codes(check_chain_depth(corpus)) == ["supersession-chain-too-deep"]
