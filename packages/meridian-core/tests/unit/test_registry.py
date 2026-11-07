"""Source registry and its two detectors: one test per branch."""

from meridian.domain.decisions import Finding
from meridian.domain.registry import (
    Registry,
    Source,
    check_count_floor,
    check_unregistered_siblings,
)


def src(name: str = "meridian", last_count: int | None = None) -> Source:
    return Source(name, f"{name}/docs/decisions", r"DEC-\d{4}", last_count)


def reg(*names: str, known_empty: tuple[str, ...] = ()) -> Registry:
    return Registry("..", tuple(src(n) for n in names), known_empty)


def codes(findings: list[Finding]) -> list[str]:
    return [f.code for f in findings]


def test_count_floor_first_run_passes() -> None:
    assert check_count_floor(src(last_count=None), 0) == []


def test_count_floor_equal_passes() -> None:
    assert check_count_floor(src(last_count=9), 9) == []


def test_count_floor_growth_passes() -> None:
    assert check_count_floor(src(last_count=9), 10) == []


def test_count_floor_zero_floor_passes() -> None:
    assert check_count_floor(src(last_count=0), 0) == []


def test_count_floor_shrink_names_both_numbers() -> None:
    (f,) = check_count_floor(src(last_count=9), 7)
    assert (f.code, f.severity, f.subject) == ("source-shrunk", "error", None)
    assert f.origin == "meridian/docs/decisions"
    assert "meridian" in f.message
    assert "7" in f.message
    assert "9" in f.message


def test_count_floor_one_fewer_fails() -> None:
    assert codes(check_count_floor(src(last_count=9), 8)) == ["source-shrunk"]


def test_unregistered_sibling_detected() -> None:
    (f,) = check_unregistered_siblings(reg("meridian"), ["meridian", "newrepo"])
    assert (f.code, f.severity, f.subject) == ("unregistered-source", "error", None)
    assert "newrepo" in f.message
    assert f.origin == "newrepo"


def test_registered_sibling_is_clean() -> None:
    assert check_unregistered_siblings(reg("meridian", "portolan"), ["meridian", "portolan"]) == []


def test_known_empty_repo_without_decisions_is_clean() -> None:
    # The port reports only repos that HAVE decisions, so a quiet known_empty repo is
    # simply absent from `seen`.
    registry = reg("meridian", known_empty=("sextant",))
    assert check_unregistered_siblings(registry, ["meridian"]) == []


def test_known_empty_repo_that_acquires_decisions_is_detected() -> None:
    registry = reg("meridian", known_empty=("sextant",))
    (f,) = check_unregistered_siblings(registry, ["meridian", "sextant"])
    assert (f.code, f.severity, f.subject) == ("unregistered-source", "error", None)
    assert f.origin == "sextant"
    assert "known_empty" in f.message


def test_plain_unregistered_message_does_not_mention_known_empty() -> None:
    (f,) = check_unregistered_siblings(reg("meridian"), ["newrepo"])
    assert "known_empty" not in f.message


def test_findings_sorted_by_name_and_deduplicated() -> None:
    seen = ["h", "c", "f", "a", "g", "b", "e", "d", "h"]
    found = check_unregistered_siblings(reg("meridian"), seen)
    assert [f.origin for f in found] == list("abcdefgh")


def test_nothing_seen_is_clean() -> None:
    assert check_unregistered_siblings(reg("meridian"), []) == []
