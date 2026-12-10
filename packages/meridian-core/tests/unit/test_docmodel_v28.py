"""Version 28 of the declaration (MERIDIAN-152): a work order of a plan has a tier, and the
reason for it."""

from meridian.application.docmodel import load_declaration

D = load_declaration()
GUIDANCE = (
    " `tier` says how much the coding agent must still work out (`small`, `standard` or"
    " `complex`), and `tier_reason` says in one sentence what decides it."
)


def test_v28_is_the_default() -> None:
    assert D.version == 28


def test_v28_differs_from_v27_only_by_the_tier_of_a_work_order() -> None:
    def without(version: int) -> dict:  # type: ignore[type-arg]
        d = load_declaration(version).model_dump(mode="json")
        d.pop("version")
        return d

    v27, v28 = without(27), without(28)
    plan = next(t for t in v28["document_types"] if t["id"] == "plan")
    orders = next(s for s in plan["sections"] if s["id"] == "work-orders")
    assert orders["guidance"].endswith(GUIDANCE)
    orders["guidance"] = orders["guidance"].removesuffix(GUIDANCE)
    fields = orders["item"]["fields"]
    assert fields[-3]["name"] == "depends_on"
    added = fields[-2:]
    del fields[-2:]
    assert v27 == v28
    assert [(f["name"], f["type"], f["values"], f["required"]) for f in added] == [
        ("tier", "tag", ["small", "standard", "complex"], False),
        ("tier_reason", "text", [], False),
    ]
