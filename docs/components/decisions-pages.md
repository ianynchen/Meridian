# Component: the All view, the decision page and the change of scope (2026-12-21)

Plan: `docs/superpowers/plans/2026-12-21-decisions-all.md` (MERIDIAN-232). Spec:
`docs/superpowers/specs/2026-12-20-systems-modules-decisions-design.md`. The promotion itself is in
`docs/components/promotion-flow.md`.

## 1. What it does

Three things, all in the portal page group `/decisions`:

- The view "All": a table of the promoted decisions in force.
- The page of one decision: its text, its scope, its relations to other decisions.
- "Change what it applies to": a form on that page that changes the systems and modules of a
  promoted decision.

## 2. The rulings

1. "All" lists the decisions in force: tier `long_term`, status `current`, newest first. A replaced
   decision is not in the list; a person reaches it through the Relations table of the decision that
   replaced it. The count on the view link is the number of rows.
2. The filters (domain, system, module) work in the browser. The API returns all rows. A filter that
   matches nothing shows "No decision matches." Move the filters to the server when the list is slow.
3. A filter on a system shows the decisions with that system as a subject, not those of its modules.
   A filter on a module shows the decisions with that module as a subject. "Not pinned" is MERIDIAN-234.
4. The page opens for each decision id (long-term or short-term). State text: long-term `current` is
   "promoted"; long-term `superseded` is "replaced"; short-term `current` is "waiting", `promoted` is
   "promoted", `not_promoted` is "declined"; other: the status as it is. "Change what it applies to"
   shows only for long-term `current`.
5. The Relations table has the rows "Replaces", "Replaced by", "Replaces in part" (with the part),
   "Replaced in part by" (with the part), "Supplements" and "Supplemented by". `PROMOTED_FROM` and
   `CONFLICTS_WITH` are not rows. The rows show direct relations only (section 5).
6. The page shows the date of the record ("Promoted 19 Dec"), not "by you". The portal has one operator.
7. "Code that does not obey it" is not here (the code review, piece 5).
8. The form has one field, "Applies to". Domain and relation do not change here. Refusals: nothing
   selected, "Select at least one system or module."; an id that is not registered, "A selected system
   or module is not registered."; the same set as now, "The decision applies to this now."; a module that is not confirmed, "Confirm <name> in Systems first." (the form cannot send it; a direct API call can); a decision
   that is not long-term `current`, 409 "Only a promoted decision in force can change what it applies to."
9. The new record has the content of the old one (`copy_in`: the text, the options, the consequences,
   the dates, the source and the metadata, which holds the document title and the item), the old refs
   without its `system`/`module` subject refs, the new subject refs, and `supersedes=[old id]`. No link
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
- `refs.py`: the ref helpers that the parts share. `ScopeCatalog.require` (`catalog.py`) checks ids.

Web, `apps/meridian-web/src/app/decisions/`: `all/page.tsx` and `AllTable.tsx` (the view, with
`src/lib/decisionFilter.ts`); `[id]/page.tsx` (the calls and the form state); `Decision.tsx` (the
read-only view), `Relations.tsx`, `AppliesTo.tsx`, `ScopeForm.tsx` (with `src/lib/scopeChange.ts`).

## 4. Routes

- `GET /decisions/all`: the decisions in force, newest first.
- `GET /decisions/{decision_id}`: the page of one decision. 404 for an unknown id; 422 for an id that is
  not a UUID.
- `POST /decisions/{decision_id}/scope`: body `systems`, `modules`. Returns the new decision. 422
  `BadPromotion`, 409 `NotInForce`, 404.

## 5. Direct relations only

Ruling 5 named Binnacle's `predecessors` and `successors`. These are recursive chains. The table
shows direct relations only: "Replaces" and "Replaced by" come from the `SUPERSEDES` links of the
decision. Example: A is replaced by B, B is replaced by C. The page of C says "Replaces B" only.

## 6. Not built

"Not pinned" and the one-time pass (MERIDIAN-234); the module
choice for an old TDD (MERIDIAN-235); "Code that does not obey it"; links to the page of one decision
from the document page or from "Waits on you".

## 7. Decisions of a PRD or an FRD (MERIDIAN-233)

A decision of a PRD or an FRD has no scope when it is recorded. On "Waits on you" its row shows
"Waits for a design" and has no Review button; the API row has `waits_for_design`. The page of one
decision shows it as "waiting" (rule 4). `AwaitingDesign` decides the state, `Promoter` refuses
its promotion (422 "This decision waits for a design."), and the decisions run of the ratified TDD
proposes its scope with a `WAITING:` record. Then it is a normal waiting decision. The parts, the
check codes and the one place that offers waiting decisions are in `docs/components/promotion-flow.md`,
section 6. The loop over the open `promote` requests is `open_promotions` (`decisions/queued.py`).
