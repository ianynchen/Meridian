# Document Storage (Piece 3) Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development
> (recommended) or superpowers:executing-plans to implement this plan task-by-task.
> Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Documents, revisions, proposals, briefs and review items live in PostgreSQL, and
every authoring act — create from a brief, propose, save, settle items, ratify into the
outbox — is an application service tested against a real database.

**Architecture:** Pure domain additions (`meridian.domain.authoring`: the normalizer,
canonical hashing, stored-content envelope, change-list ops) sit under driver-free
application services (`meridian.application.authoring`) that orchestrate through one
`DocumentStore` port; the psycopg adapter (`meridian.adapters.store`) owns the `meridian`
schema, its first yoyo migration set, and the transactional composites. Piece 2's
declaration and checks are consumed unchanged except two meta-key allowances.

**Tech Stack:** Python ≥3.13, pydantic ≥2.9, psycopg[binary,pool] 3.3.5 + yoyo-migrations
9.0.0 (both already `meridian-core` dependencies), pytest with the scratch-schema-per-test
pattern from `tests/integration/conftest.py`. No new dependency.

**Spec:** [docs/components/document-storage.md](../../components/document-storage.md)
(+ [DEC-0012](../../decisions/DEC-0012-block-editing-and-saves.md),
[authoring-pipeline.md](../../components/authoring-pipeline.md) decisions 1–16).
Executors read the spec and this plan.

## Global Constraints

- **Layering**: `adapters → application → domain`; `meridian.domain.authoring` imports
  stdlib + pydantic only; `meridian.application.authoring` imports no driver (the
  import-linter contracts must stay `3 kept, 0 broken`).
- **No new dependency** (GUIDELINES §7). The migration set itself is mandated by the
  approved design (§1), so creating it is not a §7 deviation.
- **FR-1.15 everywhere**: no content with `check_document` findings is ever persisted —
  submit and save refuse with the findings.
- **Saves and ratifications are human acts**: `CHECK (saved_by LIKE 'human:%')`,
  `CHECK (ratified_by LIKE 'human:%')` (spec §3, §6).
- **One home per fact**: no stored whole-document markdown; no stored document state;
  thread anchors immutable; titles render from `document.title`/the declaration.
- **Match existing patterns** (GUIDELINES §13.5): frozen pydantic models as in
  `meridian.domain.docmodel`, scratch-schema integration tests as in
  `tests/integration/conftest.py`, module docstrings that state the contract.
- Every commit passes `MERIDIAN_TEST_DSN=postgresql://localhost/meridian_test bash
  scripts/check.sh python` and `pre-commit run --all-files`. Conventional Commits ending
  `Co-Authored-By: Claude Fable 5 <noreply@anthropic.com>`.
