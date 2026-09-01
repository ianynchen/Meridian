# Open-Source Collaborative Markdown Editor

**Technical design using Milkdown, ProseMirror, Yjs, Mermaid.js, CodeMirror 6, Uppy, PostgreSQL, and object storage**

**Design focus:** stable block identity, collaborative editing, and persistent threaded comments without paying for Tiptap Comments.

---

## 1. Executive Summary

The proposed editor keeps **Markdown as a portable/interoperable serialization format**, while using **Milkdown + ProseMirror** as the structured in-browser editing model.

Every commentable block receives a stable, opaque identifier:

- heading
- paragraph
- Mermaid diagram
- image
- table
- code block
- blockquote
- attachment

The identifier is stored as a **ProseMirror node attribute** such as `blockId`. Comment threads are stored independently in PostgreSQL and reference that `blockId`.

Multiple independent threads may target the same block:

```text
paragraph blockId=P-002
    ├── thread T-101
    ├── thread T-102
    └── thread T-103
```

The most important architectural decision is:

> The stable ID belongs to the ProseMirror block node. It is **not** maintained as a separate hidden editable node.

When Markdown is serialized, the ID is emitted as a hidden HTML comment immediately before the block:

```markdown
<!-- mdid:019c7a8e-... -->
The checkout service calls inventory synchronously.
```

When Markdown is loaded, that marker is consumed and attached to the following ProseMirror node as `blockId`. The marker does not appear in WYSIWYG edit mode or rendered view mode.

This gives the system durable block identity across:

- paragraph insertions
- paragraph moves
- text edits
- external Markdown round trips
- collaborative editing
- comments and thread lookup

while avoiding reliance on paragraph ordering or text hashes.

---

## 2. Proposed Architecture

```mermaid
flowchart TB
    subgraph Browser["Browser / TypeScript"]
        M["Milkdown / ProseMirror"]
        BI["Stable blockId attributes"]
        Y["Yjs collaborative editing"]
        MC["Mermaid custom node"]
        CM["CodeMirror 6 Mermaid editor"]
        MJ["Mermaid.js renderer"]
        U["Uppy"]
        CUI["Comment indicators + sidebar"]

        M --> BI
        M --> Y
        M --> MC
        MC --> CM
        MC --> MJ
        M --> U
        M --> CUI
    end

    subgraph Backend["Node.js / TypeScript Backend"]
        YS["Yjs collaboration endpoint"]
        CA["Comment-thread REST API"]
        WS["Realtime comment events / WebSocket"]
        N["Markdown import/export + normalization"]
        UA["Attachment upload API"]
    end

    PG[("PostgreSQL\nthreads + metadata")]
    OS[("S3 / MinIO / filesystem\nimages + files")]

    Y <--> YS
    CUI --> CA
    WS --> CUI
    M <--> N
    U --> UA

    CA --> PG
    WS --> PG
    UA --> OS
```

The system deliberately separates three concerns:

1. **Live collaborative document state** — Yjs / ProseMirror
2. **Portable Markdown representation** — `.md` files with hidden block IDs
3. **Discussion state** — PostgreSQL thread/comment records

---

## 3. Component Responsibilities

### 3.1 Milkdown and ProseMirror

Milkdown provides the Markdown-oriented WYSIWYG editor framework. ProseMirror provides the actual structured editable document tree.

A Markdown document is not treated as a flat sequence of lines. It becomes a tree such as:

```text
doc
├── heading     blockId=H-001
├── paragraph   blockId=P-001
├── paragraph   blockId=P-002
├── mermaid     blockId=M-001
└── image       blockId=I-001
```

Each commentable block can be extended with:

```ts
attrs: {
  blockId: string
}
```

This is the correct layer for identity because ProseMirror already models:

- insertion
- deletion
- movement
- split
- merge
- copy/paste
- undo/redo
- collaborative transactions

The Markdown file is merely one serialization of this document model.

---

### 3.2 Yjs Collaborative Editing

Milkdown supports collaborative editing through Yjs.

Yjs should synchronize both:

- block content
- each node's `blockId`

Conceptually:

```mermaid
sequenceDiagram
    participant A as Alice
    participant Y as Yjs Document
    participant B as Bob

    A->>Y: Edit paragraph P-101
    Y-->>B: CRDT update
    B->>Y: Insert new paragraph P-202
    Y-->>A: CRDT update

    Note over A,B: blockId attributes travel with the document nodes
```

