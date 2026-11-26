"""The authoring services against the real scratch store (document-storage §4, §5, §7)."""

from typing import Any
from uuid import UUID, uuid4

import pytest
from binnacle_core import Actor
from psycopg import sql

from meridian.adapters.store import MeridianStore
from meridian.application.authoring import AuthoringService, ChecksFailed
from meridian.application.docmodel import load_declaration
from meridian.application.identity import operator
from meridian.application.ports import (
    NewProposal,
    NewThread,
    NewThreadMessage,
    ProposalNotLive,
    ThreadClose,
    ThreadNotFound,
)
from meridian.domain.authoring import DeleteBlock, InsertAfter, ReplaceBlock, StoredContent
from meridian.domain.docmodel import ReviewItem

AGENT = Actor("agent", "prd-assistant")


async def query(store: MeridianStore, template: str, *params: object) -> list[dict[str, Any]]:
    """Raw SQL in the store's schema (`{s}`), for what the port does not expose."""
    async with store._pool.connection() as conn:
        stmt = sql.SQL(template).format(s=sql.Identifier(store.schema_name))
        cur = await conn.execute(stmt, params)
        return await cur.fetchall() if cur.description else []


@pytest.fixture
def service(meridian_store: MeridianStore) -> AuthoringService:
    return AuthoringService(meridian_store, load_declaration())


async def new_prd(service: AuthoringService) -> UUID:
    doc = await service.create_document(
        doc_type="prd",
        title="Acme",
        prefix="ACME",
        brief_problem="Orders get lost.",
        brief_proposal="Track every order.",
        actor=operator(),
    )
    return doc.id


def payload(**over: Any) -> dict[str, Any]:
    base: dict[str, Any] = {
        "narrative": {
            "business-problem": ["Orders get lost."],
            "product-description": ["A tracker for orders."],
        },
        "structured": {
            "personas": [{"name": "Clerk", "description": "Packs orders."}],
            "goals": [{"label": "G1", "outcome": "No lost orders", "success_metric": "0 per week"}],
        },
        "review_items": [],
    }
    return {**base, **over}


def stored(row_content: object) -> StoredContent:
    return StoredContent.model_validate(row_content)


async def test_create_prd_rejects_blank_brief_and_non_brief_types(service: AuthoringService):
    with pytest.raises(ValueError, match="brief"):
        await service.create_document(
            doc_type="prd", title="A", prefix="AB", brief_problem=" ", brief_proposal="x",
            actor=operator(),
        )  # fmt: skip
    with pytest.raises(ValueError, match="brief"):
        await service.create_document(
            doc_type="frd", title="A", prefix="AB", brief_problem="x", brief_proposal="y",
            actor=operator(),
        )  # fmt: skip


async def test_first_draft_is_a_live_proposal_with_threads_and_no_review_items(
    service: AuthoringService, meridian_store: MeridianStore
):
    doc_id = await new_prd(service)
    items = [
        {"kind": "recommendation", "rating": "blocking", "section": "goals",
         "item": "G1", "note": "Is zero realistic?"},
        {"kind": "assumption", "rating": "advisory", "section": "goals",
         "item": None, "note": "Goals are weekly."},
        {"kind": "confirmation", "rating": "advisory", "section": "personas",
         "item": "#1", "note": "One persona enough?"},
    ]  # fmt: skip
    row = await service.submit_draft(doc_id, payload(review_items=items), AGENT)

    assert row.state == "live"
    assert "review_items" not in row.content
    content = stored(row.content)
    goal_block = content.structured["goals"][0]["block_id"]
    persona_block = content.structured["personas"][0]["block_id"]
    threads = {t.block_id: t for t in await meridian_store.open_threads(doc_id)}
    assert set(threads) == {goal_block, content.section_headers["goals"], persona_block}
    assert threads[goal_block].severity == "blocking"
    assert threads[goal_block].kind == "recommendation"
    assert threads[goal_block].raised_on_proposal == row.id
    bodies = await query(
        meridian_store, "SELECT body, author FROM {s}.thread_message WHERE thread_id = %s",
        threads[goal_block].id,
    )  # fmt: skip
    assert bodies == [{"body": "Is zero realistic?", "author": "agent:prd-assistant"}]
    assert threads[content.section_headers["goals"]].kind == "assumption"
    assert (await meridian_store.live_proposal(doc_id)).id == row.id  # type: ignore[union-attr]


