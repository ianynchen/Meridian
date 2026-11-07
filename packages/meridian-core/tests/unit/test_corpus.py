"""Corpus assembly and reference resolution: one test per branch."""

from dataclasses import replace
from datetime import date

from meridian.domain.corpus import Corpus, build_corpus, resolve_references
from meridian.domain.decisions import (
    Citation,
    DecisionRecord,
    Finding,
    GlobalId,
    PartialReplacement,
    Status,
)


def gid(raw: str, source: str = "meridian") -> GlobalId:
    return GlobalId.parse(raw, default_source=source)


def rec(
    raw_id: str,
    *,
    source: str = "meridian",
    title: str = "A decision",
    origin: str | None = None,
    supersedes: tuple[str, ...] = (),
    partial: tuple[tuple[str, str], ...] = (),
    superseded_by: tuple[str, ...] = (),
    cites: tuple[tuple[str, str | None], ...] = (),
) -> DecisionRecord:
    return DecisionRecord(
        id=gid(raw_id, source),
        title=title,
        status=Status.ACCEPTED,
        date=date(2026, 11, 6),
        deciders=(),
        domain=None,
        subjects=(),
        supersedes=tuple(gid(s, source) for s in supersedes),
        superseded_by=tuple(gid(s, source) for s in superseded_by),
        cites=tuple(Citation(gid(t, source), (gid(r, source),) if r else ()) for t, r in cites),
        origin=origin or f"{source}/{raw_id}.md",
        supersedes_partial=tuple(PartialReplacement(gid(t, source), p) for t, p in partial),
    )


REGISTERED = ("meridian", "portolan")


def codes(findings: list[Finding]) -> list[str]:
    return [f.code for f in findings]


def test_build_corpus_keys_records_by_global_id() -> None:
    a, b = rec("DEC-0001"), rec("0002", source="portolan")
    corpus, findings = build_corpus([a, b])
    assert findings == []
    assert dict(corpus.records) == {"meridian:DEC-0001": a, "portolan:0002": b}


def test_build_corpus_empty() -> None:
    corpus, findings = build_corpus([])
    assert dict(corpus.records) == {}
    assert findings == []


def test_get_returns_record_or_none() -> None:
    a = rec("DEC-0001")
    corpus, _ = build_corpus([a])
    assert corpus.get(gid("DEC-0001")) is a
    assert corpus.get(gid("DEC-0002")) is None
    assert corpus.get(gid("dec-0001")) is None  # ids are case-sensitive
    assert isinstance(corpus, Corpus)


def test_records_are_ordered_by_key_regardless_of_input_order() -> None:
    b, a = rec("DEC-0002"), rec("DEC-0001")
    corpus, _ = build_corpus([b, a])
    assert list(corpus.records) == ["meridian:DEC-0001", "meridian:DEC-0002"]


def test_duplicate_id_keeps_first_and_reports_the_later() -> None:
    first = rec("DEC-0001", title="first", origin="a/DEC-0001.md")
    second = rec("DEC-0001", title="second", origin="b/DEC-0001.md")
    corpus, findings = build_corpus([first, second])
    assert corpus.get(gid("DEC-0001")) is first
    assert len(corpus.records) == 1
    assert len(findings) == 1
    f = findings[0]
    assert (f.code, f.severity, f.subject) == ("duplicate-id", "error", gid("DEC-0001"))
    assert f.origin == "b/DEC-0001.md"
    assert "a/DEC-0001.md" in f.message
    assert "meridian:DEC-0001" in f.message


def test_three_copies_report_two_findings_and_keep_the_first() -> None:
    first = rec("DEC-0001", origin="a.md")
    corpus, findings = build_corpus(
        [first, rec("DEC-0001", origin="b.md"), rec("DEC-0001", origin="c.md")]
    )
    assert corpus.get(gid("DEC-0001")) is first
    assert [f.origin for f in findings] == ["b.md", "c.md"]
    assert all("a.md" in f.message for f in findings)


def test_same_local_id_in_different_sources_is_not_a_duplicate() -> None:
    corpus, findings = build_corpus([rec("0001"), rec("0001", source="portolan")])
    assert findings == []
    assert len(corpus.records) == 2


def test_resolved_references_produce_no_findings() -> None:
    corpus, _ = build_corpus(
        [
            rec("DEC-0001"),
            rec("0002", source="portolan"),
            rec(
                "DEC-0003",
                supersedes=("DEC-0001",),
                cites=(("portolan:0002", "meridian:DEC-0001"),),
            ),
        ]
    )
    assert resolve_references(corpus, REGISTERED) == []


