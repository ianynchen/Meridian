# Systems, modules, and what a decision applies to

Status: for the owner's approval, 2026-12-20. Five pieces of work, one ticket each (see "The
pieces"). Mockups: `2026-12-20-systems-modules-decisions-mockups.html` in this folder (open it in a
browser; it uses the portal's stylesheet).

## Why

A decision in Binnacle says what was decided. It does not say which code must obey it. Today:

- A decision that the sweep records from a ratified document names its run, its document and its
  block. It names no service and no system (`application/sweep.py`).
- An agent run gets "the promoted and the provisional decisions of the domain, newest 50 each"
  (`sweep.py`, `binnacle.relevant(domains=[DEFAULT_DOMAIN], ...)`). The selection is by age, not by
  what the run works on, and a decision older than the newest 50 reaches no run.
- Each decision is in one domain, `architecture`, also a business rule from a PRD.
- A new decision that changes an older one is recorded with no relation. The older one stays in
  force.
- The code review of a work order checks the change against the work order and the low-level TDD.
  It gets no decisions.
- The Systems section holds a system and its repos. A repo belongs to one system. There is no
  level below the repo, so a service in a monorepo has no name that a decision can point to.

The owner's rule (2026-12-20): **each decision names explicitly the service or the group of
services that it applies to. An implicit scope means nothing.** Meridian does not serve one product
only, so "no scope" cannot mean "everything".

## Owner decisions (2026-12-20)

1. **Two levels.** The physical level is the repo and its modules; it is what Sextant scans. The
   conceptual level is the system: a list of modules that a person chooses.
2. **A module is a part of one repo.** A repo has one module (Binnacle) or several (Meridian: a
   monorepo). A module is a **service** when it has at least one inbound endpoint that separately
   deployed software can call (a REST route, a GraphQL operation, an RPC method, a WebSocket, a
   message consumer); otherwise it is a **library**. The scan decides the kind; a person can
   correct it.
3. **A module can be in more than one system.** Example: a shared library that two systems use.
4. **The scan proposes modules, a person confirms them.** A person can also add a module by hand,
   for code that Sextant does not read (TypeScript today).
5. **Each decision applies to one or more modules or systems, stated explicitly.** A decision with
   nothing stated cannot be promoted.
6. **A person can change what a decision applies to**, at promotion and later.
7. **A decision never changes.** A change is a new decision that replaces, partially replaces or
   supplements the old one. The new one goes through the same cycle and a person promotes it. The
   relation takes effect at promotion.
8. **Domains are managed.** An agent proposes a domain and its definition; a person approves.
9. **A domain is for people, not a filter for runs.** A run gets its decisions by module and
   system, from all domains.
10. **The content of a decision comes from the document that made it** (a business rule from a PRD
    or FRD, a technical decision from a TDD). **What it applies to comes from the TDD**, because a
    PRD author is not technical and a new system does not exist before its design. A decision of a
    PRD or FRD waits, not promoted, until its TDD is ratified.
11. **The existing decisions get a one-time pass**: an agent proposes, the person approves row by
    row, grouped by the proposal. Until a decision is approved, it goes to each run as today
    (transition).
12. **The code review checks the change against the decisions that apply to its module.** A
    difference is a finding. A person closes it in one of three ways: fix the code, change the
    decision, or defer with a reason. A deferral is remembered and is not reported again.
13. **The UI** follows the portal's design system (`apps/meridian-web/DESIGN.md`). All of this
    lives in two parts of the top bar: Systems (views Systems, Modules, Repos) and Decisions (views
    Waits on you, All, Not pinned, Domains). The Entities part is removed. Promotion happens on the
    Decisions page only.

## Goals

- A person can say, and the portal can show, exactly which modules and systems each decision
  applies to.
- A run that works on a module gets each promoted decision of that module and of each system that
  lists it, with no limit by age.
- A change that does not obey such a decision is reported, and a person decides.

## Non-goals

- Named groups that cross systems ("all Python services"). A decision that applies to modules of
  different systems lists each of them. Ticket for later.
- A scope hierarchy above the system (company, department). A version 2 candidate in Binnacle.
- A change of the text of a decision at promotion. The person changes what it applies to, its
  domain and its relation only.
