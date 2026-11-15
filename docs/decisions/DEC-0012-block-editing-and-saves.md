---
id: "DEC-0012"
title: "The operator may edit block text, and a save makes a revision"
status: accepted
date: 2026-11-15
deciders: [human:ianynchen]
domain: architecture
subjects: [component:meridian, component:meridian-web, concept:bootstrap]
supersedes:
  - {id: "DEC-0011", part: "ruling 1's bar on the operator typing document text, and the accept step in ruling 3's revision flow (accept/reject per agent round becomes proposal, save and reject); every other ruling stands"}
---

# DEC-0012 — The operator may edit block text, and a save makes a revision

## Context

DEC-0011 (authoring by direction) ruled that the operator types briefs,
comments and reasons, never document text, and that accepting a proposed
revision is the act that makes it the current draft. Designing the storage
piece surfaced two cases that rule serves badly:

1. **Substance right, wording wrong.** The agent proposes text the operator
   mostly agrees with. Under direction-only, the only levers are rejection or
   another direct-and-redraft round — and the rejection model deliberately
   limits the agent to one counter-response, so a wording disagreement can end
   with no path forward except living with text the operator doesn't like.
2. **A decision ceremony per round.** Treating every agent round as a revision
   needing accept/reject forces a formal decision on drafts the operator only
   means to iterate on.

## Decision

1. **The operator may edit a block's text directly.** Plain text, one block at
   a time (a narrative paragraph, or a field of a structured item). This is
   deliberately not a rich editor: BlockNote and the OQ-1 spike stay deferred,
   and document structure (sections, item shapes) still comes only from the
   declaration. Every save runs the same deterministic checks whatever the
   author, and model review reads human-authored blocks like any others.
2. **Agent output lands as a proposal; a save makes a revision.** A proposal is
   stored (it must survive a closed browser and FR-1.15's checks run on it) but
   is not part of the document's history. Further direction supersedes the live
   proposal; at most one proposal is live per document. **While a proposal is
   live, the document is locked to independent edits**: it is settled by a
   save (operator block-edits may ride on top) or a rejection, never raced. A
   **save is the operator's act alone** — agents produce candidates, humans
   make history, the same line ratification draws — and promotes the live
   proposal to the next immutable revision. An explicit rejection of a
   proposal records a typed reason. Comments, reasons and briefs never create
   revisions.
3. **Provenance is recorded where it is true.** Each block carries
   `authored_by` (who last wrote its text); each revision carries `saved_by`,
   always a human.
   A revision may therefore be mixed-authorship, and "what did the human write,
   as opposed to approve" stays a query (P-5).
4. **Editing is a third way to settle a review item.** Accept and reject (with
   its typed reason) keep their meanings; an operator edit of the anchored
   block closes the item as *edited*, with the reason auto-recorded as a
   reference to the edit. The agent's one-response right applies only to
   genuine rejections. A `question` item offers answer-or-reject only — there
   is nothing to accept about a question.
5. **Ratification is unchanged** (FR-1.7): a gated act on a saved revision,
   never a revision itself.

## Reasoning

Direction-only authoring put every wording disagreement through the rejection
machinery, whose one-counter-response limit exists for substance disputes; the
operator was left without a clean exit exactly when they agreed with the agent.
Block-level plain-text editing resolves that class directly, keeps provenance
honest by recording it per block, and leaves the gates untouched because every
save — whoever typed — passes the same deterministic checks. Restricting saves
to the operator keeps the line the pipeline already draws at ratification:
agents produce candidates, humans make history.

## Options considered

- **Keep direction-only (DEC-0011 as ruled).** Rejected: the
  substance-vs-wording case has no clean exit, and the cost lands on the one
  human the tool exists to serve.
- **A rich editor now.** Rejected: the OQ-1 spike (BlockNote/ProseMirror/Yjs)
  is real engineering the MVP doesn't need; block-level plain-text editing
  captures nearly all the value at a fraction of the surface.
- **Operator edits as suggestions the agent must apply.** Rejected: a
  round-trip through the agent to apply text the human already wrote adds
  latency and a failure mode, and blurs provenance instead of recording it.

## Consequences

- REQUIREMENTS FR-6.4 and ARCHITECTURE §6's surface description are restated:
  the operator directs *and may edit block text*; FR-1.8's serialization rule
  is restated by the storage design (normalized content, not stored markdown).
- The browser surface (piece 5) gains per-block text editing and the
  proposal/save flow; the PRD assistant (piece 4) keeps its rejection
  behaviour, minus wording disputes, which stop being rejections.
- The storage schema records proposals, per-block authorship and the *edited*
  item state (docs/components/document-storage.md).

## Revisit triggers

- Block-level plain-text editing starts growing structure-editing features
  (reordering sections by hand, free-form blocks): that is the editor DEC-0010
  deferred, and it goes back through OQ-1.
- A second operator arrives: concurrent edits and proposal supersession need
  more than "at most one live proposal".
