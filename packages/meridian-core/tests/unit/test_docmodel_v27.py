"""Version 27 of the declaration (docs/superpowers/specs/2026-12-07-tickets-design.md,
"Declaration v27"): the TDD names its system and each component's repo; a low-level TDD's
parent link holds its component's repo."""

from meridian.application.docmodel import load_declaration

D = load_declaration()
GUIDANCE = (
    " `repo` is the repo where the component's code is built: for `op: change`, the repo that"
    " holds the existing code; for `op: add`, an existing repo or a new one (`repo_op: new`)."
)


def test_v27_is_the_default() -> None:
    assert D.version == 27


def test_v27_differs_from_v26_only_by_the_placement_fields() -> None:
    def without(version: int) -> dict:  # type: ignore[type-arg]
        d = load_declaration(version).model_dump(mode="json")
        d.pop("version")
        return d

    def section(d: dict, doc_type: str, section_id: str) -> dict:  # type: ignore[type-arg]
        t = next(t for t in d["document_types"] if t["id"] == doc_type)
        return next(s for s in t["sections"] if s["id"] == section_id)

    v26, v27 = without(26), without(27)
    added = {}
    for doc_type, section_id, names in [
        ("tdd", "design-summary", ["system"]),
        ("tdd", "components", ["repo", "repo_op"]),
        ("low-level-tdd", "parent-tdd-link", ["repo"]),
    ]:
        fields = section(v27, doc_type, section_id)["item"]["fields"]
        assert [f["name"] for f in fields[-len(names) :]] == names
        added[doc_type, section_id] = fields[-len(names) :]
        del fields[-len(names) :]
    components = section(v27, "tdd", "components")
    assert components["guidance"].endswith(GUIDANCE)
    components["guidance"] = components["guidance"].removesuffix(GUIDANCE)
    assert v26 == v27

    def shape(f: dict) -> tuple:  # type: ignore[type-arg]
        return (f["name"], f["type"], f["values"], f["required"])

    assert [shape(f) for fields in added.values() for f in fields] == [
        ("system", "text", [], False),
        ("repo", "text", [], False),
        ("repo_op", "tag", ["existing", "new"], False),
        ("repo", "text", [], False),
    ]
