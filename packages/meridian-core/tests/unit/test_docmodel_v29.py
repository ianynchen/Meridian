"""Version 29 of the declaration (MERIDIAN-229): a TDD names the module of each component and
whether the system is new; the low-level TDD's record holds the module."""

from meridian.application.docmodel import load_declaration

D = load_declaration()


def fields(version: int, doc_type: str, section: str) -> list[dict]:  # type: ignore[type-arg]
    d = load_declaration(version).document_type(doc_type)
    item = next(s for s in d.sections if s.id == section).item
    assert item is not None
    return [f.model_dump(mode="json") for f in item.fields]


def test_v29_is_the_default() -> None:
    assert D.version == 29


def test_v29_adds_the_system_op_the_module_and_the_module_op() -> None:
    def added(doc_type: str, section: str) -> list[tuple[str, str, list[str], bool]]:
        old = {f["name"] for f in fields(28, doc_type, section)}
        return [
            (f["name"], f["type"], f["values"], f["required"])
            for f in fields(29, doc_type, section)
            if f["name"] not in old
        ]

    assert added("tdd", "design-summary") == [("system_op", "tag", ["existing", "new"], False)]
    assert added("tdd", "components") == [
        ("module", "text", [], False),
        ("module_op", "tag", ["existing", "new"], False),
    ]
    assert added("low-level-tdd", "parent-tdd-link") == [("module", "text", [], False)]
