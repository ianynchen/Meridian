# The improvement of a prompt (MERIDIAN-259)

Status: built, 2026-12-26: part 1, for the review prompt. A better text cannot be used yet (§8).
Spec: `docs/superpowers/specs/2026-12-25-self-improving-prompts-design.md`.

## 1. What it is for

The appraisal (`appraisal.md`) says which review items were bad. An improvement uses such results to
write a better text of the review prompt, and proves with numbers that it is better. The owner starts
it with the button "Evolve". The page "Prompts" (`/prompts`) shows how it goes and what it found.

Only three parts of the prompt change: `review-find.md`, `review-worth.md` and `review-write.md`
(`REVIEW_PARTS`). `review-system.md` has the fixed text around them.

## 2. The parts

All in `meridian.application.improvement`, if no other place is given.

| Part | Job |
|---|---|
| `Improvements` (`improvements.py`) | Readiness, start, stop and the record. One runs at a time |
| `PromptImprover` (`improver.py`) | The order of the steps: learn, repeat, final check |
| `PromptLearner` (`learner.py`) | The search. Only this file knows GEPA |
| `PromptProposer` (`proposer.py`) | One agent session (verb `improve`) that writes a new text from the faults, and the checks in code of that text |
| `ReviewJudge` (`judge.py`) | One review and its score: at most 4 at the same time, and a failed one again one time |
| `ReviewReplay` (`replay.py`) | The normal review of a saved document with the texts under test, in a schema of its own |
| `ReviewScorer` (`score.py`), `DefectMatcher` (`defects.py`) | The counts and the score of a review |
| `verdict` (`final_check.py`) | The rules of the final check. Code only, no model |
| `control_cases` (`cases.py`), `control/*.json` | The saved documents and their known defects |
| `telemetry.py` | The spans, the metric of the replays, and the log line and event of each decision of the owner |
| `PromptVersions` (`versions.py`) | The offer, the versions, approve, refuse, and which text is in use |
| `ImprovementTable` (`adapters/store/improvements.py`) | The table `improvements` and the count of the new reviews |
| `PromptVersionTable` (`adapters/store/prompt_versions.py`) | The decisions and the table `prompt_choices` |
| `serve.py` (CLI) | Connects the parts, and gives the settings of now at each use |
| `prompts_router` (`adapters/api/prompts.py`) | The routes (§6) |
| `Evolve.tsx`, `EvolvePanel.tsx`, `useWatched.ts`, `app/prompts/` (portal) | The button, its panel, the reads, and the page |

## 3. The steps

**Learn.** Meridian reviews the two learning documents with the current text. In each round an agent
gets the faults of the last reviews and writes a new text; Meridian reviews the same documents with
it. GEPA selects the text to go on from and the texts to keep. Most rounds: `improve_rounds`.

**Repeat.** One review of a text can have luck. So the best three texts, and always the current one, get 5
more reviews of each learning document. The best average goes on. When it is the current text, the
improvement ends with "no gain shown" and has no final check.

**Final check.** The current text and the best new one each review all documents 10 times. The
agent that writes the texts never sees the results on the check documents, so a text that only fits the
learning documents shows no gain here.

The five control documents:

| Document | Use | Known defects |
|---|---|---|
| Import PRD | learning | 4 |
| Import FRD | learning | 6 |
| Order Tracker PRD | check | 5 |
| Shift Swap PRD, Shift Swap FRD | check | none: they count for all else |

The **score** of a review goes from 0 to 1: `2 × useful / (2 × useful + bad + not asked + known
defects not found)`. An answer that fails the checks of the review has the score 0.

## 4. The result

"No gain shown" when one of these is true. Bad findings, findings and scores count on the check
documents only; the known defects count on all documents.

- It does not have fewer bad findings.
- It finds one known defect fewer, or more than one, in the average run.
- Its score is lower.
- It makes more than 25% more findings.
- The difference is not larger than between two runs of the same text (permutation test, p over 0.05).
- Its answer fails the checks more often.

Else "clearly better" with one third fewer bad findings or more, and "smaller gain" with less.

## 5. Start, stop and failure

- A start needs `improve_after` reviews that were judged since the last improvement that ended, and one
  bad result in them. A failed or stopped improvement does not use these reviews: they count again.
- The settings are read at each start. A save while one runs is for the next one.
- A stop cancels the agent sessions first. A normal stop of Meridian does the same. After a crash, the
  next start of `serve` sets the row to `stopped` and drops the schemas that were left.
- A review, a judge or a session for a new text that fails is repeated one time. When it fails again,
  the improvement is `failed` with the reason. A new text that fails its checks is only a lost try.
- Nothing continues where it was. A new start begins again.

## 6. The API

| Route | Answer |
|---|---|
| `GET /prompts/review/readiness` | Ready or not, the counts, the rounds, and where the running one is. Each page asks for it, so it is cheap |
| `GET /prompts/review` | The version of `review-system.md`, the readiness, and all improvements, the newest first |
| `POST /prompts/review/improvements` | 201 with the id; 409 with the reason when one runs or it is not ready |
| `POST /prompts/review/improvements/{id}/stop` | 204 when nothing of it is at work; 404 for an unknown id; 409 when it does not run |

The list has the texts at the start and the best new texts. Of the other tried texts it has only why
they were written and their scores.

## 7. The portal

- `lib/improvement.ts` has the words and the numbers as pure functions, and `lib/textDiff.ts` the word
  difference (the package `diff`).
- `useWatched` reads at the load, when the window gets the focus, after a start, a stop or a save of the
  settings, and each 10 seconds while an improvement runs. A late answer never replaces a newer one.
- A second press of "Start" while the first is on its way sends nothing.

## 8. Not built now

- The use of a better text, and its history: the next part. Until then the page says "A better text
  cannot be used yet."
- Other prompts than that of the review.
- A start by itself.
