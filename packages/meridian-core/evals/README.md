# Prompt evals

These scripts measure the assistant's prompts with a real model. They are not tests: they
call the model on the owner's Claude subscription, so pytest does not collect this folder
and the gate and CI never run it. Run them by hand, before and after a prompt change, and
compare the numbers.

| Script | What it measures |
|--------|------------------|
| `review_eval.py RUNS OUT.json [clean|frd|frd-clean|prd-import|prd-import-clean]` | E1. A review of a PRD with five planted defects: which defects it finds, the other findings (real or noise, by a judge), and in a second round after one fix, the new findings on blocks that did not change. `clean` reviews the same PRD with the five defects fixed, round 1 only: does the review stay quiet on a good document? `frd` reviews the ratified PRD-import FRD (five real defects (D2–D6) and one planted conflict (D7)); `frd-clean` reviews it with all six fixed. Both are round 1 only. `prd-import` reviews the ratified PRD-import PRD with two planted defects added (P1 a goal that does not follow from the problem, P2 an NFR that names a persona that is absent) and two real ones (P3 a metric with no cheap measure, P4 no cover for a hostile or malformed file); `prd-import-clean` fixes all four. Both are round 1 only. Every mode also counts `questions_given`: the findings that question given input (a PRD context section, or the parent of an FRD). |
| `draft_eval.py ARM RUNS OUT.json` | E2. A PRD from a thin brief, against a simulated owner's hidden intent. `ARM` is `draft-first` (today, DEC-0011 ruling 5), `ask-first` (one ranked round of questions before the draft) or `interview` (one question at a time, each after the earlier answers, at most 10). Both arms end after the owner answers the draft's items and one revise. A judge counts facts correct, wrong and missing, and invented specifics, flagged by an item or not. It also counts the goals that are features, the metrics that need a manual audit, and the quality areas with no cover. `frd` extracts the FRD of the ratified PRD-import PRD, drafts each feature's details and accepts every suggestion; a judge counts the ACs that restate a PRD metric, the ACs that are slow to check, the ACs that are not a direct outcome of their requirement, twin ACs, the requirements to merge, and whether size limit, cancel and concurrent imports are covered, asked or absent. |
| `drive_eval.py prd\|frd RUNS OUT.json` | E3. The cost to an open Ratify gate, on the owner's real path. Each round requests a review when none is open, runs it and reads the gate; when it is closed, a simulated owner answers each open item from its intent (a reply, then the answer run, its suggestion accepted) or rejects it with a reason. At most 20 rounds, then one more review and gate, so the answers of round 20 count (`final_review`). The drive has its own cap of 3 hours. A run whose gate stays closed with no open item (for example a completeness reason) reviews again each round until the cap, then ends without Ratify; `final_reasons` shows why. A failed owner turn ends the drive with an error and loses its record; rerun it (a known limit of this by-hand tool). It counts `review_rounds` (every review round with an owner turn, also one where the owner had nothing to answer; the last review and gate is `final_review`, not a round), answers, rejects, failed answer runs, `agent_runs` (the document's runs: `prd` the draft, the reviews and the answer runs; `frd` the detail runs, the reviews and the answer runs; the extract run is on the PRD and is not counted) and the wall time of the drive (not of the judge), and whether the document was ratified (else the gate's reasons). Each pass (the last review included) adds a record to `rounds`: the new findings of its review (each with its class, rating, whether its block is unchanged since the previous review read it, and whether a relevance judge finds it a real problem, with the reason), their counts by class and rating, the relevant ones, the items its review closed, the owner's answers and rejects, and the gate's reasons. The summary gives `per_round` (`[n, new findings, relevant, on an unchanged block, closed, gate reasons]`) and the totals. A run that passes the 3-hour cap reports what it has so far with `timed_out` true and no judge. A judge then grades the final document: `prd` (the Shift Swap brief of E2, against its intent) with E2's PRD judge, `frd` (the extracted and detailed PRD-import FRD, against the ratified FRD) with E2's FRD judge. |
| `appraisal_eval.py choose --items FILE --judged FILE --out DIR`, then `appraisal_eval.py run --chosen DIR/chosen.json --answers FILE` | The one-time check of the appraisal (`docs/components/appraisal.md` §8). `choose` takes 25 findings that nobody has judged (7 PRD, 6 FRD, 6 TDD, 6 low-level TDD; a fixed seed) from an export of the trial databases, which it only reads. It leaves out a finding whose document had an incomplete chain of ratified parents, or under 3,000 characters of text. It writes `sheet.md` for the owner, with no other answer in it, one `finding-NN.md` for each finding, with the whole document and its parents, and `chosen.json`, which has the texts, the items that were raised before, and the owner's replies of the trial: do not show it to the owner before the answers. `run` gives each finding to the product's appraiser and compares with the joint answers: `{"1": {"need": "decision", "document": "prd"}, ...}`. It prints each difference and `need and document: N of 25, pass at 21`; the exit code is 1 below 21. The model of the check must be the model that the `appraise` profile will use: set it with `MERIDIAN_EVAL_MODEL`, because the default of the evals can be another one. It needs no `MERIDIAN_TEST_DSN`. Keep DIR outside the repository: it has trial data. |
| `improve_eval.py RUNS OUT.json` | The current review prompt on the control cases of the self-improving prompts (MERIDIAN-259): for each case the score and its spread between runs, the useful and the bad findings, the known defects that it found, the time and the cost. It uses the same replay and score as "Evolve". The judge is `claude-opus-5-6`; `MERIDIAN_EVAL_JUDGE` overrides it. |

Run from the repository root, with the `agents` extra installed
(`uv sync --all-packages --extra agents`) and the test database:

```bash
MERIDIAN_TEST_DSN=postgresql://localhost/meridian_test \
  uv run python packages/meridian-core/evals/review_eval.py 5 /tmp/e1.json
```

The model is `claude-sonnet-5-5`, the product's tier `standard`. `MERIDIAN_EVAL_MODEL`
overrides it. `MERIDIAN_EVAL_BACKEND` sets the backend (default `claude`); use `claude` or
`codex`, because the evals use subscription logins only and take no API key. With `codex`,
set `MERIDIAN_EVAL_MODEL` to a Codex model id: the Claude default does not fit.
Each run uses its own schema in the `_test` database and drops it after.

The judge and the simulated owner are the same model, so a number is a comparison
between two prompt versions, not an absolute grade. A few runs vary a lot: compare
means over at least three runs. In E2 the owner answers in one revise note, not item by
item, so the answered items stay open: the final `open_items` and `*_flagged` counts are
high in both arms by the same amount.

## Baseline (2026-11-23, before review-quality slice 2)

`claude` backend, `claude-sonnet-5-5`, 3 runs each, the code at the end of slice 1.

| Eval | Result (mean of 3) |
|------|--------------------|
| E1 `frd` | 1.0 of 6 defects found: D7 (the planted conflict) in 3 of 3 runs; D2–D6 (the real defects) in 0 runs. 7.3 findings, 3.0 other real, 3.3 noise. |
| E1 `frd-clean` | 8.3 findings, 3.3 real, 5.0 noise. |
| E2 `frd` | 37 ACs; 5.0 restate a PRD metric; 4.3 are slow to check. Size limit covered in 1 of 3 runs; cancel asked in 1 of 3; concurrent imports in 0 of 3. |

E2 ran before the fix wave of slice 1; that wave added only `frd_text` to its report.

## After review-quality slice 2 (2026-11-23)

Same setup and fixtures. Slice 2 adds the ids-in-text check and the review prompt's own role; it does not target the measured defects.

| Eval | Result (mean of 3) |
|------|--------------------|
| E1 `frd` | 1.3 of 6 defects found: D7 in 3 of 3 runs, D2 (no cancel) in 1 run. 8.7 findings, 4.7 other real, 2.7 noise. |
| E1 `frd-clean` | 7.3 findings, 4.0 real, 3.3 noise. |
| E2 `frd` | 34 ACs; 8.3 restate a PRD metric; 4.3 are slow to check. Size limit covered in 1 of 3 runs; cancel and concurrent imports in 0 of 3. |

The changes from the baseline are within the spread of 3 runs.

## After review-fitness slice 3a (2026-11-23)

Same setup. Slice 3a changes only the `details.md` and `options.md` prompts. The AC example in
`details.md` comes from another domain (shift swaps), so it does not give the answer to D3.

| Eval | Result (mean of 3) |
|------|--------------------|
| E2 `frd` | 54 ACs (was 34); 4.0 restate a PRD metric (runs 2, 1, 9; was 8.3); 2.7 are slow to check (was 4.3). Size limit covered in 1 of 3 runs; cancel asked in 3 of 3 (was 0); concurrent imports covered in 3 of 3 (was 0). |

The options rule has no eval yet: it needs the TDD fixture (`docs/components/review-fitness.md` §6 step 4). The FRD grows by about 60%; slice 3b's `lane` and `simplest` criteria must push back on that.

## After review-fitness slice 3a.1 (2026-11-23)

Same setup. The three new counts (not a direct outcome, twin ACs, requirements to merge) had no
earlier value, so "before" is the slice-3a prompts graded by the new judge.

| E2 `frd` (mean of 3) | Before (3a prompts) | After (3a.1 rules) |
|---|---|---|
| ACs | 60 | 33 |
| Restate a PRD metric | 1.0 | 0 |
| Slow to check | 3.7 | 1.0 |
| Not a direct outcome | 1.0 | 0 |
| Twin ACs | 3.7 | 1.0 |
| Requirements to merge | 3.3 | 1.3 |
| Cancel covered or asked | 3 of 3 | 3 of 3 |
| Concurrent imports covered or asked | 3 of 3 | 3 of 3 |
| Size limit covered or asked | 1 of 3 | 1 of 3 |

The "after" runs used the first 3a.1 text. The final text adds that a display detail always goes
to the design, and the judge no longer counts a repeat as a twin. One run of the final text
(the other two stopped at the subscription's session limit): 29 ACs, 1 metric, 0 slow,
0 non-outcome, 0 twins, 2 to merge; cancel asked, concurrent covered, size limit absent.

## Trial drives on the PRD-import brief (2026-11-24, slice 3b)

By hand (not with `drive_eval.py`, whose `prd` mode uses the Shift Swap brief), on separate trial instances and databases (never the owner's server), with the controller as the
owner and the same owner intent for every drive (the decisions of the ratified PRD-import PRD and FRD).
Every FRD drive starts from the identical ratified PRD. One drive each, so small differences are noise.

| PRD drive | `main` | new prompts (v2) | + fixes (v3) | + neutral examples (v4) | slice 3d (v5) | + answer merge (v6) |
|---|---|---|---|---|---|---|
| First-draft items | 14 | 21 | 16 | 15 | 13 | 13 |
| Review rounds to Ratify | 3 | 2 | 2 | 3 | 2 | 2 |
| Owner decisions | 19 | 27 | 25 | 24 | 19 | 17 |
| Agent runs | 17 | 25 | 21 | 21 | 16 | 15 |
| Open at Ratify | 5 advisory | 1 | 0 | 1 advisory | 0 | 1 advisory |

| FRD drive | `main` | v2 | v3 | v4 | v5 | v6 |
|---|---|---|---|---|---|---|
| Review rounds to Ratify | 3 | 4 | 3 | 3 | 2 | 3 |
| Owner decisions | 20 | 21 | 14 | 23 | 16 | 17 |
| ACs | 27 | 27 | 22 | 30 | 23 | 36 |
| ACs that copy a PRD metric | 4 | 2 | 0 | 1 | 0 | 0 |
| ACs slow to check | 4 | 0 | 0 | 0 | 0 | 0 |
| Twin ACs | 2 | 0 | 0 | 0 | 2 | 1 |

v3's FRD had 2 features (the others 3). The `main` review asked to copy PRD metrics into threshold ACs;
the new review found substance problems the old one did not (a retention conflict, a Markdown "page"
unit, images that drop points, prompt injection in a source PRD). Known limits: the answer step's
conflict check held in 1 of 2 FRD drives; `NEW-<n>` labels stay in extract and change-list item notes;
one combined area answer can make other suggestions out of date; no hold-out brief yet.

v5 (2026-11-25, slice 3d, v12): the PRD drive from the same brief, then its own FRD (not the
identical PRD of the earlier FRD drives, so the FRD column is less comparable). Each answer's
suggestion was accepted at once: 0 out of date. Agent runs: PRD 16 (the extract not counted),
FRD 17 (3 detail, 12 answer, 2 review). New review findings per round: PRD 6, 0; FRD 2, 2
(advisory). The controller judged every new finding a real problem; one PRD inversion finding
(D) was rejected by the owner intent. The actor check (C) did not apply: one role. One answered
FRD finding stayed open after its suggestion was accepted (the "fix did not land" case).

v6 (2026-11-25): v12 plus the answer step's "extend before you add" rule and two FRD criteria
lines (where the user finds the state of work that goes on after leaving; a term that decides
a refusal, a rating or a target is defined with an example on each side). Agent runs: PRD 15,
FRD 21. New review findings per round: PRD 4, 1; FRD 3, 4, 0. The FRD steps raised, by
themselves, the gaps that an independent design-readiness read found in v5 (where an import's
state is found, who may act on it, whether a record holds source text, an undefined
"instruction-like" term, an empty section in the retype ratio); the answer step's conflict
check held. A fresh read of v6 found 6 gaps that the design can assume (v5: 10), none that
block design. The AC count rose to 36.

## TDD decide-first drive (2026-11-25)

By hand on a trial instance, from the PRD-import fixture FRD (a fresh copy), with web lookups on, against the
baseline drive of the same FRD (before decide-first). One drive each.

| TDD drive | baseline | decide-first |
|---|---|---|
| Describe runs (tool cap) | 2 (60 calls) | 1 (150 calls) |
| Options proposed | 3 | 2, with one decision question |
| Decide rounds | — | 3 (9 questions, then the agent's calls list of 5) |
| Reviews to Ratify | 8 | 3 |
| Owner answers (replies + answers) | 45 | 21 |
| Agent runs | 59 | 26 |
| Wall time | 54 min | 35 min |
| Components / Design Decisions / contracts / delta | 9 / 12 / 8 / 21 | 7 / 14 / 9 / 21 |

Judge (one model, both ratified TDDs, scores 1-5): meets 4 vs 3, simplest 3 vs 3, component-cut 3 vs 3,
failure 5 vs 4, fits 4 vs 4 (baseline first). The decide-first TDD misses one fact the baseline review found by
reading the code: Tradewind keeps each session's messages, so the source text outlives the import (against the
FRD's no-copy rule). Two of its other defects come from the controller's owner answers (a placeholder text in a
gap field; listing every PDF page with vector graphics). Of the baseline's four late facts, the part size
(characters, no token API) and the sentence-boundary cut were settled in the decide rounds; the PDF library is
left to the low-level TDD (ruling 5); the session retention was missed. The new criteria fired: split ownership
(component-cut), an unbounded parallel-session failure (failure). No decide-round question was outside the lane;
no circularity. The acceptance "not rated worse" is not met on meets and failure.

Drive 2 (same day, after the retention check: the round and the `meets` criterion ask what each
reused component stores, logs or sends, and for how long). Same fixture FRD, a fresh copy.

| TDD drive | baseline | drive 1 | drive 2 |
|---|---|---|---|
| Decide round runs (questions) | — | 3 (9) | 5 (11), one round empty |
| Reviews to Ratify | 8 | 3 | 3 |
| Owner answers | 45 | 21 | 25 |
| Agent runs | 59 | 26 | 29 |
| Agent minutes | 43 | 31 | 43 |

The options step found the retention fact before any design: the Claude backend writes a transcript
of each session to disk (kept 30 days by default), and `CLAUDE_CODE_SKIP_PROMPT_HISTORY` stops it. It
drove three decide questions (how the import session gets the variable, which backends may serve the
import, how the in-memory copy is removed). One judge scored the three ratified TDDs (meets, simplest,
component-cut, failure, fits): baseline 3/3/4/5/4, drive 1 2/3/2/4/4, drive 2 4/3/4/5/4, and ranked
drive 2 first; it is the only TDD that covers every no-copy path. The same judge scored the baseline
differently from the drive-1 judge (meets 4→3, component-cut 3→4): one judge run is noisy. Issue: the
first decide round of drive 2 returned no suggestion and no item after four web searches; a second press
worked. Fixed: an empty round now fails its checks and the repair loop asks again.

## Cross-cutting Concerns (2026-11-25, slice 3c, v14)

By hand on a trial instance, from the ratified drive 2 TDD (copied under v14, so the new section
is present and empty). 4 model runs: 1 design-details run, then 1 review each of a clean and a
planted copy. One run each, so small differences are noise.

The design-details run wrote one entry for each of the 12 areas in one suggestion. Each entry
names the mechanism of this design or its limit (for example privacy: where the source text goes,
the transcript rule, the stored file name). It also closed three gaps in other sections (a cancel
contract, a session-id ordering step, a configuration delta entry).

Planted defects, on a copy of the accepted TDD:

| Defect | Found |
|---|---|
| D1 privacy "Not affected: the import handles no personal data" (the import keeps source text) | yes, `quality-areas: privacy`, major |
| D2 the usability entry names COMP-PRI-05 (the shared attempt loop) | yes, `cross-cutting`, major |
| D3 the cancel flow without its race and stop-error steps (steps 5 to 8) | no |

| Review | Findings | On Cross-cutting Concerns | Question given input |
|---|---|---|---|
| planted | 5 (2 planted, 3 real) | 2 (both planted) | 0 |
| clean | 6 (all real or out of date, 0 noise) | 0 | 0 |

Both reviews found the same real defects of the drive 2 design: a vector diagram in a PDF has no
detection signal; a part cannot write a ref to an item of another part, and a ref finding after the
merge fails the whole import; the NFR-PRI-001 fallback (parallel parts) conflicts with the id
numbering. The clean review also found two decided decisions that disagree on who calls
delete-session. D3 was soft: the cancel flow still had its 409 path and its close step.

Each run saved `usage["prompts"]`. The design-details run: 7 files (`ste.md`, `revise.md`,
`revise-system.md`, `design-details.md`, `sources.md`, `sources-limit.md`,
`sources-evidence.md`). The clean review: 13 files, with `review-repair.md` because its first turn
failed its checks. The planted review: 12 files, without `review-repair.md` (one attempt). So the
record holds the files of its own run only.

Known issue: a document drafted under an earlier declaration has no header for a section that a
later declaration adds, so a run cannot write that section (the first details run failed with
"review item names unknown section"). No such document exists outside test data; the trial
documents were removed.

## Evidence and routing drive (2026-11-26)

By hand on a trial instance (`feat/lltdd-decide` at `a0948be`, web lookups on), on drive 2's
TDD "Import PRD" (12b6eb54) and a new low-level TDD for its ImportRunner (COMP-PRI-04,
ed1f22ee). The earlier ImportRunner low-level TDD (ccbf03dd) was kept; its `component` was set
to null by hand, because one component has one low-level TDD. The start applied migrations
0014 to 0017 with no error. 10 model runs, the cap.

| Run | Phase | Minutes | Outcome |
|---|---|---|---|
| 1 TDD review | — | 3.7 | 5 new findings (2 blocking, 3 advisory) and the Sextant note; 0 evidence rows |
| 2 low-level | round 1 | 4.7 | parent check: 5 items routed to the TDD; Q1, Q2 |
| 3 low-level | round 2 | 1.3 | answers written; Q3; 1 more routed item |
| 4 low-level | round 3 | 1.7 | Q4, Q5; 1 more routed item |
| 5 low-level | round 4 | 1.9 | Q6, Q7, Q8 |
| 6 low-level | round 5 | 3.2 | Q9, Q10; 1 more routed item |
| 7 low-level | round 6 | 0.7 | the agent's calls (5); kept by Accept |
| 8 low-level | design 1 | 7.9 | 9 decisions, 5 modules, 3 contract details, 5 entities, 7 errors; 2 findings, 3 recommendations |
| 9 low-level | design 2 | 9.2 | no suggestion; 4 blocking findings on design 1 |
| 10 low-level review | — | 3.7 | 11 new findings (9 blocking, 2 advisory); evidence 4 verified, 1 finding |

| | |
|---|---|
| Questions (owner answers) | 10 (9 answered, 1 rejected as outside the component) |
| Items routed to the TDD | 9 (6 blocking, 3 advisory); child gate: "The TDD has 9 open items from this document" |
| CON-PRI-03 (agent writes ids; the code writes labels) | TDD review: no. Low-level round 1 parent check: yes, blocking, with two cites |
| Open on the low-level TDD at the end | 14 blocking, 3 advisory |
| Planner questions on the final low-level TDD | 18 (target 0) |
| Wall time | 42 min (agent minutes 38) |

The parent check works: round 1 read the code before any design and raised the CON-PRI-03
fact on the TDD (`changes.py#L267-L290`, `schema.py`), with three other real contract gaps
(a split table loses its header row; an id-shaped token in the source fails the content
checks; the check call of CON-PRI-06 cannot take the earlier labels). The TDD review did not
find it: it read the same TDD and raised the proposal-merge gap, the missing quote display, a
config verb and a multipart library fact. Its cites in Current Architecture use the old form
`meridian@<commit>:<path>`, so no evidence row was written and the TDD shows no evidence line;
the review rated the form an advisory `weak` finding.

The rounds did not settle the merge in one pass: each answer opened the next merge case (Q2 to
Q5, Q9, Q10), 10 questions in 5 rounds. Q7 (the PDF library) belongs to the Text extractor
(COMP-PRI-03), not to ImportRunner. After the calls were kept, Q9 and Q10 stayed open
(answered, decisions accepted), so the next press would start one more round; the owner has
no Close for a question (Accept answers 400), and the drive used Reject to free them.

Design 1 wrote its sections, but after a repair turn (`review-anchor-unresolved` x3) it left
CON-PRI-03, CON-PRI-04 and CON-PRI-07 without detail and `realizes` empty ("could not
confirm"), and asked the owner to confirm three of its choices as recommendation items.
Design 2 wrote no suggestion: it raised 4 blocking findings on design 1 and the run succeeded,
so Integration Scenarios, NFR Conformance, Risks and the Architecture Delta stayed empty. The
review found real conflicts in design 1: the splitter rule against the TDD and the owner's
table rule, two gap-item rules, `origin` with two meanings, a cancel that ends `failed`, and
the low-level Design Decisions reuse the TDD's ids (DD-PRI-01 names two items).

Issues:
- A design phase run can end with no suggestion (design 2, run 9); the check requires at most
  one suggestion, not one.
- Answered round questions block design 1 until a round or a Reject closes them.
- A low-level TDD's item ids share the series of its TDD.
- Old-form cites in a TDD give no evidence row and only an advisory finding.
- A round asks a choice of another component (Q7).

Fixed after this drive (branch `feat/lltdd-decide`): design phases write their sections and
ask nothing (design 1 gaps, design 2 with no suggestion); Accept closes an answered question
(the Q9/Q10 block); the TDD rounds end by code; an old-form cite is a blocking finding
(`evidence-form`); a low-level TDD has its own id prefix; a round question stays in its
component (Q7). See `docs/components/design-evidence.md`, "Built".

## Trial 2: clean TDD, then low-level TDD (2026-11-26)

By hand on a trial instance (`feat/lltdd-decide`, web lookups on, sources read at `origin/main`
`b1c9509`), with the controller as the owner and the decisions of the ratified PRD-import PRD
and FRD as the owner intent. One TDD can exist for each FRD, so the drive copied the ratified PRD
b99dc283 and FRD 37f99191 into a new pair by SQL (6908aaa3, 6ea9318e): the latest revision and
its ratification of each, with the PRD id in the FRD's parent link replaced and the content hash
computed again. The new TDD (b17e6015) and its low-level TDD for COMP-PRI-04 "Import run in the
draft runner" (41eff5c1) come from that copy. The caps were rounds (one owner press and the
answers to it): 20 for each document. The drive paused twice for code fixes (`275f1a4`,
`d666e04`, `cf478c6`: 1800 s for every agent run), and the server restarted each time.

| TDD | |
|---|---|
| Rounds | 20 of 20: describe, options, choose, 8 decide rounds (the last is the calls list), design (1 failed at the 600 s cap + 1), Details (1 failed at the 600 s cap, 1 failed after 3 turns, + 1), 3 reviews, 1 revise |
| Questions | options 1, Open Questions 3 + 1, decide rounds 1, 1, 2, 1, 1, 1, 1, then the calls list (6), Details 2 |
| Review findings (new) | review 1: 2 blocking, 7 advisory; review 2: 2 blocking (raised on the FRD), 1 advisory; review 3: 1 advisory |
| Evidence rows | 56 verified, 76 current, 0 findings |
| Code mismatches found by the TDD review | 5: `create_document` is for humans and refuses a blank brief, `submit_draft` refuses after a revision; the transcript helper is a test shortcut and `delete_transcripts` defaults to false; the skeleton and title checks run only at save; the time cap applies only with tools or web; the owner's "the runner's 1800 s cap" is not in the code read |
| CON-PRI-03 (labels and ids) | TDD review: no (the TDD leaves item ids to the low-level TDD) |
| Ratified | yes (revision 30, 1 advisory deferred to the low-level TDD) |
| Agent runs / minutes | 34 (with the decisions run) / 103 |

| Low-level TDD | |
|---|---|
| Rounds | 11 of 20: 3 rounds, design 1 (1 failed + 1), design 2, 5 reviews |
| Questions | round 1: 4 (after the parent check); round 2: the calls list (7), the owner named call 1; round 3: the corrected call 1 in the thread |
| Routed to the TDD | 5 (all blocking at the end): round 1 2 (the draft schema has no title; `open_session` takes no environment), design 1 3 (two missing store and check calls, the rule that joins the parts) |
| Review findings (new) | 14 (8 blocking, 6 advisory), 7 (1, 6), 6 (1, 5), 2 (0, 2), 3 (0, 3) |
| Evidence rows | 25 verified, 50 current, 0 findings |
| CON-PRI-03 | yes, in round 3 from the code (`changes.py` `build_first_draft`), when the owner named call 1: code-made digest ids, labels renamed for each part, Meridian numbers once |
| Ratified | no: the only gate reason is "The TDD has 5 open items from this document"; the TDD fix needs a TDD review round, and the TDD cap was used |
| Planner questions | 6 (target 0; the evidence-routing drive: 18) |
| Agent runs / minutes | 40 / 70 |

Compared with the evidence-routing drive: the low-level TDD asked 4 questions and one calls
list (10 questions in 5 rounds before), reached design 2 with every section written, and its
blocking findings went from 8 to 0 in four reviews. Its planner questions fell from 18 to 6. The
parent check again raised real TDD contract gaps from the code. The high-level decide rounds did
not converge fast: from round 2 each round asked one question, 8 rounds for 9 questions. The
TDD design phases are long: the design and Details runs passed the old 600 s cap, and one
Details run failed its checks three times (166k output tokens).

Issues:
- The TDD `design` and `design-details` runs stopped at 600 s (fixed in `275f1a4`, `d666e04`, then
  `cf478c6` for every run).
- Details run e29d948f failed after 3 turns: `change-unknown-block`, `review-anchor-unresolved` x3,
  then no structured output.
- A TDD review raised two TDD defects on the FRD (run 300cbf07: section Functional Requirements,
  origin the TDD); the TDD gate then said "The FRD has 2 open items from this document". The owner
  rejected them on the FRD and fixed the TDD with a revise note.
- Low-level design 1 (f07a5da9) failed 3 turns on an empty `realizes`; the next press worked.
- A routed item on a ratified TDD needs a TDD fix and a TDD review before the low-level TDD can
  ratify; a round cap on the TDD then stops the low-level TDD.

## Trial 3: fix the ratified TDD, then finish the low-level TDD (2026-11-26)

Same trial instance and documents as trial 2, at `5c5788a`, sources read at `origin/main`
`b1c9509`. The start applied the migrations with no error. The owner fixed the 5 routed items on
the ratified TDD b17e6015 through answer runs, reviewed it and ratified it again, then finished
the low-level TDD 41eff5c1. Caps: 10 TDD rounds; 9 more low-level rounds (20 in total).

| TDD | |
|---|---|
| Rounds | 6 of 10: answer runs on the 5 routed items and the deferred cancel item; 4 reviews (each with its answer runs); Ratify |
| What the product did with the ratified TDD | an answer run on it is allowed; the first accepted suggestion made it draft at once ("Review needed"); the low-level gate showed "The TDD changed (revision 31, not ratified)", and its routed-items reason fell with each accepted item; TDD Ratify again (revision 39) started a decisions run (succeeded on attempt 3) |
| Review findings (new) | 2, 1, 1, 0 (all advisory; 0 blocking) |
| Evidence rows (last check) | 3 verified, 42 current, 0 findings |
| Ratified | yes (revision 39) |
| Agent runs / minutes | 15 / about 13 |

| Low-level TDD | |
|---|---|
| Rounds | 20 of 20 (9 in this trial): revise (TDD sync, ref rule, exact scenarios), review, review, revise (the eval), review, comment (judge output), review, review, Ratify |
| Review findings (new) | 1, 0, 0, 2, 3 (all advisory; 0 blocking). The two revise runs raised items on their own work: 8 blocking + 4 advisory, then 1 blocking + 5 advisory |
| Evidence rows (last check) | 15 current, 0 findings (4 verified at round 13) |
| Ratified | yes (revision 62), with 3 advisory items open (answered in their threads) |
| Planner questions | 2 (trial 2: 6; the evidence-routing drive: 18): CancelledError through PartSessions, and where the session timeout starts. Each of the six of trial 2 is answered in the text |
| Agent runs / minutes | 33 / about 27 |

Compared with trial 2: both documents ratified inside the cap, and no review raised a blocking
item. The routed items closed with one answer run each. The cost moved to the revise runs on the
large low-level TDD (about 120,000 characters): after a repair turn they edited less than the note
asked and wrote lossy replaces, which the owner had to catch.

Issues:
- After the TDD Ratify, the low-level TDD (never ratified) got no `parent_changed` request and no
  child check: its gate was empty at once, with text that did not yet match the TDD.
  `ratify` checks a low-level child only when `_went_draft` (it needs a child ratification).
- Revise runs a001f6ef and 002c5ac5 (each after a `review-anchor-unresolved` repair turn) said
  "I could not read the current text in this session" and raised items in place of edits. 002c5ac5
  also replaced IS-PRI4-53, NC-PRI4-05 and NC-PRI4-06 with shorter text (fields and ACs lost); the
  coverage gate caught the lost ACs.
- An answer run on item b99bf0db replaced DD-PRI4-13 (the brief rule) with the text of
  DD-PRI4-17; the next review found it.
- Review beb40229 attempt 1: "Prompt is too long".
- The low-level decisions run e5a6c6ed failed 3 attempts on an API refusal (`reasoning_extraction`);
  the TDD decisions run 6d7b4a95 hit the same refusal once.
- One suggestion can change several blocks, and Accept takes all of them.
- Minor: an answer run can end with no suggestion and no reply (ea0627fd); a deferred item that a fix
  resolved cannot be accepted (400 "is deferred, not open"); a replace shows `CON-PRI-05 → NEW-1`
  though the id stays.

Fixed by the design review loop (`docs/components/design-review-loop.md`, "Built"; the next
trial checks each one):
- The low-level child that got no `parent_changed` request and no check after the TDD Ratify:
  a parent re-Ratify now checks a never-ratified child and an edited child.
- Revise runs that said "I could not read the current text" and wrote lossy replaces: the
  runs read blocks with `read_items`, a replace that is not in the slice is refused
  (`answer-unseen`), and a suggestion that drops a record needs `remove`.
- An answer run that replaced one Design Decision with the text of another: the coherence
  check of the group, and the fix-landed check of a narrow re-check.
- "Prompt is too long": the first prompt is cut to `prompt_chars` for every design-stream run.
- The decisions run that failed on the refusal `reasoning_extraction`: the field is now
  `rationale`, and Ratify is not finished until the decisions are recorded.
Not fixed: one suggestion with many blocks is accepted all or nothing; an answer run can end
with no suggestion and no reply; a deferred item that a fix resolved cannot be accepted.

## Trial 4: a new TDD and low-level TDD after the review loop (2026-11-27)

By hand on the trial instance (`feat/lltdd-decide` at `905ef3c`, then `2dcb770`), sources read
at `origin/main` `b1c9509`, with the controller as the owner and the trial-2 owner answers as
the owner intent. The drive deleted the earlier trial TDDs and low-level TDDs (backup in
`~/meridian-backups/trial-tdds-before-trial4-2026-11-27.json`) and started a new TDD
(8d32a367) from the ratified FRD 37f99191, then the low-level TDD of COMP-PRI-03 "Import
mapper" (21275a2c). Caps: 20 rounds for each document.

| TDD | |
|---|---|
| Rounds | 20 of 20, then 3 more for the items that the low-level TDD routed back: describe, options, choice, 6 decide rounds and the calls list, design, an answer on its own conflict, Details 1, Details 2, review, answers, review, answers, review, Ratify; then answers on 3 routed items, review, Ratify again |
| Decide rounds | 7 rounds for 9 questions and the calls list (trial 2: 8 for 9) |
| Review findings (new) | 4 blocking + 5 advisory, 1 + 8, 0 + 3; after the routed fixes 0 + 3 |
| Runs over the time cap | 0 (trial 2: 2) |
| Evidence rows | 148; 0 evidence findings |
| Ratified | yes (revision 30), again at revision 33 |
| Decisions run | revision 30: failed twice on the refusal `reasoning_extraction`, succeeded on the 3rd run (9 attempts); revision 33: 1 attempt |
| Agent runs / minutes | 40 / 75 |

| Low-level TDD | |
|---|---|
| Rounds | 20 of 20, not ratified: 5 rounds (11 questions, then the calls list), design 1, design 2, builder + review, then 6 cycles of answers and review |
| Routed to the TDD | design 1: 3 (2 blocking); review 7: 1 |
| Review findings (new, blocking + advisory) | 8 + 11 (13 of them planner questions), 5 + 5, 5 + 3, 1 + 3, 0 + 3, 1 + 3, 2 + 2 |
| Evidence rows | 106; 0 evidence findings |
| Agent runs / minutes | 61 / 109 |

What worked: every design and Details run finished inside the cap with at most one repair
turn; the I1 fix (every stage's findings in one repair turn) is visible in each repair; the
TDD reviews found cross-section gaps inside the TDD (4 blocking in review 1) where trial 2
found them only from the low-level TDD; the fix-landed check named an accepted item whose fix
did not land; the quote rule set a finding with no quote to advisory; the parent check found
a low-level text that ran the parts one after another against TDD DD-PRI-10; answer runs
asked back twice when an owner answer did not match the parent or the code; design 2 met the
new checks (a positive and a negative scenario for each FR).

Issues:
- Accept of the TDD design failed with 10 `ref-unresolved`: the ref rewrite changed the
  suggestion's nested records in place (MERIDIAN-84, fixed in `2dcb770`; the stored suggestion
  was repaired with a backup).
- An answer run did not call `read_items` after `answer-unseen`, then missed coherence, and
  failed (MERIDIAN-85). The driver accepted its item; the fix-landed check found it.
- The decisions run is refused (`reasoning_extraction`), and its repair turns reuse the refused
  session (MERIDIAN-86).
- The long tail: an answer run fixes the block that its item names and leaves the same fact
  in other blocks of the group (`fmt` removed from CD-PRI3-01 stayed in a module and a
  scenario). The coherence answers said `ok`. Replies that said "change every block that
  states the same fact" cut the next review to 1 blocking item.
- The TDD coherence check did not see DD-PRI-08 (the completion session removes duplicates)
  against DD-PRI-09 (it holds only summaries); the low-level design found it.
- The deleted trial documents left their provisional decisions in Binnacle; a review cited them.
