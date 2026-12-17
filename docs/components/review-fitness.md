# The review judges fitness

Status: spec, 2026-11-23. One design review done; owner rulings in §7. Slice 3c is built
(2026-11-25). It replaces §4 of
`review-quality.md`. §1 and §2 of that spec are built (slice 2). Its §3 (the FRD drafting
rules) is slice 3a for its prompt rules; the declaration changes of §3 (the AC guidance, the
FRD lane line and the classes) move to slice 3b here.

## Why

Today every review (PRD, FRD, TDD) judges text. Its one job is "a problem in the text:
something ambiguous, two statements in conflict, or something missing", and its classes are
`ambiguous`, `conflict` and `missing`. On the ratified FRD a7ec1152 the review found the planted
text conflict in 3 of 3 runs, and none of the five substance defects
(`packages/meridian-core/evals/README.md`, baseline). The TDD review also checks Binnacle
decisions and the code; both are consistency checks. No review asks whether the document is
good for its job.

## The rule

**The owner's input is given; the review judges what is built on it.**

| Type | Given (never questioned) | Judged |
|---|---|---|
| PRD | The context sections (Business Problem, Current State, Product Description: `role: context`) | Do the goals, non-goals and NFRs follow from them? |
| FRD | The ratified PRD | Do the features and requirements deliver it well? |
| TDD | The ratified FRD and PRD; the chosen option and the decided Design Decisions | Is the design a good way to build them? |

For every type, a choice the owner stated in an item thread is also given. The review already
gets the threads; the prompt says: "Do not raise a finding against a choice that the owner
stated in an item thread."

The PRD's context sections hold the brief: the draft step writes the brief's problem and
proposal into them, and the owner reviews the draft. So the review needs no separate brief.

Example: "Is the problem real?" is never a finding. "G2 emails customers, but the Business
Problem is that clerks cannot see late orders" is a finding: the goal does not follow.

Three cases still raise a finding on given input, because only the owner can settle them:
- two of the owner's statements conflict (for example two definitions of "late");
- in a TDD, a requirement cannot be built as stated (for example a target no design meets);
- a parent change reaches a choice the owner made (the existing `parent_changed` review).

## 1. Review criteria, declared for each type

The declaration (v11) gets `review_criteria` on each document type: a list of `{id, question}`
(a new model field, default `()`, so v1 to v10 still load). Meridian builds the review prompt's
criteria part from it, as `format_instructions` builds the format part today.

**PRD**
- `goals-fit`: Does each goal solve part of the problem in the context sections, as an outcome
  and not a feature? Does each success metric measure that outcome, at a cost the team can
  carry (recorded in use, an automated eval, or a count), not a manual audit?
- `scope`: Do the non-goals bound the scope where a reader would assume more? Does a goal
  conflict with a non-goal?
- `quality-areas`: For each area that applies to PRDs (§3) and that the product clearly
  touches, is there an NFR with a target, a non-goal, or a stated reason? Example: a product
  that receives uploaded files touches security and privacy.
- `roles`: Is every role that a goal or NFR names a persona?
- `assumptions`: Is each assumption that would change the product if false stated, as an
  assumption or an open question?

**FRD**
- `delivers`: Does each feature really deliver the PRD goals it claims? (Code already checks
  that every goal is claimed.)
- `paths`: Walk each user path step by step: start, success, failure, cancel or interruption,
  input limits, a repeat or a second run at the same time. Is each step a real user reaches
  covered?
- `testable`: Can each AC be checked on one input, or a small fixed set, in a few minutes?
  Is a PRD metric named by its id and not copied?
- `lane`: Is there design (algorithms, components), restated PRD text, or a duplicate?

**TDD**
- `options`: Before the owner chooses (no option is chosen yet): is each option's `nfr_fit`
  true for each NFR target, and is each option consistent with Current Architecture and the
  promoted decisions? After the choice, this criterion does not apply.
- `meets`: Is each requirement realized by a component or flow that can do it? Can each NFR's
  conformance approach meet its target?
- `simplest`: Is there a component, contract or mechanism that no requirement or area needs?
- `component-cut`: Does each component have one responsibility and own its data? Do two
  components write the same data without a stated rule?
- `failure`: Does each flow say what happens when a step fails, where no area entry already
  says it?
- `fits`: Is the design consistent with Current Architecture and the promoted decisions?
- `cross-cutting` (added in slice 3c, with its section): Is each area's entry (§2) sound for this
  design, or is its "Not affected" reason true?

**Rules for every criterion finding** (in the generated prompt):
- Its note starts with the criterion id, for example `[testable] …` (no schema change).
- It states a real scenario and how probable it is. Low probability: rating `advisory`.
- It says what a better version looks like. Example: "[testable] AC-PRI-008.2 needs 20 PRDs;
  check one PRD's placement here and name GOAL-PRI-002 for the overall target."
- It never questions given input (the rule above).

