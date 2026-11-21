# Authoring pipeline: pieces, order, and decisions already taken

**Status: a record, not a design.** The owner decided the points below in the
design session of 2026-11-13. Each belongs to a piece that has not been
designed yet. They are written here so that the piece's design starts from
them and does not reopen them. The surface itself is ruled by
[DEC-0011](../decisions/DEC-0011-authoring-by-direction-in-the-browser.md).

## Pieces, in order

| # | Piece | Design |
|---|---|---|
| 1 | Decision record widening the browser surface | DEC-0011 |
| 2 | Document-model declaration for PRD and FRD | [document-model-declaration.md](document-model-declaration.md) |
| 3 | Storage: documents, revisions, briefs, review items | [document-storage.md](document-storage.md) |
| 4 | PRD assistant | [prd-frd-journey.md](prd-frd-journey.md) (milestone 1) |
| 5 | Browser surface | [prd-frd-journey.md](prd-frd-journey.md) (milestone 1) |
| 6 | Feature extraction and the FRD assistant | [prd-frd-journey.md](prd-frd-journey.md) (milestone 1) |

## Decisions for piece 3 — storage

1. **A revision arrives as a list of changes that name block ids**: replace a
   block's text, insert a block after another, delete a block (a replace with
   several paragraphs splits a block, and the first part keeps the id; a replace
   plus a delete merges two, and one id survives). Meridian applies
   the list. The agent never writes an id; Meridian keeps existing ids and
   assigns new ones. A change naming a block that does not exist is rejected
   before anything is shown. The list is also the diff the operator reviews.
   The first draft is the one exception: the agent writes the whole document
   and Meridian assigns every id.
2. **A block's id never changes, whatever happens to its content** (FR-1.4).
3. **A review item belongs to a document and is anchored to one block id.** It
   records the revision it was raised on and the revision it was decided on.
4. **A decision on an item carries forward to every later revision while that
   block's text is unchanged**, including amendments after ratification.
5. **If the block's text changes**, the earlier decision stays closed, and a
   new item about the new text is allowed. The earlier decision and its reason
   are shown with it. If the block is deleted, the item closes and stays in
   the history.
6. **Ratification records a snapshot** of every item and its state — open,
   rejected, deferred, edited and the rest — beside the content hash (the
   majors acknowledgement it once recorded is gone, owner ruling 2026-11-15).
7. **Every revision records the declaration version** it was written against.
8. ~~**A revision has a state**: proposed, accepted or rejected (DEC-0011).~~
   **Superseded by decision 14 and DEC-0012** (2026-11-15): proposals carry
   state; a revision is an immutable save with no state of its own.
9. **The two-part brief is stored with the document** (DEC-0011).
10. **ARCHITECTURE §4's `thread` table changes with this piece**: it needs the
    item kind and the three severities as a checked set (FR-1.6). §4 is not
    edited before then.
11. **The block model** (2026-11-14): a narrative section is a list of
    narrative blocks, every structured item is a block, and every block
    carries a `block_id` minted by Meridian on first store — the agent never
    writes one ([document-model-declaration.md](document-model-declaration.md)
    §2.5). A revision's markdown is rendered deterministically from the
    content plus the block ids, so the markdown and the structured part can
    never disagree.
12. **Two nullable seams for a later block editor** (OQ-1): `anchor_meta jsonb`
    on `thread`, for an inline text-selection anchor inside a block, and room
    for an editor-state column or side table on `revision` — both NULL and
    unread in the MVP, so adopting BlockNote later needs no table rewrite.
13. **Two-layer blocks** (2026-11-15): each narrative block stores authored
    markdown and a normalized text frozen at save (emphasis and bold
    stripped; links, inline code and, from declaration v3, strikethrough are
    content — to remove text, delete the block; do not strike it out
    (2026-11-15)). The content
    hash, carry-forward comparisons, the Binnacle payload and embeddings read
    the normalized layer; no whole-document markdown is stored (FR-1.8
    restated). The rule set is declared, not coded: the declaration's
    `normalization:` section selects from a closed vocabulary, and moving the
    presentation/content line is a new declaration version (2026-11-15).
    Revisit on BlockNote, or when emphasis first carries meaning.
