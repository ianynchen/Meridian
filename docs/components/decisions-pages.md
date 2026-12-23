# Component: the All view, the decision page and the change of scope (2026-12-21)

Plan: `docs/superpowers/plans/2026-12-21-decisions-all.md` (MERIDIAN-232). Spec:
`docs/superpowers/specs/2026-12-20-systems-modules-decisions-design.md`. The promotion itself is in
`docs/components/promotion-flow.md`.

## 1. What it does

Three things, all in the portal page group `/decisions`:

- The view "All": a table of the promoted decisions in force.
- The page of one decision: its text, its scope, its relations to other decisions.
- "Change what it applies to": a form on that page that changes what a promoted decision applies to
  and who reads it.

"New decision" (section 11) is a page of its own.

## 2. The rulings

1. "All" lists the decisions in force: tier `long_term`, status `current`, newest first. A replaced
   decision is not in the list; a person reaches it through the Relations table of the decision that
   replaced it. The count on the view link is the number of rows.
2. The filters (domain, system, module) work in the browser. The API returns all rows. A filter that
   matches nothing shows "No decision matches." Move the filters to the server when the list is slow.
3. A filter on a system shows the decisions with that system as a subject, not those of its modules.
   A filter on a module shows the decisions with that module as a subject. A decision for everything
   is in neither, and there is no filter for it or for who reads a decision. "Not pinned" is section 8.
4. The page opens for each decision id (long-term or short-term). State text: long-term `current` is
   "promoted"; long-term `superseded` is "replaced"; short-term `current` is "waiting", `promoted` is
   "promoted", `not_promoted` is "declined"; other: the status as it is. "Change what it applies to"
   shows only for long-term `current`.
5. The Relations table has the rows "Replaces", "Replaced by", "Replaces in part" (with the part),
   "Replaced in part by" (with the part), "Supplements" and "Supplemented by". `PROMOTED_FROM` and
   `CONFLICTS_WITH` are not rows. The rows show direct relations only (section 5).
6. The page shows the date of the record ("Promoted 19 Dec"), not "by you". The portal has one operator.
7. "Code that does not obey it" is in section 10.
8. On the page of one decision the form has the fields "Applies to" and "Who reads it" (section 11); on the Not pinned page it has a Domain field too (section 8). Relation does not change here. A change of only who reads it is a change. Refusals: nothing
   selected, "Select Everything, or at least one system or module."; no reader, "Select who reads it.";
   everything with a system or a module, "Everything excludes systems and modules." (the form cannot send it); an id that is not registered, "A selected system
   or module is not registered."; the same values as now, "The decision applies to this now."; a module that is not confirmed, "Confirm <name> in Systems first." (the form cannot send it; a direct API call can); a decision
   that is not long-term `current`, 409 "Only a promoted decision in force can change what it applies to."
9. The new record has the content of the old one (`copy_in`: the text, the options, the consequences,
   the dates, the source and the metadata, which holds the document title and the item), the old refs
   without the subject refs that a person declares (section 11), the new ones, and `supersedes=[old id]`. No link
   of the old decision and no id is copied; a reader follows "Replaced by" / "Replaces".
10. After the change the browser opens the page of the new decision.

## 3. The parts

Core, `application/decisions`:

- `PromotedDecisions.listing` (`promoted.py`): the rows of "All" (`PromotedRow`).
- `DecisionPages.of` (`page.py`): the `DecisionPage` of one decision, with its `Relation` rows. A
  subject id that has no row now (a removed module) is skipped; the other entries show.
- `ScopeChanger.change` (`rescope.py`): ONE `record_long_term` call whose record carries
  `supersedes=[old id]`. Binnacle makes the new record and marks the old one `superseded` in one
  transaction. `NotInForce` (409) if the old decision is not long-term `current`; two fast clicks give
  one new record, the second gets 409. `BadPromotion` (422) for a bad set.
- `applies.py` (`Applies`: what a person declares, section 11), `declared.py` (the relation links and
  the rule of the part) and `succession.py` (the read of the decision in force and the one write, with
  their refusals) are shared with `Promoter`, `DecisionReviser` (section 10) and `DecisionRecorder`
  (section 11), each where it needs them.
- `refs.py`: the ref helpers that the parts share. `ScopeCatalog.require` (`catalog.py`) checks what
  a person declares.

Web, `apps/meridian-web/src/app/decisions/`: `all/page.tsx` and `AllTable.tsx` (the view, with
`src/lib/decisionFilter.ts`); `[id]/page.tsx` (the calls and the form state); `Decision.tsx` (the
read-only view), `Relations.tsx`, `ScopeForm.tsx` (with `src/lib/scopeChange.ts`), and the fields
`AppliesTo.tsx` and `Readers.tsx` (with `src/lib/applies.ts`), which each form shares.