async def test_findings_refuse_and_store_nothing(
    service: AuthoringService, meridian_store: MeridianStore
):
    doc_id = await new_prd(service)
    bad = payload(
        structured={
            "personas": [{"name": "Clerk", "description": "Packs orders."}],
            "goals": [{"label": "G1", "outcome": "a", "success_metric": "b"}] * 2,
        }
    )
    with pytest.raises(ChecksFailed) as err:
        await service.submit_draft(doc_id, bad, AGENT)
    assert err.value.findings
    assert await meridian_store.live_proposal(doc_id) is None
    assert await meridian_store.open_threads(doc_id) == []


async def test_a_reference_to_an_absent_label_is_a_finding_and_stores_nothing(
    service: AuthoringService, meridian_store: MeridianStore
):
    """Meridian assigns item ids; a label nothing defines is repaired like any finding."""
    doc_id = await new_prd(service)
    structured = payload()["structured"] | {
        "grouping-sequencing": [
            {"goal": "G9", "relation": "requires", "related_goals": ["G1"], "why": "x"}
        ]
    }
    with pytest.raises(ChecksFailed) as err:
        await service.submit_draft(doc_id, payload(structured=structured), AGENT)
    assert [(f.code, f.section, f.field) for f in err.value.findings] == [
        ("ref-unresolved", "grouping-sequencing", "goal")
    ]
    assert await meridian_store.live_proposal(doc_id) is None


async def test_forced_rating_dodge_is_refused_end_to_end(service: AuthoringService):
    doc_id = await new_prd(service)
    structured = payload()["structured"] | {
        "open-questions": [{"question": "Which db?", "class": "ARCH-DETERMINING"}]
    }
    dodge = {"kind": "question", "rating": "advisory", "section": "open-questions",
             "item": "#1", "note": "later"}  # fmt: skip
    with pytest.raises(ChecksFailed) as err:
        await service.submit_draft(
            doc_id, payload(structured=structured, review_items=[dodge]), AGENT
        )
    assert err.value.findings


async def test_second_submit_supersedes_and_withdraws_only_orphans(
    service: AuthoringService, meridian_store: MeridianStore
):
    doc_id = await new_prd(service)
    two_goals = payload()["structured"] | {
        "goals": [
            {"label": "G1", "outcome": "a", "success_metric": "b"},
            {"label": "G2", "outcome": "c", "success_metric": "d"},
        ]
    }
    items = [
        {"kind": "recommendation", "rating": "blocking", "section": "goals",
         "item": "G2", "note": "goal note"},
    ]  # fmt: skip
    first = await service.submit_draft(
        doc_id, payload(structured=two_goals, review_items=items), AGENT
    )
    goal_block = stored(first.content).structured["goals"][1]["block_id"]
    problem_block = stored(first.content).narrative["business-problem"][0].block_id
    assert len(await meridian_store.open_threads(doc_id)) == 1

    # deleting the second goal leaves its thread's block only in the first proposal
    second = await service.submit_changes(
        doc_id,
        [DeleteBlock(block_id=goal_block), ReplaceBlock(block_id=problem_block, markdown="New.")],
        [],
        AGENT,
    )
    assert second.id != first.id
    assert goal_block not in stored(second.content).block_ids()
    assert await meridian_store.open_threads(doc_id) == []
    live = await meridian_store.live_proposal(doc_id)
    assert live is not None and live.id == second.id
    assert second.change_list[0]["op"] == "delete"


async def test_thread_on_a_carried_block_stays_open(
    service: AuthoringService, meridian_store: MeridianStore
):
    doc_id = await new_prd(service)
    items = [{"kind": "recommendation", "rating": "blocking", "section": "goals",
              "item": "G1", "note": "n"}]  # fmt: skip
    first = await service.submit_draft(doc_id, payload(review_items=items), AGENT)
    problem_block = stored(first.content).narrative["business-problem"][0].block_id
    await service.submit_changes(
        doc_id, [ReplaceBlock(block_id=problem_block, markdown="Changed.")], [], AGENT
    )
    assert len(await meridian_store.open_threads(doc_id)) == 1


