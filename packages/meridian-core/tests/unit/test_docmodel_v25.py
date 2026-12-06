"""Version 25 of the declaration (docs/superpowers/specs/2026-12-03-component-dependencies-design.md,
"Declaration v25"): a TDD contract names its `provider`, the one component that provides it."""

from meridian.application.docmodel import load_declaration

D = load_declaration(25)
ADDED = (
    " `provider` is the one component that provides the contract: for an API or a schema, the"
    " party whose flows implement its operations; for an event, the component that emits it."
    " The other parties use it. Leave it empty when the provider is an existing system named in"
    " `others`."
)


def test_v25_is_the_default() -> None:
    assert D.version == 25


def test_v25_differs_from_v24_only_by_provider() -> None:
    def without(version: int) -> dict:  # type: ignore[type-arg]
        d = load_declaration(version).model_dump(mode="json")
        d.pop("version")
        return d

    v24, v25 = without(24), without(25)
    contracts = next(
        s
        for t in v25["document_types"]
        if t["id"] == "tdd"
        for s in t["sections"]
        if s["id"] == "contracts"
    )
    fields = contracts["item"]["fields"]
    provider = next(f for f in fields if f["name"] == "provider")
    assert {k: provider[k] for k in ("type", "to", "required", "many")} == {
        "type": "ref", "to": "components", "required": False, "many": False,
    }  # fmt: skip
    assert [f["name"] for f in fields].index("provider") == 4  # after `parties`
    fields.remove(provider)
    assert contracts["guidance"].endswith(ADDED)
    contracts["guidance"] = contracts["guidance"].removesuffix(ADDED)
    assert v24 == v25
