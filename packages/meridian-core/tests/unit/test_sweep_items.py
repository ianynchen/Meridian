"""Which items of a ratified document the sweep records, and their ids (read from the model)."""

from uuid import uuid4

from meridian.application.docmodel import load_declaration
from meridian.application.sweep import decision_id, is_deciding, sweep_items

D = load_declaration()
TDD = D.document_type("tdd")
META = {"block_id": "b", "authored_by": "agent:x"}


def _opt(n: int, state: str, why: str | None = None) -> dict[str, object]:
    item: dict[str, object] = {
        "id": f"OPT-ACME-0{n}",
        "name": f"Option {n}",
        "state": state,
        **META,
    }
    if why:
        item["why_rejected"] = why
    return item


def _dd(n: int, state: str) -> dict[str, object]:
    return {"id": f"DD-ACME-0{n}", "state": state, "rationale": "r", "choice": "c", **META}


def _structured(options, decisions=()):
    return {"solution-options": tuple(options), "design-decisions": tuple(decisions)}


FULL = _structured(
    [_opt(1, "rejected", "Too slow"), _opt(2, "chosen"), _opt(3, "rejected", "Too big")],
    [_dd(1, "decided"), _dd(2, "pending")],
)


def test_items_in_order() -> None:
    items = sweep_items(TDD, FULL)
    assert [i.item_id for i in items] == ["OPT-ACME-02", "DD-ACME-01"]
    assert len(items[0].alternatives) == 2
    assert items[0].alternatives[0][1] == "Too slow"
    assert items[1].alternatives == ()


def test_no_design_decisions() -> None:
    items = sweep_items(TDD, _structured([_opt(2, "chosen")]))
    assert [i.item_id for i in items] == ["OPT-ACME-02"]


def test_no_chosen_option() -> None:
    items = sweep_items(TDD, _structured([_opt(1, "rejected", "x")], [_dd(1, "decided")]))
    assert [i.item_id for i in items] == ["DD-ACME-01"]


def test_is_deciding() -> None:
    assert is_deciding(TDD)
    assert is_deciding(D.document_type("frd"))  # v30 (MERIDIAN-233)
    assert is_deciding(D.document_type("prd"))
    assert not is_deciding(D.document_type("plan"))


def test_decision_id_follows_content() -> None:
    doc = uuid4()
    first = sweep_items(TDD, FULL)[0]
    same = sweep_items(TDD, FULL)[0]
    assert decision_id(doc, first) == decision_id(doc, same)
    changed = sweep_items(TDD, _structured([{**_opt(2, "chosen"), "name": "Other"}]))[0]
    assert decision_id(doc, first) != decision_id(doc, changed)
    assert decision_id(doc, first) != decision_id(uuid4(), first)
    meta_only = sweep_items(
        TDD, _structured([{**_opt(2, "chosen"), "block_id": "z", "authored_by": "human:y"}])
    )[0]
    assert decision_id(doc, first) == decision_id(doc, meta_only)
