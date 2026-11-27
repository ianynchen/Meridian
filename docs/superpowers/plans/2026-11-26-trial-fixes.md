# Trial-drive fixes (evidence-routing branch)

Spec: docs/components/design-evidence.md (and its "Built" section). Source of the defects:
the Task 9 trial drive (packages/meridian-core/evals/README.md, the evidence-routing drive section).
Owner rule: gates and state decisions are checked by CODE; the model only where code cannot decide.

## Global Constraints

- Ratings are `blocking` and `advisory` only.
- Every prompt `.md` keeps its frontmatter; `hash:` matches the body; ASD-STE100 style; examples
  from another domain than the PRD-import fixture.
- Migrations: yoyo, the `meridian` set, with rollback steps.
- Tests: never use the `meridian-test-pg` container or any existing container; gate:
  `env -u MERIDIAN_TEST_DSN scripts/check.sh > log 2>&1 && uvx pre-commit run --all-files`.
- No live model runs in tests or the gate.

---

### Task 1: A design phase must write its sections and ask nothing

**Defects:** design 2 (run 8fc0e611) succeeded with no suggestion and raised 4 items; design 1
(run 0fe70919) left CON detail entries and `realizes` empty and raised an item "add the detail in the
next round"; design 1 raised 3 recommendation items "Confirm the choice ...".

**Rule (code):**
- A design-1 output must have exactly one suggestion, and after it the document must have an item
  in every required section of the design-1 set (Design Summary with `realizes` non-empty, Internal
  Structure, Data Model if required by the declaration, Contract Details with one entry for each
  contract the component takes up, Error Handling). Missing → a finding code
  `low-level-design-1-missing — <section>` and the repair loop.
- A design-2 output must have exactly one suggestion, and after it Integration Scenarios, NFR
  Conformance, Risks and Architecture Delta each need an item (use the declaration's required flags
  and `covers_from` where they exist). Missing → `low-level-design-2-missing — <section>`.
- In a design phase, no item may ask the owner: refuse `question` items (already) and any item whose
  kind is a recommendation or whose text asks the owner to confirm/choose. Prefer a structural
  rule: a design phase may raise only items of the kinds the review uses for defects routed to the
  parent (`parent_item` set); every local item is refused. Choose the smallest rule that meets
  "design phases ask nothing" by code, and record it.
- Prompt `low-level-design.md`: say both rules plainly; remove any "next round" wording for design
  phases.

### Task 2: Accept closes an answered question (owner ruling B)

- The owner can Accept a question item that has an owner reply (today Accept is for the calls item
  only; a question gives 400). Accept sets the state `accepted`.
- `_design_phase`: a question counts as open until it is closed (accepted, rejected, deferred,
  answered by a run). An owner reply alone keeps it open.
- The rounds still close a question that they answer by a Design Decision (as today).
- Web: show Accept on a question item after an owner reply. API test + web test.
- RUNBOOK: the owner presses Accept on each answered question when the answer is final.

### Task 2b: The high-level TDD rounds end by code

- Port the low-level phase mechanism to the high-level `design` verb: the agent's calls item marked
  by code (`CALLS_CLASS`), a phase function from document state (rounds while a question is open or
  the calls item is not accepted by the owner; design only after), scope checks per phase (rounds
  write no design section; the design run asks nothing), and `design.md` steps 1, 2 and 6 rewritten.
- Keep the options / chosen-option rules of the high-level design.
- Reuse `_design_phase`, `_calls_item` and `_check_scope`; no new mechanism.

### Task 3: An old-form or unparseable cite is a code finding

- The runbook says a cite the code cannot check is a blocking finding raised by code. Today a cite in
  the old form (`meridian@<commit>:<path>`) or any `[evidence: ...]`-like text that does not parse
  is left out (runner.py ~1340). Raise `evidence-form` (blocking, by code) for it, once per cite,
  with the same no-duplicate rule as other code findings.
- Also detect the old pre-marker cite form used by earlier TDDs (`<repo>@<commit>:<path>` inside the
  text with no `[evidence:` wrapper) only if it is cheap and certain; otherwise record it as a known
  issue.

### Task 3b: A low-level TDD has its own id prefix (owner ruling A)

- At creation, code sets a low-level TDD's prefix to the parent prefix plus the component's number
  (COMP-PRI-04 → `PRI4`), so its ids (`DD-PRI4-02`, `CD-PRI4-01`) never collide with the TDD's or
  another component's. Check the prefix rule/regex accepts it; refs into the parent keep the parent's
  ids. Tests: two low-level TDDs of one TDD get distinct prefixes; a low-level DD id differs from the
  TDD's DD id.

### Task 3c: A question stays in its component's lane (owner ruling)

- Code: at save, a low-level round question that names a component id (`COMP-...`) other than this
  document's component as its source is refused (repair turn says why; routing a parent item is
  still allowed).
- Prompt (low-level-design.md): ask a question only if its answer changes what this component
  builds; for another component's part, ask the contract value (for example a time limit), not its
  internals.
- High-level TDD: a choice left to a low-level design names the component that owns it (prompt
  design.md + the TDD review criterion text); the review raises a finding when it does not.

### Task 4: Docs

- design-evidence.md "Built" section and RUNBOOK for Tasks 1–3; evals README note that these defects
  are fixed.
