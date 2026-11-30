from meridian.application.assistants.prompts import (
    design_note,
    explain_system,
    low_level_design_note,
    options_note,
    review_system,
)


def test_options_asks_two_or_three():
    t = options_note()
    assert "2 or 3 approaches" in t and "3 to 5" not in t
    assert "`reuses`" in t
    assert "Stakes if we pick wrong" in t and "what it gives up" in t


def test_review_system_has_the_decide_first_rules():
    t = review_system()
    assert "on the decision, not as a patch to the text that depends on it" in t
    assert "left to the low-level TDD" in t
    assert "the fix did not land" in t
    assert "`not_built`" in t


def test_design_prompt_is_a_round():
    t = design_note()
    for words in (
        "one round",
        "Close",
        "the frontier",
        "The agent's calls",
        "left to the low-level TDD",
        "`not_built`",
    ):
        assert words in t, words


def test_design_prompt_keeps_a_question_reply_open():
    t = design_note()
    assert "When the owner asked a question" in t
    assert "leave the question open" in t


def test_design_prompt_orders_the_levels():
    t = " ".join(design_note().split())
    levels = [
        "the component cut",
        "the contracts between components",
        "the decisions that two components could make incompatibly",
        "how each NFR is allocated, and the rollout",
    ]
    positions = [t.find(level) for level in levels]
    assert -1 not in positions and positions == sorted(positions), positions


def test_design_prompt_checks_what_reused_components_keep():
    assert "what it stores, logs or sends" in " ".join(design_note().split())


def test_design_prompt_walks_the_quality_areas_at_level_4():
    t = " ".join(design_note().split())
    assert (
        "At level 4, walk the quality areas of the criteria. Ask an area as a normal question"
        " only when two reasonable owners could pick differently and the size test says it"
        ' matters. Example: "How long are the records kept after a loan is closed?" An area with'
        " one clear answer is one of your calls. Do not ask an area that the design does not"
        " touch."
    ) in t


def test_design_details_prompt_writes_the_area_entries():
    from meridian.application.assistants.prompts import design_details_note

    t = " ".join(design_details_note().split())
    assert t.startswith(
        "Draft the details of the design in two phases. Make one suggestion that changes only"
        " the sections of the phase"
    )
    assert '"Phase: details 1" or "Phase: details 2"' in t
    assert "Phase details 1: NFR Conformance, Cross-cutting Concerns and Risks." in t
    assert "Phase details 2: Rollout & Migration and Architecture Delta." in t
    assert "Add each Key Flow" not in t  # the design phase writes them
    assert "raise a question item on Design Decisions that names the conflict" not in t
    assert "The chosen option <X> cannot meet <NFR>: <why>" in t
    assert "Raise a question item on Design Decisions only for an area that no decision" in t
    assert (
        "In Cross-cutting Concerns, add one entry for each quality area. Take the mechanism"
        " from the decided Design Decisions and the components, and name the components that"
        " carry it. When the design does not touch an area, write 'Not affected: <reason>'."
        " When an area needs a choice that no decision answers, raise a question item on"
        " Design Decisions and write no entry for that area. The owner's answer to that item"
        " starts an answer run, which writes the Design Decision and the area's entry."
    ) in t
    assert "An area entry does not repeat an NFR Conformance 'how'." in t


def test_design_phase_writes_the_flows_and_the_contracts():
    t = " ".join(design_note().split())
    assert (
        "Design Summary, New & Changed Components, Key Flows and Contracts each need an item."
    ) in t


def test_low_level_design_prompt_is_a_round_that_writes_no_pending_decision():
    t = " ".join(low_level_design_note().split())
    for words in (
        "one round",
        "The agent's calls",
        "Integration Scenarios",
        "`verification`",
        "Design Decisions and Open Questions",
        "`parent_entry`",
        "`extensibility`",
        "`components`",
        'For the low-level-design verb, this replaces "decide a smaller choice yourself".',
        "the data that the component stores: its fields, their types, the keys",
        "the error rules: each failure of the component, and what the component does;",
    ):
        assert words in t, words
    # `pending` appears only in the rule that forbids it.
    assert t.count("`pending`") == t.count(
        "Do not write a Design Decision with the state `pending`."
    )


def test_a_cheap_choice_with_a_recommendation_is_a_call_not_a_question():
    for note in (design_note(), low_level_design_note()):
        t = " ".join(note.split())
        for words in (
            (
                "is a call too, when its cost to reverse is low and you can recommend one"
                " option for a reason that the documents or a fact give."
            ),
            (
                "Ask such a choice only when its options give a user or the owner a different"
                " result, or change whether an NFR is met, and the documents do not settle it."
            ),
            'Name each agent by its job, for example "the draft agent", not "the agent".',
            'The list "The agent\'s calls" keeps these words.',
        ):
            assert words in t, words


def test_the_explanation_names_an_id_by_its_meaning_first():
    t = " ".join(explain_system().split())
    assert "Name each goal, requirement or item by its meaning first, then its id" in t
    assert "Do not write an id alone." in t


def test_a_low_level_tdd_defines_only_the_operations_that_its_component_builds():
    t = " ".join(low_level_design_note().split())
    assert "The component that builds an operation owns its details." in t
    assert "name its details by reference, and do not write them again." in t
    assert "raise a defect of the TDD with `parent_item` set to the contract" in t


def test_each_explanation_stands_alone():
    t = " ".join(explain_system().split())
    assert "Each explanation stands alone" in t
    assert "also when another item defines it." in t


def test_the_fits_criterion_of_a_low_level_tdd_asks_for_the_builder_rule():
    from meridian.application.docmodel import load_declaration

    fits = next(
        c
        for c in load_declaration().document_type("low-level-tdd").review_criteria
        if c.id == "fits"
    )
    assert "only for the operations that this component builds" in fits.question
    details = load_declaration().document_type("low-level-tdd").section("contract-details")
    assert "named by reference" in details.guidance


def test_a_round_asks_the_class_before_the_case():
    for note in (design_note(), low_level_design_note()):
        t = " ".join(note.split())
        assert "**Ask the class before the case.**" in t
        assert "Ask a case question only when the rule leaves it open." in t
        assert "The rule is one decision." in t
        assert "names the Design Decision of the rule" in t
