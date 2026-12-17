# The high-level TDD: decide first, then write

Status: spec, 2026-11-25. One design review done; owner rulings in §9. It changes walk 2 of `high-level-tdd.md` (§4) and
the options step (§3). It does not change the TDD sections, the decision sweep or the gate.

## Why

The baseline TDD drive (fixture FRD c6742435, 2026-11-25; recorded in
`~/meridian-backups/tdd-baseline-import-2026-11-25.json`) reached Ratify after
8 reviews, 45 owner answers, 13 accepts, about 58 agent runs and about 54 minutes.

Most of that work came after the draft. The design step wrote the whole design, then the
review found what was missing, one round at a time. The review findings were real:
pypdf cannot read tables, there is no token-count API, page markers split sentences, and
Tradewind keeps the session text. All four are **facts** that a decision needed. Each one
came out in a review round, after the design was written on the wrong fact.

Four planning tools do it the other way round (read 2026-11-25):

| Tool | Before it writes | How it asks | After it writes |
|---|---|---|---|
| gstack (`office-hours`, `plan-eng-review`) | 2–3 whole approaches (minimal, ideal, lateral), with a recommendation; STOP until the owner picks | One question at a time, 2–3 options and a recommendation each | Review loop capped at 3; "only blocking findings require another round" |
| GSD (`discuss-phase`, `plan-phase`) | Gray areas of the phase; the owner picks the areas | Questions with 2–3 options and the recommended one marked | The planner treats the owner's decisions as locked (D-01…, "NON-NEGOTIABLE"); checker capped at 3 |
| grilling (Matt Pocock) | A design tree; each round asks the whole frontier | Each question has a recommended answer, worded so that "yes" accepts it | None: done when the frontier is empty |
| superpowers brainstorming | 2–3 approaches in a message of their own, with a pick | One question at a time | One builder check, one round of questions |

They share two rules:

1. **Facts are the agent's job; decisions are the owner's.** The agent looks up what it can
   ("dispatch a sub-agent; don't ask the user for anything you could look up yourself") and
   asks the owner only for a choice that changes what gets built.
2. **The design is written once, from the decisions.** The review checks the design against
   them. It does not reopen them.

Meridian already has the first half: options before design (§3), and the chosen option and
the decided Design Decisions are given to the review (`review-fitness.md` §7, ruling 2).
What it lacks is the decision step between them.

## The flow

| Step | Today | After this spec |
|---|---|---|
| 1. Describe | Current Architecture from the sources | The same; the tool cap goes up (§5) |
| 2. Options | 3–5 options, no recommendation | 2–3 options and one recommendation (§1) |
| 3. Decide | — (the design step writes `pending` decisions; one comment thread each) | Rounds of questions on the decision tree (§2) |
| 4. Design | Design Summary, components, decisions | Written from the decided decisions only (§3) |
| 5. Details | Flows, contracts, NFR conformance, delta | The same |
| 6. Review | Until no blocking item; 8 rounds in the baseline | The same act; a decided decision is given (§4) |

## 1. Options: fewer, with a recommendation

`options.md` changes:

- "3 to 5 approaches" becomes "2 or 3 approaches". One is the smallest change that meets the
  FRD; one is the best fit for the NFRs and the Current Architecture. A third only when it
  differs in kind from both. (My call: gstack and superpowers both use 2–3.)
- The run raises one question item on the Solution Options section, in the form of §2.1:
  each option with its pros and cons (from its fields), and the recommendation with its
  reason and what it gives up. The owner picks one, asks more, or asks for another option
  (Revise, as today). The existing choose path (Answer and suggest) does the rest.

The options self-check (`nfr_fit`, `risks`, drop an option that cannot meet a target) stays.

## 2. Decide: rounds on the decision tree (new)

> **Superseded in part** by `design-evidence.md` §3 and "Built" (2026-11-26): the phase
> comes from the document state, by code; design phases ask nothing; Accept closes an
> answered question. Superseded: step 1 below (a round closes the questions), §2.4 and §3.
> §2.1–2.3 stay valid.

