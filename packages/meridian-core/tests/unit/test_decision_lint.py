"""`lint_corpus` and front-matter splitting: every check runs, output is deterministic.

All tests are in-memory: `lint_corpus` takes the `RecordSource` port, so a stub stands in
for the filesystem.
"""

import ast
import random
from collections.abc import Iterable
from pathlib import Path

import pytest

from meridian.application import decision_lint
from meridian.application.decision_lint import (
    LintReport,
    lint_corpus,
    run_lint,
    split_front_matter,
    split_record,
)
from meridian.domain.decisions import Finding, GlobalId
from meridian.domain.registry import Registry, Source


class StubSource:
    """A `RecordSource` over a dict: source name -> [(origin, text)]."""

    def __init__(
        self, files: dict[str, list[tuple[str, str]]] | None = None, siblings: Iterable[str] = ()
    ) -> None:
        self.files = files or {}
        self.siblings = list(siblings)

    def discover(self, source: Source) -> Iterable[tuple[str, str]]:
        return iter(self.files.get(source.name, []))

    def siblings_with_decisions(self) -> Iterable[str]:
        return iter(self.siblings)


def doc(
    raw_id: str = "DEC-0001",
    *,
    status: str = "accepted",
    title: str | None = None,
    extra: str = "",
    body: str = "Body.\n",
) -> str:
    title_line = f"title: {title or 'T ' + raw_id}\n" if title != "" else ""
    # A record that cites is written before the replacements it must acknowledge.
    when = "2026-01-01" if "cites:" in extra else "2026-11-06"
    return (
        f'---\nid: "{raw_id}"\n{title_line}status: {status}\ndate: {when}\n'
        f"deciders: [human:yining]\n{extra}---\n{body}"
    )


def src(name: str = "meridian", pattern: str = r"DEC-\d{4}") -> Source:
    return Source(name, f"{name}/docs/decisions", pattern)


def reg(*sources: Source, known_empty: tuple[str, ...] = ()) -> Registry:
    return Registry("..", sources or (src(),), known_empty)


def files(name: str, *docs: tuple[str, str]) -> dict[str, list[tuple[str, str]]]:
    return {name: [(f"{name}/docs/decisions/{fname}", text) for fname, text in docs]}


def run(
    registry: Registry, source: StubSource, last_counts: dict[str, int] | None = None
) -> LintReport:
    return lint_corpus(registry, source, last_counts)


def codes(report: LintReport) -> list[str]:
    return [f.code for f in report.findings]


# --- the happy path and the report -------------------------------------------------


def test_clean_corpus_has_no_findings_and_counts_per_source() -> None:
    stub = StubSource(
        {
            **files("meridian", ("a.md", doc("DEC-0001")), ("b.md", doc("DEC-0002"))),
            **files("portolan", ("a.md", doc("0001"))),
        }
    )
    report = run(reg(src(), src("portolan", pattern=r"\d{4}")), stub)
    assert report.findings == ()
    assert dict(report.counts) == {"meridian": 2, "portolan": 1}
    assert report.worst_severity() is None


def test_counts_include_sources_with_no_files_and_malformed_files() -> None:
    stub = StubSource(files("meridian", ("a.md", "no front matter")))
    report = run(reg(src(), src("portolan", pattern=r"\d{4}")), stub)
    assert dict(report.counts) == {"meridian": 1, "portolan": 0}


def _finding(severity: str) -> Finding:
    return Finding("x", severity, None, "m", "o")  # type: ignore[arg-type]


def test_worst_severity_is_error_when_any_error() -> None:
    report = LintReport((_finding("review"), _finding("error")), {})
    assert report.worst_severity() == "error"


def test_worst_severity_is_review_when_only_reviews() -> None:
    assert LintReport((_finding("review"),), {}).worst_severity() == "review"


def test_worst_severity_is_none_when_empty() -> None:
    assert LintReport((), {}).worst_severity() is None


# --- every stage of the pipeline runs ------------------------------------------------

SUPERSEDED_PAIR = (
    ("b.md", doc("DEC-0002", status="superseded", extra="superseded_by: [DEC-0003]\n")),
    ("c.md", doc("DEC-0003", extra="supersedes: [DEC-0002]\n")),
)