- The queue of relations and conflicts that Binnacle's discovery engine suggests by itself. Its
  own ticket, after this work.
- An audit of existing code against a decision whose scope was widened. This work checks changed
  code only. Ticket for later.
- A check by code with Sextant's facts (MERIDIAN-141, the PR check). Here an agent reads and
  reports.
- Two roles (a business person approves the content, a technical person sets the scope). Meridian
  has one operator. Ticket for when it has more.
- A scan that starts by itself (MERIDIAN-142).

## Anti-goals

- An implicit scope in any form: "no subject means all", a default system, a scope guessed and
  stored with no person's act.
- A decision whose scope changes in place. The history of what a decision applied to must be in
  the records, not only in a log.
- A domain list that grows by near-duplicates (`security` and `auth`). A domain name is permanent
  in Binnacle.
- A deferral that hides a difference for ever with no trace on the decision.

## Terms

| Term | Meaning |
|---|---|
| Repo | A Git repository, registered one time, with its URL, branch and issues link. |
| Module | A named part of one repo: its name, its path in the repo (empty when the repo is the module), its kind. The unit that Sextant scans and the smallest thing a decision applies to. |
| Kind | `service` or `library` (decision 2). Its source is `scan` or `person`. |
| System | A name, an issues link, and a list of modules. |
| Planned | A module or system that a ratified TDD designs and that has no code yet. |
| Applies to | The modules and systems that a decision names. The page says "applies to"; the code and Binnacle say subject. |
| Run | One execution of an AI agent on one task (research, authoring, review, decision, coding, code review). |

## The Systems model (piece 1)

**Data.** Three things replace today's system → repo tree:

- `repo`: independent of any system. Its fields are today's (URL, name, branch, issues link, check
  command, last scan). The name is unique among all repos (today: unique in its system).
- `module`: `id`, `repo_id` (empty for a planned module with no repo yet), `name`, `key` (the name
  that Sextant gives it; empty for a module added by hand), `path`, `kind`, `kind_source`, `state`.
- `system`: `id`, `name`, `issues_url`, `state` (`confirmed` or `planned`), and its members: a
  many-to-many link to modules.

**Module states**

| State | Meaning | What waits on the person |
|---|---|---|
| proposed | The scan found it. | Confirm, or "Not a module". |
| confirmed | A person confirmed it. Only a confirmed or planned module can be in a system or have a decision. | — |
| planned | A ratified TDD designs it; no code yet. A person confirmed the plan. | When a scan finds its code: link the two. |
| not found | Confirmed, but the last scan of its repo did not find it. Its decisions stay. | Link it to another module (a rename in code), or retire it. |
| retired | A person retired it. It is in no system. Its decisions stay readable and go to no run. | — |

"Not a module" is remembered, so the next scan does not propose the same key again.

**The kind.** The scan gives each module its inbound endpoints by protocol. At least one makes it
a `service`. Sextant has this fact (`egress/render/metadata.py`: `endpoints.inbound`); the scan in
Meridian keeps only the rendered Markdown today, so it must also keep the module's key, its folder
and its inbound endpoint counts. A kind that a person set is never overwritten by a scan; the page
shows the scan's value next to it when the two differ. The page always says where a kind came from
("from the scan: 41 inbound endpoints (REST)", "set by you").

**The scan** stays a manual act on a repo, with today's rule for when a repo needs one. It moves
from the system page to the Repos view, because a repo no longer belongs to a system. The
architecture documents stay attached to the repo and its module.

**A planned system or module.** When a TDD is ratified, code reads its `system` field and the
module of each component. A name that the registry does not hold becomes a planned system or a
planned module, and waits on the person ("confirm the planned system"). The TDD's `system` field
becomes a choice of a registered system or a new name; a component's `repo` field becomes a
`module` (an existing module, or a new name with its repo). This is a new version of the document
declaration.

**The issues link.** A repo with no link of its own used the link of its one system. A repo's
modules can now be in several systems, so: a work order uses its repo's link, and if the repo has
none, the link of the system that the work order's TDD names.

