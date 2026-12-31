# Component: document storage (authoring-pipeline piece 3, DEC-0010/0012)

**Status: accepted (2026-11-15, after the owner's adversarial review — 1 critical and 7 major findings, all resolved with the owner).** The design for Meridian's first real
database: documents, revisions, proposals, briefs, and review items as
threads — plus every authoring act as an application service, so that the PRD
assistant (piece 4) and the browser (piece 5) only *call* things that already
work against a real PostgreSQL.

It implements the decisions recorded in
[authoring-pipeline.md](authoring-pipeline.md) (piece 3, all twelve plus the
2026-11-15 additions) and [DEC-0012](../decisions/DEC-0012-block-editing-and-saves.md),
and consumes piece 2's declaration and checks
([document-model-declaration.md](document-model-declaration.md)) unchanged.

Done looks like: with no UI and no agent, a test (or the CLI-less application
layer) can create a PRD from a two-box brief, ingest an agent draft as a
proposal, iterate proposals, save revisions (agent-authored, human-edited or
mixed), decide review items and ratify — producing an
outbox event with the frozen normalized rendering — all against the `meridian`
schema, with FR-1.15 holding throughout: nothing unchecked is ever persisted
as content.

## 1. Placement

- **Schema and migrations**: `meridian.adapters.store` (`meridian-core`), the
  first yoyo migration set, PostgreSQL ≥ 18. Only the `meridian` schema; the
  DEC-0004 schema boundary is untouched.
- **Services**: `meridian.application.authoring` — pure orchestration over a
  store port; no driver import (the "application is driver-free" contract
  holds). The store port joins `meridian.application.ports`.
- **Domain additions**: `meridian.domain.docmodel.content` gains the
  normalized-text layer and per-block provenance; a new
  `meridian.domain.authoring` holds the change-list and proposal/revision
  value objects and the markdown normalizer (pure, stdlib only).
- **No HTTP, no CLI surface, no agent.** Pieces 4/5. The existing
  `meridian_test`-gated integration-test pattern (decision ingestion) is the
  template for the store tests.

## 2. Content: blocks with two layers

A revision's content is one JSON document (the piece-2 shape, extended):

- a **narrative block**: `{block_id, markdown, text, authored_by}` —
  `markdown` as authored (presentation included), `text` the **normalized
  text** frozen at save;
- a **structured item**: `{block_id, authored_by, id?, <declared fields>}`;
  its text fields are markdown-as-authored, and the canonical serialization
  normalizes them the same way;
- a **document header block**: `{block_id}`, minted at document creation,
  immutable, carrying no text (the title's one home is `document.title`,
  rendered as the `#` heading). It exists so a comment can anchor to the
  document as a whole, and maps onto the title heading block later
  (owner ruling, 2026-11-15);
- a **section header block**: `{block_id, section_id}` per declared section,
  minted when the document's content first exists and immutable thereafter
  (the declaration fixes the section set, so a header block can never be
  deleted). It carries **no text** — the title's one home stays the
  declaration; the header block exists so section-level anchors are ordinary
  block anchors, and it maps 1:1 onto a BlockNote heading block later (owner
  ruling, 2026-11-15 review issue 2);
- block ids are minted by Meridian **when content is first stored — at
  proposal creation** (a proposal is stored, so piece-2 §2.5's "minted when
  first stored" lands there), never by the agent (R2), and never change
  (FR-1.4). Ids minted in a proposal survive unchanged into the revision a
  save produces, so a round-2 change list may name blocks a live, unsaved
  proposal introduced, and review items can anchor — and be settled — from
  the moment a proposal exists, before any save. *(Builder-check resolution,
  my call.)*

**One paragraph per narrative block**, by construction: ingestion splits
submitted narrative markdown on blank lines into blocks, and an edit that
introduces a blank line inside an existing block is applied as a split — the
first part keeps the block id (FR-1.4's one-survivor rule).
*(My call.)*

**The normalizer** is one pure, deterministic function, markdown → text,
whose rules are **declared, not coded** (owner ruling, 2026-11-15): the
declaration gains a `normalization:` section selecting, from a closed
vocabulary the code implements, which marker classes are presentation. In v1
and v2: `strip: [emphasis, strong, strikethrough]`; in v3, the current version,
`strip: [emphasis, strong]` (owner ruling, 2026-11-15: striking a requirement
out is a change; to remove it, delete the block) — so **links and inline code
are content** and pass through unchanged, and from v3 strikethrough is too. A config naming an unimplemented rule is
a `DeclarationError`; moving the presentation/content line is a new
declaration version, inheriting the existing versioning semantics (ratified
documents are never re-judged; drafts move at their next save). Whitespace is
collapsed; the block boundary is the paragraph. Every scan is linear in the
block, a block (or structured field value) longer than 10,000 characters is
refused, and normalization iterates to a fixed point, so re-normalizing the
normalized layer never moves it (2026-11-15 adversarial review). Its output is recorded whenever content is stored — in a
proposal at submit (checks, item anchoring and carry-forward comparisons need
it before any save) and *frozen into the revision* at save, like the hash —
so a later normalizer change cannot re-identify old content. A stored
revision is never re-normalized. A draft moves to the latest declaration at
its next save, so when the latest revision was saved under another version
(or there is none yet), the save re-derives every narrative block's text from
its markdown under the new rules before checks, the diff, carry-forward and
the hash, and a superseding proposal's carry-forward re-derives the live
proposal's text the same way; block ids and markdown are kept, and structured
fields are normalized wherever they are read. A diff between two revisions reads each
under its own declaration's rules; a live proposal's diff reads the latest
revision under its own rules and the proposal as its save will freeze it.

**Identity reads the normalized layer.** The `content_hash` is computed over
the canonical content serialization with each block represented by its
normalized `text` (and the structured fields likewise normalized). The
carry-forward rule for item decisions compares normalized text. Consequence,
by design: an emphasis-only change produces a new revision whose content hash
is unchanged — presentation moved, content did not.

**No stored whole-document markdown.** Rendering (section headings, item
layout, `<!-- mdid -->` markers) is deterministic assembly by
`render_markdown(declaration, content)`, derived on demand. The only persisted
rendering is the one frozen in an outbox payload at ratification (§6) — a
publication record, not a second home.

## 3. Schema

The §4 tables this piece creates, amended from ARCHITECTURE's paper sketch
(ARCHITECTURE §4 is rewritten to match in the same change):

- `document`: as sketched **minus the `state` column** (owner ruling,
  2026-11-15 review issue 8): "ratified" is a derived fact — the latest
  ratification covers the latest revision and, for a child, pins the parent's
  latest ratification — computed by a view, never stored. It cannot disagree
  with reality, and a parent's re-ratification makes children stale by
  definition, atomically, with no cross-document flip transaction. (Amended
  by DEC-0016, 2026-11-16: a parent's **save** makes children draft — §6.) Plus
  `brief_problem text`, `brief_proposal text`
  (DEC-0011's two boxes, stored with the document; `CHECK (doc_type <> 'prd'
  OR (brief_problem IS NOT NULL AND brief_proposal IS NOT NULL))` — an FRD is
  instantiated from a feature node, not a brief, so the columns are nullable
  with the requirement scoped to PRDs; the CHECK is a v1 snapshot — the
  authoritative rule is `create_document` reading the declaration's
  `created_from`, so a new brief-created type is a declaration change, not a
  DDL change; `create_document` is PRD-only until piece 6) and
  `created_by text NOT NULL`. `feature_node` was created in
  migration 0001, empty until piece 6; migration 0005 removed it. (DEC-0021,
  2026-11-16: features are items in the PRD's one FRD. The removal of `feature_node`
  and `feature_node_id` was planned in migration 0003 and done in migration 0005, slice 3.) *(Brief nullability
  is my call.)*
- `revision`: `id, document_id, seq (UNIQUE per document), content jsonb,
  content_hash (over the canonical normalized content — FR-1.8 as restated),
  declaration_version int NOT NULL, saved_by text NOT NULL, created_at`,
  with `CHECK (saved_by LIKE 'human:_%')`: **only a human saves** (owner
  ruling, 2026-11-15 review issue 3). Agents produce candidates; humans make
  history — the same line ratify already draws. There is no agent-save act,
  no order to record, and no injected text can talk an agent into keeping
  anything. Revisit trigger: an autonomous flow that genuinely needs agent
  saves adds a recorded-direction reference then, as an addition.
  Append-only; **the `markdown` column of the paper sketch is gone.**
- `proposal` (**amended by DEC-0020, 2026-11-16:** an agent run's output is
  stored as separate suggestions, each accepted — and saved at once — or
  rejected on its own; the whole-proposal states and the one-live index below
  are replaced in migration 0003; prd-frd-journey.md §2): `id, document_id, base_revision_id (NULL for the first draft),
  content jsonb, change_list jsonb (as submitted; NULL for a first draft),
  authored_by, state CHECK (state IN ('live','superseded','rejected','saved')),
  state_reason (required for 'rejected'), saved_revision_id, created_at,
  decided_at` — with a partial unique index enforcing **at most one `live`
  proposal per document** and `CHECK ((state = 'saved') = (saved_revision_id
  IS NOT NULL))` so the two spellings of "saved" cannot disagree. A proposal's content has already passed
  `check_document` (FR-1.15): the submit service refuses findings; repair
  loops are piece 4's job.
- there is **no `block_index` table** (the paper sketch's stored derivative):
  every read — diffs, anchors, rendering — computes from `content`, and a
  stored copy of content's ordering is a cache that can disagree with its
  source. It returns only if a named query needs it.
- `thread`: §4's table amended as banked — `kind` widens to
  `('comment','finding','recommendation','question','assumption','confirmation')`,
  `severity` is the checked set `('blocking','major','advisory')` (required
  for every kind but `comment`, which never carries one), and nullable `anchor_meta jsonb` is added
  (the BlockNote seam, NULL and unread in the MVP). States:
  `open / accepted / rejected / edited / answered / addressed / withdrawn /
  deferred`; every non-open
  state keeps §4's required `state_reason` — typed for `rejected`,
  auto-recorded for the others (`accepted by human:…`, `edited in revision
  N`, `answered in revision N`), so FR-1.6's always-a-reason rule holds
  without extra ceremony *(state set and auto-reasons are my call)*. Threads
  record where they were raised (`raised_on_proposal` or
  `raised_on_revision`) and decided (`decided_on_revision`, a foreign key).
  Every identity column holds an actor with a non-empty id (`human:_%` where
  only a human acts). A thread's `block_id` is immutable —
  the historical anchor is never erased; FR-1.5's "detached" is a *derived*
  reading (the block is absent from the latest revision), not a NULLed
  column. The one move is §5's re-anchor: an open thread follows its deleted
  block's successor (the block newly minted in its section with the same
  normalized content), and an `engine:meridian` message on the thread names
  the old and new block ids, so the historical anchor is still recorded.
  Migration 0014 later removes `major` from the severity set (see §7b).
- `ratification`: **an event log, keyed by its own id** (owner ruling,
  2026-11-15 review issue 1). The paper sketch's `revision_id` primary key is
  replaced by `id uuid PRIMARY KEY`; a revision may be ratified more than
  once over its life (same content re-affirmed against a new parent), and
  "the document is ratified" means "the latest ratification's revision is the
  latest revision" — the gate, not a unique constraint, decides when
  ratifying is legal. Columns beyond §4's: `items_snapshot jsonb NOT NULL`
  (every thread and its state — open, rejected, edited and the rest — banked
  decision 6) and `parent_ratification_id uuid NULL REFERENCES ratification(id)`
  (§6: a child pins the exact parent ratification event it was built
  against).
- `review_request`: a review the agent owes, which ratification waits for
  (owner ruling, 2026-11-15; §6 has the columns and the rule).
- `outbox`: as §4; the payload is §6's frozen rendering.

Deferred to their pieces: `delta_entry`, `work_order*`, `ticket_link`,
`mention`, and any editor-state column (the seam is reserved, not built).

## 4. Proposals, saves, and the change list

- A **first draft** arrives as full content (the one exception, banked
  decision piece-3.1); every later agent round is a **change list** naming
  block ids. The operations, fixed here because piece 4's output schema and
  piece 5's diff both inherit them *(payload shapes are my call)*:
  - `replace {block_id, markdown | fields}` — new text for a narrative
    block, or the whole new field set for a structured item (field-level
    patches are not an op: items are small, and whole-item replacement keeps
    the diff readable);
  - `insert_after {block_id | section_id start, markdown | fields}` — a new
    block, id minted by Meridian;
  - `delete {block_id}`;
  - there is no split or merge op: a `replace` whose markdown has more than one
    paragraph splits the block (the first part keeps the id), and a `replace`
    plus a `delete` merges two (FR-1.4's one-survivor rule).
  A change list applies against the base the proposal names — the current
  revision, or the live proposal it supersedes — so iteration never needs a
  full redraft. Meridian applies the list, keeps existing ids, mints new
  ones, and rejects a list naming an unknown block before anything is
  shown. It also refuses an op that writes a system-populated section (the
  declaration's `populated_by`; an FRD's parent link is Meridian's record, not
  agent content), an op whose markdown is blank (removing a block is
  `delete`), and an empty list (a no-op proposal would hold ratification
  hostage).
- Applying a round produces a **proposal**. Further direction supersedes the
  live proposal (state `superseded`, no reason needed — iterating is not
  rejecting). An explicit rejection records its typed reason.
- A **save** promotes the live proposal to revision `seq+1`. The operator may
  first edit block text on top of the proposal (DEC-0012); those edits ride in
  the same save, with the edited blocks' `authored_by` set to the operator.
  With no proposal in flight, the operator saves pure edits against the
  current revision. **While a proposal is live, the document is locked to
  independent edits** (owner ruling, 2026-11-15): the proposal is the only
  thing in motion, settled by saving it (edits on top allowed), or rejecting
  it — an independent save is refused with that instruction
  (`ProposalPending`). A save therefore names what it saves: the live
  proposal's id, or none for a pure edit; naming a proposal that is not live
  is refused (`ProposalNotLive`), so a save can never attest agent content
  that arrived after its caller last looked. Nothing the
  agent wrote is ever silently discarded, and no rebase machinery exists.
  Only the operator saves (review issue 3): the agent's part ends at the
  proposal.
- Every save re-runs `check_document` on the final content (whoever authored
  it) and refuses findings (**amended by DEC-0020 rule 8, 2026-11-16:** a save
  runs only the save-level checks; the completeness checks run at Ratify —
  prd-frd-journey.md §2); it assigns block ids, freezes normalized text
  (re-derived for untouched blocks when the declaration version changes, §2),
  computes the hash, rebuilds `block_index`, and records the declaration
  version it validated against (a draft re-checks against the latest version
  at its next save; ratified content is never re-checked — piece-2 §3).
- **Door validation** (2026-11-15 adversarial review; narrowed by the
  re-review). Before anything is stored, the services refuse exactly these.
  On the content of a submission or a save they are `ChecksFailed` findings
  (`door-control`, `door-forgery`, `door-nesting`), so the agent's repair
  loop and the operator see them like any other finding; elsewhere they are
  `ValueError`s:
  - a C0 control character other than tab and newline in any text it keeps —
    content and the notes of the review items a submission or `raise_items`
    carries (`door-control`, at the item's section and anchor, field
    `note`), title, briefs, comments, replies, reasons (NUL otherwise
    surfaces as a raw driver error);
  - in text that renders into the markdown, the frozen outbox payload
    included (`door-forgery`): `<!-- mdid:` anywhere, or a line that opens
    CommonMark structure — an ATX heading (`#` to `######` then a space, a
    tab or the line's end, so `#1 priority`, `#general` and `C#` pass), a
    setext underline (a line of only `=` or only `-`), an item line (`-`,
    `*` or `+`, then spaces or tabs, then `id:`), raw HTML that only a
    closing tag ends (`<pre`, `<script`, `<style` or `<textarea`, any case,
    then whitespace, `>` or the line's end; `<?`; `<![CDATA[`: nothing in
    the rendering closes them, so they would swallow the rest of it), an
    HTML comment or declaration (`<!--`, `<!` and a letter) with no `-->` or
    `>` after it in the same text (it would run on through the next block's
    marker), or a code fence (three or more backticks or tildes) that the
    same block does not close. A closer is the opener's character, at least
    as many, and nothing after it, so a fenced example that closes inside its
    block is kept; a backtick line with a backtick after the run is inline
    code, not a fence. A block's lines are read at CommonMark's top level: at
    most three spaces in, and a tab reaches column four, so `\t# x` and a
    four-space indented `# code` line pass on a later line (a block's first
    line never has indentation: `split_paragraphs` strips each paragraph).
    Once a line of the block opens a list item, a block quote or an HTML
    block, a fence's end depends on that container, so from there on any
    fence line is refused and any indentation counts, as it does on a
    field's later lines, which sit inside the item's list item. A narrative
    block's first line starts a line of the rendering, after its marker's
    line, so it may open any of these but a setext underline, which needs a
    paragraph line above it in the same text: on a block's first line `---`
    is a thematic break and is kept. A structured field value and the title
    follow other text on their line, so only their later lines count, and
    there a fence line is refused even when a later line closes it. Lines
    inside a closed fence are still checked. **Inside a container a line
    still opens structure** (round 4, 2026-11-15): what follows any run of
    container prefixes — `>`, or a list marker (`-`, `*`, `+`, `1.`, `1)`)
    with the blank after it, at any spacing — starts a line inside those
    containers, so a heading, an item line, raw HTML, an unclosed HTML
    comment or declaration, or a fence there (`- # h`, `> # h`, `> - id:`,
    `` > ``` ``) counts as line-initial and is refused, at any depth, on a
    block's first line too (a field's first line still follows other text,
    so it stays exempt). The first prefix takes the line's own
    indentation allowance; past it any indentation counts, and any fence line
    is refused (a fence ends with its container), except inside a code fence,
    where it is the code's text. A setext underline counts only after block
    quotes alone (`> ===` under a quoted paragraph): after a list marker it
    starts the item, with nothing above it to underline. Plain nested lists
    and quotes of prose pass. Both layers of a block are
    checked (stripping can assemble a marker or a heading, and the
    normalized layer joins a fence's opener onto the line before it, so
    `Example:` then a fenced block is refused there: its closer would open a
    fence that runs to the end), and every string inside an item, keys
    included, raw and normalized (the payload renders the normalized layer).
    This is the rendering's own structure only: other markdown (lists and
    quotes of prose, emphasis, links, an item line without an `id`) passes,
    and `payload["content"]` stays the layer a consumer parses for structure;
  - markdown nested past the normalizer's 32 strip passes (`door-nesting`,
    "markers nested too deeply", at the block's section and position `#n`,
    naming its block id when it already had one; real prose nests two or
    three deep, and a long run of underscores, which loses a layer per pass,
    is fast-forwarded to the same text instead of costing a pass per four
    characters);
  - a structured value longer than the normalizer's 10,000-character bound;
  - at `create_document`, a prefix the checks would refuse (every draft would
    fail forever) and a title that is blank or more than one line.
- **The declaration freeze test ships here** (owed by piece-2 §3): once this
  piece lands, a merged `v<N>.yaml` is frozen and a change means `v<N+1>.yaml`.

## 5. Review items are threads

- The agent's review items (kinds and ratings from the declaration) and
  review findings and operator comments share the `thread` substrate (FR-1.5,
  FR-1.6), anchored to one block id, carrying where they were raised.
- **How each state is reached** (review issue 5): `accepted`/`rejected` are
  the operator's acts; `edited` happens inside a save that changes the
  anchored block; a `question` whose anchored block a save changes closes as
  `answered` (the same rule, named honestly for questions); a **comment**
  closes as `addressed` when a saved proposal's change list cites it (the
  agent names the comments each change answers; uncited comments stay open),
  or when the operator closes it by hand — so revise rounds read only the
  comments still owed an answer *(the citing mechanism is my call)*;
  `withdrawn` is below; **`deferred` is the operator's recorded lowering**
  (owner ruling, issue 5): a `defer` act with a typed reason takes the item —
  including a blocking one — out of the ratification gate while keeping it
  visible and reopenable. This is the banked "may lower a blocking rating
  only with a recorded reason," given its mechanism.
- **Items die with their proposal** (owner ruling, 2026-11-15 review issue
  4): when a proposal is rejected or superseded, every still-open thread
  anchored to a block that exists *only* in that proposal auto-closes as
  `withdrawn` (auto-reason naming the proposal and its fate), retained in
  history — unless the superseding proposal holds a block with the same
  normalized content, which the thread then follows (the re-anchor rule
  below). Items anchored to surviving blocks — section headers, blocks
  carried from the current revision or into the superseding proposal — stay
  open. The agent may re-raise a withdrawn concern against kept content;
  withdrawal is not rejection, so no counter-response rules attach.
- **Translation at the door** (review issue 2): the agent submits piece-2's
  checked shape — `review_items` anchored by `(section, item)` inside the
  content envelope. The submit service resolves each anchor to a block id
  (an item's id or `#index` → that item's block; no item → the section's
  header block), writes the threads, and **strips `review_items` from the
  stored content**: blocks live in `content`, items live once, as threads.
  Piece 2's contract is untouched.
- Settling an item: **accept** closes it; **reject** closes it with the typed
  reason (and rejecting a `blocking` item is the recorded lowering the owner
  banked); an operator **edit** of the anchored block closes it as `edited`,
  reason auto-recorded as a reference to the saving revision. A `question`
  offers answer-or-reject only. Decisions carry forward while the block's
  normalized text is unchanged; changed text permits a new item; a deleted
  block closes its items into history (banked decisions piece-3.3–5).
- **Re-anchor, not withdraw, when the content survives** (2026-11-15
  adversarial review). Deleting a block and reinserting the same content
  re-mints its id, and withdrawing its items then cleared the ratification
  gate with no human settling them. So when a save or a superseding proposal
  drops a block, each open thread on it moves to the first block, in document
  order, that the new content newly minted (its id is absent from the old
  content) in the dropped block's own section and whose normalized content
  equals the dropped one — the equality carry-forward already uses — and is
  judged there (an operator edit of the successor closes it as `edited`). A
  block that already held the same text ("TBD.") was never deleted and
  reinserted, and one in another section would gate the thread through an
  unrelated part of the document, so neither qualifies (2026-11-15
  re-review). Only a block with no such successor withdraws its threads. The
  move appends an `engine:meridian` message naming the old and new block ids.
  A thread settled meanwhile keeps its anchor and gets no message.
- **A withdrawn item is history, not a document-level issue** (owner ruling,
  2026-11-15). When a block is deleted, or reinserted with changed text, its
  items withdraw and stop gating ratification; the agent does not read them.
  Items belong to blocks, never to the document. The new block is new text,
  and the agent reviews it as new text: it raises an item on a block unless
  that block already carries an item it would repeat, settled or open
  (piece-4 decision 12 owns that review).
- Ratification refuses while a `blocking` **or `major`** item is open (owner
  ruling, 2026-11-15): either leaves the gate only by being closed — `edited`
  (the operator revised its block), `answered` or `accepted`, `rejected`,
  `deferred` (issue 5's recorded lowering) or `withdrawn` (its block is gone,
  above). There is no acknowledgement that lets an open major through.
  `advisory` has no effect (FR-1.6). The gate reads this from the declaration
  the revision was written under, not from a list of its own: an item gates
  unless its rating's `ratification` effect is `none` (declaration v2 and v3 declare
  `major: refuse`; v1's `major: acknowledge` gates like `refuse`, since the
  acknowledgement no longer exists — piece-2 §2.4). Ratification also waits for a pending
  review (§6).

## 6. Lifecycle, ratification and the outbox

**A document is `draft` or `ratified`, and the state is derived, never
stored** (owner rulings, 2026-11-15, review issues 1 and 8): ratified means
the latest ratification covers the latest revision (and, for a child, pins
the parent's latest ratification). Saving a new revision on a ratified
document therefore *is* the flip back to draft — no column to update, nothing
to forget — and the old ratification stays in history, pinned to its
revision; the document goes through the same gate again to re-ratify.
Each ratification is its own row and its own outbox event (FR-5.5's "every
ratification").

**Children pin their parent's ratification.** A child document's ratification
records `parent_ratification_id` (an FRD pins the PRD ratification it claims
goals from; a TDD (technical design document) its FRD's). ~~When a parent re-ratifies, every child
ratified against the older one **flips to `draft`**~~ **Amended by
[DEC-0016](../decisions/DEC-0016-a-parent-save-makes-its-children-draft.md)
(2026-11-16): when a parent saves a new revision**, every child becomes
`draft` at once: a child is ratified only while its ratification covers its
own latest revision, pins the parent's latest ratification, *and* that
parent ratification covers the parent's latest revision. At the parent's
next ratification, each child gets the program checks and a
`parent_changed` review request, and the agent raises
review items on the affected blocks from the parent's diff — loud, never
silent (the FR-1.14f pattern) — and the child must re-ratify against the new parent
([prd-frd-journey.md](prd-frd-journey.md) §7).
Downstream gates keep their one rule, "is it ratified", so staleness blocks
everything automatically. Deliberately blunt; revisit trigger: re-ratifying
an unaffected child starts to grate at scale. The column lands now; the
child mechanics land with piece 6, which creates children. **Except for a
low-level TDD**
([DEC-0022](../decisions/DEC-0022-tdd-levels-and-invalidation-by-cited-item.md),
2026-11-17): a save of its high-level TDD makes it draft only when the save
changes an item it cites.

The gate counts `open` items only: `deferred` is out by its recorded reason.

**No ratification while a review is pending** (owner ruling, 2026-11-15).
The agent's review is a step the gate waits for, recorded in
`review_request`: `id uuid PRIMARY KEY`, `document_id`, `revision_id` (the
revision to review), `reason CHECK (reason IN ('save','rejection'))` (migration
0003 adds `deferral`, `parent_changed` and `requested`: DEC-0019, DEC-0016,
prd-frd-journey.md §3),
`thread_id uuid NULL` (set exactly when the reason is `rejection`),
`requested_at` (default `clock_timestamp()`: the time the row is
written, not the transaction's start), and `completed_at`/`completed_by` —
both NULL or both set, `completed_by LIKE 'engine:_%'`. Rows are written:

- by **every save** — a saved proposal, edits on top of one, or pure edits —
  in the save's transaction, reason `save`, for the new revision. An
  operator-revised block therefore gets the same review as agent text, and a
  new blocking or major item the review raises gates (the old item's
  `edited` closure stands);
- by `reject_item` on a **blocking or major** item, in the same transaction,
  reason `rejection`, naming the thread, for the latest revision: the agent's
  one response to the rejection (piece-4 decision 6) comes from this review.
  Rejecting an `advisory` item writes no row (decision 6: no
  re-examination), and nor does a rejection before the document's first
  save — there is no revision to review yet, and the first save's review
  carries the response.

`complete_review` records completion, once, and only for an `engine:` actor:
Meridian's own code records it after the agent call returns, so the agent
never marks its own work done and the operator never waives it. A review
reads the whole revision, so completing a request also completes, in the
same transaction and under the document lock, every open request of the
document on the same or an earlier revision that was requested no later
than it — a rejection's request on revision 1 is answered by the review of
revision 2, and a request superseded by a later save never leaves the
document unratifiable (2026-11-15 review). A request on a later revision,
or one made while the review ran (a rejection the review never saw), stays
open and needs another review. A request is written under the document
lock and timed then (`clock_timestamp()`), so `requested_at` follows the
order the document's writes commit in. When a review counts as complete,
and the retry when it does not, are piece 4's (authoring-pipeline piece-4
decision 12).

Ratify (FR-1.7, human only, P-5) checks, in order (**amended 2026-11-16:**
"a live proposal" reads "a waiting suggestion" under DEC-0020, and the
completeness checks of DEC-0020 rule 8 join the gate): **refused while a
proposal is live** — pending things are decided before permanent acts, the
same discipline as the edit lock (review issue 4), so the gate only ever
counts items anchored to content the document actually contains; the caller
names the revision it reviewed, and it is the latest — the concurrency check
is by revision id, since the content hash is deliberately non-unique across
emphasis-only revisions; the hash is the attestation record, not the race
token; **no review request of the document is incomplete** ("a review is in
progress"); no open item whose rating, in the revision's declaration, has a
`ratification` effect other than `none` — blocking and major (§5; the refusal
names the counts, "2 major items open", and lists the items); and the stored
hash recomputes.
Then it writes the `ratification` row with
the items snapshot — the store re-reads the threads, share-locked, inside
that transaction and refuses if they no longer match what the gate was
judged on, so the snapshot cannot misstate them, and re-checks the review
requests under the document lock the same way — and appends the outbox event
in the same transaction
(no document-state write exists; the state is derived) — `document_ratified`, `occurred_at` = the ratification time
(FR-5.6). The payload is frozen and drained years later under a contract
defined elsewhere, so it is versioned and carries both forms *(envelope is my
call)*:

```json
{
  "payload_version": 1,
  "markdown": "…normalized rendering, with <!-- mdid --> markers…",
  "content": { "…the canonical normalized content JSON…": "…" },
  "content_hash": "…",
  "declaration_version": 3
}
```

Markdown for Binnacle's text store and embeddings, the content JSON so no
future consumer has to parse markdown back, markers so block identity
survives into the graph. Byte-stable because the payload is immutable;
`payload_version` is the escape hatch a frozen format needs.

## 7. Services (the acts)

In `meridian.application.authoring`, each taking an `Actor` from the one
identity site; `save` and `ratify` require a human actor —
agents propose, comment and raise items, and nothing else:

| Service | Act |
|---|---|
| `create_document` | type + title + prefix + the two-box brief → a document, no revisions |
| `submit_draft` / `submit_changes` | agent content/change-list → the live proposal (checks must pass; supersedes any prior live proposal) |
| `reject_proposal` | typed reason, state `rejected` |
| `save` | the named live proposal + optional operator block-edits, or pure operator edits (no proposal live) → revision `seq+1`, and a §6 review request for it; names its base revision and refuses a mismatch (same shape as ratify's token); a save whose checks fail is refused with the findings shown to whoever saved — the operator sees them exactly as the agent's repair loop does |
| `comment` / `raise_items` | threads anchored to any block — a content block, a section header, or the document header. A comment is a standalone act: it summons nothing, and the agent reads open comments only when the operator later invokes revise or review |
| `accept_item` / `reject_item` / `defer_item` | reject and defer take the typed reason; `edited`/`answered`/`addressed` closes happen inside `save`; rejecting a blocking or major item also requests a review (§6) |
| `ratify(document_id, *, revision_seq, actor, parent_ratification_id=None)` | the §6 gate, snapshot, outbox |
| `complete_review(document_id, request_id, *, actor)` | `engine:` actors only (`ValueError` for a human or an agent); records the §6 review request complete, once, with every open request on the same or an earlier revision requested no later than it (`ReviewAlreadyComplete`; `ReviewRequestNotFound` for no such request on the document) |
| reads | current revision, revision by seq, diff between revisions/proposal (change list + computed), open items, review requests, `render_markdown` |

## 7a. Slice 2 storage (migration 0004)

Migration 0004 adds the `suggestion` table (an agent run's changes, beside the document,
until the operator accepts or rejects them; DEC-0020). It adds `reopened_at`,
`reopened_reason` and `overruled` to the thread, the review-request reasons `deferral` and
`requested` (beside `save` and `rejection`), and makes the message timestamp
`clock_timestamp()`. DEC-0019 sets the item balance; DEC-0020 sets accept-saves-at-once.

## 7a-2. Surprising examples (migration 0061)

Migration 0061 adds `thread.example jsonb` (nullable): the parts of a surprising example (`requirement`, `quote`, `given`, `when`,
`then`, `why`, `proposal`) and `read`, the hashes of the requirement and its criteria at the time it was made. It is written in the
same transaction as its item. See `surprising-examples.md`.

## 7b. Evidence, routing and two ratings (migrations 0014-0016)

- **0014**: each `major` thread becomes `blocking`; the `thread.severity` check is now
  `('blocking','advisory')`.
  The rollback of 0014 cannot turn threads back to `major`; old `items_snapshot` rows keep `major`.
- **0015**: `thread.origin_document_id` (nullable, references `document`): the child document
  that raised the item on this parent document.
- **0016**: the table `evidence_check`, one row per evidence marker per review run:
  `document_id`, `revision_id`, `run_id`, `evidence`, `kind` (`git`, `binnacle`, `sextant`),
  `remote`, `commit_cited`, `path`, `lines`, `record_id`, `commit_checked`, `result`
  (`current`, `verified`, `changed-true`, `finding`), `thread_id` (only for a finding),
  `checked_at`. Indexes: (`document_id`, `checked_at`), (`remote`, `path`). See
  `design-evidence.md`.

## 8. Out of scope

Assistant behaviour and repair loops (piece 4); every HTTP route and page
(piece 5); feature extraction, mentions, cross-document checks (piece 6);
delta/work-order/ticket tables; BlockNote and the editor-state column; the
outbox drainer (lands with the FLEET-0001 Binnacle widening).

## 9. Requirement restatements this design carries

- **FR-1.8**: the storage format is the typed content with block ids; the
  ratification hash is over its canonical normalized serialization; the
  normalized markdown rendering is frozen in the FR-5.5 outbox payload at
  ratification. (Purpose — durable block identity from day one, hash over
  exactly what was approved — kept; the stored-markdown letter replaced.)
- **FR-6.4 / ARCHITECTURE §6**: the operator directs *and may edit block
  text* (DEC-0012); ARCHITECTURE §4 is rewritten to this design's schema.