STAGES: dict[str, tuple[Registry, StubSource]] = {
    "missing-field": (reg(), StubSource(files("meridian", ("a.md", doc(title=""))))),
    "duplicate-id": (
        reg(),
        StubSource(files("meridian", ("a.md", doc()), ("b.md", doc()))),
    ),
    "dangling-reference": (
        reg(),
        StubSource(files("meridian", ("a.md", doc(extra="supersedes: [DEC-0099]\n")))),
    ),
    "unknown-source": (
        reg(),
        StubSource(files("meridian", ("a.md", doc(extra="supersedes: [nope:DEC-0099]\n")))),
    ),
    "unloaded-source": (
        reg(src(), src("portolan", pattern=r"\d{4}"), known_empty=("portolan",)),
        StubSource(files("meridian", ("a.md", doc(extra="supersedes: [portolan:0001]\n")))),
    ),
    "asymmetric-supersession": (
        reg(),
        StubSource(
            files(
                "meridian",
                ("a.md", doc("DEC-0001", extra="supersedes: [DEC-0002]\n")),
                ("b.md", doc("DEC-0002")),
            )
        ),
    ),
    "status-inconsistent": (
        reg(),
        StubSource(files("meridian", ("a.md", doc(status="superseded")))),
    ),
    "supersession-cycle": (
        reg(),
        StubSource(
            files(
                "meridian",
                (
                    "a.md",
                    doc("DEC-0001", extra="supersedes: [DEC-0002]\nsuperseded_by: [DEC-0002]\n"),
                ),
                (
                    "b.md",
                    doc("DEC-0002", extra="supersedes: [DEC-0001]\nsuperseded_by: [DEC-0001]\n"),
                ),
            )
        ),
    ),
    "stale-citation": (
        reg(),
        StubSource(
            files(
                "meridian",
                *SUPERSEDED_PAIR,
                ("d.md", doc("DEC-0004", extra="cites:\n  - id: DEC-0002\n")),
            )
        ),
    ),
    "source-shrunk": (reg(), StubSource(files("meridian", ("a.md", doc())))),
    "unregistered-source": (reg(), StubSource(siblings=["tradewind"])),
    "id-pattern-mismatch": (
        reg(),
        StubSource(files("meridian", ("a.md", doc("DEC-1")))),
    ),
}


# last-run counts (the counts file) for the stages that need a floor
STAGE_COUNTS = {"source-shrunk": {"meridian": 5}}


@pytest.mark.parametrize("code", sorted(STAGES))
def test_every_stage_of_the_pipeline_runs(code: str) -> None:
    registry, stub = STAGES[code]
    assert code in codes(run(registry, stub, STAGE_COUNTS.get(code)))


# --- id pattern ------------------------------------------------------------------------


def test_id_pattern_must_match_the_whole_local_id() -> None:
    stub = StubSource(files("meridian", ("a.md", doc("DEC-00012"))))
    report = run(reg(), stub)
    assert codes(report) == ["id-pattern-mismatch"]
    assert report.findings[0].severity == "error"
    assert report.findings[0].subject == GlobalId("meridian", "DEC-00012")
    assert report.findings[0].origin == "meridian/docs/decisions/a.md"


def test_record_failing_the_id_pattern_stays_in_the_corpus() -> None:
    # Non-conforming, not unusable: dropping it would silently skip reference checks.
    stub = StubSource(
        files(
            "meridian",
            ("a.md", doc("DEC-1")),
            ("b.md", doc("DEC-0002", extra="supersedes: [DEC-1]\n")),
        )
    )
    report = run(reg(), stub)
    assert "dangling-reference" not in codes(report)
    assert "asymmetric-supersession" in codes(report)  # the pair is still checked


def test_id_pattern_matching_id_is_clean() -> None:
    assert run(reg(), StubSource(files("meridian", ("a.md", doc("DEC-0012"))))).findings == ()


# --- front-matter splitting -----------------------------------------------------------


def test_split_returns_the_front_matter_text() -> None:
    assert split_front_matter("---\na: 1\nb: 2\n---\nbody\n") == ("ok", "a: 1\nb: 2")


def test_split_without_front_matter() -> None:
    assert split_front_matter("# Just a heading\n---\nx\n")[0] == "missing"


