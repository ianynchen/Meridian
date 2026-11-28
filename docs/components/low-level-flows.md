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

- **LF-PRI1-02, cancel.** Refines FLOW-PRI-04 of the TDD. Implements `CON-PRI-02.cancel`. Input:
  `import_id`.
- **Steps:**
  1. ImportService calls `CON-PRI-09.finish_import_run(import_id, cancelled)`. Uses `import_id`.
  2. ImportService cancels the task of `import_id`.
- **Endings:**
  - **cancelled** (success, after step 2). Writes: the row is `cancelled`. Clean-up: the registry
    entry and the upload bytes are dropped. Returns: `cancelled`.
  - **already finished** (error `ImportNotRunning`, after step 1; EH-PRI1-06). Writes: nothing.
    Clean-up: none, the job's own ending did it. Returns: `AlreadyFinished`.
  - **store failed** (error `StoreError`, after step 1; EH-PRI1-09). Writes: nothing. Clean-up: none,
    nothing was taken. Returns: `StoreError`.

On the page:

```mermaid
sequenceDiagram
  participant Route
  participant ImportService
  participant Store
  Route->>ImportService: CON-PRI-02.cancel(import_id)
  ImportService->>Store: 1. CON-PRI-09.finish_import_run(import_id, cancelled)
  alt cancelled
    ImportService->>ImportService: 2. cancel the task
    Note over ImportService: writes: row cancelled<br/>clean-up: registry entry, upload bytes
    ImportService-->>Route: cancelled
  else already finished (ImportNotRunning)
    Note over ImportService: clean-up: none (the job's ending did it)
    ImportService-->>Route: AlreadyFinished
  else store failed (StoreError)
    ImportService-->>Route: StoreError
  end
```

Seed 2 removes the "already finished" ending; seed 4 empties a clean-up. Both are found by §3.3.

## 3. Design

### 3.1 The section (declaration v16)

A new declaration, v16: a copy of v15 with one new section in `low-level-tdd`, after Error
Handling. Documents that pin v15 keep it; new documents use v16 (the existing versioning).

```yaml
- id: flows
  title: Flows
  part: structured
  required: true
  guidance: "Each operation that the component implements, and each internal flow (a job, a
    callback), step by step, with every way it ends. A step that calls another component names its
    operation as <contract id>.<operation name>. Each error that a step can meet has an ending;
    each ending says what it writes, what it cleans up (or why nothing), and what it returns."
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
        key: n
        required: true
        fields:
          - {name: n, type: text, required: true}
          - {name: actor, type: text, required: true}
          - {name: action, type: text, required: true}
          - {name: calls, type: ref, to: tdd.contracts.operations, required: false}
          - {name: uses, type: text, many: true, required: false}
          - {name: gives, type: text, many: true, required: false}
      - name: endings
        type: records
        key: name
        required: true
        fields:
          - {name: name, type: text, required: true}
          - {name: kind, type: tag, values: [success, error, cancel, time-out], required: true}
          - {name: after, type: text, required: true}
          - {name: handles, type: ref, to: error-handling, required: false}
          - {name: writes, type: text, required: true}
          - {name: cleanup, type: text, required: true}
          - {name: returns, type: text, required: true}
```

- `refines` links the flow to the TDD flow that it expands (the owner's "sub flow"). `implements`
  names the operation that the flow is (empty for an internal flow such as the job).
- `inputs`, `uses` and `gives` are lists of value names, so code can check them.
- `after` is the step number after which the ending happens.
- `cleanup` is required: "none" is a valid value only with its reason ("none: nothing was taken").

The declaration's own support decides the exact form: `records` already exists (contract
operations); a `many` text list and a `ref` inside a record are checked against the loader before
the build, and the build reports any form it had to change.

### 3.2 Who writes it

Design 2 of the low-level design (low-level-tdd "Built in slice 4") writes Flows, before the
Integration Scenarios, because the scenarios test the flows' endings. The `low-level-design.md`
prompt gets the section's rules and the example of §2 in a neutral domain (a library loan).

### 3.3 The code checks

New checks of a saved low-level TDD, run as the design-2 checks are, so the design run gets them as
repair findings and fixes them before any review:

| Code | Rule | Catches |
|---|---|---|
| `flow-ending-cleanup` | When one ending of a flow has a clean-up that is not "none", every other ending of it has a clean-up or "none: <reason>". | seed 4 |
| `flow-error-unhandled` | Every Error Handling entry is named by the `handles` of at least one ending (the `covers` rule, applied to `handles`). | seed 2 (its EH entry is then named by no ending) |
| `flow-error-ending` | An ending of kind `error` names its Error Handling entry in `handles`. | an error ending with no handling |
| `flow-value-unknown` | Each name in a step's `uses` is in the flow's `inputs` or in the `gives` of an earlier step. | an output removed (seed 10 type) |
| `flow-step-after` | Each ending's `after` is a step number of the flow. | a broken ending |
| `flow-operation-unimplemented` | Each operation of a TDD contract that this component provides is the `implements` of one flow. | a missing flow |

The existing checks of `ref` fields cover `calls`, `refines` and `implements` (each must exist).

### 3.4 The page

- The Flows section shows each flow as a Mermaid sequence diagram, drawn from the stored record:
  one participant per actor and per called component, one arrow per step (with its number), and
  one `alt` branch per ending with a note for its writes and clean-up. The record's text stays
  below the diagram.
- The web app gets `mermaid` as a dependency (pinned), rendered in the browser.
- "Waiting on you" (MERIDIAN-93) links a flow finding to its flow's diagram.

### 3.5 The review and the completeness pass

- The review reads Flows like any other section. Its quotes can come from a step or an ending.
- The completeness pass's checks 1 and 3 (endings, inputs) are now also done by code. The pass
  stays; it covers what the structure does not (names in prose, errors not listed in Error
  Handling).

## 4. Measure

1. **The seeded test again.** A copy of the trial-6 Import service with its flows written as
   records (by the design-2 run on revision 8, or by script from the prose, then checked), the same
   10 seeds placed in the flows' form, and the code checks run. Target: seeds 2 and 4 found by code,
   every time.
2. **The owner reads 3 flows as diagrams** and says whether each is clearer than the prose of the
   same flow.
3. **A fresh design-2 run** on a low-level TDD writes Flows that pass all the checks, with at most
   one repair turn for the checks.

## 5. Known limits

- Code checks only what the records state. A flow that lists no error ending for an error that is
  also missing from Error Handling passes the checks; the completeness pass and the review stay for
  that.
- Value names are matched as written: `import_id` and `the import id` are different names. The
  prompt asks for code names.
- The TDD's own Key Flows stay as they are (their `steps` are text). Making them structured too is
  a later step, if the owner wants it.