async def test_orphans_withdrawn_with_state_and_reason(
    service: AuthoringService, meridian_store: MeridianStore
):
    doc_id = await new_prd(service)
    items = [{"kind": "assumption", "rating": "advisory", "section": "goals",
              "item": "G1", "note": "n"}]  # fmt: skip
    first = await service.submit_draft(doc_id, payload(review_items=items), AGENT)
    # a full redraft mints fresh ids for everything, and this one changes the goal, so
    # nothing carries the old goal's content: its thread is an orphan
    changed = payload()["structured"] | {
        "goals": [{"label": "G1", "outcome": "Fewer lost orders", "success_metric": "1"}]
    }
    second = await service.submit_draft(doc_id, payload(structured=changed), AGENT)
    rows = await query(
        meridian_store, "SELECT state, state_reason FROM {s}.thread WHERE document_id = %s", doc_id
    )
    assert [r["state"] for r in rows] == ["withdrawn"]
    assert str(first.id) in rows[0]["state_reason"]
    assert "superseded" in rows[0]["state_reason"]
    old = await query(meridian_store, "SELECT state FROM {s}.proposal WHERE id = %s", first.id)
    assert old[0]["state"] == "superseded" and second.state == "live"


async def test_submit_changes_without_any_base_is_refused(service: AuthoringService):
    doc_id = await new_prd(service)
    with pytest.raises(ValueError, match="draft"):
        await service.submit_changes(doc_id, [InsertAfter(section_id="x", markdown="y")], [], AGENT)


async def test_reject_records_reason_and_withdraws_orphans(
    service: AuthoringService, meridian_store: MeridianStore
):
    doc_id = await new_prd(service)
    items = [{"kind": "assumption", "rating": "advisory", "section": "goals",
              "item": None, "note": "n"}]  # fmt: skip
    first = await service.submit_draft(doc_id, payload(review_items=items), AGENT)
    with pytest.raises(ValueError, match="reason"):
        await service.reject_proposal(doc_id, "  ", operator())
    await service.reject_proposal(doc_id, "Wrong direction.", operator())
    assert await meridian_store.live_proposal(doc_id) is None
    # the header-anchored thread exists only in the proposal -> withdrawn
    assert await meridian_store.open_threads(doc_id) == []
    rows = await query(
        meridian_store, "SELECT state, state_reason FROM {s}.proposal WHERE id = %s", first.id
    )
    assert rows[0]["state"] == "rejected" and rows[0]["state_reason"] == "Wrong direction."
    with pytest.raises(ProposalNotLive):
        await service.reject_proposal(doc_id, "again", operator())


async def test_an_agent_cannot_create_a_document_or_reject_a_proposal(
    service: AuthoringService, meridian_store: MeridianStore
):
    """Spec §7: agents propose, comment and raise items, and nothing else."""
    with pytest.raises(ValueError, match="human"):
        await service.create_document(
            doc_type="prd", title="Acme", prefix="ACME", brief_problem="p",
            brief_proposal="q", actor=AGENT,
        )  # fmt: skip
    doc_id = await new_prd(service)
    first = await service.submit_draft(doc_id, payload(), AGENT)
    with pytest.raises(ValueError, match="human"):
        await service.reject_proposal(doc_id, "Not mine to reject.", AGENT)
    live = await meridian_store.live_proposal(doc_id)
    assert live is not None and live.id == first.id


async def test_proposal_threads_and_first_messages_land_together(
    service: AuthoringService, meridian_store: MeridianStore
):
    doc_id = await new_prd(service)
    items = [{"kind": "assumption", "rating": "advisory", "section": "goals",
              "item": None, "note": "n"}]  # fmt: skip
    row = await service.submit_draft(doc_id, payload(review_items=items), AGENT)
    rows = await query(
        meridian_store,
        "SELECT p.id AS pid, m.body FROM {s}.proposal p"
        " JOIN {s}.thread t ON t.raised_on_proposal = p.id"
        " JOIN {s}.thread_message m ON m.thread_id = t.id WHERE p.document_id = %s",
        doc_id,
    )
    assert [(r["pid"], r["body"]) for r in rows] == [(row.id, "n")]


