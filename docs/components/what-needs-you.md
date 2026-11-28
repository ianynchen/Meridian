# What needs you (MERIDIAN-93)

Status: design, 2026-11-28.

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

The rule: a rationale with "agent's call" is a call; one that starts with an 8-character hex ref
and a colon is an answer; any other is "decided with no question".

## 3. Design

A view at the top of the document page, "What needs you". Code and page only: no agent session,
no new stored data, no migration.

### 3.1 Waiting on you

The open items that gate ratification (the gate's own list), first, each with its readable
explanation when it has one (readable-items.md); then the open questions. Each line links to the
item.

### 3.2 Decisions to check

Every decided Design Decision, in one table: its id, its question, the first sentence of its
choice, and its origin. Sorted by origin, in this order:

1. **Decided with no question:** a rationale with no question ref and no "agent's call". Shown
   as "decided by the design; never asked".
2. **Agent's call:** "agent's call, kept by <actor> on <date>", where the actor and the date come
   from the accepted "The agent's calls" item (its state reason, for example "accepted by
   human:ianynchen").
3. **An answer:** "answered by <actor>", from the question thread that the ref names; the
   first sentence of the answer.

Each row links to the decision's block. To change a decision, the owner uses what exists today:
a comment on the block, or a reply that names the call. This view adds no new action.

For a low-level TDD the table also shows the parent TDD's decisions that its own text cites by id
(for example DD-PRI-03), marked "from the TDD". Example: the Import service cites DD-PRI-03 in
its design summary, so the owner sees the "one import at a time" decision on the child's page,
where its cost shows.

### 3.3 Everything else

The sections stay on the page as today, but start folded, each with its title and its number of
items (for example "Integration Scenarios (43)"). The Design Summary and the "What needs you"
view start open. The page remembers the open sections for each tab (session storage; a
convenience, not stored data).

### 3.4 Where the code goes

- A pure function in `apps/meridian-web/src/lib/` (beside `decisionsNote` and `documentTree`):
  `decisionOrigins(blocks, items)` returns each decision with its origin, actor and date. A unit
  test covers each origin, with rationales copied from the trial-6 documents.
- The parent's decisions come from the parent document, which the page can already load
  (`getDocument`).
- A component for the view in the document page.

### 3.5 Trials: a stand-in is named

In a trial, the driver who answers for the owner runs with its own operator id,
`operator = "human:trial-driver"`, in the trial's config. Then the view says "kept by
human:trial-driver", and the owner knows which decisions nobody real has checked. The RUNBOOK's
trial notes say so.

## 4. Measure

1. Unit tests: every origin, on the rationales of the three trial-6 documents (counts as in §2).
2. The owner opens the trial-6 Import service page (a trial copy) and says whether DD-PRI-03 and
   DD-PRI1-08 stand out within a minute. Target: yes for both.

## 5. Known limits

- The origin is read from the rationale text. A rationale that a writer phrases another way falls
  into "decided with no question", which is the safe side: it asks for a check.
- A decision that a later answer changed shows its last origin only.