def test_bare_supersedes_resolves_within_own_source() -> None:
    # The bare id parsed to meridian:DEC-0001; a portolan record of the same local id
    # must not be what satisfies it.
    corpus, _ = build_corpus(
        [rec("DEC-0001", source="portolan"), rec("DEC-0003", supersedes=("DEC-0001",))]
    )
    found = resolve_references(corpus, REGISTERED)
    assert codes(found) == ["dangling-reference"]
    assert "meridian:DEC-0001" in found[0].message


def test_dangling_supersedes_names_both_ends() -> None:
    corpus, _ = build_corpus([rec("DEC-0001"), rec("DEC-0003", supersedes=("DEC-0009",))])
    (f,) = resolve_references(corpus, REGISTERED)
    assert (f.code, f.severity) == ("dangling-reference", "error")
    assert f.subject == gid("DEC-0003")
    assert f.origin == "meridian/DEC-0003.md"
    assert "meridian:DEC-0003" in f.message
    assert "meridian:DEC-0009" in f.message
    assert "supersedes" in f.message


def test_dangling_superseded_by() -> None:
    corpus, _ = build_corpus([rec("DEC-0001", superseded_by=("DEC-0009",))])
    (f,) = resolve_references(corpus, REGISTERED)
    assert f.code == "dangling-reference"
    assert "superseded_by" in f.message
    assert "meridian:DEC-0009" in f.message


def test_dangling_cite_target() -> None:
    corpus, _ = build_corpus([rec("DEC-0001"), rec("DEC-0003", cites=(("DEC-0009", None),))])
    (f,) = resolve_references(corpus, REGISTERED)
    assert f.code == "dangling-reference"
    assert "cites" in f.message
    assert "meridian:DEC-0009" in f.message


def test_dangling_reviewed_against() -> None:
    corpus, _ = build_corpus([rec("DEC-0001"), rec("DEC-0003", cites=(("DEC-0001", "DEC-0009"),))])
    (f,) = resolve_references(corpus, REGISTERED)
    assert f.code == "dangling-reference"
    assert "reviewed_against" in f.message
    assert "meridian:DEC-0009" in f.message


def test_dangling_element_of_reviewed_against_list() -> None:
    cite = Citation(gid("DEC-0001"), (gid("DEC-0001"), gid("DEC-0009")))
    record = replace(rec("DEC-0003"), cites=(cite,))
    corpus, _ = build_corpus([rec("DEC-0001"), record])
    (f,) = resolve_references(corpus, REGISTERED)
    assert f.code == "dangling-reference"
    assert "reviewed_against" in f.message
    assert "meridian:DEC-0009" in f.message


def test_cite_without_reviewed_against_is_fine() -> None:
    corpus, _ = build_corpus([rec("DEC-0001"), rec("DEC-0003", cites=(("DEC-0001", None),))])
    assert resolve_references(corpus, REGISTERED) == []


def test_unregistered_source_is_unknown_source_not_dangling() -> None:
    corpus, _ = build_corpus([rec("DEC-0001", supersedes=("ghost:0001",))])
    (f,) = resolve_references(corpus, REGISTERED)
    assert (f.code, f.severity, f.subject) == ("unknown-source", "error", gid("DEC-0001"))
    assert "ghost" in f.message
    assert "ghost:0001" in f.message
    assert "meridian:DEC-0001" in f.message


def test_loaded_but_unregistered_source_is_still_unknown_source() -> None:
    # "unknown" means not in the registry, however many records were loaded from it.
    corpus, _ = build_corpus(
        [rec("DEC-0001", supersedes=("ghost:0001",)), rec("0001", source="ghost")]
    )
    assert codes(resolve_references(corpus, REGISTERED)) == ["unknown-source"]


def test_registered_source_with_no_loaded_records_is_unloaded_not_dangling() -> None:
    # A subset load (or a source that carries no records, like sextant) cannot verify a
    # reference into it: that is unverifiable, not broken.
    corpus, _ = build_corpus([rec("DEC-0001", supersedes=("sextant:0001",))])
    (f,) = resolve_references(corpus, (*REGISTERED, "sextant"))
    assert (f.code, f.severity, f.subject) == ("unloaded-source", "review", gid("DEC-0001"))
    assert "sextant:0001" in f.message
    assert "meridian:DEC-0001" in f.message


