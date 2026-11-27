"""A made-up declaration shared by the docmodel tests.

Every name in it — the types `saga` and `ballad`, their sections, the shapes
`ritual` and `tally`, the ratings `halt`/`nod`/`note` — exists nowhere else in
the repository. That is what lets the architecture test prove the generators
are generic: whatever they produce for these types, they produced from the
declaration, not from knowledge of the PRD or the FRD.

`fellowships` exercises the duplicate/overlap reference checks (R6);
`origin` is the system-populated record section (R6); `deeds` carries the
dotted id pattern and the covers reference the stem check reads (R5).
"""

SYNTHETIC = """\
version: 7
normalization:
  strip: [strong]
criterion_shapes:
  ritual: [omen, rite]
  tally: [count]
item_kinds:
  hunch: "the agent proposed this"
ratings:
  halt: {ratification: refuse, meaning: "stops ratification"}
  nod: {ratification: acknowledge, meaning: "needs one acknowledgement"}
  note: {ratification: none, meaning: "no effect"}
forced_ratings:
  - {kind: hunch, document_type: saga, section: riddles, field: weight, equals: HEAVY, rating: halt}
document_types:
  saga:
    title: Saga
    parent: null
    created_from: brief
    lane:
      belongs: ["the tale"]
      does_not_belong:
        - {what: "the telling", goes_to: frd}
    sections:
      - {id: preface, title: Preface, part: narrative, role: context, required: true, guidance: "Why the tale is told."}
      - id: heroes
        title: Heroes
        part: structured
        role: material
        required: true
        guidance: "Who acts."
        holds: list
        item:
          id_pattern: "HERO-{prefix}-NNN"
          fields:
            - {name: name, type: text, required: true}
            - {name: epithets, type: text, required: false, many: true}
      - id: deeds
        title: Deeds
        part: structured
        required: false
        guidance: "What was done, and how it is known."
        holds: list
        item:
          id_pattern: "DEED-{prefix}-NNN.N"
          fields:
            - {name: hero, type: ref, to: heroes, required: true, covers: true}
            - {name: proof, type: shape, required: true}
      - id: fellowships
        title: Fellowships
        part: structured
        required: false
        guidance: "Who leads whom."
        holds: list
        item:
          fields:
            - {name: leader, type: ref, to: heroes, required: true}
            - {name: members, type: ref, to: heroes, required: true, many: true}
      - id: riddles
        title: Riddles
        part: structured
        role: gate
        required: false
        guidance: "What is not known."
        holds: table
        item:
          fields:
            - {name: riddle, type: text, required: true}
            - {name: weight, type: tag, values: [HEAVY, LIGHT], required: true}
  ballad:
    title: Ballad
    parent: saga
    created_from: feature-node
    lane: {belongs: ["one deed"], does_not_belong: []}
    sections:
      - id: origin
        title: Origin
        part: structured
        required: true
        populated_by: system
        guidance: "The saga it comes from."
        holds: record
        item:
          fields:
            - {name: hero, type: ref, to: saga.heroes, required: true}
            - {name: place, type: mention, required: false}
      - id: verses
        title: Verses
        part: structured
        required: true
        guidance: "What is sung."
        holds: list
        item:
          id_pattern: "VERSE-{prefix}-NNN"
          fields:
            - {name: line, type: text, required: true}
"""


def _stored(document_type: str, prefix: str, structured: dict, narrative: dict | None = None):  # type: ignore[no-untyped-def]
    """A stored content for graph tests: every item gets `block_id` `blk-<id or name>`."""
    from meridian.domain.authoring import StoredContent
    from meridian.domain.docmodel.content import NarrativeBlock

    return StoredContent(
        document_type=document_type,
        prefix=prefix,
        document_header="h",
        section_headers={},
        narrative={
            s: tuple(
                NarrativeBlock(block_id=b, markdown=t, text=t, authored_by="agent:x")
                for b, t in blocks
            )
            for s, blocks in (narrative or {}).items()
        },
        structured={
            s: tuple(
                {
                    **item,
                    "block_id": f"blk-{item.get('id') or item['name']}",
                    "authored_by": "agent:x",
                }
                for item in items
            )
            for s, items in structured.items()
        },
    )


