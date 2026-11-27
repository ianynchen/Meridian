from docmodel_fixtures import _stored, content_with_text, lltdd_fixture, tdd_fixture

from meridian.application.docmodel import item_graph, load_declaration

DECL = load_declaration()


def test_a_ref_field_is_an_edge() -> None:
    g = item_graph(DECL, lltdd_fixture())
    assert g.ids["CD-PRI4-02"] in g.names[g.ids["IS-PRI4-53"]]


def test_an_id_in_a_text_field_is_an_edge() -> None:
    g = item_graph(DECL, lltdd_fixture())
    assert g.ids["EH-PRI4-17"] in g.names[g.ids["IS-PRI4-53"]]
    assert g.ids["IS-PRI4-53"] in g.named_by[g.ids["EH-PRI4-17"]]


def test_a_prefix_of_an_id_is_not_an_edge() -> None:
    g = item_graph(DECL, content_with_text("see CON-PRI-0 and CON-PRI-05x"))
    assert g.names["blk-text"] == frozenset()
    g = item_graph(DECL, content_with_text("see CON-PRI-05."))
    assert g.names["blk-text"] == {g.ids["CON-PRI-05"]}


def test_an_ancestor_item_is_a_node() -> None:
    g = item_graph(DECL, lltdd_fixture(), {"tdd": tdd_fixture()})
    assert g.ids["CON-PRI-05"] in g.names[g.ids["CD-PRI4-02"]]


def test_an_operation_reference_is_an_edge_to_its_contract() -> None:
    stored = tdd_fixture()
    g = item_graph(DECL, stored)
    flow = stored.structured["key-flows"][0]["block_id"]
    assert g.ids["CON-PRI-06"] in g.names[flow]


def test_a_uses_value_is_an_edge_to_its_contract() -> None:  # D3: the steps do not name it
    g = item_graph(DECL, tdd_fixture())
    assert g.ids["CON-PRI-05"] in g.names[g.ids["FLOW-PRI-03"]]


def test_hop_is_one_step_both_ways() -> None:
    g = item_graph(DECL, lltdd_fixture())
    assert g.hop({g.ids["EH-PRI4-17"]}) >= {g.ids["EH-PRI4-17"], g.ids["IS-PRI4-53"]}


def _frd(*acs: dict[str, object], features: tuple[dict[str, object], ...] = ()):  # type: ignore[no-untyped-def]
    reqs = [{"id": f"REQ-ACME-0{n}", "name": f"r{n}"} for n in (1, 2)]
    return _stored(
        "frd",
        "ACME",
        {
            "functional-requirements": reqs,
            "acceptance-criteria": list(acs),
            "features": list(features),
        },
    )


def test_hop_stops_at_one_step() -> None:
    g = item_graph(DECL, lltdd_fixture(), {"tdd": tdd_fixture()})
    # EH <- IS -> CD -> CON-PRI-05: CON-PRI-05 is two steps from EH
    assert g.ids["CON-PRI-05"] not in g.hop({g.ids["EH-PRI4-17"]})


def test_a_text_id_in_a_list_field_is_an_edge() -> None:
    stored = _stored(
        "tdd",
        "PRI",
        {
            "contracts": [{"id": "CON-PRI-05", "name": "c5"}],
            "current-architecture": [{"name": "a", "evidence": ["x", "uses CON-PRI-05 here"]}],
        },
    )
    g = item_graph(DECL, stored)
    assert g.ids["CON-PRI-05"] in g.names["blk-a"]


def test_an_ancestors_own_edges_exist() -> None:
    ac = {"id": "AC-ACME-01.1", "requirement": "REQ-ACME-01", "criterion": {}}
    g = item_graph(DECL, tdd_fixture(), {"frd": _frd(ac)})
    assert g.ids["AC-ACME-01.1"] in g.named_by[g.ids["REQ-ACME-01"]]
    assert g.ids["AC-ACME-01.1"] in g.hop({g.ids["REQ-ACME-01"]})


def test_an_id_inside_a_structured_value_is_an_edge() -> None:
    ac = {
        "id": "AC-ACME-01.1",
        "requirement": "REQ-ACME-01",
        "criterion": {"then": "as REQ-ACME-02"},
    }
    g = item_graph(DECL, _frd(ac))
    assert g.ids["REQ-ACME-02"] in g.names[g.ids["AC-ACME-01.1"]]


def test_a_block_field_naming_an_ancestor_block_is_an_edge() -> None:
    prd = _stored("prd", "ACME", {}, {"business-problem": [("blk-prd-1", "text")]})
    feat = {"id": "FEAT-ACME-01", "name": "f", "derived_from": ["blk-prd-1"]}
    g = item_graph(DECL, _frd(features=(feat,)), {"prd": prd})
    assert "blk-prd-1" in g.names[g.ids["FEAT-ACME-01"]]


def test_a_ref_in_a_record_is_an_edge():  # R2
    from docmodel_fixtures import OATH, RECORDS

    from meridian.application.docmodel import parse_declaration

    doc = _stored("saga", "AB", {"heroes": [{"id": "HERO-AB-001", "name": "A"}], "oaths": [OATH]})
    g = item_graph(parse_declaration(RECORDS), doc)
    assert g.names["blk-OATH-AB-001"] == {"blk-HERO-AB-001"}
