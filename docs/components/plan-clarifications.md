# Clarifying questions at plan time

Status: accepted by the owner (2026-12-01). Built: the two sections and the amendment rule
(§3, §4; declaration v20), the plan run that asks or writes, and the copy of a design
answer into the low-level TDD at the ratification of the plan (§5, §8; declaration v21).
The executor pass asks the owner about a gap (§5, §8). §8 says how the build differs
from §4 to §6. It changes `docs/components/plan.md` §3, §4, §5.3 and §5.5.

## 1. Why

The first plan design said: "the planner cannot ask anyone", and "a plan decides nothing:
each gap is a finding on the low-level TDD". The reason was a problem of trial 7: an agent
made a choice with no word to the owner.

The plan trial of 2026-12-01 showed the cost. The planner and the executor pass found gaps
in a ratified design. Each gap opened the design again, and each opening started a full
review, which found new points (MERIDIAN-119). The owner asked why the work was on the
design again and not on the plan.

The other systems do not forbid questions at plan time (`docs/research/plan-formats.md`
§8; GSD, Spec Kit, Compound Engineering, gstack, superpowers). They agree on three rules:

1. A fact is looked up, not asked.
2. A real choice goes to the person, with options and a recommendation.
3. A small free choice is made by the agent and written down. It is never made in silence.

The lesson of trial 7 is rule 3, "no silent choice". It is not "no choice".

Owner decisions (2026-12-01):

- Clarifying questions at plan time are allowed.
- An answer about the design goes into the low-level TDD, in a new section, because the
  low-level TDD is read again later. An answer about the code stays in the plan.
- An amendment that does not change the design is accepted, and the low-level TDD stays
  ratified. An amendment that contradicts the low-level TDD is possible; the low-level TDD
  then goes back to ratification.

## 2. The three kinds of a gap

The planner, and the executor pass, sort each gap:

| Kind | What it is | What happens | Example from the trial |
|---|---|---|---|
| A fact | A thing that a source can show: the code, a library, a file format | The agent looks it up and writes it with its source. When it cannot, it writes the rule with the words "not checked against a source" | "Which key of a PDF annotation holds its text?" |
| The agent's call | A choice where any reasonable answer gives a correct build | The agent decides and puts it on one list. The owner keeps the list with one accept, or names the calls to discuss | "What is the format of the log line?" |
| A question | A choice that changes what a user, an operator or another component gets | A question item for the owner, with options and a recommendation. The plan waits | "18 scenarios need other components. Which component proves them?" |

The list of calls is the mechanism that a design round has today ("The agent's calls").

## 3. Where an answer is kept

One test decides: who needs to know this after the work order is merged?

| The answer matters to | Home | Example |
|---|---|---|
| Another component, an operator, a later plan, a person who changes the component | The low-level TDD | "The log line is `code=… extension=… bytes=… duration=…`": a test of another work order reads it, and an operator reads it |
| Only the coder of this work order | The plan | "The port is one file, not a package" |

The two documents get a section **Clarifications**. One entry:

| Field | Content |
|---|---|
| id | `CL-{prefix}-NN` in a low-level TDD, `PC-{prefix}-NN` in a plan (a plan has the prefix of its low-level TDD, so the two forms must differ) |
| `about` | The item that the entry adds detail to: an item of the low-level TDD, or a work order |
| `question` | The gap, in one sentence |
| `answer` | The rule, with the exact names, texts and order that a builder must use |
| `source` | `owner` (an answered question), `call` (a call that the owner kept), or `fact` (with its source, or "not checked") |

A work order names the clarifications that it must keep, as it names Design Decisions
today: the entries of the low-level TDD in `follows`, the entries of its plan in `keeps`. So the coding agent gets them with its work order.

The planner proposes the home of each entry. The review of the plan checks it (a design
answer in the plan is a finding). The owner sees the home with the question and can move
it.

## 4. The amendment rule of a low-level TDD

A save of a ratified low-level TDD that only adds entries to Clarifications is an
**amendment**. The low-level TDD stays ratified. Three checks, all before the save:

1. **Code:** the save changes no other section and no other entry.
2. **The owner:** the owner answered the question, or kept the call.
3. **A model:** the answer does not contradict the low-level TDD. The check gets the entry
   and the item that it is `about`, with the items that this item names, and answers yes
   or no with a quote.