This prevents different clients from independently inventing different identities for the same block.

Yjs can also provide:

- remote cursors
- presence/awareness
- collaborative undo/redo
- reconnect synchronization

---

### 3.3 Mermaid.js

Use **Mermaid.js** as the diagram renderer.

The Markdown representation remains ordinary Mermaid:

````markdown
<!-- mdid:M-001 -->
```mermaid
sequenceDiagram
    Checkout->>Inventory: Reserve
```
````

The editor represents that as a custom node:

```ts
{
  type: "mermaid",
  attrs: {
    blockId: "M-001",
    source: "sequenceDiagram..."
  }
}
```

The diagram is rendered to SVG using Mermaid.js.

---

### 3.4 Mermaid Editing with CodeMirror 6

For v1, Mermaid editing should be **source editing with live preview**, not a graphical drag/drop editor.

```mermaid
flowchart LR
    A["Mermaid ProseMirror node"] --> B["CodeMirror 6\nedit source"]
    B --> C["debounced source change"]
    C --> D["Mermaid.js"]
    D --> E["SVG live preview"]
```

Recommended UX:

```text
┌───────────────────────────────────────────────────────────┐
│ Edit Mermaid                                       Done   │
├───────────────────────────┬───────────────────────────────┤
│ sequenceDiagram           │                               │
│ Checkout->>Inventory:     │  Checkout ─────► Inventory   │
│ Reserve                   │                               │
│                           │                               │
└───────────────────────────┴───────────────────────────────┘
       CodeMirror 6                   Mermaid.js
```

A true drag/drop Mermaid editor is a much larger project because Mermaid is fundamentally a text-to-diagram language.

---

### 3.5 Uppy for Images and Attachments

Use **Uppy** for:

- drag/drop
- file picker
- image uploads
- generic file uploads
- upload progress
- retries
- optional resumable upload integration

Suggested upload flow:

```mermaid
flowchart LR
    E["Editor"] --> U["Uppy"]
    U --> API["Node upload API"]
    API --> S3["S3 / MinIO / filesystem"]
    S3 --> URL["asset URL / relative path"]
    URL --> E
```

Images should serialize to ordinary Markdown when possible:

```markdown
![Architecture diagram](./assets/architecture.png)
```

Generic attachments can serialize as links:

```markdown
[Checkout API Specification](./attachments/checkout-api.pdf)
```

The editor can render these as richer UI cards without changing the Markdown representation.

For large files, add `tus` later if resumable uploads are needed.

---

## 4. Stable Block Identity

This is the core of the design.

### 4.1 Why ordering cannot work

Suppose comments are attached to "paragraph 8".

```text
P1
P2
P3
...
P8  ← comment
```

Then somebody inserts four paragraphs above it.

The target is now paragraph 12.

Therefore:

> Position is not identity.

---

### 4.2 Why text hashes cannot work

If the ID is derived from:

```text
SHA256(paragraph text)
```

then a normal edit:

```text
The checkout service calls inventory.
```

to:

```text
The checkout service synchronously calls inventory.
```

changes the identity.

Therefore:

> Content is not identity.

---

### 4.3 Why heading slugs cannot work

A heading such as:

```markdown
## Checkout Architecture
```

might produce:

```text
checkout-architecture
```

But renaming it to:

```markdown
## Checkout and Inventory Architecture
```

would change the identifier.

Therefore:

> Human-readable labels are not stable identity.

---

### 4.4 Use an opaque persistent ID

Each commentable node receives an independent identifier:

```ts
{
  type: "paragraph",
  attrs: {
    blockId: "019c7a8e-6038-7f36-a83f-916ab0e78f95"
  },
  content: [...]
}
```

Suitable formats:

- UUIDv4
- UUIDv7
- ULID

UUIDv7 or ULID can be useful operationally because they are time-sortable, but simple uniqueness is the important property.

---

## 5. Markdown Serialization of Block IDs

### 5.1 Hidden HTML marker

Serialize a block ID immediately before its block:

```markdown
<!-- mdid:019c7a8e-... -->
The checkout service calls inventory synchronously.

<!-- mdid:019c7a9f-... -->
Another paragraph.
```