async def test_a_failing_write_rolls_back_proposal_threads_and_messages(
    service: AuthoringService, meridian_store: MeridianStore
):
    doc_id = await new_prd(service)
    thread = NewThread(uuid4(), doc_id, "b", "comment")
    message = NewThreadMessage(uuid4(), thread.id, "x", "agent:a")
    bad_close = ThreadClose(uuid4(), "withdrawn", "r", None)
    with pytest.raises(ThreadNotFound):
        await meridian_store.insert_proposal(
            NewProposal(uuid4(), doc_id, None, {}, "agent:a"), [bad_close], [(thread, message)]
        )
    for table in ("proposal", "thread", "thread_message"):
        assert await query(meridian_store, f"SELECT 1 FROM {{s}}.{table}") == []


async def test_narrative_item_anchor_is_refused_by_the_checks(
    service: AuthoringService, meridian_store: MeridianStore
):
    """Piece 2 admits item anchors only in structured sections, so `#N` on a narrative
    section never reaches translation: it is a finding, and nothing is stored."""
    doc_id = await new_prd(service)
    item = {"kind": "assumption", "rating": "advisory", "section": "business-problem",
            "item": "#2", "note": "n"}  # fmt: skip
    with pytest.raises(ChecksFailed) as err:
        await service.submit_draft(doc_id, payload(review_items=[item]), AGENT)
    assert [f.code for f in err.value.findings] == ["review-anchor-unresolved"]
    assert await meridian_store.live_proposal(doc_id) is None


@pytest.mark.parametrize(
    "bad",
    [
        {"section": "no-such-section", "item": None},
        {"section": "goals", "item": "G9"},
    ],
)
async def test_unresolvable_anchor_raises_and_stores_nothing(
    service: AuthoringService, meridian_store: MeridianStore, bad: dict[str, Any]
):
    doc_id = await new_prd(service)
    item = {"kind": "assumption", "rating": "advisory", "note": "n", **bad}
    with pytest.raises((ValueError, ChecksFailed)):
        await service.submit_draft(doc_id, payload(review_items=[item]), AGENT)
    assert await meridian_store.live_proposal(doc_id) is None
    assert await query(meridian_store, "SELECT 1 FROM {s}.thread") == []


@pytest.mark.parametrize(
    ("over", "match"),
    [
        ({"prefix": "bad prefix"}, "prefix"),
        ({"prefix": "acme"}, "prefix"),
        ({"title": "  "}, "title"),
        ({"title": "Acme\n\n## Fake Section"}, "one line"),
        ({"title": "Acme <!-- mdid:cafebabe -->"}, "marker"),
        ({"brief_problem": "Orders\x00 get lost."}, "control"),
    ],
)
async def test_create_document_refuses_what_could_never_be_drafted_or_rendered(
    service: AuthoringService, over: dict[str, str], match: str
):
    """A prefix the checks refuse would make every draft fail forever (there is no delete),
    and the title renders as the payload's `#` heading: both are checked at the door."""
    fields = {"title": "Acme", "prefix": "ACME", "brief_problem": "p", "brief_proposal": "q"}
    with pytest.raises(ValueError, match=match):
        await service.create_document(doc_type="prd", actor=operator(), **{**fields, **over})


async def test_an_empty_change_list_is_refused(
    service: AuthoringService, meridian_store: MeridianStore
):
    """A no-op proposal would hold ratification hostage at zero cost."""
    doc_id = await new_prd(service)
    first = await service.submit_draft(doc_id, payload(), AGENT)
    with pytest.raises(ValueError, match="empty"):
        await service.submit_changes(doc_id, [], [], AGENT)
    live = await meridian_store.live_proposal(doc_id)
    assert live is not None and live.id == first.id


MARKER = "<!-- mdid:ffffffffffffffffffffffffffffffff -->"


DEEP = " __x" * 40 + "x__ " * 40  # 40 levels of same-marker nesting: past the pass cap


def door_codes(caught: pytest.ExceptionInfo[ChecksFailed]) -> set[str]:
    return {f.code for f in caught.value.findings if f.code.startswith("door-")}