**How a scan result meets the stored modules.** A module's `key` is unique in its repo. A scanned
module with a stored key updates that module. A scanned module with a new key becomes `proposed`;
when a module that a person added by hand has the same path, the page proposes to link the two. A
stored module whose key the scan did not return becomes `not found`.

**Migration** of the stored data (my call): each repo keeps its row and loses its system. For each
module of a repo's newest scan, a module is made in the state `proposed`, with a note of the system
that its repo belonged to. A repo with no scan gets one proposed module with the repo's name and
an empty path. When the person confirms such a module, it goes into that system in the same act.
So no module is confirmed and no system gets a member without a person's act (decision 4). The
stored scans hold no endpoint counts, so each migrated repo is marked "needs a scan"; a module's
kind is empty until that scan or until a person sets it.

**The document declaration.** A new declaration version, as each earlier change: a document keeps
the version that it was written with, so a ratified TDD with a `repo` field stays valid. Where
code needs the module of such a component (a work order, a code review), it uses the one module of
that repo; when the repo has several, the person chooses one time, and Meridian stores the choice
for that component.

## Domains (piece 2)

- Binnacle holds the registry (`domains`, `add_domain`, `update_domain`, `deactivate_domain`); only
  a person can change it. Meridian adds a store for **proposals**: name, definition, the agent's
  reason why no existing domain fits, and the decisions that it is proposed for.
- At the sweep, the agent reads the definitions and gives each decision a domain from the
  registry. It proposes a new domain only when none fits.
- A decision cannot be recorded in a domain that is not registered. So the sweep records it in the
  best existing domain and stores the proposal next to it. The move happens at promotion.
- A decision with an open domain proposal cannot be reviewed until the person approves the domain
  (name and definition can be edited first) or chooses "Use an existing domain".
- A name is permanent (Binnacle cannot rename or merge). The form says so.
- A definition says what belongs and what does not. Example: `business: rules of the product that
  a customer or the business sets; not how the software implements them`.
- **Starting list:** the one-time pass (piece 3) proposes it from the existing decisions. The
  person approves it before the pass proposes a domain for each decision.

## What a decision applies to, and promotion (piece 3)

**In Binnacle.** A subject reference for each target: `Ref(role="subject", kind="system",
identifier=<system id>)` or `kind="module"` with the module id. The identifier is Meridian's id,
never a name, so a rename breaks nothing. Binnacle's reference kinds are open strings; no Binnacle
change is needed for this.

**What the agent proposes at the sweep**, stored in Meridian next to the decision (a proposal, not
a fact):

| Proposal | Source |
|---|---|
| Applies to | TDD: its system, or the modules of the components that the decision is about. Low-level TDD: its module. PRD or FRD: nothing yet (see below). |
| Domain | The registry, by the definitions. |
| Relation | The agent reads the promoted decisions of the same modules and systems and says: new, replaces X, partially replaces X (and which part), or supplements X. |

**A decision of a PRD or FRD** is recorded at its ratification with a domain proposal and no
scope. Its state is "waits for a design". When the project's TDD is ratified, the agent proposes
its scope. Its input is the trace that the TDD holds today: each component's `realizes` field
names the functional requirements of the FRD that it realizes. The proposal is the modules of the
components that realize what the decision is about, or the system when no single component does.
A PRD or FRD decision has no structured link to a requirement, so the agent reads; the person
confirms, as for each proposal. A PRD or FRD now yields swept decisions: document model v30 gives both a Decisions section
(`PD-...` and `FD-...` items) with a settle rule (owner's decision 2026-12-21).

**Which id is which.** A swept decision is a short-term record; promotion makes a long-term record
with a new id (`PROMOTED_FROM` links them). The agent's proposals and the state "waits for a
design" are keyed by the short-term id, and end at promotion. Everything after promotion (a cite,
a deferral, a code review result) is keyed by the long-term id. When a long-term decision is
replaced, nothing is copied: a reader follows "replaced by" at read time to the decision in force.