When check 3 says "contradicts", the entry is not saved as a clarification. It becomes a
finding on the item, and the owner decides: change the answer, or change the design. A
design change goes the normal way, and the low-level TDD goes back to ratification.

Example of an amendment: "the log line is `code=… bytes=…`", where the design says only
"the adapter writes a log line". Example of a contradiction: "the converter does not log a
failed conversion", where the design says that it logs each outcome.

What an amendment does to the other documents:

- The plan that asked reads the new entry at once.
- A plan that is ratified goes back to draft, as for each new ratification of its parent:
  it must take up the new entry. (The first text of this design said that no child goes to
  draft. As built, an amendment is a new ratification of the amendment revision, by the
  owner who accepted the entry, with the same pin of the TDD. So no state rule and no
  migration changes. Only a run of the plan itself adds a clarification, and that plan is a
  draft then, so the case is rare.)
- A sibling design can read the entry, as it reads the ratified design today.

The section must not become a second design. When the low-level TDD is next changed for a
real reason, the design run puts each entry into the item that it is `about` and removes
the entry.

## 5. The plan run with questions

The plan run gets rounds, as a design run has:

1. **Rounds.** The planner reads the low-level TDD and sorts each gap (§2). It looks up the
   facts. It raises each question as a question item on the plan, and the list of its
   calls. It writes no work order while a question is open or the list is not kept.
2. The owner answers each question, and keeps the list or names calls to discuss.
3. **Write.** The planner writes each answer and each kept call as a clarification, in its
   home (§3), and then the Plan Summary and the work orders. The clarifications of the
   low-level TDD are saved by the amendment rule (§4).

When the planner has no gap, the first run writes the plan, as today.

The executor pass keeps its three piles, with one change:

| Pile | Today | After |
|---|---|---|
| `answered` | No item | No item |
| `agent-call` | An advisory item on the work order | A call on the list, with its home (as built, §8: one list for each review; each kept call has the home `plan`) |
| `parent` | A blocking finding on the low-level TDD | A question item on the plan for the owner, with the proposed call. The answer becomes a clarification (as built, §8: the pile `owner`; `parent` stays for a fault) |

A fault of the design stays a finding on the low-level TDD: two items that do not agree, or
a scenario that no component can prove. That is not a gap; the design is wrong.

The review-fix loop does not change. A question for the owner is not a blocking finding, so
it starts no fix round.

## 6. What code changes

| Part | Change |
|---|---|
| Declaration | A new version: the section Clarifications in `low-level-tdd` and in `plan`; `follows` of a work order can name its entries |
| Plan run | Rounds: the phase from the open questions and the kept list, as `_design_phase`. The check `plan-asks` goes; a question item on the plan is allowed in a round |
| Prompts | `plan.md`: the three kinds in place of "you cannot ask anyone"; `review-executor.md`: the pile `parent` gives a question. `plan-fix.md`: no change |
| Service | The amendment save: a save by the engine of entries that the owner accepted, with the three checks of §4 |
| State | No change: the accept of an amendment records a ratification of the new revision (`AuthoringService._ratify_amendment`). The revision has the note "Amendment: N clarification(s) added" |
| Low-level design run | It puts the open clarifications into their items when it next changes the design |
| Web | A question on a plan shows its home; the Clarifications section shows as each section |

## 7. Open for the owner

1. **The contradiction check is a model's answer.** It is the one place where a model
   decides if a ratified design stays ratified. Proposed: accept it, because the owner has
   answered each entry by then and sees the entry with the item. The other way is no check:
   then the owner alone judges.
2. **Who can accept the list of calls.** Proposed: one accept keeps the whole list, as for a
   design round.
3. **Facts marked "not checked".** Proposed: they are saved as clarifications with that
   mark, and the coding agent must check each one before it builds. The research work
   (MERIDIAN-117) will lower their number.

## 8. As built (2026-12-01)

The build keeps the rules of §2 to §4 and uses less machinery than §5 and §6 name.

**One run asks or writes.** A plan run has no stored phase. Its output is one of:

- question items on the plan (each note ends with `Home: design` or `Home: plan`), with the
  list "The agent's calls" as one more question item, and no suggestion; or
- one suggestion with the Clarifications, the Plan Summary and the work orders.