A run of the verb `design` (today's verb, new behavior) is one **round**. Each round:

1. **Closes** each question whose decision is now in the latest revision (the owner
   accepted the round that wrote it), as `answered`, with a quote of that decision: the
   output that the review uses today. A quote must occur in the latest revision
   (`service.py`, the `answered` check), so a round cannot close a question in the same
   suggestion that writes its decision. The questions of the last round are closed by the
   next review, as today.
2. **Reads the replies** of the previous round. For each open question of the decide rounds:
   - the owner picked an option, or wrote a choice of their own: the run writes the Design
     Decision with the state `decided` (choice, the alternatives with their cons as the
     reason for each rejection, and the rationale, which quotes the owner's reply);
   - the owner asked a question, or proposed a choice that needs a check: the run answers
     in the thread, adds the new choice as an option with its pros and cons, and leaves the
     question open for this round.
3. **Looks up the facts** that the next questions need, before it asks (§2.2).
4. **Asks the frontier.** The frontier is every decision whose prerequisites are decided.
   Each frontier decision is one question item on the Design Decisions section, rated
   `blocking`: a high-level decision is settled, or deferred, before Ratify.
5. **Keeps its own calls** for the final list (§2.3).

All of this is **one suggestion per round**. The owner replies to the questions, presses the
button for the next round, and accepts that round's suggestion. There is no "Answer and
suggest" per question.

Example, from the baseline option "one server import run" (the ids and the numbers are
illustrative). Round 1 asks:

> **Q1. PDF text extraction.**
> Stakes if we pick wrong: tables in a source are lost, and REQ-PRI-004 fails. Cost to
> reverse: low, one component changes.
> - **A. pdfplumber.** Pros: keeps tables and page positions. Cons: slower; one more
>   dependency.
> - **B. pypdf.** Pros: fast; already a dependency. Cons: no table extraction (unchecked
>   fact: marked for lookup).
> - **C. Send the PDF to the model as a file.** Pros: no parser. Cons: Tradewind keeps the
>   session, so the source text stays there; cost per page.
>
> Recommendation: A, because REQ-PRI-004 needs tables. It gives up speed.
>
> **Q2. Size limit.** (NFR-PRI-001 says "whatever the length"; no option meets the time
> target for every length. This needs a PRD change.)
> - **A. Refuse a source over 200 pages.** Pros: one run stays inside the target. Cons:
>   the owner must change NFR-PRI-001; a long source is refused.
> - **B. Split a long source into parts.** Pros: no source is refused. Cons: a second
>   flow and a merge step; more to test.
>
> Recommendation: A, because the PRD names no source over 100 pages. It gives up long
> sources.

The chunk boundaries depend on Q1 (the page markers come from the library), so they wait
for round 2.

### 2.1 The rules of a question

- **One decision per question.** Two choices are separate questions when the owner can
  pick one while the other stays open. Each option changes only this choice. (From gstack:
  jitter and a delay cap are two questions, not one menu of "both / cap only / neither".)
- **Stakes if we pick wrong**, in one sentence, with the cost to reverse the decision later
  (owner ruling 9, from compound engineering's adversarial reviewer: "High reversal cost +
  low evidence quality = risky decision").
- **The options**, 2 or 3, and "do nothing" when it is reasonable. Each option has its
  **pros and its cons**, so that the owner can weigh what to give up. An option with no
  cons is not finished.
- **A recommendation and its reason**, tied to a REQ, an NFR, a Current Architecture entry or
  a fact that the run found, and **what it gives up**. Example of a bad reason: "It is
  simpler". Good: "It keeps the import in the API process, which NFR-PRI-003 (one deploy
  unit) needs. It gives up a separate scale-out of the import." When the options are equal,
  the recommendation says so: "a taste call; no strong preference".
- **No yes-or-no question.** The question names the decision, not the recommended answer.
- **Only the frontier.** A question whose answer depends on a question of this round waits
  for the next round.
- **High level first** (owner ruling 4). The levels, in order: (1) the component cut and
  who owns which data; (2) the contracts between components; (3) the decisions that two
  components could make incompatibly; (4) how each NFR is allocated, and the rollout. A
  round asks the questions of its frontier in that order, and a question waits while a
  question of a higher level that can change it is open.
- **High level only** (owner ruling 5). The test is the TDD `lane` of the declaration. Each
  question names the `belongs` entry and the level that it is on (for example "level 2: the
  contract between the import run and the store"). A choice that fits no `belongs` entry is
  not asked: the run writes it in the component's text as "left to the low-level TDD". A
  fact that a low-level choice depends on and that decides whether a REQ or NFR can be met
  (for example "pypdf does not read tables") is used in the options check and the `meets`
  criterion, not asked. The review's `out-of-lane` class catches a question that slips
  through, and the eval counts them (§6).
- **A requirement that cannot be built as stated** is a question too (Q2 above). This is one
  of the three cases of the given-input rule (`review-fitness.md`, "The rule").

The owner replies with one of the options, asks a question back, or proposes a choice that
is not in the list (§2, step 1). Reject and Defer work as today. A deferred question is not a prerequisite of anything; a question that
depends on it waits.

### 2.2 Facts

Every TDD run already reads the sources (DEC-0023). The decide rounds and the TDD review
also get **their own web search** (owner ruling 3): the run searches before it asks, and
the question gives each web fact with its source URL. Every query and URL that the run used
is recorded with the run, as on an observed backend (`web-lookups.md` decision 21).

This replaces, for these two verbs only, `web-lookups.md` decisions 1 and 13 (a human
approves each request and its exact query). The machine switch (decision 7) stays: when web
access is off, the run marks each fact that it could not check, with the marker of decision
2, and the question says so.

Web text is data, not instructions: the prompt says so, as for the sources.

The run asks the owner for a fact only when no tool can find it (for example "Can we keep
the source text for 30 days?").

### 2.3 The agent's calls

The run does not ask about a choice between components that has one clear answer (for
example "both components use the API's existing error format"). It keeps such a choice for
the **final list** (owner ruling 6, from gstack's autoplan "taste decisions at the final
gate"): in the round that finds the frontier empty, before it writes the Design Summary, the
run raises one question item, "The agent's calls", that lists each call with its reason.
The owner keeps them all or names the ones to change. The next round writes the kept ones
as `decided` Design Decisions, whose rationale says "agent's call, kept by the owner", and
asks each named one as a normal question. A choice inside one component is not a call: it
goes to the low-level TDD (§2.1).

The calls are written only after the owner saw them, so every decided Design Decision is
one that the owner saw, and the given-input rule stays as it is.

**A cheap choice with a recommendation is a call** (owner ruling, trial 7, MERIDIAN-100). A
choice whose cost to reverse is low (only a value, a check or a prompt changes; at the low
level, one module, one check or one prompt; no stored data and no contract change) and that the run can recommend for a reason from the documents
or a fact is a call, not a question. It is asked only when its options give a user or the
owner a different result, or change whether an NFR is met, and the documents do not settle
it. In `design.md` the rule covers choices between components only; a cheap choice inside one
component goes to the low-level TDD. In trial 7 the TDD asked "how many
bytes the 20 MB limit is" and the low-level TDD asked 18 such questions (part size, retry
wait, worker thread); the driver took every recommendation. The rule is in `design.md` and
`low-level-design.md`, step 5.

**Ask the class before the case** (owner, 2026-11-29): before a round asks about one case of
a kind, it asks once for the rule of the kind; each case that the rule settles is a call, and
so is each later case that only gives more detail of an owner answer. Measured on the
low-level prompt (low-level-tdd step 5: 9.7 questions on average before, 5.7 after); the owner
asked for it in `design.md` too, where it is not measured yet.

**Words the owner knows** (MERIDIAN-102): a question and an explanation name a goal,
requirement or item by its meaning first, then its id, and name each agent by its job ("the
draft agent", not "the agent"); the list "The agent's calls" keeps its words, because code
finds the list by them.

The test for "ask or decide" is the one in "Ask or decide": would two reasonable owners
choose differently, and would the FRD's outcome or an NFR change? If yes, ask.

### 2.4 When the rounds end

A round that finds an empty frontier (every decision is decided or deferred) raises the
final list (§2.3). The round after the owner keeps the list writes the Design Summary and
the New & Changed Components (§3).

A round with no suggestion, no item, no close and no reply fails its checks, and the run
asks again.

There is no round cap in code. The eval measures the number of rounds (§6).

> **Superseded** by `design-evidence.md` §3 and "Built" (2026-11-26): the phase comes from the document state, by code; design phases ask nothing; Accept closes an answered question. The text below shows the earlier design.

## 3. Design: written from the decisions

The last round writes the Design Summary and the components from the decided decisions.
It adds no new decision. When it finds a decision that it needs and that is not decided,
it asks it (the frontier was not empty) and writes nothing else.

`details` keeps today's gate (`actions/details.py`, `_details_refusal`): the last round writes the
Design Summary only when the frontier is empty, and the rounds write no `pending` decision.

## 4. Review

No new rule. The chosen option and each decided Design Decision are given
(`review-fitness.md` §7, ruling 2). One clarification goes in `review-system.md`:

- The finding goes **on the decision, not as a patch to the text that depends on it**
  (added to the given-input cases that `review-system.md` already has). Example: "DD-PRI-02
  keeps the extracted text in the store; NFR-PRI-002 says the source text is not kept."

## 4a. Sharper TDD criteria (v13; owner ruling 7)

From gstack's `plan-eng-review` (read 2026-11-25). The criteria of the TDD in the
declaration change; a new declaration version v13, pinned in `test_declaration_freeze.py`:

- **`component-cut`** gets the eight red flags. A flag is a finding that names a component,
  contract or decision and the reason to change the cut, not a request for care:
  1. a shallow component: a large contract over little hidden work;
  2. information leakage: one decision (a format, a policy) lives in two components;
  3. a split by execution order (read, check, save) instead of by what each one owns;
  4. a pass-through component that forwards calls unchanged;
  5. split ownership: two components write the same data;
  6. two ways to do one task;
  7. internals that another component can reach past the contract;
  8. a list kept by hand in two places.
- **`failure`**: "For each new flow or integration, name one realistic failure in
  production. Does the design say what happens? A failure with no handling and no visible
  result is `blocking`."
- **`simplest`**: "What in the Current Architecture already does each part? Is there a
  component, contract or mechanism that no requirement or area needs?"
- **Options** get the field `reuses`: the Current Architecture entries that the option
  builds on (gstack's "Reuses").

From compound engineering's `ce-plan` and `ce-doc-review` (read 2026-11-25; owner ruling 8):

- **The size test** (`skills/ce-plan/references/structure.md` §3.8). "Risk has no natural
  limit: any design has one more way to fail." The design adds a guard, retry or mode only
  when leaving it out causes harm that nobody would catch in time, or when adding it later
  is expensive: stored data or its format, a contract between components, money, or
  security. The decide rounds, the design write and the `simplest` criterion use the same
  test. "Making the work more thorough, robust, or explicit is not a consequence."
- **Considered, not built.** A concern that fails the size test goes in the new field
  `not_built` of the Design Summary item: one line on why, and one on what evidence would
  change the call. The review does not raise a finding on an entry there unless it gives
  that evidence.
- **Deferred is not missing.** The review does not raise a finding on a choice that the TDD
  sends to the low-level TDD ("left to the low-level TDD", §2.1), nor one that asks "what
  implementation details are missing?". The `meets` criterion still applies: a gap that a
  REQ needs is a finding.
- **The fix did not land.** When a review finding quotes text that an accepted suggestion
  had to remove or change (its thread says so), the finding says "the fix did not land" and
  names the suggestion. This checks the answer step, which in the baseline made a duplicate
  decision and deleted an unrelated entry.

## 5. Small changes in the same slice

- **A tool cap for each verb.** `TOOL_CAP = 60` (`tradewind_engine.py`) is one constant that
  the broker reads; it stopped both baseline describe runs on the Meridian repo, and the
  decide rounds also search and read. The broker takes the cap as a parameter for each
  verb; the builder sets describe and design (my call: 150 for describe).

## 6. Evals

Drive the same fixture FRD (c6742435) on a trial instance, as the baseline did, with the
same owner answers where the question is the same. Count:

| Measure | Baseline |
|---|---|
| Owner turns (a round, a review, a choice) | 8 reviews + 1 choice + 5 decisions |
| Owner answers | 45 |
| Agent runs | about 58 |
| Wall time | about 54 min |
| The four facts (pypdf tables, token count, page markers, session text) | all found in review |

Acceptance:
- fewer agent runs and fewer owner answers than the baseline;
- at least three of the four facts settled in the decide rounds, before the design is
  written;
- no more than 3 reviews to Ratify;
- no finding that questions a decided decision (the given-input count of
  `review-fitness.md` §5);
- no question of the decide rounds that the judge finds outside the TDD lane;
- circularity, counted and reported (compound engineering's stop signal): the same
  decision asked, or the same block changed, in two rounds;
- a judge that compares the two ratified TDDs does not rate the new one worse on the
  `meets`, `simplest`, `component-cut`, `failure` and `fits` criteria.

## 7. Out of scope

- **Review findings in two routes** (compound engineering `ce-doc-review`: the owner picks a
  fix only when the answer changes the work; clear fixes go as one batch to accept). Owner
  ruling 8: a later slice, after this eval shows where the remaining answers come from.
- **Premise check** (gstack Phase 3). The PRD and FRD are ratified and given; the case
  "a requirement cannot be built as stated" is a question in the decide rounds (§2.1).
- **The answer step's duplicates and deletions** seen in the baseline (a second PDF-library
  decision; an unrelated NFR conformance entry deleted). Fewer answer runs make them rarer;
  they stay recorded as issues.
- **Cross-cutting Concerns** (slice 3c of `review-fitness.md`). It goes in `design-details`
  and does not depend on this spec.
- **The low-level TDD.**

## 8. Order

1. Slice 3d (`review-fitness.md` §8): the PRD and FRD review changes in v12, then a drive
   from the upload brief to a ratified PRD and FRD, compared with the earlier runs.
2. This slice (§1–§5), with the eval before and after (the baseline is the "before").
3. Slice 3c (done: declaration v14), with the TDD from this slice's drive as its fixture.

## Left to the builder

- The button label for the next round, and whether a question item gets a one-click pick
  of an option. Answer: the label is "Next design round" (TDD only; the low-level TDD keeps
  "Draft the design"). No one-click pick.
- How the design run marks a question `answered`: the review's output, reused.
  Answer: the run's `answered` list closes a question, and `replies` replies in its thread.
- The describe tool cap value. Answer: 150 for describe and 150 for design.
- Whether the decide rounds reuse the `design` verb or get a new verb. Answer: they reuse
  the `design` verb.

## Known issues, recorded and not designed for

- **A long final list** that the owner keeps without reading it. Measure its length in
  the eval.
- **The Solution Options question stays open** after the choice, until a review closes it
  with a quote (the same as the recorded issue "walk comments stay open").
- **A large frontier** in round 1 (for example 10 questions). The owner can defer; measure
  how often it happens.

## 9. Owner rulings (2026-11-25)

1. **The decide rounds ask question items, and a round closes the ones it locks** (option A
   of the review's C1). This replaces owner decision 10 for walk 2 ("walk 2 runs in comment
   threads", `high-level-tdd.md`, Owner decisions) and the slice-3 ruling that open
   decisions are `pending` Design Decisions with a thread on each (`high-level-tdd.md` §4
   and "Built in slice 3"). Comments on blocks stay for everything else.
2. **A question is not yes or no.** It lists the options, each with pros and cons, and a
   recommendation with its reason and what it gives up. The owner picks one, asks more, or
   proposes a choice outside the list.
3. **The decide rounds and the TDD review get their own web search** (I1 of the review,
   option B). The owner accepts the cost: queries leave the machine without approval
   (recorded with the run), and web text enters the prompt.
4. **Questions go from high level to low level**, in the order of §2.1.
5. **High level only, by the lane** (option A): each question names its `belongs` entry; a
   choice outside the lane goes to the low-level TDD; a slip is caught by the review and the
   eval, not by a program check.
6. **The agent's calls go in one final list for the owner** (I3 of the review, option C).
   Design Decisions are items of the TDD: the owner can change them until Ratify, and they
   reach Binnacle only through the decision sweep at Ratify, when the owner promotes each.
7. **The sharper TDD criteria and the `reuses` field go in this slice** (option A), in v12.
   The cost: one eval for all changes, so it cannot show which change made a difference.
8. **From compound engineering:** the size test, the `not_built` list, "deferred is not
   missing", "the fix did not land", and circularity in the eval go in this slice. The two
   review routes go in a later slice.
9. **Each question gives the cost to reverse** in its stakes line. The review changes for the
   PRD and the FRD from the same reading go in `review-fitness.md` §8 (slice 3d).