**Promotion** is one form on the Decisions page with three rows: Applies to (the proposal checked;
the person can add or remove a system or module; at least one is required), Domain, Relation. For
"replaces" and the other two, the form shows the two decisions side by side with what each applies
to. "Promote" calls Binnacle's `promote_refined` (FR-4.6): the long-term decision is a new record
with the person's scope, domain and relation; the source stays unchanged and is linked
(`PROMOTED_FROM`). `supersedes`, `supplements` and `partially_supersedes` are fields of that record, and
Binnacle executes them in the transaction of the promotion (Binnacle 0.7.0, BINNACLE-1). "Decline" is today's decline with a
reason.

**A change after promotion** ("Change what it applies to" on a decision page) is the person's own
act: Meridian records a new long-term decision with the same text and the new scope
(`record_long_term`, FR-4.4) and it replaces the old one. The person is author and approver, so
this is one act.

**A cite of a replaced decision.** A document can cite a decision that was later replaced. Where
Meridian shows or checks such a cite, it follows "replaced by" to the decision in force and says
so.

**The one-time pass.** One agent run reads each promoted decision that has no `system` or `module`
subject and proposes its scope and domain, with one sentence of reason. The view "Not pinned" lists
them grouped by the proposed scope; each row has Approve and Change (owner decision of 2026-12-22: no Skip; a row that no one acts on stays, and so is deferred). Approve is the act
"Change what it applies to" with the proposal, so each approved decision is replaced by a copy with
a new id, and its old id stays readable as replaced (owner decisions 7 and 11). A decision with no proposal has Choose. Discard (take a decision out of force with no successor) is Binnacle `retire`; it is its own ticket, MERIDIAN-238, and waits for binnacle-core 0.8.0.
The ingested `DEC-…` records with a free-text subject (`component:…`) are in this pass too.

**Transition.** Until a decision has a `system` or `module` subject, it goes to each run, as
today. The portal shows the count "not pinned". At zero the transition is over.

## What a run reads (piece 4)

- What a run selects by:

  | Run | Selects by |
  |---|---|
  | Research, authoring, review or decision run of a low-level TDD | its module, and each system that lists it |
  | The same runs of a TDD | its system, and the modules of its components |
  | Coding run and code review run of a work order | the work order's module, and each system that lists it |
  | The same runs of a PRD or FRD | see below |
- It gets the promoted decisions whose subject is that module or a system that lists it, from all
  domains, plus the decisions that are not pinned yet (transition). No limit of 50 by age: the
  query pages until the end.
- Binnacle's `relevant(subject=…)` takes one subject for each call and adds the decisions with no
  subject. That is the transition behaviour, so Meridian calls it one time for the module and one
  time for each system, and removes duplicates. Each call returns the not-pinned set again; that
  cost falls to zero as the one-time pass is worked. A search over a set of subjects (Binnacle FR-6.1a)
  is not necessary at this size.
- A PRD or FRD run has no module. It gets the decisions of the systems that the project's earlier
  TDDs name, when one exists, and the not-pinned decisions; else none. (My call. A PRD is written
  before a design, so there is often nothing to select by.)