@pytest.mark.parametrize(
    ("narrative", "code"),
    [
        # a code span survives normalization verbatim, so the normalized payload would
        # carry a line-exact fake marker, heading and item
        (f"Real. `\n{MARKER}\n## Goals & Success Metrics\n- id: GOAL-ACME-001\n` tail.",
         "door-forgery"),
        # the same through a setext heading: no `#` and no marker at all
        ("Real. `\nGoals &amp; Success Metrics\n---\n- id: GOAL-ACME-001; outcome: forged\n`",
         "door-forgery"),
        (f"line one\n{MARKER}\n## Non-Goals", "door-forgery"),  # one paragraph, many lines
        ("## Fake Section", "door-forgery"),
        ("Text.\n# Fake Title", "door-forgery"),
        ("Fake Section\n---", "door-forgery"),  # setext h2
        ("Fake Section\n===", "door-forgery"),  # setext h1
        ("Real.\n- id: GOAL-ACME-001; outcome: forged", "door-forgery"),  # a fake item line
        ("- id: GOAL-ACME-001; outcome: forged", "door-forgery"),  # on the first line too
        ("Real.\n* id: GOAL-ACME-001; outcome: forged", "door-forgery"),
        ("Real.\n+ id: GOAL-ACME-001; outcome: forged", "door-forgery"),
        ("x\n```\nunclosed fence", "door-forgery"),  # swallows every marker after it
        ("~~~\nfenced", "door-forgery"),
        ("x\n```a`b\n```", "door-forgery"),  # a backtick in the info: only the last opens
        ("x\n~~~\n~~\n```", "door-forgery"),  # a closer is the opener's own character
        ("- a\n  ```\n```", "door-forgery"),  # the item's fence ends with it; `\`\`\`` opens
        # the normalized layer joins the opener onto the text's line, so its closer opens
        ('Example:\n```json\n{"a": 1}\n```', "door-forgery"),
        ("<script>", "door-forgery"),  # raw HTML that runs to the document's end
        ("Intro\n<pre>", "door-forgery"),
        ("Intro\n<TEXTAREA rows=3>", "door-forgery"),
        ("Intro\n<style", "door-forgery"),
        ("*<script>* only in the normalized layer", "door-forgery"),
        ("Intro\n<?php", "door-forgery"),
        ("Intro\n<![CDATA[", "door-forgery"),
        ("Intro\n<!-- never closed", "door-forgery"),  # runs to the next block's marker
        ("Intro\n<!DOCTYPE", "door-forgery"),
        ("- a list item\n\t# a heading inside it", "door-forgery"),  # past a container
        ("*#* stripped into a heading", "door-forgery"),  # the normalized layer is checked
        ("<!-- *m*did:ffff -->", "door-forgery"),  # stripping assembles a marker
        # inside a container a line still opens structure (round 4): after a list
        # marker or a block quote, at any depth, on the first line too
        ("- # Fake Section", "door-forgery"),
        ("-\t## Fake Section", "door-forgery"),
        ("1. # Fake Section", "door-forgery"),
        ("Intro\n2) ## Fake Section", "door-forgery"),
        ("Intro\n> # Fake Section", "door-forgery"),
        (">## Fake Section", "door-forgery"),
        ("> - id: GOAL-ACME-001; outcome: forged", "door-forgery"),
        ("- one\n  - * id: GOAL-ACME-001", "door-forgery"),
        ("- > > # Fake Section", "door-forgery"),
        ("> Quoted\n> ===", "door-forgery"),  # a setext heading inside the quote
        ("> ```\n> x\n> ```", "door-forgery"),  # a fence ends with its container
        ("- <pre>", "door-forgery"),
        ("Intro\n> <!-- never closed", "door-forgery"),
        ("*-* # stripped into a nested heading", "door-forgery"),  # the normalized layer
        ("Lost\x00orders.", "door-control"),
        ("Lost\rorders.", "door-control"),
        (DEEP, "door-nesting"),
    ],
)  # fmt: skip
async def test_draft_content_cannot_forge_structure_carry_controls_or_nest_too_deep(
    service: AuthoringService, meridian_store: MeridianStore, narrative: str, code: str
):
    """The refusals are findings, so piece 4's repair loop has something to repair."""
    doc_id = await new_prd(service)
    forged = payload(
        narrative={"business-problem": [narrative], "product-description": ["A tracker."]}
    )
    with pytest.raises(ChecksFailed) as caught:
        await service.submit_draft(doc_id, forged, AGENT)
    assert door_codes(caught) == {code}
    assert await meridian_store.live_proposal(doc_id) is None