**Finding classes (v11, all class changes are in slice 3b):** `ambiguous`, `conflict`,
`missing` (as today), plus `weak` (the content is there but does not do its job), `redundant`
(a duplicate or restated parent text) and `out-of-lane` (it belongs in another type). `weak`
replaces the earlier `untestable`: an untestable AC is `weak` under `testable`. The `finding`
kind's meaning in v11 becomes "A problem in the document: in its text, or in how well it does
its job (FR-2.2)." `review-system.md` gives one line per class.

**The text checks stay, smaller.** Ids are checked by code (slice 2). The review still raises
an ambiguity or a conflict in the text, as one short part of the prompt. Replies, answered
items, verdicts and parent changes do not change.

## 2. TDD Cross-cutting Concerns (slice 3c)

A new required TDD section, **Cross-cutting Concerns**, after NFR Conformance, written only by
the design-details step (it joins `PHASES["design-details-1"]` in `actions/details.py`). One entry
for each quality area:

| Field | Type | Rule |
|---|---|---|
| `area` | tag; its values are the 12 area ids, written in the section | required; `covers: true`: every value must appear |
| `entry` | text | required: the mechanism at the level of the whole design, or "Not affected: <reason>" |
| `components` | ref to components, many | the components that carry the mechanism |

- **One generic rule in the declaration model:** `covers: true` is allowed on a tag field and
  means every value of the tag must appear in the section. Its finding code joins
  `COMPLETENESS_CODES`, so Ratify needs every area. A load-time check confirms that the tag's
  values equal the declared `quality_areas` ids.
- **Not NFR Conformance again.** NFR Conformance says how each NFR target is met. An area entry
  says the mechanism for the area and does not restate an NFR's "how".
- **A missing target goes to the owner.** When a mechanism needs a number or a policy that
  nobody gave, the agent asks an Open Question (ARCH-DETERMINING when the answer changes the
  design). It does not invent it. Example: "May uploaded files be sent to the model provider?"
- **Existing TDDs.** Each save writes the current declaration version, and the gate uses the
  revision's own version. So a TDD ratified under v10 needs the section at its next save. Its
  first v11 review raises a `missing` finding on the section, which blocks ratification until
  the design-details step or the owner fills it.
- The low-level TDD is not changed now.

### 2a. Update for decide-first (2026-11-25; owner ruling B)

The section above was written before `tdd-decide-first.md`. These rules change it; the rest
of §2 stands. Declaration **v14**.

- **The decide rounds ask the areas (ruling B).** At level 4 of the question order, a round
  walks the 12 areas. An area with a real choice (two reasonable owners could pick
  differently, and the size test says it matters) is a normal question, with options, pros,
  cons and a recommendation. Example: "How long are uploaded files kept after the import?"
  An area with one clear answer is one of the agent's calls. An area that the design does
  not touch is not asked.
- **Design details writes the entries from the decisions.** Each entry cites the decided
  Design Decision or component that carries it, or says "Not affected: <reason>". When
  design details finds an area choice that no decision answers, it raises a question item
  on Design Decisions (not an Open Question entry), and writes no entry for that area yet.
- **The tag's values come from the areas.** The `area` field declares
  `values_from: quality_areas` in place of a hand-written list, so the two lists cannot
  drift. This replaces the load-time check of §2 above.
- **The `cross-cutting` criterion** (`areas: true`): "Is each area's entry sound for this
  design: does the named decision or component really carry it, and is each 'Not affected'
  reason true?" A finding on an area that another criterion already raised (for example
  `meets` on what a reused component keeps) is not raised again.
- **Drafting text.** The criteria part in drafting mode tells a TDD step: the rounds ask an
  area with a real choice as a normal question; design details writes one entry for each
  area. The PRD text ("one advisory question item") stays for the PRD.

## 3. The quality areas

Declared once, at the top of the declaration (`quality_areas`: `{id, title, question, types}`,
a new model field, default `()`). `types` names the document types whose criteria read the
area. The TDD section always lists all 12.

| id | types | Question |
|---|---|---|
| `security` | prd, tdd | Where are the trust boundaries, who may do what, and what stops hostile input? |
| `privacy` | prd, tdd | Which personal data is received, stored or sent, to whom, and for how long? |
| `availability` | prd, tdd | What does a user see while a part is down or restarting? |
| `reliability` | tdd | When work fails part way, what is cleaned up, and can it be retried or resumed? |
| `performance` | prd, tdd | Which step grows with the input or the users, and where is the limit? |
| `data-integrity` | tdd | Can two writers, a partial write or a migration leave data wrong? |
| `observability` | tdd | What log, metric or trace shows that a flow is slow or failed? |
| `extensibility` | tdd | For each feature the PRD names as a NOT-YET non-goal or in Grouping & Sequencing: which part must change to add it? |
| `operability` | tdd | How is it deployed, configured, migrated and rolled back? |
| `compatibility` | tdd | Which API, event or schema do others depend on, and does this change break them? |
| `usability` | prd, tdd | Where there is a user interface: can the task be done clearly, by keyboard and screen reader? |
| `cost` | prd, tdd | How many model calls, how much compute and storage does one use of the feature take? |

## 4. Out of scope

- A coverage section in the PRD or the FRD for the areas. The PRD criterion asks only where
  the product clearly touches an area. A drive shows if that is too weak.
