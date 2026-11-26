from docmodel_fixtures import content_with_text, lltdd_fixture, tdd_fixture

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


def test_hop_is_one_step_both_ways() -> None:
    g = item_graph(DECL, lltdd_fixture())
    assert g.hop({g.ids["EH-PRI4-17"]}) >= {g.ids["EH-PRI4-17"], g.ids["IS-PRI4-53"]}
