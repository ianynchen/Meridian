"""`meridian decisions ingest`: what stops a run, in which order, and what a run leaves.

The command is the composition root: lint, plan, embedder, store, runner. The ingestion
logic is tested in meridian-core and is not re-tested here. What is tested is the
contract callers branch on (0 clean, 1 findings, 2 could not run), that nothing reaches
the store before every reason to stop has been checked, and that `decisions-counts.json`
is written only after a fully clean ingest (§5) -- an embedding failure included (E5).

Store tests run against `MERIDIAN_TEST_DSN` in a scratch schema; the embedder is a fake.
"""

import json
from pathlib import Path
from typing import Protocol

import pytest

from meridian.adapters import cli
from meridian.adapters.cli import _decisions_ingest, build_parser, main
from meridian.adapters.integrations import embedding
from meridian.adapters.record_files import render_counts
from meridian.application.ingestion import decision_uuid

REGISTRY = """\
fleet_root: ..
sources:
  - {name: alpha, path: alpha/docs/decisions, id_pattern: 'DEC-\\d{4}'}
known_empty: []
"""
FULL_BODY = "## Scenario\nS\n\n## Outcome\nO\n\n## Reasoning\nR\n"
UNREACHABLE = "postgresql://localhost:1/none?connect_timeout=2"


class Embedder(Protocol):
    """The conftest's `FakeEmbedder`, as the tests use it."""

    calls: list[list[str]]
    fail: bool


def record(local: str, body: str = FULL_BODY, extra: str = "") -> str:
    return (
        f"---\nid: {local}\ntitle: T {local}\nstatus: accepted\ndate: 2026-01-01\n"
        f"deciders: [human:yining]\n{extra}---\n{body}"
    )


def write(root: Path, rel: str, text: str) -> None:
    path = root / rel
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")