For Mermaid:

````markdown
<!-- mdid:M-001 -->
```mermaid
sequenceDiagram
    Checkout->>Inventory: Reserve
```
````

For headings:

```markdown
<!-- mdid:H-001 -->
## Checkout Architecture
```

Most Markdown renderers suppress HTML comments visually.

---

### 5.2 The marker is not an independent editor node

Internally:

```text
Markdown
    |
    v
Remark / Milkdown parser
    |
    +-- find <!-- mdid:A -->
    |
    +-- attach A to next commentable node
    |
    v
ProseMirror

paragraph {
    blockId: A
    text: "..."
}
```

On export:

```text
ProseMirror paragraph
    blockId=A
        |
        v
serializer
        |
        v
<!-- mdid:A -->
Paragraph text
```

The editor never exposes the HTML comment to the user.

---

### 5.3 Why deletion does not leave dangling hidden metadata

Because the marker is generated from the node, not edited separately.

Before deletion:

```text
paragraph A
paragraph B
paragraph C
```

Serializes as:

```markdown
<!-- mdid:A -->
Paragraph A

<!-- mdid:B -->
Paragraph B

<!-- mdid:C -->
Paragraph C
```

Delete paragraph B.

The ProseMirror document becomes:

```text
paragraph A
paragraph C
```

The next serialization is:

```markdown
<!-- mdid:A -->
Paragraph A

<!-- mdid:C -->
Paragraph C
```

`mdid:B` cannot remain because there is no longer any node containing `blockId=B`.

---

## 6. Block-ID Lifecycle Rules

### 6.1 Core invariant

> Every commentable node has exactly one globally unique persistent `blockId`.

A normalization plugin should enforce this invariant after:

- insert
- split
- merge
- paste
- import
- collaborative transactions

---

### 6.2 Lifecycle table

| Operation | ID rule | Comment behavior |
|---|---|---|
| Edit text | Keep ID | Threads remain attached |
| Move/reorder block | Keep ID | Threads move with block |
| Insert new block | Generate ID | Starts with no threads |
| Delete block | ID disappears | Threads become detached/hidden |
| Split paragraph | One surviving block keeps old ID; new block gets new ID | Existing threads remain on original block |
| Merge paragraphs | Surviving block keeps ID; removed block loses identity | Removed block threads become detached unless explicitly migrated |
| Copy/paste | Pasted copy gets new ID | Copied content does not inherit original comments |
| External duplicate ID | Keep one, regenerate others | Prevents accidental shared thread targets |
| External block without ID | Generate during normalization | New block becomes commentable |

---

### 6.3 Paragraph split

Before:

```text
A:
The checkout system calls inventory synchronously.
```

After pressing Enter:

```text
A:
The checkout system

B:
calls inventory synchronously.
```

The original ID remains on one logical survivor. The new paragraph receives a new ID.

The normalizer must prevent this:

```text
A
A
```

and turn it into:

```text
A
B
```

---

### 6.4 Copy/paste

Copying:

```text
blockId=A
"Checkout calls Inventory."
```

and pasting it into the same or another document must result in:

```text
blockId=NEW_ID
"Checkout calls Inventory."
```

Otherwise the pasted paragraph would incorrectly inherit the original paragraph's threads.

---

## 7. Collaborative Threaded Comments

### 7.1 Block ID versus thread ID

These are different concepts.

`blockId`:

> Which document block is being discussed?

`threadId`:

> Which discussion is this?

One block may have many threads:

```mermaid
flowchart TD
    P["Paragraph P-002"]
    T1["Thread T-101"]
    T2["Thread T-102"]
    T3["Thread T-103"]

    P --> T1
    P --> T2
    P --> T3
```

This enables separate discussions such as:

```text
Paragraph P-002

💬 Thread 1: "Should this call be asynchronous?"
💬 Thread 2: "The terminology here is unclear."
💬 Thread 3: "Add failure semantics."
```

Resolving one thread does not affect the others.

---

### 7.2 PostgreSQL data model

A basic model:

```sql
CREATE TABLE threads (
    id                UUID PRIMARY KEY,
    document_id       UUID NOT NULL,
    target_block_id   UUID NOT NULL,
    target_block_type TEXT NOT NULL,
    status            TEXT NOT NULL,
    created_by        UUID NOT NULL,
    created_at        TIMESTAMPTZ NOT NULL,
    resolved_at       TIMESTAMPTZ
);

CREATE TABLE comments (
    id          UUID PRIMARY KEY,
    thread_id   UUID NOT NULL REFERENCES threads(id),
    author_id   UUID NOT NULL,
    body        TEXT NOT NULL,
    created_at  TIMESTAMPTZ NOT NULL,
    updated_at  TIMESTAMPTZ
);
```

Important:

```text
target_block_id MUST NOT be unique
```

because many threads may target the same block.

---

### 7.3 Why keep comments out of Yjs

Use:

- **Yjs** for collaborative document editing
- **PostgreSQL** for comments and threads

rather than putting all threads into the Yjs document.

This makes threads easier to:

- query
- authorize
- audit
- search
- expose through REST APIs
- integrate with AI agents or backend services
- retain after content deletion
- resolve/reopen independently

---

### 7.4 Realtime collaborative commenting

The server remains authoritative for thread state.

```mermaid
sequenceDiagram
    participant A as Alice
    participant API as Node API
    participant DB as PostgreSQL
    participant WS as WebSocket
    participant B as Bob

    A->>API: POST /threads/T1/comments
    API->>DB: Persist reply
    DB-->>API: Saved
    API->>WS: Publish comment.created
    WS-->>B: comment.created
    B->>B: Update sidebar/UI
```

Realtime events might include:

```text
thread.created
thread.resolved
thread.reopened
thread.detached
comment.created
comment.updated
comment.deleted
```

---

## 8. Deleted Blocks and Comment Reconciliation

Suppose:

```text
thread T-101 -> block B
thread T-102 -> block B
```

and block B is deleted.

The active ProseMirror/Yjs document no longer contains B.

The system should mark those threads:

```text
status = detached
```

rather than immediately destroying them.

```mermaid
flowchart LR
    B["Block B deleted"] --> D["blockId B disappears"]
    D --> R["Reconciliation"]
    R --> T1["Thread T-101 -> detached"]
    R --> T2["Thread T-102 -> detached"]
    T1 --> H["Hidden from normal document UI"]
    T2 --> H
```

Advantages of retaining detached threads:

- audit/history
- undo/recovery
- debugging
- optional "deleted content discussions" view

The normal document UI should only show active threads whose `target_block_id` still exists.

---

## 9. External Markdown Editing

The hidden-ID approach allows tools such as:

- VS Code
- Vim/Neovim
- shell scripts
- Python programs
- Claude Code
- other AI agents

to edit the Markdown file while preserving block identity, provided the markers survive.

Example:

```markdown
<!-- mdid:P-100 -->
Existing paragraph.

<!-- mdid:P-200 -->
Another paragraph.
```

If an external editor inserts:

```markdown
New paragraph created externally.
```

the importer can normalize it to:

```markdown
<!-- mdid:NEW-ID -->
New paragraph created externally.
```

without changing P-100 or P-200.

---

### 9.1 Normalization rules

On import:

- missing ID -> generate one
- malformed ID -> repair or report
- duplicate ID -> keep one, regenerate others
- orphan `mdid` marker -> remove or report
- externally deleted block and marker -> block disappears
- moved block with marker -> ID moves with block

---

### 9.2 File watcher flow

A filesystem watcher can normalize externally changed Markdown:

```mermaid
flowchart TD
    F["External editor saves .md"] --> W["Filesystem watcher"]
    W --> P["Parse Markdown"]
    P --> V["Validate block IDs"]
    V --> E{"Problems?"}
    E -- No --> N["Notify web clients"]
    E -- Yes --> R["Repair / assign IDs"]
    R --> S["Write normalized Markdown"]
    S --> N
```

Avoid infinite rewrite loops by:

- ignoring self-generated writes
- comparing content hashes
- tracking normalization versions

---

## 10. Persistence and Source of Truth

Three representations coexist:

| Representation | Owns | Notes |
|---|---|---|
| Yjs / ProseMirror | Live collaborative editor state + block IDs | Best representation while users are editing |
| Markdown file | Portable filesystem/interchange representation | Includes hidden `mdid` markers |
| PostgreSQL | Threads, comments, users, resolution state, audit metadata | References `document_id + target_block_id` |
| Object storage | Images and generic files | Referenced from Markdown |

