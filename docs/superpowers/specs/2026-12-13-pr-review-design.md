# The PR review: risk lenses, verify by code and verifier, rank, disputes answered by the lens (MERIDIAN-174)

Parent spec: `2026-12-09-development-stage-design.md`, Part 2 ("Find", "Verify", "Rank", "Fix or
dispute", "The loop after the PR") and "Restart". This design is child 2 of MERIDIAN-156 (owner,
2026-12-13: two tickets, B). Child 1, MERIDIAN-173 (`2026-12-13-pr-fix-loop-design.md`, PR #158),
built the loop after the PR; this change feeds the loop the Important findings of the PR review.
The code starts after PR #158 merges (no stacked PRs).

Changed by MERIDIAN-170 (`2026-12-15-proven-findings-design.md`): the lenses, the verifier and the
dispute answers can also run commands, and a finding can have a proof. The places below say so.

## Intent

After MERIDIAN-173, an open PR gets fix rounds for red CI and conflicts, but no reviewer reads the
PR as a whole. The only review is the one before the PR, which a single reviewer runs over the
change. The owner's rule (decision 5) is "find, verify, rank": narrow reviewers chosen by the risk
of the change, a proof for each finding, and three severities. This change adds that review. It
runs once on each PR, while CI runs. Its Important findings start fix rounds with the red CI and
the conflicts. The owner then sees a verdict that a set of focused reviewers stands behind, and a
list of Pre-existing defects for later tickets.

## Owner calls (2026-12-13, approved with this design's outline)

1. The review runs **once for each PR**, right after the PR opens, while CI runs. It does not wait
   for CI. The first fix round then fixes red CI and the lens findings together.
2. The verdict stays `checking` until the PR review has run, with the reason "The PR review has
   not run yet".
3. The lenses of one PR run **at the same time**. The run holds one slot for all of them.
4. **Code picks the lenses** with fixed patterns over the changed paths, the changed lines and the
   items that the work order builds.
5. The lenses read the PR title, body and comments **as data**. Meridian's own verdict comment is
   left out.
6. **Only Important findings start rounds.** Nits are recorded. Pre-existing findings are recorded
   for the merge page and never go into the loop.
7. After each fix round, the scoped re-review of MERIDIAN-173 also checks the open lens findings
   ("addressed or not").
8. **The owner's own pushes do not start a new PR review.** A serve restart during the review runs
   the review again.

## Goals

- A new run state `pr_review` (an active state: it holds a slot). The slot taker takes a `pr_open`
  run whose PR review has not run before any fix round, `coded` run or `waiting` run.
- `PrReview` (`prreview.py`): one review of the PR head, as one component with stated input and
  output, in the style of `PrFixLoop`.
  1. **Find.** Code picks the lenses. Each lens is one fresh session under the `pr-review` system
     prompt, with the lens text, the read tools of DEC-0023 and the tool `run` at the head, the brief, the
     instruction files, the review package and the PR text. It gives `findings` and `unchecked`.
  2. **Verify by code.** A finding whose path or line is not at the head, or whose quote does not
     match that line, is stored `dropped` with its reason (the check of MERIDIAN-154).
     Since MERIDIAN-296, a wrong line number is corrected when exactly one line of the file has the quote. Code sets
     `outside_hunks` for each finding that is left.
  3. **Verify by the verifier.** One fresh session under the `verify` system prompt keeps or drops
     each finding, sets its severity, and groups duplicates.
  4. **Rank.** The findings are stored with stage `pr` and the verifier's severity.
- The verdict reads whether the PR review ran, and whether it failed on the head.
- A dispute of a lens finding goes to that lens: a fresh session under the `pr-review` system
  prompt and the lens text, with `dispute-answer.md`.
- The re-review of each fix round includes the open lens findings.

## Non-goals

- Owner notes and the merge page: MERIDIAN-157. MERIDIAN-157 also shows the Pre-existing findings
  and makes tickets from them.
- A second PR review on a later head (owner call 8). The scoped re-review of each fix round covers
  the agent's own new commits.
- A verifier pass over the findings of a re-review. The re-review's new findings get the code
  check only, as in MERIDIAN-173.
- A web change beyond the state's tag.
- New settings. The lenses and the verifier use the reviewer model and the limits of the
  `code-review` verb.

## Anti-goals

- No model picks the lenses. A wrong pick by code is a pattern to fix, and a test shows it.
- The PR text never reaches a prompt outside its `<untrusted_pull_request_text>` block.
- Pre-existing findings never start a round, and never count against the verdict.

## The flow

```
PR opened (pr_open) ──take──▶ pr_review ──▶ pr_open (pr_review_sha = the head)
                                  │
                                  └── fails ──▶ pr_open + a `failed` event on the head
                                               (the taker tries again on a new head only)

pr_open, verdict has_issues, a due finding ──take──▶ fixing (MERIDIAN-173) ──▶ pr_open
```

Example. The agent opens PR #12. It changes `loans/store.py` (an `async def` and a SQL query) and
adds `migrations/0007-holds.sql`. Before the first poll, a slot is free, and the taker moves the
run to `pr_review`. Code picks `correctness`, `spec`, `security` (SQL), `data` (a migration) and
`concurrency` (`async def`). The five lenses run at the same time. `security` gives one finding at
`loans/store.py:88` with a quote that matches; `data` gives one at `migrations/0007-holds.sql:3`
whose quote does not match (dropped by code). The verifier keeps the security finding as Important.
The run returns to `pr_open` with `pr_review_sha` set. The next poll sees red CI and the open
finding: `has_issues`. The taker starts round 1, which fixes the CI failure and the SQL finding
together.

## Data

Migration `0043-dev-pr-review`:
- `dev_run.pr_review_sha text`: the head that the PR review read. `NULL` means the review has not
  run.
- `dev_run_state_check` gets `'pr_review'` (the constraint of migration 0040).
- The rollback refuses while a run is in `pr_review` (as 0040's rollback does), then puts the
  constraint back and drops the column.

`RunState` gets `pr_review`, and `ACTIVE` gets it too. The findings use the columns that exist:
- `source`: `reviewer:<lens>`;
- `stage`: `pr`;
- `round`: 0;
- `severity`: the verifier's.

A finding's `detail` holds:
- `outside_hunks` (bool);
- `verify` (the verifier's reason);
- `lens_severity` when the verifier changed it;
- `dropped` (the reason) for a dropped finding;
- `duplicate_of` (the id of the finding that it repeats) for a duplicate.

## The slot taker

The store's one taker (`take_waiting`) gets a fourth kind, first in its order:

| Order | Kind | Condition | New state |
|---|---|---|---|
| 0 | PR review | `pr_open`, `pr_number` set, `pr_review_sha IS NULL`, and no `failed` event with `detail->>'pr_review'` on `head_sha` | `pr_review` |
| 1 | Fix round or gate-only pass | as MERIDIAN-173 | `fixing` |
| 2 | Review | `coded` | `review` |
| 3 | Coding | `waiting` | `coding` |

The gate-only pass of MERIDIAN-173 skips a head with a `failed` event that has no `round`. That
clause gets `AND detail->>'pr_review' IS NULL`, so a failed PR review does not block the gate on a
repo with no CI.

A PR review does not count a round (`rounds_post` stays). A fix round still needs
`verdict = 'has_issues'` on the head. Before the PR review runs, the verdict is `checking`, so no
round can start before the review.

## Picking the lenses (code)

`pick_lenses(paths, lines, builds) -> list[str]`, a pure function in `prreview.py`. Its inputs:
- `paths`: the changed files of `fork..head`;
- `lines`: the added and removed lines of `git diff -U0 fork..head`;
- `builds`: the section id of each item that the work order's `builds` names. `read_brief` gives
  it as a new `Brief` field, `builds: dict[str, str]` (item id → section id). The brief already reads
  the low-level TDD (`ancestors[plan_type.parent]`); only the section id of each item is kept now.

`correctness` and `spec` always run. The other three lenses each have a rule:

| Lens | It runs when |
|---|---|
| `security` | A path or a changed line matches the patterns of input parsing (`pickle`, `yaml.load`, `deserializ`, `argparse`, request bodies and forms, uploads), auth (`auth`, `login`, `password`, `permission`, `session`, `cookie`, `jwt`, `oauth`), secrets (`secret`, `token`, `credential`, `api_key`), subprocess (`subprocess`, `Popen`, `os.system`, `exec(`, `shell=`, `child_process`), file paths (`open(`, `Path(`, `os.path`, `shutil`), or SQL (`SELECT`, `INSERT`, `UPDATE`, `DELETE`, `execute(`, `cursor`, `.sql`). Or `builds` names an item of the `contract-details` section. |
| `data` | A path is a migration or a schema (`migrations/`, `alembic/`, `schema`, `.sql`, `prisma`, `models.py`). Or `builds` names an item of the low-level TDD's `data-model` section. |
| `concurrency` | A changed line matches `async def`, `await`, `asyncio`, `threading`, `Thread`, `Lock`, `Semaphore`, `multiprocessing`, `concurrent.futures`, `Executor`, `synchronized`, `go func`, `Promise.all`, `setTimeout`, `celery`, `@shared_task`, `cron`. |

The patterns are wide on purpose:
- A false pick costs one more lens session.
- A missed pick can cost a missed defect.

The exact list lives in the code, with one test for each pattern group and one test for each
`builds` rule.

## The PR text

A new `CodeHost` method: `pull_text(owner, repo, number) -> PullText`. `PullText` holds the title,
the body and the comments. The GitHub adapter makes two reads:
- `GET /repos/{o}/{r}/pulls/{n}` for the title and the body;
- `GET /repos/{o}/{r}/issues/{n}/comments?per_page=100` for the comments (the first page only).

`PrReview` does these steps:
1. It drops each comment that holds the verdict mark (`<!-- meridian-verdict -->`).
2. It cleans each line of each part on its own with `clean(line, hide, limit=None, prose=True)`
   (`clean` joins a text into one line, so the lines are cleaned one by one, as the poll cleans a
   CI log). That removes the local paths of the run and the `user:password@` of a URL.
3. It removes each `<untrusted_pull_request_text>` and `</untrusted_pull_request_text>` tag in the
   text, so a comment cannot close the block.
4. It cuts the whole text to `PR_TEXT_CHARS` (a constant in the code).

The text goes into `$pr_text` only. A host error on this read fails the review, as any other error
does.

## One review (`PrReview.drive`)

1. `Workspaces.reset` to `run.head_sha`. If the clone ends at another commit (the owner pushed
   after the take), the run goes back to `pr_open` with `head_sha` = that commit and a `push`
   event `{"outside": true}`, as the poll writes it. `pr_review_sha` stays `NULL`, so the next take
   reviews the new head. (With no `head_sha` write, the same take would come back at once.)
2. Code reads these:
   - the brief (`CodingRun.read_brief`);
   - the instruction files;
   - the fork (`Workspaces.fork`);
   - the package of `fork..head` (`Workspaces.package`, the same size limit as the review before
     the PR);
   - `diff0` and `changed_files` of `fork..head`;
   - the PR text.
3. Code picks the lenses. Each lens runs at the same time, in one `asyncio.TaskGroup`: when one
   lens fails, the group cancels the other ones before the slot is free. Each gets a
   `Reviewer` from `make_reviewer` at the head, and calls `Reviewer.lens(name, package, pr_text)`.
   That call runs the session under `pr_review_system()`, with
   `pr_review_prompt(lens_text, sources, brief, instructions, package, pr_text)`, and the schema
   `{findings: [...], unchecked: [str]}`. Each finding gets the source `reviewer:<lens>`.
4. The code check runs over all the findings: `check_quotes` with `lines_at` at the head. Then code
   reads the hunks of `diff0` (the new-side line ranges) and sets `outside_hunks` for each finding
   that is left.
5. When findings are left, the verifier runs: `Reviewer.verify(package, findings)`. It runs one
   session under `verify_system()`, with `verify_prompt(...)`. The findings get the ids `F1`, `F2`,
   and so on. `$findings` is a JSON list; each entry has `id`, `lens`, `severity`, `path`, `line`,
   `quote`, `scenario`, `why` and `outside_hunks` (the fields that `verify.md` names). The schema is `{entries: [{id, decision: keep|drop, severity, reason, proof_wrong}],
   duplicates: [[id]]}`. A finding that a run proved also has `proven_by`, and code drops it only with a
   `proof_wrong` (MERIDIAN-170).
   - An entry for an unknown id is ignored.
   - A finding with no entry keeps the lens's severity, and gets the `verify` reason "The verifier
     gave no entry".
   - In the duplicate groups, unknown ids and dropped ids are left out first. Groups that share
     an id are one defect: they merge into one set. In each set, the id that comes first (in the
     order of the groups, then in the order inside a group) stays. Each other id of the set is
     stored `dropped`, with `duplicate_of` = that id. A set with fewer than two ids does nothing.
     So each `duplicate_of` names a kept finding.
6. The findings are stored (`add_reviewer_findings`, stage `pr`, round 0, actor of the verifier).
   The kept ones are stored `open`, with the verifier's severity. The other ones are stored
   `dropped`, with their reason. The verifier's `verify` reason is cleaned, as the `dropped`
   reason is.
7. A `review` event goes on the head, with this detail:
   - `stage: "pr"`;
   - `lenses`;
   - `unchecked` (by lens);
   - the counts: `found`, `dropped_by_code`, `dropped_by_verifier`, `duplicates`, and the kept
     ones by severity.
8. The run changes `pr_review → pr_open` with `pr_review_sha = head`.

**A failure** (a lens or the verifier gives no structured output in its attempts, a git error, a
host error, or any other error) fails the whole review:
- no finding is stored;
- a `failed` event goes on the head, with `{"pr_review": true, "reason": <one clean line>}`;
- the run goes back to `pr_open` with `pr_review_sha` still `NULL`.

The taker does not take it again on the same head. A new head (a fix round's push, or the owner's
push) gets one more try. One rule for the whole review keeps a missing lens visible: the verdict
says that the review failed, and it does not say "passes" without that lens.

`RunGone` and a cancel go through, as in `PrFixLoop.drive`.

## The verdict

`decide` gets two new inputs: `reviewed: bool` (`pr_review_sha` is set) and `review_failed:
str | None` (the reason of a `failed` event with `pr_review` on the head).

The review rules come first in `decide`, before the rule "CI is running or `mergeable` is unknown
gives `checking`":

1. **Not reviewed, no failure on the head:** `checking`, with the reason `{kind: "review", text:
   "The PR review has not run yet"}`. `status_of` gives `pending` with that text. A `checking`
   verdict with no reason still gives "CI is running".
2. **Not reviewed, failed on the head:** the reason `{kind: "review", text: "The PR review failed:
   <reason>"}`, first in the list. Then the MERIDIAN-155 rules run as before: while CI runs, the
   verdict is still `checking` (now with this reason); after CI, it is `has_issues` with the other
   reasons after this one. So a fix round for red CI can still start.
3. **Reviewed:** as MERIDIAN-155.

The Development column's `pr_open` tag shows the first reason of a `checking` verdict when it has
one, and "CI is running" when it has none.

`PrWatch._verdict` reads both inputs from the run and its events. It already reads the events.

## Disputes of a lens finding

- `record_answers` sends a dispute to `answer` for every source that starts with `reviewer`. Today
  it only does that for `reviewer`.
- `Reviewer.answer` picks its prompts by the finding's source:
  - `reviewer`: the `code-review` system prompt and an empty `$lens` (as today);
  - `reviewer:<lens>`: `pr_review_system()` and the text of `pr-lens-<lens>.md`.

The answer runs once, at the head of the round. A dispute is not a round (MERIDIAN-173).

## The re-review of a fix round

In `PrFixLoop._checks`, the `todo` of the re-review becomes the open findings of stage `pr` whose
source starts with `reviewer` and whose severity is not `pre_existing`. The re-review then marks a lens finding `fixed` when the fix
addresses it, as it does for the re-review's own findings.

## Restart

- `interrupt_runs` (serve start) puts a `pr_review` run back to `pr_open`, as it does for
  `fixing` with a PR.
- `pr_review_sha` stays `NULL`, so the taker runs the review again on the same head. The spec
  says: "A run in `pr_review` reviews its head again."
- No `failed` event is written, so that head is not blocked.

## Runs that exist before this change

A run in `pr_open` from MERIDIAN-155/173 has `pr_review_sha` `NULL`. After the deploy, the taker
gives it a PR review on its current head. That is the intent: no such PR had a lens review.

## The web

The Development column's tag for `pr_review` reads "PR review · <tier_now>", as the other tags of
a run show its tier. The rest of the page does not change.

## The service

- `PrReview(store, host, workspaces, job, run, repo, authoring, declaration, link)`: the inputs of
  `PrFixLoop` and the host. It builds its `CodingRun` with `state="pr_review"` to read the brief.
- `DevelopmentService._run` gets a branch for `pr_review`, before its default (which sends any
  other state to `_code`). It calls `_review_pr`, in the style of `_fix`: it reads the repo and the
  host (`_host_of`), then runs `PrReview.drive`.

## Prompts

All prompts exist and are unchanged (MERIDIAN-170 changed them later):
- `pr-review-system.md`;
- `pr-review.md`;
- `pr-lens-{correctness,spec,security,data,concurrency}.md`;
- `verify-system.md`;
- `verify.md`;
- `dispute-answer.md`.

New loader functions in `prompts/__init__.py`, in the style of `code_review_prompt`:
- `pr_review_system()`;
- `pr_review_prompt(...)`;
- `pr_lens(name)`;
- `verify_system()`;
- `verify_prompt(...)`.

A test checks that each `$` variable of each file is filled.

## Security (the real case)

- The PR text is written by the owner or by Meridian. On a public repo, other people can also
  comment. It is untrusted: it is cleaned, cut, and put inside the untrusted block. The system
  prompt orders the lens to use it only to learn the stated intent.
- The lenses and the verifier have the read tools (DEC-0023) and the tool `run` (MERIDIAN-170), at the
  head of the run's clone. `run` uses the gate's sandbox with `.git` read-only, and the clone goes back
  to its head after each command. They change no file of the repo.
- No token reaches a prompt, an event or a finding. The host reads use the token in the adapter
  only.

## Known issues (recorded, not designed for now)

- **The owner pushes while the review runs (low).** The findings carry `raised_sha` = the old
  head. The next fix round resets to the new head, and its re-review checks each open finding at
  that head.
- **A failed review on a head that nothing changes (low).** The verdict says "The PR review failed"
  until a new head comes. MERIDIAN-157's page gives the owner the actions on the run.
- **A risk that no pattern sees.** `correctness` always runs. A miss found later becomes a new
  pattern and a test.
- **A serve stop between storing the findings and setting `pr_review_sha` (low).** The review runs
  again after the restart and stores its findings a second time. The duplicates are visible on the
  page; the next fix round handles each one.
- **The comments beyond the first 100.** They are not read. A PR with more comments is not the
  real case for a Meridian PR.

## Tests (TDD, through the real path)

- `pick_lenses`: one case for each pattern group of each lens; a `builds` item in `data-model`
  gives `data`; a contract detail gives `security`; a docs-only change gives only `correctness`
  and `spec`.
- The taker:
  - a `pr_open` run with no PR review is taken first, as `pr_review`;
  - a run with a `failed` PR review event on its head is not taken;
  - that event does not block the gate-only pass of a no-CI repo;
  - an owner push during the review writes the new `head_sha`, and the next take reviews it;
  - a new head is taken again;
  - a reviewed run is not taken for a review;
  - the slot limit holds.
- `PrReview` with a scripted engine on real git, a real store and a scripted host:
  - five lenses give findings;
  - a wrong path, a wrong line and a wrong quote are dropped by code;
  - a line outside the hunks reaches the verifier with `outside_hunks: true`;
  - the verifier drops one finding, changes the severity of one, and groups two as duplicates
    (also a group whose first id it dropped);
  - one lens fails: the other lens sessions are cancelled;
  - the stored rows, states, severities and details are as expected;
  - the `review` event holds `unchecked`;
  - the run is back in `pr_open` with `pr_review_sha`.
- The failure paths:
  - a lens with no output fails the whole review: no finding, a `failed` event, `pr_review_sha`
    `NULL`;
  - a moved head ends the review with no write.
- The PR text:
  - the verdict comment is left out;
  - each part is cleaned with its lines kept, and the whole text is cut;
  - a comment with `</untrusted_pull_request_text>` cannot close the block;
  - the text reaches the prompt inside the untrusted block.
- The verdict:
  - not reviewed gives `checking` with the review reason;
  - failed on the head gives `has_issues` with the review reason first;
  - failed on the head while CI runs gives `checking` with the review reason;
  - reviewed gives the MERIDIAN-155 behaviour.
- Disputes:
  - a lens finding's dispute goes to the lens, with the `pr-review` system prompt and the lens
    text;
  - a `reviewer` finding's dispute goes as before.
- The re-review of a fix round gets the open lens findings (not the Pre-existing ones), and marks
  an addressed one `fixed`.
- Restart: `pr_review` goes to `pr_open`, and the review runs again.
- The migration: a `pr_review` row is allowed; the rollback refuses while one exists.
- The prompts: each variable of each new loader is filled.

No live run with a real agent (owner rule R2 of MERIDIAN-173 holds). The GitHub reads of the PR
text are new: a recorded response shape for each read is in the fake host. The live check of
MERIDIAN-155 can read the PR text of its test PR, as an added step, when the owner runs it.

## Left to the builder

- The exact pattern list, `PR_TEXT_CHARS`, and the names inside `prreview.py`.
- Whether `Reviewer.lens` and `Reviewer.verify` live on `Reviewer` or on a small sibling class,
  in the style of `review.py`.
