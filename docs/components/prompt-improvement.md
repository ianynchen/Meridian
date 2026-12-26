# The improvement of a prompt (MERIDIAN-259, MERIDIAN-260)

Status: built, 2026-12-26, for the review prompt: the improvement (MERIDIAN-259), its versions (MERIDIAN-260),
and the TDDs and your own documents (MERIDIAN-264).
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
| `control_cases`, `chosen_cases` (`cases.py`), `control/*.json` | The control documents with their known defects, and which documents an improvement uses |
| `RealDocuments` (`real_documents.py`) | Your judged documents as cases. It only reads them |
| `telemetry.py` | The spans, the metric of the replays, and the log line and event of each decision of the owner |
| `PromptVersions` (`versions.py`) | The offer, the versions, approve, refuse, and which text is in use |
| `ImprovementTable` (`adapters/store/improvements.py`) | The table `improvements` and the count of the new reviews |
| `PromptVersionTable` (`adapters/store/prompt_versions.py`) | The decisions and the table `prompt_choices` |
| `serve.py` (CLI) | Connects the parts, and gives the settings of now at each use |
| `prompts_router` (`adapters/api/prompts.py`) | The routes (§7) |
| `Evolve.tsx`, `EvolvePanel.tsx`, `useWatched.ts`, `app/prompts/` (portal) | The button, its panel, the reads, and the page |

## 3. The steps

**Learn.** Meridian reviews the learning documents with the current text. In each round an agent
gets the faults of the last reviews and writes a new text; Meridian reviews the same documents with
it. GEPA selects the text to go on from and the texts to keep. Most rounds: `improve_rounds`.

**Repeat.** One review of a text can have luck. So the best three texts, and always the current one, get 5
more reviews of each learning document. The best average goes on. When it is the current text, the
improvement ends with "no gain shown" and has no final check.

**Final check.** The current text and the best new one each review the check documents and those with
known defects 10 times. A document of yours in the learning has no known defects, so it is not in it. The
agent that writes the texts never sees the results on the check documents, so a text that only fits the
learning documents shows no gain here.

The seven control documents ship with Meridian:

| Document | Use | Known defects |
|---|---|---|
| Import PRD | learning | 4 |
| Import FRD | learning | 6 |
| Import TDD | learning | 6 |
| Order Tracker PRD | check | 5 |
| Shift Swap PRD, Shift Swap FRD, Shift Swap TDD | check | none: they count for all else |

The **score** of a review goes from 0 to 1: `2 × useful / (2 × useful + bad + not asked + known
defects not found)`. An answer that fails the checks of the review has the score 0.

**Your documents.** At its start an improvement also reads your judged documents (`serve.py`, at each
start). A document is judged when the appraiser judged a full review of it. Only a PRD, an FRD and a TDD
count, not a low-level TDD. The replay gets the revision of the first judged full review, with the
revisions of its parents at that time.

- A **family** is a PRD with all below it. The families take turns in the order of their first judged
  review: the first one is for the check, the second one for the learning, and so on. A family keeps its
  use, so no text moves from the learning to the check.
- **Check:** for each type, the document of the check families whose first judged review is the newest
  takes the place of the control document with no known defects. Example: family 1 is for the check and
  has a judged FRD. Family 2 is for the learning and has an FRD that was judged later. The check uses the
  FRD of family 1, and not the Shift Swap FRD.
- **Learning:** of the documents of the learning families, the one whose first judged review is the newest
  is added to the learning documents. It is at most one.
- The control documents with known defects always stay.
- A document of yours is not used when its top document has the prefix and the title of the top document
  of a control document (you have the trial documents): its text would be in the check and in the learning.
- "Your FRD" can be another document in the next improvement, so compare the numbers of your documents only
  inside one report.
- With no judged document, the seven control documents are used. A document that does not fit the
  declaration of now is left out, with a warning in the log that has its id, and the next one of its type
  and use is taken.

