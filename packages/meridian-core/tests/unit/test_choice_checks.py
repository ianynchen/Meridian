"""The `choice` rule's checks (v8)."""

from meridian.application.docmodel import check_document, describe_checks, load_declaration
from meridian.application.docmodel.checks import COMPLETENESS_CODES
from meridian.application.docmodel.template import empty_content

D = load_declaration()


def _opt(n: int, state: str, why: str | None = None) -> dict[str, object]:
    item: dict[str, object] = {
        "id": f"OPT-ACME-0{n}",
        **{k: "x" for k in ("name", "summary", "components", "decisions", "nfr_fit", "risks")},
        "current_cost": "x",
        "state": state,
    }
    if why:
        item["why_rejected"] = why
    return item


def _codes(*options: dict[str, object]) -> dict[str, str]:
    base = empty_content(D, "tdd", "ACME")
    content = base.model_copy(
        update={"structured": {**base.structured, "solution-options": tuple(options)}}
    )
    return {f.code: f.message for f in check_document(D, content)}


def test_two_chosen() -> None:
    got = _codes(_opt(1, "chosen"), _opt(2, "chosen"))
    assert (
        got["choice-many"]
        == "Solution Options: only one item can be chosen; OPT-ACME-01, OPT-ACME-02 are"
    )


def test_rejected_without_reason() -> None:
    got = _codes(_opt(1, "chosen"), _opt(2, "rejected"))
    assert got["choice-reason"] == "OPT-ACME-02 is rejected and needs why_rejected"


def test_none_chosen() -> None:
    got = _codes(_opt(1, "rejected", "no"))
    assert got["choice-none"] == "Solution Options: no item is chosen"


def test_open_candidate() -> None:
    got = _codes(_opt(1, "chosen"), _opt(2, "candidate"))
    assert got["choice-open"] == "OPT-ACME-02 is neither chosen nor rejected"


def test_settled_has_none() -> None:
    got = _codes(_opt(1, "chosen"), _opt(2, "rejected", "no"))
    assert not {c for c in got if c.startswith("choice-")}


def test_completeness_codes_and_description() -> None:
    assert {"choice-none", "choice-open"} <= COMPLETENESS_CODES
    assert not {"choice-many", "choice-reason"} & COMPLETENESS_CODES
    assert any(
        "chosen" in line and "solution-options" in line for line in describe_checks(D, "tdd")
    )