def test_split_delimiter_with_trailing_space_is_not_a_delimiter() -> None:
    assert split_front_matter("--- \na: 1\n---\n")[0] == "missing"
    assert split_front_matter("---\na: 1\n--- \n")[0] == "unterminated"


def test_split_empty_text_has_no_front_matter() -> None:
    assert split_front_matter("")[0] == "missing"


def test_split_requires_the_delimiter_on_the_first_line() -> None:
    assert split_front_matter("\n---\na: 1\n---\n")[0] == "missing"


def test_split_unterminated() -> None:
    assert split_front_matter("---\na: 1\nbody forever\n")[0] == "unterminated"


def test_split_lone_opening_delimiter_is_unterminated() -> None:
    assert split_front_matter("---")[0] == "unterminated"


def test_split_crlf() -> None:
    assert split_front_matter("---\r\na: 1\r\n---\r\nbody\r\n") == ("ok", "a: 1")


def test_split_file_that_is_only_front_matter_without_trailing_newline() -> None:
    assert split_front_matter("---\na: 1\n---") == ("ok", "a: 1")


def test_split_record_returns_the_body() -> None:
    text = "---\nid: X\n---\n\nPreamble\n\n## Scenario\ntext\n"
    assert split_record(text) == ("ok", "id: X", "\nPreamble\n\n## Scenario\ntext\n")


def test_split_record_normalises_crlf_in_body() -> None:
    # The body feeds section extraction and must not depend on the editor's line ends.
    kind, _, body = split_record("---\r\nid: X\r\n---\r\n## A\r\ntext\r\n")
    assert (kind, body) == ("ok", "## A\ntext\n")


def test_split_record_body_is_empty_unless_ok() -> None:
    assert split_record("no front matter\n")[2] == ""
    assert split_record("---\na: 1\nbody forever\n")[2] == ""


def test_run_lint_loads_every_corpus_record() -> None:
    stub = StubSource(
        files(
            "meridian",
            ("a.md", doc("DEC-0001", body="## Scenario\ntext\n")),
            ("b.md", doc("DEC-0002", body="## Scenario\nother\n")),
        )
    )
    result = run_lint(reg(), stub)
    assert set(result.loaded) == set(result.corpus.records)
    gid = "meridian:DEC-0001"
    assert "## Scenario" in result.loaded[gid].body
    assert result.loaded[gid].record is result.corpus.records[gid]
    assert result.loaded[gid].source.name == "meridian"


def test_run_lint_keeps_the_body_of_the_first_duplicate() -> None:
    stub = StubSource(
        files("meridian", ("a.md", doc(body="first\n")), ("b.md", doc(body="second\n")))
    )
    result = run_lint(reg(), stub)
    assert result.loaded["meridian:DEC-0001"].body == "first\n"


def test_run_lint_report_equals_lint_corpus() -> None:
    stub = StubSource(files("meridian", ("a.md", doc("DEC-0001")), ("b.md", "no front matter")))
    assert run_lint(reg(), stub, {"meridian": 5}).report == lint_corpus(
        reg(), stub, {"meridian": 5}
    )


def test_split_empty_front_matter() -> None:
    assert split_front_matter("---\n---\n") == ("ok", "")


def test_split_first_closing_delimiter_wins() -> None:
    assert split_front_matter("---\na: 1\n---\nbody\n---\nmore\n") == ("ok", "a: 1")


def test_split_does_not_close_on_a_longer_dash_run() -> None:
    assert split_front_matter("---\na: 1\n-----\nb: 2\n---\n") == ("ok", "a: 1\n-----\nb: 2")


def test_lint_no_front_matter_is_a_finding() -> None:
    report = run(reg(), StubSource(files("meridian", ("a.md", "# Title\n\nprose\n"))))
    assert codes(report) == ["no-front-matter"]
    assert report.findings[0].severity == "error"
    assert report.findings[0].origin == "meridian/docs/decisions/a.md"
    assert report.findings[0].subject is None


def test_lint_unterminated_front_matter_is_a_finding() -> None:
    text = "---\nid: DEC-0001\ntitle: x\n"
    report = run(reg(), StubSource(files("meridian", ("a.md", text))))
    assert codes(report) == ["unterminated-front-matter"]


def test_lint_crlf_record_is_clean() -> None:
    text = doc("DEC-0001").replace("\n", "\r\n")
    assert run(reg(), StubSource(files("meridian", ("a.md", text)))).findings == ()