- The amount: a run gets the compact form of each decision (Binnacle's compact projection) and
  reads the full text of those it needs. How the prompt carries this is left to the builder.

## The code review against decisions (piece 5)

- The code review run of a work order gets the decisions of piece 4 for the work order's module,
  and the open deferrals of that module.
- For each decision that the change touches, it reports `obeyed` or `not obeyed` with the place in
  the code. A decision that the change does not touch gets no result.
- `not obeyed` is a finding that names the decision. It waits on the person, who closes it by:
  1. **Send back to the coding run**: today's fix loop.
  2. **Change the decision**: opens the decision with the acts of piece 3 (a new decision that
     replaces, partially replaces or supplements it). The finding stays open until that decision
     is promoted, and is then checked again.
  3. **Defer with a reason**: the code stays.
- A **deferral** is stored in Meridian: decision id, module id, the place, the reason, the work
  order, the date. The decision page lists its deferrals ("Code that does not obey it") with
  "Close". A later code review of that module gets the open deferrals as known and does not report
  them again. A deferral follows a replaced decision to its replacement.
- A finding of this kind stops the work order as an Important finding does today, until it is
  closed in one of the three ways.

## The UI

The mockups are the reference. New in the design system:

- **View links**: a line of links under a page head; the current view has weight 600 and a 2px
  line, as the current part in the shell bar.
- **Decision row**: the decision text (name before id), a muted line for its document, a muted
  line for the proposal, and one "Review" button. An open form sits under its row; one form at a
  time (the portal's "one box at a time" rule).

Calls made in the mockups: the page says "applies to"; a kind is plain text, not a state tag; "set
by you" uses the `moved` tag; adding a module to a system states the consequence before the act
("The 31 decisions of Portolan then apply to Logging library too."); the code review lists only
the decisions that the change touches, the others are one muted line with their count.

Not drawn: the Repos view (today's repos table, moved), the narrow-window forms (tables stack below
48rem, as today), and the document page (its decision list shows each state and links to the queue;
Promote and Decline leave it). Also not drawn, and built in MERIDIAN-232 as
`docs/superpowers/plans/2026-12-21-decisions-all.md` says: the "All" view (a table of decisions with
filters for domain, system and module) and the form "Change what it applies to" (one field, "Applies to").

## Approaches considered

**How a scope changes after promotion**

1. *A new decision replaces the old one (chosen, owner decision 7).* It is how Binnacle and
   decision records work in general, the history is in the records, and it needs no Binnacle
   change. Cost: a new id, so a cite must follow "replaced by".
2. *A "rescope" act in Binnacle that changes the subjects in place.* The id stays. Rejected: it
   weakens the rule that a record is immutable, and it is new work in Binnacle core and REST.

**Where a module comes from**

1. *The scan proposes, a person confirms, and a manual add exists (chosen).*
2. *By hand only.* Rejected: Sextant already finds the modules and their endpoints.
3. *The scan only.* Rejected: Sextant reads Java, Kotlin and Python; a TypeScript service would
   have no entry.

**When a business rule gets its scope**

1. *It waits for the TDD (chosen).* One rule: a scope is a module or a system, and a technical
   person confirms it.
2. *At once, with a business-level target (a product) that a PRD author can name.* Rejected: a
   third level above the system, for a case (a different project needs the rule before its own
   design is done) that is not expected.

**Where promotion happens**

1. *The Decisions page only (chosen).* One form in one place.
2. *The document page, or both.* Rejected: two places to keep in step.

## Binnacle

This work uses: `record`, `record_long_term`,
`promote_refined`, `decline`, `supersede`, `partially_supersede`, `supplement`, `relevant`
(with `subject`), `history`, `domains`, `add_domain`, `update_domain`, `discard`.

What happened in piece 3: Binnacle 0.7.0 (PR #14, BINNACLE-1) made the declared relations,
including partial replacement, execute with the recording in `promote_refined`. Meridian pins
that version.

## The pieces

Each is one ticket and one PR to main. Piece 1 comes first; 2 and 3 need 1; 4 and 5 need 3.

| Piece | Content |
|---|---|
| 1 | The Systems model: repos, modules, systems, planned entries, the scan keeps module facts, the views Systems, Modules, Repos, the migration, the document declaration change. |
| 2 | Domains: the proposal store, the Domains view, approval. |
| 3 | The sweep proposes scope, domain and relation; the Decisions page (Waits on you, All, one decision); promotion; change after promotion; "waits for a design"; the one-time pass and "Not pinned"; the Entities part removed. |
| 4 | Runs read decisions by module and system. |
| 5 | The code review against decisions; the three ways to close; deferrals. |

## Low-probability cases (tickets, no design now)

- A module is in two systems whose decisions disagree. Binnacle's conflict queue is the tool.
- A wide decision is promoted and existing code of other modules already breaks it (see
  Non-goals: audit).
- A system's module list changes and a decision of that system should not apply to the new member.
  The page states the consequence before the act; the person can then narrow the decision.

## Left to the builder

- The table and column names, the API routes and their shapes.
- How the scan reads the module key, folder and endpoint counts from Sextant's output.
- The prompts of the sweep, the one-time pass and the code review.
- How a run's prompt carries the compact decisions.
- The exact text of each state and each empty page, in the portal's voice.