Conceptually:

```mermaid
flowchart TB
    PM["Yjs / ProseMirror\nlive editor state"]
    MD["Markdown\nportable representation"]
    DB[("PostgreSQL\ncomments + metadata")]
    S3[("Object storage\nimages + files")]

    PM <--> MD
    PM --> DB
    MD --> S3
```

If external Markdown editing is a first-class requirement, Markdown import/export should be treated as a controlled synchronization boundary.

Do **not** use:

- paragraph ordering
- content hashes
- text similarity

as primary identity mechanisms.

Those can be optional recovery heuristics only when metadata has been manually destroyed.

---

## 11. Comment UI Model

A document might render like:

```text
## Checkout Architecture                              💬 2

The checkout service calls inventory synchronously.   💬 3

┌─────────────────────────────────────────────────────┐
│                                                     │
│        Checkout ─────► Inventory                    │
│                                                     │
└─────────────────────────────────────────────────────┘
                                                      💬 1
```

Selecting a comment badge opens the sidebar:

```text
┌──────────────────────────────────────────────┐
│ Thread 1                                    │
│                                             │
│ Alice                                       │
│ Should inventory reservation be async?      │
│                                             │
│ Bob                                         │
│ We require immediate stock guarantees.      │
│                                             │
│ [Resolve]                                   │
├──────────────────────────────────────────────┤
│ Thread 2                                    │
│                                             │
│ Alice                                       │
│ This paragraph needs failure semantics.     │
│                                             │
│ [Resolve]                                   │
└──────────────────────────────────────────────┘
```

Each thread is independent even though both target the same `blockId`.

---

## 12. Suggested TypeScript Modules

```text
frontend/
  editor/
    editor.ts
        Milkdown initialization

    block-id-plugin.ts
        ProseMirror blockId attributes
        ID generation
        split / paste / duplicate normalization

    markdown-id-codec.ts
        parse <!-- mdid:... -->
        serialize blockId back to Markdown

    collaboration.ts
        Yjs provider
        awareness / cursors
        reconnect

    comments-plugin.ts
        comment badges
        block selection
        sidebar integration

    mermaid-node.ts
        custom ProseMirror node
        Mermaid renderer

    mermaid-editor.tsx
        CodeMirror 6
        live Mermaid preview

    attachments.ts
        Uppy integration
        image/file insertion

backend/
  collaboration/
    yjs-server.ts

  comments/
    routes.ts
    service.ts
    repository.ts
    events.ts

  documents/
    import.ts
    export.ts
    normalize.ts

  attachments/
    upload.ts

shared/
  ids.ts
  comment-types.ts
  document-events.ts
```

---

## 13. Suggested REST API

A basic API could look like:

```text
GET    /documents/:documentId/threads
POST   /documents/:documentId/threads

GET    /threads/:threadId
POST   /threads/:threadId/comments

PATCH  /threads/:threadId/resolve
PATCH  /threads/:threadId/reopen

PATCH  /comments/:commentId
DELETE /comments/:commentId
```

Example thread creation:

```json
{
  "targetBlockId": "019c7a8e-...",
  "targetBlockType": "paragraph",
  "body": "Should this dependency be asynchronous?"
}
```

---

## 14. Rough Implementation Estimate

Assuming one experienced TypeScript engineer:

| Phase | Scope | Rough effort |
|---|---|---:|
| 1. Document core | Milkdown setup, commentable schema, stable `blockId`, Markdown marker codec, lifecycle tests | 1-2 weeks |
| 2. Collaboration | Yjs sync, presence/cursors, persistence/reconnect | 3-6 days |
| 3. Comments | PostgreSQL schema, REST API, sidebar, multiple threads/block, realtime events | 1-2 weeks |
| 4. Mermaid | Custom node, Mermaid renderer, CodeMirror editing, live preview | 3-5 days |
| 5. Attachments | Uppy, image/file nodes, object storage, drag/drop/paste | 3-5 days |
| 6. Hardening | External Markdown normalization, permissions, recovery, orphan handling, UX/error cases | 1-2 weeks |

Rough totals:

- **Useful prototype:** ~3-4 weeks
- **Good internal production tool:** ~6-8 weeks
- **Polished commercial editor:** additional time for extensive browser, accessibility, offline, permission, undo/redo, and collaboration edge cases