def test_registered_source_with_loaded_records_still_dangles() -> None:
    corpus, _ = build_corpus(
        [rec("DEC-0001", supersedes=("portolan:0009",)), rec("0001", source="portolan")]
    )
    assert codes(resolve_references(corpus, REGISTERED)) == ["dangling-reference"]


def test_unknown_source_in_each_reference_field() -> None:
    corpus, _ = build_corpus(
        [
            rec(
                "DEC-0001",
                superseded_by=("g1:1",),
                cites=(("g2:1", "g3:1"),),
            )
        ]
    )
    found = resolve_references(corpus, REGISTERED)
    assert codes(found) == ["unknown-source"] * 3


def test_every_bad_reference_is_reported_in_field_order() -> None:
    corpus, _ = build_corpus(
        [
            rec("DEC-0001"),
            rec(
                "DEC-0002",
                supersedes=("DEC-0008", "ghost:1"),
                superseded_by=("DEC-0009",),
                cites=(("DEC-0007", "DEC-0006"),),
            ),
        ]
    )
    found = resolve_references(corpus, REGISTERED)
    assert codes(found) == [
        "dangling-reference",
        "unknown-source",
        "dangling-reference",
        "dangling-reference",
        "dangling-reference",
    ]
    targets = ["meridian:DEC-0008", "ghost:1", "meridian:DEC-0009", "meridian:DEC-0007"]
    targets.append("meridian:DEC-0006")
    for finding, target in zip(found, targets, strict=True):
        assert target in finding.message


def test_findings_ordered_by_record_key_not_input_order() -> None:
    corpus, _ = build_corpus(
        [
            rec("DEC-0002", supersedes=("DEC-0090",)),
            rec("DEC-0001", supersedes=("DEC-0091",)),
        ]
    )
    found = resolve_references(corpus, REGISTERED)
    assert [f.subject for f in found] == [gid("DEC-0001"), gid("DEC-0002")]


def test_reference_findings_carry_the_target_source_structurally() -> None:
    corpus, _ = build_corpus(
        [
            rec("DEC-0001", supersedes=("ghost:0001",)),
            rec("DEC-0002", supersedes=("sextant:0001",)),
            rec("DEC-0003", supersedes=("portolan:0009",)),
            rec("0001", source="portolan"),
        ]
    )
    found = resolve_references(corpus, (*REGISTERED, "sextant"))
    assert {f.code: f.source for f in found} == {
        "unknown-source": "ghost",
        "unloaded-source": "sextant",
        "dangling-reference": "portolan",
    }


# --- partial replacement resolves like any other reference -------------------


def test_resolved_partial_replacement_produces_no_findings() -> None:
    corpus, _ = build_corpus(
        [rec("DEC-0001"), rec("DEC-0003", partial=(("DEC-0001", "the projection ruling"),))]
    )
    assert resolve_references(corpus, REGISTERED) == []


def test_dangling_partial_replacement_target_is_dangling_reference() -> None:
    corpus, _ = build_corpus(
        [rec("DEC-0001"), rec("DEC-0003", partial=(("DEC-0009", "the projection ruling"),))]
    )
    (f,) = resolve_references(corpus, REGISTERED)
    assert (f.code, f.severity, f.subject) == ("dangling-reference", "error", gid("DEC-0003"))
    assert f.source == "meridian"
    assert "meridian:DEC-0009" in f.message
    assert "supersedes" in f.message


def test_partial_replacement_into_unknown_or_unloaded_source_is_classified() -> None:
    corpus, _ = build_corpus(
        [
            rec(
                "DEC-0003",
                partial=(("ghost:0001", "a"), ("sextant:0001", "b"), ("portolan:0009", "c")),
            ),
            rec("0001", source="portolan"),
        ]
    )
    found = resolve_references(corpus, ("meridian", "portolan", "sextant"))
    assert [(f.code, f.severity, f.source) for f in found] == [
        ("unknown-source", "error", "ghost"),
        ("unloaded-source", "review", "sextant"),
        ("dangling-reference", "error", "portolan"),
    ]


def test_whole_references_are_resolved_before_partial_ones_in_one_record() -> None:
    corpus, _ = build_corpus(
        [rec("DEC-0003", partial=(("DEC-0008", "x"),), supersedes=("DEC-0009",))]
    )
    found = resolve_references(corpus, REGISTERED)
    assert [f.message.split(": ")[0] for f in found] == [
        "meridian:DEC-0003 supersedes meridian:DEC-0009",
        "meridian:DEC-0003 supersedes meridian:DEC-0008",
    ]
