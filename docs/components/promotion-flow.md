# Component: the promotion flow (design, 2026-12-21)

Plan: `docs/superpowers/plans/2026-12-21-promotion-flow.md` (MERIDIAN-231). Spec:
`docs/superpowers/specs/2026-12-20-systems-modules-decisions-design.md`.

## 1. What it does

A swept decision waits for a person. The person promotes it with a scope (everything, or systems and
modules), who reads it, a domain and a relation to an earlier decision, or declines it. All of this is on the page
`/decisions`, in the view "Waits on you". There is no other place to promote: the route
`POST /decisions/{id}/promote` and `DecisionSweep.promote` are removed, and the Entities page is
removed. The document page links to Decisions.

A TDD, a low-level TDD, a PRD and an FRD yield swept decisions. A PRD or FRD decision (model v30,
section Decisions, items `PD-...` and `FD-...`) is recorded at ratification with a domain proposal
and no scope. It shows the state "Waits for a design" until the TDD of its project is ratified
(section 6).

## 2. What the decisions run proposes

For a document that has a scope (a TDD or low-level TDD where its system or a component module
is registered), the run writes three more labels for each decision (prompts
`decisions-system.md` v7 and `decisions.md` v4):

- `APPLIES TO`: the systems and modules that the decision applies to.
- `RELATION`: `new`, `replaces <id>`, `partially replaces <id>` or `supplements <id>`.
- `PART`: for `partially replaces` only, the part that is replaced.

The checks are `decisions-applies` and `decisions-relation`; a refused record goes back to the
model as a problem. The sweep stores the proposal (`ScopeProposal`, table `decision_proposal`,
migration `0051`) with the decision. A document with no scope gets none of the labels.

## 3. The parts (`application/decisions`)

- `DocumentScopes`: the system and the modules that a document offers to its decisions.
- `ScopeCatalog`: what a decision can apply to: everything, or the registered systems and modules,
  by id.
- `WaitingDecisions`: the decisions that wait, each with its proposal, domain and open domain
  proposal; and the promoted decisions that a relation can name (the rule is in section 4, `/targets`).
- `Promoter`: checks the form, then one `promote_refined` call. The scope and who reads
  the decision are `subject` refs (`docs/components/decisions-pages.md`, section 11). `replaces`, `supplements` and
  `partially_replaces` are fields of the refined record; Binnacle 0.7.0 executes them in the
  same transaction. The portal passes the operator, a human `Actor`; the `Promoter` does not check the kind, and Binnacle refuses a non-human actor (`AuthorityViolation`, 409).

An unconfirmed module (MERIDIAN-236). A TDD plans a module as a plan row in state `proposed`; it
is `planned` when a person confirms it in Systems. The decisions agent can propose it, and the
stored proposal keeps its id. `ScopeCatalog.with_unconfirmed()` adds such modules (a registered
module of the same name wins) to `all()` as `ScopeEntry(..., confirmed=False)`; `all()` holds
registered entries only, and the `/decisions/scopes` list has "everything" and those. The waiting row shows `<name> (waits for
confirmation in Systems)`. The form shows a disabled, unchecked checkbox for it and one hint with
a link to Systems, Modules. `Promoter` refuses it: "Confirm <name> in Systems first." (422).

## 4. Routes

- `GET /decisions/waiting`: the decisions that wait; each row has `waits_for_design`.
- `GET /decisions/scopes`: everything, then the registered systems and modules.
- `GET /decisions/{id}/targets`: the decisions that a relation of this decision can name: the promoted (`long_term`, `current`) decisions with a system or module subject in the document's scope or in the scope that the stored proposal of this decision names, plus those with no system or module subject (so also those for everything). Who reads a decision does not limit this list.
- `POST /decisions/{id}/promotion`: body `everything`, `systems`, `modules`, `readers` (required),
  `domain`, `relation`, `target`, `part`. 409 while the domain proposal of the decision is open; 422
  for a bad form (no scope, everything with a system or a module, no reader, an unregistered system or module, a relation without a target, a partial replacement without
  a part) or an unknown domain.
