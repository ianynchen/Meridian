"""Supersession graph checks and the stale-citation rule: one test per branch."""

import threading
from collections.abc import Callable
from dataclasses import replace
from datetime import date

from meridian.domain.checks import (
    ALL_GRAPH_CHECKS,
    check_no_supersession_cycles,
    check_stale_citations,
    check_status_consistency,
    check_supersession_symmetry,
)
from meridian.domain.corpus import Corpus, build_corpus
from meridian.domain.decisions import Citation, DecisionRecord, Finding, GlobalId, Status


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
    superseded_by: tuple[str, ...] = (),
    cites: tuple[tuple[str, str | tuple[str, ...] | None], ...] = (),
) -> DecisionRecord:
    return DecisionRecord(
        id=gid(raw_id, source),
        title="A decision",
        status=status,
        date=date(2026, 11, 6),
        deciders=(),
        domain=None,
        subjects=(),
        supersedes=tuple(gid(s) for s in supersedes),
        superseded_by=tuple(gid(s) for s in superseded_by),
        cites=tuple(Citation(gid(t), _acks(r)) for t, r in cites),
        origin=f"{source}/{raw_id}.md",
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
