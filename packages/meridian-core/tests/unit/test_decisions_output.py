"""The decisions output is one text field of labelled records, parsed and checked by code
(MERIDIAN-86: an array of objects in the output makes the API refuse the turn as
`reasoning_extraction`, 11 of 15 runs against 0 of 15 for one text field)."""

from meridian.application.assistants.verbs import _decision_records
from meridian.application.ports import NewDomain
from meridian.application.sweep import Draft

TWO = """RECORD: DD-ACME-01
SCENARIO: Two services share order events.
DECISION: Use a managed queue.
RATIONALE: The team runs no broker.
ALTERNATIVE: A self-hosted broker
REJECTED BECAUSE: It needs an on-call owner.
ALTERNATIVE: Direct calls
REJECTED BECAUSE: A slow consumer blocks the producer.
CONSEQUENCES: Delivery is at least once.
DOMAIN: architecture

RECORD: OPT-ACME-01
SCENARIO: A shop stores orders.
DECISION: Use Postgres.
RATIONALE: The shop already runs it.
CONSEQUENCES: One database to run.
DOMAIN: business
"""


def test_two_records_parse_into_drafts():
    drafts, problems, _ = _decision_records(TWO)
    assert problems == []
    assert drafts == [
        Draft(
            item="DD-ACME-01",
            scenario="Two services share order events.",
            decision="Use a managed queue.",
            reasoning="The team runs no broker.",
            options_considered=(
                ("A self-hosted broker", "It needs an on-call owner."),
                ("Direct calls", "A slow consumer blocks the producer."),
            ),
            consequences="Delivery is at least once.",
            domain="architecture",
        ),
        Draft(
            item="OPT-ACME-01",
            scenario="A shop stores orders.",
            decision="Use Postgres.",
            reasoning="The shop already runs it.",
            options_considered=(),
            consequences="One database to run.",
            domain="business",
        ),
    ]


def test_a_line_with_no_label_continues_the_field_before_it():
    text = TWO.replace(
        "CONSEQUENCES: One database to run.", "CONSEQUENCES: One database.\n- No broker."
    )
    drafts, problems, _ = _decision_records(text)
    assert problems == []
    assert drafts[1].consequences == "One database.\n- No broker."


def test_text_before_the_first_record_and_code_fences_are_ignored():
    drafts, problems, _ = _decision_records("Here are the records.\n```\n" + TWO + "```\n")
    assert problems == []
    assert [d.item for d in drafts] == ["DD-ACME-01", "OPT-ACME-01"]
    assert drafts[1].consequences == "One database to run."


def test_a_missing_or_empty_field_is_a_problem():
    text = TWO.replace("RATIONALE: The shop already runs it.", "REASONING: The shop runs it.")
    text = text.replace("SCENARIO: Two services share order events.", "SCENARIO:")
    drafts, problems, _ = _decision_records(text)
    assert [d.item for d in drafts] == ["DD-ACME-01", "OPT-ACME-01"]  # every record is counted
    assert problems == [
        ("decisions-format", "DD-ACME-01", "DD-ACME-01 has no SCENARIO"),
        ("decisions-format", "OPT-ACME-01", "OPT-ACME-01 has no RATIONALE"),
    ]


def test_an_alternative_needs_its_reason_and_a_field_comes_once():
    text = TWO.replace("REJECTED BECAUSE: It needs an on-call owner.\n", "")
    text = text.replace("DECISION: Use Postgres.", "DECISION: Use Postgres.\nDECISION: Again.")
    _, problems, _ = _decision_records(text)
    assert problems == [
        (
            "decisions-format",
            "DD-ACME-01",
            (
                "DD-ACME-01: each ALTERNATIVE needs one REJECTED BECAUSE line after it, or remove"
                " the ALTERNATIVE line if the document names no alternative"
            ),
        ),
        ("decisions-format", "OPT-ACME-01", "OPT-ACME-01 has DECISION twice"),
    ]


def test_no_record_and_a_record_with_no_id_are_problems():
    assert _decision_records("I cannot do this.") == (
        [],
        [("decisions-format", None, "the output has no RECORD: line")],
        {},
    )
    _, problems, _ = _decision_records(TWO.replace("RECORD: OPT-ACME-01", "RECORD:"))
    assert problems == [("decisions-format", None, "a RECORD: line has no item id")]


