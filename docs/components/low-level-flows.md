# Low-level flows (MERIDIAN-94)

Status: design, 2026-11-28.

## 1. Why

Two reasons, one for each reader.

- **The owner reads a flow faster as a diagram.** Owner, 2026-11-28: "a flow chart or sequence
  diagram … The TDD focuses on high level, and the low level TDD expands either as sub flow or sub
  sequence … each box needs to have a contract … It will definitely help human to read."
- **Code can find an omission in a flow; a model often cannot.** A seeded-defect test
  (completeness-pass §6) put 10 defects into the trial-6 Import service low-level TDD. The review
  and the completeness pass together found 8. The two that no product run found in 14 runs are both
  one missing part of one flow:
  - seed 2: the `cancel` steps no longer say what `cancel` does when the commit won the race
    (`finish_import_run` raises `ImportNotRunning`);
  - seed 4: after a failed final write, the done callback no longer releases the lock.

  Today a low-level TDD has no flow section. Its flows are prose inside Contract Details (for
  example the `start` and `cancel` steps of CD-PRI1-01), with the errors in Error Handling. When a
  flow is a record with its steps and its endings, each ending with its clean-up, "this ending has
  no clean-up, and the others have one" is a check that code does every time.

## 2. What it adds

A new structured section of the low-level TDD, **Flows**. Each flow is one operation of the
component (or one internal flow, such as a background job), step by step, with every way it ends.
The page draws each flow as a Mermaid sequence diagram, from the stored data. Code checks the flow.