- Work happens on branch `docs/document-storage-design` (PR #24). No CI config changes.
- **D1 (decided):** the owner declined the version bump (2026-11-15); Task 8's version
  step is skipped and `meridian-core` stays 0.2.0.

## Review Focus

1. **A change list whose ops interact** — op 3 names a block op 1 deleted, or inserts
   after a block op 2 split. Ops apply strictly in order against the evolving content;
   an op naming an id that no longer exists is a rejection of the whole list. Task 3.
2. **An operator edit riding a save targets a block the proposal removed** — the save is
   refused naming the block, not applied partially. Task 6.
3. **Emphasis inside a code span, and normalizer idempotence** — `` `*literal*` `` keeps
   its asterisks; `normalize(normalize(x)) == normalize(x)`. Task 1.
4. **A ratify race** — a save lands between the gate read and the write; the adapter's
   transaction re-checks "this revision is still the latest" and refuses. Task 7.
5. **An operator edit touching a domain id** — block edits change text fields only; an
   edit payload carrying `id` is refused (ids are Meridian's, FR-1.4 / spec §2). Task 6.

---

## File structure

| File | Responsibility |
|---|---|
| `packages/meridian-core/src/meridian/domain/authoring/__init__.py` | Re-exports. |
| `…/domain/authoring/normalize.py` | `normalize_markdown`, `split_paragraphs`. |
| `…/domain/authoring/model.py` | `StoredContent`, header blocks, canonical form, `content_hash`, `mint_block_id`. |
| `…/domain/authoring/changes.py` | Change-list ops, `apply_changes`, `build_first_draft`, `diff`. |
| `…/domain/docmodel/content.py` (modify) | `NarrativeBlock` gains `text`, `authored_by`. |
| `…/application/docmodel/checks.py` (modify) | `authored_by` joins `block_id` as an allowed, string-typed meta key. |
| `…/application/authoring/__init__.py` | Re-exports. |
| `…/application/authoring/service.py` | `AuthoringService`: every act. |
| `…/application/authoring/render.py` | `render_markdown`. |
| `…/application/ports.py` (modify) | `DocumentStore` protocol + its row types. |
| `…/adapters/store/__init__.py` (modify) | `MeridianStore` (psycopg async) + `apply_migrations`. |
| `…/adapters/store/migrations/0001-authoring.py` | The schema (spec §3). |
| `packages/meridian-core/tests/unit/test_authoring_{normalize,model,changes}.py` | Task 1–3 tests. |
| `packages/meridian-core/tests/unit/test_authoring_render.py` | Task 7 rendering tests. |
| `packages/meridian-core/tests/integration/conftest.py` (modify) | `meridian_store` scratch-schema fixture. |
| `packages/meridian-core/tests/integration/test_store_{documents,proposals,threads,ratify}.py` | Task 4–7 tests. |
| `packages/meridian-core/tests/unit/test_declaration_freeze.py` | Task 8: merged versions are frozen. |

---

### Task 1: The normalizer and paragraph splitting

**Files:**
- Create: `packages/meridian-core/src/meridian/domain/authoring/{__init__,normalize}.py`
- Modify: `packages/meridian-core/src/meridian/domain/docmodel/model.py` (`Normalization`
  model: `strip: tuple[NormalizationRule, ...]` where
  `NormalizationRule = Literal["emphasis", "strong", "strikethrough"]` — the closed
  vocabulary; `Declaration` gains `normalization: Normalization`),
  `…/domain/docmodel/v1.yaml` (`normalization:\n  strip: [emphasis, strong,
  strikethrough]` — legal: v1 is editable until this piece ships, piece-2 §3) and the
  loader tests (an unknown rule name in the YAML → `DeclarationError` via the Literal)
- Test: `packages/meridian-core/tests/unit/test_authoring_normalize.py`

**Interfaces:**
- Produces:

```python
def normalize_markdown(markdown: str, rules: Normalization) -> str
# The content identity of authored markdown (spec §2), driven by the declaration's
# closed rule vocabulary: code spans (`…`) are kept verbatim; outside them each
# selected rule strips its marker class (strong: ** and __; emphasis: * and _;
# strikethrough: ~~); links ([text](url), bare urls) pass through (minus stripped
# markers inside the text part); whitespace runs collapse to one space; ends
# stripped. Deterministic, idempotent, ASCII-indifferent.
def split_paragraphs(markdown: str) -> list[str]
# Blank-line-separated paragraphs, each stripped; no empty entries. The block
# boundary rule of spec §2.
```

- [ ] **Step 1: Write the failing tests** — the full table, one test each:

```python
@pytest.mark.parametrize(("markdown", "text"), [
    ("the cost is **unbounded** drift", "the cost is unbounded drift"),
    ("a *subtle* _point_", "a subtle point"),
    ("~~gone~~ kept", "gone kept"),
    ("run `uv run *not emphasis*` now", "run `uv run *not emphasis*` now"),
    ("see [the **spec**](https://x.y/spec)", "see [the spec](https://x.y/spec)"),
    ("spaced   out\n\ttext", "spaced out text"),
    ("snake_case_name stays", "snake_case_name stays"),   # _ strips only when paired around words
])
def test_normalize(markdown, text): assert normalize_markdown(markdown) == text

def test_normalize_is_idempotent(): ...   # over every parametrized case
def test_rules_are_selectable():          # strip=[strong] keeps *italics*, drops **bold**
def test_v1_declares_the_rules():         # load_declaration().normalization.strip == ("emphasis", "strong", "strikethrough")
def test_unknown_rule_is_a_declaration_error():  # 'ruthless' in the YAML -> DeclarationError
def test_split_paragraphs():
    assert split_paragraphs("one\n\ntwo\n\n\nthree\n") == ["one", "two", "three"]
    assert split_paragraphs("  \n\n") == []
```

- [ ] **Step 2: Run them** — expected: import error.
- [ ] **Step 3: Implement.** Tokenize on backtick spans first; outside spans strip paired
  emphasis delimiters (regex per delimiter, `~~…~~`, `**…**`, `__…__`, `*…*`, `_…_` with
  non-space inner edges, so a lone underscore in an identifier survives); collapse
  whitespace last.
- [ ] **Step 4: Run tests; run `bash scripts/check.sh python`** — expected: green.
- [ ] **Step 5: Commit** — `feat(core): markdown normalizer and paragraph splitting`.

---

### Task 2: The stored-content envelope and the hash

**Files:**
- Create: `packages/meridian-core/src/meridian/domain/authoring/model.py`
- Modify: `packages/meridian-core/src/meridian/domain/docmodel/content.py` (`NarrativeBlock`
  gains `text: str | None = None` and `authored_by: str | None = None`)
- Modify: `packages/meridian-core/src/meridian/application/docmodel/checks.py` (the allowed
  item meta keys become `{"id", "block_id", "authored_by"}`, both meta values string-typed
  like `block_id` today) and its tests
- Test: `packages/meridian-core/tests/unit/test_authoring_model.py`

**Interfaces:**
- Consumes: `normalize_markdown` (with `declaration.normalization`), `split_paragraphs`
  (Task 1); `DocumentContent`,
  `NarrativeBlock`, `Declaration` (piece 2).
- Produces (frozen pydantic, as the house style):

```python
def mint_block_id() -> str                     # uuid4 hex; the one mint
class StoredContent(BaseModel):
    document_type: str
    prefix: str
    document_header: str                        # block id (spec §2: no text)
    section_headers: Mapping[str, str]          # section id -> header block id
    narrative: Mapping[str, tuple[NarrativeBlock, ...]]   # every block has text + authored_by set
    structured: Mapping[str, tuple[Mapping[str, object], ...]]  # items carry block_id + authored_by
    def as_document_content(self) -> DocumentContent      # the piece-2 view checks read (no headers, no review_items)
    def block_ids(self) -> frozenset[str]                 # headers + blocks + items
def canonical_form(stored: StoredContent) -> dict[str, object]
# the normalized identity: header ids, per block {block_id, text}, per item
# {block_id, id?, <fields normalized>}; authored_by and markdown excluded (provenance
# and presentation are not content). Deterministic key order.
def content_hash(stored: StoredContent) -> str            # sha256 of canonical_form's compact JSON
```

- [ ] **Step 1: Write the failing tests:**

```python
def test_emphasis_only_difference_keeps_the_hash():      # spec §2's designed consequence
def test_authorship_is_not_content():                    # same hash, different authored_by
def test_a_text_change_moves_the_hash():
def test_as_document_content_drops_headers_and_passes_checks():  # check_document(d, view) == []
def test_block_ids_cover_headers_blocks_and_items():
def test_checks_allow_authored_by_and_type_check_it():   # in test_docmodel_checks.py: {"authored_by": 7} -> field-type
```

- [ ] **Step 2: Run** — fail on import. **Step 3: Implement** (checks change included).
- [ ] **Step 4: Gate** — green, contracts kept. **Step 5: Commit** —
  `feat(core): stored content envelope, canonical form and content hash`.

---

### Task 3: The change list

**Files:**
- Create: `packages/meridian-core/src/meridian/domain/authoring/changes.py`
- Test: `packages/meridian-core/tests/unit/test_authoring_changes.py`

**Interfaces:**
- Consumes: Task 2's `StoredContent`, `mint_block_id`; Task 1's functions; piece 2's
  `Declaration`.
- Produces (ops are frozen pydantic with `op: Literal[...]` discriminators; `addresses`
  is the comment-citation hook spec §5 demands):

```python
class ReplaceBlock:  op="replace";      block_id: str; markdown: str | None; fields: Mapping[str, object] | None; addresses: tuple[str, ...] = ()
class InsertAfter:   op="insert_after"; section_id: str; after: str | None; markdown: str | None; fields: Mapping[str, object] | None; addresses: tuple[str, ...] = ()
class DeleteBlock:   op="delete";       block_id: str; addresses: tuple[str, ...] = ()
class SplitBlock:    op="split";        block_id: str; parts: tuple[str, ...]; addresses: tuple[str, ...] = ()   # narrative only; first part keeps the id
class MergeBlocks:   op="merge";        block_ids: tuple[str, ...]; markdown: str; addresses: tuple[str, ...] = ()  # narrative only; first id survives
ChangeOp = ReplaceBlock | InsertAfter | DeleteBlock | SplitBlock | MergeBlocks

class UnknownBlock(ValueError): ...      # names the op index and block id
class IllegalOp(ValueError): ...         # split/merge on structured, replace payload mismatch, header/id targets

def apply_changes(base: StoredContent, changes: Sequence[ChangeOp], author: str,
                  mint: Callable[[], str] = mint_block_id) -> StoredContent
# in order, against the evolving content (Review Focus 1); replaced/inserted blocks
# get authored_by=author and recomputed text; a markdown payload containing blank
# lines on replace/insert is an implicit split (spec §2); header blocks and item ids
# are untouchable (IllegalOp).
def build_first_draft(declaration: Declaration, type_id: str, prefix: str,
                      agent_payload: Mapping[str, object], author: str,
                      mint: Callable[[], str] = mint_block_id) -> tuple[StoredContent, tuple[ReviewItem, ...]]
# the piece-2 agent output (narrative paragraph lists, structured items, review_items)
# becomes a StoredContent with headers and minted ids; review_items come back
# separately — never stored in content (spec §5, translation at the door is Task 5's).
class BlockChange(BaseModel):
    block_id: str; section_id: str
    kind: Literal["added", "removed", "text_changed", "moved"]
def diff(base: StoredContent | None, new: StoredContent) -> tuple[BlockChange, ...]
# computed per block id over the normalized layer, for piece 5's diff view.
```

- [ ] **Step 1: Failing tests** — one per op; order-dependence (delete then replace →
  `UnknownBlock` naming op 2); split keeps first id / merge keeps first id; implicit split
  on a two-paragraph replace; structured split → `IllegalOp`; `fields` containing
  `"block_id"` → `IllegalOp`, while `"id"` is allowed — the agent authors domain ids
  (piece-2 D5; the output schema carries them; only block ids are Meridian's), and a
  structured insert needs one to be checkable (controller ruling 2026-11-15; the
  operator's BlockEdit in Task 6 still forbids both); first draft: ids everywhere, headers minted, items
  returned not embedded, round-trips `check_document` clean; diff reports exactly the
  changed ids.
- [ ] **Step 2: Run** — fail. **Step 3: Implement.** **Step 4: Gate** — green.
- [ ] **Step 5: Commit** — `feat(core): change-list ops, first-draft build and diff`.

---

### Task 4: The schema and the store adapter

**Files:**
- Create: `packages/meridian-core/src/meridian/adapters/store/migrations/0001-authoring.py`
- Modify: `packages/meridian-core/src/meridian/adapters/store/__init__.py`
- Modify: `packages/meridian-core/src/meridian/application/ports.py` (`DocumentStore`
  protocol and its row dataclasses)
- Modify: `packages/meridian-core/tests/integration/conftest.py` (add `meridian_store`)
- Test: `packages/meridian-core/tests/integration/test_store_documents.py`

**Interfaces:**
- Produces, in `meridian.adapters.store`:

```python
class MeridianStore:
    def __init__(self, dsn: str, schema_name: str = "meridian") -> None
    async def apply_migrations(self) -> None        # yoyo, against schema_name
    async def aclose(self) -> None
    # …implements DocumentStore
```

- Produces, in `meridian.application.ports` — `DocumentStore(Protocol)`, async throughout;
  each method is one transaction (the composites carry spec §4–§6's same-transaction
  rules). Row types are frozen dataclasses mirroring spec §3 columns
  (`DocumentRow`, `RevisionRow`, `ProposalRow`, `ThreadRow`, `ThreadMessageRow`,
  `RatificationRow`, and the inputs `NewDocument`, `NewProposal`, `NewRevision`,
  `NewRatification`, `ThreadClose(thread_id, state, reason, decided_on)`);
  `content` travels as the `StoredContent` JSON dict.

```python
async def create_document(row: NewDocument) -> DocumentRow
async def get_document(document_id) -> DocumentRow | None      # incl. derived state (spec §3 view)
async def insert_proposal(p: NewProposal, withdraw_orphans: Sequence[ThreadClose]) -> ProposalRow
#   marks any live proposal superseded + withdraws its orphan threads, same tx (spec §5)
async def reject_proposal(proposal_id, reason, orphan_closes) -> None
async def live_proposal(document_id) -> ProposalRow | None
async def save_revision(r: NewRevision, saved_proposal_id | None, thread_closes: Sequence[ThreadClose]) -> RevisionRow
#   refuses when base is not the latest seq (Review Focus 4's cousin for saves)
async def latest_revision(document_id) -> RevisionRow | None
async def revision(document_id, seq) -> RevisionRow | None
async def insert_threads(threads) / add_message(...) / set_thread_state(thread_id, state, reason, decided_on)
async def open_threads(document_id) -> list[ThreadRow]
async def record_ratification(r: NewRatification, outbox_payload: dict) -> RatificationRow
#   same tx: re-checks the revision is still the latest (Review Focus 4), inserts
#   ratification + outbox row with occurred_at = ratified_at (FR-5.6)
async def ratifications(document_id) -> list[RatificationRow]
```

- [ ] **Step 1: Write the migration** — the spec §3 DDL exactly: `document` (no state,
  nullable briefs + the PRD CHECK as v1 snapshot), `feature_node` (as ARCHITECTURE §4),
  `revision` (+ human-save CHECK), `proposal` (+ one-live partial unique index + the
  saved-state CHECK), `thread` (kinds/severities/states per spec §3, `block_id NOT NULL`,
  `raised_in_proposal`/`raised_on_revision` nullable, `anchor_meta jsonb NULL`),
  `thread_message`, `ratification` (own-id PK, `parent_ratification_id → ratification(id)`,
  human CHECK), `outbox` (as ARCHITECTURE §4), and the `document_state` view
  (`ratified` ⇔ latest ratification covers the latest revision and, when
  `parent_ratification_id` is set, that parent ratification is still its document's
  latest).
- [ ] **Step 2: Fixture** — `meridian_store`: scratch schema `authoring_<hex>` per test,
  `apply_migrations`, drop cascade after (the Binnacle fixture's shape).
- [ ] **Step 3: Failing integration tests** — create/get document (brief CHECK enforced);
  two saves on one base → second refused; agent `saved_by` → refused by CHECK; two live
  proposals → refused by index; a second ratification of the same revision inserts fine
  (review issue 1); the view flips: ratify → `ratified`, save → `draft`, parent re-ratify
  → child `draft` (seed the parent pin by hand); outbox row lands with the ratification
  atomically.
- [ ] **Step 4: Implement adapter.** psycopg async, one pool owned by the caller
  (DEC-0004 rule 4 shape), `sql.Identifier(schema_name)` everywhere.
- [ ] **Step 5: Gate (with `MERIDIAN_TEST_DSN`)** — green. **Step 6: Commit** —
  `feat(store): the meridian schema, its first migration set and the store adapter`.

---

### Task 5: Services — create, propose, reject

**Files:**
- Create: `packages/meridian-core/src/meridian/application/authoring/{__init__,service}.py`
- Test: `packages/meridian-core/tests/integration/test_store_proposals.py`

**Interfaces:**
- Consumes: Tasks 1–4; `check_document`, `load_declaration` (piece 2); `operator()`
  (identity).
- Produces: `class AuthoringService:` `def __init__(self, store: DocumentStore,
  declaration: Declaration)` and

```python
async def create_document(self, *, doc_type: str, title: str, prefix: str,
                          brief_problem: str, brief_proposal: str, actor: Actor) -> DocumentRow
# PRD-only until piece 6 (declaration created_from == "brief" is the authority)
class ChecksFailed(Exception): findings: list[DocFinding]      # FR-1.15's refusal
class ProposalPending(Exception): ...                          # the DEC-0012 lock
async def submit_draft(self, document_id, agent_payload: Mapping, author: Actor) -> ProposalRow
async def submit_changes(self, document_id, changes: Sequence[ChangeOp],
                         review_items: Sequence[ReviewItem], author: Actor) -> ProposalRow
# both: apply/build → check_document on the view → refuse on findings → translate
# review_items to block-anchored threads (item anchors resolve to block ids; a
# section anchor resolves to its header block — spec §5 "translation at the door")
# → insert_proposal, superseding the live one and withdrawing its orphan threads
async def reject_proposal(self, document_id, reason: str, actor: Actor) -> None
```

- [ ] **Step 1: Failing tests** (against the scratch store, fake-free): first draft →
  live proposal whose content has headers, ids, no `review_items`, and threads exist
  anchored to blocks (one section-level item → the header block id); a draft with a
  check finding → `ChecksFailed`, nothing stored; second submit supersedes the first and
  withdraws its orphaned threads (state `withdrawn`, auto-reason) while a thread on a
  carried-over block stays open; forced-rating dodge (ARCH-DETERMINING question rated
  advisory) → `ChecksFailed` (piece 2 already finds it; prove the refusal end to end);
  reject records the typed reason.
- [ ] **Step 2–4: Run / implement / gate.** **Step 5: Commit** —
  `feat(core): authoring services — create, propose, reject`.

---

### Task 6: Services — save, edit, comment, settle items

**Files:**
- Modify: `…/application/authoring/service.py`
- Test: `packages/meridian-core/tests/integration/test_store_threads.py`

**Interfaces:**
- Produces:

```python
class BlockEdit(BaseModel): block_id: str; markdown: str | None; fields: Mapping[str, object] | None
async def save(self, document_id, *, base_seq: int | None, edits: Sequence[BlockEdit] = (),
               actor: Actor) -> RevisionRow
# human-only. With a live proposal: saves it, edits applied on top (an edit naming a
# block absent from the proposal → ValueError naming it, Review Focus 2; an edit
# payload touching "id"/"block_id" → IllegalOp, Review Focus 5). With none: pure
# edits over the current revision; while a proposal is live a pure independent save
# raises ProposalPending (the DEC-0012 lock is in submit/save, not the UI).
# Re-runs check_document; on findings → ChecksFailed shown to the saver.
# Thread closes computed here: edited blocks close their items as edited/answered;
# ops' `addresses` close the cited comments as addressed; auto-reasons name the revision.
async def comment(self, document_id, block_id, body, actor) -> ThreadRow
async def reply(self, thread_id, body, actor) -> ThreadMessageRow
async def accept_item(self, thread_id, actor) -> None            # not for kind=question (spec: no Accept)
async def reject_item(self, thread_id, reason, actor) -> None
async def defer_item(self, thread_id, reason, actor) -> None     # the recorded lowering
async def close_comment(self, thread_id, actor) -> None
```

- [ ] **Step 1: Failing tests**: save of a live proposal with one edit-on-top → mixed
  `authored_by` per block, `saved_by` human, proposal `saved` + pointer consistent;
  pure save while proposal live → `ProposalPending`; edit on a proposal-deleted block →
  refused; edit touching `id` → refused; human edit introducing a duplicate domain id →
  `ChecksFailed`; comment anywhere incl. document header; question item: `accept_item`
  → `ValueError`, save changing its block → `answered`, `defer_item` → out of the open
  set; `addresses` on a saved proposal's op closes the comment as `addressed` with the
  revision in the reason; blank-line edit splits the block, first part keeps the id and
  its still-open items; the saved revision records the declaration version it was
  checked against (the service is constructed with the declaration its caller loaded —
  latest for drafts, per piece-2 §3).
- [ ] **Step 2–4: Run / implement / gate.** **Step 5: Commit** —
  `feat(core): authoring services — save, edit, comment, settle`.

---

### Task 7: Ratify, the outbox payload, rendering and reads

**Files:**
- Create: `…/application/authoring/render.py`
- Modify: `…/application/authoring/service.py`
- Test: `packages/meridian-core/tests/integration/test_store_ratify.py`,
  `packages/meridian-core/tests/unit/test_authoring_render.py`

**Interfaces:**
- Produces:

```python
def render_markdown(declaration: Declaration, title: str, stored: StoredContent,
                    layer: Literal["authored", "normalized"] = "authored") -> str
# the one assembly (spec §2): "<!-- mdid:… -->" then "# <title>"; per section the
# marker + "## <declaration title>"; narrative blocks verbatim (markdown layer),
# structured items as the template's field layout filled in; blank line between
# blocks; ends with one newline. Lives beside the service — not in
# application/docmodel, whose generics audit stays untouched.
class RatificationRefused(Exception): reason: str
async def ratify(self, document_id, *, revision_seq: int, acknowledge_majors: bool, actor: Actor) -> RatificationRow
# human-only; refused while a proposal is live; refused on open blocking items; open
# majors need acknowledge_majors=True (recorded); gate counts open items only
# (deferred is out). Payload (spec §6, frozen): {"payload_version": 1, "markdown":
# render_markdown(... normalized layer ...), "content": canonical_form(stored),
# "content_hash": …, "declaration_version": …}. The payload's markdown renders the
# *normalized* text, never the authored emphasis.
async def document_view(self, document_id) -> …      # document + derived state + latest revision + live proposal + open threads
async def diff_view(self, document_id, *, against_seq: int | None) -> tuple[BlockChange, ...]
```

- [ ] **Step 1: Failing render tests** (unit, synthetic declaration): exact expected
  markdown written out; markers present for every header and block; normalized-vs-
  authored: `render_markdown` has a `layer: Literal["authored","normalized"]` parameter,
  default authored for reading, normalized for the payload.
- [ ] **Step 2: Failing ratify tests** (integration): full happy path writes ratification
  + outbox atomically with `occurred_at == ratified_at` and the exact payload envelope;
  open blocking item → refused; deferred blocking item → allowed; open majors without
  acknowledgement → refused, with → recorded; live proposal → refused; the Review Focus 4
  race (save between gate read and ratify) → refused by the adapter's re-check; ratify →
  save → re-ratify same content: two ratification rows, second pins nothing new,
  `document_state` reads `ratified` again.
- [ ] **Step 3–4: Implement / gate.** **Step 5: Commit** —
  `feat(core): ratification gate, outbox payload and rendering`.

---

### Task 8: The freeze test, and the documents

**Files:**
- Test: `packages/meridian-core/tests/unit/test_declaration_freeze.py`
- Modify: `docs/ARCHITECTURE.md` (§4 rewritten to the spec's schema; §5.1's
  block-reattach sentence updated to the derived-detachment rule), `docs/RUNBOOK.md`
  (a `## Document storage` section: migrations, the scratch-test pattern, the acts, the
  outbox's drain-later contract), `docs/PROJECT.md` (Step 3 → delivered),
  `CHANGELOG.md` + `packages/meridian-core/CHANGELOG.md` (Added),
  `packages/meridian-core/src/meridian/application/__init__.py` (docstring sentence).

- [ ] **Step 1: The freeze test** (owed by piece-2 §3): hash every shipped `v<N>.yaml`
  below the highest version against a recorded constant; changing a frozen file fails
  with "add v<N+1>.yaml instead". With only v1 shipped it asserts the mechanism on v1
  once a v2 exists — encode as: every version < max must match its pinned hash; pin
  v1's hash now so the first v2 freezes it.
- [ ] **Step 2: Write the documents.** ARCHITECTURE §4 becomes the implemented DDL (one
  source: cite the migration file); RUNBOOK commands verified by running them.
- [ ] **Step 3: D1** — only with the owner's approval: `version = "0.3.0"` in
  `packages/meridian-core/pyproject.toml`, `uv lock`, changelog note.
- [ ] **Step 4: Full gate + pre-commit** — green. **Step 5: Commit** —
  `feat(core): declaration freeze test` then `docs: document storage delivered`.

---

## After the last task

- Everything lands on PR #24 (design → this plan → implementation), per the owner's
  single-PR rule. The PR body gains the commit list and the gate results.
- Independent reviews are mandatory before handoff: per-task reviewers during execution
  (subagent-driven) plus a whole-branch spec-compliance review and an adversarial review
  at the end, findings fixed before the owner is asked to merge.
- Out of scope, by spec §8: assistants and repair loops (piece 4 — which also needs the
  Tradewind `output_schema` wiring), HTTP and pages (piece 5), feature extraction,
  mentions and cross-document checks (piece 6), the outbox drainer (FLEET-0001 widening).