def test_lint_record_that_is_only_front_matter_is_clean() -> None:
    text = doc("DEC-0001", body="").removesuffix("\n")
    assert text.endswith("---")
    assert run(reg(), StubSource(files("meridian", ("a.md", text)))).findings == ()


def test_lint_empty_front_matter_reports_missing_fields_not_a_crash() -> None:
    report = run(reg(), StubSource(files("meridian", ("a.md", "---\n---\n"))))
    assert set(codes(report)) == {"missing-field"}


def test_lint_invalid_yaml_is_a_finding() -> None:
    text = "---\nid: [unclosed\n---\n"
    report = run(reg(), StubSource(files("meridian", ("a.md", text))))
    assert codes(report) == ["invalid-yaml"]


def test_lint_repeated_top_level_key_is_a_duplicate_field_error() -> None:
    """Last-wins would silently turn `cites: [..]` into `cites: []`: no finding, exit 0."""
    text = doc("DEC-0001", extra="cites: []\ncites: []\n")
    report = run(reg(), StubSource(files("meridian", ("a.md", text))))
    assert codes(report) == ["duplicate-field"]
    (f,) = report.findings
    assert f.severity == "error"
    assert "cites" in f.message and "meridian/docs/decisions/a.md" in f.message


@pytest.mark.parametrize("key", ["id", "title", "status", "date", "deciders", "domain", "novel"])
def test_lint_any_repeated_key_is_rejected_not_just_the_ones_we_care_about(key: str) -> None:
    text = doc("DEC-0001", extra=f"{key}: x\n{key}: y\n")
    report = run(reg(), StubSource(files("meridian", ("a.md", text))))
    assert codes(report) == ["duplicate-field"]
    assert repr(key) in report.findings[0].message


def test_lint_a_repeated_key_in_a_nested_mapping_is_rejected() -> None:
    text = doc("DEC-0001", extra="cites:\n  - id: DEC-0002\n    id: DEC-0003\n")
    report = run(reg(), StubSource(files("meridian", ("a.md", text))))
    assert codes(report) == ["duplicate-field"]


def test_lint_the_duplicate_that_hides_a_stale_citation_is_now_loud() -> None:
    """The reviewer's K1: a second `cites` deleted the stale-citation finding."""
    hidden = doc("DEC-0004", extra="cites:\n  - id: DEC-0002\ncites: []\n")
    report = run(reg(), StubSource(files("meridian", *SUPERSEDED_PAIR, ("d.md", hidden))))
    assert "duplicate-field" in codes(report)


def test_lint_a_record_with_unique_keys_is_not_flagged() -> None:
    assert run(reg(), StubSource(files("meridian", ("a.md", doc())))).findings == ()


def test_lint_front_matter_that_is_not_a_mapping_is_a_finding() -> None:
    text = "---\n- a\n- b\n---\n"
    report = run(reg(), StubSource(files("meridian", ("a.md", text))))
    assert codes(report) == ["front-matter-not-mapping"]


def test_lint_unsafe_yaml_tags_are_refused_not_executed() -> None:
    text = "---\nid: !!python/object/apply:os.getcwd []\n---\n"
    report = run(reg(), StubSource(files("meridian", ("a.md", text))))
    assert codes(report) == ["invalid-yaml"]


def test_lint_one_bad_file_does_not_hide_the_others() -> None:
    stub = StubSource(files("meridian", ("a.md", "prose"), ("b.md", doc("DEC-0002"))))
    report = run(reg(), stub)
    assert codes(report) == ["no-front-matter"]
    assert dict(report.counts) == {"meridian": 2}


# --- unloaded-source post-filter -----------------------------------------------------

CITERS = tuple(
    (f"c{i}.md", doc(f"DEC-000{i}", extra="supersedes: [portolan:0001]\n")) for i in range(1, 4)
)


def two_sources(known_empty: tuple[str, ...] = ()) -> Registry:
    return reg(src(), src("portolan", pattern=r"\d{4}"), known_empty=known_empty)


def portolan_floor(last: int | None) -> dict[str, int]:
    return {} if last is None else {"portolan": last}


def test_shrunk_source_with_no_records_reports_one_cause_not_one_plus_n() -> None:
    report = run(two_sources(), StubSource(files("meridian", *CITERS)), portolan_floor(2))
    assert codes(report) == ["source-shrunk"]