**Where your text goes.** Only to the agents of your settings: they review your document and judge the
review, and the agent that writes new texts gets the faults of the reviews of a learning document. Your
documents are only read. Metrics, traces and logs have no title and no text of them, only a name such as
`real-tdd` (check) or `real-learning-tdd` (learning). There is one exception: with `MERIDIAN_OTEL_TEXT=1` or
`MERIDIAN_LANGFUSE_TEXT=1`, the traces of the replays of your documents have their text too, as those of all
sessions. A new prompt text with the title or an item id of a document in use is refused.
With the default `delete_transcripts = false`, the transcripts of the agents in `~/.claude/projects/` have
the text for 30 days ([RUNBOOK](../RUNBOOK.md#improvement-of-the-review-prompt), "Transcripts").
During a replay a copy is in a temporary schema of your own database.

## 4. The result

"No gain shown" when one of these is true. Bad findings, findings and scores count on the check
documents only; the known defects count on all documents that have them.

- It does not have fewer bad findings.
- It finds one known defect fewer, or more than one, in the average run.
- Its score is lower.
- It makes more than 25% more findings.
- The difference is not larger than between two runs of the same text (permutation test, p over 0.05).
- Its answer fails the checks more often.

Else "clearly better" with one third fewer bad findings or more, and "smaller gain" with less.

## 5. Start, stop and failure

- A start needs `improve_after` reviews that were judged since the last improvement that ended, and one
  bad result in them. A review that started before the last approval does not count, also when it is
  judged later: so an approved text gets its own reviews before the next improvement. A refusal does not
  start the count again. A failed or stopped improvement does not use these reviews: they count again.
- None starts while a new text waits for the owner's decision: the next one starts from the text in use.
- With `improve_start = "automatic"`, `Improvements.watch` looks each minute if a start is possible, and
  starts one. After one that failed or was stopped it waits until the owner starts one, so that a usage
  limit does not start a paid improvement again and again.
- The agent that writes a new text gets the newest five reasons of the refusals.
- The settings are read at each start. A save while one runs is for the next one.
- A stop cancels the agent sessions first. A normal stop of Meridian does the same. After a crash, the
  next start of `serve` sets the row to `stopped` and drops the schemas that were left.
- A review, a judge or a session for a new text that fails is repeated one time. When it fails again,
  the improvement is `failed` with the reason. A new text that fails its checks is only a lost try.
- Nothing continues where it was. A new start begins again.

## 6. The versions

- **An offer** is an improvement that ended with a gain, has no decision, started from the text in use,
  and fits the files of now. `_why_no_offer` in `versions.py` is the one place with this rule.
- **Approve** gives the text the next version number and puts it in use. The next review reads it, with
  no restart; a review at work ends with its own text. **Refuse** needs a reason.
- **Use this version** goes back to any approved text, or to the file. Not while an improvement runs or
  an offer waits, because the offer is compared with the text in use.
- The database has the choice (`prompt_choices`, the newest row counts). The prompt module has the text
  for the process: `PromptVersions` sets it at the start of `serve` and after each commit.
- **When an update of Meridian changes a file of the review prompt, the file is in use again.** The
  stored text may not fit the new code. The next improvement tries it as its first text (`StoredFirst`).
- A part that the new text did not change keeps the version of its file. The version of a review is the
  highest one of its review prompt files (`prompt-versions.md`).

## 7. The API

| Route | Answer |
|---|---|
| `GET /prompts/review/readiness` | Ready or not, the counts, the rounds, where the running one is, the offer, and if the start is automatic. Each page asks for it, so it is cheap |
| `GET /prompts/review` | The version in use, the readiness, all improvements and all versions, the newest first, and if an update left the chosen text |
| `POST /prompts/review/improvements` | 201 with the id; 409 with the reason when one runs or it is not ready |
| `POST /prompts/review/improvements/{id}/stop` | 204 when nothing of it is at work; 404 for an unknown id; 409 when it does not run |
| `POST /prompts/review/improvements/{id}/approve` | 200 with the version; 404; 409 with the reason |
| `POST /prompts/review/improvements/{id}/refuse` | 204; 404; 409; 422 for a blank reason |
| `POST /prompts/review/version` | 204; `improvement_id` null is the file; 404; 409 |

The list has the texts at the start and the best new texts. Of the other tried texts it has only why
they were written and their scores.

## 8. The portal

- `lib/improvement.ts` has the words and the numbers as pure functions, and `lib/textDiff.ts` the word
  difference (the package `diff`).
- `useWatched` reads at the load, when the window gets the focus, after a start, a stop or a save of the
  settings, and each 10 seconds while an improvement runs or the start is automatic. A late answer never replaces a newer one.
- A second press of "Start" while the first is on its way sends nothing.

## 9. Not built now

- Other prompts than that of the review.
- Approval by Meridian: the owner approves each text, also after an automatic start.