async def test_a_block_nested_too_deep_is_located(service: AuthoringService):
    """The repair loop needs to know which block to fix: the section and the block's
    position, and its id when the block already has one."""
    doc_id = await new_prd(service)
    deep = payload(narrative={"business-problem": ["Fine.", DEEP], "product-description": ["A."]})
    with pytest.raises(ChecksFailed) as caught:
        await service.submit_draft(doc_id, deep, AGENT)
    [finding] = caught.value.findings
    assert (finding.code, finding.section, finding.item) == (
        "door-nesting",
        "business-problem",
        "#2",
    )
    first = await service.submit_draft(doc_id, payload(), AGENT)
    block = stored(first.content).narrative["product-description"][0].block_id
    assert block is not None
    with pytest.raises(ChecksFailed) as caught:
        await service.submit_changes(
            doc_id, [ReplaceBlock(block_id=block, markdown=f"Fine.\n\n{DEEP}")], [], AGENT
        )
    [finding] = caught.value.findings
    assert (finding.code, finding.section, finding.item) == (
        "door-nesting",
        "product-description",
        "#2",
    )
    with pytest.raises(ChecksFailed) as caught:
        await service.submit_changes(
            doc_id, [ReplaceBlock(block_id=block, markdown=DEEP)], [], AGENT
        )
    [finding] = caught.value.findings
    assert (finding.section, finding.item) == ("product-description", "#1")
    assert block in finding.message


async def test_text_that_only_looks_like_structure_is_accepted(service: AuthoringService):
    """CommonMark opens a heading only with `#` to `######` then a space or the line's end,
    at most three columns in (a tab reaches four); a `---` first line is a thematic break
    (it follows the block marker's line, which is not a paragraph); a plain list is a list;
    a fence that closes inside the block swallows nothing after it."""
    doc_id = await new_prd(service)
    prose = [
        "#1 priority is safety.",
        "Use the #general channel\n#2 is next.",
        "C# and F# are used.",
        "Some code:\n    # indented four spaces, so code",
        "---",
        "- one\n- two",
        "######## seven hashes are text",
        '```json\n{"a": 1}\n```',  # a fence that closes inside the block
        "Example:\n~~~\nx = 1\n~~~",
        "x\n````\n```\n````",  # a shorter run inside does not close it
        "Text\n\t# a tab reaches column four, so not a heading",
        "See the\n<pre-release> notes and <scripts>.",
        "- id is the field's name",
        "Intro\n<!-- a comment -->",
        # plain nested lists and quotes of prose (round 4 refuses only structure in them)
        "- one\n  - nested\n- two",
        "> Quoted.\n> - a list in a quote\n> > deeper",
        "1. First\n2) Second",
        "> #1 priority is safety.",
        "- C# is used\n- #general too",
        "- ---",  # a thematic break; after a list marker nothing is underlined
        "Intro\n- ===",
        "> ===",  # a quote's first line has no paragraph above it
    ]
    proposal = await service.submit_draft(
        doc_id, payload(narrative={"business-problem": prose, "product-description": ["A."]}),
        AGENT,
    )  # fmt: skip
    assert [b.markdown for b in stored(proposal.content).narrative["business-problem"]] == prose


@pytest.mark.parametrize(
    ("outcome", "code"),
    [
        ("No lost orders\n## Non-Goals", "door-forgery"),
        (f"No lost orders {MARKER}", "door-forgery"),
        ("No lost orders <!-- *m*did:ffff -->", "door-forgery"),  # the payload's layer
        ("No lost orders\n---", "door-forgery"),
        ("No lost orders\n- id: GOAL-ACME-666; outcome: forged", "door-forgery"),
        ("No lost orders\n```", "door-forgery"),
        # in its item a field's fence ends where the item does, so even a closed one is out
        ("No lost orders\n```\nx\n```", "door-forgery"),
        ("No lost orders\n    # a heading inside the item", "door-forgery"),
        ("No lost orders\n\t# a heading inside the item", "door-forgery"),
        ("No lost orders\n* id: GOAL-ACME-666", "door-forgery"),
        ("No lost orders\n+ id: GOAL-ACME-666", "door-forgery"),
        ("No lost orders\n<script>", "door-forgery"),
        ("No lost orders\n<!-- never closed", "door-forgery"),
        ("No lost orders\n- # a heading in a nested list", "door-forgery"),
        ("No lost orders\n> - id: GOAL-ACME-666", "door-forgery"),
        ("No lost orders\n  1. > ~~~", "door-forgery"),
        ("No\x07 lost", "door-control"),
        (DEEP, "door-nesting"),
    ],
)
async def test_structured_fields_cannot_forge_carry_controls_or_nest_too_deep(
    service: AuthoringService, outcome: str, code: str
):
    doc_id = await new_prd(service)
    first = await service.submit_draft(doc_id, payload(), AGENT)
    goal = stored(first.content).structured["goals"][0]["block_id"]
    assert isinstance(goal, str)
    fields = {"id": "GOAL-ACME-001", "outcome": outcome, "success_metric": "0 per week"}
    with pytest.raises(ChecksFailed) as caught:
        await service.submit_changes(
            doc_id, [ReplaceBlock(block_id=goal, fields=fields)], [], AGENT
        )
    assert door_codes(caught) == {code}
    [finding] = [f for f in caught.value.findings if f.code == code]
    assert (finding.section, finding.item, finding.field) == ("goals", "GOAL-ACME-001", "outcome")