def test_unloaded_source_is_kept_for_a_known_empty_source_with_no_floor() -> None:
    report = run(
        two_sources(("portolan",)), StubSource(files("meridian", *CITERS)), portolan_floor(None)
    )
    assert codes(report) == ["unloaded-source"] * 3


def test_unloaded_source_is_kept_for_a_known_empty_source_with_a_zero_floor() -> None:
    report = run(
        two_sources(("portolan",)), StubSource(files("meridian", *CITERS)), portolan_floor(0)
    )
    assert codes(report) == ["unloaded-source"] * 3


def test_empty_source_with_no_floor_reports_one_cause_not_one_plus_n() -> None:
    report = run(two_sources(), StubSource(files("meridian", *CITERS)), portolan_floor(None))
    assert codes(report) == ["empty-source"]
    assert report.findings[0].severity == "review"
    assert report.findings[0].source == "portolan"


def test_empty_source_is_silent_when_listed_in_known_empty() -> None:
    stub = StubSource(files("meridian", ("a.md", doc())))
    registry = two_sources(("portolan",))
    assert codes(run(registry, stub)) == []


def test_empty_source_is_not_reported_on_top_of_source_shrunk() -> None:
    report = run(two_sources(), StubSource(files("meridian", ("a.md", doc()))), portolan_floor(2))
    assert codes(report) == ["source-shrunk"]


def test_a_source_with_records_is_not_empty() -> None:
    stub = StubSource(
        {**files("meridian", ("a.md", doc())), **files("portolan", ("p.md", doc("0001")))}
    )
    assert codes(run(two_sources(), stub)) == []


def test_dangling_reference_into_a_partially_shrunk_source_is_kept() -> None:
    stub = StubSource(
        {
            **files("meridian", ("a.md", doc("DEC-0001", extra="supersedes: [portolan:0009]\n"))),
            **files("portolan", ("p.md", doc("0001"))),
        }
    )
    report = run(two_sources(), stub, portolan_floor(3))
    assert sorted(codes(report)) == [
        "dangling-reference",
        "source-shrunk",
    ]


def test_suppression_is_per_source() -> None:
    other = (
        "d.md",
        doc("DEC-0009", extra="supersedes: [sextant:0001]\n"),
    )
    registry = reg(
        src(),
        src("portolan", pattern=r"\d{4}"),
        src("sextant", pattern=r"\d{4}"),
        known_empty=("sextant",),
    )
    report = run(registry, StubSource(files("meridian", *CITERS, other)), {"portolan": 2})
    assert sorted(codes(report)) == ["source-shrunk", "unloaded-source"]
    unloaded = next(f for f in report.findings if f.code == "unloaded-source")
    assert "sextant" in unloaded.message