14. **Amended by DEC-0020 (2026-11-16):** each agent suggestion is accepted
    or rejected on its own, and accepting saves at once; the only unsaved
    state is the operator's own edit. As first recorded:
    **Proposals and saves** (DEC-0012, 2026-11-15): agent output lands as a
    stored proposal (at most one live; superseded by further direction); a
    save — the operator's act alone — makes the immutable next revision.
    While a proposal is live the document is locked to independent edits.
    The operator may edit block text (plain, per block); provenance is per
    block (`authored_by`) plus per revision (`saved_by`, always human).
15. **Lifecycle** (2026-11-15): a document is draft or ratified; any save on a
    ratified document flips it to draft, and re-ratifying is a new
    ratification row and outbox event. A child's ratification pins its
    parent's (`parent_ratification_id`); a parent re-ratification flips
    ratified children to draft, with the agent raising items from the parent
    diff — the mechanics land with piece 6.
16. **Settling items** (2026-11-15): Accept / Reject (typed reason) / Edit
    (closes the anchored item as `edited`, reason auto-recorded) / Defer
    (typed reason; out of the gate, visible, reopenable — the banked lowering
    of a blocking rating, given its mechanism). A `question` offers
    answer-or-reject-or-defer — no Accept; it closes as `answered` when a
    save changes its anchored block. (Amended 2026-11-16: a review also closes an item
    as `answered` when the text now answers it, quoting that text; and a
    blocking or major item may close as `overruled` —
    [prd-frd-journey.md](prd-frd-journey.md) §4, DEC-0019.) Comments close as `addressed` when a
    saved proposal cites them, or by hand. Non-rejection closes carry
    auto-reasons, keeping FR-1.6's always-a-reason rule.

## Decisions for piece 4 — the PRD assistant

1. **Draft first.** The assistant returns a complete draft and does not
   interview the operator beforehand (DEC-0011 ruling 5).
2. **For what the brief does not say, it does one of four things**, each
   visible: recommends, asks, assumes, or asks for confirmation of an
   assumption. Each becomes a review item with a kind and a rating
   ([document-model-declaration.md](document-model-declaration.md) §2.4).
3. **The assistant rates; rules fix the effects.** Some ratings are forced by
   rule. The operator may raise any rating, and may lower a blocking one only
   with a typed reason, which is recorded.
4. **Amended for blocking and major items by
   [DEC-0019](../decisions/DEC-0019-human-and-agent-balance-on-items.md)
   (2026-11-16):** the review judges the reason, may reopen the item once,
   and the operator then accepts the point or overrules; decisions 6 and 7
   below are amended the same way. As first recorded:
   **The operator's rejection is final and takes effect at once.** Every
   rejection needs a typed reason, whatever the rating (FR-1.6). The reason is
   the record of why.
5. **The assistant never raises a rejected item again** while the block's text
   is unchanged. Whether a change to the text is relevant to the item is the
   assistant's judgement and is not checked.
6. **The assistant may respond once to the rejection of a blocking or major
   item**, in the next revision, in one of two ways. It does not re-examine a
   rejected advisory item; that rejection is recorded and nothing more happens.
   The two ways: It follows through: applies the rejection and states what
   changed as a result. Or it raises one conflict item: the rejection now
   contradicts a specific other part of the document or a standing decision in
   the store, both sides are quoted, and the operator picks. It may not answer
   with disagreement that points at nothing.
7. **No second round.** A rejected conflict item stays closed unless the text
   it quoted changes.
8. **A rejection applies to one document.** A rule meant to hold for every
   document is a decision record, which every assistant reads as a standing
   rule.