Example (the trial's `cancel`, written as a flow):

- **LF-PRI1-02, cancel.** Refines FLOW-PRI-04 of the TDD. Implements `CON-PRI-02.cancel`. Inputs:
  `import_id`.
- **Steps:**
  - `s1`: ImportService calls `CON-PRI-09.finish_import_run(import_id, cancelled)`. Uses `import_id`.
  - `s2`: ImportService cancels the task of `import_id`. Reads `task` (from the registry).
- **Endings:**
  - `cancelled` (success, after `s2`). Writes: the row is `cancelled`. Releases: the registry entry,
    the upload bytes. Returns: `cancelled`.
  - `already_finished` (error `ImportNotRunning`, after `s1`; EH-PRI1-06). Writes: nothing.
    Releases: nothing; reason: the job's own ending released them. Returns: `AlreadyFinished`.
  - `store_failed` (error `StoreError`, after `s1`; EH-PRI1-09). Writes: nothing. Releases: nothing;
    reason: nothing was taken. Returns: `StoreError`.

On the page:

```mermaid
sequenceDiagram
  participant Route
  participant ImportService
  participant Store
  Route->>ImportService: CON-PRI-02.cancel(import_id)
  ImportService->>Store: s1 CON-PRI-09.finish_import_run(import_id, cancelled)
  break already_finished (ImportNotRunning)
    ImportService-->>Route: AlreadyFinished
  end
  break store_failed (StoreError)
    ImportService-->>Route: StoreError
  end
  ImportService->>ImportService: s2 cancel the task
  Note over ImportService: cancelled: writes row cancelled; releases registry entry, upload bytes
  ImportService-->>Route: cancelled
```

Seed 2 removes the `already_finished` ending; seed 4 removes a release. Both are found by §3.3.

## 3. Design

### 3.1 The section (declaration v16)

A new declaration, v16: a copy of v15 with one new section in `low-level-tdd`, after Error
Handling, and one new optional field on Error Handling items.

```yaml
- id: flows
  title: Flows
  part: structured
  required: true
  guidance: "Each operation that the component implements, and each internal flow (a job, a
    callback), step by step, with every way it ends. A step that calls another component names its
    operation as <contract id>.<operation name>. Each error that a step can meet has an ending;
    each ending says what it writes, what it releases of what the steps took (or why nothing), and
    what it returns. Use code names for values and resources."
  holds: list
  item:
    id_pattern: "LF-{prefix}-NN"
    fields:
      - {name: name, type: text, required: true}
      - {name: refines, type: ref, to: tdd.key-flows, required: false}
      - {name: implements, type: ref, to: tdd.contracts.operations, required: false}
      - {name: inputs, type: text, many: true, required: true}
      - name: steps
        type: records
        key: step            # s1, s2, ... (a record key is in code form)
        required: true
        fields:
          - {name: step, type: text, required: true}
          - {name: actor, type: text, required: true}
          - {name: action, type: text, required: true}
          - {name: calls, type: ref, to: tdd.contracts.operations, required: false}
          - {name: uses, type: text, many: true, required: false}
          - {name: reads, type: text, many: true, required: false}   # values from own state
          - {name: gives, type: text, many: true, required: false}
          - {name: takes, type: text, many: true, required: false}   # resources held: a lock, a row, bytes
      - name: endings
        type: records
        key: name             # already_finished, store_failed, ...
        required: true
        fields:
          - {name: name, type: text, required: true}
          - {name: kind, type: tag, values: [success, error, cancel, time-out], required: true}
          - {name: after, type: text, required: true}
          - {name: handles, type: ref, to: error-handling, required: false}
          - {name: writes, type: text, required: true}
          - {name: releases, type: text, many: true, required: false}
          - {name: keeps, type: text, required: false}   # why a taken resource is not released here
          - {name: returns, type: text, required: true}
# Error Handling items get one optional field:
      - {name: outside_flows, type: text, required: false}   # why no flow ending handles it
```

- `refines` links the flow to the TDD flow that it expands (the owner's "sub flow"). `implements`
  names the operation that the flow is (empty for an internal flow such as the job).
- `inputs`, `uses`, `reads` and `gives` are lists of value names; `takes` and `releases` are lists
  of resource names. So code can check them.
- The forms are supported (the review checked them): a `ref` in a record sub-field, `many` on a text
  sub-field, and a `tdd.contracts.operations` ref (Contract Details already uses one).
- **Pinning:** a draft moves to the latest declaration at its next revision
  (document-model-declaration). A low-level TDD that is new gets Flows in design 1. One that was
  drafted before v16 gets a Ratify finding for the missing section; its owner adds Flows by a revise
  request or by hand (§5).

### 3.2 Who writes it

**Design 1** of the low-level design writes Flows, with the sections that it depends on (Contract
Details and Error Handling are design-1 sections). `flows` is added to the design-1 section lists
of the runner (`_VERB_SECTIONS["low-level-design-1"]`, `_PHASE_SECTIONS`) and to the phase table of
design-evidence. The `low-level-design.md` prompt gets the section's rules and an example in a
neutral domain (a library loan).

### 3.3 The code checks

Two kinds, as the existing checks of contracts and flows are split (design-review-loop §6): a form
check refuses every save that breaks it, as `op-ref-unknown` does; a coverage check never refuses a
save, as `contract-op-unused` never refuses the owner's own edit.

**Form checks of one flow** (in `check_document`, on every save):

| Code | Rule | Catches |
|---|---|---|
| `flow-release-missing` | For each ending, every resource in the `takes` of the steps up to its `after` is in its `releases`, or its `keeps` says why it is kept. | seed 4 (the lock taken, not released on one ending) |
| `flow-error-ending` | An ending of kind `error` names its Error Handling entry in `handles`. | an error ending with no handling |
| `flow-value-unknown` | Each name in a step's `uses` is in the flow's `inputs`, in its own `reads`, or in the `gives` of an earlier step. | an output removed (seed 10 type) |
| `flow-step-after` | Each ending's `after` is a step of the flow. | a broken ending |

**Coverage checks of the document** (phase-missing checks of design 1, and Ratify-gate codes in
`COMPLETENESS_CODES`, as `ref-uncovered` is; not save checks, so the design-1 save that has Error
Handling but no flows yet is not refused):

| Code | Rule | Catches |
|---|---|---|
| `flow-error-unhandled` | Every Error Handling entry is named by the `handles` of at least one ending, or has `outside_flows` with its reason (the settled `contract-op-unused` pattern). | seed 2 (its EH entry is then named by no ending) |
| `flow-implements-unknown` | Each `implements` is an operation in the `operations` of one of this document's Contract Details. | a flow of an operation the component does not detail |

`covers` cannot be declared on a record sub-field (model.py), so `flow-error-unhandled` is its own
check code. The `ref` form of `calls`, `refines` and `implements` is checked at save; their
existence in the parent is checked by `check_against_parent`, which reaches record sub-fields.

**Coherence groups:** each flow joins the contract-detail group of its `implements` and the
error-handling group of each `handles`, so a fix to one of them asks for the others.

### 3.4 The page

- The Flows section shows each flow as a Mermaid sequence diagram, drawn from the stored record:
  one participant per actor and per called component, one arrow per step (with its key), each
  non-success ending as a `break` block at its `after` step, and a note for the success ending's
  writes and releases. The record table stays below the diagram as its text alternative.
- `mermaid` is a new, pinned dependency of the web app, loaded with `await import("mermaid")` in
  `useEffect` (a lazy chunk; the page is prerendered on the server), with `securityLevel:
  "strict"`. Labels come from model text, so they are escaped; when Mermaid cannot parse a diagram,
  the page shows the record table only. The SVG gets `role="img"` and an `aria-label` (the flow's
  id and name).
- "Waiting on you" (MERIDIAN-93) links a flow finding to its flow's diagram.

### 3.5 The review and the completeness pass

- The review reads Flows like any other section. Its quotes can come from a step or an ending.
- The completeness pass's checks 1 and 3 (endings, inputs) are now also done by code. The pass
  stays; it covers what the structure does not (names in prose, errors not listed in Error
  Handling).

## 4. Measure

1. **The seeded test again.** The trial-6 Import service's operations written as Flows records
   (by a design-1 run on a copy, then checked to be correct by a reviewer), then seeds 2 and 4 placed
   in that form (remove the `already_finished` ending; remove the lock from one ending's
   `releases`), and the code checks run. Target: both found by code, every time.
2. **The owner reads 3 flows as diagrams** and says whether each is clearer than the prose of the
   same flow.
3. **A fresh design-1 run** on a low-level TDD writes Flows that pass all the checks, with at most
   one repair turn for the checks.

## 5. Known limits

- Code checks only what the records state. A flow that lists no error ending for an error that is
  also missing from Error Handling passes the checks; the completeness pass and the review stay for
  that.
- A low-level TDD drafted before v16 gets a Ratify finding for the missing Flows section; its
  owner adds them by a revise request or by hand. Only trial documents are in that state today.
- "Each provided operation has a flow" is not checked: a contract's `parties` holds the provider
  and the callers together, so code cannot tell which operations this component provides. A
  provider field on contracts would be a new owner decision.
- Value names are matched as written: `import_id` and `the import id` are different names. The
  prompt asks for code names.
- The TDD's own Key Flows stay as they are (their `steps` are text). Making them structured too is
  a later step, if the owner wants it.