def test_markdown_around_a_label_and_label_case_are_read():
    text = (
        "**RECORD:** `DD-ACME-01`\n- **Scenario:** S.\n## DECISION: D.\n*RATIONALE*: R.\n"
        "> Alternative: Other\n> Rejected because: Slower.\nconsequences: C.\n- **Domain:** architecture\n"
    )
    drafts, problems, _ = _decision_records(text)
    assert problems == []
    assert drafts == [
        Draft(
            item="DD-ACME-01",
            scenario="S.",
            decision="D.",
            reasoning="R.",
            options_considered=(("Other", "Slower."),),
            consequences="C.",
            domain="architecture",
        )
    ]


def test_a_line_after_record_with_no_known_label_is_a_problem():
    text = TWO.replace("SCENARIO: Two services share order events.", "SITUATION: Two services.")
    drafts, problems, _ = _decision_records(text)
    assert drafts[0].item == "DD-ACME-01"  # the bad line does not join the item id
    assert problems == [
        (
            "decisions-format",
            "DD-ACME-01",
            "DD-ACME-01: the line `SITUATION: Two services.` has no known label",
        ),
        ("decisions-format", "DD-ACME-01", "DD-ACME-01 has no SCENARIO"),
    ]


def test_text_after_a_blank_line_or_a_fence_is_not_stored():
    for tail in ("\n\nThese are all the records.\n", "\n```\nDone.\n"):
        drafts, problems, _ = _decision_records(TWO.rstrip("\n") + tail)
        assert drafts[1].consequences == "One database to run."
        assert problems == [
            (
                "decisions-format",
                "OPT-ACME-01",
                (
                    f"OPT-ACME-01: the text `{tail.strip().splitlines()[-1]}` is outside a"
                    " field; write each field on its own lines, with no empty line inside it"
                ),
            )
        ]


def test_an_alternative_without_a_reason_says_how_to_fix_it():
    _, problems, _ = _decision_records(
        TWO.replace("REJECTED BECAUSE: It needs an on-call owner.\n", "")
    )
    assert "or remove the ALTERNATIVE line" in problems[0][2]


def test_a_record_carries_its_domain():
    drafts, problems, _ = _decision_records(TWO)
    assert problems == []
    assert [(d.domain, d.new_domain) for d in drafts] == [
        ("architecture", None),
        ("business", None),
    ]


PROPOSAL = (
    "NEW DOMAIN: security\nDEFINITION: Who may do what. Not the layout of code.\n"
    "WHY NEW: No domain covers access rules.\n"
)


def test_a_record_carries_a_proposal():
    drafts, problems, _ = _decision_records(
        TWO.replace("DOMAIN: business\n", "DOMAIN: business\n" + PROPOSAL)
    )
    assert problems == []
    assert drafts[0].new_domain is None
    assert drafts[1].domain == "business"  # DOMAIN stays the nearest registered domain
    assert drafts[1].new_domain == NewDomain(
        "security", "Who may do what. Not the layout of code.", "No domain covers access rules."
    )


def test_a_new_domain_name_is_cleaned_like_domain():
    wrapped = PROPOSAL.replace("NEW DOMAIN: security", "NEW DOMAIN: `security` ")
    drafts, problems, _ = _decision_records(
        TWO.replace("DOMAIN: business\n", "DOMAIN: business\n" + wrapped)
    )
    assert problems == []
    assert drafts[1].new_domain is not None
    assert drafts[1].new_domain.name == "security"


def test_a_record_with_no_domain_is_a_format_problem():
    _, problems, _ = _decision_records(TWO.replace("DOMAIN: business\n", ""))
    assert problems == [("decisions-format", "OPT-ACME-01", "OPT-ACME-01 has no DOMAIN")]


def test_a_part_of_a_proposal_is_a_problem():
    msg = "OPT-ACME-01: a proposal needs NEW DOMAIN, DEFINITION and WHY NEW"
    for part in ("NEW DOMAIN: security\n", "DEFINITION: x\nWHY NEW: y\n", "WHY NEW: y\n"):
        drafts, problems, _ = _decision_records(
            TWO.replace("DOMAIN: business\n", "DOMAIN: business\n" + part)
        )
        assert problems == [("decisions-new-domain", "OPT-ACME-01", msg)]
        assert drafts[1].new_domain is None
