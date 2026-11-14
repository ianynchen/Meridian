"""Id patterns to regular expressions (`meridian.domain.docmodel.ids`)."""

import pytest

from meridian.domain.docmodel import id_regex, is_prefix, stem


def test_id_regex_with_a_prefix() -> None:
    r = id_regex("HERO-{prefix}-NNN", "AB")
    assert r.fullmatch("HERO-AB-001")
    assert not r.fullmatch("HERO-AB-01")
    assert not r.fullmatch("HERO-XY-001")


def test_id_regex_dotted_suffix_is_one_or_more_digits() -> None:
    r = id_regex("DEED-{prefix}-NNN.N", "AB")
    assert r.fullmatch("DEED-AB-001.2")
    assert r.fullmatch("DEED-AB-001.12")
    assert not r.fullmatch("DEED-AB-001")


def test_a_letter_n_in_the_name_is_literal() -> None:
    r = id_regex("NFR-{prefix}-NNN", "AB")
    assert r.fullmatch("NFR-AB-007")
    assert not r.fullmatch("1FR-AB-007")


def test_id_regex_without_a_prefix_accepts_any_valid_prefix() -> None:
    assert id_regex("HERO-{prefix}-NNN", None).fullmatch("HERO-XY9-123")


def test_non_ascii_digits_are_not_digits() -> None:
    # Fullwidth and Arabic-Indic digits satisfy an unflagged \d; they must not.
    r = id_regex("HERO-{prefix}-NNN", "AB")
    assert not r.fullmatch("HERO-AB-\uff10\uff10\uff11")  # fullwidth ００１
    assert not r.fullmatch("HERO-AB-\u0661\u0662\u0663")  # Arabic-Indic ١٢٣
    assert stem("AC-AB-\uff10\uff10\uff11.\uff11") is None


def test_stem() -> None:
    assert stem("AC-AB-001.2") == "001"
    assert stem("REQ-AB-001") == "001"
    assert stem("DEED-AB-032.12") == "032"
    assert stem("none") is None


@pytest.mark.parametrize("value", ["A", "ab", "9A", "A.B", "ABCDEFGHI", ""])
def test_is_prefix_rejects(value: str) -> None:
    assert not is_prefix(value)


def test_is_prefix_accepts() -> None:
    assert is_prefix("AB") and is_prefix("MER") and is_prefix("A2CDEFGH")
