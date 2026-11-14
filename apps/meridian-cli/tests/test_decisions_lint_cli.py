"""`meridian decisions lint`: the exit-code matrix, the two output shapes, and the
count-update guard.

Exit codes are the contract callers branch on: 0 no findings; 1 any finding, error or
review alike; 2 usage error or an unusable registry. Fixtures are real directories
because the command is an adapter over the filesystem; the lint logic itself is tested
in meridian-core and is not re-tested here.
"""

import json
from collections.abc import Callable
from pathlib import Path

import pytest

from meridian.adapters.cli import main

REGISTRY = """\
fleet_root: ..
sources:
  - {name: alpha, path: alpha/docs/decisions, id_pattern: 'DEC-\\d{4}'}
  - {name: beta, path: beta/docs/decisions, id_pattern: 'DEC-\\d{4}'}
known_empty: []
"""


def record(local: str, status: str = "accepted", extra: str = "") -> str:
    # A citing record predates the replacements it must acknowledge (acknowledgement
    # follows the record's date), so records that cite are dated earlier.
    when = "2025-06-01" if "cites:" in extra else "2026-01-01"
    return (
        f"---\nid: {local}\ntitle: T {local}\nstatus: {status}\ndate: {when}\n"
        f"deciders: [human:yining]\n{extra}---\nbody\n"
    )


def write(root: Path, rel: str, text: str) -> None:
    path = root / rel
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")


@pytest.fixture
def fleet(tmp_path: Path) -> Path:
    """tmp/fleet/{alpha,beta,meridian}; the registry sits in meridian/ with fleet_root '..'."""
    root = tmp_path / "fleet"
    (root / "meridian").mkdir(parents=True)
    (root / "meridian" / "decisions-registry.yaml").write_text(REGISTRY, encoding="utf-8")
    return root


def registry_path(fleet: Path) -> Path:
    return fleet / "meridian" / "decisions-registry.yaml"


def counts_path(fleet: Path) -> Path:
    return fleet / "meridian" / "decisions-counts.json"


def run(fleet: Path, *flags: str) -> int:
    return main(["decisions", "lint", "--registry", str(registry_path(fleet)), *flags])


def clean_corpus(fleet: Path) -> None:
    write(fleet, "alpha/docs/decisions/DEC-0001.md", record("DEC-0001"))
    write(fleet, "alpha/docs/decisions/DEC-0002.md", record("DEC-0002"))
    write(fleet, "beta/docs/decisions/DEC-0001.md", record("DEC-0001"))


def review_only_corpus(fleet: Path) -> None:
    """DEC-0002 accepts a citation of DEC-0001, which DEC-0003 has since superseded."""
    write(
        fleet,
        "alpha/docs/decisions/DEC-0001.md",
        record("DEC-0001", "superseded", "superseded_by: [DEC-0003]\n"),
    )
    write(
        fleet,
        "alpha/docs/decisions/DEC-0002.md",
        record("DEC-0002", extra="cites:\n  - {id: DEC-0001}\n"),
    )
    write(
        fleet,
        "alpha/docs/decisions/DEC-0003.md",
        record("DEC-0003", extra="supersedes: [DEC-0001]\n"),
    )
    write(fleet, "beta/docs/decisions/DEC-0001.md", record("DEC-0001"))  # beta is not empty


def mixed_corpus(fleet: Path) -> None:
    """Review plus errors of two codes in two sources, so ordering is not luck."""
    review_only_corpus(fleet)
    write(fleet, "beta/docs/decisions/DEC-0001.md", "no front matter here\n")
    write(fleet, "alpha/docs/decisions/DEC-0009.md", "---\nunterminated\n")


# ---------------------------------------------------------------- exit codes


def test_clean_corpus_exits_0_and_says_so(fleet: Path, capsys: pytest.CaptureFixture[str]) -> None:
    clean_corpus(fleet)
    assert run(fleet) == 0
    captured = capsys.readouterr()
    assert captured.out == "no findings\n"
    assert captured.err == ""


def test_review_only_findings_exit_1(fleet: Path, capsys: pytest.CaptureFixture[str]) -> None:
    review_only_corpus(fleet)
    assert run(fleet, "--json") == 1
    findings = json.loads(capsys.readouterr().out)
    assert [(f["severity"], f["code"]) for f in findings] == [("review", "stale-citation")]