## 4. Routes

- `GET /decisions/all`: the decisions in force, newest first.
- `GET /decisions/{decision_id}`: the page of one decision. 404 for an unknown id; 422 for an id that is
  not a UUID.
- `POST /decisions/{decision_id}/scope`: body `everything`, `systems`, `modules`, `readers` (required) and the optional `domain`. Returns the new decision. 422
  `BadPromotion`, 409 `NotInForce`, 404.

## 5. Direct relations only

Ruling 5 named Binnacle's `predecessors` and `successors`. These are recursive chains. The table
shows direct relations only: "Replaces" and "Replaced by" come from the `SUPERSEDES` links of the
decision. Example: A is replaced by B, B is replaced by C. The page of C says "Replaces B" only.

## 6. Not built

The module
choice for an old TDD (MERIDIAN-235); links to the page of one decision
from the document page or from "Waits on you".

## 7. Decisions of a PRD or an FRD (MERIDIAN-233)

A decision of a PRD or an FRD has no scope when it is recorded. On "Waits on you" its row shows
"Waits for a design" and has no Review button; the API row has `waits_for_design`. The page of one
decision shows it as "waiting" (rule 4). `AwaitingDesign` decides the state, `Promoter` refuses
its promotion (422 "This decision waits for a design."), and the decisions run of the ratified TDD
proposes its scope with a `WAITING:` record. Then it is a normal waiting decision. The parts, the
check codes and the one place that offers waiting decisions are in `docs/components/promotion-flow.md`,
section 6. The loop over the open `promote` requests is `open_promotions` (`decisions/queued.py`).

## 8. Not pinned and the one-time pass (MERIDIAN-234)

Plan: `docs/superpowers/plans/2026-12-22-not-pinned.md`. The view "Not pinned" lists the decisions in
force (long-term, `current`) that name no system, no module and not everything: a person must still
choose. A decision for everything is pinned. The rule is `is_pinned` in
`application/subjects.py`, a leaf module; `sweep.py` and the decisions components import it. The
subject references are in section 11.

**Parts, core, `application/decisions`:**

- `UnpinnedDecisions.listing` (`unpinned.py`): the rows (`UnpinnedRow`), newest first, each with its
  stored proposal (`PinProposalView`) and its `hints` (the `kind:identifier` of its other subject
  references, for example `component:api`).
- `PinPass` (`pin_pass.py`): the one-time pass. `start()` schedules one task and returns False if it
  runs; `view()` gives the listing and its `PassState` (`idle` or `running`, `left`, `error`) from one
  read, with `running` read before the listing, so a pass that ends during the read is never `idle`
  with a stale listing (the page stops its polls at `idle`); `aclose()` cancels the task.
  A start reads only the decisions with no proposal, in batches of 20. A new domain is proposed before
  the decision's proposal is stored. A refused answer stores nothing, sets the error and the pass goes on. A store error in the middle of a batch keeps what was stored before it; a new start goes on from there.
  The pass never changes a decision in Binnacle.
- `pin_checks.py`: pure checks of one batch answer (an id not sent, a name that is no system or module,
  a domain not registered, both or none of `domain` / `new_domain`, a new domain name that is not valid or is registered already, a decision with no answer or with two, an empty reason). Problems go to a
  repair turn.
- `application/assistants/pin_propose.py` and the prompts `pin-propose-system.md`, `pin-propose.md`: the
  agent session. The prompt gives each module with its systems (`- api (module, of the systems Shop,
  Billing)`). The action `pin-propose` is in the action table (agent type `recorder`, kind `session`).
- The proposer is set on the runner's engine in `build_runner` (`pin_pass.set_proposer`), so it follows
  a settings save; the pass has no engine of its own. At shutdown the pass is cancelled before the
  engines close.
- The agent does not propose "everything" and does not propose who reads a decision. For a rule that
  is for everything it names nothing, and the person selects "Everything" with Choose.
- `ScopeChanger.change` takes an optional `domain`. An empty one keeps the old domain. "The decision
  applies to this now." only when the scope, the readers and the domain are all unchanged. It is still ONE
  `record_long_term` call, so Approve and Change are one transaction.
- Store: migration `0052-pin-proposals` adds `domain` and `reason` to `decision_proposal`.

**Error text.** The pass error is in plain words: "The agent took longer than 300 s."; a list of
problems is cut to 3 with "and N more".

**Routes.**

- `GET /decisions/unpinned`: `{rows, pass}`; `pass` is `PassStateOut`.
- `POST /decisions/unpinned/propose`: 202 starts the pass; 409 "The pass runs already."
- `POST /decisions/{decision_id}/scope`: the body has an optional `domain`.