When an output has a question item and a suggestion, code keeps the questions and drops
the suggestion (the first trial refused the mix, and the planner then dropped its questions
to write the plan). Code refuses an item on the plan that is no question (`plan-asks`), a
question with no home (`plan-home`) and a plan that does
not record an accepted question (`plan-clarification-missing`: the label of a new
clarification starts with the first 8 characters of the id of the question). A plan run
does not start while a question on the plan is open; the document read gives
`can_plan: false` then.

**All clarifications are written in the plan.** A clarification of a plan has the field
`home` (v21). The planner writes each answer and each kept call in the Clarifications of
the plan, and a work order names them in `keeps`. So the coding agent gets all of them
from one document.

**The low-level TDD gets its copy at the ratification of the plan.** When the owner
ratifies the plan, code copies each entry with the home `design` into the Clarifications
of the low-level TDD (a new `CL-` id, no `home`), as an amendment by that owner: the
low-level TDD stays ratified, and the plan pins the new ratification. An entry that the
low-level TDD has is not copied again.

How this meets the three checks of §4:

1. Code: the copy adds entries only.
2. The owner: the owner answered the question or kept the call, and ratifies the plan.
3. A model: the review of the plan (a different model can do it) has the criterion
   `no-design`, which asks for an entry in the wrong home and for an entry that contradicts
   the low-level TDD. A blocking finding stops the ratification. There is no second check.

The cost: a sibling design sees the entry only after the plan is ratified, not when the
owner answers.

**The executor pass asks the owner.** In the review of a plan, the pile `owner` is for a
gap: Meridian raises a blocking question item on the work order, with the proposed call
and the line `Home: design` or `Home: plan`. The design is not opened. The pile `parent`
stays for a fault of the design (two items that do not agree). The owner replies, starts
the answer run on the question (it writes the clarification and names it in `keeps` of the
work order), accepts its suggestion and accepts the question. The fix loop does not take
a question. The gate of a plan counts: each accepted question needs an entry of
Clarifications with the source `owner`, so an answer that is only in its thread holds the
ratification.

Trial of 2026-12-01 (the plan of "Draft runner", Sonnet writes, Opus reviews): four
reviews gave 5, 1, 1 and 0 questions. Each answer run took about 20 seconds. The plan was
ratified with 7 clarifications, 4 of them copied into the low-level TDD, which stayed
ratified. Open point from the trial: a question on a work order that a fix run deletes is
withdrawn with it.

**The calls of the coding agent are one list (MERIDIAN-121).** In the first trial, the
calls were single advisory items, and each review raised them again in other words: 13,
then 35, 52, 68 open items. No call reached the coding agent. Now:

- The review puts all `agent-call` entries of one executor pass on one advisory question
  item, "The agent's calls", one line for each: the work order, the question and the call.
- The page shows each call as a check box, none selected at the start. The owner keeps the
  selected calls (the accept takes their numbers); a call that is not selected is not
  written. With no numbers, the accept keeps each call.
- When the owner accepts the list, code (no model) writes each kept line as an item of
  Clarifications with the source `call` and the home `plan`, and adds it to `keeps` of its
  work order. So the coding agent gets each kept call. The save opens no review request.
  To change a call, the owner changes its entry in Clarifications. A line whose work
  order is gone (a fix run removed it), or whose text names an id of no item, is not
  kept; the note of the revision gives the count.
- The sort has the pile `asked`: the question is one that an item of the plan asks
  already. The entry names the item, code checks that it is an open question or finding of
  the plan, and nothing is raised. For a closed item the entry is `answered`, with a quote
  of the clarification.

Trial of 2026-12-01 (the plan of "Authoring service"): review 1 gave one list of 25 calls
and 4 questions; one accept wrote 25 clarifications on 11 work orders. Review 2 gave 2
questions and one list of 12 new calls. The other advisory items stayed at 7 to 9.

The fix run of the review-fix loop can change a clarification (its `home`, the words of
its `answer`). It cannot delete one.

Known limits (recorded as issues, not built):

- An entry is copied one time, by its question and answer. When the owner changes the
  answer of a copied entry and ratifies the plan again, the low-level TDD gets a second
  entry, and the first one stays.
- The owner changes a home by a reply; no button moves a question.
- A question that the owner rejects is not shown to the next run, so the planner can ask
  it again.
