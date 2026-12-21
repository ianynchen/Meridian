# Component: the promotion flow (design, 2026-12-21)

Plan: `docs/superpowers/plans/2026-12-21-promotion-flow.md` (MERIDIAN-231). Spec:
`docs/superpowers/specs/2026-12-20-systems-modules-decisions-design.md`.

## 1. What it does

A swept decision waits for a person. The person promotes it with a scope (systems and modules),
a domain and a relation to an earlier decision, or declines it. All of this is on the page
`/decisions`, in the view "Waits on you". There is no other place to promote: the route
`POST /decisions/{id}/promote` and `DecisionSweep.promote` are removed, and the Entities page is
removed. The document page links to Decisions.

Only a TDD and a low-level TDD yield swept decisions today. A PRD or FRD yields none
(MERIDIAN-233 must first make them swept).

## 2. What the decisions run proposes

For a document that has a scope (a TDD or low-level TDD where its system or a component module
is registered), the run writes three more labels for each decision (prompts
`decisions-system.md` v6 and `decisions.md` v3):

- `APPLIES TO`: the systems and modules that the decision applies to.
- `RELATION`: `new`, `replaces <id>`, `partially replaces <id>` or `supplements <id>`.
- `PART`: for `partially replaces` only, the part that is replaced.

The checks are `decisions-applies` and `decisions-relation`; a refused record goes back to the
model as a problem. The sweep stores the proposal (`ScopeProposal`, table `decision_proposal`,
migration `0051`) with the decision. A document with no scope gets none of the labels.

## 3. The parts (`application/decisions`)

- `DocumentScopes`: the system and the modules that a document offers to its decisions.
- `ScopeCatalog`: the registered systems and modules, by id.
- `WaitingDecisions`: the decisions that wait, each with its proposal, domain and open domain
  proposal; and the promoted decisions that a relation can name (the rule is in section 4, `/targets`).
- `Promoter`: checks the form, then one `promote_refined` call. Scope is a `subject` ref
  (`system` or `module`, the identifier is the Meridian id). `replaces`, `supplements` and
  `partially_replaces` are fields of the refined record; Binnacle 0.7.0 executes them in the
  same transaction. The portal passes the operator, a human `Actor`; the `Promoter` does not check the kind, and Binnacle refuses a non-human actor (`AuthorityViolation`, 409).

An unconfirmed module (MERIDIAN-236). A TDD plans a module as a plan row in state `proposed`; it
is `planned` when a person confirms it in Systems. The decisions agent can propose it, and the
stored proposal keeps its id. `ScopeCatalog.with_unconfirmed()` adds such modules (a registered
module of the same name wins) to `all()` as `ScopeEntry(..., confirmed=False)`; `all()` and the
`/decisions/scopes` list hold registered entries only. The waiting row shows `<name> (waits for
confirmation in Systems)`. The form shows a disabled, unchecked checkbox for it and one hint with
a link to Systems, Modules. `Promoter` refuses it: "Confirm <name> in Systems first." (422).

## 4. Routes

- `GET /decisions/waiting`: the decisions that wait.
- `GET /decisions/scopes`: the registered systems and modules.
- `GET /decisions/{id}/targets`: the decisions that a relation of this decision can name: the promoted (`long_term`, `current`) decisions with a system or module subject in the document's scope or in the scope that the stored proposal of this decision names, plus those with no system or module subject.
- `POST /decisions/{id}/promotion`: body `systems`, `modules`, `domain`, `relation`, `target`,
  `part`. 409 while the domain proposal of the decision is open; 422 for a bad form (no scope,
  an unregistered system or module, a relation without a target, a partial replacement without
  a part) or an unknown domain.
- Other refusals, from the code: a decision that Binnacle does not have gives 404 "No decision
  <id>" (the `Promoter` reads it first). A decision that is already promoted, or is not a
  short-term decision, gives 409 "Invalid transition from <status> via promote_refined: source
  is not eligible for promotion" (Binnacle's `InvalidTransition`; the handler in `documents.py`
  maps a `BinnacleError` to 409). A decision with no open promotion request can still be
  promoted: `promote_refined` does not read the request. An unknown domain gives 422.
- `POST /decisions/{id}/decline` is unchanged: 409 for an open domain proposal, and 409 "This
  decision has no open promotion request" when there is no open request and the decision is not
  waiting (already promoted or declined, or unknown).

## 5. Not built

"Not pinned" (MERIDIAN-234); PRD and FRD decisions that wait for a design (MERIDIAN-233). The "All"
view, the page of one decision and "Change what it applies to" are built: see
`docs/components/decisions-pages.md`.
