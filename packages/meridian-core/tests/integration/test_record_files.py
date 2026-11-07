"""The filesystem adapter and the YAML registry loader, against real temp trees."""

import random
from pathlib import Path

import pytest

from meridian.adapters.record_files import (
    FilesystemRecordSource,
    load_registry,
    render_registry,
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
    last_count: 9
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
    return Source(name, path, r"DEC-\d{4}", None)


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


# --- FilesystemRecordSource.siblings_with_decisions ----------------------------------


def test_siblings_finds_top_level_decisions_and_adr_only(tmp_path: Path) -> None:
    (tmp_path / "a/docs/decisions").mkdir(parents=True)
    (tmp_path / "b/docs/adr").mkdir(parents=True)
    (tmp_path / "c/docs").mkdir(parents=True)
    (tmp_path / "d/examples/x/docs/adr").mkdir(parents=True)
    (tmp_path / "e").write_text("a file, not a repo")
    (tmp_path / "f/docs").mkdir(parents=True)
    (tmp_path / "f/docs/decisions").write_text("a file, not a directory")
    found = list(FilesystemRecordSource(tmp_path).siblings_with_decisions(".."))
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
    assert list(FilesystemRecordSource(tmp_path).siblings_with_decisions("..")) == names


def test_siblings_uses_the_constructed_root_not_the_argument(tmp_path: Path) -> None:
    (tmp_path / "a/docs/adr").mkdir(parents=True)
    assert list(FilesystemRecordSource(tmp_path).siblings_with_decisions("/nonexistent")) == ["a"]


# --- load_registry / render_registry --------------------------------------------------


def test_load_registry_reads_every_field() -> None:
    registry, findings = load_registry(REGISTRY_TEXT)
    assert findings == []
    assert registry == Registry(
        "..",
        (
            Source("meridian", "meridian/docs/decisions", r"DEC-\d{4}", 9),
            Source("portolan", "portolan/docs/decisions", r"\d{4}", None),
        ),
        ("sextant", "waypoint"),
    )


def test_load_registry_defaults() -> None:
    registry, findings = load_registry("sources: []\n")
    assert findings == []
    assert registry == Registry("..", (), ())


def test_load_registry_null_known_empty_and_last_count_are_empty_and_none() -> None:
    text = "sources:\n  - {name: a, path: a/d, id_pattern: '\\d', last_count: null}\nknown_empty:\n"
    registry, findings = load_registry(text)
    assert findings == []
    assert registry.sources[0].last_count is None
    assert registry.known_empty == ()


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
    "source-last-count-string": (
        "sources:\n  - {name: a, path: a/d, id_pattern: '\\d', last_count: '3'}\n"
    ),
    "source-last-count-bool": (
        "sources:\n  - {name: a, path: a/d, id_pattern: '\\d', last_count: true}\n"
    ),
    "source-last-count-negative": (
        "sources:\n  - {name: a, path: a/d, id_pattern: '\\d', last_count: -1}\n"
    ),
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


def test_load_registry_reports_every_problem_not_just_the_first() -> None:
    text = "sources:\n  - {name: a, path: a/d}\n  - {name: b, path: b/d}\n"
    _, findings = load_registry(text)
    assert len(findings) == 2


def test_load_registry_unsafe_yaml_is_refused() -> None:
    _, findings = load_registry("sources: !!python/object/apply:os.getcwd []\n")
    assert [f.code for f in findings] == ["invalid-registry"]


def test_render_then_load_round_trips() -> None:
    registry, _ = load_registry(REGISTRY_TEXT)
    again, findings = load_registry(render_registry(registry))
    assert findings == []
    assert again == registry


def test_render_preserves_field_order_and_regex_text() -> None:
    registry, _ = load_registry(REGISTRY_TEXT)
    rendered = render_registry(registry)
    assert rendered.index("fleet_root") < rendered.index("sources") < rendered.index("known_empty")
    assert rendered.index("name:") < rendered.index("path:") < rendered.index("id_pattern:")
    assert rendered.index("id_pattern:") < rendered.index("last_count:")
    assert "DEC-\\d{4}" in rendered


def test_render_writes_null_last_count_explicitly() -> None:
    registry = Registry("..", (Source("a", "a/d", r"\d", None),), ())
    assert "last_count: null" in render_registry(registry)


def test_render_is_stable() -> None:
    registry, _ = load_registry(REGISTRY_TEXT)
    assert render_registry(registry) == render_registry(registry)


# --- resolve_fleet_root ------------------------------------------------------------


def test_fleet_root_resolves_relative_to_the_registry_files_directory(tmp_path: Path) -> None:
    registry_file = tmp_path / "fleet" / "meridian" / "decisions-registry.yaml"
    assert resolve_fleet_root(Registry("..", (), ()), registry_file) == tmp_path / "fleet"


def test_fleet_root_resolution_ignores_the_working_directory(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    (tmp_path / "elsewhere").mkdir()
    monkeypatch.chdir(tmp_path / "elsewhere")
    registry_file = tmp_path / "meridian" / "decisions-registry.yaml"
    assert resolve_fleet_root(Registry("..", (), ()), registry_file) == tmp_path


def test_absolute_fleet_root_is_used_as_is(tmp_path: Path) -> None:
    other = tmp_path / "abs"
    assert resolve_fleet_root(Registry(str(other), (), ()), tmp_path / "r.yaml") == other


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
    report = lint_corpus(registry, FilesystemRecordSource(tmp_path))
    assert [(f.code, f.origin) for f in report.findings] == [
        ("source-shrunk", "meridian/docs/decisions")
    ]
    assert dict(report.counts) == {"meridian": 1, "portolan": 1}


def test_lint_over_a_real_tree_with_correct_floor_is_clean(tmp_path: Path) -> None:
    _write_fleet(tmp_path)
    registry, _ = load_registry(REGISTRY_TEXT.replace("last_count: 9", "last_count: 1"))
    assert lint_corpus(registry, FilesystemRecordSource(tmp_path)).findings == ()


def test_lint_flags_an_unregistered_sibling_on_a_real_tree(tmp_path: Path) -> None:
    _write_fleet(tmp_path)
    (tmp_path / "tradewind/docs/adr").mkdir(parents=True)
    registry, _ = load_registry(REGISTRY_TEXT.replace("last_count: 9", "last_count: 1"))
    report = lint_corpus(registry, FilesystemRecordSource(tmp_path))
    assert [f.code for f in report.findings] == ["unregistered-source"]