- Other refusals, from the code: a decision that Binnacle does not have gives 404 "No decision
  <id>" (the `Promoter` reads it first, but the domain check comes before this refusal). A decision that is already promoted, or is not a
  short-term decision, gives 409 "Invalid transition from <status> via promote_refined: source
  is not eligible for promotion" (Binnacle's `InvalidTransition`; the handler in `documents.py`
  maps a `BinnacleError` to 409). A decision with no open promotion request can still be
  promoted: `promote_refined` does not read the request. An unknown domain gives 422.
- `POST /decisions/{id}/decline` is unchanged: 409 for an open domain proposal, and 409 "This
  decision has no open promotion request" when there is no open request and the decision is not
  waiting (already promoted or declined, or unknown).

## 5. Not built

A `research` ref on a PRD/FRD decision item. The agent does not propose "everything" or who reads a
decision: the form "Promote" starts with both readers. The other views of Decisions, and what a run
reads, are in `docs/components/decisions-pages.md`.

## 6. Waits for a design (MERIDIAN-233)

The state "Waits for a design" (the exact text on the page) is for a short-term decision that came
from a PRD or an FRD, has no scope proposal, and has no ratified TDD below its document (PRD -> FRD
-> TDD). The row shows the text and the line "It gets what it applies to when the design of its
project is ratified." and has no Review button.

`AwaitingDesign` (`application/decisions/awaiting.py`) owns the state:

- `waits(decision)`: True for the state above. `Promoter.promote` calls it and raises
  `BadPromotion("This decision waits for a design.")` (422). It runs first, on a decision that exists;
  for a decision that does not exist the form check and the domain check come before the 404.
- `waiting_ids(decisions)`: the batch form of `waits`, with one read of the design for each
  document. `WaitingDecisions.listing` calls it to set `waits_for_design`.
- `waiting_for(tdd_id)`: the short-term decisions with an open `promote` request that came from the
  FRD and the PRD above this TDD and have no proposal, oldest request first. The decisions run
  reads it through `offered`.
- `offered(document_id, scope)`: `waiting_for` for a document of type `tdd` that has a scope; none for
  any other document or with no scope. `_ShortRuns.waiting` (`verbs.py`) only calls it with
  `DocumentScopes.of`.
- `propose(proposals)`: stores the scope proposal of each decision (a decision that has one is
  replaced). The decisions run calls it after it records the items.
- `design_of(document_id)`: the ratified TDD below a PRD or FRD, or None. No caller outside the
  component yet.

`open_promotions` (`application/decisions/queued.py`) is the one loop over the open `promote`
requests; `WaitingDecisions` and `AwaitingDesign` share it.

One place decides when waiting decisions are offered: `AwaitingDesign.offered`. It returns them only
for a TDD that has a scope (`DocumentScopes.of` is not None); it returns none for any other document,
and `_ShortRuns.waiting` returns none when no `AwaitingDesign` is wired.

The `WAITING:` record. The decisions run of such a TDD gets the list of waiting decisions (prompts
`decisions.md` v4 and `decisions-system.md` v7). After the last `RECORD` the agent writes one record
for each of them: `WAITING: <decision id>` with the labels `APPLIES TO`, `RELATION` and `PART`, as
for a `RECORD`. A run with only `WAITING:` records and no item is valid. The check codes:

- `decisions-waiting`: a `WAITING:` line with no id or an id that is not a decision id; a label
  twice; a label that does not belong; a line with no label.
- `decisions-waiting-twice`: an id with two records.
- `decisions-waiting-unknown`: an id that is not in the list that the run offered.
- `decisions-waiting-missing`: an offered decision with no record.
- `decisions-applies` and `decisions-relation`: the checks of a `RECORD`, applied to the proposal.

One problem in a `RECORD` or in a `WAITING` record refuses the whole output: nothing is stored and
the problems go back to the model. When no check fails, the run records its items and then stores
all the proposals with `AwaitingDesign.propose`; each decision then has a proposal and leaves the
state.

The review prompt and the gate of a PRD or FRD carry no "cannot check" design lines: the decisions
are settled in the document, and the scope comes later.
