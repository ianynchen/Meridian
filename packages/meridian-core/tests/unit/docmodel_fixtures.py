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