**The page** (`apps/meridian-web/src/app/decisions/unpinned/page.tsx`, with `UnpinnedPass.tsx`,
`UnpinnedGroups.tsx`, `UnpinnedRow.tsx` (all three in `apps/meridian-web/src/app/decisions/`), `src/lib/unpinned.ts`; `ScopeForm.tsx` takes the domain). The
groups, in this order: `Proposed: applies to <names>` (largest group first), `No proposal` (the pass
read it and named nothing), `Not read yet` (no stored proposal). A row with a proposal that names something has Approve and
Change; each other row has Choose. Each row has Discard (MERIDIAN-238): it opens a form with a
required Reason, and Discard there takes the decision out of force with no successor (Binnacle
`retire`; final). There is no Skip: a row that no one acts on stays, which defers it (owner decision
of 2026-12-22). The open form is matched to its row by the decision
id, so a poll does not close it. The count reads "1 decision" for one row. The view link in `Views.tsx`
shows the count of rows.

**Not here.** A second proposal for a row that has one is not built.

## 9. What a run reads (MERIDIAN-222, MERIDIAN-239)

Specs: `docs/superpowers/specs/2026-12-22-run-decisions-design.md` and
`docs/superpowers/specs/2026-12-23-principles-design.md`. `RunDecisions`
(`application/decisions/for_run.py`) is the one place that answers "which promoted decisions does
this run read". `for_document(document_id)` serves the review, the research, the authoring runs
(revise and its actions, the PRD draft, extract), `for_plan_review(tdd_id)` serves the review of all
plans, and `for_work_order(tdd_id, component)` serves the coding run and the decision check. Each
reads all promoted decisions in force (all pages) through `DecisionSweep.promoted_for`, newest first,
and keeps those that its kind of work reads. `decision_line` makes the line of one decision.

**The kind of work.** A decision is for design, for code, or for both. A decision that names no kind is
for both.

| Run | Reads the decisions for |
|---|---|
| Research, authoring and review of a PRD, an FRD, a TDD, a low-level TDD | design |
| The same runs of a plan and of an integration plan; the review of all plans of a TDD | design and code |
| The coding run and its fix rounds; the check of the change against the decisions | code |

Plan work reads both, so a conflict between a plan and a rule for code is found before the coding
starts. Its finding can go to the TDD or the low-level TDD, and the run that fixes that document does
not have a rule for code in its list. So the finding gives the id and the text of the rule. The design
gap of a coding run does the same in `question`.

**The scope.** The kind is one more condition: a decision for design that applies to the module `api` is
read by the design runs of `api` only.

| Run | Modules and systems |
|---|---|
| Research, authoring, review of a low-level TDD | the module of its component, and each system that lists that module |
| The same runs of a TDD | its system, and the modules of its components, from its latest revision |
| Coding run of a work order | the module of the work order's component, and each system that lists it |
| The same runs of a plan | the scope of its low-level TDD (`of_latest` of its parent) |
| The same runs of an integration plan | the scope of its TDD (`of_latest` of its parent) |
| The review of all plans | the scope of the TDD: the promoted decisions in the prompt, in the part that is never shortened |
| The same runs of a PRD or FRD | the system and modules of the first ratified TDD below it, when one exists |

Each run also gets the decisions for everything and the not-pinned ones, also a run with no scope. The scope of a TDD comes from the placement of its latest revision, draft or ratified
(`DocumentScopes.of_latest`); the decisions run and the waiting decisions keep the ratified design
(`DocumentScopes.of`). A low-level TDD takes its component from the ratified parent TDD.
A TDD also gets the decisions of each other system that lists one of its modules; a low-level TDD
also gets the decisions of its parent TDD's system.

The runs take the list so: the review and the research have their own parts; an authoring run of any
type, a plan and an integration plan too, adds the part of `decisions-apply.md`
(`decisions_part.py`); the review of any type has the decisions part, and only a TDD and a
low-level TDD have the lines of what the review cannot check; the plan prompts tell the agent to
raise a finding on the parent with `parent_item` when the design breaks a decision; the
brief of a coding run has the part "Decisions in force" (`brief_parts`): the lines in a fence, then
the rule of `decisions-code.md`, with the open deferrals of those decisions in the repository as
"Known exceptions" when there are some. A run that cannot obey a decision stops with the status `design_gap`
and gives the id of the decision and the text of its rule in `gap` (the item goes to the low-level TDD, as any design gap). With
no decision in force the part says so and has no rule. A fix run after a review reads the same brief
file but has no `design_gap` status: it can only dispute a finding, with evidence. Its prompt has the
text of the decision of each `decision` finding, and the known exceptions. The code review
runs get no decisions: the decision check judges the change against them (MERIDIAN-223). With no
Binnacle, `RunDecisions`, `DecisionLinks` and `Deferrals` are not wired, no part is added and no check
runs. The coding run finds the three in its `Job`.

