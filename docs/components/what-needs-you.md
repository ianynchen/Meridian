# What needs you (MERIDIAN-93)

Status: built, 2026-11-28.

## 1. Why

A low-level TDD is long because a coding agent builds from it: the trial-6 Import service has
12,408 words, 44% of them integration scenarios. That content is needed. But the owner drives the
process, and must see first the parts that need a human.

In trial 6 the worst problems came from decisions, not from text. The parent TDD's DD-PRI-03
("one import at a time in one API process", a stand-in's answer) caused 7 of the 20 gold-set
items that the owner rated blocking. DD-PRI1-08 ("one asyncio.timeout … wraps the whole job",
"agent's call, kept by the owner") caused 3 more. The owner would have changed both decisions,
if the page had shown them.

## 2. What exists

- The rounds list the agent's calls in one question item, "The agent's calls" (class
  `agent-calls`, tdd-decide-first §2.3). The owner keeps all of them with **Accept**, or names a
  call in a reply to ask it. A kept call is stored as a decided Design Decision whose rationale
  says "agent's call, kept by the owner".
- An answered question becomes a decided Design Decision whose rationale starts with the first 8
  characters of the question's ref, then "the owner replied" or "the owner chose …".
- A design phase decides a new choice by itself: "a new choice that the design needs is a
  decided Design Decision with its reason" (RUNBOOK). Nobody is asked.

Trial-6 counts (decided Design Decisions):

| Document | Answers | Agent's calls kept | Decided with no question |
|---|---|---|---|
| Import service (low-level, rev 8) | 3 | 7 | 3 |
| Import mapper (low-level, rev 59) | 11 | 7 | 6 |
| Import TDD (rev 37) | 15 | 11 | 1 |

The rule (§3.2): an answer first, then a call, then none.

## 3. Design

A view at the top of the document page, "What needs you". Code and page only: no agent session,
no new stored data, no migration. Three small API fields (§3.4).

### 3.1 Waiting on you

One short line for each open item that gates ratification: its rating, and the first sentence of
its explanation's "In plain words" (readable-items.md), or of its note when it has no
explanation. Each line links to the item in the existing Items list, which stays where it is: the
view does not show the items twice. Then the open questions, the same way.

The page knows which items gate from a new `ItemOut.gates` (bool), set on the server from the
ratings of the latest revision's declaration, as the gate itself does: every rating whose
`ratification` is not `none` gates (`refuse` and `acknowledge`).

### 3.2 Decisions to check

Every decided Design Decision, in one table: its id, its question, the first sentence of its
choice, and its origin. The Clarifications of a document are rows of this table too (plan
clarifications §3): the origin is "answered by the owner", "agent's call, kept by the
owner" or "a fact from a source". On a plan, the table has only these rows (the decisions
of the design are checked at the design), and it is folded when it has more than 10 rows. Sorted by origin, in this order:

The origin rule, in this order (the first that matches wins):

1. **An answer:** an 8-character hex token in the rationale matches the id prefix of a question
   item of this document (code checks only that the rationale holds the ref, not that it starts
   with it). Shown as "answered by <actor>", with the first sentence of the answer. The actor
   comes from a new `ItemOut.reply_authors` (list of the authors of the replies). This also covers
   a call that the owner named in a reply, which is asked again as a question, and whose answer can
   mention "agent's call".
2. **Agent's call:** the rationale says "agent's call" (no case, with `'` or `’`, as the runner's
   own test). Shown as "agent's call, kept by <actor>", where the actor comes from the state
   reason ("accepted by human:…") of the accepted "The agent's calls" item; when more than one is
   accepted (a reject or a deferral raises the list again), the newest by `created_at`. No date:
   Meridian does not store when an item is accepted.
3. **Decided with no question:** anything else. Shown as "decided by the design; never asked".

Rows are sorted 3, 2, 1: the never-asked decisions first.

Each row links to the decision's block. To change a decision, the owner uses what exists today:
a comment on the block, or a reply that names the call. This view adds no new action.

For a low-level TDD the table also shows the parent TDD's decisions that it cites, marked "from the
TDD": the decisions in its `follows` field (the structured ref to `tdd.design-decisions`), and the
decision ids found in its text. The decision's text comes from the child's `parent_passages`
(the ratified parent revision that the child is built against); the parent's items (from
`getDocument`) give only the origin. Example: the Import service cites DD-PRI-03 in
its design summary, so the owner sees the "one import at a time" decision on the child's page,
where its cost shows.

### 3.3 Everything else

Only the document's sections under "Saved revision" fold. Suggestions, Items and Ratify stay
open, because a waiting suggestion must not be hidden. Each section starts folded, with its title
and its number of items (for example "Integration Scenarios (43)"); the Design Summary starts
open. A link from the view opens the section first and then scrolls to the block (each block gets
an `id` anchor); it does not depend on a `#hash` opening a fold. The page remembers the open
sections for each tab (session storage; a convenience, not stored data).

### 3.4 Where the code goes

- A pure function in `apps/meridian-web/src/lib/` (beside `decisionsNote` and `documentTree`):
  `decisionOrigins(blocks, items)` returns each decision with its origin, actor and date. A unit
  test covers each origin, with rationales copied from the trial-6 documents.
- The parent's decisions: `follows` and the text ids, `parent_passages` for the text,
  `getDocument(parent)` for the origin.
- API: three fields, `ItemOut.gates`, `ItemOut.reply_authors` and `ItemOut.created_at`;
  openapi.json and the generated web types. `created_at` is needed because the keeper of the
  agent's calls is the newest accepted "The agent's calls" item (§3.2), and the items list is
  sorted by state, section and rating, not by time.
- A component for the view in the document page.

### 3.5 Trials: a stand-in is named

In a trial, the driver who answers for the owner runs with its own operator id,
`operator = "human:trial-driver"`, in the trial's config, on its own API instance (one config
gives one operator for each API process; the owner's own actions on that instance would also show
as the driver). Then the view says "kept by
human:trial-driver", and the owner knows which decisions nobody real has checked. The RUNBOOK's
trial notes say so.

## 4. Measure

1. Unit tests: every origin, on the rationales of the three trial-6 documents (counts as in §2),
   and an answer whose text mentions "agent's call".
2. The owner opens the trial-6 Import service page (a trial copy) and says whether DD-PRI-03 and
   DD-PRI1-08 stand out within a minute. Target: yes for both.

## 5. Known limits

- The origin is read from the rationale text. A rationale that a writer phrases another way falls
  into "decided with no question", which is the safe side: it asks for a check.
- A decision that a later answer changed shows its last origin only.