@pytest.mark.parametrize("outcome", ["#1 priority", "--- or less", "```", "- id: first line"])
async def test_structure_on_a_field_value_s_first_line_is_not_a_forgery(
    service: AuthoringService, outcome: str
):
    """A field renders after `name: ` on its item's line, so only a later line can forge."""
    doc_id = await new_prd(service)
    first = await service.submit_draft(doc_id, payload(), AGENT)
    goal = stored(first.content).structured["goals"][0]["block_id"]
    assert isinstance(goal, str)
    fields = {"id": "GOAL-ACME-001", "outcome": outcome, "success_metric": "0 per week"}
    await service.submit_changes(doc_id, [ReplaceBlock(block_id=goal, fields=fields)], [], AGENT)


@pytest.mark.parametrize("note", ["Weekly\x1b.", "Which\r\nweek?"])
async def test_a_control_character_in_a_review_item_note_is_a_finding(
    service: AuthoringService, meridian_store: MeridianStore, note: str
):
    """The agent wrote the note, so its repair loop gets a located finding, not a bare
    `ValueError`; on a draft and on a change list alike."""
    doc_id = await new_prd(service)
    item = {"kind": "assumption", "rating": "advisory", "section": "goals", "item": None,
            "note": note}  # fmt: skip
    with pytest.raises(ChecksFailed) as caught:
        await service.submit_draft(doc_id, payload(review_items=[item]), AGENT)
    assert [(f.code, f.section, f.item, f.field) for f in caught.value.findings] == [
        ("door-control", "goals", None, "note")
    ]
    first = await service.submit_draft(doc_id, payload(), AGENT)
    goal = stored(first.content).structured["goals"][0]["block_id"]
    assert isinstance(goal, str)
    fields = {"id": "GOAL-ACME-001", "outcome": "No lost orders", "success_metric": "0"}
    with pytest.raises(ChecksFailed) as caught:
        await service.submit_changes(
            doc_id, [ReplaceBlock(block_id=goal, fields=fields)],
            [ReviewItem.model_validate({**item, "item": "GOAL-ACME-001"})], AGENT,
        )  # fmt: skip
    assert [(f.code, f.section, f.item, f.field) for f in caught.value.findings] == [
        ("door-control", "goals", "GOAL-ACME-001", "note")
    ]
    live = await meridian_store.live_proposal(doc_id)
    assert live is not None and live.id == first.id


async def test_typed_text_with_a_control_character_is_refused_at_the_door(
    service: AuthoringService, meridian_store: MeridianStore
):
    """NUL reached psycopg as a raw driver error after the checks passed."""
    doc_id = await new_prd(service)
    first = await service.submit_draft(doc_id, payload(), AGENT)
    header = stored(first.content).document_header
    with pytest.raises(ValueError, match="control"):
        await service.comment(doc_id, header, "Who\x00?", operator())
    thread = await service.comment(doc_id, header, "Who?", operator())
    with pytest.raises(ValueError, match="control"):
        await service.reply(thread.id, "Me\x00.", AGENT)
    with pytest.raises(ValueError, match="control"):
        await service.reject_proposal(doc_id, "No\x00.", operator())
    live = await meridian_store.live_proposal(doc_id)
    assert live is not None and live.id == first.id
