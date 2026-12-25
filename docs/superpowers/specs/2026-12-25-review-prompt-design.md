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

Only `review-system.md`, which all document types use. Its examples stay in the library product.

1. **The document.** A finding belongs in the highest document where a decision is missing or the text is wrong. When
   this document has the principle and only a case is missing, the case belongs in the next document: do not raise it here.
2. **Worth raising.** The three reasons of step 1 replace "a builder who follows the text builds the wrong thing" as the
   test for raising a finding. Nobody builds from a PRD: its reader is the writer of the FRD. The rating test uses the
   same reader.
3. **Decision or correction.** For a decision, the note has the options and a recommendation. For a correction, it has the
   finished text. It never asks a question that has one sensible answer.
4. **A question that the owner can answer.** Not "can the converter read scans?", but "must the import read scans?"
5. **The large decisions first.** Before the single blocks, the review looks at the whole document: which decision, with
   the largest effect on the product, does no text and no item settle? It raises at most three.
6. **Two things that no review noticed.** A choice that serves the user badly (example: a failure shows only in one tab),
   and content that no requirement asks for (example: a stored value in a TDD that nothing uses).
7. **A decided decision** may be questioned one time, and only with the requirement, the probable harm and a better choice.
   Today the prompt forbids this. The owner's own input stays protected as today.

These rules replace text where they can. The prompt has 2,200 words now, and it must not get longer than 2,500.

## The comparison

- **Models:** Sonnet 5.6 reviews and Opus 5.6 appraises, as in the real run. The appraiser does not know which prompt it judges.
- **Runs:** five for each prompt on each document. The old and the new prompt run on the same day.
- **Bad findings:** the count of the appraiser. **Known defects:** the count of the judge that the script has.

| Document | Known defects | Used for |
|---|---|---|
| Import PRD (fixture) | 4 | writing the prompt |
| Import FRD (fixture) | 6 | writing the prompt |
| Order Tracker PRD (fixture) | 5 | the final check only |
| A trial TDD of the Import product | none, only bad findings | the final check only |

The prompt is never changed to fit the last two documents. So they show if the prompt works in general, and not only on
the texts that it was written with. They also show if it hurts a type other than the PRD.

**The numbers.** For each prompt, one run is the sum over the documents. "Larger than the normal difference" is a
permutation test on the runs (one-sided, 5%), the usual test for few runs. With five runs each, it passes when the runs
hardly overlap.

**My change to rule 3.2.** Two equal prompts never find exactly the same number of defects, so "at least as many" would
fail an equal prompt half of the time. I read it as: the average is not lower, or it is lower by less than one defect
in a run over all documents.

**Also shown, with no limit:** useful findings, decisions not asked, all findings, and the numbers for each document.
A prompt that wins because it says almost nothing shows here: the useful findings fall too.

## When we stop

At most three versions of the new prompt on the first two documents. The best one goes to the final check, one time.

| Result of the final check | What happens |
|---|---|
| Clearly better | A PR with the new prompt and the numbers |
| Better, but not by one third; the difference is real and no defects are lost | I show you the numbers and my advice. You take it or leave it |
| No real difference, or defects are lost | The current prompt stays. The report says what we learned, and we decide about step 3 |

All three are a good end of this ticket. We do not continue until the number is right.

## Limits

- The appraiser and the new prompt follow the same rules, so the appraiser favours the new prompt. The known defects are
  the independent check, because they do not come from these rules. Your corrections in real use are the second one.
- The line between PRD and FRD is the weakest part of the appraiser. In the first joint answers, you put most of such
  findings in the PRD. So "wrong document" on a PRD is partly the appraiser's error. The report shows it as its own number.
- Three of the four documents are about one product.

## Also in this change

- `VERIFIED` and the text "Not verified yet" go from the page "Review quality". The page keeps the share of results that
  the owner's corrections agree with.
- `appraisal_eval.py` loses `choose` and the limit of 21. `run` stays, to check a change of the appraiser against the 11 joint answers.

## Left to the builder

How the script gets the old prompt (a worktree at the commit before the prompt change is enough), how it loads the trial
TDD, and the wording of the prompt.