@pytest.fixture
def fleet(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """tmp/fleet/{alpha,meridian} with two mappable records in alpha; no DSN in the env."""
    monkeypatch.delenv("MERIDIAN_DSN", raising=False)
    root = tmp_path / "fleet"
    (root / "meridian").mkdir(parents=True)
    registry_path(root).write_text(REGISTRY, encoding="utf-8")
    write(root, "alpha/docs/decisions/DEC-0001.md", record("DEC-0001"))
    write(root, "alpha/docs/decisions/DEC-0002.md", record("DEC-0002"))
    return root


def registry_path(fleet: Path) -> Path:
    return fleet / "meridian" / "decisions-registry.yaml"


def counts_path(fleet: Path) -> Path:
    return fleet / "meridian" / "decisions-counts.json"


def run(fleet: Path, *flags: str) -> int:
    return main(["decisions", "ingest", "--registry", str(registry_path(fleet)), *flags])


def run_against(fleet: Path, dsn: str, schema: str, embedder: Embedder, *flags: str) -> int:
    """The private entry point, so a test chooses the schema and the embedder."""
    args = build_parser().parse_args(
        ["decisions", "ingest", "--registry", str(registry_path(fleet)), "--dsn", dsn, *flags]
    )
    return _decisions_ingest(args, schema_name=schema, embedder=embedder)  # type: ignore[arg-type]


def refuse_store(monkeypatch: pytest.MonkeyPatch) -> None:
    """Make any attempt to open the store fail the test."""

    def opened(*args: object, **kwargs: object) -> None:
        raise AssertionError("the store must not be opened")

    monkeypatch.setattr(cli, "open_store", opened)


# ---------------------------------------------------------------- without a store


def test_dry_run_prints_the_plan_and_needs_no_dsn(
    fleet: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """The first run over the real corpus is a dry run the operator reviews (§6): it must
    work on a machine with no store and no embeddings extra."""
    refuse_store(monkeypatch)
    assert run(fleet, "--dry-run") == 0
    out = capsys.readouterr().out
    assert (
        f"alpha:DEC-0001  {decision_uuid('alpha:DEC-0001')}  -  "
        "domain=architecture (defaulted)  fields=scenario, outcome, reasoning"
    ) in out
    assert "recorded 0, linked 0, embedded 0" in out
    assert not counts_path(fleet).exists()


def test_dry_run_reports_gaps_and_exits_one(
    fleet: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """A missing required section is a finding, never a guess (§3)."""
    refuse_store(monkeypatch)
    write(fleet, "alpha/docs/decisions/DEC-0002.md", record("DEC-0002", "## Scenario\nS\n"))
    assert run(fleet, "--dry-run") == 1
    out = capsys.readouterr().out
    assert "mapping-gap" in out
    assert "'outcome'" in out and "'reasoning'" in out


def test_lint_finding_refuses_ingest(
    fleet: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """A corpus the lint rejects is never written; its findings print as the lint's do."""
    refuse_store(monkeypatch)
    write(fleet, "alpha/docs/decisions/DEC-0003.md", "no front matter\n")
    assert run(fleet, "--dsn", UNREACHABLE) == 1
    assert "error no-front-matter" in capsys.readouterr().out


def test_blocked_plan_on_a_real_run_never_opens_the_store(
    fleet: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    refuse_store(monkeypatch)
    write(fleet, "alpha/docs/decisions/DEC-0002.md", record("DEC-0002", "## Scenario\nS\n"))
    assert run(fleet, "--dsn", UNREACHABLE) == 1
    assert "mapping-gap" in capsys.readouterr().out


def test_no_dsn_is_exit_two(fleet: Path, capsys: pytest.CaptureFixture[str]) -> None:
    assert run(fleet) == 2
    assert "no DSN: pass --dsn or set MERIDIAN_DSN" in capsys.readouterr().err


def test_missing_extra_is_exit_two_before_the_store(
    fleet: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """Review Focus 2: without the `embeddings` extra a real run stops with the install
    command, before any store call -- not with a connection error to an unrelated DSN."""
    monkeypatch.setattr(embedding, "find_spec", lambda name: None)
    assert run(fleet, "--dsn", "postgresql://localhost:1/none") == 2
    err = capsys.readouterr().err
    assert "uv sync --all-packages --extra embeddings" in err
    assert "connect" not in err.lower()


def test_unreachable_store_is_exit_two(
    fleet: Path, embedder: Embedder, capsys: pytest.CaptureFixture[str]
) -> None:
    """A store that cannot be reached is could-not-run, not findings and not a traceback."""
    assert run_against(fleet, UNREACHABLE, "binnacle", embedder) == 2
    err = capsys.readouterr().err
    assert err.startswith("meridian: ")
    assert "cannot use the store (OperationalError)" in err
    assert not counts_path(fleet).exists()


def test_malformed_dsn_is_exit_two(
    fleet: Path, embedder: Embedder, capsys: pytest.CaptureFixture[str]
) -> None:
    """A DSN psycopg cannot parse is could-not-run like an unreachable one, not a traceback."""
    assert run_against(fleet, "localhost/meridian", "binnacle", embedder) == 2
    err = capsys.readouterr().err
    assert err.startswith("meridian: ")
    assert "cannot use the store (ProgrammingError)" in err
    assert not counts_path(fleet).exists()


def test_record_outside_the_fleet_root_is_exit_two(
    fleet: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """A source repository that is a symlink to a directory outside the fleet root lints
    clean, but its files cannot be hashed from inside the root: could-not-run, not a
    traceback (the hash must cover the file the fleet actually holds)."""
    refuse_store(monkeypatch)
    outside = tmp_path / "elsewhere" / "alpha"
    outside.parent.mkdir()
    (fleet / "alpha").rename(outside)
    (fleet / "alpha").symlink_to(outside, target_is_directory=True)
    assert run(fleet, "--dry-run") == 2
    err = capsys.readouterr().err
    assert err.startswith("meridian: ")
    assert "alpha/docs/decisions/DEC-0001.md" in err
    assert "Traceback" not in err


def test_json_dry_run_has_the_fixed_keys(fleet: Path, capsys: pytest.CaptureFixture[str]) -> None:
    write(
        fleet,
        "alpha/docs/decisions/DEC-0002.md",
        record("DEC-0002", extra="supersedes: [DEC-0001]\n"),
    )
    write(
        fleet,
        "alpha/docs/decisions/DEC-0001.md",
        record("DEC-0001", FULL_BODY + "\n## Consequences\nC\n").replace(
            "status: accepted", "status: superseded\nsuperseded_by: [DEC-0002]"
        ),
    )
    assert run(fleet, "--dry-run", "--json") == 0
    report = json.loads(capsys.readouterr().out)
    assert list(report) == [
        "mode",
        "records",
        "links",
        "recorded",
        "linked",
        "moved",
        "embedded",
        "backlog_empty",
        "findings",
        "clean",
    ]
    assert report["mode"] == "dry-run"
    assert report["embedded"] is None and report["backlog_empty"] is None
    assert report["clean"] is True and report["findings"] == []
    first = report["records"][0]
    assert first == {
        "global_id": "alpha:DEC-0001",
        "decision_id": str(decision_uuid("alpha:DEC-0001")),
        "state": None,
        "source": "alpha",
        "domain": "architecture",
        "domain_defaulted": True,
        "path": "docs/decisions/DEC-0001.md",
        "file_sha256": first["file_sha256"],
        "fields": ["scenario", "outcome", "reasoning", "consequences"],
    }
    assert report["links"] == [
        {"kind": "SUPERSEDES", "new": "alpha:DEC-0002", "old": "alpha:DEC-0001", "part": None}
    ]


# ---------------------------------------------------------------- with a store


def test_ingest_writes_and_updates_counts(
    fleet: Path,
    test_dsn: str,
    scratch_schema: str,
    embedder: Embedder,
    capsys: pytest.CaptureFixture[str],
) -> None:
    assert run_against(fleet, test_dsn, scratch_schema, embedder) == 0
    out = capsys.readouterr().out
    assert "alpha:DEC-0001" in out and "  new  " in out
    assert "recorded 2, linked 0, embedded 2, backlog 0" in out
    assert counts_path(fleet).read_text(encoding="utf-8") == render_counts({"alpha": 2})


def test_json_of_a_real_run(
    fleet: Path,
    test_dsn: str,
    scratch_schema: str,
    embedder: Embedder,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """Callers branch on the JSON report: after a real run its run fields are filled in."""
    write(
        fleet,
        "alpha/docs/decisions/DEC-0002.md",
        record("DEC-0002", extra="supersedes:\n  - {id: DEC-0001, part: rule 2}\n"),
    )
    assert run_against(fleet, test_dsn, scratch_schema, embedder, "--json") == 0
    report = json.loads(capsys.readouterr().out)
    assert report["mode"] == "ingest"
    assert [r["state"] for r in report["records"]] == ["new", "new"]
    assert report["recorded"] == ["alpha:DEC-0001", "alpha:DEC-0002"]
    assert report["linked"] == [
        {
            "kind": "PARTIALLY_SUPERSEDES",
            "new": "alpha:DEC-0002",
            "old": "alpha:DEC-0001",
            "part": "rule 2",
        }
    ]
    assert report["embedded"] == 2
    assert report["backlog_empty"] is True
    assert report["clean"] is True


def test_rerun_is_clean(
    fleet: Path,
    test_dsn: str,
    scratch_schema: str,
    embedder: Embedder,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """Re-running over an unchanged corpus writes nothing and is still clean."""
    assert run_against(fleet, test_dsn, scratch_schema, embedder) == 0
    capsys.readouterr()
    assert run_against(fleet, test_dsn, scratch_schema, embedder) == 0
    out = capsys.readouterr().out
    assert "  unchanged  " in out
    assert "recorded 0, linked 0, embedded 0, backlog 0" in out


def test_drift_exits_one_and_keeps_counts_file(
    fleet: Path,
    test_dsn: str,
    scratch_schema: str,
    embedder: Embedder,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """An edited record is reported, never rewritten, and the floor is not moved."""
    assert run_against(fleet, test_dsn, scratch_schema, embedder) == 0
    before = counts_path(fleet).read_text(encoding="utf-8")
    write(fleet, "alpha/docs/decisions/DEC-0003.md", record("DEC-0003"))
    with (fleet / "alpha/docs/decisions/DEC-0001.md").open("a", encoding="utf-8") as file:
        file.write("edited\n")
    capsys.readouterr()
    assert run_against(fleet, test_dsn, scratch_schema, embedder) == 1
    assert "file-drift" in capsys.readouterr().out
    assert counts_path(fleet).read_text(encoding="utf-8") == before


def test_embedding_failure_exits_one_and_keeps_counts_file(
    fleet: Path,
    test_dsn: str,
    scratch_schema: str,
    embedder: Embedder,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """Review Focus 1: the embedder fails after the records are written. The run is a
    finding (exit 1), the counts file is not touched, and the next run embeds the rest."""
    floor = render_counts({"alpha": 1})
    counts_path(fleet).write_text(floor, encoding="utf-8")
    embedder.fail = True
    assert run_against(fleet, test_dsn, scratch_schema, embedder) == 1
    assert "embedding-failed" in capsys.readouterr().out
    assert counts_path(fleet).read_text(encoding="utf-8") == floor

    embedder.fail = False
    assert run_against(fleet, test_dsn, scratch_schema, embedder) == 0
    assert "recorded 0, linked 0, embedded 2, backlog 0" in capsys.readouterr().out
    assert counts_path(fleet).read_text(encoding="utf-8") == render_counts({"alpha": 2})
