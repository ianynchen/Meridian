"""The filesystem adapter and the YAML registry loader, against real temp trees."""

import random
from pathlib import Path

import pytest

from meridian.adapters.record_files import (
    FilesystemRecordSource,
    load_counts,
    load_registry,
    render_counts,
    resolve_fleet_root,
)
from meridian.application.decision_lint import lint_corpus
from meridian.domain.registry import Registry, Source

REGISTRY_TEXT = """\
fleet_root: ..
sources:
  - name: meridian
    path: meridian/docs/decisions
    id_pattern: 'DEC-\\d{4}'
  - name: portolan
    path: portolan/docs/decisions
    id_pattern: '\\d{4}'
known_empty: [sextant, waypoint]
"""


def record(raw_id: str = "DEC-0001") -> str:
    return (
        f'---\nid: "{raw_id}"\ntitle: T\nstatus: accepted\ndate: 2026-11-06\n'
        "deciders: [human:yining]\n---\nBody.\n"
    )


def source(path: str = "meridian/docs/decisions", name: str = "meridian") -> Source:
    return Source(name, path, r"DEC-\d{4}")


# --- FilesystemRecordSource.discover -------------------------------------------------


def test_discover_reads_markdown_and_ignores_everything_else(tmp_path: Path) -> None:
    d = tmp_path / "meridian/docs/decisions"
    d.mkdir(parents=True)
    (d / "DEC-0001.md").write_text("one")
    (d / "notes.txt").write_text("not a record")
    (d / "config.yaml").write_text("a: 1")
    (d / "README").write_text("no extension")
    (d / "DEC-0002.md.bak").write_text("backup")
    found = list(FilesystemRecordSource(tmp_path).discover(source()))
    assert found == [("meridian/docs/decisions/DEC-0001.md", "one")]


def test_discover_ignores_a_directory_named_like_a_markdown_file(tmp_path: Path) -> None:
    d = tmp_path / "meridian/docs/decisions"
    (d / "archive.md").mkdir(parents=True)
    (d / "DEC-0001.md").write_text("one")
    assert [o for o, _ in FilesystemRecordSource(tmp_path).discover(source())] == [
        "meridian/docs/decisions/DEC-0001.md"
    ]


def test_discover_origin_is_relative_to_the_fleet_root_with_forward_slashes(
    tmp_path: Path,
) -> None:
    d = tmp_path / "meridian/docs/decisions/nested"
    d.mkdir(parents=True)
    (d / "DEC-0001.md").write_text("x")
    ((origin, _),) = FilesystemRecordSource(tmp_path).discover(source())
    assert origin == "meridian/docs/decisions/nested/DEC-0001.md"


def test_discover_missing_directory_yields_nothing(tmp_path: Path) -> None:
    assert list(FilesystemRecordSource(tmp_path).discover(source())) == []


def test_discover_does_not_leave_the_source_directory(tmp_path: Path) -> None:
    (tmp_path / "meridian/docs/decisions").mkdir(parents=True)
    (tmp_path / "meridian/docs/other.md").write_text("outside")
    (tmp_path / "other/docs/decisions").mkdir(parents=True)
    (tmp_path / "other/docs/decisions/x.md").write_text("elsewhere")
    assert list(FilesystemRecordSource(tmp_path).discover(source())) == []


def test_discover_decodes_utf8_and_strips_a_bom(tmp_path: Path) -> None:
    d = tmp_path / "meridian/docs/decisions"
    d.mkdir(parents=True)
    (d / "a.md").write_bytes(b"\xef\xbb\xbf---\ntitle: caf\xc3\xa9\n---\n")
    ((_, text),) = FilesystemRecordSource(tmp_path).discover(source())
    assert text == "---\ntitle: caf\u00e9\n---\n"


def test_discover_survives_undecodable_bytes(tmp_path: Path) -> None:
    d = tmp_path / "meridian/docs/decisions"
    d.mkdir(parents=True)
    (d / "a.md").write_bytes(b"---\nid: \xff\n---\n")
    assert len(list(FilesystemRecordSource(tmp_path).discover(source()))) == 1


