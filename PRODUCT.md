# Product

<!-- impeccable:product-schema 1 -->

## Platform

web

## Users

One technical owner (owner confirmed, 2026-11-30). The owner decides what to build and how it
fits the system that exists. The owner does not write the documents: agents write them, and the
owner directs, reads, answers and approves.

The owner's job in the product:

- start a document and tell an agent what to draft or change;
- read what the agent wrote and what the review found;
- answer the questions that block the document;
- check the decisions that the design made;
- ratify the document, so the next document can start from it.

The owner's situation: long sessions at a desk, many documents open over days, each document
long. A technical design has 13,000 to 19,000 words, because a coding agent builds from it. The
owner cannot read all of it. Multi-user operation is a later option (docs/REQUIREMENTS.md NFR-6),
not the user of today.

## Product Purpose

Meridian is the document pipeline of the Portolan product line and its portal. Requirements
become designs, and designs become work orders: PRD, then FRD, then TDD (technical design
document), then low-level TDD, then work order. Agents write and review each document; code runs
the checks and the gates; the owner approves each step (docs/REQUIREMENTS.md §0, §1).

It exists because the decision of what to build, and how it fits, is the slow part, not the
typing of code. Delay comes from requirements that contradict earlier decisions, designs that
assume an architecture that does not exist, and code that moves away from its design.

Success: the agents produce PRD, FRD, TDD and low-level TDD documents of good quality within a
reasonable budget, and the owner can get the essential points of each document quickly. Quality
comes before speed and cost (owner, 2026-11).

## Positioning

- Each document is checked against what the organization already knows and decided (Binnacle)
  and against what the code really does (Sextant), not only against itself.
- A gate is decided by code first: a deterministic check, then a recorded check, then the owner's
  decision. An agent's opinion never decides a gate (NFR-4).
- Each document has a part for people (prose) and a structured part that only the system writes.
  The gates read the structured part.
- The owner directs and approves. The owner is not expected to write or to read everything.

## Operating Context

- The chain: PRD → FRD → TDD → low-level TDD (one for each component) → work order → ticket.
  A child document starts only from a ratified parent.
- A document goes through rounds: an agent drafts or revises, a review run raises items (each is
  blocking or advisory), the owner replies or accepts, and the owner ratifies when no blocking
  item is open.
- What the owner sees on a document page, top to bottom: the owner brief (a short account of a
  design: what it is, how it works, the decisions that matter, the risks, what is not built),
  then "What needs you" (the items that wait on the owner, the decisions to check), then the
  sections.
- Local-first: one operator, on the owner's own machine or network. Access is by a
  Tailscale-restricted network first; SSO comes later, and not Google, because the operator works
  from China (NFR-7).
- Sibling systems that appear in the product by name: Portolan (the fleet), Binnacle (the store
  of documents, entities and decisions), Sextant (the architecture model from compiled code),
  Waypoint (the control plane that runs agents on work orders), Tradewind (the library for model
  and agent calls).

## Capabilities and Constraints

- Web surface today (apps/meridian-web, Next.js and React): the landing page (Projects, Systems,
  Decisions, Entities), the Projects page (all projects by system, with their progress), the project page (a project is a
  root PRD and the documents under it, with its system, its dependencies and its mark), the new-project form, the
  document page (sections and blocks, the owner brief, "What needs you", items
  with reply and accept, suggestions with a diff, runs, ratify), the Plans page (the dependency
  map, the work queue, the tickets, the coding runs), the work order page (the review brief, the
  pull request, merge, note and close), the Systems pages (the views Systems, Modules and Repos:
  a system is a list of modules that the owner chooses; one system with its modules; the systems and modules that a ratified TDD plans, which the owner confirms) and the
  Settings page. The Decisions and Entities pages are not built yet.
- packages/meridian-ui is the shared component package. It holds only a placeholder today.
- The web tier has no application logic and no data access; each write goes through the API
  (DEC-0009, NFR-6).
- Editor stack decided: BlockNote and Mantine. No AGPL dependency (NFR-2).
- Meridian builds one UI for itself and for the views over the embedded modules. A module UI,
  when one is built, is a React component library with no app shell and no second design system
  (NFR-2a, DEC-0006).
- Terms that must stay as they are: PRD, FRD, TDD, low-level TDD, work order, ratify, item,
  blocking, advisory, suggestion, revision, run, owner brief, "What needs you", Design Decision.
  Item ids have fixed forms (for example `DD-PRI1`, `COMP-PRI-06`, `AC-PRE-001.1`).
- Open, not decided:
  - the reading layout of the document page: the owner finds the detail sections hard to read
    (MERIDIAN-110);
  - the component cut of the document page (MERIDIAN-112);
  - collaborative editing (OQ-1);
  - multi-user roles.

## Brand Commitments

- The name is Meridian. The fleet uses navigation names (Portolan, Binnacle, Sextant, Waypoint,
  Tradewind); these are product names, not a visual theme.
- Voice: text that the agents write for the owner follows ASD-STE100 (Simplified Technical
  English): short sentences, one meaning for each word, an example where it makes a point clear.
  A term that a reader outside the project does not know is explained where it first appears.
  Ids come after the meaning, not in place of it.
- No logo, palette or typeface is fixed.

## Evidence on Hand

- Real documents: the PRD, FRD, TDD and low-level TDDs that the trials produced are in the
  owner's trial databases, not in the repository. The repository has no screenshots and no
  visual-regression images.
- Measured sizes (trial 7): the TDD has 18,577 words; the Meridian web low-level TDD has 16,529;
  its owner brief has 1,058. The owner's reading test of that brief passed ("so much easier to
  read", 2026-11-30).
- The design of each feature is in docs/components/ (for example owner-brief.md,
  what-needs-you.md, readable-items.md).
- There are no customers, testimonials, prices or public claims. Future work must not invent
  them.

## Product Principles

1. The owner cannot read everything. Show what needs the owner first, and let the owner go from
   a short statement to the exact block behind it.
2. Document length is not the problem; finding the essential points is. Do not shorten the
   document for the builder to make it easier for the reader. Give the reader a faster way in.
3. Meaning before ids. A line the owner reads must make sense to a person who does not know the
   project's terms.
4. Code decides state, gates and counts. A model writes and judges text; it does not decide
   whether a gate passes.
5. Quality first, then cost and time.