def tdd_fixture():  # type: ignore[no-untyped-def]
    """A TDD (prefix PRI) with two contracts and one flow that uses an operation."""
    ops = [{"name": "add_failed_cleanups", "input": "i", "output": "o", "errors": "none"}]
    contract = {"kind": "api", "op": "add", "parties": ["COMP-PRI-01"], "description": "d",
                "operations": ops}  # fmt: skip
    return _stored(
        "tdd",
        "PRI",
        {
            "contracts": [
                {"id": "CON-PRI-05", "name": "c5", **contract},
                {"id": "CON-PRI-06", "name": "c6", **contract},
            ],
            "key-flows": [
                {
                    "id": "FLOW-PRI-02",
                    "name": "cleanup",
                    "uses": ["CON-PRI-06.add_failed_cleanups"],
                    "steps": "1. call CON-PRI-06.add_failed_cleanups. 2. stop.",
                },
                {"id": "FLOW-PRI-03", "name": "quiet", "uses": ["CON-PRI-05.x"], "steps": "1."},
            ],
        },
    )


def lltdd_fixture():  # type: ignore[no-untyped-def]
    """A low-level TDD (prefix PRI4) whose items name each other by ref field and by text."""
    return _stored(
        "low-level-tdd",
        "PRI4",
        {
            "contract-details": [
                {"id": "CD-PRI4-02", "name": "cd", "contract": "CON-PRI-05", "detail": "d"}
            ],
            "error-handling": [{"id": "EH-PRI4-17", "name": "eh", "failure": "f", "handling": "h"}],
            "integration-scenarios": [
                {
                    "id": "IS-PRI4-53",
                    "name": "is",
                    "kind": "negative",
                    "given": "g",
                    "input": "i",
                    "expected": "the error of EH-PRI4-17 is shown",
                    "contracts": ["CD-PRI4-02"],
                }
            ],
        },
    )


def content_with_text(text: str):  # type: ignore[no-untyped-def]
    """A TDD with the contract CON-PRI-05 and one Rollout block (`blk-text`) holding `text`."""
    return _stored(
        "tdd",
        "PRI",
        {
            "contracts": [
                {
                    "id": "CON-PRI-05",
                    "name": "c5",
                    "kind": "api",
                    "op": "add",
                    "parties": ["COMP-PRI-01"],
                    "description": "d",
                    "operations": [{"name": "x", "input": "i", "output": "o", "errors": "none"}],
                }
            ]
        },
        {"rollout": [("blk-text", text)]},
    )


#: SYNTHETIC with an `oaths` section whose items hold a `terms` records field (R2).
RECORDS = SYNTHETIC.replace(
    "      - id: riddles\n",
    """\
      - id: oaths
        title: Oaths
        part: structured
        required: false
        guidance: "Who swore what."
        holds: list
        item:
          id_pattern: "OATH-{prefix}-NNN"
          fields:
            - {name: title, type: text, required: true}
            - name: terms
              type: records
              key: name
              required: true
              fields:
                - {name: name, type: text, required: true}
                - {name: price, type: text, required: true}
                - {name: witnesses, type: ref, to: heroes, required: false, many: true}
                - {name: seal, type: tag, values: [WAX, BLOOD], required: false}
      - id: riddles
""",
    1,
)
assert RECORDS != SYNTHETIC

#: One oath with two terms, as a stored item.
OATH = {
    "id": "OATH-AB-001",
    "title": "The bridge oath",
    "terms": [
        {"name": "hold_bridge", "price": "a **life**", "witnesses": ["HERO-AB-001"], "seal": "WAX"},
        {"name": "pay_toll", "price": "one coin", "witnesses": None, "seal": None},
    ],
}