def test_discover_yields_sorted_origins_whatever_order_the_filesystem_lists(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    d = tmp_path / "meridian/docs/decisions"
    d.mkdir(parents=True)
    names = [f"DEC-{i:04d}.md" for i in range(40)]
    scrambled = names[:]
    random.Random(7).shuffle(scrambled)
    for n in scrambled:
        (d / n).write_text(n)

    real_rglob = Path.rglob

    def reversed_rglob(self: Path, pattern: str):  # type: ignore[no-untyped-def]
        return iter(list(real_rglob(self, pattern))[::-1])

    def shuffled_rglob(self: Path, pattern: str):  # type: ignore[no-untyped-def]
        items = list(real_rglob(self, pattern))
        random.Random(11).shuffle(items)
        return iter(items)

    expected = [f"meridian/docs/decisions/{n}" for n in names]
    for patched in (reversed_rglob, shuffled_rglob):
        monkeypatch.setattr(Path, "rglob", patched)
        origins = [o for o, _ in FilesystemRecordSource(tmp_path).discover(source())]
        assert origins == expected


# --- FilesystemRecordSource.read_bytes -----------------------------------------------


def test_read_bytes_returns_disk_bytes(tmp_path: Path) -> None:
    # The ingestion hash covers the bytes on disk, so a BOM or CRLF edit is drift, while
    # `discover` (which decodes and normalises) must not be the hash input.
    d = tmp_path / "meridian/docs/decisions"
    d.mkdir(parents=True)
    raw = b"\xef\xbb\xbf---\r\nid: X\r\n---\r\n"
    (d / "DEC-0001.md").write_bytes(raw)
    reader = FilesystemRecordSource(tmp_path)
    [(origin, text)] = list(reader.discover(source()))
    assert reader.read_bytes(origin) == raw
    assert not text.startswith("\ufeff")


def test_read_bytes_refuses_origin_outside_fleet_root(tmp_path: Path) -> None:
    fleet = tmp_path / "fleet"
    fleet.mkdir()
    (tmp_path / "outside.md").write_bytes(b"secret")
    with pytest.raises(ValueError):
        FilesystemRecordSource(fleet).read_bytes("../outside.md")


def test_read_bytes_refuses_in_root_symlink_to_outside(tmp_path: Path) -> None:
    # The origin is inside the root by name, but its bytes live elsewhere: the hash would
    # cover a file the fleet does not hold.
    fleet = tmp_path / "fleet"
    (fleet / "alpha").mkdir(parents=True)
    (tmp_path / "outside.md").write_bytes(b"secret")
    (fleet / "alpha/DEC-0001.md").symlink_to(tmp_path / "outside.md")
    with pytest.raises(ValueError, match="outside the fleet root"):
        FilesystemRecordSource(fleet).read_bytes("alpha/DEC-0001.md")


# --- FilesystemRecordSource.siblings_with_decisions ----------------------------------


def test_siblings_finds_top_level_decisions_and_adr_only(tmp_path: Path) -> None:
    (tmp_path / "a/docs/decisions").mkdir(parents=True)
    (tmp_path / "b/docs/adr").mkdir(parents=True)
    (tmp_path / "c/docs").mkdir(parents=True)
    (tmp_path / "d/examples/x/docs/adr").mkdir(parents=True)
    (tmp_path / "e").write_text("a file, not a repo")
    (tmp_path / "f/docs").mkdir(parents=True)
    (tmp_path / "f/docs/decisions").write_text("a file, not a directory")
    found = list(FilesystemRecordSource(tmp_path).siblings_with_decisions())
    assert found == ["a", "b"]


def test_siblings_are_sorted_whatever_order_the_filesystem_lists(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    names = [f"repo{i:02d}" for i in range(30)]
    for n in names:
        (tmp_path / n / "docs/adr").mkdir(parents=True)
    real_iterdir = Path.iterdir

    def reversed_iterdir(self: Path):  # type: ignore[no-untyped-def]
        return iter(list(real_iterdir(self))[::-1])

    monkeypatch.setattr(Path, "iterdir", reversed_iterdir)
    assert list(FilesystemRecordSource(tmp_path).siblings_with_decisions()) == names


# --- load_registry / render_registry --------------------------------------------------


def test_load_registry_reads_every_field() -> None:
    registry, findings = load_registry(REGISTRY_TEXT)
    assert findings == []
    assert registry == Registry(
        "..",
        (
            Source("meridian", "meridian/docs/decisions", r"DEC-\d{4}"),
            Source("portolan", "portolan/docs/decisions", r"\d{4}"),
        ),
        ("sextant", "waypoint"),
    )


def test_load_registry_defaults() -> None:
    registry, findings = load_registry("sources: []\n")
    assert findings == []
    assert registry == Registry("..", (), ())


def test_load_registry_null_known_empty_is_empty() -> None:
    text = "sources:\n  - {name: a, path: a/d, id_pattern: '\\d'}\nknown_empty:\n"
    registry, findings = load_registry(text)
    assert findings == []
    assert registry.known_empty == ()


def test_load_registry_rejects_last_count_it_is_state_not_configuration() -> None:
    text = "sources:\n  - {name: a, path: a/d, id_pattern: '\\d', last_count: 3}\n"
    _, findings = load_registry(text)
    assert [f.code for f in findings] == ["invalid-registry"]
    assert "last_count" in findings[0].message


@pytest.mark.parametrize("key", ["known_empty", "fleet_root", "sources"])
def test_load_registry_rejects_a_repeated_key(key: str) -> None:
    text = f"sources: []\nknown_empty: []\nfleet_root: ..\n{key}: {'[]' if key != 'fleet_root' else '..'}\n"
    _, findings = load_registry(text)
    assert [f.code for f in findings] == ["invalid-registry"]


def test_load_registry_deeply_nested_yaml_is_a_finding_not_a_crash() -> None:
    _, findings = load_registry("sources: " + "[" * 10000)
    assert [f.code for f in findings] == ["invalid-registry"]


def test_load_registry_fleet_root_is_carried_as_written() -> None:
    registry, _ = load_registry("fleet_root: ../../fleet\nsources: []\n")
    assert registry.fleet_root == "../../fleet"


BAD_REGISTRIES = {
    "empty": "",
    "not-yaml": "sources: [unclosed",
    "not-a-mapping": "- a\n- b\n",
    "no-sources": "fleet_root: ..\n",
    "sources-not-list": "sources: nope\n",
    "unknown-top-key": "sources: []\nglob: '**/*.md'\n",
    "fleet-root-not-string": "fleet_root: 3\nsources: []\n",
    "empty-fleet-root": "fleet_root: ''\nsources: []\n",
    "known-empty-not-list": "sources: []\nknown_empty: sextant\n",
    "known-empty-entry-not-string": "sources: []\nknown_empty: [1]\n",
    "source-not-mapping": "sources: [a]\n",
    "source-missing-name": "sources:\n  - {path: a/d, id_pattern: '\\d'}\n",
    "source-missing-path": "sources:\n  - {name: a, id_pattern: '\\d'}\n",
    "source-missing-pattern": "sources:\n  - {name: a, path: a/d}\n",
    "source-unknown-key": "sources:\n  - {name: a, path: a/d, id_pattern: '\\d', glob: x}\n",
    "source-empty-name": "sources:\n  - {name: '', path: a/d, id_pattern: '\\d'}\n",
    "source-name-not-string": "sources:\n  - {name: 1, path: a/d, id_pattern: '\\d'}\n",
    "source-bad-regex": "sources:\n  - {name: a, path: a/d, id_pattern: '('}\n",
    "duplicate-name": (
        "sources:\n  - {name: a, path: a/d, id_pattern: '\\d'}\n"
        "  - {name: a, path: b/d, id_pattern: '\\d'}\n"
    ),
    "absolute-path": "sources:\n  - {name: a, path: /abs/d, id_pattern: '\\d'}\n",
    "escaping-path": "sources:\n  - {name: a, path: ../a/d, id_pattern: '\\d'}\n",
}


@pytest.mark.parametrize("name", sorted(BAD_REGISTRIES))
def test_load_registry_reports_bad_input_as_findings_not_exceptions(name: str) -> None:
    registry, findings = load_registry(BAD_REGISTRIES[name])
    assert findings, name
    assert {f.code for f in findings} == {"invalid-registry"}
    assert all(f.severity == "error" and f.subject is None for f in findings)
    assert isinstance(registry, Registry)


def test_load_registry_keeps_the_good_sources_beside_a_bad_one() -> None:
    text = (
        "sources:\n  - {name: a, path: a/d, id_pattern: '\\d'}\n"
        "  - {name: b, path: b/d, id_pattern: '('}\n"
        "  - {name: c, path: c/d, id_pattern: '\\d'}\n"
    )
    registry, findings = load_registry(text)
    assert [s.name for s in registry.sources] == ["a", "c"]
    assert len(findings) == 1


def test_load_registry_reports_a_duplicate_name_and_skips_the_duplicate() -> None:
    text = (
        "sources:\n  - {name: a, path: first/d, id_pattern: '\\d'}\n"
        "  - {name: a, path: second/d, id_pattern: '\\d'}\n"
    )
    registry, findings = load_registry(text)
    assert [f.code for f in findings] == ["invalid-registry"]
    assert [s.path for s in registry.sources] == ["first/d"]


def test_load_registry_reports_every_problem_not_just_the_first() -> None:
    text = "sources:\n  - {name: a, path: a/d}\n  - {name: b, path: b/d}\n"
    _, findings = load_registry(text)
    assert len(findings) == 2


def test_load_registry_unsafe_yaml_is_refused_by_the_loader_not_by_a_type_error() -> None:
    # Under an unsafe loader this builds a well-shaped source, so the only thing that can
    # produce a finding is the safe loader refusing the tag.
    text = (
        "sources:\n"
        "  - !!python/object/apply:builtins.dict\n"
        "    - {name: a, path: a/d, id_pattern: '\\d'}\n"
    )
    registry, findings = load_registry(text)
    assert [f.code for f in findings] == ["invalid-registry"]
    assert "not valid YAML" in findings[0].message
    assert registry.sources == ()


def test_render_counts_then_load_round_trips() -> None:
    counts = {"meridian": 9, "portolan": 6, "tradewind": 3, "binnacle": 2}
    again, findings = load_counts(render_counts(counts))
    assert findings == []
    assert again == counts


def test_render_counts_is_stable_sorted_and_newline_terminated() -> None:
    rendered = render_counts({"b": 2, "a": 1})
    assert rendered == '{\n  "a": 1,\n  "b": 2\n}\n'
    assert render_counts({"a": 1, "b": 2}) == rendered


def test_load_counts_none_is_a_first_run() -> None:
    assert load_counts(None) == ({}, [])


@pytest.mark.parametrize(
    "text",
    ["", "{", "[1]", "3", '{"a": "1"}', '{"a": 1.5}', '{"a": true}', '{"a": -1}', '{"a": null}'],
)
def test_load_counts_rejects_bad_input_with_a_finding(text: str) -> None:
    counts, findings = load_counts(text)
    assert counts == {}
    assert [f.code for f in findings] == ["invalid-counts"]
    assert findings[0].source is not None


# --- resolve_fleet_root ------------------------------------------------------------


def test_fleet_root_resolves_relative_to_the_registry_files_directory(tmp_path: Path) -> None:
    (tmp_path / "fleet" / "meridian").mkdir(parents=True)
    registry_file = tmp_path / "fleet" / "meridian" / "decisions-registry.yaml"
    root, findings = resolve_fleet_root(Registry("..", (), ()), registry_file)
    assert (root, findings) == (tmp_path / "fleet", [])


def test_fleet_root_resolution_ignores_the_working_directory(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    (tmp_path / "elsewhere").mkdir()
    (tmp_path / "meridian").mkdir()
    monkeypatch.chdir(tmp_path / "elsewhere")
    registry_file = tmp_path / "meridian" / "decisions-registry.yaml"
    root, findings = resolve_fleet_root(Registry("..", (), ()), registry_file)
    assert (root, findings) == (tmp_path, [])


def test_absolute_fleet_root_is_used_as_is(tmp_path: Path) -> None:
    other = tmp_path / "abs"
    other.mkdir()
    root, findings = resolve_fleet_root(Registry(str(other), (), ()), tmp_path / "r.yaml")
    assert (root, findings) == (other, [])


def test_missing_fleet_root_is_a_finding_not_an_exception(tmp_path: Path) -> None:
    root, findings = resolve_fleet_root(Registry("../nope", (), ()), tmp_path / "r.yaml")
    assert root == (tmp_path / ".." / "nope").resolve()
    assert [(f.code, f.severity) for f in findings] == [("invalid-registry", "error")]
    assert "fleet_root" in findings[0].message


def test_fleet_root_that_is_a_file_is_a_finding(tmp_path: Path) -> None:
    (tmp_path / "afile").write_text("x")
    _, findings = resolve_fleet_root(Registry("afile", (), ()), tmp_path / "r.yaml")
    assert [f.code for f in findings] == ["invalid-registry"]


def test_a_missing_root_makes_neither_adapter_method_raise(tmp_path: Path) -> None:
    adapter = FilesystemRecordSource(tmp_path / "nope")
    assert list(adapter.discover(source())) == []
    assert list(adapter.siblings_with_decisions()) == []


# --- end to end ---------------------------------------------------------------------


def _write_fleet(root: Path) -> None:
    (root / "meridian/docs/decisions").mkdir(parents=True)
    (root / "meridian/docs/decisions/DEC-0001.md").write_bytes(
        record("DEC-0001").replace("\n", "\r\n").encode()
    )
    (root / "meridian/docs/decisions/notes.txt").write_text("ignored")
    (root / "portolan/docs/decisions").mkdir(parents=True)
    (root / "portolan/docs/decisions/0001.md").write_text(record("0001"))
    (root / "sextant/examples/x/docs/adr").mkdir(parents=True)


def test_lint_over_a_real_tree_applies_the_count_floor(tmp_path: Path) -> None:
    _write_fleet(tmp_path)
    registry, findings = load_registry(REGISTRY_TEXT)
    assert findings == []
    report = lint_corpus(registry, FilesystemRecordSource(tmp_path), {"meridian": 9})
    assert [(f.code, f.origin) for f in report.findings] == [
        ("source-shrunk", "meridian/docs/decisions")
    ]
    assert dict(report.counts) == {"meridian": 1, "portolan": 1}


def test_lint_over_a_real_tree_with_correct_floor_is_clean(tmp_path: Path) -> None:
    _write_fleet(tmp_path)
    registry, _ = load_registry(REGISTRY_TEXT)
    floor = {"meridian": 1, "portolan": 1}
    assert lint_corpus(registry, FilesystemRecordSource(tmp_path), floor).findings == ()


def test_lint_flags_an_unregistered_sibling_on_a_real_tree(tmp_path: Path) -> None:
    _write_fleet(tmp_path)
    (tmp_path / "tradewind/docs/adr").mkdir(parents=True)
    registry, _ = load_registry(REGISTRY_TEXT)
    report = lint_corpus(registry, FilesystemRecordSource(tmp_path))
    assert [f.code for f in report.findings] == ["unregistered-source"]


def test_merge_keys_are_not_duplicates_but_real_duplicates_still_are() -> None:
    from meridian.application.strict_yaml import DuplicateKeyError, load_unique

    merged = load_unique("base: &b {name: x, kind: k}\nuse:\n  <<: *b\n  name: y\n")
    assert merged["use"] == {"name": "y", "kind": "k"}  # explicit wins over the merge
    with pytest.raises(DuplicateKeyError):
        load_unique("base: &b {name: x}\nuse:\n  <<: *b\n  name: y\n  name: z\n")
    with pytest.raises(DuplicateKeyError):
        load_unique("a: 1\na: 2\n")


def test_a_mapping_may_carry_only_one_merge_key() -> None:
    """YAML 1.1 allows one `<<` per mapping and spells "merge several" as the sequence form;
    PyYAML silently accepts a repeat. `<<` is a key, and this loader exists because a
    repeated key quietly discards a declaration, so a repeated `<<` is a duplicate too --
    and the sequence form says the same thing without the ambiguity (re-review 3, nit 4)."""
    from meridian.application.strict_yaml import DuplicateKeyError, load_unique

    two = "a: &a {x: 1}\nb: &b {y: 2}\nuse:\n  <<: *a\n  <<: *b\n"
    with pytest.raises(DuplicateKeyError) as caught:
        load_unique(two)
    assert caught.value.key == "<<"
    sequence = "a: &a {x: 1}\nb: &b {y: 2}\nuse:\n  <<: [*a, *b]\n"
    assert load_unique(sequence)["use"] == {"x": 1, "y": 2}


@pytest.mark.parametrize("line", ["x: !!int 0x", "x: !!timestamp nope", "x: !!timestamp 5"])
def test_load_registry_unconstructible_value_is_a_finding(line: str) -> None:
    """A bad registry is `invalid-registry` (exit 2), never a traceback: `!!timestamp` with
    a value the constructor's regex rejects raises `AttributeError` (re-review 3, NEW-3)."""
    _, findings = load_registry(f"sources: []\n{line}\n")
    assert [f.code for f in findings] == ["invalid-registry"]


def test_an_unreadable_source_directory_raises_rather_than_looking_empty(tmp_path: Path) -> None:
    d = tmp_path / "meridian/docs/decisions"
    d.mkdir(parents=True)
    d.chmod(0)
    try:
        with pytest.raises(PermissionError):
            list(FilesystemRecordSource(tmp_path).discover(source()))
    finally:
        d.chmod(0o755)