def test_error_findings_exit_1(fleet: Path, capsys: pytest.CaptureFixture[str]) -> None:
    clean_corpus(fleet)
    write(fleet, "alpha/docs/decisions/DEC-0003.md", "no front matter\n")
    assert run(fleet, "--json") == 1
    findings = json.loads(capsys.readouterr().out)
    assert [(f["severity"], f["code"]) for f in findings] == [("error", "no-front-matter")]


def test_missing_registry_file_exits_2(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    assert main(["decisions", "lint", "--registry", str(tmp_path / "nope.yaml")]) == 2
    captured = capsys.readouterr()
    assert captured.out == ""
    assert "nope.yaml" in captured.err


def test_unreadable_registry_path_exits_2(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """A directory where a file belongs raises OSError, not FileNotFoundError."""
    assert main(["decisions", "lint", "--registry", str(tmp_path)]) == 2
    assert capsys.readouterr().out == ""


def test_unparseable_registry_exits_2(fleet: Path, capsys: pytest.CaptureFixture[str]) -> None:
    registry_path(fleet).write_text("sources: [unclosed\n", encoding="utf-8")
    assert run(fleet) == 2
    assert "invalid-registry" in capsys.readouterr().err


def test_invalid_registry_content_exits_2_even_when_other_sources_are_fine(
    fleet: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    clean_corpus(fleet)
    registry_path(fleet).write_text(
        REGISTRY + "  - {name: gamma, path: ../escape, id_pattern: 'x'}\n", encoding="utf-8"
    )
    assert run(fleet) == 2
    assert "invalid-registry" in capsys.readouterr().err


def test_nonexistent_fleet_root_is_a_finding_and_exit_2_not_an_exception(
    fleet: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    registry_path(fleet).write_text(
        REGISTRY.replace("fleet_root: ..", "fleet_root: ../does-not-exist"), encoding="utf-8"
    )
    assert run(fleet, "--json") == 2
    findings = json.loads(capsys.readouterr().out)
    assert [(f["code"], f["severity"]) for f in findings] == [("invalid-registry", "error")]


def test_default_registry_is_decisions_registry_yaml_in_the_working_directory(
    fleet: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    clean_corpus(fleet)
    monkeypatch.chdir(fleet / "meridian")
    assert main(["decisions", "lint"]) == 0
    assert capsys.readouterr().out == "no findings\n"


@pytest.mark.parametrize(
    "argv",
    [
        ["decisions"],
        ["decisions", "lint", "--bogus"],
        ["decisions", "lint", "--registry"],
        ["lint"],  # the scaffold placeholder is gone, not left beside the real command
    ],
)
def test_usage_errors_exit_2(argv: list[str]) -> None:
    with pytest.raises(SystemExit) as exit_info:
        main(argv)
    assert exit_info.value.code == 2


# ------------------------------------------------------------------- output


def test_json_carries_every_field_in_lint_report_order(
    fleet: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    mixed_corpus(fleet)
    assert run(fleet, "--json") == 1
    findings = json.loads(capsys.readouterr().out)
    # Exact order: errors before reviews, then code, then subject. Not re-sorted. Note the
    # two errors have no subject, so they tie on subject and `code` decides; a fixture change
    # that gives them subjects could let a wrong sort pass.
    assert [(f["severity"], f["code"], f["subject"]) for f in findings] == [
        ("error", "no-front-matter", None),
        ("error", "unterminated-front-matter", None),
        ("review", "stale-citation", "alpha:DEC-0002"),
    ]
    for f in findings:
        assert set(f) == {"code", "severity", "subject", "message", "origin", "source"}
    assert [f["origin"] for f in findings] == [
        "beta/docs/decisions/DEC-0001.md",
        "alpha/docs/decisions/DEC-0009.md",
        "alpha/docs/decisions/DEC-0002.md",
    ]


def test_json_source_is_the_findings_structured_source(
    fleet: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """`source-shrunk` is the finding that sets `source`; it must reach the output."""
    clean_corpus(fleet)
    counts_path(fleet).write_text('{"alpha": 5}\n', encoding="utf-8")
    assert run(fleet, "--json") == 1
    findings = json.loads(capsys.readouterr().out)
    assert [(f["code"], f["source"]) for f in findings] == [("source-shrunk", "alpha")]


def test_clean_json_is_an_empty_array(fleet: Path, capsys: pytest.CaptureFixture[str]) -> None:
    clean_corpus(fleet)
    assert run(fleet, "--json") == 0
    assert json.loads(capsys.readouterr().out) == []


def test_human_output_groups_by_source_one_line_per_finding(
    fleet: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    review_only_corpus(fleet)
    write(fleet, "beta/docs/decisions/DEC-0001.md", record("DEC-0001"))
    write(
        fleet,
        "beta/docs/decisions/DEC-0002.md",
        record("DEC-0002", "superseded", "superseded_by: [DEC-0001]\n"),
    )  # a supersession with no back-link: an error attributed to the beta record
    assert run(fleet) == 1
    lines = capsys.readouterr().out.splitlines()
    # Errors sort before reviews, so beta's group opens first; alpha's review follows.
    assert lines.index("beta") == 0
    alpha = lines.index("alpha")
    beta_block = lines[1:alpha]
    alpha_block = lines[alpha + 1 :]
    assert alpha_block == [
        (
            "  review stale-citation alpha:DEC-0002 — "
            "alpha:DEC-0002 cites alpha:DEC-0001, which is superseded by alpha:DEC-0003; "
            "review the citation and add it to reviewed_against"
        )
    ]
    assert len(beta_block) == 1
    assert beta_block[0].startswith("  error ")
    assert "beta:DEC-0002" in beta_block[0]


def test_human_findings_without_a_subject_show_their_origin(
    fleet: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    clean_corpus(fleet)
    write(fleet, "alpha/docs/decisions/DEC-0003.md", "no front matter\n")
    assert run(fleet) == 1
    out = capsys.readouterr().out
    assert (
        "  error no-front-matter alpha/docs/decisions/DEC-0003.md — "
        "file does not begin with a '---' front-matter block\n"
    ) in out


# ------------------------------------------------------------ --update-counts


def test_update_counts_after_a_clean_run_writes_the_counts_file_and_leaves_the_registry_alone(
    fleet: Path,
) -> None:
    clean_corpus(fleet)
    registry_path(fleet).write_text(
        "# why: a comment that must survive\n"
        + REGISTRY.replace("known_empty: []", "known_empty: [gamma]"),
        encoding="utf-8",
    )
    before = registry_path(fleet).read_bytes()
    assert run(fleet, "--update-counts") == 0
    assert registry_path(fleet).read_bytes() == before
    assert json.loads(counts_path(fleet).read_text(encoding="utf-8")) == {"alpha": 2, "beta": 1}
    # And the counts just written are a floor the same corpus still clears.
    assert run(fleet) == 0


def test_counts_file_is_found_beside_a_custom_registry(fleet: Path) -> None:
    clean_corpus(fleet)
    moved = fleet / "meridian" / "sub"
    moved.mkdir()
    custom = moved / "registry.yaml"
    custom.write_text(REGISTRY.replace("fleet_root: ..", "fleet_root: ../.."), encoding="utf-8")
    assert main(["decisions", "lint", "--registry", str(custom), "--update-counts"]) == 0
    assert json.loads((moved / "decisions-counts.json").read_text(encoding="utf-8")) == {
        "alpha": 2,
        "beta": 1,
    }


def test_missing_counts_file_is_a_first_run_and_passes(fleet: Path) -> None:
    clean_corpus(fleet)
    assert not counts_path(fleet).exists()
    assert run(fleet) == 0
    assert not counts_path(fleet).exists()  # a plain lint never writes


def test_a_source_with_no_entry_in_the_counts_file_has_no_floor(fleet: Path) -> None:
    clean_corpus(fleet)
    counts_path(fleet).write_text('{"alpha": 2}\n', encoding="utf-8")
    assert run(fleet) == 0


@pytest.mark.parametrize(
    "payload", ["{", "[1]", '{"alpha": "2"}', '{"alpha": -1}', '{"alpha": true}']
)
def test_unusable_counts_file_exits_2_not_1(
    fleet: Path, capsys: pytest.CaptureFixture[str], payload: str
) -> None:
    clean_corpus(fleet)
    counts_path(fleet).write_text(payload, encoding="utf-8")
    assert run(fleet, "--update-counts") == 2
    assert counts_path(fleet).read_text(encoding="utf-8") == payload
    assert "invalid-counts" in capsys.readouterr().err


def test_deeply_nested_counts_file_exits_2_not_a_traceback(fleet: Path) -> None:
    clean_corpus(fleet)
    counts_path(fleet).write_text("[" * 10000, encoding="utf-8")
    assert run(fleet) == 2


def test_non_utf8_counts_file_exits_2_with_invalid_counts(
    fleet: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    clean_corpus(fleet)
    counts_path(fleet).write_bytes(b"\xff\xfe")
    assert run(fleet, "--json") == 2
    assert [f["code"] for f in json.loads(capsys.readouterr().out)] == ["invalid-counts"]


def test_directory_in_place_of_the_counts_file_exits_2_with_invalid_counts(
    fleet: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    clean_corpus(fleet)
    counts_path(fleet).mkdir()
    assert run(fleet, "--json") == 2
    assert [f["code"] for f in json.loads(capsys.readouterr().out)] == ["invalid-counts"]


def test_counts_findings_are_grouped_not_unattributed(
    fleet: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    clean_corpus(fleet)
    counts_path(fleet).write_text("{", encoding="utf-8")
    run(fleet)
    assert "(unattributed)" not in capsys.readouterr().err


def test_update_counts_is_refused_when_there_are_error_findings(
    fleet: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    clean_corpus(fleet)
    write(fleet, "alpha/docs/decisions/DEC-0003.md", "no front matter\n")
    assert run(fleet, "--update-counts") == 1
    assert not counts_path(fleet).exists()
    assert "not updating counts" in capsys.readouterr().err


def test_update_counts_is_refused_when_there_are_only_review_findings(
    fleet: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    review_only_corpus(fleet)
    assert run(fleet, "--update-counts") == 1
    assert not counts_path(fleet).exists()
    assert "not updating counts" in capsys.readouterr().err


def test_update_counts_never_writes_over_a_registry_that_failed_to_load(
    fleet: Path,
) -> None:
    broken = REGISTRY + "  - {name: gamma, path: ../escape, id_pattern: 'x'}\n"
    registry_path(fleet).write_text(broken, encoding="utf-8")
    assert run(fleet, "--update-counts") == 2
    assert registry_path(fleet).read_text(encoding="utf-8") == broken


def test_update_counts_keeps_stdout_pure_json_when_combined_with_json(
    fleet: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    clean_corpus(fleet)
    assert run(fleet, "--json", "--update-counts") == 0
    assert json.loads(capsys.readouterr().out) == []
    assert json.loads(counts_path(fleet).read_text(encoding="utf-8")) == {"alpha": 2, "beta": 1}


def test_a_failed_counts_write_exits_2(fleet: Path, capsys: pytest.CaptureFixture[str]) -> None:
    clean_corpus(fleet)
    counts_path(fleet).write_text('{"alpha": 0, "beta": 0}\n', encoding="utf-8")
    counts_path(fleet).chmod(0o444)
    try:
        assert run(fleet, "--update-counts") == 2
    finally:
        counts_path(fleet).chmod(0o644)
    assert "could not write" in capsys.readouterr().err


# ------------------------------------------------------------- review fixes


@pytest.mark.parametrize("payload", [b"\xff\xfe", b"\x80abc"])
def test_non_utf8_registry_exits_2_not_a_traceback(
    fleet: Path, capsys: pytest.CaptureFixture[str], payload: bytes
) -> None:
    """An uncaught UnicodeDecodeError would exit 1, which means 'findings exist'."""
    registry_path(fleet).write_bytes(payload)
    assert run(fleet) == 2
    captured = capsys.readouterr()
    assert captured.out == ""
    assert "cannot read registry" in captured.err


@pytest.mark.parametrize("corpus", [clean_corpus, review_only_corpus, mixed_corpus])
def test_nothing_is_written_without_update_counts(
    fleet: Path, corpus: Callable[[Path], None]
) -> None:
    corpus(fleet)
    before = registry_path(fleet).read_bytes()
    run(fleet)
    run(fleet, "--json")
    assert registry_path(fleet).read_bytes() == before
    assert not counts_path(fleet).exists()


def test_human_output_keeps_report_order_within_one_source(
    fleet: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """Three findings in one source: an error, then two reviews in subject order."""
    review_only_corpus(fleet)
    write(
        fleet,
        "alpha/docs/decisions/DEC-0005.md",
        record("DEC-0005", extra="cites:\n  - {id: DEC-0001}\n"),
    )
    write(
        fleet,
        "alpha/docs/decisions/DEC-0004.md",
        record("DEC-0004", "superseded", "superseded_by: [DEC-0003]\n"),
    )
    assert run(fleet) == 1
    lines = capsys.readouterr().out.splitlines()
    assert lines[0] == "alpha"
    assert [line.split(" ")[3:5] for line in lines[1:]] == [
        ["asymmetric-supersession", "alpha:DEC-0003"],
        ["stale-citation", "alpha:DEC-0002"],
        ["stale-citation", "alpha:DEC-0005"],
    ]
    assert [line.split(" ")[2] for line in lines[1:]] == ["error", "review", "review"]


def test_human_output_groups_a_finding_by_its_structured_source(
    fleet: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """`source-shrunk` has no subject; only its `source` can put it under `alpha`."""
    clean_corpus(fleet)
    counts_path(fleet).write_text('{"alpha": 5}\n', encoding="utf-8")
    assert run(fleet) == 1
    lines = capsys.readouterr().out.splitlines()
    assert lines[0] == "alpha"
    assert len(lines) == 2
    assert lines[1].startswith("  error source-shrunk alpha/docs/decisions — ")


# ------------------------------------------------- could not run: exit 2, never 1


def test_unreadable_record_file_exits_2_not_1(
    fleet: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    clean_corpus(fleet)
    target = fleet / "alpha/docs/decisions/DEC-0001.md"
    target.chmod(0)
    try:
        assert run(fleet) == 2
    finally:
        target.chmod(0o644)
    assert "Traceback" not in capsys.readouterr().err


def test_unreadable_sibling_directory_exits_2_not_1(fleet: Path) -> None:
    clean_corpus(fleet)
    locked = fleet / "locked"
    locked.mkdir()
    locked.chmod(0)
    try:
        assert run(fleet) == 2
    finally:
        locked.chmod(0o755)


def test_deeply_nested_yaml_in_a_record_exits_2_not_1(fleet: Path) -> None:
    clean_corpus(fleet)
    nested = "---\nid: DEC-0009\nx: " + "[" * 10000 + "\n---\n"
    write(fleet, "alpha/docs/decisions/DEC-0009.md", nested)
    assert run(fleet) == 2


def test_fleet_root_whose_sibling_walk_fails_exits_2_not_1(fleet: Path) -> None:
    registry_path(fleet).write_text(
        REGISTRY.replace("fleet_root: ..", "fleet_root: /"), encoding="utf-8"
    )
    assert run(fleet) == 2


def test_a_record_with_a_repeated_key_is_findings_exit_1(fleet: Path) -> None:
    clean_corpus(fleet)
    write(
        fleet,
        "alpha/docs/decisions/DEC-0002.md",
        record("DEC-0002", extra="cites: []\ncites: []\n"),
    )
    assert run(fleet) == 1


def test_an_overlong_fleet_root_exits_2_through_the_resolve_wrap(
    fleet: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """ENAMETOOLONG is raised by resolving fleet_root itself, before any walk happens."""
    registry_path(fleet).write_text(
        REGISTRY.replace("fleet_root: ..", "fleet_root: " + "a" * 5000), encoding="utf-8"
    )
    assert run(fleet) == 2
    assert "cannot resolve fleet_root" in capsys.readouterr().err


def test_an_unreadable_source_directory_exits_2_not_empty_source(
    fleet: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    clean_corpus(fleet)
    locked = fleet / "alpha/docs/decisions"
    locked.chmod(0)
    try:
        assert run(fleet) == 2
    finally:
        locked.chmod(0o755)
    err = capsys.readouterr().err
    assert "alpha/docs/decisions" in err and "Permission" in err


def test_a_malformed_date_is_one_finding_exit_1_and_the_rest_is_checked(
    fleet: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    clean_corpus(fleet)
    write(
        fleet,
        "alpha/docs/decisions/DEC-0002.md",
        record("DEC-0002").replace("date: 2026-01-01", "date: 2026-13-01"),
    )
    write(fleet, "beta/docs/decisions/DEC-0001.md", "no front matter here\n")
    assert run(fleet, "--json") == 1
    found = json.loads(capsys.readouterr().out)
    assert sorted(f["code"] for f in found) == ["invalid-yaml", "no-front-matter"]


def test_a_bug_in_a_check_is_not_laundered_into_exit_2(
    fleet: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Exit 2 means could-not-run. An unexpected exception is a bug in this tool and must
    look like one; widening the CLI's except clause to Exception would hide it."""
    from meridian.application import decision_lint

    def boom(corpus: object) -> list[object]:
        raise RuntimeError("injected")

    clean_corpus(fleet)
    monkeypatch.setattr(decision_lint, "ALL_GRAPH_CHECKS", (boom,))
    with pytest.raises(RuntimeError, match="injected"):
        run(fleet)