9. **The assistant stays in its lane** (FR-1.17). It does not write or ask
   about FRD-level detail or about how the product is built. Whether it may
   pass a note forward to the FRD or the TDD (technical design document) is decided in this piece's
   design.
10. **Two response modes** (2026-11-15): a comment may ask for a revision or
    for a review. Revise answers with a proposal (changed text, citing the
    comments it addresses); review answers in the thread — replies and new
    review items, no content change. Storage already supports both; the
    assistant's two verbs and their scoping are this piece's design.
11. **Done:** Tradewind now passes `output_schema` on its claude, codex and
    langchain backends (prd-frd-journey.md §2). As first recorded:
    **Tradewind must support `output_schema` before this piece** (2026-11-14).
    Today only its codex backend passes a schema through; the claude and
    langchain backends raise `Unsupported`. Wiring those two in Tradewind is a
    tracked precondition of the PRD assistant, and the schema Meridian
    generates stays inside the vendors' strict subset
    ([document-model-declaration.md](document-model-declaration.md) §4).
12. **New text gets a fresh review** (2026-11-15, owner ruling on the
    deleted-block question). A withdrawn item never gates and the assistant
    never reads it ([document-storage.md](document-storage.md) §5). The
    assistant reviews every block that has no settled or open item of its own
    and raises what it finds, so a block deleted and reinserted with a small
    change is reviewed again. The gate relies on that review running on new
    blocks before the operator ratifies; how this piece makes sure it runs is
    this piece's design. **Storage enforces the wait** (owner rulings,
    2026-11-15; [document-storage.md](document-storage.md) §6): every save —
    an operator-revised block included — and every rejection of a blocking
    or major item requests a review, and ratification is refused until
    Meridian records each one complete; a new blocking or major item the
    review raises gates like any other. **When a review counts as
    complete**: Meridian calls `complete_review` only when the Tradewind turn
    has status `completed` *and* `end_reason == "end_turn"` *and* its output
    passes `check_document`. Any other outcome — `TurnExecutionFailed` (its
    message, Tradewind's backend message verbatim, is what the operator is
    shown), `max_tokens`, `max_tool_rounds`, `timeout`, `interrupted` —
    leaves the request open; the operator is told why, and the UI offers
    **Retry review**. There is no override. Quota and rate limits are not
    Meridian's concern: they surface as a failed turn like any other.
    **The assistant reviews the latest revision**: completing its request
    completes every open request on that revision or an earlier one that
    was requested no later than it, so the review also carries decision 6's
    one response to each rejection those requests name. A rejection made
    while the review runs keeps its request open for the next review.

## Decisions for piece 5 — the browser surface

1. **A new PRD starts from a title and two boxes**: the problem users face
   today, then what we want to do to solve it.
2. **Plain text inputs only**: brief, comment, reason. No editor (DEC-0011).
3. ~~**Ratifying with open major items** shows the list and asks for one
   acknowledgement of all of them.~~ **Superseded** (owner ruling,
   2026-11-15): an open major item gates like a blocking one and leaves the
   gate only by being closed ([document-storage.md](document-storage.md) §5).
4. **The Ratify button is disabled while the gate would refuse**, with the
   gate's reason shown (a review in progress, the open blocking and major
   items) (owner ruling, 2026-11-15). The server's gate is the enforcement;
   the UI only reflects it.

## Decisions for piece 6 — the FRD assistant

1. **Same mechanics as the PRD assistant**: item kinds, ratings, rejection
   rules.
2. **A different lane** (FR-1.17): one feature's behaviours and how each is
   verified. It does not restate product-wide context and does not ask how the
   feature is built.
3. **The extraction prompt carries the split and merge rules** (2026-11-16,
   [DEC-0014](../decisions/DEC-0014-feature-split-and-merge-rules.md)): split
   when "each feature delivers value independently, or different roles own
   the work"; merge when "the requirements break without each other, complete
   one task together, or fit naturally into one sentence". DEC-0007 stays:
   one FRD for each accepted feature node.
