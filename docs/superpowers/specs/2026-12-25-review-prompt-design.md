# A better review prompt, compared with the current one (MERIDIAN-258, step 2 of MERIDIAN-241)

## Intent

Meridian now scores what its reviews raise (step 1, MERIDIAN-256). This step uses the scores: write a better
review prompt, and prove that it is better than the current one before it goes to `main`.

In the real run on 2026-12-25, the appraiser put 4 of 11 findings of the current prompt (`review-system.md`
version 10) in the wrong document. It also named larger decisions that no review had asked for.

## The owner's decisions (2026-12-25)

1. No fixed agreement limit (the "21 of 25" of step 1 is dropped). A prompt is judged against its previous version.
2. The comparison uses the check script `packages/meridian-core/evals/review_eval.py` plus the appraiser. Meridian
   gets the comparison as a feature in step 3, when we know which measure works.
3. **Clearly better** means all three:
   1. at least one third fewer bad findings (wrong document, bad question, nothing to do);
   2. at least as many of the known defects found;
   3. a difference larger than the normal difference between two runs of the same prompt.
4. "We might need to settle for less than ideal results." See "When we stop".
5. The rules for a finding are those of step 1 (`2026-12-25-appraisal-design.md`, "The owner's decisions").

## Not in this work

- The other prompts: draft, revise, answer, explain, and the text of the review criteria in the declaration. One change at a time.
- The review of code changes.
- **Product facts for the review.** You said that reviews do not know that Meridian has one user. A review reads the PRD,
  so the fact belongs there. When the PRD does not say it, the new prompt asks for it as a decision, as you ruled.
- **"Each component has its own configurable retry".** This is a rule for your products, not for each document that
  Meridian reviews. Its place is the principles of the product.
- The comparison inside Meridian (step 3) and prompts that an agent proposes (step 4).

## Approaches

| | A. The check script (chosen) | B. The comparison in Meridian first |
|---|---|---|
| Good | Small. We learn what a fair comparison is. | Nothing to replace later. |
| Bad | Step 3 moves it into Meridian. | We build it before we know which measure works. |

## What changes in the review prompt

`review-system.md`, which all document types use. Its examples stay in the library product. One small code change goes
with it: the review gets the list that the appraiser already gets, which says what each document type decides and who reads
it next. Without the list, rules 1 and 2 have nothing to work with. The current prompt runs without it.

1. **The document.** A finding belongs in the highest document where a decision is missing or the text is wrong. When
   this document has the principle and only a case is missing, the case belongs in the next document: do not raise it here.
2. **Worth raising.** The three reasons of step 1 replace "a builder who follows the text builds the wrong thing" as the
   test for raising a finding. Nobody builds from a PRD: its reader is the writer of the FRD. The rating test uses the
   same reader. For a low-level TDD or a plan the reader is a coding agent, so the builder test stays there.
3. **Decision or correction.** For a decision, the note has the options and a recommendation. For a correction, it has the
   finished text. It never asks a question that has one sensible answer.
4. **A question that the owner can answer.** Not "can the converter read scans?", but "must the import read scans?"
5. **The large decisions first.** Before the single blocks, the review looks at the whole document: which decision, with
   the largest effect on the product, does no text and no item settle? It raises at most three.
6. **Two things that no review noticed.** A choice that serves the user badly (example: a failure shows only in one tab),
   and content that no requirement asks for (example: a stored value in a TDD that nothing uses).
7. **A decided decision** may be questioned one time, and only with the requirement, the probable harm and a better choice.
   Today the prompt permits this only in a few cases. The owner's own input stays protected as today.

These rules replace text where they can. The prompt has 2,200 words now, and it must not get longer than 2,500.

## The comparison

- **Models:** Sonnet 5.6 reviews. Opus 5.6 is the appraiser and also the judge of the known defects, so no model grades its
  own findings. Neither knows which prompt it judges.
- **Same conditions:** both prompts run on the same day, with the same script, and with no source code and no web. A run that
  fails is repeated; it never counts as zero.
- **Bad findings:** the count of the appraiser. A result "not decided" is left out, and its number is shown.
- **Known defects:** the count of the judge. It reads the findings that a review put on the parent document too, and one
  finding can report several defects.

| Document | Known defects | Used for |
|---|---|---|
| Import PRD (fixture) | 4 | writing the prompt; the check for lost defects |
| Import FRD (fixture) | 6 | writing the prompt; the check for lost defects |
| Order Tracker PRD (fixture) | 5 | the final check |
| A trial TDD of the Import product | none, only bad findings | the final check |

**Writing the prompt:** three runs of each version on the first two documents.

**The final check:** ten runs of each prompt on all four documents.

- **Bad findings** are decided on the last two documents only. The prompt is never changed to fit them, so they show if it
  works in general. The TDD is of the same product as the first two, so it shows only if the prompt works for another type.
- **Known defects** are decided on all three documents that have them, 15 in total.

**Larger than the normal difference** is a permutation test, the usual test for few runs (one-sided, 5%). It mixes the old and
the new runs only inside one document, so a document with many findings does not decide alone.

**Why ten runs.** A simulation with 12 bad findings in each run gives the chance that a better prompt passes:

| Real reduction | Five runs | Ten runs |
|---|---|---|
| one third | 41% | 53% |
| 40% | 64% | 79% |
| one half | 86% | 97% |

A real gain near the limit can still be missed. So the report says "not shown", never "there is no gain".

**My change to rule 3.2.** Two equal prompts never find exactly the same number of defects, so "at least as many" would
fail an equal prompt half of the time. I read it as: the average is not lower by one defect or more, of the 15.

**Also shown, with no limit:** useful findings, decisions not asked, all findings, and the numbers for each document.
A prompt that wins because it says almost nothing shows here: the useful findings fall too.

## When we stop

At most three versions of the new prompt on the first two documents. The best one goes to the final check, one time.

| Result of the final check | What happens |
|---|---|
| Clearly better | A PR with the new prompt and the numbers |
| Better, but not by one third; the difference is real and no defects are lost | I show you the numbers and my advice. You take it or leave it |
| No gain shown, or defects are lost | The current prompt stays. The report says what we learned, and we decide about step 3 |

All three are a good end of this ticket. We do not continue until the number is right.

## Limits

- The appraiser and the new prompt follow the same rules, so the appraiser favours the new prompt. The known defects are
  the independent check, because they do not come from these rules. Your corrections in real use are the second one.
- The line between PRD and FRD is the weakest part of the appraiser. In the first joint answers, you put most of such
  findings in the PRD. So "wrong document" on a PRD is partly the appraiser's error. The report shows it as its own number.
- Three of the four documents are about one product.

## Also in this change

- `VERIFIED`, its field in the API and the text "Not verified yet" go from the page "Review quality". The page keeps the share of results that
  the owner's corrections agree with.
- `appraisal_eval.py` loses `choose` and the limit of 21. `run` stays, to check a change of the appraiser against the 11 joint answers,
  and it skips a finding that has no answer.

## Left to the builder

How the script gets the old prompt (commit the script first; then a worktree at that commit has the old prompt), how the
trial TDD and its ratified parents become a fixture, and the wording of the prompt. The tests that hold exact sentences of
the current prompt change with it.