def test_post_filter_reads_the_structured_source_never_the_message(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def reworded(corpus: object, registered: object) -> list[Finding]:
        return [
            Finding("unloaded-source", "review", None, "wording changed", "o", source="portolan"),
            Finding("unloaded-source", "review", None, "mentions portolan", "o", source="sextant"),
        ]

    monkeypatch.setattr(decision_lint, "resolve_references", reworded)
    report = run(two_sources(("meridian",)), StubSource(), portolan_floor(2))
    assert [(f.code, f.source) for f in report.findings] == [
        ("source-shrunk", "portolan"),
        ("unloaded-source", "sextant"),
    ]


def test_shrunk_source_still_reports_unknown_source() -> None:
    cite = ("e.md", doc("DEC-0005", extra="supersedes: [nowhere:1]\n"))
    report = run(two_sources(), StubSource(files("meridian", *CITERS, cite)), portolan_floor(2))
    assert sorted(codes(report)) == ["source-shrunk", "unknown-source"]


# --- determinism -----------------------------------------------------------------------


def test_duplicate_ids_keep_the_copy_that_sorts_first_whatever_the_port_yields() -> None:
    docs = [(f"z{i}.md", doc("DEC-0001", title=f"copy {i}")) for i in range(8)]
    outputs = set()
    for seed in range(30):
        shuffled = docs[:]
        random.Random(seed).shuffle(shuffled)
        report = run(reg(), StubSource(files("meridian", *shuffled)))
        outputs.add(tuple((f.origin, f.message) for f in report.findings))
    assert len(outputs) == 1
    (only,) = outputs
    assert len(only) == 7
    assert "z0.md" in only[0][1]  # the first copy, by origin, is the one kept


def _expected_order(findings: tuple[Finding, ...]) -> list[Finding]:
    rank = {"error": 0, "review": 1}
    return sorted(
        findings,
        key=lambda f: (
            rank[f.severity],
            f.code,
            "" if f.subject is None else str(f.subject),
        ),
    )


def _mixed_scenario(seed: int) -> StubSource:
    # Files are named in the reverse of their ids, so input order and subject order disagree.
    # Each record has a broken `deciders`, giving an error with a subject at the record stage.
    count = 24
    broken = [
        (
            f"f{count - i:02d}.md",
            doc(f"DEC-{i:04d}").replace("deciders: [human:yining]", "deciders: [robot:x]"),
        )
        for i in range(1, count + 1)
    ]
    duplicate = ("g00.md", doc("DEC-0100"))
    duplicate2 = ("g01.md", doc("DEC-0100"))
    stale = [
        ("h1.md", doc("DEC-0200", status="superseded", extra="superseded_by: [DEC-0201]\n")),
        ("h2.md", doc("DEC-0201", extra="supersedes: [DEC-0200]\n")),
        ("h3.md", doc("DEC-0202", extra="cites:\n  - id: DEC-0200\n")),
    ]
    unknown = ("h4.md", doc("DEC-0203", extra="supersedes: [nope:1]\n"))
    entries = [*broken, duplicate, duplicate2, *stale, unknown]
    random.Random(seed).shuffle(entries)
    return StubSource(files("meridian", *entries), siblings=["zeta", "alpha"])


@pytest.mark.parametrize("seed", range(5))
def test_findings_are_ordered_by_severity_then_code_then_subject(seed: int) -> None:
    report = run(reg(), _mixed_scenario(seed), {"meridian": 999})
    assert list(report.findings) == _expected_order(report.findings)
    present = {(f.severity, f.code) for f in report.findings}
    # the scenario must exercise the ordering rules, or the assertion above is vacuous
    assert {
        ("error", "unknown-decider-kind"),
        ("error", "duplicate-id"),
        ("error", "unknown-source"),
        ("error", "source-shrunk"),
        ("error", "unregistered-source"),
        ("review", "stale-citation"),
    } <= present


def test_output_is_identical_whatever_order_the_port_yields() -> None:
    outputs = {
        tuple(run(reg(), _mixed_scenario(seed), {"meridian": 999}).findings) for seed in range(10)
    }
    assert len(outputs) == 1


def test_error_findings_precede_review_findings_even_when_the_review_code_sorts_first() -> None:
    report = run(reg(), _mixed_scenario(0), {"meridian": 999})
    severities = [f.severity for f in report.findings]
    assert severities == sorted(severities, key=lambda s: s != "error")
    assert codes(report).index("stale-citation") > codes(report).index("unknown-source")


def test_findings_with_no_subject_sort_before_those_with_one() -> None:
    stub = StubSource(
        files("meridian", ("a.md", "---\nid: DEC-0001\n---\n"), ("z.md", "---\ntitle: x\n---\n"))
    )
    report = run(reg(), stub)
    assert set(codes(report)) == {"missing-field"}
    subjects = [f.subject for f in report.findings]
    none_count = subjects.count(None)
    assert 0 < none_count < len(subjects)
    assert subjects[:none_count] == [None] * none_count  # though a.md sorts before z.md


def test_none_subject_key_does_not_depend_on_how_source_names_are_cased() -> None:
    # str(None) == "None" would sort before "meridian:..." by luck but after "Alpha:...".
    registry = reg(src("Alpha"), src("meridian"))
    stub = StubSource(
        {
            "Alpha": [("Alpha/docs/decisions/a.md", "---\nid: DEC-0001\n---\n")],
            "meridian": [("meridian/docs/decisions/z.md", "---\ntitle: x\n---\n")],
        }
    )
    subjects = [f.subject for f in run(registry, stub).findings if f.code == "missing-field"]
    none_count = subjects.count(None)
    assert 0 < none_count < len(subjects)
    assert subjects[:none_count] == [None] * none_count


# --- the application layer does not touch the filesystem --------------------------------


def test_decision_lint_imports_no_filesystem_module() -> None:
    tree = ast.parse(Path(decision_lint.__file__).read_text())
    imported: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            imported |= {alias.name.split(".")[0] for alias in node.names}
        elif isinstance(node, ast.ImportFrom) and node.module:
            imported.add(node.module.split(".")[0])
    assert not imported & {"os", "pathlib", "io", "glob", "shutil", "tempfile", "fnmatch"}
    calls = {n.func.id for n in ast.walk(tree) if isinstance(n, ast.Call) and hasattr(n.func, "id")}
    assert "open" not in calls


# --- front matter to partially-superseded-citation, end to end -----------------------


def test_dec_0003_partially_replacing_dec_0001_flows_from_front_matter_to_a_finding() -> None:
    stub = StubSource(
        files(
            "meridian",
            ("dec-1.md", doc("DEC-0001").replace("2026-11-06", "2026-11-01")),
            (
                "dec-3.md",
                doc(
                    "DEC-0003",
                    extra="supersedes:\n  - {id: DEC-0001, part: the projection ruling}\n",
                ),
            ),
            (
                "dec-2.md",
                doc("DEC-0002", extra="cites:\n  - id: DEC-0001\n").replace(
                    "2026-11-06", "2026-11-02"
                ),
            ),
        )
    )
    report = run(reg(), stub)
    [f] = report.findings
    assert (f.code, f.severity, f.subject) == (
        "partially-superseded-citation",
        "review",
        GlobalId("meridian", "DEC-0002"),
    )
    assert "meridian:DEC-0003 (the projection ruling)" in f.message


def test_acknowledging_the_partial_replacer_in_front_matter_clears_the_finding() -> None:
    stub = StubSource(
        files(
            "meridian",
            ("dec-1.md", doc("DEC-0001").replace("2026-11-06", "2026-11-01")),
            (
                "dec-3.md",
                doc(
                    "DEC-0003",
                    extra="supersedes:\n  - {id: DEC-0001, part: the projection ruling}\n",
                ),
            ),
            (
                "dec-2.md",
                doc(
                    "DEC-0002",
                    extra="cites:\n  - id: DEC-0001\n    reviewed_against: DEC-0003\n",
                ).replace("2026-11-06", "2026-11-02"),
            ),
        )
    )
    assert run(reg(), stub).findings == ()


# --- one bad record is one finding, not a dead run -----------------------------------------

UNCONSTRUCTIBLE = [
    "date: 2026-13-01",
    "date: 2026-02-30",
    "date: 0000-01-01",
    "date: 2026-01-01 25:00:00",
    "date: 2026-01-01T10:00:00+99:00",
    "x: !!int 0x",
    "x: !!bool maybe",
    # An explicit `!!timestamp` whose value the constructor's regex does not match leaves
    # `match` None and raises `AttributeError` off `match.groupdict()` (re-review 3, NEW-3).
    "date: !!timestamp nope",
    "date: !!timestamp ''",
    "date: !!timestamp 5",
    "date: !!timestamp 2026-01-01T10:00:00+999999999:00",
]


@pytest.mark.parametrize("line", UNCONSTRUCTIBLE)
def test_a_value_pyyaml_cannot_construct_is_one_finding_and_the_rest_is_still_checked(
    line: str,
) -> None:
    bad = f"---\nid: DEC-0001\ntitle: T\nstatus: accepted\n{line}\ndeciders: [human:y]\n---\n"
    broken_neighbour = ("c.md", "no front matter\n")
    stub = StubSource(files("meridian", ("a.md", bad), ("b.md", doc("DEC-0002")), broken_neighbour))
    report = run(reg(), stub)
    assert sorted(codes(report)) == ["invalid-yaml", "no-front-matter"]
    assert report.counts == {"meridian": 3}


def test_a_fault_in_a_check_is_a_bug_and_is_not_swallowed(monkeypatch: pytest.MonkeyPatch) -> None:
    def boom(corpus: object) -> list[Finding]:
        raise RuntimeError("injected")

    monkeypatch.setattr(decision_lint, "ALL_GRAPH_CHECKS", (boom,))
    with pytest.raises(RuntimeError, match="injected"):
        run(reg(), StubSource(files("meridian", ("a.md", doc()))))