## 10. "Change this decision" and its exceptions (MERIDIAN-223)

Spec: `docs/superpowers/specs/2026-12-23-review-decisions-design.md`.

**The form** is on the page of a decision in force, next to "Change what it applies to"; one form is
open at a time. `?change=1` opens it (the link of a finding). The relation is "Replaces" (default),
"Replaces a part" or "Supplements". "Replaces" starts with the texts of the old decision, the other
two with empty texts. A change of the relation empties or fills the three texts only while the person
edited none of them. Scope, readers and domain start as those of the old decision.

- `DecisionReviser.revise` (`revise.py`): ONE `record_long_term` call with the relation. The new record
  has the texts, the scope, the readers and the domain of the form. The options, the consequences, the document and
  the other refs are not copied.
- `POST /decisions/{decision_id}/revision` returns the new decision; then the open PRs are polled soon.
  404 for an unknown id. 422: "Write the decision, its context and its reasoning.", "Name the part that
  this decision replaces.", "Only a partial replacement has a part.", "The text is the same as now."
  ("replaces" with the same texts, scope, readers and domain), "The domain is not registered.", and the scope
  refusals of `ScopeCatalog.require`. 409: "Only a promoted decision in force can be changed."; "This
  decision is recorded already." (the same supplement or partial replacement is in force).
- Two fast submits give one decision, and the second gets 409. A supplement leaves the old decision in
  force, so Binnacle takes a second one: `DecisionReviser` has a lock and looks for the same decision.

**The section "Code that does not obey it"** shows the open deferrals of the decision and of those that
it replaced (`GET /decisions/{decision_id}/deferrals`): the module, the place with its work order, the
reason, the day and "Close" (`POST /deferrals/{deferral_id}/close`). It is hidden when there is none,
and on the page of a decision that is out of force.

Web: `ReviseForm.tsx` (with `src/lib/revision.ts`) knows no old decision: the page gives it the state
and what stops it. `Deferrals.tsx` reads and closes the exceptions itself.

## 11. Everything, who reads it, and "New decision" (MERIDIAN-239)

Spec: `docs/superpowers/specs/2026-12-23-principles-design.md`.

**What a person declares** with a decision is one value, `Applies` (`applies.py`): everything, or a set
of systems and modules; and who reads it. It is kept in the decision, as references with the role
`subject`:

| Value | Kind | Identifier |
|---|---|---|
| Applies to a system or a module | `system`, `module` | the Meridian id |
| Applies to everything | `everything` | `everything` |
| Read by one kind of work | `work` | `design` or `code` |
| Read by both | no reference | |

Example: "Use SRP and ensure loose coupling" applies to everything and is for design. The TDD run and
the plan run read it. The coding run does not: it gets the result of the rule through the plan.

**The fields** "Applies to" and "Who reads it" are in each form that puts a decision in force: Promote,
the choice in "Not pinned", "Change what it applies to", "Change this decision" and "New decision".

- "Everything" is the first choice. When it is selected, the systems and modules are off and not
  selected. It is there also when no system is registered.
- "Who reads it" has "Design" and "Code". Promote, the choice in "Not pinned" and "New
  decision" start with both. The two forms on the page of a decision start with its values.
- The lists and the page of a decision show "everything" in the place of the systems and modules, and
  add "design only" or "code only" when the decision is not for both.
- `GET /decisions/scopes` gives "everything" first, then the registered systems and modules. A request
  must have `readers`: a request with no `readers` is a 422, so it cannot make a "design only" decision
  one for both.

**"New decision"** is a button on "Waits on you" and on "All". Its page (`/decisions/new`) has a form:
Decision, Context, Reasoning, Applies to, Who reads it, Domain. All are required, and nothing is
selected in "Applies to" at the start. "Record" puts the decision in force and opens its page. The
decision has no promotion step, no source document and no relation. To change a decision in force, use
"Change this decision".

- `DecisionRecorder.record` (`record.py`): ONE `record_long_term` call. `Statement` (`statement.py`) is
  what the form says: the three texts, `Applies` and the domain. `DecisionReviser` uses it too.
- `POST /decisions` returns the new decision; then the open PRs are polled soon. 422: "Write the
  decision, its context and its reasoning.", "The domain is not registered.", and the refusals of
  `ScopeCatalog.require` (rule 8 of section 2). 409: "This decision is recorded already." (a decision
  in force has the same texts, scope, readers and domain). A lock makes two fast submits one decision.

Web: `new/page.tsx`, `NewDecisionForm.tsx` (with `src/lib/newDecision.ts`), `StatementFields.tsx` (the
fields that it shares with `ReviseForm.tsx`) and `DecisionsHead.tsx` (the button).

**Not here.** A new decision starts no new check of an open PR whose check is done: the next runs read
it. A check of ratified documents against a new decision is MERIDIAN-243.