The first thing to build should be the **stable block-ID codec and lifecycle test suite**. If identity is correct, threaded comments become ordinary relational data.

---

## 15. Critical Test Matrix

### Identity

- Insert paragraphs between existing blocks -> existing IDs unchanged
- Move blocks -> ID follows block
- Edit block text -> ID unchanged
- Delete block -> ID disappears
- Undo deletion -> original ID restored if the node is restored
- Split paragraph -> one old ID + one new ID
- Merge paragraphs -> surviving ID remains, removed ID disappears
- Copy/paste -> pasted block receives new ID
- Cross-document paste -> pasted block receives new ID
- Duplicate external marker -> normalize to unique IDs
- Missing external marker -> generate ID

### Comments

- Multiple threads target one paragraph
- Resolving one thread does not affect others
- Deleted block causes associated threads to become detached/hidden
- Undo deletion makes prior threads visible again if the same block ID returns
- Moving a block preserves all threads
- Editing Mermaid source preserves Mermaid block ID
- Replacing an image follows explicit product semantics for whether identity is retained

### Collaboration

- Two users create blocks concurrently -> all IDs unique
- Two users split different blocks concurrently
- Two users comment on same block simultaneously
- Reconnect after network loss
- Collaborative undo restores identity correctly
- Server rejects malformed/unknown target block IDs where appropriate

### External Markdown Editing

- External editor adds paragraphs without markers
- External editor moves blocks with markers
- External editor deletes block and marker
- External editor duplicates marker
- External editor corrupts marker
- Watcher normalization does not create save loops

---

## 16. Key Design Decisions

| Decision | Benefit | Cost / risk |
|---|---|---|
| `blockId` stored on ProseMirror node | Identity follows the actual block lifecycle | Requires custom schema/plugin work |
| HTML comments as Markdown ID wire format | Portable, visually hidden, moves with blocks | Visible in raw Markdown; external tools can alter them |
| Block-level comments | Much simpler and more robust than arbitrary text-range anchors | Cannot comment on a few selected words |
| PostgreSQL thread store | Queryable, auditable, easy authorization/API integration | Requires custom API + realtime events |
| Yjs document collaboration | Mature CRDT synchronization and presence | Persistence/reconnect/concurrency testing required |
| Mermaid source editing | Simple, open source, clean Markdown round trip | Not full graphical drag/drop editing |
| Uppy + object storage | Mature file-upload workflow | Need upload/storage lifecycle handling |
| Markdown remains portable artifact | Works with Git, IDEs, scripts, AI agents | Metadata normalization is required after external edits |

---

## 17. Recommended Baseline

Start with:

```text
Frontend
────────────────────────────────
React + TypeScript
Milkdown
ProseMirror
Yjs
Mermaid.js
CodeMirror 6
Uppy


Backend
────────────────────────────────
Node.js + TypeScript
WebSocket
Yjs provider/server
PostgreSQL
S3 / MinIO


Persistence
────────────────────────────────
Yjs / ProseMirror -> collaborative editing state
Markdown          -> portable serialized document
PostgreSQL        -> threads / replies / audit metadata
Object storage    -> images / attachments
```

The core invariant should be:

> Every commentable ProseMirror node has exactly one globally unique `blockId`.

And the Markdown codec should guarantee:

> Every commentable block serializes exactly one hidden `mdid` marker, and deleting that block removes the marker automatically.

Once that invariant is reliable, comments are straightforward:

```text
(document_id, target_block_id)
          |
          +--> thread 1
          +--> thread 2
          +--> thread 3
```

This is the main reason a Milkdown/ProseMirror solution can implement collaborative block-level comments without buying Tiptap Comments.

---

## 18. Primary Open-Source Components

- Milkdown: https://milkdown.dev/
- Milkdown collaborative editing: https://milkdown.dev/docs/guide/collaborative-editing
- ProseMirror: https://prosemirror.net/
- Yjs: https://docs.yjs.dev/
- Mermaid.js: https://mermaid.js.org/
- CodeMirror 6: https://codemirror.net/
- Uppy: https://uppy.io/
- tus protocol: https://tus.io/
- PostgreSQL: https://www.postgresql.org/
