"""Id patterns to regular expressions (`meridian.domain.docmodel.ids`)."""

import pytest

from meridian.domain.docmodel import id_regex, is_prefix, stem, type_name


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


def test_an_id_past_the_pattern_width_still_matches() -> None:
    # MERIDIAN-124: item 100 under NN is RS-AB-100; a regex of exactly two digits missed it
    r = id_regex("RS-{prefix}-NN", "AB")
    assert r.fullmatch("RS-AB-100")
    assert not r.fullmatch("RS-AB-1")


def test_the_next_id_after_item_100_is_101() -> None:
    from meridian.application.docmodel import load_declaration
    from meridian.domain.authoring import InsertAfter, StoredContent
    from meridian.domain.authoring.changes import to_change_ops

    claim = {"subject": "libraries", "claim": "c", "status": "nothing-found"}
    base = StoredContent(
        document_type="tdd", prefix="AB", document_header="h", section_headers={"research": "r"},
        narrative={}, structured={"research": [{"id": "RS-AB-100", "block_id": "b1",
                                                "authored_by": "x", **claim}]},
    )  # fmt: skip
    insert = {"section": "research", "action": "insert", "block_id": None, "after": None,
              "item": claim}  # fmt: skip
    [op] = to_change_ops(load_declaration(), "tdd", [insert], base, used=["RS-AB-099"])
    assert isinstance(op, InsertAfter) and op.fields is not None
    assert op.fields["id"] == "RS-AB-101"


def test_the_component_id_of_a_question_is_found_past_99() -> None:
    # review of MERIDIAN-124: revise.py had its own two-digit component id regex
    from meridian.application.assistants.actions.rounds import _COMP_ID

    assert _COMP_ID.findall("See COMP-AB-07 and COMP-AB-100.") == ["COMP-AB-07", "COMP-AB-100"]


def test_type_name_is_how_a_reader_names_a_type() -> None:
    # as the web's `typeName`: an abbreviation in capitals, any other word as it is
    assert [type_name(t) for t in ("prd", "frd", "tdd", "low-level-tdd", "plan")] == [
        "PRD", "FRD", "TDD", "low-level TDD", "plan",
    ]  # fmt: skip