- Parallel review sessions per criterion. One session first; the eval decides.
- The low-level TDD criteria and section.

## 5. Evals

- **PRD fixture** (new, beside `evals/frd_fixture.py`, from the PRD in
  `evals/fixtures/prd-import.json`): planted fitness defects (a goal that does not follow from
  the Business Problem) plus the real ones (a manual-audit metric in GOAL-PRI-002; no security
  or privacy NFR although the product receives uploaded files). A clean variant counts noise.
  `review_eval.py` gets `prd-import` and `prd-import-clean` modes.
- **FRD fixture**: the existing one (D2–D7).
- **TDD fixture**: from the TDD drive in the order below, with planted design defects (an
  option whose `nfr_fit` is false, a flow with no failure handling, an area marked "Not
  affected" with a false reason).
- **A new judge count in every mode:** findings that question given input.
- Acceptance for each slice: more planted defects found than its baseline; the clean noise
  not more than twice the baseline; 0 findings that question given input.

## 6. Order

1. **Slice 3a**: the prompt rules of `review-quality.md` §3 in `details.md`, with no declaration
   change. The options-step verification rule (§7 ruling 2) also goes here: the options prompt
   checks each option against each NFR target and Current Architecture, and drops or marks an
   option that fails. (The options run does not receive Binnacle's promoted decisions; the
   review's `options` criterion checks them.) Evals before and after.
2. **Slice 3b**: v11 with `quality_areas`, `review_criteria` for all three types (without
   `cross-cutting`), the classes, the kind meaning, the given-input rule, the AC guidance and the FRD lane line of
   `review-quality.md` §3, and the generated
   criteria part of the review prompt. The PRD fixture. Evals on PRD and FRD.
3. **A new drive from the same problem statement** (the PRD-import brief): a new PRD and FRD
   to ratified, with the fitness review; the controller gives the owner answers. Compare with
   the old ones.
4. **The high-level TDD drive** from the new FRD. Its TDD becomes the TDD fixture.
5. **Slice 3c** (built, declaration v14): the TDD Cross-cutting Concerns section, `covers` on tags, the `cross-cutting`
   criterion, and its place in the design-details prompt. The TDD eval before and after.

## 7. Owner rulings (2026-11-23)

1. Given input: the PRD's context sections and the owner's choices in item threads. No brief
   in the review prompt.
2. TDD options: the options step verifies its options before it shows them; the review checks
   option facts only before the owner chooses; after the choice, the chosen option and the
   decided Design Decisions are given, unless a parent change reaches them.
3. All finding-class changes are in slice 3b, in v11; `weak` replaces `untestable`.
4. The Cross-cutting Concerns section uses the simple form (area, entry, components;
   `covers` on a tag), written only by design details.
5. The noise fixes: areas carry `types`; PRD reads six areas; no FRD quality-areas criterion;
   extensibility only for named NOT-YET features; no "single point of failure"; `failure` and
   `fits` do not repeat the areas; `cross-cutting` moved to slice 3c.

## 8. Slice 3d: sharper PRD and FRD reviews (2026-11-25)

From compound engineering's document-review personas (`skills/ce-doc-review`: security-lens,
product-lens, scope-guardian, coherence, adversarial, feasibility; read 2026-11-25). The
criteria change in v12, the same version as `tdd-decide-first.md` §4a. Owner rulings A to D
of 2026-11-25.

**A. Noise rules, for every type** (in `review-system.md`):
- The review walks every quality area that applies, and reports only a real gap: "Enumerating
  the inventory is analysis; it is not a finding list."
- A concern with no realistic path in the real use of the product, and no evidence, is not a
  finding, not even an advisory one.
- A plain word that is vague but not unclear in its context is not `ambiguous` ("'fast' is
  vague but not incoherent").
- A fact about the code that is out of date is a `fits` finding (TDD), not a finding
  against a given decision.

**B. Size in both directions** (FRD `delivers`, TDD `simplest` and `meets`): a mechanism that
no requirement needs is a finding, and so is a requested behavior that the document narrows
(a delay, a gate, a cap or a skip that the parent does not state). Example: the PRD says
"whatever the length", and a requirement adds "up to 50 pages". The size test is the one in
`tdd-decide-first.md` §4a.

**C. Who does it** (FRD, new line in `paths`): when the PRD names more than one role, each
requirement that changes data or settings names the role that may do it. Example: "the
system allows editing settings": who? With one role, the criterion does not apply.

**D. Inversion** (PRD `goals-fit`, rated `advisory`): for each goal, the one most likely way
that the product ships as written and still does not reach the goal. Example: "GOAL-2 counts
imports; a user can import and never read the result."

**Eval.** After the prompts change: a new drive from the upload brief (the PRD-import brief)
to a ratified PRD, then from that PRD to a ratified FRD, with `drive_eval.py` on a trial
instance. Compare with the earlier runs in `packages/meridian-core/evals/README.md` (main,
branch, and v4): rounds to Ratify, owner answers, agent runs, minutes, the per-round
relevance of findings, the planted-defect count and the clean noise. Acceptance: not more
rounds than v4; less noise; no planted defect lost; 0 findings that question given input.
