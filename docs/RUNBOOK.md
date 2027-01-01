# RUNBOOK — lessons learned

Per GUIDELINES §5. Review before performing a task, to avoid past mistakes. Newest
entries last within each section.

## Decision lint (DEC-0008)

### Running the fleet-scoped lint

```
bash scripts/lint-decisions.sh            # human output, grouped by source
bash scripts/lint-decisions.sh --json     # findings as a JSON array
```

It reads `decisions-registry.yaml` and resolves `fleet_root` (default `..`) relative to
the registry file, so meridian, portolan, tradewind and binnacle must be checked out as
siblings, each on the branch carrying its migrated records. `scripts/check.sh` does not
run it and must not: `check.sh` gates this repository; the lint checks the fleet.
Check.sh already runs the lint's unit tests (pytest), which is all a repo-scoped gate
should know about the lint.

Exit 0 means no findings, 1 means findings of either severity (a `review` finding is
not ignorable), 2 means the lint did not run.

### Registry and counts are different files

- `decisions-registry.yaml` is **declarative and hand-authored**: sources, id patterns,
  `known_empty`. The tool never writes it, so its comments (such as why sextant's 14
  example ADRs are excluded) survive. A `last_count` field in it is an
  `invalid-registry` error.
- `decisions-counts.json` is **state, owned by the tool**: source name to the last
  successful record count. It is committed so the count floor works on a fresh clone.
  A missing file, or a missing entry for one source, is a first run: no floor, exit 0.

Lesson: `last_count` used to live in the registry and `--update-counts` rewrote the whole
file, silently deleting the header comment. Machine-written values do not belong in a
hand-authored file.

### Clearing `stale-citation` and `partially-superseded-citation`

Both mean: this record cites a decision that a later record replaced (wholly, or in
part), and the citing record does not say it noticed. The fix is to review the citing
record against the replacement and add the replacement to its `reviewed_against`.

**Never** clear it by editing the record that was replaced. That record is history;
changing it to silence a citer falsifies the past and defeats the lint. If the
replacement itself is wrong, supersede it with a new record.

### `--update-counts` only follows a clean run

Run the lint, get "no findings", then rerun with `--update-counts` (or pass it from the
start: it refuses unless the run is clean, and says so). A count taken from a corpus with
findings would bless the problem; for example, it would lower the floor after records
went missing. Commit `decisions-counts.json` with the change that legitimately altered a
count.

### `empty-source`, `duplicate-field`, `replacement-predates-target`

- `empty-source` (review): a registered source yielded no records. Fix the path, or list
  the repository in `known_empty` if it genuinely has no decisions. It is the only signal
  for a new source's first run, before any counts entry exists.
- `duplicate-field` (error): a front-matter key appears twice, at any depth. YAML keeps the
  last silently, so a second `cites:` would delete the first and hide a stale citation.
  Remove one. A merge key (`<<: *base`) is not a duplicate of the keys it merges, but two
  `<<` keys in one mapping are: YAML 1.1 allows one per mapping, and merging several bases
  is written `<<: [*a, *b]`.
- `replacement-predates-target` (error): a record replaces one dated after it. One of the
  two dates is wrong; fix the date, do not remove the replacement.

- `invalid-yaml` also covers a value PyYAML resolves to a type and then cannot construct:
  `date: 2026-13-01`, `2026-02-30`, `!!int 0x`, `!!timestamp nope`. It is one finding for
  that record; the rest of the fleet is still checked. The same value in the registry is
  `invalid-registry`, exit 2.
- `supersession-chain-too-deep` (error): a `superseded_by` chain over 400 records. Not
  reachable by hand-authoring; it means a generated or broken corpus. Such a chain is not
  walked, so citations through it are not checked -- that is what the finding says, and the
  walk stops at exactly the chains reported. A chain running into a cycle is reported as
  `supersession-cycle` only.

Exit 2 is reserved for causes outside the records' content. Do not widen the CLI's
`except` clause to `Exception` to "be safe": an unexpected exception is a bug in this tool
and should look like one, and widening would turn every record-level bug into
"cannot read the corpus" with the corpus unchecked. A test pins this.

### `id_pattern` is trusted

`id_pattern` is a regular expression from hand-authored configuration in this repository,
not untrusted input, and Python's `re` has no timeout. A pathological pattern such as
`(a+)+b` will hang the lint rather than fail it. If a lint run wedges after an
`id_pattern` edit, that is why: interrupt it and simplify the pattern.

### Lowering the floor after a legitimate deletion

Deleting a record makes the source yield fewer records than last run, so `source-shrunk`
fires; any finding blocks `--update-counts`, so the tool can never lower the floor itself.
That is by design: a shrinking corpus should need a human. The procedure:

1. Edit `decisions-counts.json` by hand to the new count for that source.
2. Commit it **in the same commit as the deletion**, so the floor and the corpus never
   disagree on any commit.
3. Re-run the lint; it should now be clean.

### Exit 2 is not exit 1

Exit 1 means the lint ran and found problems in the records. Exit 2 means it did not run:
the **registry** is missing, non-UTF-8, unparseable or invalid (`invalid-registry`), the
`fleet_root` does not resolve, or a counts file that **exists** is unusable, or a record file, a sibling directory or a registered source directory cannot be read
(permissions, `OSError`; a source directory that exists but is unreadable is cannot-run,
not `empty-source`) or is nested too deeply to parse (`RecursionError`)
(`invalid-counts`: non-UTF-8, not a JSON object of non-negative integers, unreadable, or
a directory). A counts file that is simply absent is not an error (first run, exit 0).
`scripts/lint-decisions.sh` also exits 2, before linting, if a registered source
directory does not exist, because a missing sibling checkout would otherwise be reported
as `source-shrunk`. A repo that is present but on an unmigrated branch is different: it
yields `no-front-matter` findings and exit 1.

Nothing was checked on exit 2, so neither "clean" nor "findings" is a truthful answer.
Callers branch on this: treating 2 as 1 sends someone hunting for a record problem that
does not exist; treating 2 as 0 would let an unreadable registry pass the gate. The codes
are the contract: `invalid-registry` means the registry is broken, `invalid-counts` the
counts file. (A non-UTF-8 registry once escaped as an uncaught exception and exited 1,
which read as "findings"; it is caught and exits 2.)

### When the checks retire (FLEET-0002, "narrowing")

The lint is a stopgap for records stored as files. FLEET-0002 (portolan,
`docs/decisions/FLEET-0002-where-the-checks-live.md`) splits its work in two.

**Job B, corpus coherence (the graph checks: `asymmetric-supersession`,
`status-inconsistent`, `supersession-cycle`, `stale-citation`,
`partially-superseded-citation`) is dropped when ALL hold:**

1. the store's constraints and triggers are live;
2. the staleness sweep is live (Binnacle's discovery sweep with the stale-citation
   candidate query; `reviewed_against` becomes a queue resolution);
3. the oracle comparison over the fleet's real corpus produces **identical findings**
   from this lint and from the store. This lint is the reference oracle; a disagreement
   means the SQL is wrong until proven otherwise.

The key and foreign-key codes (`duplicate-id`, `dangling-reference`, `invalid-reference`,
`unknown-source`) are not graph checks in FLEET-0002's classification: they become primary
and foreign keys, and the column-level codes become types and `CHECK` constraints. Schema
constraints, not Job B.

Do not drop a check because the store is believed to do it. Until all three hold, keep
running the lint. Once the store is live, outside a deliberate oracle comparison the
store wins and a disagreeing file lint is the one that is wrong (FLEET-0002 §5).

**Job A, schema validation (is this file a well-formed record?) persists** for as long
as any record is authored as a file. Architectural decisions are written as markdown,
reviewed in a pull request and ratified at merge (DEC-0008), and FLEET-0002 deliberately
keeps that path, so full retirement is not planned and may never happen. The lint
narrows and then persists, small, as a parser, not a second implementation of
coherence. Its test suite outlives it as the oracle's test suite.

The discovery codes (`source-shrunk`, `unregistered-source`, `unloaded-source`,
`invalid-registry`, and the later `invalid-counts` and `empty-source`) become
ingestion-health concerns when discovery becomes a query.

**New codes.** FLEET-0002's table enumerates 27 codes as of its writing; its ruling is the
classification *method* and the oracle rule, not a frozen list. Codes added since are
classified by that method (what each becomes once records are rows), not by amending it.
The lint now has 33 codes:

| Code | Becomes |
|---|---|
| `invalid-counts` | artifact of discovery (the counts file is ingestion state); retires with the discovery codes |
| `empty-source` | artifact of discovery; retires with the discovery codes |
| `duplicate-field` | artifact of files (a store row cannot repeat a column); **Job A**, persists while any record is a file |
| `supersession-chain-too-deep` | artifact of the in-memory walk (a store walks a chain with a recursive CTE); a graph check, retired with Job B |
| `replacement-predates-target` | catalog-driven trigger (a constraint between two rows' dates), a graph check; **Job B**, retired by the same three conditions. The oracle comparison must include it |
| `mutual-partial-replacement` | catalog-driven trigger — Portolan's `edge_validate` idiom, the same family as `asymmetric-supersession`: inserting a partial-replacement edge checks for the reverse edge between the same two rows and refuses it, which is a single indexed lookup. A graph check; **Job B**, retired by the same three conditions, and in the oracle comparison |

`replacement-predates-target` is not reported for a *whole* edge inside a supersession
cycle: `supersession-cycle` owns it, and no date can clear a cycle. The exemption stops
there, because `supersession-cycle` walks whole `supersedes` only: a **partial** edge is
always checked, even when its target wholly supersedes the replacer, since no other check
would say anything.

The one other exemption is the **mutual partial pair** — A replaces part of B while B
replaces part of A — which `mutual-partial-replacement` owns. Such a pair is an error
whatever its dates. Binnacle `ADR 0002` defines replacement over primitives: a ruling that
**was in force**, and a later decision taking a different position on the question that
ruling answered. Neither half of a mutual pair was ever in force before the other, so
replacement between them is **undefined** rather than rare; records written together
partition scope, they do not replace each other. The remedy is to delete one of the two
declarations, never to adjust a date — which is why the ordering check stays quiet: it
would otherwise report the same defect twice and send the reader to fix a date.

The deferral is keyed on exactly that reciprocal condition for exactly that edge. A
backwards partial edge that merely happens to touch a record which is elsewhere half of a
mutual pair is still reported as `replacement-predates-target`. (An earlier version
widened this guard to a broad reachability notion and silently deleted a legitimate
finding; a guard must never be broader than the check it defers to.)

**One-directional** same-day partial replacement remains legal: a decision written in the
morning and partly replaced by a new record that afternoon is real, and `date` cannot
distinguish it.

`replacement-predates-target` flags only `replacer.date < target.date`; a same-day
replacement is allowed because front matter has no finer timestamp to order two records of
one day, so a same-day date typo escapes. That is the accepted residue.

**Revisit trigger (FLEET-0002):** if write-time enforcement of `supersession-cycle` proves
expensive on real volumes, move it to the sweep and record that. It is the one
classification made on expectation rather than measurement.

Step 1b (Binnacle ingestion, `docs/PROJECT.md`) is what makes the first condition
possible; Binnacle `ADR 0002`'s partial replacement, which it needed, shipped in
binnacle-core 0.6.0.

## Decision ingestion (DEC-0008 step 1b)

Spec: `docs/components/decision-ingestion.md`. The command writes the fleet's decision
records to Binnacle's long-term tier, links the replacements, verifies the result and
embeds. It is fleet-scoped like the lint: `scripts/check.sh` and CI never run it.

### Running it

```
bash scripts/ingest-decisions.sh --dry-run   # the plan; no database, no extra, writes nothing
bash scripts/ingest-decisions.sh             # ingest (DSN from MERIDIAN_DSN, or --dsn)
bash scripts/ingest-decisions.sh --json      # the report as JSON
```

Prerequisites for a real run:

- PostgreSQL with the `vector` extension, and its connection string in `MERIDIAN_DSN`
  (or `--dsn`). The `binnacle` schema must be new or already made with dimension 1024.
- The embedder: `uv sync --all-packages --extra embeddings`. `uv sync` is exact, so a
  later `uv sync --all-packages` without the flag removes those packages again; `uv run`
  does not. `scripts/ingest-decisions.sh` does not install the extra.
- The first real run downloads the model (about 2.3 GB) into the Hugging Face cache.
  A run with nothing to embed loads nothing; a later run with a backlog loads the model
  from the cache.

**Always run `--dry-run` first.** It prints the whole plan (per record: global id, store
id, domain with `(defaulted)` when the front matter had none, the mapped fields; then the
links and the findings) and ends with `recorded 0, linked 0, embedded 0`. With `--json`
the same plan is one document; `recorded`, `moved` and `linked` are `[]` and `embedded`
and `backlog_empty` are `null`. If the lint finds anything, the dry run prints the lint's
findings (with `--json`, the lint's JSON array) and stops there.

A real run prints the same lines with the state of each record (`new`, `unchanged`,
`moved`, `drifted`) and ends with `recorded N, linked N, embedded N`, followed by
`, backlog 0` only when the embed phase finished with nothing left. In the
JSON document `recorded` and `moved` are lists of global ids and `linked` is a list of
link objects.

### Exit codes

| Code | Meaning |
|---|---|
| 0 | Clean: no finding of any code. After a clean real run `decisions-counts.json` is rewritten with this run's counts; a clean dry run writes nothing. |
| 1 | Findings (lint or ingestion), including `skipped-status`, in a dry run as in a real one. |
| 2 | Could not run. The causes the lint shares (registry, counts file or corpus unreadable), and four of ingestion's own: a record's file resolves outside the fleet root (a repository that is a symlink to elsewhere); no DSN; the `embeddings` extra is not installed (the message names the install command); the store cannot be used, printed as `cannot use the store (<ExceptionType>): <error>`, because the DSN is malformed, the store is not reachable, or the schema was made with a dimension other than 1024 (the command does not repair a schema). Any database error during the run ends this way. |

Exit 1 before exit 2, within limits. An unusable registry, counts file or corpus is exit
2 before any finding; a record outside the fleet root is exit 2 before any ingestion
finding (lint findings come first). Lint, gap (`mapping-gap`, `invalid-subject`) and
`link-end-not-ingested` findings are exit 1 before the DSN, the extra and the store are
looked at: a corpus with a gap exits 1 on a machine with no DSN, and nothing is written.
A plan whose only findings are `skipped-status` is not blocked, so a real run with no DSN
is exit 2. As with the lint, do not treat 2 as 1: nothing was checked
or written because of a problem outside the records. One 2 comes late: if the counts file
cannot be written after a clean run, the records are stored and the exit is still 2.

### Findings and their repair

| Code | Means | Repair |
|---|---|---|
| `mapping-gap` | a record has no heading for a required field (`scenario`, `outcome`, `reasoning`) | add a heading to the record, or a row to the heading table in the spec (§3) and the mapping; nothing is written until none is left |
| `invalid-subject` | a `subjects` entry is not `kind:identifier` | write the entry as `kind:identifier` |
| `file-drift` | a stored record's file has changed since it was ingested | the stored record stands and is not rewritten; a change of mind is a new decision. The finding returns on every run until the Binnacle metadata verb exists (spec §8) |
| `oracle-disagreement` | the store refused a link the lint accepted | stop and file a defect: the lint and the store differ on what a replacement is. Do not retry; the run ended before verification and embedding |
| `embedding-failed` | the embedder failed after the records and links were written | the records are stored; repair the cause (no network and no cached model, a wrong dimension) and run again, which embeds the backlog |
| `skipped-status` | a record is `proposed` or `withdrawn`, so it is not ingested | none needed to continue; the rest is written and the exit is still 1 |
| `link-end-not-ingested` | a replacement names a record that is not in this run | ingest the other end (give it an ingested status, or add the missing record) |
| `verify-status`, `verify-link-missing`, `verify-link-extra`, `verify-count` | the store disagrees with the corpus after the write | a defect in ingestion or a store changed by hand; investigate, do not edit rows to match |

An edited `part:` on a link that is already stored is reported as a pair,
`verify-link-missing` (the new text) and `verify-link-extra` (the stored text), and is not
written: the store keeps one link per replacer, kind and target, and its part never
changes. As with `file-drift`, a change of mind is a new decision.

A `moved` record (same content, new path) is shown in the state column and in `moved`.
It is not a finding and it is not written: updating the stored path needs the same
metadata verb.

### Embeddings

The embed phase runs after verification, on every run that got that far, and embeds
every decision in the schema that has no embedding, not only the fleet's records. The
model, its revision and the vector dimension (`BAAI/bge-m3`, 1024) are constants in
`meridian.adapters.integrations.embedding`. A change of model is a fleet decision and a
re-embed of everything, not a code edit.

### `subjects` exist only on Meridian's records

Only Meridian's records have `subjects`, so `by_source` and `relevant` return subject
refs for those records only. A record from another source has none, because its source
has no such field, not because ingestion lost it.

## Document model (FR-1.16)

The one declaration of the document model — the PRD's and the FRD's sections,
fields, id patterns, criterion shapes, review-item kinds and ratings, and each
type's lane — is the highest `packages/meridian-core/src/meridian/domain/docmodel/v<N>.yaml`
(now `v4.yaml`; `v1.yaml` to `v3.yaml` are frozen), shipped as package data. Everything that must agree with it is generated from
it at run time; nothing generated is committed, so nothing can drift.

### Reading what it produces

```
meridian docmodel show prd --template        # the markdown template (FR-1.9)
meridian docmodel show prd --checks          # one line per single-document check (FR-1.13)
meridian docmodel show frd --schema          # the agent output schema, JSON (FR-1.15)
meridian docmodel show frd --instructions    # the format instructions (FR-1.16)
meridian docmodel show prd --checks --declaration-version 1
```

Exit 0: printed. Exit 2: usage error, an undeclared type (the message lists the
declared ones), or an absent version.

### Changing the declaration

Edit the declaration by pull request, like a decision record. A merged version
is frozen: a change means a new `v<N+1>.yaml` beside it, and the old files stay
so a stored revision can always be read under the rules it was written with
(spec §3). The freeze test (`test_declaration_freeze.py`, shipped with the
storage piece) enforces it through `PINS`, the sha256 of each version's bytes.
Adding a version adds its pin and never changes an existing one. For example,
v2 (the `major` rating's effect becomes `refuse`) copied `v1.yaml`, changed
`version:` and the one rating, and added
`2: "<sha256 of v2.yaml>"` to `PINS`; `PINS[1]` stayed as it was. Print a pin with
`shasum -a 256 packages/meridian-core/src/meridian/domain/docmodel/v2.yaml`.
v3 (strikethrough becomes content: `normalization: strip: [emphasis, strong]`)
was added the same way, with `3: "<sha256 of v3.yaml>"`.
v4 (the blueprint is renamed TDD, DEC-0013: `goes_to: tdd`) was added the same way, with
`4: "<sha256 of v4.yaml>"`; v3 kept `goes_to: blueprint`, which the loader still accepts for
versions up to 3.
Every pin must equal its file, the highest version's included, so an edit to a
merged file fails the test; a version still on an unmerged branch may change, and
its pin is updated with it.
Keep item kinds and ratings unchanged in a new version unless the `thread`
CHECKs (migration 0001) change with it: they are a snapshot of that vocabulary.

### Reading its errors

A bad declaration never loads partially: `DeclarationError`'s message starts
with the dotted path of the first problem, for example
`document_types.prd.sections[4].item.fields[0]: unknown key 'requried'`. A bad
*document* is different — `check_document` returns findings
(`meridian docmodel show <type> --checks` lists what it checks) and raises only
for an undeclared document type.

## Running Meridian locally

Meridian runs against its own PostgreSQL database, `meridian`, with the `vector`
extension:

```bash
createdb meridian
psql meridian -c 'CREATE EXTENSION vector'
```

Then write the configuration file, `~/.config/meridian/meridian.toml`:

```toml
dsn = "postgresql://localhost/meridian"   # the `meridian` database, never a `_test` one
operator = "human:you"                    # who acts in the portal; must start `human:`
scratch_dir = "~/meridian-scratch"        # agent work folders; outside every Git repository
portal_origin = "http://localhost:3000"   # optional; the web app's origin (CORS)

[agents.profiles.sonnet]
backend = "claude"
model = "claude-sonnet-5-5"

[agents.profiles.codex]
backend = "codex"
model = "<a Codex model id>"

[agents.verbs]
default = "sonnet"                        # every verb with no entry and no type profile
review = "codex"                          # one example verb on the Codex profile
```

**Each possible setting** is in `docs/meridian.example.toml`, with a comment for each key.
A test loads that file with the real reader, so it is correct for this version.

**The thinking depth.** A profile can have `effort`: `"low"`, `"medium"`, `"high"`, `"xhigh"`
or `"max"`. With no value, the model uses its own default. Tradewind passes it to Claude
and to Codex (for Codex, `"max"` is sent as `"xhigh"`). A `langchain` profile with `effort`
stops the start, because the setting has no effect there. A model that does not have a
level uses a lower one (Claude gives `"high"` for `"xhigh"` on most models) or refuses the
run. This needs Tradewind v0.17.0 or later, which the repository installs.

**A review by a different model.** A document is written by the profile of its writing
verb (`design`, `low-level-design`, `plan`, `revise`) and reviewed by the profile of
`review`. When the two are different models, as in the example, the review is a second
opinion from another model, not the writer's model reading its own text. This is
configuration only. gstack and Compound Engineering use a second model for the review of
a plan (`docs/research/plan-formats.md` §8).

Every agent limit is set in the file. Each value is a positive integer or the string
`"none"` (no limit). A key that is absent keeps its default.

| Key | Default | Meaning |
| --- | --- | --- |
| `time_cap_seconds` | 1800 | Time cap of every run |
| `tool_calls` | 60 (150 for `describe`, `design`, `low-level-design`) | Tool calls in one session |
| `max_attempts` | 3 | Turns in one run, the first included |
| `prompt_chars` | 300000 | Size of the prompt; over it, parts are reduced |
| `read_chars` | 300000 | Size of all tool results in one run |
| `input_tokens` | none | Soft cap on the input tokens of one run |
| `output_tokens` | none | Soft cap on the output tokens of one run |
| `allowed_tools` | each tool | The tools that a session can have |

Each key goes in `[agents]` (all verbs), in a type table or in a verb table. The verb wins
over its type, and the type over `[agents]`. Every run has the time cap, also a run that has
no tools.

**The token caps are soft.** Code checks them after each turn, on the sum of the turns of
the run. A good turn that passes a cap is kept. No more turn is sent after it (no repair
turn, no second try): the run fails with the reason "stopped at its token cap". The caps
act on a run, not on the small side sessions (the rater, the explanation, the owner brief).
The input cap counts all the input: the new tokens, and for Claude also the tokens that are
read from the cache and written to it. Known limit: on Codex, a second turn in one session
can count the tokens of the first turn again, so a cap can stop a Codex run early.

**The allowed tools.** The tools are `read_items` (an item of the document or of a document
above it), `list_files`, `read_file` and `search` (a source repository), and `web_search`
and `fetch_url` (the web). With `allowed_tools`, a session can have only the tools of the
list. A run that needs a tool that is not on the list stops before it calls a model, and its
reason names the tool, for example "review needs the tool read_file". A lookup needs its
one web tool (`web_search` for a search, `fetch_url` for a page) and refuses with no run
when that tool is not allowed. The web is an extra of a design round: a round whose verb
does not allow `web_search` runs with no web, and one that allows `web_search` but not
`fetch_url` searches and reads no page (on Codex, pages come with the search itself, and
Meridian cannot stop them). In a side session (the rater, the executor pass)
a tool that is not allowed skips that session, and the run goes on. `allowed_tools = "none"`
in a verb table takes away the list of its type: each tool is allowed again.

**The limits of one tool.** A table `tools.<tool>` in `[agents]`, in a type table or in a
verb table sets, for one run (a session that opens again after a lost one keeps its counts):

| Key | Meaning | What the agent gets at the limit |
| --- | --- | --- |
| `max_calls` | The number of calls of this tool | "the limit of 40 calls of read_file is reached; use what you have" |
| `result_chars` | The size of one result | The first characters, and the note "(cut at 30000 of 51234 characters)" |
| `timeout_seconds` | The time of one call | "the tool search did not answer in 30 seconds" |

```toml
[agents.types.reviewer]
allowed_tools = ["read_items", "read_file", "list_files", "search"]
output_tokens = 20000

[agents.types.reviewer.tools.read_file]
max_calls = 40
result_chars = 30000
```

The limits of tools are joined tool by tool: a verb table can add a limit for one more
tool, and the limits of its type for the other tools stay. For one tool, the table of the
verb replaces the whole table of its type: write each key again there. A call that
`max_calls` refuses still counts as one of the `tool_calls` of the session. The two web tools run in the
backend, so a `tools.web_search` or `tools.fetch_url` table stops the start. The verbs are `draft`, `revise`, `review`, `extract`,
`detail`, `describe`, `options`, `design`, `design-details`, `low-level-design`,
`decisions`, `lookup`, `builder` (the builder pass, see "The design review loop") and
`plan` (the plan run, see "The plan") and `plan-fix` (the fix run of the review-fix loop; it has its own table, so the profile and
the limits of `[agents.verbs.plan]` do not apply to it).
The two Details phases and the design phases use the verb of their run, not the name of the
phase. Example: details 1 and details 2 both read `[agents.verbs.design-details]` (there is
no `design-details-1` table); design 1 and design 2 of a low-level TDD read
`[agents.verbs.low-level-design]`. Limits are used in
this order: the verb table, the table of the verb's agent type (see "Agent types"), `[agents]`,
the shipped default of the verb, the global default.
Example: `tool_calls = 40` in `[agents]` also lowers `design` from 150 to 40; add
`tool_calls = 150` in `[agents.verbs.design]` to keep 150 for it. A verb table can also
name the profile:

```toml
[agents]
max_attempts = 5
prompt_chars = "none"

[agents.verbs.describe]
profile = "codex"            # optional; `describe = "codex"` still works
tool_calls = "none"
time_cap_seconds = 3600
```

`"none"` means: no timeout; no tool-call cap; no attempt limit (a run ends only on success
or the time cap); the prompt is never reduced; no read is refused.

**Agent types (MERIDIAN-25).** Each verb belongs to one agent type: the job that its agent
does. One table for a type sets the profile and the limits of all its verbs:

| Type | Verbs |
| --- | --- |
| `drafter` | `draft`, `extract`, `detail` |
| `designer` | `options`, `design`, `design-details`, `low-level-design`, `plan` |
| `editor` | `revise`, `plan-fix`, `improve` |
| `reviewer` | `review`, `builder`, `executor`, `consistency`, `rate`, `complete`, `examples`, `appraise`, `match-defects` |
| `recorder` | `decisions`, `explain`, `owner_brief`, `pin-propose` |
| `researcher` | `describe`, `lookup`, `research`, `research-skip`, `check-propose` |

```toml
[agents.types.designer]
profile = "sonnet"

[agents.types.reviewer]
profile = "opus"             # each review is a second opinion from another model
time_cap_seconds = 900
max_attempts = 2
```

A type table takes `profile`, `time_cap_seconds`, `tool_calls` and `max_attempts`. A verb
entry wins over its type: the profile of a verb is its entry in `[agents.verbs]`, else the
profile of its type, else `default`. A limit is used in this order: the verb table, the type
table, `[agents]`, the shipped default. Example: with the tables above,
`[agents.verbs]` `builder = "sonnet"` keeps the builder pass on Sonnet, and its time cap is
still 900. The session verbs (`rate`, `explain`, `complete`, `examples`, `owner_brief`, `appraise`, `match-defects`, `improve`, and `executor`: the
sessions of the builder run on a plan) take the profile and the limits of their type; they
have no table of their own. One limit in a type table gives all verbs of the type the same value.
Example: `tool_calls = 100` in `[agents.types.designer]` lowers `design` from its shipped 150
and raises `plan` from 60. The older `[models]` form can have type tables for limits only. An unknown type or key stops the
start.

Risk: with `max_attempts = "none"`, a run whose output never passes repeats until its time
cap. With `time_cap_seconds = "none"` too, it repeats until the API stops. The product has no
run cancel. Stop it with `scripts/service.sh restart api`; the run is marked failed at the next
start.

- `[models]` alone still works: it is one Claude profile. It does not work together with
  `[agents.profiles]`; keep one.
- Codex always runs read-only. It can still read files on the machine.
- Cursor is not supported yet: Tradewind's Cursor backend gives no structured output.
- `api_key_file` is only for a `langchain` profile, and a `langchain` profile requires it.
- Before a verb uses a model other than Claude Sonnet, run the evals with that backend
  and model (`packages/meridian-core/evals/README.md`; web-lookups spec §0).

`meridian serve` refuses to start when:

- a required key (`dsn`, `operator`, `scratch_dir`) is missing;
- `operator` is not `human:<id>`;
- `scratch_dir` is inside a Git repository;
- `[models]` and `[agents.profiles]` are both present;
- a `langchain` profile has no `api_key_file`, or an `api_key_file` is missing or empty;
- a profile uses the `cursor` backend;
- `[agents.verbs]` names an unknown verb or profile;
- `[agents.types]` names an unknown agent type, profile or key;
- a profile has an `effort` that is not one of the five values, or a `langchain` profile
  has an `effort`;
- `allowed_tools` or a `tools` table names a tool that Meridian does not have, a `tools`
  table has a key that is not `max_calls`, `result_chars` or `timeout_seconds`, or a web
  tool has a `tools` table;
- `[agents]` or a profile has a key that Meridian does not know (a wrong spelling, for
  example `efort` or `explain_pas`);
- `[agents.verbs.rate]`, `[agents.verbs.explain]`, `[agents.verbs.complete]`,
  `[agents.verbs.examples]`, `[agents.verbs.owner_brief]`, `[agents.verbs.appraise]`, `[agents.verbs.match-defects]` or
  `[agents.verbs.improve]` is a table: `rate`, `explain`, `complete`, `examples`, `owner_brief`, `appraise`,
  `match-defects` and `improve` take a profile name only;
- `[agents] web_lookups`, `[agents] delete_transcripts`, `[agents] consistency_pass`,
  `[agents] rating_pass`, `[agents] explain_pass`, `[agents] completeness_pass`,
  `[agents] examples_pass`, `[agents] owner_brief_pass` or `[agents] appraisal` is not `true` or `false`;
- a limit key (`time_cap_seconds`, `tool_calls`, `max_attempts`, `prompt_chars`, `read_chars`) is
  not a positive integer or `"none"`, or a verb table has a key that is not a limit key or `profile`.

Start the API and the web app:

```bash
scripts/service.sh start                 # the API, then the web app (dev mode); returns
scripts/service.sh restart api           # after a pull: stop the API and start it again
scripts/service.sh restart web --mode prod   # next build, then next start
scripts/service.sh stop                  # the web app, then the API
scripts/service.sh status                # running or stopped, PID, mode, URL
scripts/service.sh logs api              # the last 50 lines of .run/api.log
```

Each part runs in the background in its own process group. Its PID file and log are in
`.run/`. A start first runs `uv sync --all-packages` (API) or `pnpm install
--frozen-lockfile` (web app), then waits until the part answers (`GET /health` for the
API). A restart without `--mode` keeps the web app's last mode. The script does not
start a part on a port that another process holds, for example a `meridian serve`
that you started by hand. `MERIDIAN_CONFIG`, `MERIDIAN_API_PORT` (8000) and
`MERIDIAN_WEB_PORT` (3000) change the config path and the ports; with another web port,
set `portal_origin` in the config to match, or the browser cannot call the API.

By hand, in two terminals:

```bash
meridian serve [--config PATH] [--host 127.0.0.1] [--port 8000]
pnpm --filter meridian-web dev
```

At start, `meridian serve` applies the migrations and marks every run left `running`
as `failed` ("Meridian restarted"); it logs how many.

Run only one `meridian serve` at a time. A second start on the same database is refused and
changes no work of the first.

Tests never use this database (DEC-0015). They use a database whose name ends in
`_test`: the fixtures refuse any other name. `bash scripts/check.sh python` starts a
throwaway Postgres in Docker (`meridian-check-pg`) when `MERIDIAN_TEST_DSN` is unset and
stops it on exit. CI sets `MERIDIAN_SKIP_TEST_DB` and has no database, so the database tests
skip there: run the full gate locally before each PR. The core and API tests run in parallel (`pytest -n auto --maxprocesses
8`). Each worker migrates one scratch schema, and each test empties its tables first; a
test marked `fresh_schema` gets a schema of its own. To run one test file alone, leave
out `-n`.

### Transcripts of test runs

- The Claude backend writes a transcript of each session under `~/.claude/projects/` (or
  `$CLAUDE_CONFIG_DIR/projects/`) and keeps it 30 days by default. A transcript holds the
  prompt text.
- `[agents] delete_transcripts = true` deletes the transcript of each session when the session
  closes. Set it only on a test or trial instance. The default is `false`: the server keeps
  the transcripts. The evals and the live tests always delete them.

### Consistency pass

- `[agents] consistency_pass = true` is the default. With `false`, a review of a TDD or a
  low-level TDD starts with no consistency pass first.

### Rating pass

- **Not ready: keep it off.** Against the owner's blind ratings of 20 review items, its rater
  agreed on 3 of 20: the owner rates for a coding agent as the builder, and the rater's prompt
  does not yet. A later change fixes its rule (MERIDIAN-91).

- `[agents] rating_pass = false` is the default. With `true`, each review (full, narrow,
  parent changed; every document type) opens one more session, the rater, after its output
  passes the checks. The rater rates the review's findings again, and Meridian stores the
  rater's rating (`docs/components/rating-pass.md`).
- Set `[agents.verbs] rate = "<an Opus profile>"` when you turn it on. Without it the rater
  uses the profile of its agent type (`reviewer`), else the default profile. A Sonnet rater rates too many findings blocking (rating-pass §1).
- A changed rating ends the note with "(Rating pass: <why>)". The run's `usage["rating"]`
  gives the number rated, each change, the rater's tokens and the state. When the state is
  `failed`, the review kept its own ratings.

### Explain session

- `[agents] explain_pass = false` is the default, until the measure of
  `docs/components/readable-items.md` §4 passes. With `true`, each review opens one more
  session after it stores its items (and after the rating pass). The session writes four
  parts for each finding: background, the item in plain words, what the documents say (exact
  quotes with their ids), and what goes wrong if it stays. The page shows them under the note.
- `[agents.verbs] explain = "<profile>"` names its profile. Without it the session uses the
  profile of its agent type (`recorder`), else the default profile.
- Code checks only the quotes. A quote that is in no text is dropped, and the part "The
  documents say" ends with "(a quote was dropped: not in the text)". A quote with a wrong id
  shows with no id.
- The run's `usage["explain"]` gives the number explained, the dropped quotes, the tokens
  and the state. When the state is `failed`, the items have no explanation; the review is not
  affected.

### Owner brief

- `[agents] owner_brief_pass = true` is the default (the owner's reading test passed,
  2026-11-30; `docs/components/owner-brief.md` §4); `false` turns it off. Each review of a
  **TDD** or a **low-level TDD** opens one more session after it stores its items, at the same time as the
  explain session. The session writes the owner brief of the reviewed revision in five parts:
  what this is, how it works, the decisions that matter, the risks, and what is not built. The
  page shows it at the top, and each statement links to the blocks it comes from.
- `[agents.verbs] owner_brief = "<profile>"` names its profile. Without it the session uses the
  profile of its agent type (`recorder`), else the default profile.
- Code checks the citations (a block id that is no block is dropped; a statement with no
  citation left is dropped) and each decision id (a Design Decision of the document or of its
  `follows`; else the decision is dropped). When "what" or "how" is empty after the drops, no
  brief is stored.
- The run's `usage["owner_brief"]` gives the counts per part, the drops, the tokens and the
  state. When the state is `failed`, the page keeps the older brief (with the line "This brief
  is from revision N"); the review is not affected.

### Completeness pass

- `[agents] completeness_pass = false` is the default, until the measure of
  `docs/components/completeness-pass.md` §4 passes. With `true`, each **full** review of a
  **low-level TDD** opens one more session after its output passes the checks, and before the
  rating pass. The session runs four checks over the whole document (endings, names, inputs
  and outputs, errors) and gives each gap where the document is silent or incomplete. Each gap
  becomes a `missing` finding of the same review: it is rated, stored and explained like the
  review's own, and the owner can reject it.
- `[agents.verbs] complete = "<an Opus profile>"` names its profile. Without it the session
  uses the profile of its agent type (`reviewer`), else the default profile. The test found fewer false gaps with Opus (completeness-pass §3.5).
- A gap's note starts with "[complete: endings]", "[complete: names]", "[complete: inputs]" or
  "[complete: errors]". A gap whose quote is in no text is advisory, and its note starts with
  "(quote not found)". A gap that fails an item check (for example, an item that does not
  exist) gets one repair turn; when it still fails, only that gap is dropped.
- The run's `usage["complete"]` gives the number of gaps, the number by check, the dropped
  gaps, the tokens and the state. When the state is `failed`, the review stored only its own
  items; the review is not affected. The session has at most 300 seconds, and it leaves time
  for the rating pass.

### Appraisal

- `[agents] appraisal = true` is the default (MERIDIAN-256); `false` turns it off. After a round,
  an agent says what each item was worth, what the review did not ask, and which problems it
  missed. The results are in the table `appraisal`.
- It starts when the next review of the document starts, when you ratify the document, and when
  Meridian starts (for the ratified documents that have items left). It works in the background:
  it takes no run lock, and no step waits for it. The cost is about one session for each review.
- `[agents.verbs] appraise = "<profile>"` names its profile. Give it another model than `review`,
  because a model can favour its own work. Without it the session uses the profile of its agent
  type (`reviewer`), else the default profile.
- When it fails, the log has "a group was not appraised", the document is not affected, and the
  next appraisal takes the same items.
- A stop of Meridian does not wait for an appraisal: it cancels it. The next review of the
  document or, for a ratified document, the next start of Meridian takes the items again.

### Improvement of the review prompt

The button "Evolve" at the top right of each page starts it (MERIDIAN-259). How it works:
`docs/components/prompt-improvement.md`.

| Key in `[agents]` | Default | Meaning |
| --- | --- | --- |
| `improve_start` | `"manual"` | `"manual"`: you press "Evolve". `"automatic"`: Meridian starts one by itself when it is ready, but not after one that failed or was stopped |
| `improve_after` | 10 | The judged reviews that a start needs, 1 to 1000 |
| `improve_rounds` | 12 | The most new texts that one improvement tries, 1 to 50 |

The three are also on the Settings page, "Prompt improvement". A saved value
is for the next improvement, not for the one that runs. `[agents.verbs] improve = "<profile>"` names the profile that writes the
texts, and `match-defects` and `appraise` those that judge the reviews. The reviews use the profile of
`review`.

**What you do.**

1. Wait until the words next to the button say "12 new reviews" and not "4 of 10 reviews". The
   appraisal must be on: without it, no review is judged and the count stays the same.
2. Press "Evolve", read the panel, and press "Start". Expect about 9 minutes for each round and 70
   minutes for the rest. With 12 rounds that is about 3 hours. It uses the same accounts as your
   reviews, so start it when you do not need the usage limit for other work: it uses about 2.3 times
   what the first real one used. That one had five documents, 12 rounds, Sonnet 5.6 and the judge Opus
   5.6: 2 hours and 204 reviews (64 in the learning, 40 in the repeats and 100 in the final check).

   It reviews seven control documents. A judged PRD, FRD or TDD of yours takes the place of one of
   them in the check, or is added to the learning (`prompt-improvement.md` §3). A TDD of yours in the
   learning adds about 40 minutes, and about 0.8 times the usage of the first real one.
3. Work as usual. The words show the step. Press them for the page "Prompts".
4. When the header shows "Check new prompt", read the result there: the numbers and the changed text.
   Press "Approve": the next review uses the text, with no restart, and the count of new reviews starts
   again. Or press "Refuse" and give a reason:
   the next improvement gets it.

**Go back** with "Use this version" in the list "Versions" on that page; the file of Meridian is in it.
After an update of Meridian that changes a file of this prompt, the file is in use again. The page says
so, and the next improvement tries your text first.

**Stop it** with "Stop" on the page "Prompts". A stop of `meridian serve` stops it too. The prompt
does not change, the reviews count again, and a new start begins again from the first round.

**Transcripts.** Each review and each judge is an agent session. With `delete_transcripts = false`, the
default, one improvement leaves more than 500 transcripts in `~/.claude/projects/`; Claude Code deletes them
after 30 days. They can have the text of your documents.

**When it failed**, the page "Prompts" shows the reason, and the log has "The improvement failed
after N reviews". Remove the cause, then press "Evolve" again.

| Reason | What to do |
| --- | --- |
| A usage limit or a sign-in of the agent | Wait for the reset, or sign in again. Fewer rounds use less |
| A time limit of a session | Start again. If it repeats, increase `time_cap_seconds` of that verb |
| A database error | Look if PostgreSQL runs |

"The end of the improvement is not recorded yet" in the log: the database did not answer at the end.
Meridian writes the end at the next read of the state, or sets the row to `stopped` at its next start.

### Web lookups

- `[agents] web_lookups = true` is the default (DEC-0024). A `meridian.toml` copied from
  an older example can still have `web_lookups = false` in it: then no run goes to the web. With `true`, a research run, a
  design round and the review of a TDD search the web and open pages by themselves; each
  query and each URL is recorded with the run. Set it to `false` and no run goes to the web.
  A lookup of one fact can run too; the portal actions for it are not built, so today
  nothing in the portal starts a lookup.
- What a lookup sends depends on its mode:
  - Gated search (Claude): only the query the owner approved.
  - Observed search (Codex): Codex picks its own queries and opens its own pages. Each
    one is recorded and listed in the item.
  - URL: only that URL. No redirect is followed.
- A lookup stores the URL and a short quote. It never stores a page in Meridian's database. Tradewind's session history (a SQLite store in the scratch folder) keeps the tool results.
- The item: `confirmed` and `not found` give an advisory confirmation. `contradicted`
  gives a blocking finding that is a conflict; the owner settles it before ratification.
- A URL lookup of a fact that has a lookup item replies on that item and raises no new
  item. `contradicted` also raises a new conflict finding.
- The evals measure the other verbs. No eval measures a lookup yet.

### The research run

- `POST /documents/{id}/research` starts a research run on a TDD or a PRD. The body gives `sources` (the names of the
  source repositories that the sessions read; an empty list is no source) and, optionally,
  `subjects` (none: each subject). The portal has no button for it yet.
- **A new PRD (`POST /documents`) starts its research first**, with the subjects
  `features`, `domain`, `pitfalls` (web) and `existing` (local, only with `sources`).
  The first draft starts by itself when the research ends with no open blocking question;
  else answer the question, then start the draft. With `"skip_research": "<reason>"` the PRD
  skips the research: the skip is recorded as a research run, and each first draft (also a
  redraft after a reject) carries one `skipped` claim for each subject (DEC-0025).
- The run opens one session for each subject, all at the same time. Each session has the
  limits of the verb `research` (agent type `researcher`): its own time cap, tool calls and
  read budget. So a TDD run can use up to four times those limits.
- A session writes claims. Code refuses a claim with no checked cite: a `verified` claim
  cites a file that the session read or a record that Binnacle holds; a `cited` claim has a
  URL that the session opened and a quote that the page holds. A session gets one more turn
  to correct refused claims; a claim that is still refused is left out. The run record
  (`usage["research"]`) lists each refused claim with its reason.
- Code stores the claims in the Research section as a revision by `engine:meridian`. There
  is no suggestion to accept. Nobody can change a claim by hand. To correct a claim, run
  the research of its subject again (`subjects`): the new claims replace the old ones of
  that subject.
- A fact that the session could not find a source for is a question item on the Research
  section, for the owner. A gap in a session's own reading (a page that gave an error, so
  it read another copy) is not a question: the run record keeps it under the subject's
  `gaps`. A fact that the document needs and that has no source is still a question.
- After the subject sessions, one join session reads all claims and questions of the run.
  It does no research. Code makes one question item of each group of questions on one
  point (each question's text, numbered, at the highest rating), and drops the `use` of a
  claim that goes against a recorded decision (a claim of the subject `decisions`). No claim
  is merged. The run record (`usage["research"]["join"]`) and the result line say what was
  joined. A join that fails changes nothing.
- A session that fails (its time cap, an engine error, no claim that passes) gives its
  subject one `nothing-found` claim with the reason. When the subject has claims from an
  earlier run, those claims stay. One failed subject does not fail the run.
- For a TDD, the subject `existing` is the Describe run. It starts by itself when the
  research run has ended, with the same sources, and its result is a suggestion as before.
  With no source, `existing` is left out; `decisions` is left out too when Binnacle is not
  connected. The result line of the run says so.
- On a backend that opens pages inside its own search (Codex), Meridian has no page text.
  A `cited` claim from such a page is refused, and the fact becomes a question.
- **The options run waits for the research.** `start_options` (and the portal's "Propose
  options") is refused while the Research section of a TDD is empty, or while a blocking
  question on that section is open. The document detail gives the reason in
  `research_wait`. Either run the research, or skip it: `POST
  /documents/{id}/research/skip` with a `reason` (the portal: "Skip the research"). A skip
  gives each subject that has no claim one `skipped` claim with the reason.
- **A decision rests on checked claims.** The options, design and low-level design runs
  get the rule "follow each claim's `use`, and name the claims an item rests on in its
  field `research`". Ratification is refused while an item rests on a claim that states no
  fact (`nothing-found` or `skipped`). The TDD review has the criterion `research`
  (declaration v23).
- The portal has "Run the research" (with the sources to read) and "Skip the research" on a
  TDD. The readable Research page comes later.
- **Skip modes** (research.md §19). `[agents] research_skip` in `meridian.toml` is `ask`
  (the default: the owner runs or skips the research), `rule` or `assisted`. In `rule` and
  `assisted`, a new PRD and a new TDD start a check run (verb `research-skip`) in place of
  the research. The check gives `research` or `skip` for each subject. In `rule` the
  research of the `research` subjects follows by itself.
- **The dialog (`assisted`).** The document page shows the agent's verdicts, ticked as the
  agent suggests, and the source boxes. Change the ticks and press Confirm. A subject that
  you untick against the agent's advice needs your reason. Close hides the dialog; "Run the
  research" and "Skip the research" stay. Confirm calls `POST
  /documents/{id}/research/choice` with `{"subjects": [...], "sources": [...], "reason":
  null}`: 202 with the research run, 204 when it records a skip, 400 when a reason is
  missing or the research step is done.
- When the check fails, the page says "The research check failed: <reason>". Use "Run the
  research" or "Skip the research".

### Working a PRD in the portal

Open a document page. Each block has its own actions.

- **Draft.** The draft starts when you submit the New project form (Projects, then **New
  project**; for the field System, see "Projects"). The project page opens; open its PRD. The first draft arrives as
  one suggestion. **Accept** saves it as revision 1; or write a reason and reject it. After
  a reject or a failed run, the button is **Draft again** (or **Retry** after a failure).
- **Edit.** Change the text of one block and save. Each save makes a new revision and
  asks for a review.
- **Revise.** Write a note and start a revise run. The agent answers with suggestions,
  not with a new revision. Each suggestion has **Accept** and **Reject** (a reason is
  needed). Accept saves a new revision at once (DEC-0020). A suggestion shows "out of
  date" when a block it read has changed since; reject it or run revise again.
- **Review.** Review asks for a review of the latest revision, then starts the run. The
  agent raises findings (items) and may answer, close or reopen items.
- **Items.** An open item has **Accept** (on a question, only after your reply: press it
  when the answer is final), **Reject** and **Defer** (both need a Reason), and a **Reply**
  box with one **Send** button. **Send** saves your reply and, with **Suggest edit from this
  answer** on (the default), starts the agent's run that suggests the edit; clear the check box
  to save only the reply. A deferral asks for
  a review. The agent may reopen a rejected or deferred item once, with a reason. A
  reopened item has only **Accept the point** and **Overrule** (Overrule needs a Reason):
  Overrule ends the argument, and the agent cannot reopen the item again (DEC-0019).
- **Ratify.** Ratify is open when the gate has no reason. The gate shows the reasons:
  "No saved revision yet", "A suggestion is waiting", "Review needed",
  "N blocking items open", and the completeness messages of the sections
  (for example a missing section or an uncovered reference). Fix each reason, then Ratify.

While a block's Edit box is open, Revise, Review, Ratify and the Accept of a suggestion
are disabled ("Save or cancel your edit first."). The Accept of an out-of-date suggestion
is disabled too.

While a run works on a document, the other acts on it wait: one run at a time.

### Working an FRD in the portal (slice 3)

After you pull this change, restart `meridian serve`. The start applies migration 0005
(one FRD for each PRD; `feature_node` is removed).

- **Extract features.** On a ratified PRD that has no FRD, press **Extract features**. The
  run reads the PRD. When it succeeds, the FRD exists and has one suggestion for each
  feature. A failed run creates nothing; press it again.
- **Review the FRD.** Right after Extract, the FRD gate says "Review needed": revision 1
  opened a review request. Press **Review** on the FRD.
- **Open the FRD.** The PRD page shows **Open the FRD**. The FRD page shows **Parent PRD**.
- **Accept features.** Each feature is a suggestion. **Accept** saves it at once. **Reject**
  needs a reason. A gap finding on the Features section says the agent knew nothing of the
  current system.
- **Add a feature.** In the Features section, use **Add**, fill the form and save. You can
  also add a requirement or an NFR in the same way. `derived_from` shows the PRD's
  passages, each with a check box and its text. Tick the passages that the feature comes
  from. Meridian stores their block ids. Edit shows the same check boxes.
- **Draft details.** On a feature, press **Draft details**. The run suggests requirements
  with acceptance criteria and NFRs for that feature. Accept each one.
- **Edit an acceptance criterion.** Edit it as lines, one field on each line. Example:

  ```
  shape: behavioural
  given: a late order
  ```
- **Coverage.** The FRD page has the list `Coverage of Goals & Success Metrics`. It shows each
  PRD goal and the features that claim it. A goal that no feature claims shows
  `nothing names it (gap)`. An unclaimed goal stops Ratify only (it is a completeness
  reason).
- **Ratify the FRD.** Ratify pins the PRD's latest ratification. It refuses with "The PRD
  is not ratified" when the PRD has none.

### When you change the PRD (slice 4)

After you pull this change, restart `meridian serve`. The start applies migration 0006.

- **A PRD save makes the FRD draft at once.** Nothing is written to the FRD. The FRD page
  shows "The PRD changed (revision N, not ratified)", and FRD Ratify refuses with the same
  words until you ratify the PRD again. Then ratify the FRD: it pins the new PRD ratification.
- **A PRD Ratify checks the FRD.** For each reference in the FRD that no longer resolves in
  the PRD, Meridian adds a finding (class `conflict`, rating `blocking`, author
  `engine:meridian`) on the block with the reference. It does not add a second finding for
  the same failure. It also asks for a review of the FRD, with the reason `parent_changed`.
- **Ratify is refused while a run works on the FRD.** The PRD Ratify says "The FRD has a
  run working; wait for it to finish". Wait, then ratify again.
- **Clear an engine finding.** Edit the block: the save closes the finding. If you fixed it
  by accepting a suggestion, Accept the finding. You can also accept or reject it, as for
  any item (see the balance rules above). An open blocking finding stops FRD Ratify.
- **Ratify stays disabled while any reference into the PRD is broken.** The reason names
  it, for example "Features: GOAL-ACME-009 names no item in the parent's Goals & Success Metrics".
- **PRD Ratify stays disabled while a run works on the FRD.** The reason is the same text
  as the refusal above.
- **Old failures do not block you.** A save is refused only for a failure that is new. If the
  FRD already had the failure in its previous revision, you can still edit other blocks.
- **The review reads what changed.** For a `parent_changed` request, the review gets the
  difference between two PRD revisions. The first is the one the FRD's last ratification
  pins (before any FRD ratification: the one the extraction read). The second is the PRD's
  latest ratified revision. The agent raises findings on the features that this affects.

### Surprising examples (MERIDIAN-295)

After you pull this change, restart `meridian serve`. The start applies migration 0061. The design is in
`docs/components/surprising-examples.md`.

A review of an FRD can show at most five examples: cases where the clear text gives a result that can surprise you. Each one is a
blocking item, so **Ratify** waits until you answer it. They come with the findings of the review, in "Waiting on you" and in the
Items list.

**What you see.**

```
Example · REQ-LIB-007
"The system charges a fee for each calendar day that a book is late."
  Given  a book that is due on Monday
  When   the reader returns it on Tuesday at 00:01
  Then   the fee is one full day
Why look at it: one minute costs the same as a full day.
Is this what you want?
```

**The three answers.** What each one does in the store is in `docs/components/surprising-examples.md`, "The answers".

- **Correct.** The case becomes an acceptance criterion of the requirement. This asks for a review: press **Review** before you ratify.
- **Change it.** Choose the proposed rule or write another one, then press **Change it**. The agent suggests the edit, with the new
  result as a criterion, or removes the requirement. **Accept** closes the example. **Reject** leaves it open. When your answer is
  not clear, or is in conflict with the PRD, the agent raises a finding and no suggestion: answer the example again. While the
  suggestion waits, **Correct** is refused: "Accept or reject the waiting suggestion for this example first."
- **Not useful.** Write a reason first. The FRD does not change, and no review judges the reason. Use it for a wrong or silly example.

After **Correct** or **Not useful**, "Waiting on you" shows the result, for example "Example REQ-LIB-007: accepted — Confirmed:
added as AC-LIB-007.3", and the example stays in the Items list until you load the page again. After that, a closed example is
hidden, as each closed item. A link to the item still shows it.

**Out of date.** You see "The text changed after this example. Press Review." **Correct** and **Change it** are off; **Not useful**
stays on. Example: you accept a fix that adds a grace period to the same requirement. Press **Review**. When an example is out of
date, and which requirements get new examples: `docs/components/surprising-examples.md`, "The session" and "The answers".

**The switch.** **Examples** on the Settings page, `[agents] examples_pass`, on by default. `[agents.verbs] examples` names the
profile of the session; without it, the profile of the type `reviewer`. The replays of "Evolve" and the evaluations never make
examples.

**A failed session.** The review still succeeds. The page says "The examples were not made: <reason>. Press Review to try again."
You can ratify the FRD with no examples. The next review examines the same requirements. The run's `usage["examples"]` gives the
number of requirements and of examples, the dropped ones with the reason, the tokens and the state.

**How to read the panel** "Surprising examples" on the dashboard (`raised`, `correct`, `changed`, `not_useful`, `withdrawn`): many
`changed` means that the examples find real problems. Almost only `correct` means dull examples. No code acts on it.

### Starting the TDD (TDD slice 1)

After you pull this change, restart `meridian serve`. The start applies migration 0007
(the TDD type and its parent link).

- **Name the source repositories.** Add one `[[sources]]` block for each Git repository
  that an agent may read. `name` matches `[a-z0-9][a-z0-9-]*` and is unique. `path` is the
  top of a Git repository (it has a `.git`), or `meridian serve` refuses to start.

  ```toml
  [[sources]]
  name = "shop"
  path = "~/programming/shop"
  ref = "main"   # optional; the branch the agent reads, default "main"
  ```

  The agent reads each source at `origin/<ref>`, never at your local `HEAD`: at the start of
  a run Meridian runs `git fetch origin <ref>`. A commit you did not push is not read. When
  the fetch fails (offline), the run uses the last fetched commit and its prompt says "as of
  the last fetch". A source with no `origin` remote or no `origin/<ref>` is skipped.

- **Start the TDD.** A ratified FRD shows **Start the TDD**. It makes the TDD with a link
  to the FRD. An FRD has one TDD; after it exists, the FRD shows **Open the TDD**.
- **Describe the current architecture.** On the TDD, choose one or more sources and press
  **Describe**. The run reads the files of each source at `origin/<ref>`, and suggests
  entries for Current Architecture. Each entry has evidence: `<host>/<owner>/<repo>@<commit>:<path>` (an old entry in the form `<source>@<commit>:<path>` stays readable).
  **Accept** saves an entry. With no `[[sources]]`, Describe is off and says "No source
  repositories in meridian.toml".
- **Every agent run on the TDD reads the sources.** Describe, Revise, the answer to an
  item and Review all get the three read tools. They read every source in
  `meridian.toml` at `origin/<ref>` (Describe reads the sources you choose). A source
  with no origin commit is skipped, and the prompt says so. A Review checks the Current
  Architecture entries against the code, and its findings cite files. PRD and FRD runs
  do not read the sources (DEC-0023).
- **The agent reads only tracked files.** The tools cannot read a file that Git does not
  track (for example `.env`) or a path outside the repository (DEC-0023). Meridian
  refuses an entry that cites a file the agent did not read, and the agent gets a repair
  turn.
- **With no `[[sources]]`, the agent cannot change Current Architecture.** Meridian
  refuses an agent entry that adds or replaces an entry there ("Current Architecture
  changes only through a run that reads the sources, or by hand"). The agent can delete
  an entry. You can edit the section by hand.
- **The tool limit.** A run may call the tools 60 times. If it reaches that, an advisory
  finding says so. Run Describe again, or add the missing entries by hand.
- **An FRD save makes the TDD draft.** The TDD page shows "The FRD changed (revision N,
  not ratified)". Review and ratify the FRD again. The TDD then gets a review request
  with the reason `parent_changed`. Its review reads the difference between two FRD
  revisions: the one the TDD's last ratification pins (before any: the FRD's last
  ratified revision when the TDD started), and the FRD's latest ratified revision.

### Comments and solution options (TDD slice 2)

After you pull this change, restart `meridian serve`. The start applies migration 0008
(the `options` verb for runs).

- **Comment on a block.** Each block on every document page has **Comment**. It starts a
  thread on that block. Example: on option B, "How does B handle a queue outage?". A
  comment has no rating, so it never stops Ratify.
- **Work a comment.** On a comment you can **Reply** and press **Send** (with **Suggest
  edit from this answer** on, the agent suggests the edit), or press **Close**. **Close** sets the state `addressed`. A comment has no
  Accept, Reject or Defer. **Review** also answers in the thread. While a run works on the
  document, a comment is refused (409).
- **Propose options.** On a TDD, press **Propose options**. The button shows when the
  Solution Options section has no `chosen` option, the TDD has a revision, and no run
  works. The run suggests 2 or 3 options, each with the state `candidate`. It reads the
  whole ratified PRD, the FRD and the Current Architecture entries.
- **The run can also write Open Questions.** When the agent lacks a fact, it adds an
  entry to Open Questions. An options run changes only Solution Options and Open
  Questions; Meridian refuses any other change (`options-scope`).
- **No current architecture.** When Current Architecture is empty, the run adds one
  advisory finding: "No current architecture: the options do not know the current
  system." Describe the current architecture first to avoid it.
- **Compare the options.** Solution Options shows one column for each option and one row
  for each field. Rejected options are grey and come last.
- **Choose or reject.** Comment on an option and press **Send**, with **Suggest edit from this answer** on.
  Example: comment "choose B". The suggestion sets B to `chosen` and sets each other
  `candidate` to `rejected`, with a reason. Check the reasons, then **Accept**. You can
  also edit the state and the reason by hand.
- **The checks.** At save: only one option is `chosen` (`choice-many`), and a `rejected`
  option has a reason (`choice-reason`). At Ratify: one option is `chosen`
  (`choice-none`), and no option is `candidate` (`choice-open`).
- **After you choose.** **Propose options** is gone, and the API refuses it (400).

### Design and details (TDD slice 3)

After you pull this change, restart `meridian serve`. The start applies migration 0009
(the verbs `design` and `design-details` for runs).

- **Decide rounds.** On a TDD, press **Next design round**; it is the label from the first round. The button
  shows when the TDD has a revision, no run works, Solution Options has exactly one
  `chosen` option, and no Design Summary item exists yet. A round raises the open decisions as question items in the item list.
  Answer them there. Then press **Next design round** again (a low-level TDD keeps the label
  **Draft the design**). Accept on an answered question closes it at once; the next run writes its Design Decision. A round can reply
  in the threads (`replies`). The run status shows "running a design round". When the frontier is
  empty (every decision is decided or deferred), the round raises one item "The agent's
  calls". To keep the list, press **Accept** on it; to change a call, name it in a reply
  (the next round asks it). When you are satisfied with the changed calls, press **Accept** on
  the calls item. Meridian chooses the phase from the document: rounds while a
  question is open or the list is not accepted, then the design. An open advisory question
  on the Research section's header (where the research run raises its questions) does not
  count, and a round does not list it: it waits for you, as each advisory does. The options question on
  Solution Options does not count once one option is `chosen`. Press **Accept** on each
  answered question when the answer is final. The design run writes the kept calls, the
  Design Summary and the New & Changed Components, and asks nothing (`design-scope`); a
  run that leaves one of the two sections empty is sent back (`design-missing`). A round
  that asks changes only Design Decisions and Open Questions (`design-round-scope`). When `[agents] web_lookups` is
  true and the profile offers search, a round and a TDD review can search the web. The web queries
  and URLs of a run are in the run's `usage["web_calls"]` (API only; also on a failed run). A design
  run changes only those sections (and the review sections). Meridian refuses any other change
  (`design-scope`). Each run also saves `usage["prompts"]`: the prompt files it used, each with a
  12-character hash of its text.
- **Draft the details (twice).** Press **Draft the details**. The button shows when the TDD
  has a revision, no run works, Design Summary has an item, and no Design Decision is
  `pending`. The design run now writes Key Flows and Contracts. The details run has two
  phases, and Meridian chooses the phase from the document. Press the button once for each
  phase. Details 1 suggests NFR Conformance (one entry for each PRD NFR and FRD feature NFR),
  Cross-cutting Concerns (one entry for each of the 12 quality areas) and Risks. It runs
  while Cross-cutting Concerns has no item. Details 2 suggests Rollout & Migration and the
  Architecture Delta. It runs while Architecture Delta has no item. A third press is
  refused: "the details are drafted". Example: on a TDD for a library loan system, the first
  press fills the NFR entries; the second fills the delta. Every delta entry has
  `verification: review-only`. Details 2 adds one advisory finding on the Architecture
  Delta: "Sextant is absent: every delta entry is review-only, and no entry is checked
  against the code (FR-2.1, FR-3.5)." Meridian refuses any change outside the sections of
  the phase (`design-details-1-scope`, `design-details-2-scope`). A TDD with a design but no
  Key Flows (old trial data) is refused: "Key Flows has no item". Add them by hand, or start
  a new TDD.
- **When a button is refused.** The API answers 400 with the reason. Examples: "Solution
  Options has no chosen item"; "Design Summary has an item; the design is drafted"; "Design
  Summary has no item"; "Design Decisions has an item that is pending".
- **What Ratify checks now.** A save is refused for a bad reference or an incomplete
  decision. Ratify is refused for a gap. The gate shows each reason. Examples:
  - `Design Summary: no design-summary.realizes names REQ-ACME-002`. Fix: add the REQ to
    `realizes`.
  - `NFR Conformance: no nfr-conformance.nfr names NFR-ACME-001`. Fix: add an entry for
    that NFR. The PRD's NFRs and the FRD's feature NFRs both need an entry.
  - `REQ-ACME-099 names no item in the parent's Functional Requirements or the parent's
    Feature-specific NFRs or the PRD's Product-wide NFRs` (a `driven_by` that names no
    item; refused at save).
  - `Design Decisions: DD-ACME-01 is pending` (`settle-open`). A `decided` decision with no
    `choice` or `rationale` is refused at save (`settle-needs`): "DD-ACME-01 is decided
    and needs rationale".
  - `Contracts: no architecture-delta.contract names CON-ACME-01`. Fix: name the contract
    in the `contract` field of a delta entry.
  - A Solution Option that a later part cannot work with: the review raises a `conflict`
    finding, rated `blocking`, on the `chosen` option. Go back to the options.
- **The coverage list.** The TDD page shows one list for each section it covers: `Coverage
  of Functional Requirements`, `Coverage of Product-wide NFRs`, and `Coverage of
  Feature-specific NFRs`. Each shows the entries that name each item. An item that no
  entry names shows `nothing names it (gap)`.
- **Live tests to run** (owner only, see "Live agent tests"): `test_design_live.py`. Run it
  with the command in that section.

### Decisions and the gate (TDD slice 4)

After you pull this change, restart `meridian serve`. The start applies migration 0010
(the verb `decisions` for runs). The start also migrates Binnacle and adds the domain
`architecture`. Binnacle uses Meridian's pool to serve traffic. Its migration uses a
short-lived connection from the DSN, because `migrate()` needs its own connection.

- **Ratify records the decisions.** When you ratify a TDD, Meridian stores the
  ratification first. Then it starts a `decisions` run on the ratified revision. The run
  fails without blocking Ratify. The response of Ratify has `decisions_run_id`. It is null
  when nothing was started.
- **What the run records.** The run records the chosen option of Solution Options, with
  the rejected options as its alternatives. It also records each Design Decision that is
  `decided`. The agent drafts the prose: context, decision, reasoning, options considered
  and consequences. Meridian builds the ids, the evidence refs, and the domain
  `architecture`. Each record has three evidence refs: the run, the TDD, and the block.
  Meridian then recommends each record for promotion.
- **Decisions for Binnacle.** The TDD page lists each record: the item, the outcome, and
  the status. The status is `waiting`, `promoted` or `declined`. The page has a link to
  Decisions, "Waits on you". It has no Promote or Decline button.
  - In Decisions, "Waits on you", check **Applies to**, **Domain** and **Relation** (the
    agent proposes them) and **Who reads it** (it starts with both), then press **Promote**. You
    promote it as the operator.
  - Or write a reason and press **Decline**. The reason is required.
  - An agent can never promote: Binnacle refuses a promote that a non-human actor makes.
  - Refusals of Promote (`POST /decisions/{id}/promotion`): 409 "Approve the domain `X`
    first, in Decisions, Domains." while the domain proposal of the decision is open; 422
    with a text for a bad form (for example "Select Everything, or at least one system or module.") or an
    unknown domain; 404 "No decision <id>" when Binnacle has no such decision; 409 "Invalid
    transition from <status> via promote_refined: source is not eligible for promotion" for
    a decision that is already promoted or is not a short-term decision. A decision that has
    no open promotion request can still be promoted: Promote does not need the request.
  - Refusals of Decline: the same 409 for an open domain proposal; 409 "This decision has no
    open promotion request" for a decision that is already promoted or declined, or that
    does not exist.
- **Record the decisions.** The button **Record the decisions** starts the run again. It
  shows when the TDD is ratified, no run works, and an item is not yet in Binnacle. An
  item that Binnacle already has is not sent again. An item that you change gets a new
  record. The old record stays. When nothing is left, the API answers 409 "Nothing left to
  record".
- **Discard a decision (MERIDIAN-238).** `POST /decisions/{id}/discard` with `{"reason": "..."}`
  takes a promoted decision in force out of force with no successor (one Binnacle `retire` call;
  it cannot be undone). 204. Refusals: 422 "Give a reason." (blank reason; nothing changes);
  409 "Only a promoted decision in force can be discarded." (replaced, waiting or already
  discarded); 404 for an unknown id. The page of the decision shows the state `discarded` with
  the day and the reason (`discarded` in `GET /decisions/{id}`). In the portal: Decisions, "Not
  pinned", each row has Discard, which opens a form with a required Reason.
- **Write a decision by hand (MERIDIAN-239).** Use it for a rule that no document made. Example: "Use
  test-driven development always". Press "New decision" on "Waits on you" or on "All". Write the
  decision, its context and its reasoning, select what it applies to ("Everything", or systems and
  modules), who reads it and the domain, then press "Record" (`POST /decisions`). It is in force at
  once, with no promotion step. Refusals: 409 "This decision is recorded already."; each 422 says what
  to correct.
- **Who reads a decision (MERIDIAN-239).** "Design": research, documents and their reviews. "Code":
  coding runs and the check of the code against the decisions. Plans read both. A decision from before
  this change is for both. To change it, use "Change what it applies to" on the page of the decision.
- **See promoted decisions and change what one applies to (MERIDIAN-232).** Decisions, "All" lists
  the decisions in force (`GET /decisions/all`), newest first, with filters for domain, system and
  module. A row opens the page of the decision (`GET /decisions/{id}`): its text, its scope and its
  relations (direct ones only). To change its scope or who reads it: on a promoted decision in force, select
  "Everything", or the systems and modules, in "Applies to", check "Who reads it", and press the button
  (`POST /decisions/{id}/scope`). This makes a NEW decision (one `record_long_term` call with
  `supersedes=[old id]`) and the old one is "replaced"; the browser opens the new page. Refusals:
  422 "Select Everything, or at least one system or module." / "Select who reads it." / "A selected system or module is not registered." /
  "The decision applies to this now."; "Confirm <name> in Systems first." for a module that is not
  confirmed (the form cannot send it; a direct API call can); 409 "Only a promoted decision in force can change what it
  applies to." If the scopes cannot be read, the page shows "The systems and modules could not be
  read. Reload the page." beside the button.
- **Change a decision, and close an exception (MERIDIAN-223).** On the page of a promoted decision in
  force, "Change this decision" opens a form: the new decision replaces the old one, replaces a part
  of it, or supplements it (`POST /decisions/{id}/revision`). It is in force at once, and the open PRs
  are checked against it. 409 "Only a promoted decision in force can be changed." or "This decision is
  recorded already."; each 422 says what to correct. The section "Code that does not obey it" lists
  the differences that you deferred. "Close" ends one; the next check that touches the code reports it.
- **The gate and the review.** The review of a TDD reads Binnacle. It gets the promoted
  decisions for design that apply to it (all of them: those of its modules and systems, those for
  everything, and those that are not pinned) and the provisional decisions (the newest 50, of all domains). A contradiction
  of a promoted decision is a finding of class `conflict`, rated `blocking`. A contradiction of a provisional decision is a `conflict`
  rated `advisory`, and the finding says the decision is provisional. With no promoted
  decision, the prompt says that Binnacle holds no promoted decision that applies to the document.
- **Not checked.** The gate shows "Not checked:" with two lines. They name what Meridian
  cannot check yet: the architecture delta against the code (Sextant is absent), and the
  design against the system model (the node store is absent). These lines never stop
  Ratify. An FRD or a PRD has no such lines.
- **When a button is refused.** The API answers 409. Examples: "Nothing left to record";
  "This decision has no open promotion request"; "Binnacle is absent".
- **Recorded, not designed for (low probability):**
  - `record` succeeds, then `recommend` fails (a restart between them). Later runs skip
    the item, and the decision is not listed in "Waits on you" (it has no promotion request).
  - The page shows an empty decisions list when the list request fails. It shows no error.
  - A Binnacle error makes the document request of a TDD fail (500), because
    `can_record_decisions` asks Binnacle.
  - A review fails when Binnacle cannot be read. The decisions part is built in the first
    prompt.
  - A changed item makes a new record, and the old short-term record stays.
  - The provisional decisions of the review are the newest 50, not the ones about this design.
- **Live tests to run** (owner only, see "Live agent tests"): `test_decisions_live.py`.
  It needs `MERIDIAN_TEST_DSN` for a Binnacle scratch schema.

### Low-level TDD (slice 1)

After you pull this change, restart `meridian serve`. The start applies migration 0011
(the type `low-level-tdd`, the `component` column, and the item hashes and cites of each
revision). Migration 0011 fills the hashes and the cites of every revision that exists.

- **Start the low-level TDD.** A ratified TDD shows **Start the low-level TDD** on each
  component that has no low-level TDD. It makes a low-level TDD for that component. Its
  title is the component's name. Example: on `COMP-ACME-01` "Api", Start makes the
  low-level TDD "Api". After it exists, the component shows a link to it, and the TDD
  shows **Open the low-level TDD: Api**.
- **The id prefix.** The low-level TDD gets the parent's prefix plus the component's number.
  Example: `COMP-ACME-01` gives `ACME1`, so its ids are `DD-ACME1-01`. A parent prefix of
  more than 6 characters fails at Start.
- **One low-level TDD for each component.** A second Start of the same component gives
  400. The API needs the item: `POST /documents/{id}/child` with `{"item":
  "COMP-ACME-01"}`. Without it, the API answers 400 "Start the low-level TDD needs an item
  of the TDD's New & Changed Components".
- **Write the low-level TDD by hand, or draft it.** Slice 2 adds **Draft the design** (see
  below). Use **Add** and **Edit** on its sections at any time.
- **The unclaimed list.** Under the sections, the TDD page shows "Not taken by a low-level
  TDD:" and the ids of its components, contracts and delta entries that no low-level TDD
  names. Example: a `contract-details` row for `CON-ACME-01` removes `CON-ACME-01` from
  the list. The list does not stop Ratify.
- **When a low-level TDD goes draft.** It goes draft only when an item that it cites
  changes in the TDD, or the TDD removes that item. A whitespace edit does not count. An
  edit of an item that it does not cite does not count.
- **Recorded, not designed for (low probability):**
  - A low-level TDD that stays draft gets another `parent_changed` request at each later
    TDD Ratify.
  - While the TDD is draft, the low-level gate says "The TDD changed…", also when the
    low-level TDD shows `ratified`.
  - Migration 0011 uses the live hash functions. A later change to the hash recipe needs
    its own backfill.

### Low-level TDD (slice 2)

After you pull this change, restart `meridian serve`. The start applies migration 0012
(the verb `low-level-design`).

- **Draft the design.** A low-level TDD with a revision shows **Draft the design** when no
  run is working. The button starts a `low-level-design` run. The run status says
  "drafting the design". The run makes exactly one suggestion that fills every section
  except the Parent TDD link. Accept or Reject it as for any suggestion.
- **Run it again.** The button stays on a low-level TDD that has content. The agent sees
  the existing items and changes them. It does not add a second item for the same thing.
- **The run reads the sources.** Every run on a TDD or a low-level TDD gets the
  configured sources. When a source has a commit, the run reads it with the three read
  tools and has a time cap of 1800 seconds. This includes every verb: describe, review, decisions,
  design and details runs. Example: a component with
  `op: change` is read in the code before the agent designs it. Without a source, the prompt
  says the code cannot be read.
- **The tool limit.** When the agent reaches the tool limit, the run still succeeds. The
  finding "The tool limit was reached before the agent read all the files it asked for.
  Run it again, or add the missing parts by hand." lands on Open Questions.
- **The API.** `POST /documents/{id}/low-level-design`. A TDD, an FRD or a PRD gives 400
  "Only a document that designs one item of its parent can draft this design". The
  document read gives `can_low_level_design`.
- **When the agent gives two suggestions, or none.** Meridian gives the agent a repair turn
  with the finding `low-level-design-one` ("A low-level-design run makes exactly one
  suggestion"). Three bad turns fail the run.
- **Live tests to run** (owner only, see "Live agent tests"): `test_low_level_design_live.py`.

### Low-level TDD (slice 3)

After you pull this change, restart `meridian serve`. The start applies migrations 0014 to
0017. For the design, see `docs/components/design-evidence.md`.

- **Two ratings.** An item is `blocking` or `advisory`. Test: "If this item stays as it is,
  would someone who builds from this document build the wrong thing, or be unable to build
  it?" Yes is blocking. Migration 0014 turns each stored `major` item into `blocking`.
- **Evidence.** A statement about how the existing system works today carries a cite:
  `[evidence: github.com/<owner>/<repo>@<commit>:<path>#L<a>-L<b>]`, or a Binnacle record:
  `[evidence: binnacle:meridian:DEC-0016]`. Meridian checks at save that the cite names a
  source of the run, a commit on its remote, and a file the run read. The review (criterion
  `verified`) reads each cite once and records the result. The document shows one line. Example:
  "Evidence checked at c3d4e5f on 2026-11-26: 3 verified, 14 current, 2 changed and still
  true, 1 finding". A cite that the code cannot check is a blocking finding. A cite is read
  again only when its place changed since the last check, or when the text of its statement
  changed. A cite with an open finding item is not read again, and no second item is raised:
  close the item, and the next review reads the cite again.
- **A cite the code cannot read.** An old-form cite (`meridian@<commit>:<path>`) or any
  `[evidence: ...]` text that does not parse is a blocking finding raised by code
  (`evidence-form`), once for each cite.
- **Routing.** When a low-level run finds a defect in a TDD item, the item is raised on the
  TDD, with the line "From the low-level TDD of <title>". It is blocking when the low-level
  TDD cites that item. The low-level TDD cannot be ratified while such a blocking item is
  open: "The TDD has N open items from this document". An open advisory one does not hold it. Fix the item on the TDD. If the TDD item is
  deleted, the routed item moves to the section header and its text starts with "<id> (now
  removed)".
- **Two design phases.** Press **Draft the design** again for each phase. Meridian
  chooses the phase from the document. First come rounds: they run while a question is
  open or the calls are not kept. To keep the calls, press **Accept** on the item "The
  agent's calls". A reply alone does not close a question: press **Accept** on each
  answered question when the answer is final. A reply alone does not keep the calls: the
  next round asks each call that you name in the reply. Then design 1 writes Design
  Decisions, Design Summary, Internal Structure, Data Model, Contracts and Error
  Handling. Then design 2 writes Integration Scenarios, NFR Conformance, Risks and the
  Architecture Delta. The design phases ask no question: a new choice that the design
  needs is a decided Design Decision with its reason. A design phase can raise only an item
  for the TDD (`parent_item`); it refuses any local item. A phase that leaves a required
  section empty is sent back (`low-level-design-1-missing`, `low-level-design-2-missing`).
  A Design Decision for an accepted question starts its rationale with the first 8
  characters of the question's ref. Once Integration Scenarios has an
  item, the button is refused: "the design is drafted".
- **A lost turn.** The retry sends the first prompt again with the reason. Each failed turn
  is a WARNING in the server log (run id, attempt, kind, reason).
- **The source branch.** A trial that needs unmerged code: push a branch and set `ref` on
  the `[[sources]]` entry.

- **Rounds.** **Draft the design** on a low-level TDD now starts decide rounds, as on a TDD.
  Each round walks the component's parts and asks the choices that are ready. A round makes at
  most one suggestion. A round that asks changes only Design Decisions and Open Questions.
  Press the button again after you answer.
- **The calls list.** A question item can be "The agent's calls" (class `agent-calls`).
  Read it. To change a call, name it in a reply and press **Draft the design**: the next
  round asks it. To keep the list, press **Accept** on the item. Only you close this item.
- **A question stays in its component.** Meridian refuses a round question that names
  another component's id as its source ("from COMP-ACME-03: ..."). Ask the contract value
  instead (example: a time limit), not the other component's internals.
- **The review** closes the open round questions ("Items now answered") after the last round.
- **No Defer for a blocking item.** On a low-level TDD, a blocking item has no Defer
  button. The API answers 400. An advisory item can be deferred.
- **Web search.** With `[agents] web_lookups = true`, the rounds and the low-level review can
  search the web. The round tool cap is 150 (the review keeps 60). The round time cap is 1800 seconds.

### The plan

A plan cuts the ratified low-level TDD of one component into work orders. One work order
is one pull request. The design is `docs/components/plan.md`.

1. Open a ratified low-level TDD and select **Start the plan**. Meridian makes the plan
   with only its parent link.
2. On the plan, select **Write the plan**. The button starts a `plan` run. One agent
   writes the Plan Summary and every work order as one suggestion. The button is there
   only while the plan has no work order.
3. Read the suggestion and accept it. Then select **Review**: each save opens a review
   request, and Ratify is refused with "Review needed" until a review has read the
   revision. Before the review, the **executor pass** runs (a `builder` run): one session
   for each work order reads it as the coding agent and lists each question that it would
   have to guess. The review sorts each question: the documents answer it, or an item of
   the plan asks it already (no item); the coding agent can decide it (a line of the list
   "The agent's calls"); the owner must decide it (a blocking question on the work order);
   or the design has a fault (a blocking finding on the low-level TDD, which holds the plan). The review reads the plan with the criteria `slice`, `full`, `whole`,
   `no-design` and `order`.
4. When the review raised a blocking finding, a **fix run** starts by itself. Meridian
   applies its change with no Accept, and a review reads the plan again. This goes on
   until no blocking finding is open, for at most 3 fix rounds. The loop stops earlier
   when the count of blocking findings does not go down, or when a fix run changes
   nothing. The last run says in its line why the loop ended.
5. Read the plan. Each revision that the loop saved is in the history, by `engine:meridian`.
   Answer or reject a finding that is still open. Ratify the plan when no blocking item is
   open.

- **What code refuses.** A work order with no `proof` and no `no_proof`, or with the two
  (`work-order-proof`); a cycle of `depends_on` (`work-order-cycle`); a scenario in `proof`
  that cannot pass, because no work order before it builds what it tests
  (`work-order-proof-unbuilt`). At Ratify also: a module, data entity, flow, contract
  detail, delta item or scenario in no work order. The plan run gets each of these in its
  repair turn.
- **A work order names what it builds by id.** A module of Internal Structure has an id
  (`MOD-`), and a data entity too (`ENT-`). A design that was saved before declaration 18
  gets these ids at its next save.
- **A scenario of a design needs only what its component calls.** A scenario names the
  other components that it needs (`needs`). Code refuses one that needs a component which
  this component does not call (`scenario-system-test`): that test is a system test, and
  the design run raises it on the key flow of the TDD.
- **A plan run can ask.** When the low-level TDD has a gap, the first run writes no plan.
  It raises its questions on the plan, and one item "The agent's calls" with the choices
  that it made. Each question says the home of its answer: `Home: design` (the answer
  matters outside this plan) or `Home: plan` (only the coder needs it). Reply to each
  question and press Accept; say another home in the reply if you want one. Accept the
  list of calls, or reply to it first. Then press the plan button again: the run writes
  the plan and records each answer in the section Clarifications. The button is not there
  while a question is open.
- **The calls of the coding agent.** After a review of the plan, one advisory item "The
  agent's calls" lists each small choice that the coding agent would make itself, with the
  call that the review proposes. Each call is a check box, and none is selected at the
  start. Tick the calls that you keep (or **Select all**), and press **Keep the selected
  calls**: Meridian writes each ticked call into the section Clarifications, and its work
  order names it. A call that is not ticked is not kept, and the next review can raise it
  again. To change one, change its entry in Clarifications after that. Text in "Other:" is
  saved as your reply on the list (with **Send**, or with the keep). It does not change
  what is kept: no agent reads it when the list closes. To give your own call, change the
  entry in Clarifications. The keep starts no new review. Keep the
  list before you start an answer run on a question of the same work order, or after you
  accepted its suggestion: a suggestion that waits goes out of date when the list changes
  its work order. On a ratified plan, the accept makes the plan a draft; ratify it again.
  A list that you reject can come back at the next review.
- **A question from the executor pass.** In a review of the plan, the coding agent's
  question that no document answers, and that can make the build wrong, shows as a
  blocking question on its work order, with a proposed call and its home. Reply (for
  example "I take the proposed call"), select the answer run on the question, accept its
  suggestion, and accept the question. The answer is then a clarification of the plan,
  and the work order names it. The design is not opened. When you accept the question
  with no answer run, the gate says "Clarifications: 1 accepted question has no entry".
- **A fault of the design** (two items that do not agree) is a finding on the low-level
  TDD. It shows on that document, not on the plan. The owner corrects the design there;
  the plan is then draft until the low-level TDD is ratified again.
- **Clarifications.** A low-level TDD and a plan have a section Clarifications
  (`docs/components/plan-clarifications.md`): a detail that the design or the plan left
  open, with its answer. When you accept a suggestion that only adds clarifications to a
  ratified low-level TDD, the design stays ratified (the revision has the note "Amendment:
  1 clarification added"), and its plan gets a "parent changed" review. A suggestion that
  changes one more thing is a normal save: the design is draft and needs its review.
  When you ratify a plan, Meridian copies each clarification of the plan with the home
  `design` into the low-level TDD in this way; the two documents stay ratified.
- **The API.** `POST /documents/{id}/plan`. A document that is no plan gives 400 "Only a
  plan can be planned". The document read gives `can_plan`.
- **To change a plan that has work orders,** answer an item, or use a revise run with a
  note. The plan run writes a plan only one time.
- **A need across components.** Code computes what a work order needs from other plans and
  shows it. The plan page has the panel "What this plan needs from other components" and, on
  each work order, the row "Needs". A need blocks nothing. A gap says why: `no low-level
  TDD`, `no plan`, `no flow builds <contract id>.<operation>`, `no work order builds <flow
  id>`, or `provider not known: set it in the TDD`. Nothing is stored; the panel is right at
  each read.
- **The Plans page.** `/projects/{id}/plans` (the Plans step of the project page, its Plan
  column head, or the crumb of a plan). It shows the components in build steps, the cycle
  (`Cycle: A → B → A. Fix it in the TDD.`), and "Before the work can start": what is missing
  (a plan not ratified, a cycle, a gap). A component in a cycle has no step; it is in the
  column "In a cycle". On a phone, the page is a list grouped by step.
- **The work queue.** The Plans page has a section "Work queue" after "Before the work can
  start". It puts the work orders of the ratified plans of one TDD in one order. It is code
  only: it costs no agent budget. It changes only by your act (a build, a move or a tier);
  a read adds only the out-of-date notices.
  - **Build.** "Build the work queue" first asks in the page (not a modal): "Build the work
    queue now?", "N of M components have a ratified plan. These are not in the queue:" with
    each component and its reason (`the plan is not ratified`, `no plan`, `the low-level TDD
    is not ratified`, `no low-level TDD`), and "Work orders that need them will show as
    waiting." "Build anyway" builds; "Cancel" does not. With every plan ratified, it says so
    and still asks. The counts come from the TDD's latest ratified revision, as the build
    reads it (`GET /documents/{tdd_id}/queue/preview`). Only the latest ratified plan of a
    component counts, and its low-level TDD and the TDD count at their latest ratification.
    A cycle in older data refuses the build (`Cycle: A → B →
    A. Fix it in the TDD.`) and changes nothing.
  - **Waves.** A work order is in wave 1 with no need, else in 1 + the highest wave of its
    needs. Its needs are its `depends_on` and the work orders of other components that build
    what it calls (the same needs as the plan page, stored with the queue). The work orders
    of one wave can run at the same time. The exception is the shared-module rule: two work
    orders of one component that build the same `MOD-` or `ENT-` id cannot share a wave, so
    the later one (plan order) moves down one wave with its dependents. A wave header says
    "Wave 2 · 2 work orders, can run at the same time".
  - **Waiting.** A work order waits when a need cannot be met. "Waiting (N)" gives one line
    for each cause, with the work order ids and a link to what fixes it:
    - `no-low-level`: a component has no low-level TDD. Start it from the TDD page.
    - `low-level-not-ratified`: its low-level TDD is not ratified. Open it and Ratify.
    - `no-plan`: start the plan on the low-level TDD.
    - `plan-not-ratified`: open the plan and Ratify.
    - `gap`: "waits for a flow that builds <op> in <provider>" (or "a work order that builds
      <flow>"): the link opens the provider's low-level TDD, where the gap is closed. With no
      known provider ("…: provider not known; set it in the TDD"), the link opens the TDD.
    - `waits-on`: it needs a work order that waits. Fix that cause first.
    A work order that waits has no wave and cannot move.
  - **Earlier and Later.** A work order moves one wave. A moved work order has the tag "moved
    by you". A button is off when the move is refused; its title says why: `<WO id> must come
    first` (a need is in the same or a later wave), `<WO id> needs it` (a dependent is in the
    same or an earlier wave), `<WO id> builds <MOD/ENT id> too` (a work order of the same
    component in the target wave builds the same module), `<WO id> is in the first wave`
    (Earlier from wave 1), `<WO id> is already last` (Later for the only work order of the
    last wave). Later from the last wave makes a new wave. A move on a queue that was rebuilt
    in another tab says "The queue was rebuilt. Reload the page."; the page then reads the
    queue again. A work order moved back to its computed wave (Later, then Earlier) loses the
    tag.
  - **Tier.** Under its title, each component work order in a wave has its tier: `small`,
    `standard` or `complex`. The tier sets the model that starts the work order. No run uses it
    yet (MERIDIAN-153). The plan gives the tier and its reason, which shows after it; with no
    tier in the plan it is `standard`, with no reason.
    To change it, choose another tier in the list: the tag "set by you" takes the place of the
    reason. Choose the plan's tier again to remove the tag. A rebuild keeps your choice while
    the work order is in the queue. A tier never changes a wave. An integration work order has
    no tier. A refused change shows its reason, and the page then reads the queue again.
  - **Rebuild.** "Rebuild the work queue" asks the same question. A moved work order keeps its
    wave if the three move rules still allow it; else it takes its computed wave and the page
    says so: `<WO id> went back to wave 2: <reason>` (`the plans put it there` when its kept
    wave is its computed wave again). New work orders take their computed
    waves; work orders that left the plans leave the queue. A component whose plan is no longer
    ratified leaves the queue at the rebuild.
  - **Out of date.** The queue shows a notice when a stored revision differs from the latest
    ratified one: "The TDD changed after this build.", "The <name> low-level TDD changed after
    this build.", "The <name> plan changed after this build.", or "<name> has a ratified plan
    now." The queue itself does not change; rebuild it to take the change.
- **The integration plan.** The Plans page has a section "Integration plan" after "Before
  the work can start" and before "Work queue". The plan holds the system tests of one TDD:
  system scenarios (one for each key flow, run through the real entry) and integration work
  orders that build them after the component work orders they wait for. It is a document of
  its own (type `integration-plan`, declaration v26, migration 0032); the component plans
  stay as they are.
  - **Start.** The button "Write the integration plan" is on only when the TDD's latest
    revision is ratified, its decisions are recorded, each component has a plan whose latest
    revision is ratified, and no suggestion of the integration plan waits (one rule in code,
    `DraftRunner.integration_refusal`; `/components` gives its text as
    `integration_ready.reason`). While it is off, the page says why: "It can start when every component has a ratified
    plan. 5 of 8 have one. Not yet:", with each component and its reason (`no low-level TDD`,
    `no plan`, `the plan is not ratified`). A press asks in the page: "Write the integration
    plan now?" with "Write it" and "Cancel". The run uses agent budget and never starts by
    itself. The API is `POST /documents/{tdd_id}/integration-plan`: it makes the document if
    there is none, then starts the plan run. A refusal is a 400 with the text and the names. The
    document page's "Write the plan" refuses the same way. The run stores the plan as a
    suggestion: while the run works the section says "The agent is writing it", and while
    its suggestion waits it says "A suggestion waits on you" and a start refuses ("The
    integration plan has a suggestion that waits on you: accept or reject it first"). For a project that is done or stopped the
    section shows the counts, and nothing waits on you. When a
    run wrote no work order and nothing waits, the button shows again.
  - **What the run writes.** An Integration Summary (goal, environment, checks), the System
    Scenarios (`SYS-<prefix>-NN`: flows, criteria, components, given, steps, expected) and the
    Integration Work Orders (`IWO-<prefix>-NN`: title, goal, `proof`, `waits`, `depends_on`).
    A `waits` entry is the id of a component work order (`WO-PRI4-02`). The run gets the repo of
    each component, as Systems has it now. The run has no
    Clarifications section and asks no owner question; a question about the design is a
    finding on the TDD, and the plan waits until it is closed.
  - **The checks.** I1 to I8 refuse Ratify. A save refuses only a new failure. Each failed
    check goes back to the agent in the repair loop.
    - I1 (`covers`): each key flow of the TDD is in a scenario.
    - I2 (`covers`): each scenario is in the `proof` of a work order.
    - I3: each id in `flows`, `criteria`, `components`, `proof` and `depends_on` exists.
    - I4 `wait-unknown`: each wait is a work order of a ratified plan of this TDD.
    - I5 `criterion-not-proven`: each `proven_elsewhere` criterion of a low-level TDD is in a
      scenario.
    - I6 `wait-misses-operation`: each operation that the scenarios of a work order use is built
      by a work order in its waits or in what they need (`depends_on` and the needs on other
      components). An operation of an existing system (no provider, fewer than two component
      parties) is skipped.
    - I7 `integration-work-order-cycle`: `depends_on` has no cycle.
    - I8 `criterion-no-path`: each acceptance criterion of the FRD has a path to a work order: a
      system scenario names it, or a work order of a ratified plan proves a scenario of the
      component's ratified low-level TDD that names it. The text names the cause: no ratified
      low-level TDD realizes the requirement, the plan is not ratified, or no proven scenario
      names it.
    - The rules on repos (MERIDIAN-299). Only the plan run and its fix run check them. A
      save, a revise run and Ratify do not, because the repos in Systems can change later. The first
      two rules leave out a scenario that has a component with no known repo.
      - `integration-order-mixes-repos`: the scenarios of one work order are all in the same one
        repo, or each of them needs more than one repo. Example: Orders and Billing are in `shop`,
        and the app is in `mobile`. The test of Orders with Billing and the test of the app with
        Orders are two work orders.
      - `integration-order-needs-other-repos`: a work order of one repo does not depend on a work
        order that needs more repos.
      - `integration-checks-more-repos`: when the components are in more than one repo, `checks` is
        "not given". The gate runs these commands in the clone of one repo.
    I4 to I8 read the latest ratified revision of each low-level TDD and plan. A contract with
    an unknown provider cannot be fixed in this plan; set `provider` in the TDD.
  - **Review and Ratify.** The review has the criteria `end-to-end`, `waits`, `slice` and
    `no-design`. The rating pass, the explain session, the review-fix loop and the executor
    pass (one for each integration work order, the TDD as its parent) run as for a component
    plan. Ratify works as for a plan. A new revision of the TDD sends the integration plan back,
    and the TDD cannot be ratified while the integration plan's run works. The plan page shows
    "Waits for" by component, each id a link to its plan, and "proven elsewhere by <component>"
    on a criterion.
  - **The queue.** "Build the work queue" also reads the latest ratified integration plan. Its
    work orders show in their waves with the component "Integration plan". Their needs are
    their `waits` and `depends_on`. One waits when a wait waits, or when a wait is not in the
    queue ("waits for WO-PRI4-02 of the Converter adapter, which is not in the queue"). With no
    ratified integration plan, the build reply lists it in "Not in the queue" (`no integration
    plan` or `the integration plan is not ratified`); the confirmation lists components only.
    "Before the work can start" says "The integration plan is not written." or "…is not
    ratified." until it is ratified, and the Plans step is done only then.
  - **Known limits.** A component plan that is ratified again after the integration plan can
    break a wait. It shows at the next Ratify of the integration plan, in a run and in the
    work queue, not on the integration plan's page before. I6 sees only the operations of the
    key flows; a module or entity that no wait builds is for the review's `waits` criterion. An
    agent call on an integration plan raises no item and is not kept.
- **Checks of the dependencies.** Each one refuses Ratify. A save refuses only a failure
  that is new.
  - `provider-missing` (TDD): a contract has two or more components in `parties` and no
    `provider`. Set `provider` to the component that provides it (the emitter, for an event).
  - `provider-not-party` (TDD): the `provider` is not one of the `parties`. Fix one of them.
  - `component-cycle` (TDD): a component needs itself through the contracts of other
    components. The message gives the path. Fix it in the TDD where it closes, for example
    move one operation to another component.
  - `operation-not-built` (low-level TDD): an operation of a contract that this component
    provides has no flow that builds it. Add the flow, or move the `provider`.
  - `flow-cycle` (low-level TDD): a flow needs itself through a flow of another component.
    Change the flow on this document, or the other one.
  - `work-order-cycle-across` (plan): a work order needs itself through a work order of
    another plan. Change `depends_on`, or the cut of the work orders.
- **A TDD from before v25** has no `provider`. It gets no new check until its next save.
  Meridian infers the providers for the needs and the map. After that save, set `provider`
  on each contract with two or more components in `parties` before you Ratify.
- **Known issues.** A change of a low-level TDD can close a cycle across two plans with no
  save of a plan. A save of the plan does not show it (a save refuses only a new cycle): it
  shows at the plan's Ratify (refused, with the reason on the page) and in a plan run. An
  old flow cycle makes a cycle of work
  orders that a plan run cannot break. On the map, a hub component with many arrows can have
  overlapping arrows.

### The design review loop

The design is in `docs/components/design-review-loop.md`. After you pull this change,
restart `meridian serve`. The start applies migrations 0018 to 0021.

- **Full review and narrow re-check.** A review is **full** when the document has no full
  review yet, when you press **Full review**, when its parent changed after Ratify, when
  any blocking item (raised by a review, a round or you) came or was reopened since the last
  full review started, or when the last full review itself raised a new blocking item. Else it is a **narrow re-check**: it reads
  only the blocks that changed since the last full review, and one hop of neighbours. A
  narrow re-check checks that each accepted fix landed, and lists new advisory items that
  are not needed for Ratify. The run result shows it. Example: "Narrow re-check: 0 blocking;
  2 advisory listed (not required for Ratify)". The API of the button is
  `POST /documents/{id}/review` with `{"full": true}`.
- **The builder pass.** The first review of a low-level TDD starts a `builder` run first.
  It reads the document as a planner who cannot ask anyone, and lists the questions that a
  wrong guess would turn into wrong code. The review then sorts each question. An answered
  question raises no item. A question for the agent raises an advisory item that starts with
  `[plannable]` and holds a proposed call. A question for you raises a blocking `[plannable]`
  item. The counts by pile are in the builder run's usage. If the builder run fails, the
  page says so, and the review runs without it. The next review runs no builder pass.
  Example: the planner asks "does a late return fine the member?". The FRD says so, so it
  is answered; no item.
- **Attached markers.** A review lists each statement about how the system works today.
  When a statement is true and has no cite, Meridian adds `[evidence: ...]` after it, in a
  new revision with the note "Meridian attached 2 evidence markers (review <run>)". No
  review request opens, and you need not accept it. A false statement is a blocking item
  with the cite that shows it. An item that needs a cite and has none, also one that you
  wrote, is listed by the review the same way.
- **Slices.** A run sees some blocks in full text and the rest as one line each. A tool
  `read_items` gives a block by id. All tool results of a run count against `read_chars`;
  the prompt is cut to `prompt_chars` (see Limits above). A run that hits the limit adds an
  advisory item that says so.
- **The Ratify notice.** After Ratify, the page can show "Ratify is not finished: the
  decisions are not recorded". Meridian stores the ratification, but the decisions run did
  not succeed. A child cannot start or ratify until it succeeds. Press **Record the
  decisions** to run it again.
- **Contracts.** The contracts of a TDD have `parties` and `operations` (a list of records
  in the form). Press Save on the form to edit one operation. An agent suggestion that
  drops an operation must list its key in `remove`, or it is refused. Your own edits are
  not refused: a gap shows as a reason at Ratify.

### What needs you

The design is in `docs/components/what-needs-you.md`. The view is at the top of the document
page, above "Saved revision".

- **Choices.** When an item offers answers (the options of a question, or a proposed call),
  its reply box shows them as radio buttons. The last one is "Other:" with a text box. The
  text box is disabled until you select "Other:". **Send** posts your choice, or the text of
  "Other:", as the reply. An item that the explain session did not read has the plain
  reply box.
- **The plan page.** Under the state, "Go to" has links to the Plan Summary, the Work
  Orders, the Items and Ratify. Plan Summary and Work Orders are open when the page opens.
  A work order shows its title as heading, then its fields in the order of the design; a
  field with no value is not shown, and each id is a link to its item. "Decisions to check"
  shows the plan's own decisions (the Clarifications), folded when it has more than 10
  rows. On a design it stays open, and the Clarifications of a low-level TDD are rows of
  it too. Each coverage list is one folded line with a count, for example "Coverage of
  Flows: 30 of 30 named"; it is open only when it has a gap. Under "Waiting on you", the
  first blocking question is open; a question shows its proposed call and where the answer
  is kept, then the reply, then its explanation (folded).
- **The project map.** The stage line and the table of components show the plan of each
  component with its state, and the work orders that are done (see "Projects").
- **Export as Markdown.** Each document page with a saved revision has the button **Export as
  Markdown** under its state. It saves the latest revision as a `.md` file named by the
  type and the title, for example `low-level-tdd-converter-adapter.md`. An item of a
  structured section is one line with its id and its fields.

- **Waiting on you.** One line for each open item whose rating gates Ratify (`ItemOut.gates`),
  then the other open questions. Each line is the rating and the first sentence of the note.
  It links to the item in the Items list.
- **Decisions to check.** Every decided Design Decision, with its origin: "decided by the
  design; never asked" (shown first), "agent's call, kept by <actor>", or "answered by
  <actor>" with the first sentence of the answer. The origin comes from the rationale text:
  a rationale in another form shows as "never asked". A low-level TDD also shows the TDD's
  decisions that it follows or names, marked "(from the TDD)". The id links to the block.
- **Folded sections.** The sections under "Saved revision" start folded, with their number
  of items. The Design Summary starts open. The page keeps the open sections for each tab.
  Suggestions, Items and Ratify do not fold.
- **Trials: name the stand-in.** A trial driver that answers for the owner runs on its own
  API instance, with `operator = "human:trial-driver"` in that instance's config. Then the
  view shows "kept by human:trial-driver" and "answered by human:trial-driver", and the owner
  sees which decisions nobody real checked. One config gives one operator for each API
  process: your own actions on that instance also show as the driver.

## Projects

The design is in `docs/superpowers/specs/2026-12-28-projects-dashboard-design.md` (MERIDIAN-277,
MERIDIAN-276). A project is a root PRD and the documents below it. The Projects page (`/projects`) shows
all projects in groups by system, and reads them again each 10 seconds while its tab is visible.

- **The system.** "New project" asks for it: a system of the list, "New system…" with a name, or "Not known
  yet". A name that exists, or a blank one, is refused at the field, and nothing is made. The project page changes the
  choice later. When the TDD is ratified and Systems has the name that it gives, the TDD decides, and the page has no button to
  change it. When Systems does not have that name, your choice stays and the page says so. The research, the PRD draft and the runs on the TDD
  get the name of the system in their prompt.
- **The states.**

  | State | When |
  |---|---|
  | done | You marked it as done. Or each document is ratified (also the plan of each component and the integration plan), the work queue is up to date, and each work order is merged or its ticket is done |
  | not started | The PRD has no text, and no run works on the project |
  | stopped | You stopped it |
  | in progress | Each other case. A PRD, FRD or TDD that is a draft again keeps the project here, also when all work orders are done |

- **Where it is.** Before the work queue exists: the first stage that is not complete, for example "TDD: draft". With a
  queue: "4 of 7 work orders done", then three work orders at most that an agent works on or that wait on you. Work orders that
  are in no wave count too.
- **"Waits on you"** counts the open items of the documents that hold Ratify, the open questions, and the work orders
  that need you, for example a pull request that is ready to merge. **"Ready to start"** is a project where nothing waits on you, no
  agent works, and you can start the next step. The row names it, for example "Next: start wave 1", or it gives the
  reason why the wave cannot start. When only work orders that you build by hand are left in the waves, the row says "Next: build IWO-PRI-02 by hand".
  When each wave is complete and a work order is in no wave, the row says what that one waits for, for
  example "IWO-PRI-01 waits: it waits for WO-PRI4-02 of the Api, which is not in the queue (the plan has no such work order now)". The two counts at the top are filters: press one, and press it again to see all.
- **Dependencies.** On the project page, "Depends on" has **Add** and **Remove**. A circle is refused with the
  titles: "This makes a circle: Refund page → Payment API → Refund page". A dependency never blocks. The question of "Start wave"
  shows one line for each needed project that is not done, with a link: "Payment API is not complete: 4 of 7 work orders are
  done." or "Payment API was stopped at 4 of 7 work orders." You can start all the same. "Start again" does not warn.
- **"Mark as done" and "Stop the project"** ask first. Use "Mark as done" when Meridian cannot see that the work is done, for example
  integration work orders with no ticket. Use "Stop the project" when you do not want to finish it. Both pause the development, and the
  project no longer waits on you. A project that depends on it gets a warning only when it is stopped. While an agent works, both are refused: "An
  agent works on this project". A start on the Plans page is then refused: "Open the project again first."
- **"Open again"** takes the mark away. The development stays paused until you press **Resume development** on the Plans page.
- **Tickets that stay done.** Meridian stores that a ticket is done (`ticket_link.done_at`), so a restart does not lose it, and it does not read
  that ticket again. If you open the ticket again in the tracker, Meridian still counts it as done. The page never waits for a tracker: it
  shows the stored states and reads the other tickets in the background, each one time in 60 seconds at most. The next read of the page shows the result. A
  ticket that cannot be read keeps its last state.
- **"Progress not read"** on one project: its documents or its queue could not be read. The other projects are complete. The log has
  `the progress of project <id> was not read` with the cause.
- **The API.** `GET /projects`, `GET /projects/{id}`, `PUT /projects/{id}/system`, `POST /projects/{id}/needs`, `DELETE
  /projects/{id}/needs/{needs_id}`, `POST /projects/{id}/mark` and `/reopen`. A refusal is a 409 with the reason.

## The Settings page

The portal's Settings page (`/settings`, the last item of the main menu) edits
`meridian.toml`. It shows the file's own values at each layer: the switches under
`[agents]`, the profiles, and one table of layers. The table starts with "All agents"
(`[agents]`); then each agent type, with its verbs under it. Each row has a name, its key in
the file and a line on what it does. An empty box of a verb shows the value in effect in
grey, and under it the layer that set it (for example "from Reviewer"). Then the sources and
the scratch folder. The section "Development" has two switches, for Swift runs and for app tests; it is not there when the file has no
`[development]` table. A limit field takes a whole number, `none` (no limit) or nothing (not
set; the key leaves the file). The time cap is in minutes on the page and takes a decimal
too (30 is `time_cap_seconds = 1800` in the file; 1.5 is 90). A wrong entry marks the field and turns Save off.
The model of a profile offers the known models of its backend, and takes any other model id.
A profile shows the path of its `api_key_file`, never a key. Paths show as written in the
file (for example `~/meridian-scratch`).

- **Save** calls `PUT /settings`. The file changes only where a value changed, and the
  running service uses the new settings at once. The page says "Saved. New runs use these
  settings; runs in progress keep the settings they started with. The switch for app tests acts at once."
- **Read-only fields:** `operator` and `portal_origin`. Change these in `meridian.toml`, then
  restart `meridian serve`. The database settings are not on the page.
- **409** (`meridian.toml changed since you opened the page`): you or a tool edited the file
  after the page loaded. The edit in the file stays. The page shows a Reload button; it
  fetches the file again and drops your unsaved changes.
- **400:** the reader refused the new values (for example a negative limit, or a removed
  profile that a verb still names). The message is the reader's, and the file does not change. The running service also
  refuses to switch the app tests on while a run works (see "The tests of iPhone and Mac apps").
- A comment inside a `[[sources]]` entry is lost when the sources list changes.

## Systems and architecture scans

The design is in `docs/superpowers/specs/2026-12-07-systems-design.md` (MERIDIAN-139). A
system is one or more Git repos and the link where their issues go. Sextant scans each repo
and writes its architecture documents (Markdown with Mermaid diagrams). Meridian keeps the
documents of the newest good scan of each repo.

### `[sextant]`

```toml
[sextant]
command = ["uv", "run", "--project", "~/programming/ai/sextant", "sextant"]
profile = "sonnet"   # the agent profile that Sextant's `enrich` uses
```

- `command` is the command that runs Sextant, as a list. A `~` at the start of an item is
  expanded. Meridian runs it in its own process (ARCHITECTURE §6, "Sextant runs as a
  process"). The command must take `--version` (Sextant 0.2.0 with the `--version` flag,
  sextant PR #140, or later).
- `profile` names a profile of `[agents]`. A `claude` profile gives `enrich --auth
  subscription` (the Claude login of the host). A `langchain` profile with an Anthropic
  model gives `enrich --auth api-key`, and its `api_key_file` goes into `ANTHROPIC_API_KEY`
  of the `enrich` process only. Any other profile stops the start: "[sextant] profile <name>
  must be a claude profile or a langchain profile with an Anthropic model". With no
  `profile`, a scan does not run `enrich`, and the repo shows "AI descriptions: off (no
  [sextant] profile)".
- With no `[sextant]` table, the pages work, but Scan is off: "Sextant is not set up in
  meridian.toml".
- `meridian serve` reads `<command> --version` at the start and after each Save on the
  Settings page. When the read fails, Scan is off: "Cannot read the Sextant version: <line>".
- The time cap of one repo's scan (the install and the build included) is the `time_cap_seconds` of
  `[agents]` (30 min by default). At the cap, Meridian stops the process group and the scan
  fails: "The scan took longer than 30 min".

### What the host needs

- Git, and `uv` (a scan installs a Python repo with it).
- For a Java or Kotlin repo: a JDK, and Gradle or Maven (or the repo's wrapper). Set
  `JAVA_HOME` in the environment of `meridian serve`; each scan process gets that
  environment. A scan compiles the repo before Sextant reads it (its tests are skipped):
  `./mvnw -B -q -DskipTests compile` (or `mvn`) when `pom.xml` is at the root, else
  `./gradlew classes -q -x test` (or `gradle`) when a `build.gradle(.kts)` or
  `settings.gradle(.kts)` is at the root. The repo's build must compile on the host: a build
  that fails fails the scan ("Build failed: <line>").
- **A public repo:** an `https://` URL. No secret is necessary.
- **A private repo:** an SSH URL (`git@github.com:owner/repo.git` or `ssh://…`). Before the
  first scan, put the key in the SSH agent (`ssh-add`) and the host in `known_hosts` (for
  example `ssh -T git@github.com` once). Git runs with `GIT_TERMINAL_PROMPT=0` and
  `GIT_SSH_COMMAND="ssh -o BatchMode=yes"`, so it never asks for a passphrase, a password or
  a new host key: it fails at once. The page then shows Git's line, for example "Permission
  denied (publickey). Add the key to the SSH agent."
- Meridian stores and reads no token (owner decision A). An `https://` URL with a user or
  password in it is refused: "Put no user or password in the URL: use an SSH URL for a
  private repo".
- **A scan runs the repo's code.** It clones the repo, installs its dependencies (`uv sync
  --frozen` when the repo has `uv.lock`, else `uv pip install` of the project or of
  `requirements.txt`, into a `.venv` in the clone), compiles a Maven or Gradle repo, and lets
  Gradle or Maven download (`module analyze --allow-resolve`). The build and install code of the repo runs on the
  host, and packages come from the network. Add only repos that you trust.
- The clone and its `.venv` are in a temporary folder under `scratch_dir`. Meridian deletes
  the folder at the end of each scan, also when the scan fails.

### The Systems pages

- **Systems** (`/systems`): each system with its state tags and its repos. "Add a system"
  takes a name and an optional issues link (`https://` only).
- **A system** (`/systems/<id>`): its projects with their state, and the repos with their name, branch, the commit of main now
  (`git ls-remote`, at most 10 s, each time the page is read), the commit and Sextant
  version of the last scan, and the state: "current", "needs a scan" (with the reason),
  "never scanned", "queued", "scanning", "failed" or "cannot read main". A repo uses the
  system's issues link, or its own.
- **Scan** is on when a repo needs a scan: it was never scanned, its last scan failed, main
  moved since its last good scan, or the Sextant version changed. Off, it says why: "Every
  repo is current", "A scan of <system> is running", "Main cannot be read for 1 repo",
  "Sextant is not set up in meridian.toml". Opening a page never starts a scan.
- A press asks in the page first: the repos to scan with their reasons, and the repos that
  stay. "Scan now" queues them. Meridian scans one repo at a time (a JVM build uses much
  memory); the Scan of a second system is refused while a scan runs. You can leave the page:
  the scan goes on. You cannot remove a repo or delete a system while its scan runs.
- **The check command** is the one shell line that installs the dependencies and runs the
  checks of a repo. The development stage runs it on the base commit before the first session of a
  work order, and again in the gate after the coding. After a scan, one agent
  turn (`check-propose`) reads the README, the CI workflows, `CLAUDE.md`, `AGENTS.md`, the
  Makefile, `pyproject.toml`, `package.json`, and the Compose file and the `Dockerfile` at the root, and proposes the
  command. It also proposes the optional start command (see "The start check after each wave"). Each repo shows one
  state: "confirm the check command" (a proposal waits), "set the check command" (no proposal,
  or it failed; the reason is under the tag), "proposing the check command" (the turn runs;
  the page reads on) and "check command confirmed". Press "Check command" to edit the line
  and to tick whether the repo has CI on pull requests, then "Confirm". Only you confirm a
  command. A later proposal never changes it: the page shows "The last scan proposes" with
  "Use it". A new repo URL clears the command and the proposal. A scan with the same check
  files makes no new turn, except after an error, or when the stored proposal is from before the start command
  (MERIDIAN-293). When that new turn fails, its error takes the place of the old proposal until a later scan.
  - **A limit:** a repo gets a proposal only with a scan, and Scan is off while every repo is
    current. A repo that was current before this version, and a repo whose proposal failed,
    get a proposal at the next scan after main moves. Until then, type the command yourself.
- **What a repo shows after a scan:**
  - "Dependencies not installed: <line>": the install failed. The scan went on without it,
    so the documents miss the calls into libraries.
  - "AI descriptions: <reason>": `enrich` failed or gave a partial answer. The documents
    are kept, with the descriptions that Sextant accepted.
  - "Sextant found nothing it reads here (it reads Java, Kotlin and Python)": the scan
    succeeded with no document.
  - "failed" with Sextant's or Git's first line: the documents of the last good scan stay,
    and the repo says which commit they are from.
- **A document** opens on its own page (`/systems/<id>/documents/<doc_id>?repo=<repo_id>`):
  the commit, branch and Sextant version of its scan, a contents list, and the Markdown
  with its Mermaid diagrams drawn. "Export as Markdown" saves it as `<name>.md` (a `/` in the name becomes `-`). Raw HTML in
  a document shows as text.
- A restart of `meridian serve` fails each queued or running scan with "Meridian
  restarted". Press Scan again.

### Repo names, and the system and repos of a TDD (MERIDIAN-144)

- **A repo has a name:** lower-case letters, digits and `-`, starting with a letter or
  digit, and one only in its system. The repo form has a Name field. Left empty on add, it
  is the last part of the URL without `.git` (`git@github.com:acme/billing-api.git` gives
  `billing-api`). On the page, an empty Name takes the name shown in the
  field (from the URL); through the API, a null `name` on change keeps the current name. A
  name already in the system is refused (400). Migration 0035 gave each repo made before its name in this way; a clash
  in one system got `-2`, `-3` by position.
- **A TDD names its system and its repos** (declaration v27). In the Design Summary,
  `system` is the name of a system of the Systems list. Each component has `repo`, the repo
  where its code is built, and `repo_op`: `existing` (a repo name of the system) or `new`
  (a name that the system does not have). Each design, design-details, answer and fix run
  on a TDD, and the owner's revise, gets the Systems list in its first prompt, so the agent proposes both. With no system in Meridian,
  the agent proposes a system name and marks each repo new. Add that system on /systems
  before Ratify (a system with no repos is enough for the system check). You can change both on the page.
- **Ratify reasons.** A TDD under v27 is refused at Ratify with the reason as a finding:
  "Name the system that this design changes"; "Name the repo of <component>"; "No system
  named <name> in Systems"; "<component>: no repo named <repo> in <system>; add it to the
  system or mark it new"; "<component>: <repo> exists in <system>; mark it existing".
  Example: the system `shop` has the repos `web` and `api`. A component with `repo: worker`
  and `repo_op: existing` is refused. Mark it `new`, or add `worker` to `shop`, then
  Ratify again. The first two reasons also show as completeness findings; a save is never
  refused for them.
- **The low-level TDD** gets the repo of its component in its Parent TDD link when you press
  Start. A component with no repo gives a link with no repo.
- **A v26 TDD** has none of these fields and none of these checks. It gets the fields at its
  next save, because a draft moves to the latest version. Adding them makes a new revision
  of the TDD, so each low-level TDD of it goes back to draft (as for any new revision of its
  parent). A ratified TDD stays on v26 until it is amended.

## Tickets (MERIDIAN-145)

The design is in `docs/superpowers/specs/2026-12-07-tickets-design.md` (Part 2). "Make tickets"
turns the work orders of a TDD's work queue into tickets in Plane or GitHub. Meridian never
runs the work: it files the ticket and links it.

### `[[trackers]]`

```toml
[[trackers]]
host = "app.plane.so"
kind = "plane"
token_file = "~/.config/meridian/plane-token"   # a Plane personal access token

[[trackers]]
host = "github.com"
kind = "github"
token_command = ["gh", "auth", "token"]         # the token of your `gh` login
```

- Each entry has `host`, `kind` (`plane` or `github`), and exactly one of `token_file` (a
  file with the token) or `token_command` (a command as a list; Meridian runs it and reads the
  token from its output). `api_url` is optional: `https://api.github.com` for GitHub,
  `https://api.plane.so` for `app.plane.so`, else `https://<host>` (a self-hosted Plane).
- **Pull requests.** A coding run needs a tracker for the host of its repo, of a `kind` with pull
  requests: today only `github`. Without it the wave does not start: "No token for pull requests
  on <host>".
- **Tokens.** Plane: a personal access token (Profile, Personal access tokens). GitHub with
  `gh auth token`: the `gh` login must have the `repo` scope. A fine-grained token needs Issues
  read and write on each repo that receives tickets.
- **The token of a coding run's repo.** Meridian pushes the branch, opens the PR and polls it
  (MERIDIAN-155) with the GitHub token of the repo's host. A fine-grained token needs these
  permissions on each such repo:
  - Actions: read (the CI runs, their jobs and the job logs);
  - Commit statuses: read and write (the CI statuses, and the status `meridian/review`);
  - Contents: read and write (the live test of the verdict writes its branch through the API,
    and "Merge" on the work order page uses it; Meridian pushes the branch over SSH, not with the
    token);
  - Pull requests: read and write (open the PR, read it, comment on it, and close it);
  - Metadata: read (GitHub adds it).
- **A restart applies a change.** `meridian serve` reads the trackers and runs each
  `token_command` once at its start. The Settings page parses `[[trackers]]` without running
  the command. After you change a tracker or a token, restart `meridian serve`.
- A work order has no ticket when its host has no tracker: the Plans page says "no tracker
  for <host> in meridian.toml".

### Issues links

The issues link of a repo, or of its system, says where the tickets go (the Systems pages).
A repo uses its own link, else its system's. An integration work order uses the system's link.

- GitHub: `https://github.com/<owner>/<repo>/issues`
- Plane: `https://app.plane.so/<workspace>/projects/<project id>/issues` (`work-items` also
  works in place of `issues`)

A link whose host is one of `[[trackers]]` but whose path has another form is refused when
you make tickets, with the form that the tracker needs.

### Make tickets

On the Plans page, the work queue section has **Make tickets** next to **Rebuild the work
queue**. A press asks in the page first: the number of tickets for each target, and the work
orders that get none. **Make tickets** then runs in the background; you can leave the page.

- **What gets a ticket.** Each work order in a wave of the queue. A waiting work order gets its
  ticket when it enters a wave. One ticket for each work order and target: pressing again makes
  no second ticket, and a ticket that failed is tried again.
- **Why a work order is skipped** (the page shows the reason; a repair and a new press make
  its ticket): "the TDD names no system"; "<component> names no repo"; "the repo <repo> of
  <component> is new and not yet in <system>"; "no issues link for <repo or system>"; "no
  tracker for <host> in meridian.toml"; or the form of the link, when it does not parse.
- **Blocked by.** When a work order needs another work order that has a ticket in the same
  tracker, the ticket is linked natively (Plane: a `blocked_by` relation; GitHub: "blocked by"
  on the issue). When the tracker is another one, or refuses the link (GitHub can refuse a
  link across repos), the ticket gets the comment "Blocked by <url>". A link is made once. A
  blocker with no ticket yet is linked on a later press.
- **Comments on a ticket that exists:**
  - "This work order left the plan on <date>. See Meridian." The work order is not in the
    queue now (its plan went back to draft, or the owner removed it). Once only.
  - "The work order changed (plan revision <n>). See Meridian." The work order's own text
    changed in a newer ratified revision of its plan. A change elsewhere in the plan gives no
    comment.
  - "This work order moved to <url>." The work order's target changed (for example, the repo's
    issues link). A new ticket is made at the new target. The old ticket is closed as not
    planned when work has not started (its tracker shows it open and unassigned, with no
    linked pull request). When work has started, the old ticket stays open, with the added
    text "Work has started here, so this ticket stays open: close it when the work moves."
    The page then shows "old ticket still open". An old ticket that is already done gets only
    the comment.
- **The queue must be current.** **Make tickets** is off with "The queue is out of date:
  rebuild it first" when a notice says a plan, a TDD or a low-level TDD changed. Other reasons
  it is off: no work queue yet, "Tickets are being made", "No work order can get a ticket".
- **No rebuild during a run.** While tickets are made, "Rebuild the work queue" is refused:
  "Tickets are being made: rebuild after the run".
- **API.** `GET /documents/{tdd_id}/tickets` gives the tickets, the skipped work orders, the
  count for each target and whether a run goes (404 when there is no queue). `POST` starts a
  run (202), or answers 409 with the reason when **Make tickets** is off (400 when no work
  order can get a ticket).
- **One failure does not stop the others.** A tracker that refuses the token fails only its
  tickets; the page shows the line, and the next press tries again.

### The live test of tickets

The tests of the tickets use fake trackers and mock HTTP. The test against real trackers is
**not run yet**; the owner runs it. It needs a Plane test project, and two private GitHub test
repos, made for the test.

`packages/meridian-core/tests/live/test_tickets_live.py` builds a fixture (5 work orders in 3
waves: Api and Web in GitHub, Store and the integration work order in Plane), makes the
tickets, checks each through the adapters (`find` and `read_status`), presses again (no
call that changes a tracker; reads such as `find` may happen), moves the Web and Store work
orders to the Api repo (a new ticket each; the old ones, not started, are closed), and closes
all test tickets at the end. "Started" is read from GitHub's assignee and linked pull
requests, and from the state group of Plane. After the move, the new Store ticket is a GitHub
ticket in the repo of the two Api tickets, so GitHub's native blocked-by call runs (the test
checks the two `block` calls), and the integration ticket in Plane gets a text link to it.

```
MERIDIAN_RUN_AGENT_LIVE=1 MERIDIAN_TEST_DSN=postgresql://localhost/meridian_test \
MERIDIAN_LIVE_PLANE_ISSUES=https://app.plane.so/<workspace>/projects/<id>/issues \
MERIDIAN_LIVE_PLANE_TOKEN_FILE=~/.config/meridian/plane-token \
MERIDIAN_LIVE_GITHUB_API_ISSUES=https://github.com/<owner>/<test repo 1>/issues \
MERIDIAN_LIVE_GITHUB_WEB_ISSUES=https://github.com/<owner>/<test repo 2>/issues \
  uv run pytest packages/meridian-core/tests/live/test_tickets_live.py -q -s
```

`MERIDIAN_LIVE_GITHUB_TOKEN_FILE` is optional; without it the test uses `gh auth token`.
The test prints the ticket links. Then look in the trackers (the adapters cannot read links):

- In Plane, the integration ticket is blocked by the Store ticket (the direction of the
  relation).
- The text "Blocked by <url>" is on the first Store ticket and on the integration ticket for
  the Api tickets, and on the integration ticket for the new Store ticket (links across two
  trackers).
- On the new Store ticket in GitHub, "blocked by" shows the two Api tickets (a native link
  in one repo).
- The fixture has no need between two GitHub repos, so whether GitHub links two repos (or
  refuses and Meridian writes the text) is not tested.
- A work order with an assignee stays open when it moves; the test does not do this (a unit
  test does).

With `MERIDIAN_LIVE_FAKE_TRACKERS=1`, no environment of the trackers is needed and no real API
is called: it checks that the script runs.

## The coding run (MERIDIAN-153)

The design is in `docs/superpowers/specs/2026-12-09-development-stage-design.md`. On the Plans
page, "Start wave N" starts one coding agent for each work order of the wave, also for each integration work order
whose components are in one repo (see "Integration runs"). Each agent works
in its own clone. It builds the work order test first, and it commits. It never pushes. When
the agent is done, a reviewer reads the change, the agent fixes what the reviewer finds, a gate
checks and scans the result, and Meridian opens the pull request (MERIDIAN-154). Then Meridian
watches the PR and gives it a verdict (MERIDIAN-155), and you merge it from the work order page
(MERIDIAN-178).

### Set-up

```toml
[development]
work_dir = "~/meridian-work"     # an absolute folder, outside every Git repository
parallel = 2                     # runs at the same time (default 2)
swift_temp_folder = true         # Swift and Xcode repos on macOS; also on the Settings page (default true)
app_tests_outside_sandbox = false  # tests of iPhone and Mac apps; also on the Settings page (default false)
local_services = false           # Docker and local ports, macOS; also on the Settings page (default false)
allowed_domains = ["pypi.org", "files.pythonhosted.org", "registry.npmjs.org",
                   "repo.maven.apache.org", "services.gradle.org", "plugins.gradle.org",
                   "plugins-artifacts.gradle.org", "github.com",
                   "release-assets.githubusercontent.com", "proxy.golang.org", "sum.golang.org",
                   "index.crates.io", "static.crates.io", "api.nuget.org"]

[development.coder]              # each tier names a profile of [agents.profiles]
small = "haiku"
standard = "sonnet"
complex = "opus"

[development.planted_bugs]       # the gate plants bugs in the changed code
severity = "important"           # "important", "nit" or "off"
max_minutes = 10
max_bugs = 100
max_findings_per_file = 7
```

- `work_dir` and the whole `[development.coder]` table are required. `parallel` and
  `allowed_domains` are optional; the values above are the defaults. `allowed_domains` are the
  only hosts that a command of the agent can reach. The Gradle download moves from
  `services.gradle.org` to `github.com` and `release-assets.githubusercontent.com`.
- The languages that a run can build and test in the sandbox: Python, JavaScript and TypeScript, Java and Kotlin (Maven, Gradle), Go, Rust (MERIDIAN-271), C# (MERIDIAN-274), Swift packages (MERIDIAN-278), apps for iPhone and Mac (MERIDIAN-280). The tools of the
  language must be on the machine of `meridian serve`, for example `go`, `cargo` or `dotnet`. Scala with
  `sbt` does not work (MERIDIAN-270). A list of your own in `allowed_domains`
  replaces the default list: add the hosts of your languages to it.
- The caches of Go and Cargo are in the run folder, so a `config.toml` in `~/.cargo` is not read. When a
  Rust repo names a toolchain (`rust-toolchain.toml`), install it before the run: a run cannot download it. The dependency
  audit of the gate does not read `go.sum` and `Cargo.lock`: the note says "skipped" (MERIDIAN-272).
- C#: install the .NET SDK that the repo needs. .NET builds with one process
  (`DOTNET_PROCESSOR_COUNT=1`), because MSBuild talks to a second process through a Unix socket, and the sandbox refuses it. So a
  large solution builds slower, and a test with parallel threads runs slower.
- C# with xunit v3, or with Microsoft.Testing.Platform as the runner in `global.json`: `dotnet test` opens a Unix socket and crashes in the sandbox. Use
  `dotnet run --project <test project>` in the check command of the repo.
- C# with a private NuGet feed does not work: a run has no credentials, and it does not read the NuGet settings in your home
  folder. The .NET Framework (Windows only), Unity and MAUI do not work.
- Swift packages: install Xcode, or the command line tools with a Swift that has the test libraries. The check command of the
  repo needs `--disable-sandbox` for `swift build`, `swift test` and `swift run`: Swift starts a sandbox of its own, and macOS
  refuses a sandbox in a sandbox. On macOS the runs also need the setting `swift_temp_folder` (see "What the agent cannot
  do"). With the setting off, the build stops with "unable to write manifest". Dependencies come from `github.com`; for another
  host add it to `allowed_domains`. A dependency in a private repo does not work: a run has no credentials. The gate plants
  bugs in Swift packages (MERIDIAN-279), but not in the code of an app (MERIDIAN-288). Swift on Linux is not tested.
- Apps for iPhone and Mac (an Xcode project): see "The tests of iPhone and Mac apps".
- Each profile that a tier names must have the backend `claude`. Another key in `[development]`,
  `[development.coder]` or `[development.planted_bugs]` stops the start.
- `[development.planted_bugs]` and each of its keys are optional; the values above are the
  defaults. `severity`: "important" is the default: a finding starts a fix round and blocks the merge; "nit" shows the findings, but starts no fix
  round and does not block; "off" runs no step. The setting holds for new findings: an older open finding
  keeps its severity, and you overrule it at the merge. `max_minutes` is the time for one gate, and the
  step also takes at most half of the time that the gate has left. `max_bugs` is the number of
  Python bugs; the other tools have only the time limit. `max_findings_per_file` is the number of
  findings for one file in the whole run. Each number is a positive integer.
- With no `[development]` table, "Start wave N" is off with "Development is not set up in
  meridian.toml".
- A repo needs: an SSH URL (`ssh://…` or `git@host:path`); a confirmed check command; a GitHub
  token for its host in `[[trackers]]`; and its tickets, when it has a ticket target. If one is
  missing, "Start wave N" is off and the page shows the reason. Examples: "Confirm the check
  command of <repo>", "Use an SSH URL for <repo>", "No token for pull requests on <host>", "Make the
  tickets first: <work order> has no ticket". No run is made, and the work order shows "not
  started".
- Set `git config --global user.name` and `user.email` once. The commits of the agent use your
  name and email, and `commit.gpgsign=false` in the clone. Without them the run fails. The page
  shows "The run stopped on an error: Set git user.name and user.email".
- Edit `[development]` in `meridian.toml`, then restart `meridian serve`. Only `swift_temp_folder`,
  `app_tests_outside_sandbox` and `local_services` are on the Settings page (section "Development"), and a save there needs no restart. The page keeps the other keys when it saves.
- Each step of a work order (the coding session, the review with its gate, a step on the pull request) reads the
  `[development]` settings when it starts, and keeps them until it ends. Example: you switch `swift_temp_folder` off while the
  agent codes. The agent can build until its end, and then the gate cannot. `app_tests_outside_sandbox` is different: a save
  acts at once, also in a step that goes. A test that already started goes on to its end after you switch it off.
  You can switch it off at any time, but on only when no run works. Otherwise the save is refused (400) with "App tests can go on only
  when no run works. Pause development of each TDD, wait for the runs, then save again." For `local_services` see "Docker and
  local services in runs".
- The tier of a work order is fixed once it has a run that is not merged or closed: the tier
  control is off, and the API answers 409 "The run has started".

- The gate needs these tools on the machine of `meridian serve`:
  - always: `gitleaks` and `semgrep` (`brew install gitleaks semgrep`);
  - when the repo has a check command, the plan has checks, a proof scenario has a test command or the
    planted bugs are not off: `srt` (`npm install -g @anthropic-ai/sandbox-runtime`). The commands of the reviewers need it too: without
    it the review goes on, but no finding has a proof;
  - only for a repo with `uv.lock`: `uv` and `pip-audit` (`uv tool install pip-audit`);
  - only for a repo with `package-lock.json`: `npm`.

  A tool that is missing fails the run with "The gate needs <tool>: install it (see the
  RUNBOOK)".
- The planted bugs need `uv` (with `uvx`) for a Python repo, Node with `npx` for a JavaScript or
  TypeScript repo, Go 1.27 or newer for a Go repo, Rust 1.88 or newer for a Rust repo, and Java 17 or newer with
  Maven or Gradle for a Java or Kotlin repo (its own `mvnw` or `gradlew` is used first). If one is missing, the gate does not
  fail: the note says "not done" (see "The planted bugs"). An older Go cannot fetch a newer one in the sandbox: the
  files are on `storage.googleapis.com`, where each person can put files, so it is not in the list. The gate fetches
  the tools from PyPI, npm, the Go proxy, crates.io and Maven Central, so a list of your own in `allowed_domains`
  needs `pypi.org`, `files.pythonhosted.org`, `registry.npmjs.org`, `proxy.golang.org`, `sum.golang.org`,
  `index.crates.io`, `static.crates.io` and `repo.maven.apache.org`. A C# repo needs the .NET SDK 10 or newer for this step, and
  `api.nuget.org`. A Swift package needs macOS, the Swift of the check command, and `github.com` and
  `release-assets.githubusercontent.com`. For Rust, the first gate of a run builds the
  tool: this takes about 1 minute of the time of the step, and more on a busy computer. The next gates use it again.

### Docker and local services in runs (MERIDIAN-158)

A test can need a real service, for example a database. By default the commands of a run have no Docker and no local ports. The
switch "Docker and local services in runs" on the Settings page, or `local_services = true`, gives both to each coding session,
reviewer, check and gate of each run. It works only on macOS: on another system a save with the switch on is refused.

**What the switch opens.** With Docker, an agent can start a container that has each folder of your account. So it can read, change
and delete each file, also Meridian's keys. With local ports, it can reach each program that listens on this machine, also
`meridian serve` and Meridian's own database. The rules of "What the agent cannot do" do not hold for these two ways. The prompts
forbid the use of a service that already runs on this machine and a folder outside the clone in a container. A prompt is a rule,
not a barrier: the sandbox does not stop it. Turn the switch on only when you trust all repos that Meridian builds.

**Set-up.** Install Docker with its programs Compose and buildx, and start it. Meridian finds it with `docker context inspect`; only a Docker
on a Unix socket works. A run does not get your Docker sign-in data, so it cannot pull a private image. `~/.docker` stays closed.
When Docker is not there or does not answer in 5 seconds, a run gets only the local ports, and `meridian serve` logs "The runs get
no Docker". Meridian keeps this answer for 30 seconds.

**When it acts.** The switch goes on only when no run works, else the save is refused with "Docker and local services can go on
only when no run works. Pause development of each TDD, wait for the runs, then save again." A start check counts as a run here.
You can switch it off at any time. Each next command of a check, a gate or a reviewer, and each next session, then runs without it. A coding session that is open keeps its
access until it ends.

**Containers of a run.** Each run has its own Compose project, `meridian-run-<run id>`. Meridian removes the containers, networks,
volumes and built images of that project before the checks of a gate, before each command of the red proof or of the scenario step, before the planted bugs, when the run
stops to work for any reason, and when `meridian serve` starts (for runs that a hard stop left). A start check has such a project too, with
the id of the check, and Meridian removes it at the end of the check. It does not touch another
project. An image that Compose built for the project (`build:` in the Compose file) goes too, so that old code never runs in
the image of new code. A pulled image stays, because the next run uses it. The build cache of Docker also stays. To find
the built images, Meridian needs the Docker program `buildx`, which Docker Desktop and OrbStack have: without it, one can stay
(`docker images 'meridian-run-*'`). Testcontainers removes its own containers: its helper `testcontainers/ryuk` does it some
seconds after the test ends, also after a crash. The image of the helper stays. When an agent stops
its services without `--volumes`, a volume with no name can stay: `docker volume ls --filter dangling=true`. A container that an agent starts with plain `docker run` can stay: look with
`docker ps -a`. When the log says "The containers of the project ... are not removed", start Docker and run
`docker compose -p meridian-run-<run id> down --volumes --remove-orphans --rmi local`.

**When a run says that it needs a service.** A run that has no real test of a proof scenario without a service ends as failed:

- "SYS-… needs PostgreSQL. Switch on 'Docker and local services in runs' on the Settings page, then press Start again." Pause
  development of each TDD, wait for the runs, switch it on, press "Resume development" on the Plans page, then press "Start
  again".
- "SYS-… needs PostgreSQL, and Docker does not answer. Start Docker, then press Start again." Do that.

After the pull request is open, the run does not fail: its next fix round waits, and it does not count as a round. The line under the
tag is "SYS-… needs Docker, and Docker does not answer. Start Docker. Meridian then goes on by itself." or "SYS-… needs Docker. Switch
on 'Docker and local services in runs' on the Settings page. Meridian then goes on by itself." Start Docker, or switch it on. Meridian
tries again each minute, so press nothing else.

### Integration runs (MERIDIAN-158)

An integration work order (`IWO-…`) builds the system tests of its scenarios (`SYS-…`). The design is in
`docs/superpowers/specs/2026-12-29-integration-work-orders-design.md`, and for its repo in
`docs/superpowers/specs/2026-12-30-one-repo-integration-orders-design.md`. Example: Orders sends a price in dollars, and Billing reads it
as cents. The tests of each component are green. Only a test that uses both finds the defect.

**When Meridian builds it.** The components of its scenarios are all in the same repo in Systems. Then "Start wave N" starts it as each
other work order, in that repo. The number of repos of the system does not count (MERIDIAN-299). Example: Orders and Billing are in
`shop`, and the app is in `mobile`. An agent builds the test of Orders with Billing. You build the test of the app with Orders.
The test of an agent can use a stand-in for a component in another repo that the scenario does not name. Example: Billing calls
Notifications, which is in `messages`: the test has a local fake of Notifications.

**When you build it.** The components are in more than one repo, or one of them has no repo. The Plans page then shows "not built yet"
with the reason, for example "built by hand: its components are in more than one repo (mobile, shop)". It does not stop the other work
orders of its wave, and it does not hold the later waves. The Projects page says "build IWO-… by hand" only when
nothing waits on you, no agent works, there is no other next step, and nothing stops the start of a work order that an agent can build. When the test is
merged, close the ticket of the work order: it is then "done outside Meridian".

**A plan from before MERIDIAN-299.** One work order can have scenarios in one repo and scenarios in more repos: you build it by hand. Its
Integration Summary can have a check command for another repo: that check then fails in the gate, and the finding names the command.
Correct the plan.

**Two agents.** The test agent writes the tests. It did not write the code, and it changes only files for tests. When a test is red, a
second agent corrects the code in the same pull request. It cannot change the protected files: the files that the test agent committed,
but not the package manifests, the lock files and the configuration of the checks. Code compares them, and a round that leaves one
changed fails with "The correction agent changed the protected file <path>".

**The steps.** The line under the tag, on the Plans page and on the work order page, says what goes on:

| Tag | Line | What happens |
|---|---|---|
| coding | the test agent | It writes one test for each scenario. For each scenario it also gives a break: a small change of the code that the test must find |
| review | the scenarios run | Meridian runs each test. When all are green, it makes each break in the code and runs the test of its scenario again: the test must fail |
| review | (empty), or round 1 of 5 | The scenario step ended. The reviewer reads the change |
| fixing | corrects the code · round 1 of 5 | A test is red, or there is a finding about the code |
| fixing | corrects the test · round 1 of 5 | A test does not find its break, a break is not valid any more, or there is a finding about the files of the test agent |

The 5 rounds are for the two agents together. When a test is still red after them, the pull request opens with "has issues" and names the
scenario. After the pull request is open, the line ends with "after the PR". The scenario step takes
the place of the red proof in the gate. After the pull request it runs in each fix round before the push, also in a repo with CI.

**The breaks on the work order page.** The section "Breaks that the tests must find" has each break with its result:

- **found**: the test failed with the break, so it proves the scenario.
- **not found**: the test passed also with the break. A finding is open, and the test agent corrects the test.
- **not tried**: a system test is red, so the breaks wait. Or the code changed and the break does not fit any more: a finding then asks
  the test agent for a new one.
- **no result yet**: no scenario step ended at the last commit with this test and this break. Example: Meridian merged
  the base branch, so the last commit is a new one.

A break that does not compile makes each test red. Code cannot see this, so the reviewer reads the output of each break.

**A finding for the other agent.** An agent can give a finding to the other agent, one time. The finding stays open and shows "Given to
the other agent: <reason>". The audit trail has no event for it.

**A dispute about a test.** When the correction agent says that a red test is wrong, the run stops with a blocking question on the TDD:
"Which one is right, the system test or the code?". Answer it on the TDD, close the item, and press "Start again". The test agent reads
your answer first. Before the pull request, no agent can dispute this scenario again or give it to the other agent. After the pull request the run does not stop:
the finding is "disputed" on the work order page. Merge with it, or add a note.

**Services.** A test that needs a database or Docker needs the switch of "Docker and local services in runs". When the service is not there, see
"When a run says that it needs a service" in "Docker and local services in runs (MERIDIAN-158)".

**Known limits.**

- Each scenario runs its test two times, and again when the head changes, so a slow start of a service costs that time each time.
- In a repo with CI, Meridian runs no scenario after a merge of the base branch that has no conflict. So the CI of the repo must
  run the system tests.

### The tests of iPhone and Mac apps (MERIDIAN-280)

A run builds an app in the sandbox. Apple's tools start an app only outside the sandbox. So the command
`meridian-app-test` asks Meridian to run the finished tests there. Your switch permits this; it is off by default.

**Set-up** on the machine of `meridian serve`:

1. Install Xcode, and open it one time to accept its licence. The command line tools alone are not sufficient.
2. For an iPhone app, install an iOS simulator: Xcode, Settings, Components.
3. `xcode-select -p` must show a folder in Xcode, for example `/Applications/Xcode.app/Contents/Developer`. If it does not, run
   `sudo xcode-select -s /Applications/Xcode.app`. Meridian needs no restart after this.
4. Commit the Xcode project (`.xcodeproj`) with a shared scheme to the base branch.
5. Keep `swift_temp_folder` on: the build needs it.
6. For the tests, turn on "App tests" on the Settings page, or set `app_tests_outside_sandbox = true`.
7. Then update the check command of the repo.

**The check command** has two steps, in one command. For an iPhone app:

```
xcodebuild build-for-testing -scheme 'Shop' -destination 'generic/platform=iOS Simulator' && meridian-app-test --platform ios
```

For a Mac app use `-destination platform=macOS` and `--platform mac`.

- The first step builds in the sandbox. `xcodebuild` is there a small program of Meridian, which adds the options that the sandbox
  needs. So give `-scheme`, and do not give `-derivedDataPath`. `xcrun xcodebuild`, a full path or a login shell (`bash -l`) does
  not find this program, and then the build can fail.
- The second step runs the tests of the last build outside the sandbox. Each `meridian-app-test` needs a new build before it. No test
  that ran is a failure. `--only 'ShopTests/Prices'` selects tests.
- When the scheme has more than one test plan, add `-testPlan 'NAME'` to the build. Without it the build makes one product for each
  plan, and the second step fails. To test two plans, write the two steps one time for each plan.
- An iPhone test gets a new simulator, and Meridian deletes it at the end of the step. Mac tests run one at a time in all runs.
- The run page shows each start in the audit trail, for example "App tests ran outside the sandbox: iPhone, 12 tests, passed, 41 s".
- With the switch off the second step fails and says why. If the check command has this step, a new run then stops at the check on
  the base commit. To only build, remove the second step from the check command.

**What the switch opens.** A test is code that the agent writes. Outside the sandbox it has the rights of your account: it can read,
change and delete each file, also Meridian's keys, start programs, and use the network. The rules of "What the agent cannot do" do not
hold for it. Turn the switch on only when you trust all repos with an Xcode project. The switch goes on only when no run works,
because an agent in a Gradle or a C# repo, or each agent with `local_services` on, can connect to `meridian serve` (see "Local
ports") and could otherwise switch it on. One way
stays (low, it needs a hostile agent): a program that a coding session starts in the background (`&`) can live on after its run (live
check, 2026-12-28) and ask then. The tests of a Mac app also use the settings and
data of a copy of the app on this Mac.

**What does not work:**

- UI tests: Meridian skips them, and the output says so. `xcodebuild test`, a real iPhone, and signing for the App Store.
- A repo that makes its Xcode project with a tool (XcodeGen, Tuist) and does not commit it.
- CocoaPods is not tested, and its registry (`cdn.cocoapods.org`) is not in the default `allowed_domains`.
- An app only for the iPad: the simulator is always an iPhone.
- The planted bugs: the code of an app gets none (MERIDIAN-288). A Swift package in the same repo gets them.
- A Mac app with push notifications, iCloud or an App Group: the build stops with "requires a provisioning profile". The same app
  builds for the iPhone simulator, and a Mac app with only App Sandbox builds. To build such a Mac app, put `CODE_SIGN_ENTITLEMENTS=`
  (with no value) at the end of the `xcodebuild` command, before the `&&`. We checked this with push notifications. The cost: the app
  is then built without its entitlements file. When this file turns App Sandbox on, the tests run without App Sandbox and do not use
  the container of the app. App Sandbox stays on when the build setting `ENABLE_APP_SANDBOX` turns it on. Meridian does not do this by itself.
- The first work order of a new app has no check of the app: the base branch has no Xcode project yet. The next work orders have it
  after the merge.

**After a hard kill of Meridian** (`kill -9`, a power loss), `xcodebuild` and a Mac app can go on until their tests end. A simulator
with the name `meridian-<run id>-<number>` stays. The next start of `meridian serve` deletes it, but looks only in the present
`work_dir`. After a change of `work_dir`, delete it by hand: `xcrun simctl delete <name>`.

### The check command before the coding (MERIDIAN-184)

Meridian runs the repo's check command on the clean clone before the first coding session of a run. It
uses the sandbox (`srt`), the hosts and the environment of the gate. While it runs, the work order is
`coding` with the line "the check command runs on main first", and no session is open. The design is in
`docs/superpowers/specs/2026-12-16-red-before-coding-design.md`.

- **Green.** The clone goes back to the base commit and the session opens. Files that git ignores stay, for
  example installed packages. The brief tells the agent that the check passed on the base commit.
- **Red.** No session opens. The run is `failed` and its slot is free. The Plans page and the work order
  page show the cause in one line. The line is one of these two:
  - "The check command is red on main (abc1234) before any change: `make check`, exit 1". The work order
    page shows the last 40 lines under "The output of the check command".
  - "The check command did not end in 60 minutes on main (abc1234)". It has no output.
- **No `srt`.** The run fails before the coding with "The gate needs srt: install it (see the RUNBOOK)".
  There is no "Start without the check": the check did not run. Install `srt`, then press "Start again".
- **The time limit** is `time_cap_seconds` of the verb `code` (60 minutes by default). The check has its
  own clock, so the session keeps its full time.
- **When it does not run:** the check command is blank, or the run had a session before. The checks of the
  plan do not run here; they run only in the gate.

What you do with a red `main`:

- **First, read the output.** The first red of a repo is often the command itself, not the code:
  - a wrong line, or `pytest` in a repo with no tests (exit 5): press "Check command" on the system's page,
    correct the line and confirm it;
  - a host that is not in `allowed_domains`: add it in `meridian.toml`, then start `meridian serve` again.

  Then press "Start again". A new start reads the present command.
- **"Start again"**: when the code is red, repair `main` first. Meridian takes the new `main` and runs the
  check on it.
- **"Start without the check"**: the second button. It shows only on a `failed` run whose newest failure is
  this check. It takes the present `main` and skips the check. Use it in two cases:
  - a new repo: the check command is `make check`, and the first work order makes the `Makefile`;
  - a work order whose purpose is to repair the red check.

  It is valid for one start. The audit trail records it with who pressed it. The gate does not change: the
  check command must be green there.
- The two buttons are off for the same reasons (see "Start again" below).
- If Meridian stops during the check, the run is `interrupted`. "Start again" runs the check again.

**Known limits.**

- A flaky check can stop a run. "Start again" runs it again.
- A check that needs something that the sandbox does not have is red here, for example Docker with `local_services` off. It is also
  red in the gate.
- Each work order starts later by the time of one check. When `main` is red, each work order of the wave
  that takes a slot fails with the same line.

### The start check after each wave (MERIDIAN-293)

Each pull request can be green alone, and the app that they make together does not start. Example: Orders and Billing merge in wave 1,
and both use port 8080. So after each wave, also the last one, Meridian runs the **start command** of each repo in which a pull request
of the wave was merged. It uses a new clone of the present `main`. The design is in
`docs/superpowers/specs/2026-12-30-start-check-design.md`. (`main` here is the branch that the repo has in Systems.)

- **Green:** the next wave starts by itself.
- **Red:** the next wave does not start, and the project is not "done". You repair `main`.

**The start command** is one optional shell line for each repo. A repo with none, for example a library, has no start check, and its
waves go on as before. To set it, open the system's page, press "Check command" and fill "Start command (optional)". The agent turn that
proposes the check command proposes this line too. It reads the Compose file and the `Dockerfile` at the root in addition. Press
"Use it", then "Confirm". Only you confirm a line, and a later proposal never changes it. An empty field removes the line, and then
nothing holds the next wave. A new repo URL clears it. The first check comes after the first merge after you confirmed the line.

**How to write a line that ends by itself.** Exit 0 means "the app started". Each other exit code is red.

- With Compose:
  `docker compose up --build --wait && curl -fsS --retry 30 --retry-delay 1 --retry-all-errors http://localhost:8080/health`
- Without Compose:
  `npm ci && npm run build && (PORT=3100 npm start & curl -fsS --retry 30 --retry-delay 1 --retry-all-errors http://localhost:3100/)`

The rules:

- Start the app in the background (`&`), and put the app and the `curl` in one pair of parentheses. `npm start` alone never ends: the
  check is then red at the time limit.
- Give the app a port that is free on this machine. Meridian itself uses 3000 (the portal) and 8000 (the API) by default. So give a Node or
  Python app another port, for example `PORT=3100 npm start`, when the app reads `PORT`. Use the same port in the `curl`.
- Do not stop the app in the line. Meridian stops its processes and removes the containers of its Compose project.
- Keep `--retry-all-errors`. With `--retry-connrefused` in its place, `curl` on macOS can end with 0 after a 404, and a broken app looks
  good.
- `--retry 30 --retry-delay 1` waits about 30 seconds for the app. Give a slow app more. When the app can accept a call and never
  answer, add `--max-time 10`: else `curl` waits until the time limit.
- `--wait` alone does not see an app that has no health check in the Compose file. The `curl` sees it.
- The clone has only the files that Git keeps: no `.env`, no installed package. Put these steps in the line.
- The line gets no secret. An app that needs a real key at its start needs a development configuration in the repo.
- Do not use `docker run`, `-p` or `--project-name`: Meridian does not remove such containers.

**The switch.** Almost each app needs "Docker and local services in runs" (Settings page; see "Docker and local services in runs"). With
it off, the app cannot open a port, and the reason of the red check ends with "Docker and local services in runs is off (Settings).".
Only a Gradle or C# repo has local ports without the switch, and it has no Docker. While a start check runs, you cannot switch on this switch or the one for app tests.

**How it runs.** In the sandbox (`srt`), with `allowed_domains`, the environment and the time limit of the verb `code` (60 minutes by
default), as the check command on the base commit. One start check runs at a time, for all TDDs, and it takes no slot of the coding runs.
While development is paused, no new check begins. At the end Meridian deletes the clone and removes the containers, networks, volumes and
built images of the check. A pulled image and the build cache stay. When Meridian stops in the middle, it cleans up at its next start,
and the check runs again.

**What you see on the Plans page**, near "Start wave N", one line for each repo:

| Line | "Start wave N" | What you do |
|---|---|---|
| Meridian starts shop on main | off: "Meridian starts shop on main first" | Wait |
| shop starts on main (abc1234) | not held | Nothing |
| shop does not start on main (abc1234): exit 1 | off: "shop does not start on main (abc1234)" | See below |
| shop: continued without the start check | not held | Nothing |

The Projects page names a red check as the next step: "Repair main: shop does not start". When the work queue is out of date or development is
paused, that comes first: "Build the work queue again" or "Resume the development". A document of the project that is not finished comes first too.

**A port that is in use.** Before the line runs, Meridian reads each address of this machine that the line calls (`localhost`,
`127.0.0.1`, `[::1]`, `0.0.0.0`), with `http://` or `https://`, or without them when the address has a port (`curl localhost:3100/health`). It
tries the port of each one. The value of a variable is no call, so Meridian does not try it: `API_URL=http://localhost:8000 npm start`. When a program already answers there, the check is red and the line does not run:
"shop does not start on main (abc1234): another program uses port 3000. Stop it, or start the app on another port". Without this, the
`curl` could get its answer from the other program. Stop that program, or correct the start command; then press "Check again".

**What you do with a red check.** Read the reason in the line, then open "Output". It has the last 40 lines of the command, then the last 40
lines of each container of the check, also of a container that stopped. A check that did not run the line has no "Output": its reason says why,
for example a port that is in use, or a clone that failed.

1. The line itself is wrong, for example a wrong port or path (`curl: (22)` with a 404): correct the start command on the system's page.
   For a host that is not in `allowed_domains`, add it in `meridian.toml` and start `meridian serve` again. When the switch is off, switch
   it on.
2. The app is broken: repair `main` in the repo yourself. No agent does it.
3. Press **"Check again"**. It takes the present `main` and the present start command. While development is paused it is off.

**"Continue without the check"** asks first. Then the next wave can start on a `main` that does not start. It is valid until
Meridian records the next merge of a pull request of this TDD in that repo. After that wave a new check runs. A merge of another TDD, or your
own commit on `main`, brings no new check. The row keeps who pressed it.

**A start check that does not end**, for example `npm start` without `&`. It ends at its time limit (60 minutes by default) and is then red. Until
then the start checks of all TDDs wait. With `time_cap_seconds = "none"` for the verb `code` it never ends by itself. No press ends it, and
"Pause development" does not end it. Correct the start command on the system's page, then stop and start `meridian serve`. The stop ends the
command, and a new check then uses the new line. A coding run that works at the stop becomes `interrupted`: press "Start again" for it. A run that has a pull request continues by itself.

**"The pull request of WO-… is not merged or closed yet"** at "Start wave N": the ticket is done, but Meridian does not know the end of
its pull request. After a merge this goes away by itself at the next poll. When you closed the ticket by hand, merge or close the pull
request too.

**Known limits.**

- Meridian does not see a port that is in a variable (`http://localhost:$PORT/`), in a script or only in the Compose file. When another
  program uses such a port, the check can be green for an app that did not start. Write the port in the address of the `curl`.
- A coding run of another TDD can use the same port at the same time. "Check again" repairs that.
- An app that starts and stops some seconds later is green. The start command decides how long it looks.
- Two TDDs that change the same repo have a start check each, of the same `main`.
- A container that writes a folder into the clone can make a good app red, with a Git error. Put that folder in `.gitignore`.
- A pull request that you merge on GitHub while the Plans page is open: the line of its start check can need a reload of the page.
- In the last wave, a ticket that you closed by hand while its pull request is open: the project shows "done" until the pull request ends.
- The proposal does not read `compose.override.yaml`. When only that file has the ports, the proposed line has no `curl`. Add it.
- When the clock of the database is wrong, for example in a Docker machine after a sleep, a check can run two times, or a merge in that
  time gets no check.

### The review, the fix loop and the gate

When a run is `coded`, it takes a slot for its review. The reviewer is one agent turn that
reads the change. It can run commands, and it changes no file of the repo (see "Findings proven by a
run"). Its tier is one above the coder, and never below Sonnet.
Each finding has a state. The coder fixes the findings in rounds. In rounds 3 to 5 the coder
runs one tier above the start tier (once). A finding that the coder disputes goes back to the
reviewer, or to you when a check of code raised it. Two exceptions go to the reviewer: a red proof
finding (see "The red proof") and a planted bug (see "The planted bugs").

When no finding is open, the gate runs. It runs the check command of the repo, the red proof and
the planted bugs (see below), then the scanners: `gitleaks` (secrets), `semgrep` (code patterns), and `pip-audit` or `npm audit`
(known bad dependencies, for a repo with `uv.lock` or `package-lock.json`). The scanners ignore the repo's own `.gitleaks.toml`, `.gitleaksignore` and
`nosemgrep` comments. A change to those files is a weakened-check finding. A clean gate pushes
the branch and opens the pull request.

A `gate:*` finding that is known (`open` or `disputed`) takes the new text and detail of its check at
each gate, before and after the PR. Example: `gate:check` fails again with another output, and the
agent sees the last output. A finding that the reviewer answered (`dispute_accepted`,
`dispute_rejected`) keeps its text.

### Findings proven by a run (MERIDIAN-170)

A reviewer can run a command in the clone of the run, before and after the PR. Meridian runs it in the
sandbox (`srt`), with the rights, the hosts and the environment of the gate's check commands. The
reviewer can add new files for one command, for example a test. After the command the clone is at its
head again and the files are gone. The design is in
`docs/superpowers/specs/2026-12-15-proven-findings-design.md`.

- **The tag "Proven by a run"** on the work order page. Meridian ran the command at the head, and the
  output has the line that the reviewer gives as the wrong result. Open "The run" to see the command,
  its files, the output with that line, the expected result and the exit code. Example:
  `refund(10000, 6000)` printed `refund 10000`, expected "at most 5000". Meridian does not check that the
  line shows the defect: read it. In the PR text, a proven finding has the line "Proven by a run: ...".
- **A finding with no tag counts the same** in the fix rounds and in the verdict. Some defects are hard
  to show with a run, for example a missing permission check.
- **"Proof refused: ..."** The reviewer gave a proof, and the check of Meridian failed. Example: "run 3 does
  not have this line". The finding stays, with the same severity. Nothing to do.
- **The time.** One command has at most 10 minutes. All commands of one reviewer session end at the
  latest 25 minutes after the session starts. The lenses of a PR review share the clone, so they run
  their commands one after the other, and the wait counts. The two limits are fixed in the code.
- **The verifier** of the PR review drops a proven finding only when it also says what is wrong with the
  proof. A wrong proof alone is no reason to drop the finding.
- **A hard stop of the computer** during a command can leave the files of the reviewer in the clone.
  The next start of `meridian serve` puts the clone back on its head, as for the red proof.

**Known limits.**

- A longer PR review. The commands of the lenses add at most 25 minutes, and those of the verifier at
  most 25 more. Example: in a repo with slow tests, the last lens gets no time, and its findings have no
  proof.
  The review before the PR, each re-review and each dispute answer also have their own 25 minutes, one
  after the other: a round with three disputes can add 75 minutes in a repo with slow tests.
- A true line that proves nothing, because the expected result is wrong. The verifier looks for this
  after the PR. Before the PR the coding agent can dispute the finding.
- A command can change a file that git ignores, for example an installed package or a build folder. The
  next command and the gate see that change. The check commands of the gate do the same.
- After a hard stop, a file of the reviewer that git ignores stays in the clone (low). Example: a script
  in `build/`.
- A test that needs a service that the sandbox does not reach, for example a database with `local_services` off. The finding has no
  proof.
- A command, also a check command of the gate, ends when its shell ends. Meridian then stops its
  background children. A child that made its own session can live on (low). Example: a test that starts a
  daemon with `setsid`. In a coding session a simple `&` is enough. Stop it by hand.
- Linux: a command that writes to the path `/dev/stderr` can empty the output that came before (low).
  The exit code is right. Example: `echo failed > /dev/stderr`. `>&2` has no such effect.
- macOS: `srt` refuses the paths `/dev/stderr`, `/dev/stdout` and `/dev/fd/2`. A check command that
  uses them fails in the gate: write `>&2`.

### The red proof (MERIDIAN-169)

Meridian sees each test of a proof scenario fail on the code before the change and pass on the new
code. The agent gives the `command` of each test in its report. The design is in
`docs/superpowers/specs/2026-12-15-red-proof-design.md`.

- **The step.** It runs in each gate, after the check commands and before the scans, in the clone and
  under `srt`, with the environment of the check commands. Each command runs on the head. Then
  Meridian puts the old code back: each file that the change adds, changes or deletes goes back to the
  base commit (the run's base commit, or the start of the run's own change after a base merge). The
  test files stay at the head. Each command that passed runs again. Exit code 0 is a finding. Another
  exit code, also a time limit, is the proof. At the end the clone is at its head again, also after an
  error, a timeout or a stop. A repo with CI gets no new step after the PR.
- **The time.** Each test runs two times in each gate, and counts in the time limit of the gate. A
  command on the old code has its own limit: 3 times its time on the new code, plus 300 seconds. Two
  entries with the same command run it once.
- **What you see.** The note "Red proof: 3 of 3 tests failed on the code before the change." in the
  gate section of the work order page and in the PR text. A finding has the path of the test file:
  - `gate:red-proof`: the command exits 0 on the old code, so it proves nothing. The text has the output
    of that run: it shows if the test passed there or if no test ran. The agent changes the test or the
    command, or disputes the finding.
  - `gate:proof-command`: the command fails on the new code. The text has the exit code and the end of
    the output. The agent fixes the command or the code.

  The next gate runs the step again, and a finding that it no longer gives is `fixed`. A wrong command
  is fixed with a new `proof` entry in the agent's answer: no commit is needed.
- **A dispute.** A dispute of `gate:red-proof` goes to the reviewer, once, with the brief and the diff
  of the run. Example: a work order moves the refund code to its own module, and `test_refund_total`
  passes before and after. The agent disputes: "No new behaviour." The reviewer accepts in two cases:
  - the brief says that the behaviour was there before and stays;
  - the command did not test the old code (no test ran, or the file of the test holds the new code), the
    test checks the scenario, and no small correction gives the proof. Example: a Rust repo with its
    tests in `mod tests`.

  Accepted: no gate raises the finding again, and it does not count in the verdict. Rejected: it counts,
  and waits for you at the merge (you can overrule it). It becomes `fixed` when the check no longer
  gives it. In a repo with no CI, a press of "Fix the checks" opens each gate finding that counts again,
  also a rejected one: the agent can dispute it again, and the reviewer then answers a second time.
  A dispute of `gate:proof-command` goes to you, as for each other finding of code.
- **A run from before this change.** Its report has no test commands. The note says "Red proof: not
  done (the report has no test commands)", and there is no finding.
- **A hard stop of the computer** during the step can leave the old code in the clone. The file
  `.meridian-old-code` in the run folder marks that. At the start of `meridian serve` and at "Start
  again", Meridian puts the clone back on its head. When git refuses the clone at the start of
  `meridian serve`, Meridian logs it and leaves the clone. At "Start again" a git error fails the run,
  and the page shows it.

**Known issues.**

- A weak proof: an import fails on the old code (low). Example: the work order adds a module, so each
  test of it is red there. The reviewer reads the test. Nothing to do.
- A compiled module (Gradle, Java) fails as a whole on the old code, so each of its tests is red
  (low). Same as above.
- A test in the same file as the code (Rust `mod tests`). The file stays at the new version. So the test
  passes on the old code, or, in a new module, `cargo test` runs 0 tests and exits 0. `gate:red-proof`
  is raised each time. The agent disputes it with the output, and the reviewer accepts when the test
  checks the scenario. If it rejects, overrule the finding at the merge.
- A command that exits 0 when no test runs. Example: the work order adds a package to a pnpm workspace,
  and `pnpm --filter billing test` finds no package in the old code. `gate:red-proof` shows the output,
  and the agent corrects the command (`--fail-if-no-match`). Nothing to do.
- Old build output in the clone (`target`, `build`, `dist`). A test can use the new code, and
  `gate:red-proof` is raised for the wrong reason. Overrule it at the merge.
- A test that needs a service that the sandbox does not allow. It fails on the new code
  (`gate:proof-command`). The agent cannot fix that: it uses its rounds or disputes the finding, and
  then the finding waits for you.
  - A host on the web: add it to `allowed_domains` in `[development]` and restart `meridian serve`. This
    helps a run that starts later or that you start again. It does not help a PR that is open in a repo
    with CI, because no gate runs there.
  - A service on this machine (`localhost`, for example a database), or Docker: an entry in `allowed_domains` does not help. Turn
    on `local_services` (see "Docker and local services in runs"). Without it, only a Gradle repo, a C# repo and the commands of
    StrykerJS and Stryker.NET get local ports.
  - Else overrule the finding at the merge.
- One command for several tests (low). Example: the command runs a whole file. One red test counts for
  all of its tests. Read the tests in the PR review.
- A test command that fails on the new code can leave an untracked file in the clone, as a check
  command can (low). The agent can commit it in a later round. When the PR is open, ask for its removal
  with a note.
- A file that the run stops to track but keeps ignored on disk is lost at each gate, when the old code is
  put back (low). It is not in the PR. A nested git repo that a test makes stays.
- A `.pyc` of the new code can look valid for the old file when both are written in the same second
  with the same size (low). `gate:red-proof` is then false. Overrule it at the merge.
- An old report with commands for only some tests (low). The note counts the others as not failed.
- A rejected red proof finding closes when a later round breaks the same test, and comes back as a new
  one after the repair (low). The verdict stays correct.
- After a rejected push the finding shows the text of the lost round until the next round (low).

### The planted bugs (MERIDIAN-240)

The red proof shows that a test checks something new. This step shows that the tests check enough: a tool
makes one small change on a changed line and runs the tests. When no test fails, no test checks that line.
The design is in `docs/superpowers/specs/2026-12-26-test-strength-design.md`.

- **The step.** It runs in each gate, after the red proof and before the scans, in the clone and under
  `srt`. Cosmic Ray plants the bugs in Python, StrykerJS in JavaScript and TypeScript, Gremlins in Go,
  cargo-mutants in Rust, PIT in Java and Kotlin. `uvx`, `npx`, `go install`, `cargo install`, and Maven or Gradle fetch them; your
  repo does not change. In C# it is Stryker.NET, and `dotnet tool exec` fetches it. In Swift packages it is xcmutate,
  which the step downloads from GitHub and compares with a fixed checksum. At the end the clone is at its head again. A repo with CI gets no new step after the PR.
- **Files with no planted bug,** and no note: test files, Python files in a folder `migrations`,
  `*.config.*`, `*.setup.*`, `*.stories.*` and `*.d.ts` of JavaScript, in Go the folder `vendor` and
  each file with the line `// Code generated ... DO NOT EDIT.`, in Rust the folder `vendor`, each file with
  `@generated` in its first five lines, `build.rs`, and the examples and benchmarks, and in Java `package-info.java`
  and `module-info.java`, and in C# `*.g.cs`, `*.Designer.cs` and the folders `Migrations` and `obj`, and in Swift
  `Package.swift` and the folders `Pods` and `Carthage`. No test checks such a file.
- **What you see.** The note "Planted bugs: 71 of 74 caught. 3 findings." next to the red proof. It counts
  bugs, and a finding is for a line. A finding `gate:planted-bug` gives the line and the change. Example:
  `amount <= paid` was changed to `amount < paid`, and no test failed. The agent adds a test or disputes
  the finding. It is `fixed` only when a later gate tried the line again and a test caught the change, or
  when the line is gone.
- **"Not tried again: <reason>"** in a finding. The agent answered it, and the last gate did not try its
  line. The finding waits for you at the merge: read the test, then overrule it.
- **A dispute** goes to the reviewer, once. The reviewer accepts when the change makes no difference, when
  a test that the dispute names catches it, or when the line is not worth a test (the text of a log, or a kind of code that this
  repo does not test). Accepted: closed. Rejected: it waits for you at the merge.
- **The settings** are in `[development.planted_bugs]` (see "Set-up"). `severity = "off"` turns the step off.
- **Local ports.** While StrykerJS or Stryker.NET runs, the tests that the agent wrote can reach the programs that listen on
  the same computer, for example a local database or `meridian serve`. `severity = "off"` stops it. With `local_services` on, each
  command of a run can do this, also with the step off.
- **A folder for sockets.** PIT talks to its own process over a Unix socket. So the command of PIT gets one new, empty
  folder `/tmp/pit...` for sockets, and Meridian removes it after the command. The tests cannot reach a socket in
  another folder, for example that of Docker (live check, 2026-12-27). With `local_services` on, they can reach the socket of Docker.
- **The step never fails the gate.** When it has no result, there is no finding, and a note says why:

| "Planted bugs: not done (...)" | What it means | What you do |
|---|---|---|
| the checks fail | A check command or a command of a proof test failed | Nothing. The agent fixes that first, and the next gate runs the step |
| the tests fail before a bug is planted | The tests of the changed code are red in the sandbox with no change. Examples: a test needs a database, or it opens a port on the same computer (a Go test with `httptest.NewServer`, a Rust test with `TcpListener::bind`). For Python, a needed `pytest` flag can also be missing (see "Known limits") | Run these tests in the clone. Correct a test that needs something outside the sandbox |
| Go cannot download, build or test the module | A module that `go.mod` names is not on the Go proxy (for example a private one, also when `vendor` has it), or the code does not compile | Look at `go mod download` in the clone, with no access of your own. For this module, look at the tests in the PR |
| no Go module for the file | No `go.mod` is in the folder of the file or above it | Nothing |
| Cargo cannot download or build the workspace | A package that a `Cargo.toml` names is not on crates.io (for example a private one), one member of the workspace does not build on this system, or the code does not compile | Run `cargo test --workspace --no-run` in the clone, with no access of your own. For this workspace, look at the tests in the PR |
| no Cargo.toml for the file | No `Cargo.toml` is in the folder of the file or above it | Nothing |
| Maven (or Gradle) cannot download or build the code | A library is not on Maven Central (for example a private one), or the code does not compile | Run `mvn test-compile` or `gradle testClasses` in the clone, with no access of your own. Look at the tests in the PR |
| no Maven or Gradle module for the file | No `pom.xml` or Gradle build file is above the file, or the build does not name its module | Nothing |
| Maven (or Gradle) names no Java module | The build has no module with compiled Java or Kotlin code | Nothing |
| no test file for the changed code | No test file changed, and none imports the changed code. For JavaScript, no test reaches it | Read in the PR if the code needs a test |
| no tool for them | The note names the files. No tool is there for their language yet, for example Ruby | Nothing |
| no vitest or jest | The JavaScript package has another test runner, or its packages are not installed | Nothing, or move the tests to vitest or jest |
| the time limit | The step used its time before the first result. StrykerJS and Gremlins give their results only at the end. For Rust, the build of the tool, the build of the repo and the first run of the tests come before the first result. For Swift, the build and the first run of the tests come before it | Raise `max_minutes`. The step also gets at most half of the time that the gate has left: when that is less, raise `time_cap_seconds` of `coder` (see "The limits") |
| Cosmic Ray did not start | `uvx` is missing, or it could not fetch the tool | Install `uv`. Look at `allowed_domains` |
| StrykerJS did not start | `npx` is missing, it could not fetch the tool, or the tool stopped on the config of the repo | Install Node. Look at `allowed_domains` |
| Gremlins did not start, it needs Go 1.27 | `go` is missing or older than 1.27, or it could not fetch the tool | Install Go 1.27 or newer. Look at `allowed_domains` |
| Gremlins stopped on an error | The tool broke | Nothing: the next gate tries again. If it comes back, make a ticket |
| cargo-mutants did not start, it needs Rust 1.88 | `cargo` is missing or older than 1.88, or it could not fetch or build the tool | Install Rust 1.88 or newer. Look at `allowed_domains` |
| cargo-mutants stopped on an error | Cargo cannot read a `Cargo.toml`, the package is not a member of the workspace above it, or the tool broke | Run `cargo metadata` in the folder of the file. If it works and the note comes back, make a ticket |
| Maven (or Gradle) cannot download the tool | PIT is on Maven Central, and the build could not fetch it | Look at `allowed_domains` |
| PIT did not start, it needs Java 17 | `java` is missing or older than 17 | Install Java 17 or newer |
| no C# project for the file | No `*.csproj` is in the folder of the file or above it, for example a file that two projects link from a shared folder | Nothing. Read in the PR if the tests check the file |
| no test project refers to the project | No test project of the solution uses the changed C# project | Read in the PR if the code needs a test. If a test project uses it, add it to the nearest solution above the project |
| Stryker.NET saw no test that runs code of the project | The tests of the test projects run no code of the changed project, or the tool cannot see it | As above |
| Stryker.NET cannot start the tests | Some test projects use Microsoft.Testing.Platform (for example xunit v3) and others do not: the tool starts only one kind in a run. Or a test project has no runner | Use one kind of runner in the solution |
| a bug in a static value makes the results of Microsoft.Testing.Platform false | A changed line gives a static value of C# (`static readonly int Max = 5 + 5;`), and the tests use Microsoft.Testing.Platform (for example xunit v3). There one test process stays for all bugs, so this bug also stays for the next ones | Read in the PR if the tests check the project |
| the two runs of Stryker.NET do not have the same bugs | The second run did not try a bug that no test caught in the first one | Nothing: the next gate tries again. If it comes back, make a ticket |
| the C# code does not build | The solution, also a project that did not change, does not build in the sandbox, for example with a private NuGet feed | Run `dotnet build` in the clone, with no access of your own |
| Stryker.NET did not start, it needs the .NET SDK 10 | `dotnet` is missing or older than 10, a `global.json` asks for an older SDK, or the tool cannot be fetched | Install the .NET SDK 10 or newer. Look at `global.json` and `allowed_domains` |
| Stryker.NET stopped on an error | The tool broke, or it cannot read a project | Nothing: the next gate tries again. If it comes back, make a ticket |
| the tool for Swift runs only on macOS | `meridian serve` runs on Linux | Read in the PR if the tests check the code |
| no Swift package for the file | No `Package.swift` is in the folder of the file or above it, for example the code of an app (MERIDIAN-288) | Read in the PR if the tests check the code |
| xcmutate cannot be downloaded | GitHub did not answer, the sandbox refused the host, or the file does not have the fixed checksum | Look at `allowed_domains` |
| Swift cannot build the package with `swift build` | The code or a dependency does not build on this Mac. An example is a package only for iOS (`import UIKit`) | Run `swift build --build-tests` in the clone. For a package only for iOS, read the tests in the PR |
| no test for the code of the package | The package has no test target, or no test ran. Tests in another package do not count | Read in the PR if the code needs a test |
| xcmutate could not run a bug | The tool planted bugs, but none of them ran | Nothing: the next gate tries again. If it comes back, make a ticket |
| xcmutate stopped on an error | The run cannot write the temp folder for Swift: `swift_temp_folder` is off, or the base commit has no `Package.swift` (the first work order of a new package). Or the tool broke | Turn "Swift" on on the Settings page. After the first work order is merged, the next ones have the permission. If the note comes back, make a ticket |
| PIT stopped on an error | The tool broke. On Linux, see "Known limits" | Nothing: the next gate tries again. If it comes back, make a ticket |
| in the module <name>: ... | A module that uses the changed code gave no result, for example its tests are red. Its tests could catch a bug, so the changed module has no result too | As for the reason after the name, in that module |
| the tests judged no planted bug | Each planted bug ended at its time limit, or did not compile. Nothing shows that the tests check the code | Look at the tests in the PR |
| the build leaves the changed files out | Gremlins does not look in a folder such as `_examples` | Nothing |
| Cosmic Ray gave no result; the tool stopped on an error; git did not list the test files; a file of the tool cannot be written | The tool or its set-up broke. The log of `meridian serve` can have a line "planted bugs (<language>)" with the exit code or the type of the error | Nothing: the next gate tries again. If it comes back, make a ticket |
| the tool gave no report; the report cannot be read; the report of StrykerJS (or of Stryker.NET, of Gremlins, of cargo-mutants, of PIT, or of xcmutate) cannot be read; the list of the modules cannot be read | The file with the results is absent, too large (more than 50 MB) or not in the known form | As above |

  A note with a result can have more sentences: "The time limit or the limit of bugs stopped it." (the bugs
  that were tried count; raise `max_minutes` or `max_bugs`), "2 more not shown." (more findings than
  `max_findings_per_file`), "1 test file that fails without a planted bug was left out.", "Cosmic Ray
  stopped early.", "StrykerJS gave no result for <package> (<reason>).", "Gremlins gave no result for <module>
  (<reason>).", "cargo-mutants gave no result for <workspace> (<reason>).", "PIT gave no result for <module>
  (<reason>)." and "PIT did not run the integration tests (`*IT`)." (the reasons are those of the table).
  For Java and Kotlin there are two more. "5 bugs of <file> do not count: not all modules that use this code tried it.": the time limit
  stopped the tests of another module, and these tests could catch the bugs. Raise `max_minutes`. "PIT planted no bug in <file>: the
  file says that it is generated.": it has `@Generated` (or `@JacocoGenerated`) on a class, or a comment with `Generated by`, `DO NOT EDIT` or `@generated`. If a person wrote
  the file, change the comment. The findings of these files and lines stay open.
  For Kotlin there is one more. "2 bugs of <file> do not count: the compiler copies the code of an `inline` function to each call.": no
  Kotlin test runs the function itself, so PIT cannot say if a test checks it. Read the tests of this function in the PR. A finding "No
  test runs some changed lines" of the same file does not close by itself, also when the agent added the tests: a finding closes only when all its lines were
  tried again, and those of the `inline` function cannot be tried. It waits for you at the merge: read the tests, then overrule it.
  For C#: "Stryker.NET gave no result for <project> (<reason>)." and "Stryker.NET planted no bug in <file>: the file says that it is
  generated.": it has a comment `<auto-generated>` before its first code. If a person wrote the file, remove the comment.
  For Swift: "xcmutate gave no result for <package> (<reason>)." and "xcmutate planted no bug in <file>: <reason>." The reason is "the
  file says that it is generated", "a rule of the tool leaves the file out", "the tool cannot read the file", "the file is in no
  target of the package" (for example an example app beside a library) or "no test can run a plugin of the package". "xcmutate could
  not run 2 bugs." means that these two do not count.
  For Rust there are two more. "Some code of <files> is not in the build of the tests on this system, so its bugs
  do not count.": a `#[cfg(...)]` leaves this code out, for example code for Windows, or a feature that is off.
  No test runs it here, so read it in the PR. "Cargo could not show that some code of <files> is in the build of
  the tests, so its bugs that no test caught do not count.": the check of this did not end in time, or the build
  failed. Raise `max_minutes`.

**Known limits.**

- Python runs one bug at a time, and each bug runs all test files that import the changed module. When many
  test files import it, they can use up the time: "the time limit". Raise `max_minutes`.
- `pytest` starts as in the command of a proof test, but only with the options that are in a list
  (`pyteststart.py`), for example `--no-cov`, `-p`, `--ds`, and with each other option of the form
  `--name=value` that does not choose tests or change the report. A repo that needs another flag gets "the
  tests fail before a bug is planted". Put the flag in `addopts` of the pytest config.
- A Python test that reaches the changed code only through another module does not run. The finding is then
  false: the agent disputes it with the name of that test.
- In a JavaScript workspace, only the tests of the changed package run.
- In a Go repo, each bug runs all tests of its module, and only of its module. When they are slow, the step
  ends with "the time limit". Raise `max_minutes`.
- A Go bug whose tests take more than 5 times the time of the tests without a bug counts as caught: it is
  a loop that does not end.
- The step does not read the `.gremlins.yaml` of the repo. Code that needs a build tag from it gets no planted bug.
  Gremlins plants no bug on code with a comment `//nomutant:`. When the agent adds one, or changes a
  `.gremlins.yaml`, a weakened-check finding shows it.
- Go measures no coverage outside a function. In a package with no test of its own, a changed `const`, `var` or
  `type` there gets no planted bug. A function in a `var` does get one.
- A Go file that the build leaves out on the computer of `meridian serve` gets no planted bugs, and no note:
  for example `a_linux.go` on macOS, or a file with a build tag of its own.
- A Go bug runs in the clone. A test that fails and leaves a file in the module can make the next bug fail too,
  which then counts as caught (low). `t.TempDir()` and `t.Cleanup` prevent it.
- Gremlins tries one bug at a time: the tests of two could use the same file in the temporary folder.
- In a Java or Kotlin repo, PIT tries all bugs of each changed class, and Meridian keeps those of the changed lines. A small change
  in a large class can take a long time. PIT gives its results late, so "the time limit" can have no result. Raise
  `max_minutes`.
- A Java or Kotlin bug runs with the tests of its own module, then with those of the modules that use it, until a test catches it.
  A test that starts another process tests the code without the bug.
- PIT runs the tests itself, not with Surefire. It gets the class path, the JVM arguments, the system properties and the
  tags (`groups`, `excludedGroups`, `includeTags`, `excludeTags`) of the build. It does not get environment variables of
  Surefire, excluded test classes, the module path, a Java toolchain of Gradle, or a tag from the command line
  (`-DexcludedGroups=...`). A test that needs one of these fails: "the tests fail before a bug is planted".
- For JUnit 4, PIT knows only the full names of categories, and only those on a test class. So the step passes
  only the excluded ones on, and no expression such as `a.Slow && !a.Db`. PIT then runs more tests than your build. An
  expression of JUnit 5 tags works.
- PIT does not run the integration tests of Maven (`*IT`, `*ITCase`), as `mvn test` does not. With Gradle it runs only the
  tests of the source set `test`. A finding on code that only another test checks is false: the agent disputes it.
- The step does not read the PIT settings of the repo. PIT plants no bug on code with an annotation whose name ends with
  `Generated`, `DoNotMutate` or `CoverageIgnore`. When the agent adds such a `@...Generated`, `DoNotMutate` or `CoverageIgnore`, a
  weakened-check finding shows it. `@Generated("tool")` and `@Generated()` give no such finding. On a class, the note names
  the file. On a method nothing shows it: look for it in the PR.
  Hibernate also has a `@Generated` with no argument, for a field that the database fills: the agent disputes that finding (low).
- A Java or Kotlin bug that ends the tests with an error, for example one that makes the code call `System.exit`, does not count, and no note says so.
- PIT plants bugs in compiled code. A removed call that only prints (`System.out.println`) can be a finding, and so can an
  `equals` or `toString` that no test calls. The agent disputes it when a test has no value.
- Two changed Java files, or two Kotlin files, with the same package and name in one module get no planted bugs: the report does not
  say which file it is. The note names them, and their findings stay open.
- PIT also plants bugs in code that the Kotlin compiler makes. Meridian leaves out those that say nothing about the tests: the checks for null, for
  `lateinit` and for `!!`, the end of `use` and `withLock`, the code that stops a coroutine and goes on with it, the `Unit` that a function
  gives back, the getter of a property that no test reads, the code of `@Serializable`, and the second method of an interface, of a value class,
  of `@JvmStatic` and of `@JvmOverloads`. The code of a `suspend fun` itself gets bugs as other code does.
- Known limits of this for Kotlin:
  - A missing test of `!!`, or of a property that no test reads, gives no finding.
  - In a one-line lambda such as `withContext(...) { store.load(id).name }`, a test that does not check the result gives no finding.
  - "Replaced return value with null" on the last line of a `withContext { ... }` whose value no one uses is false: the agent disputes it.
  - An `inline fun` gets a result only from a test in Java that calls it. A `reified` one gets no planted bug, and no note.
  - These give false findings, which the agent disputes: a loop with a step (`for (i in 0 until n step 2)`), `read { }` and `write { }` of a
    `ReentrantReadWriteLock`, and, with Kotlin 2.0, the last line of a function with `@JvmOverloads` and a body in `{ }`.
  - A class with its name in backticks gets no planted bugs, and no note.
  - In a `suspend fun` whose last call is in a scope function (`with`, `let`), an early return that no test runs can give no finding. When the
    function declares no result type, a result that no test checks can give none too.
  - The step does not know an `inline fun` with a `@JvmName` of its own: the agent disputes "No test runs some changed lines".
- A bug in a `suspend fun` can make a test wait and never end. Each one waits for the time limit of PIT, so a file with many coroutines
  takes some minutes. Raise `max_minutes`.
- Kotlin with JUnit 5, `kotlin.test` and Kotest (5.9 and 6.3) was tested, with Kotlin 2.0 and 2.1 (Maven) and 2.5 (Maven and Gradle). Android and Kotlin
  Multiplatform were not.
- On Linux, `srt` does not use the setting for a folder of sockets, so PIT probably does not start there: "PIT stopped on an
  error" then comes in each gate, and a new gate does not help. This is not tested.
- When a folder has a `pom.xml` and a Gradle build file, the step uses Gradle only when a proof command names it.
- In a C# repo, each changed project has a run of its own, with all test projects of the nearest solution above it that use it. With no
  solution, Meridian looks at all projects of the clone. Each run builds the full solution, runs the tests, and then tries one bug
  at a time. Stryker.NET gives its results only at the end, so "the time limit" can have no result. Raise `max_minutes`.
- In C#, the first run tries a bug only with the tests that ran its code. The tool ties code that runs once, for example the start of a
  web app, to the first test only, and to no test when that one is skipped. So a second run tries each bug that no test caught with ALL tests of the projects. Many such
  bugs and slow tests need much time. With no result of the second run, the project has no result.
- With Microsoft.Testing.Platform (for example xunit v3) there is no second run: the tool runs each test alone to see which code it runs. One
  test process stays for all bugs. A bug in code that runs once, for example a method that fills a `Lazy` value, can stay for the next bugs, which
  then look caught. The step sees this only for a static value that the tool marks: then the project has no result.
- When a C# change adds a line in the middle of an old statement, for example `.OrderBy(...)` in a chain of calls, the line can get no
  planted bug, and no note says so: the tool plants the bug on the full statement, which has old lines.
- When a C# test is red, its project gets no result: "the tests fail before a bug is planted". An example is a test in the same solution that
  needs a database.
- Code that `#if` leaves out of the Debug build gets no planted bug, and no note. With more than one target framework, the step tries only one.
- The step does not read the `stryker-config.*` of the repo. Stryker.NET plants no bug on code with `[ExcludeFromCodeCoverage]` or after a
  comment `// Stryker disable`. When the agent adds one, a weakened-check finding shows it.
- The step leaves out text literals, the calls of a logger and of `Console.Write`, and the value in `ConfigureAwait(false)` in C#.
- In an `.editorconfig`, only a line that sets a check gives a weakened-check finding (`dotnet_diagnostic.`, `dotnet_analyzer_diagnostic.`,
  `dotnet_code_quality`, `generated_code`, or a value that ends with `:none`, `:silent`, `:suggestion`, `:warning` or `:error`). The silences of C# count only
  in `.cs` files, and not in `*.g.cs`, `*.Designer.cs` and `*ModelSnapshot.cs`, which a tool makes.
- When a C# file is in two projects, only the tests that use the project above the file run. A finding on code that only a test of the
  other project checks is false: the agent disputes it (low).
- `[Ignore]` is also an attribute of some C# libraries, for example of a database or a CSV library. A new one on a property is then a false
  weakened-check finding (low).
- When `meridian serve` stops hard during this step, the folders `bin/` of the tests keep a DLL with planted bugs. The next `dotnet build` or
  `dotnet test` replaces it; `dotnet test --no-build` does not (low).
- Swift: only packages get planted bugs, and only on macOS. The code of an app (`.xcodeproj`) gets none (MERIDIAN-288), and a package
  that builds only for iOS gets none.
- In a Swift repo, each changed package has a run of its own, with only its own tests. The tool builds the package, runs the tests, and
  then tries one bug at a time. A small package takes about 11 s for the build, then about 2 s for each bug. Example: 30 bugs take
  about 70 s. The time limit keeps the bugs that were tried.
- The tool works in a copy of the files that git knows. A Swift package that needs a file that git ignores does not build there.
- Swift code that `#if` leaves out on this Mac, for example `#if os(Linux)`, gets no planted bug, and no note.
- Other code that `#if` leaves out, for example `#if !DEBUG` or `#if canImport(Glibc)`, can give the finding "No test runs some
  changed lines". The agent disputes it.
- Each planted bug that makes the tests crash leaves a small crash report in `~/Library/Logs/DiagnosticReports`.
- The step does not read the `xcmutate.yml` of the repo. xcmutate plants no bug on code with a comment `// xcmutate:disable`. When the
  agent adds one, or changes a config file of xcmutate, a weakened-check finding shows it.
- These silences of a Swift test give a weakened-check finding: `XCTSkip`, `XCTExpectFailure`, `withKnownIssue`, a `.disabled` or
  `.enabled(if:)` of Swift Testing, and `skipped = "YES"` in an Xcode scheme. So do `swiftlint:disable`, `swift-format-ignore`, and a
  change to `.swiftlint.yml`, `.swift-format` or an `*.xctestplan`. The `.disabled(isBusy)` of SwiftUI gives none. The silences do not
  count in `*.pb.swift`, `*.grpc.swift` and `*.generated.swift`, which a tool makes.
- The gate does not see a deleted or silenced test of Quick (`it("…")`), a Swift test in `#if false`, one skipped test in a scheme (`<SkippedTests>`), or a `.disabled(reason)` with a
  variable on a line of its own. Look for them in the PR.
- A Swift test with a new name is "deleted" for the gate, as in the other languages. An example is `testCaps` of XCTest that becomes
  `@Test func caps`. The agent disputes it.
- Android modules, and a `testOutputDirectory` of your own in a `pom.xml`, are not tested with this step.
- A Go test that builds and starts the program (`go build` in a test) tests the code without the bug, and Go
  measures no coverage in that program. A finding on code that only such a test checks is false: the agent
  disputes it with the name of that test.
- In a Rust repo, each bug runs all tests of its workspace, also the tests in the documentation, and only of its
  workspace. When they are slow, the time limit stops the step. The bugs that were tried count.
- A Rust bug whose tests take more than 5 times the time of the tests without a bug (at least 20 seconds) counts
  as caught: it is a loop that does not end.
- cargo-mutants has no result "no test runs this line": each bug that no test catches is a finding for its line.
- The step tests a Rust repo with the features of the proof commands: it takes `--features`, `-F` and `--all-features`
  from each `cargo test`. It uses `--no-default-features` only when each `cargo test` has it. When no proof command
  names a feature, it uses the default features. A cargo command inside `make`, a script or `sh -c` gives no features.
  A test that needs another feature (`#![cfg(feature = "full")]`, `required-features`) then does not run, and a
  finding on code that only this test checks is false: the agent disputes it with the name of that test. A feature
  that no package of the workspace has is left out, also one of a dependency (`--features serde/derive`).
- When `--all-features` is in a proof command for one package, the step uses it for the full workspace. If two features
  do not build together, the note says "Cargo cannot download or build the workspace".
- A Rust test that starts the program of another package of the workspace (for example `target/debug/app` from a
  package `e2e`) can test an old program: cargo builds the program only for the tests of its own package. A finding on code that
  only such a test checks can be false: the agent disputes it with the name of that test.
- The step does not read the `.cargo/mutants.toml` of the repo.
  cargo-mutants plants no bug on code with `#[mutants::skip]`, in an `unsafe` function or in a function
  `new`. When the agent adds `mutants::skip` or `mutants::exclude_re`, or changes a `mutants.toml`, a
  weakened-check finding shows it.
- A `#[cfg(...)]` on one statement, or on a `const` with no function: a bug in this code can give a false finding when
  the build leaves the code out. The agent disputes it (low).
- When a Rust repo makes each warning an error (`#![deny(warnings)]`), a bug that causes a warning does not
  compile. It is left out, so there are fewer bugs.
- cargo-mutants does not find a Rust file that `#[path = "../..."]` or a link to a folder brings in from another folder, and
  not a member of the workspace that is outside its folder (`members = ["../lib"]`). Such a file
  gets no planted bug, and no note.
- A Rust bug runs in the clone. A test that fails and leaves a file there can make the next bug fail too, which then
  counts as caught (low). A temporary folder for each test prevents it.
- The step was tested on macOS only.

### The tests of earlier scenarios (MERIDIAN-294)

A low-level TDD has the scenario IS-PAY-03: "A refund above $500 is refused." Work order 4 builds it with the test `test_refund_cap`, and
its pull request is merged. Later, work order 12 changes that test to $1000. All tests are green, but the TDD still says $500, and the
next agent that reads it builds the wrong rule. Meridian finds this, and you decide which one is right. The design is in
`docs/superpowers/specs/2026-12-30-earlier-tests-design.md`.

**What Meridian does.** It knows the test of each scenario from the reports of the merged runs of the repo, of all projects. When a run
changes or deletes the file of such a test:

1. The coding agent must give a reason for each earlier test that it changed.
2. Meridian puts the old test back and runs it on the new code. When it passes and the new version of the file still has it, all is good.
3. If not, a separate agent, one tier above the coder, compares the new test with the approved text of the scenario. The reason of the
   coder is only a claim for it.
4. When that agent says that a test still proves the rule, it names the test and its command. Meridian runs this command on the new code: it must
   pass.

This runs before the first review, after each fix round, and in each round after the pull request that makes a new commit. Work orders of
components and integration work orders have it. A run that changes no such file has no extra step. There is no switch.

**What you see.** The audit trail of the work order page has one line for each check, for example "Earlier tests: 3 checked, 2 held, 1
other rule":

| Words | What it means | What follows |
|---|---|---|
| held | The old test is still there and passes | Nothing |
| still proven | The old test did not pass or is not there, for example after a rename. Another version of it proves the same rule, and passes | Nothing. Meridian remembers the new place of the test |
| other rule | A test now expects something that the approved text does not permit | A question to you |
| with no test | No test proves the scenario now | A finding. The coding agent adds a test, or disputes the finding with a reason |
| failed | The old test is back, but the product does not pass it. Or the test that the separate agent named does not pass | A finding. The coding agent corrects the product, or disputes the finding with a reason. It cannot dispute the first case when you kept the scenario |
| none to check now | An earlier commit of this run changed such a test, and now no test is in question | Nothing |

A finding has the source "Test of an earlier scenario".

**The question.** It is a blocking question on the document that has the scenario, so it can be on a TDD of another project of the same repo.
For a system scenario it is on the TDD, but the text to correct is in the integration plan. Example:

> Which one is right, the scenario or the new test? IS-PAY-03 says: "Refund above the limit. Given: A paid order of $2000. Input: A refund of
> $900. Expected: A refund above $500 is refused." The test `test_refund_cap` now has: "assert refund(900) == 'accepted'". The new test accepts a refund of $900. The coding agent says: "Premium customers get a higher limit."

**Before the pull request** the run is `stopped`, and no pull request opens. What you do:

- **Keep the rule.** Answer, for example, "Keep $500", and close the question. Press "Start again". The coding agent puts the rule back in the code and
  in the test, and it cannot dispute this. The old test must then pass. When a test still proves the rule and passes, there is no finding. You get no
  second question about the same text.
- **The new rule is right.** Answer "The new limit is right", and close the question. Correct IS-PAY-03 in the document and ratify it. Then press "Start again".
  With a correction that is not ratified, the press is refused: "Ratify <document> first". With no correction, the run stops again
  and names the document. The coding agent never gets the order to undo a rule that you called right.
- **The change is harmless,** for example a new name of a function or a test in another file. There is no question, and you do nothing.

When scenarios of more than one document are in question, you get the questions one document at a time.

**After the pull request** the run does not stop. A finding about another rule is "disputed" on the work order page and waits for you, the
verdict is "has issues", and no round starts for it. Each document in question gets its question. The other findings (a removed test, a test that
fails, a rule that you kept) are "open": a round starts for them by itself, and you do nothing. What you do for another rule:

- **Keep the rule.** Press "Add a note" and write, for example, "Keep the $500 limit of IS-PAY-03". The round puts the rule back, and the finding closes.
- **The new rule is right.** Correct the document and ratify it. Then press "Merge", and "Merge" again when the page asks. If you merge with no
  correction, the next agent reads the old rule.
- An answer on the document alone starts no round. Each later round gives it to the coding agent while the text of the scenario is the same, and the
  next check reads it.
- The question stays open until you close it, also when the finding is closed. An open question stops only the next ratification of its
  document. It does not stop a run.

**When the check gives no answer.** Before the pull request the run fails with "The check of the earlier tests gave no answer: ...": press "Start again".
After it, the round fails and pushes nothing. An old test that runs longer than 10 minutes is stopped, and the separate agent
decides.

**Known limits.**

- Meridian does not check tests that people wrote, a change of a shared helper when the test file stays the same, or a commit that you push.
- One test for each scenario is known: the last one in the newest report. A second test of the same scenario is not guarded.
- Rust can have tests in the product file. The old file would bring the old code back, so the old test does not run: the separate agent decides.
- The old test decides first. A change that the old test does not find gets no separate agent and no question. Example: the old test checks that
  $900 is refused. The new limit is $700: $900 is still refused, so the result is `held`. The same is true when the change only adds a test with another rule.
- A command that runs no test and exits 0 passes, for the old test and for the test that the separate agent named. `held` can also be wrong when the title of a test is only its value (`it.each(['/refunds'])('%s')`).
- Two runs of one wave that change the same test file: a test that the first run brought to the base branch counts as an earlier test for the second run only
  after a merge of the base branch into its pull request. Before that, Meridian does not check it and says nothing about it.
- The shown reason of the coder can be an older one, when a failed fix round left its commits. After the pull request, the agent can have to
  give a reason for an edit that you pushed.
- One answer can be about two scenarios. The coding agent reads it while the text of one of them is still in force, also when you corrected the other one.
- When another agent works on the document at that moment, it takes no question. Before the pull request the run fails: press "Start again".
  After it, the finding says "Meridian did not raise the question", and the next check asks again.
- Meridian stops at a bad moment (low). Between the question and the stop of the run: you can get the question two times. Between the push and
  the finding: the finding and the question come only with the next new commit.
- A finding that comes in the last round after the pull request gets no automatic round. Add a note.

### Problems outside the task (MERIDIAN-296)

After you pull this change, restart `meridian serve`. The start applies migration 0062. The design is in
`docs/components/outside-problems.md`.

An agent can see a real defect in code that its task does not change. Example: the task adds a discount to an order, and
the function next to it rounds each line before the sum. No agent corrects such a defect. It is in a list on the work order
page, and you decide.

**What is in the list.**

- What the coding agent reports, and the test agent of an integration run, in the first session of a run (also after
  "Start again"). A fix round reports nothing. A run keeps at most three of these.
- The Pre-existing findings of the reviewers.
- The results of the gate that were also at the base.

A defect in code that the change calls or exposes is not in this list: it is part of the task. When the reviewer before
the pull request sees that a reported defect is of this kind, it raises it with its real severity, and a fix round gets it.
The problem is then not in the list.

Code corrects a wrong line number when exactly one line of the file has the quoted text. It removes a report of the agent when
its file or quote is wrong, when the number is wrong and more than one line has the text, when the change itself wrote the
line, or when the run or you already have the problem. The run does not fail for such an entry, and the page does not show it.

**The page.** The section "Problems outside this task (n)" is below "Findings". "n" counts the problems that wait for you.
Each row has the file and line, the defect, its effect, and "Seen by the coding agent", "the reviewer" or "the checks".
The problems do not count in the open findings or the verdict, and they block no merge. The pull request does not show them.

| Button | What it does |
|---|---|
| Make ticket | Makes a ticket in the issues link of the repo, else of the system. The row then shows the ticket number. A second press makes no second ticket |
| Drop | Moves the problem to "Dropped". No reason is necessary. A dropped problem there still has "Make ticket" |

Both buttons work in each state of the run, also after the merge. Your decision belongs to the problem (the repo, the file
and the text of the line), so the next work orders of the repo do not ask again. The audit trail records each press.

- **A ticket that fails.** The row shows the error line of the tracker, and the button stays on. Correct the cause and press
  again.
- **"Make ticket" is off.** The reason is below the list. Example: "Make ticket is off: no issues link for billing". Add
  the issues link of the repo or of the system.

**How to read the panel** "Problems outside the task" on the dashboard: many `dropped` for the source `coder` means that the
reports of the agent are noise.

### The limits

The shipped limits of the verb `code` are 60 minutes and 400 tool calls for the whole session.
`[agents]` limits in your file replace them. Set them for the type `coder`:

```toml
[agents.types.coder]
time_cap_seconds = 5400
tool_calls = 600
```

A run that reaches a limit fails, and the commits stay. The page shows one of these lines:

- "The session reached its time limit of 60 minutes."
- "The session reached its limit of 400 tool calls."
- "The session reached its token limit: <n> input tokens used, the cap is <n>." The limits
  `input_tokens` and `output_tokens` are not set by default. Set them in `[agents.types.coder]`
  to use them. The text for output tokens says "output tokens".
- `max_attempts` (3 by default) is the number of turns that the agent has to give a good
  report. After the last one the run fails with the last problem. Examples: "The session gave no
  report: <why>", or "The agent's report has a problem: <the first problem>".

### The states of a run

| State | What it means | What you do |
|---|---|---|
| waiting | All slots are full (`parallel`), or development is paused | Nothing. Resume, if it is paused |
| coding | The agent works. The page shows the tier, the profile, the minutes and the commits. Before the first session it shows "the check command runs on main first". The lines of an integration work order are in "Integration runs" | Nothing |
| coded | The agent gave its report and the commits are there. It waits for a slot for the review | Nothing |
| review | The reviewer reads the change. After the first fix round, the page shows the round | Nothing |
| fixing | The coder fixes the findings. The page shows the round, the tier, the minutes and the commits (of the whole run, not of the round). After the PR is open it shows "fixing - round n of 5 after the PR · <tier>". With nothing to fix, in a repo with no CI, it shows "fixing - the gate on the new head": this is no round | Nothing |
| gate | The check command, the red proof, the planted bugs and the scans run | Nothing |
| pr_review | Meridian's lenses review the PR (once for each PR). The page shows "PR review · <tier>" | Nothing |
| pr_decisions | A decision changed, or you asked for a check again, and Meridian checks the PR against the decisions. The page shows "Checking the decisions · <tier>" | Nothing |
| pr_brief | Meridian writes the review brief of the head that waits on you. The page shows "Writing the review brief · <tier>" | Nothing |
| pr_open | The pull request is open. The page shows its number as a link and the verdict: "checking" (it shows its first reason: "The PR review has not run yet", or "CI is running"), "passes" (ready to merge) or "has issues" (the first reason) | Open the work order page. Merge the PR, add a note, or close it (see "Merge, add a note or close") |
| merged | The PR is merged, from the work order page or on GitHub. The run records who merged it and when. The ticket is closed and the run folder is gone | Nothing. If the page says "The ticket was not closed", close it by hand |
| closed | The PR is closed without a merge, from the work order page or on GitHub. The run folder is gone and the ticket is open. Meridian does not start the work order again, and its wave is not complete | Close the ticket only when the work is merged in another PR. This completes the wave (the Plans page then shows "done outside Meridian") |
| stopped | The agent found a design gap, the change has another rule than an earlier scenario, or the work order left the plan | For a gap: answer the item (below). Then "Start again". For an earlier scenario, see "The tests of earlier scenarios". For a work order that left the plan: close its PR, when it has one |
| failed | An error, a limit, or a report that stayed wrong. The page shows one line, for example "The run stopped on an error: <text>" | Read the line. Fix the cause. "Start again". For a check command that is red before the coding, see "The check command before the coding" |
| interrupted | `meridian serve` stopped or started while the run went ("Meridian stopped") | "Start again" |

- **Start again** (stopped, failed or interrupted). The run waits for a slot again. It uses the
  same clone and branch, so the commits stay. A run that had no session yet has no commits: its clone
  goes to the new head of the base branch. Meridian writes the brief again from the current record.
  "Start again" is off in these cases:
  - development is paused;
  - the queue is out of date;
  - an earlier wave is not complete (a work order that you build by hand does not count);
  - the work order is done;
  - the design gap, or the question about an earlier scenario, has an item that is still open;
  - the document of that scenario has a correction that is not ratified ("Ratify <document> first");
  - the run has a PR ("The run has an open PR"). A run with a PR is never `failed` or
    `interrupted`: see "The loop after the PR".
- **Pause development** and **Resume development**. A pause starts no new run of the TDD. A run
  that goes goes on, and the waiting runs stay waiting.
- **A design gap.** The agent stops with `design_gap` when the gap touches another component, a
  contract or a failure path, or when it cannot do the work order and also obey a decision in force
  (the question then names the decision, with the text of its rule). The run is `stopped`, with "Waiting on the
  low-level TDD: <question>". For an integration run, read "TDD" for "low-level TDD" here. Meridian raises one blocking question on the low-level TDD. The page links to
  it. Answer it there. When the item is closed, "Start again" turns on. The new brief has the
  question and your answer. If you close the item with no text, the agent reads "The low-level
  TDD has the answer."
- **The work order left the plan.** A poll stops a waiting, coded, failed or interrupted run
  with "The work order left the plan". A run that codes keeps its plan.
- **Restart.** At `meridian serve` start (and at its stop) each `coding` run becomes
  `interrupted`. A run is never `coding` with no task of Meridian behind it: the task prepares the clone,
  runs the check command on the base commit, then drives the agent.
- **One serve for each database.** A second `meridian serve` on the same database (and schema)
  stops at its start with "Another meridian serve uses this database: development does not start
  here." It changes no run. Stop the first serve before you start a new one.

### The PR and its verdict (MERIDIAN-155)

While the PR is open, each poll (every 60 s) reads the PR, its CI runs and its commit statuses.
You merge it, or you send it back to the agent: see "Merge, add a note or close" below.

- **What you see on the PR.** The commit status `meridian/review` on the head: `pending` "CI
  is running", `success` "Passes: ready to merge", or `failure` with the first reason. Its link
  opens the Plans page. And one comment of Meridian, which starts with
  `<!-- meridian-verdict -->`. It has the verdict and the short head SHA, the reasons, the
  counts of the findings, and the link to Meridian. Meridian edits this one comment when the
  verdict changes. If you delete it, Meridian posts a new one.
- **The verdict.** "checking" while the PR review has not run, while CI runs, or while GitHub has not
  computed whether the PR can merge. A PR with a conflict does not wait for CI, because GitHub runs
  no `pull_request` workflow then: once the PR review has run, it has issues at once. "passes" when
  all of these hold: the PR review ran on the PR, CI is green (for a repo with no CI: the gate ran
  on the head and no check command failed), no Important finding is open, disputed or
  dispute_rejected, each proof
  scenario of the work order has its test file at the head, and the PR can merge. Else "has issues", with each reason. A failed PR review gives "has issues" once CI ends, with
  "The PR review failed: <reason>" first. For
  example: "CI failed on the head: test", or "1 Important finding is not closed". A finding against a
  promoted decision has its own reason: "The change does not obey 1 decision".
- **A decision changes while the PR is open.** The next poll sees it. You discard the decision, or it
  does not apply to the work order now (for example, it is now "design only"): the finding is `fixed`. Another change (for example, a new
  decision replaces it): Meridian checks the PR against the new state one time. When the PR obeys it,
  the finding is `fixed`. A check that gives no answer is not started again for the same state: ask for
  it with "check again" (`POST .../decisions/check`). A check that answers `not_checked` for a decision
  (for example, its quote is not in the file two times) also counts as no answer. The page says why.
  This is the same for the check of the PR review and of a fix round, when it leaves an open finding with
  no answer. After a fix round, Meridian runs that check one more time itself.
- **Red CI.** Each failed job is an Important finding, with the job's link and the last 80
  lines of its log. A failed commit status of another tool is also a finding. When CI is green
  again, the findings are fixed, also the ones that the agent disputed. Example: a job failed
  because a server was down. Run the job again on GitHub. When it passes, you do nothing more.
- **A branch that is behind or in conflict.** Meridian merges the base branch into the branch
  in the run's clone and pushes the merge commit. It never rebases and never force-pushes. A
  conflict is an Important finding that names the files. The coding agent fixes it (see "The
  loop after the PR").
- **A push from outside.** When you push to the branch, Meridian records it and brings its
  clone up to that head when it can (a fast-forward).
- **Merged or closed on GitHub.** The next poll sees it, and the same steps run as after a press
  on the page (see "After a merge or a close"). This also holds for a merge while `meridian serve`
  was stopped: the first poll after the start sees it.
- **The work order left the plan.** The run stops, and Meridian adds a comment to the PR:
  "Meridian stopped this run: the work order left the plan. Close this PR." Close it on the work
  order page or on GitHub. After a rebuild the queue has no link to the page: open
  `/projects/<id>/plans/work/<WO>`. Until the PR ends, Meridian reads it only to see its end.
- The token needs the permissions in "`[[trackers]]`" ("The token of a coding run's repo").

### Merge, add a note or close (MERIDIAN-178)

Open the work order page: press the work order id in the queue of the Plans page. While the PR is
open, the page has the buttons "Merge", "Add a note" and "Close the PR". A button that is off shows
its reason.

**Which one?**

- The PR is right: "Merge".
- The PR is not right: "Add a note". The agent fixes the same PR.
- You do not want the PR, for example because another PR does the work: "Close the PR".

**Merge.**

- With the verdict "passes", one press merges. Meridian merges with a squash, so the repo must allow
  squash merges on GitHub.
- With "has issues", the page asks first. Example: "Merge with 2 open Important findings?". When you
  press "Merge" there, you overrule these issues. The findings become "overruled", and the audit
  trail of the page keeps your press with the issues.
- You can overrule open findings, a missing test and a failed PR review. You cannot overrule red CI or
  a conflict: "Merge" is off until they are fixed. You also cannot overrule a change that does not obey
  a decision: "Merge" is off until each finding against a decision is closed. You close one in one of
  three ways: send it back to the agent (it may not dispute it again), change the decision, or defer it
  with a reason of at most 1000 characters. A deferral is for this one difference. Later reviews of the
  repo do not report it, until you close the deferral. The next check after that reports it as a new
  finding, also in the same run. While the agent still has a round for a finding, you cannot send it
  back or defer it: "The agent works on the findings first."
- In a repo with no CI, the gate must run on the head first. "Merge" is off until then. A check command
  that failed counts as red CI: you cannot overrule it, and the page shows "Fix the checks" when the
  agent did not fix it. This holds for the repo's check command and for the checks of the plan. When
  the check itself is wrong, add a note, merge on GitHub, or close the PR.
- The other problems that the gate finds (a secret, a dependency with a known risk, a semgrep rule)
  are findings, so you can overrule them. Read them before you merge.
- Meridian merges only the head that the page showed. It reads the PR again first. When the head is a
  different one, nothing merges and the page says "The PR changed after you opened this page. Read
  it again." Example: the agent pushed a fix, or Meridian merged the base into the branch.
- When GitHub refuses the merge (for example, a branch rule asks for an approval), the page shows
  GitHub's own message. Nothing changes in Meridian.

**Add a note.**

- Write what must change, at most 4000 characters. Example: "Use the retry helper of the HTTP
  client. Do not write a new loop."
- The note is an Important finding with the source `owner`. The verdict becomes "has issues", and the
  agent gets a fix round in the same PR.
- You can also add a note while the agent works on the PR. The round starts after its present step.
- A note gives one round also after the cap of 5. The page then shows, for example, "after it 6 of 5".
- The re-review of the round closes the note when the change is there. When the agent disputes the
  note, the note waits for you: read its evidence, then merge or write a new note.

**Resolve the conflict, Fix the CI, Fix the checks.**

- The agent fixes a conflict and red CI without a press. When it did not (the rounds are used up, or
  it disputed the finding), the page shows one more button: "Resolve the conflict", "Fix the CI", or
  "Fix the checks" in a repo with no CI.
- One press gives one more round, also after the cap. You can press it again after that round. The
  agent gets the files in conflict, the log of the red job on the present head, or (in a repo with no
  CI) the open problems of the gate, also those from before the PR.
- You can also fix the branch yourself and push. Meridian takes the new head.

**Close the PR.**

- Write why, at most 1000 characters. Meridian puts the reason on the PR ("Closed in Meridian:
  <reason>") and on the ticket.
- The ticket stays open. **Close the ticket only when the work is merged in another PR.** The next
  wave waits for it. Example: you close the PR of WO-ORD-02 because PR #61 does the same work. Merge
  #61 first, then close the ticket of WO-ORD-02. The next wave can then start.
- Meridian does not start a closed work order again.

**After a merge or a close.** Meridian does these steps, in this order:

1. The ticket. After a merge it gets the comment "Merged in <PR url>" and is closed. A ticket that is
   closed already does not change. After a close it only gets a comment.
2. The run folder is deleted.
3. The run becomes `merged` or `closed`.
4. The next wave starts when this wave is complete, unless development is paused. An integration work
   order that you build by hand does not count: the next wave does not wait for it.

**When development is paused,** you can merge, close and add a note. A round that you asked for starts
after "Resume development".

**Known issues.**

- A closed PR of a work order with no ticket (low). Example: the repo and its system have no issues
  link, and you close the PR. There is no ticket to close, so nothing completes the wave. What you can
  do: give the repo or the system an issues link, then press "Make tickets" on the Plans page. The work
  order gets a ticket. Close it when the work is merged in another PR: the wave is then complete.
- A ticket that could not be updated (low). Example: Plane is down when you merge. The run is
  `merged`, but Meridian does not try the ticket again. The page says "The ticket was not closed:
  <error>. Close it by hand."
- A press that waits (low). Example: Meridian makes a first, slow clone of a repo, and a poll of a PR
  in the same repo waits for it. Your press waits too. Git stops after 10 minutes at most.
- A refused close (low). Example: GitHub takes the comment, then refuses the close. The page shows the
  refusal. The PR is still open and has the comment "Closed in Meridian: <reason>". Press again: the
  PR then gets a second comment.
- A second press of "Resolve the conflict" (low). Example: you force-push the branch, and then the base
  gets a conflict with it. The first round only brings Meridian's clone to your head. Press "Resolve
  the conflict" again when the page shows it.
- A round after the cap that fails (low). Example: the agent gives no answer in round 6, or GitHub
  cannot be reached at its push. Your note stays open, but no new round starts. The same holds for
  round 5, the last one under the cap. Add a new note, or press the "Fix …" or "Resolve …" button
  when the page shows one. A push that yours refuses is different: the note gets its next round.
- A press while development is paused. The page says, for example, "The agent fixes the CI first.", but
  no round starts. Press "Resume development" on the Plans page.
- A lost record of an overrule (low). Example: the network fails during the merge and also at the read
  after it. The page shows a refusal. When GitHub did merge, the next poll ends the run as `merged`,
  but the audit trail has no `merge` event and the findings are not `overruled`.
- A failed check that is not in the PR (low, only a repo with no CI). Example: the agent's commit of
  round 5 breaks the check command, and then the push fails. The PR does not have that commit, but
  the page says "The check command failed". Press "Fix the checks": a green check closes the finding.

### The loop after the PR (MERIDIAN-173)

When the verdict is `has_issues` on the head and an Important finding of stage `pr` is open (red
CI, a conflict, a weakened check, a gate finding), the coding agent fixes it. You do nothing.

- **A round.** The run takes a free slot before runs that are `coded` or `waiting`, and its state
  is `fixing`. Meridian resets the clone to the PR head. For a conflict it starts a merge of
  the base and keeps it open, and the agent finishes it. The agent fixes each finding, or
  disputes it with a reason. A merge that the agent leaves unfinished is aborted, and the
  conflict stays open. Meridian then scans the run's own change for weakened checks, and runs a
  scoped re-review. The re-review reads the round's commits, or the run's own change after the
  merge base when the round holds a base merge. On a repo with no CI, the round also runs the
  gate on the new head. Then it pushes (never forced) and sets the run back to
  `pr_open`. The next poll gives the new head its verdict.
- **The weakened-check scan** raises only what a round adds. Your own commits on the PR and
  the commits of the base are not raised.
- **Your push before the round.** When you push to the PR after the verdict and before the
  round, the round gives its count back and waits for the next poll.
- **The cap.** 5 rounds after the PR, counted apart from the rounds before it. Rounds 1 and 2
  resume the coding session. Rounds 3 to 5 start a new session one tier above the tier that the
  run had when the PR opened. A round whose answers are all disputes does not count. After the
  cap, open findings wait for you at the merge: read them on the work order page and decide. A note
  or "Fix the CI" gives one more round (see "Merge, add a note or close").
- **A repo with no CI.** A head with no gate gets a gate pass only: no session, not a round.
  It runs only when no Important finding of stage `pr` is open.
  A gate-only pass that fails is tried once per head.
- **A round that fails.** The run goes back to `pr_open` with a `failed` event and its reason.
  A failed round counts.
- **A round that pushes nothing and does not fail.** The run only goes back to `pr_open`, with
  no `failed` event.
- After both, the verdict is cleared and the run waits for the next poll's verdict.
- **A fix that is not in the PR.** A finding or a note becomes `fixed` only when the round's commits are
  in the PR. Example: you push during the round, so Meridian's push is refused. The note stays open and
  gets a new round, also when the refused round was the last one under the cap or after it.
- **Disputes.** A finding that code raised (`ci`, `conflict`, `weakened-check`, `gate:*`) that
  the agent disputes becomes `disputed` and waits for you. No reviewer answers it, except a dispute of
  `gate:red-proof` (see "The red proof") or `gate:planted-bug` (see "The planted bugs"). The same holds for your own note (`owner`).
  A changed rule of an earlier scenario (`earlier-test`) waits for you from its start: see "The tests of earlier scenarios".
- **Restart.** A `fixing` run with a PR goes back to `pr_open` when `meridian serve` starts or
  stops. A round after the cap that a restart ended starts again, and so does round 5 with a note of
  yours. A `fixing` run without a PR becomes
  `interrupted`, as before.

### The PR review (MERIDIAN-174)

Meridian reviews each PR once, before the first fix round. You do nothing.

- **What you see.** The run takes a free slot before any fix round, `coded` run or `waiting` run.
  Its tag is `PR review · <tier>`. When the review ends, the run goes back to `pr_open`. Until
  then the verdict is `checking`, with the reason "The PR review has not run yet", and the
  commit status `meridian/review` is `pending` with the same text.
- **How it works.** Code picks the lenses. `correctness` and `spec` always run. `security`,
  `data` and `concurrency` run when the changed files, the changed lines or the work order
  items match their patterns. The lenses run at the same time and use one slot; their commands run one
  after the other (see "Findings proven by a run"). Each lens reads
  the PR title, the PR body and the PR comments as data. Meridian's own verdict comment is left
  out. Code checks each finding (path, line and quote). It corrects a wrong line number when
  exactly one line of the file has the quote; else it drops the finding. Then one verifier keeps or drops each
  finding, sets its severity and groups duplicates.
- **The findings.** They have the stage `pr` and the source `reviewer:<lens>`. Only an
  Important finding starts a fix round, and it counts in the verdict. A Nit is only recorded. A
  Pre-existing finding is a risk that was in the code before the PR. It is recorded, never
  starts a round and never counts in the verdict. The PR does not show it. You see it on the work
  order page: see "Problems outside the task".
- **A dispute.** When the agent disputes a lens finding, the same lens answers it, once, at the
  head of the round.
- **A failed review.** When a lens, the check against the decisions or the verifier fails, Meridian
  stores no lens finding. It writes
  a `failed` event on the head, and the run goes back to `pr_open`. The verdict reason is "The
  PR review failed: <reason>", first in the list. Meridian tries the review again only on a new
  head. When the check against the decisions failed, or a lens failed before it ended, "check again"
  runs that check on the same head; the lenses do not run again. While CI runs, the verdict is still `checking`. After CI, it is `has_issues`, and a fix
  round for red CI can still start. A new head can come from your push or from a fix round.
- **Your pushes.** Your pushes do not start a new review. The review runs once for each PR. Each
  fix round checks the open lens findings in its own re-review, and marks an addressed finding
  `fixed`. It does not check Pre-existing findings. No fix round gets them.
- **Restart.** A `pr_review`, `pr_decisions` or `pr_brief` run goes back to `pr_open` when `meridian serve`
  starts. It has no `failed` event, so the review (or the decision check, or the brief) runs again on the
  same head.
- **A PR from before this change.** A `pr_open` run that has no review gets one on its head.
- **The review brief.** A failed brief is not tried again on that head. A new head gets a new brief.
  At the first `meridian serve` start after the brief change, each `pr_open` run with a `passes` or
  `has_issues` verdict on its head gets one reviewer turn for its brief (it holds a slot).
- **The work order page.** `/projects/<id>/plans/work/<WO>` shows one work order: the run, the
  review brief, the walk and the findings, and the buttons of "Merge, add a note or close". The work
  order id in the Plans page's queue links to it. The page reads again every 60 s until the run is
  `merged` or `closed`. When the work order changed in the plan after the run started, it says, for
  example, "The work order changed (plan revision 4)."
- **Known issues.**
  - You push while the review runs (low). The findings name the old head. The next fix round
    resets to the new head, and its re-review checks each open finding there.
  - A review failed on a head that nothing changes (low). The verdict says "The PR review
    failed" until a new head comes. Push a commit, or decide at the merge.
  - A risk that no pattern sees. `correctness` always runs. Tell us of the miss: it becomes a
    new pattern and a test.
  - A serve stop after the findings are stored and before the review is marked done (low). The
    review runs again, and the findings are stored twice. The page shows both; a fix round
    handles each one.
  - A PR with more than 100 comments. Meridian reads only the first 100.

### The live test of the verdict

The tests of the verdict use a fake GitHub. The test against the real GitHub API is
`packages/meridian-core/tests/live/test_pr_verdict_live.py`; the owner runs it. It needs a
private test repo with one workflow on `pull_request` that fails when a file `FAIL` is at the
repo root, and passes otherwise. The repo must allow squash merges, and it must have no branch rule
that blocks a merge by the token (for example, a required approval). The test needs a fine-grained
token on that repo with the permissions above. It calls no model and needs no
`MERIDIAN_RUN_AGENT_LIVE`. Without the two variables it is skipped, so CI never runs it. With only
one of the two set, the test fails (it is not skipped).

```
MERIDIAN_TEST_DSN=postgresql://localhost/meridian_test \
MERIDIAN_LIVE_GITHUB_REPO=<owner>/<test repo> \
MERIDIAN_LIVE_GITHUB_TOKEN="$(cat <token file>)" \
  uv run pytest packages/meridian-core/tests/live/test_pr_verdict_live.py -q
```

It writes its branches through the REST API (no git, no SSH) and opens two PRs:

- **PR A** (`meridian-live-<time>-a`) has two harmless commits. The test polls until the verdict is
  "passes", and checks the status `meridian/review` and the one comment. A merge at the first commit
  must be refused, because the head moved. Then the test merges the PR at its head. It calls the GitHub
  adapter (`merge_pull`) directly, not the "Merge" press. The next polls must end the run as `merged`.
  So each run of the test adds two small files to the default branch of the test repo.
- **PR B** (`meridian-live-<time>-b`) has one harmless commit, and passes. Then the test commits
  `FAIL` and polls until the verdict is "has issues", with a CI finding that has a log tail and the
  same comment, edited. The test closes the PR with the adapter (`close_pull`), and the next polls must
  end the run as `closed`. PR B never merges.

At the end the test deletes both branches. Each verdict waits at most 10 minutes.

`test_whole_flow_live.py` uses the same repo and token, and takes one work order from the start of its
wave to "Merge". It calls the models, so it also needs `MERIDIAN_RUN_AGENT_LIVE=1`, and it pushes over
SSH, so the key of the machine must have write access to the test repo. The PR goes to a base branch
`meridian-flow-<time>`, which the test makes and deletes; the default branch does not change.

### Where the clones are

```
<work_dir>/repos/<repo name>-<first 8 of the repo id>.git   one bare clone for each repo
<work_dir>/runs/<run id>/repo/       the clone of the run, on the branch of the run
<work_dir>/runs/<run id>/brief.md    what the agent builds from
<work_dir>/runs/<run id>/report.md   the agent's report of the run
<work_dir>/runs/<run id>/record/     the full low-level TDD, TDD, FRD and PRD, as Markdown
<work_dir>/runs/<run id>/cache/      the caches of uv, npm, Gradle, NuGet and XDG, the tools of uvx
                                     and the Maven local repository
```

- A start check has a clone too, `<work_dir>/runs/<id of the check>`. Meridian deletes it at the end of the check.
- The bare clone fetches only the base branch of the repo, from its URL. The run's clone is
  made from it with `--no-hardlinks`. So the agent never writes into a file that the bare clone
  shares.
- The folders stay after a restart. Meridian deletes `<work_dir>/runs/<run id>` when the run becomes
  `merged` or `closed` (MERIDIAN-172). The folder of a stopped, failed or interrupted run stays, for
  "Start again". The folder of a run that ended before this version stays too: delete it by hand.
- Change `work_dir` only when no run is stopped, failed or interrupted. Else move the folder
  `<work_dir>/runs/<run id>` to the new `work_dir` by hand. "Start again" makes a new clone in
  the new `work_dir`, and it does not use the commits in the old one.
- Clean by hand: delete `<work_dir>/runs/<run id>` only when the run is stopped, failed or
  interrupted. A "Start again" of that run then makes a new clone, so the commits of the agent are
  lost. Keep the folder of a run with an open PR: Meridian uses its clone at each poll. The bare
  clones can go at any time: the next run makes them again.
- Meridian names the git folder in each git command (`--git-dir`, `--work-tree`). It reads a
  clone only when the git config of the clone has only the keys that Meridian and `git clone`
  write.

### What the agent cannot do

With `local_services` on, the rules for files and for the network do not hold for Docker and for the programs on this machine: see
"Docker and local services in runs".

- Commands: `git push`, `merge`, `rebase`, `commit --amend`, `reset --hard`, `branch -d` or
  `-D`, `checkout` or `switch` to the base branch, `git config`, and `gh`. The agent reads the
  reason in the refusal. Each refusal of a Meridian rule, and each read that a deny rule
  refuses (`Bash: <command>` or `Read: <path>`), is an event of the run. A refusal of the
  operating system's sandbox inside the output of a command ("Operation not permitted") is not
  an event: that text can also come from a harmless command.
- Files: it writes only inside the run folder, and in a Swift or an Xcode repo on macOS also in a few places of the temp folder (see below).
  It cannot read `~/.config`, `~/.ssh`,
  `~/.claude`, `~/.codex`, `~/.aws`, `~/.docker`, `~/.npmrc`, `~/.pypirc`, `~/.netrc`,
  `~/.git-credentials`, `~/.zsh_history`, `~/.bash_history`, `~/.kube`, `~/.gnupg`,
  `~/.pgpass`, `~/.cargo/credentials.toml`, `~/.m2/settings.xml`, `~/.m2/settings-security.xml`,
  `~/.gradle/gradle.properties`, `~/.nuget/NuGet`, `~/.microsoft/usersecrets`, `~/Library/Keychains` (the
  passwords of macOS), the bare clones, or the folder of another run. It also cannot read Meridian's own secret files, wherever they
  are: the configuration file of `meridian serve`, each `token_file` and each `api_key_file`. When one of these is a link, the
  file that it leads to is refused too. A file that a `token_command` reads is not in this list: keep it in one of the
  folders above, or use `token_file`. A new file is refused from the next session or check. A dependency from a private git host
  over HTTPS does not install in a run when its password is in the keychain.
- Network: only the hosts of `allowed_domains`, and local ports in a Gradle repo, in a C# repo, for the
  commands of StrykerJS and Stryker.NET and, with `local_services` on, in each repo (see below). A C# repo also gets the certificate service of macOS (see below).
  Each check command has a temporary folder of its own below `/tmp/claude`, which Meridian deletes after it.
  Its environment holds `PATH`, `HOME`, `USER`, `LANG`, `LC_*`, `TERM`, `TZ` and `TMPDIR` of
  Meridian, the cache folders of the run, `GIT_TERMINAL_PROMPT=0`, `CLAUDE_ENV_FILE`,
  `GOFLAGS=-modcacherw`, the settings of .NET (`DOTNET_*`, `UseSharedCompilation=false`), `SSL_CERT_FILE` (that of `meridian serve`, else `/etc/ssl/cert.pem` when it
  exists), and no token.
- The tests of an app run outside the sandbox when you permit it. No rule of this part holds for them: see "The tests of iPhone and Mac
  apps".
- Programs of Meridian (macOS): `command-env.sh`, which the agent's shell reads before each command, puts Meridian's `xcodebuild` and
  `meridian-app-test` first in `PATH`, and sets `MERIDIAN_APP_BUILD` to `<run>/cache/app-build`, the folder of an app build.
- Java: the sandbox opens the network only through a proxy that it names in `HTTPS_PROXY`, with
  a new port and password in each session. Java does not read this variable. So before each
  command the agent's shell runs `command-env.sh` (`CLAUDE_ENV_FILE`). It writes the proxy into
  the run's `cache/gradle/gradle.properties` and `cache/m2-settings.xml`, and sets
  `MAVEN_ARGS` to `-s <that file> -Daether.connector.basic.threads=1` (Maven 3.9 or later). The second option makes Maven
  download one file at a time: Maven 3.9 gets a 407 from the proxy when it downloads more at one time. With `-T4` in the
  `.mvn/maven.config` of the repo, Maven 3.9.11 still gets the 407: use Maven 3.10, which does not have this problem. It also adds `-Djava.io.tmpdir=<run>/cache/tmp` to
  `JAVA_TOOL_OPTIONS`: on macOS Java ignores `TMPDIR`, and the sandbox refuses the folder that it takes. A plain `./gradlew test` or `mvn test` then
  works.
- Local ports: Gradle opens a local socket for its file locks. So when the clone has `gradlew`,
  `build.gradle(.kts)` or `settings.gradle(.kts)` at its root, the sandbox lets a command listen
  on a local port. A C# repo gets the same, because `dotnet test` talks to its test process over a local port. On macOS this also lets the agent connect to every local port of the machine
  (live check, 2026-12-10), for example `meridian serve` or a browser's debug port. In every
  other repo only one command gets local ports: that of StrykerJS in the gate, because its processes talk to
  each other over one (see "The planted bugs"). Each other command gets none while `local_services` is off: a test that
  starts its own local server fails there.
- The certificate service (MERIDIAN-274): on macOS, .NET checks a certificate through the service `com.apple.trustd.agent`. The
  sandbox refuses it, and then NuGet stops with NU1301. So when the base commit of a repo has a `*.csproj` in any
  folder, the sandbox permits the service (`enableWeakerNetworkIsolation`). A program can send data out through this
  service, past `allowed_domains`. No other repo gets it, and a `*.csproj` that the agent commits does not count
  until it is in the base commit of a later run.
- The temp folder for Swift (MERIDIAN-278): on macOS, Swift saves its files through the temp folder of the account that runs
  `meridian serve` (`getconf DARWIN_USER_TEMP_DIR`). It ignores `TMPDIR`. So when the base commit of a repo has a `Package.swift`
  in any folder, and `swift_temp_folder` is on, a run can write these names there: `swbuild.tmp.*`, `TemporaryDirectory.*`,
  `dsymutil-*`, `swift-generated-sources`, `TemporaryItems` and `xcmutate-*.log` (the tool that plants bugs). For a repo with no `.xcodeproj`, all other names stay closed. This is important: the folder also
  holds `xcrun_db`, which tells macOS which program `git` and `clang` start, and the sockets of the sandbox. A write there could
  let a program leave the sandbox. Only commands in the sandbox can write there: the Write and Edit tools of the agent cannot. Other programs of the
  account can also keep temporary files in these places, and a Swift run can change those. Swift and Xcode are such programs:
  outside the sandbox they start small programs from `TemporaryDirectory.*`. So do not build Swift yourself while a run works on a
  repo that you do not trust (MERIDIAN-282), or switch `swift_temp_folder` off. A `Package.swift` that the agent commits does not count until it is in the base commit of a later run.
  A repo with an `.xcodeproj` in the base commit gets these names too, and the names of Xcode: `actool-*`, `ibtoold-*`,
  `Untitled-*.uicatalog*`, and names that are a UUID, also with `.storyboard` or `.xib`. All other names stay closed. Many programs use
  a UUID as the name of a temporary file, so an Xcode run can also change such files of other programs (MERIDIAN-282).
  `swift_temp_folder = false` stops all of this, and then no Swift package and no app builds in a run.

### Known limits

- On macOS `./mvnw` cannot download Maven in the sandbox: it takes the folder of `mktemp`, which the sandbox refuses. Run
  `./mvnw -v` one time in your own clone, with your own user. Then each run finds this Maven.
- "Start again" after a review re-reviews only the new commits, not the whole branch.
- A repo with submodules, or a tool that writes `core.hooksPath` into the clone (husky), makes
  the run fail. The page shows "The run stopped on an error: The git settings of the clone
  changed." Meridian does not read a clone whose git config has other keys. Build such a repo
  by hand.
- Meridian must not run with `CLAUDE_CONFIG_DIR` set. The agent does not get the variable, so
  its transcripts land in the clone. This is not supported.

## Session history, traces and logs

Meridian saves one row for each agent session in the table `agent_session`. This needs no set-up.
It can also send traces, metrics (MERIDIAN-253) and log lines to servers of your choice
(MERIDIAN-247).

### The settings

They are variables in the environment of `meridian serve`, not keys of `meridian.toml`. `serve`
reads them at its start only: **each change needs a new start of `serve`**. Export them in the
shell before `scripts/service.sh restart api`. A restart from a shell without them turns the
sending off.

| Variable | Meaning |
| --- | --- |
| `OTEL_EXPORTER_OTLP_ENDPOINT` | The address for all spans and metrics, and for the telemetry of the portal: Grafana Cloud, or any server that accepts OTLP over HTTP. `serve` adds `/v1/traces`, `/v1/metrics` and `/v1/logs` |
| `OTEL_EXPORTER_OTLP_HEADERS` | The headers for it, with its key: `name=value,name=value`. Each value is URL-encoded: `Basic%20<key>`, with no space |
| `MERIDIAN_OTEL_TEXT=1` | This address gets the text too. Default: no |
| `OTEL_LOGS_EXPORTER=otlp` | This address gets the log lines too. Default: no |
| `OTEL_METRICS_EXPORTER=none` | This address gets no metrics, and `serve` does not measure the machine. Default: it gets them |
| `LANGFUSE_BASE_URL` | The address of LangFuse, which gets the agent spans only: run, session, turn and tool. It gets no system span (see "What each address gets"). All three `LANGFUSE_*` variables are necessary |
| `LANGFUSE_PUBLIC_KEY` | The **project ID** of the LangFuse project (or its public key, when it has one) |
| `LANGFUSE_SECRET_KEY` | A secret key of the project |
| `MERIDIAN_LANGFUSE_TEXT=1` | LangFuse gets the text too. Default: no |
| `OTEL_SERVICE_NAME` | The name of the service on the spans and the lines. Default: `meridian` |
| `MERIDIAN_LOG_FORMAT` | `text` (default) or `json` |

**Warning: text and logs go to the servers of the address.** "Text" is the prompts, the answers,
the inputs and results of the tools, and the messages and stack traces of errors. With a text
switch on, prompts, documents and code go there. With the logs on, all log lines go there, also
with the text switch off: they can hold check messages, web queries, the URLs of requests with
their query, and stack traces. The span of a request has the query of its URL also with both off.
The span of a database query has the text of the SQL, with `%s` in place of each value, also with both
off. The two kinds of span of the portal (the page load and a fetch call) have the full URL, with
the id of the document.
With an address in the cloud, all this leaves your machine.

At its start `serve` writes one line that says what is on, with no address and no key. With no
address there is no line:

```
INFO:tradewind.adapters.telemetry_setup:telemetry: on: traces to OTLP, metrics to OTLP, log lines to OTLP, traces to LangFuse
```

When text goes to an address, a second line names the switches that are on. With no such line, no
text goes out as telemetry (the log lines can hold text, see the warning above):

```
INFO:meridian.adapters.cli.telemetry:text goes out: MERIDIAN_OTEL_TEXT, MERIDIAN_LANGFUSE_TEXT
```

Only the value `1` switches text on. For another value, for example `true`, `serve` writes
`MERIDIAN_OTEL_TEXT is not 1; only 1 switches it on`, and that text stays off.

At its start `serve` also removes the `OTEL_EXPORTER_OTLP_*` and `LANGFUSE_*` variables from its
environment, so the agents and their commands do not get the keys.

With no address, the rows and the log lines are written as normal, and `trace_id` is NULL. `serve`
also starts with a wrong setting. Look in the log for one of these:

- `telemetry: nothing goes to LangFuse, not set: ...` names the missing variables.
- `telemetry: no log line goes out: ...`: `OTEL_LOGS_EXPORTER` is `otlp`, but there is no OTLP
  address.
- `telemetry: the setup failed (<type>), the program runs without it`: nothing of
  `serve` itself goes out. The portal still sends its spans and events through `serve`.
- Lines of `opentelemetry.exporter.otlp...`, several for each batch that failed, for example with
  `401` for a wrong key. The runs go on, and those spans or lines are lost. A wrong address shows
  only here, when the first batch goes out, and not at the start. An address that stays dead writes
  about one line each second into `.run/api.log` (measured: 80 lines in 77 s with both addresses
  dead), about 25 MB in a day. So correct the address, or take out its variables and start `serve`
  again.
- `The machine is not measured: <type>`: the metrics `system.*` and `process.*` are missing. All else
  goes out.

An address that answers with a redirect loses everything of `serve` itself with **no line** (a batch
of the portal has a line), so write `https://` for a cloud address.

**Warning: a wrong setting can put a key in the local log.** The OTEL library writes a header of
`OTEL_EXPORTER_OTLP_HEADERS` with a wrong format, and an address that fails, as they are. So put no
key in an address. After a wrong header, do not share `.run/api.log`.

The stop of `serve` waits 2 seconds at most for what is not sent yet. The rest is lost, with no line.
Before that, it waits for a batch of the portal that is on its way, 3 seconds at most. So a stop with an
address that never answers takes about 6 seconds (measured: 5.7), and about 3 seconds with no such
batch or with an address that refuses. Agent runs that still work add their own time.

### Grafana Cloud and LangFuse

1. **Grafana Cloud.** Sign in to the Grafana Cloud Portal and select your stack. On the tile
   "OpenTelemetry" select **Configure**, and make a token. The page gives
   `OTEL_EXPORTER_OTLP_ENDPOINT` and `OTEL_EXPORTER_OTLP_HEADERS`. Use the address of your own
   stack; it is different for each region. Write `Basic%20` in the header, not `Basic ` with a
   space.
   ([Grafana's page](https://grafana.com/docs/grafana-cloud/send-data/otlp/send-data-otlp/))
2. **LangFuse.** Make an API key in the settings of your project: the permission "Application" is
   enough. The key is `LANGFUSE_SECRET_KEY`. LangFuse gives only a secret key, so
   `LANGFUSE_PUBLIC_KEY` is the project ID: it is in the address of the project page,
   `https://cloud.langfuse.com/project/<project ID>`. The address is that of your
   region ([LangFuse's page](https://langfuse.com/integrations/native/opentelemetry)):

   | Region | `LANGFUSE_BASE_URL` |
   | --- | --- |
   | EU | `https://cloud.langfuse.com` |
   | US | `https://us.cloud.langfuse.com` |
   | Japan | `https://jp.cloud.langfuse.com` |
   | HIPAA | `https://hipaa.cloud.langfuse.com` |

   Meridian signs in with Basic and both keys, also where the page of LangFuse shows Bearer.
   For an own LangFuse, give its address. It must be v3.22.0 or later.
3. Start `serve` again and read its `telemetry: on:` line.

Each address is optional. Both get the same trace id, so to go from one to the other, search for
the trace id. The id is also in `agent_session.trace_id` and in the log lines. In LangFuse, the
session is the PRD: it has the traces of all runs below that PRD.

Each start check is one trace too, "start check". One trace is one run on a document, or one pass of a coding run (the coding, the review loop, a PR
review, a fix of the PR). The passes of one coding run have the same `meridian.run.id`.

### What each address gets

The OTLP address (for example Grafana Cloud) gets all the spans. LangFuse gets the agent spans only.

| Span | Name | OTLP address | LangFuse |
| --- | --- | --- | --- |
| A run, a session, a turn, a tool call | `run: <step> <type>`, `session`, `turn`, tool name | Yes | Yes |
| A request to the API | The method and the route, for example `GET /documents/{document_id}` | Yes | No |
| A database query | The operation: `SELECT`, `INSERT`, `UPDATE` | Yes | No |
| A call to GitHub or Plane | The method, for example `GET`. `url.full` has the host only | Yes | No |
| A document that a request or a run loads | `load document: <type>` | Yes | No |
| A poll of the open pull requests and the queues of development | `development poll`. It is a trace of its own, each minute, also when development is not set up. Its queries and calls are its children | Yes | No |
| The portal: a load or a reload of the page in the browser (not a link inside the portal) | `documentLoad`. `url.full` is the full address of the page, with the id of the document | Yes | No |
| The portal: a `fetch` call to the API | The method: `GET`, `POST`, `PUT` or `DELETE`. `url.full` is the full URL | Yes | No |

The API makes no span for `/telemetry` and for a preflight (`OPTIONS`).

The portal sends its spans and its page-load events to the API, and the API passes them on to the
OTLP address with the key of `serve`. The browser never has the key. This works with
`OTEL_EXPORTER_OTLP_ENDPOINT` set, and it needs no other setting. With no address, the portal
sends nothing. The relay sends the page-load events also when `OTEL_LOGS_EXPORTER` is not set, and it
does not look at `MERIDIAN_OTEL_TEXT`.

Each time that the address does not take a batch of the portal, the log has one warning, with the host
of the address and the reason: the type of the error, `a redirect` or the status. It has no key and no
part of the batch. Example:

```
WARNING:meridian.adapters.cli.portal_relay:The system address 127.0.0.1 took no batch: status 401
```

After a 429, 502, 503 or 504 the browser sends the batch again, for some seconds, so one batch can
give several lines. `serve` answers 502 when it cannot reach the address or gets a redirect. After the
last try, or at once after another status, the batch is lost.

**One trace from the portal to the database.** The portal sends `traceparent` with each call to the
API. The span of the request is a child of the span of the portal, and the queries are its children.
Open a slow request in Grafana, and its queries are in the same trace.

**From a slow query to its run, and back.**

1. In Grafana, open the slow query span. It is on the trace of a request or of a run.
2. A span in a run has `meridian.run.id`. Copy it. A query in a request has none.
3. A request that starts a run has `meridian.run.id` on its span. A request that starts a wave of
   runs has `meridian.run.ids`, a list. The trace of a run is a new trace: its run span has a
   link to the span of the request.
4. To go back from a run to its request, open the link of the run span. To find the spans of a run, search
   the traces: `{ span.meridian.run.id = "<run id>" }`.

**The log lines of a run.** In Grafana Cloud, in Explore with Loki, use:

```
{service_name="meridian"} | run_id="<run id>"
```

`run_id` is structured metadata of the line, not text of the line. This query shows all lines of the
run. A text search for the id finds only the lines that name the id.

### Metrics

With the OTLP address set, `serve` sends these metrics to it, once a minute and at its stop.
LangFuse gets none. The names are those of OpenTelemetry; those with `meridian` are our own, because no
standard name exists. In Grafana Cloud the names have `_` in place
of `.`, and a unit suffix: `http.server.request.duration` is `http_server_request_duration_seconds_count`
(and `_sum`, `_bucket`). A counter ends with `_total`: `meridian.planted_bugs` is `meridian_planted_bugs_total`.

| Metric | Question | Attributes |
| --- | --- | --- |
| `http.server.request.duration` | How many requests, how slow, how many fail? | `http.route` (the pattern, for example `/documents/{document_id}`), `http.request.method`, `http.response.status_code`, `error.type` |
| `db.client.operation.duration` | How many database queries, how slow, how many fail? | `db.system.name` (`postgresql`), `db.operation.name` (`SELECT`, `INSERT`, ...), `error.type` (only when the query fails: the type of the error) |
| `db.client.response.returned_rows` | How many rows do the queries return? | `db.system.name`, `db.operation.name` |
| `http.client.request.duration` | The same for the calls to GitHub and Plane | `http.request.method`, `server.address` (the host), `server.port` (only when it is not the port of the scheme), `http.response.status_code`, `error.type` |
| `gen_ai.invoke_agent.duration` with `gen_ai.operation.name` = `invoke_workflow` | The same for the runs | See the next table |
| `gen_ai.invoke_agent.duration` with `gen_ai.operation.name` = `invoke_agent` | The same for the turns of the agents | [Tradewind's runbook](https://github.com/ianynchen/Tradewind/blob/v0.25.0/docs/RUNBOOK.md#metrics) |
| `gen_ai.execute_tool.duration` | The same for the tool calls of the agents | Tradewind's runbook |
| `meridian.evaluation.score` | How good are your real reviews with each version of the review prompt, and the replays of an improvement with the current text and the new ones? (from 0 to 1) | See the table of a score |
| `meridian.planted_bugs` | How many planted bugs do the tests of a coding run catch? | `meridian.language`, `meridian.result` (`caught`, `not_caught`, `no_test`: no test runs the line) |
| `meridian.planted_bugs.steps` | In how many gates did the step that plants bugs end, and why not? | `meridian.language`, `meridian.result` (`done`, or the reason: `checks`, `baseline`, `no_tests`, `tool`, `report`, `time`, `runner`) |
| `meridian.planted_bugs.duration` | How long does the step take? A step that failing checks stop before its start has none | `meridian.language` |
| `meridian.earlier_tests` | What did the checks of the tests of earlier scenarios find? Each check counts each test again: one changed test in three checks counts 3 times | `meridian.result` (`held`, `fails`, `proves`, `other_rule`, `no_test`; `no_answer`: the check failed) |
| `meridian.start_checks` | How many start checks are green and how many are red? | `meridian.result` (`passed`, `red`) |
| `meridian.start_checks.duration` | How long does a start check take? | None |
| `meridian.examples` | What became of the surprising examples of the FRD reviews? | `meridian.result` (`raised`, `correct`, `changed`, `not_useful`, `withdrawn`) |
| `meridian.outside_problems` | How many defects outside a task did the runs keep, and what did you do with them? | `meridian.result` (`reported`, `ticket`, `dropped`), `meridian.source` (`coder`, `reviewer`, `gate`) |
| `meridian.prompt.info` (always 1) | Which version of each prompt is in use? | `gen_ai.prompt.name` (the file without `.md`), `meridian.prompt.version`, `meridian.prompt.hash` |
| `system.cpu.utilization` | Is the processor of the machine at its limit? | `state`: `idle`, `user`, `system`; `cpu`: the number of the core |
| `system.memory.usage` (bytes), `system.memory.utilization` (a part of 1) | Is the memory of the machine at its limit? | `state`: `used`, `free` |
| `process.cpu.utilization` | How much of the whole machine does `serve` itself use? | None |
| `process.memory.usage` (bytes) | How much memory does `serve` itself use? | None |

FastAPI also sends `http.server.active_requests`, the requests that are open now.

A call to GitHub or Plane that gets no answer is counted in `http.client.request.duration` too. It
has `error.type`, for example `ConnectError` or `ReadTimeout`, and has no `http.response.status_code`.
Its span has the same `error.type`. The calls that fail are the measurements with `error.type`.

A run is one run on a document, one pass of a coding run, one improvement of a prompt, or one replay of
an improvement, as for the traces:

| Attribute of a run | Value |
| --- | --- |
| `gen_ai.agent.name` | The step, for example `describe`, `review`, `coding`, `pr_review`, `improve`, `replay` |
| `meridian.run.kind` | `document`, `development`, `improvement` or `replay` (a review of a copy of a saved document with a text that an improvement tries; it changes no document of yours) |
| `meridian.run.state` | Document: `succeeded`, `failed`. Development: `coded`, `pr_open`, `stopped` (the agent found a design gap), `failed`. Improvement: `ended`, `failed`, `stopped` (a person or the stop of Meridian ended it). Replay: `succeeded`, also when the checks refused the answer of the review, because that is a result with the score 0. Not there when the pass ended with no outcome of its own |
| `error.type` | Only on a run that failed: `_OTHER`, or the type of an exception that ended it |

Each replay with a score is one measurement of `meridian.evaluation.score`; a replay that failed has none.
Each full review of your documents is one too, when the appraiser has judged it. A narrow review is not
measured, nor a review whose sessions do not say the version of each file of the prompt. A correction of the
owner does not change a measurement. The score of a real review has no part for known defects, so compare
it only with that of other real reviews:

| Attribute of a score | Value |
| --- | --- |
| `gen_ai.evaluation.name` | `review` |
| `meridian.improvement.step` | A replay: `learn` (all rounds), `repeat` or `final`. A real review: `real` |
| `meridian.improvement.text` | `current`: the text at the start of the improvement. `new`: each other one. A real review: the version of its prompt, for example `v12` |
| `meridian.improvement.case` | A replay: the name of its document, for example `import-tdd`; a document of yours is `real-tdd` (check) or `real-learning-tdd` (learning), with no title. A real review: the type of the document, for example `prd` |

Each duration is a histogram in seconds: it gives how many, how slow, and how many failed. **The
count of the errors is the count of the measurements that have `error.type`.**

- **The load of the agents is in `system.*`, not in `process.*`.** The agents and their builds are
  other processes. Example: `system.cpu.utilization` shows a machine that is 95% busy, and
  `process.cpu.utilization` is 2%: the agents or their builds use the processor, not Meridian. No
  metric shows which agent it is. Other programs on the machine are in `system.*` too.
- **The processor has one series for each core.** For the load of the machine, take 1 minus the
  average of `state` = `idle` over all values of `cpu`.
- **Little free memory is normal.** The operating system uses memory as a cache, and that part is
  not in `free`. Look at `used`.
- **A run with no `meridian.run.state` is not an error.** It is a step on an open pull request that
  ended well, a run that another act ended (for example, its work order left the plan), or a run that
  the stop of Meridian cancelled. A run that a crash of Meridian ended is not counted.
- **An improvement is one trace, and each of its replays is one.** The traces are `improve: review` and
  `replay: <case>`. The trace of a replay has the review, the appraiser and the match; the trace of the
  improvement has the sessions that write new texts. All have `meridian.improvement.id`, which is also
  the session id in LangFuse. The span of a replay has its case, its step and its result in numbers
  (`meridian.review.score`, `.useful`, `.bad`, `.not_asked`, `.defects_found`). The span of the
  improvement has `meridian.improvement.outcome`, `.fewer_bad` and `.p_value`.
- **A decision of the owner on a text of the review prompt** (approve, refuse, "use this version") is an
  event `meridian.prompt.decision` on the span of its request, and a log line. It has
  `meridian.improvement.decision` (`approved`, `refused`, `chosen`) and `meridian.prompt.version`, the
  version in use after it. The reason of a refusal is only in the database.
- **A replay is one measurement, for all of it:** the copy of the documents, the review, the appraiser and
  the match. An error in each of these is an error of the replay. The review in it is not counted again.
- **The turns and the tool calls of an improvement are in those of all agents.** The metrics of Tradewind
  have no kind of run.
- **From a number to its cause.** The histograms carry the trace id of examples. Open the trace, and
  search for its id in the log lines. The id of a run or of a document is on the trace only, never on
  a metric.

### The dashboard

[`grafana/meridian.json`](../grafana/meridian.json) is a standard Grafana dashboard. It shows the
successes, the errors and the 95% time of each area, and leads to the trace and its log lines. It has no
alerts.

**Import it.** The names are those of Grafana 13.

1. In Grafana, open **Dashboards**, then **New**, then **Import dashboard**.
2. Give it the file `grafana/meridian.json`, and click **Import**.
3. At the top of the page, look at the data sources. In Grafana Cloud the page selects those of your stack:
   **Metrics** ends with `-prom`, **Traces** with `-traces`, **Logs** with `-logs`. In a Grafana with several
   of a kind, select yours.
4. Make a bookmark of the page. The address holds your data sources and the time range.

**After a change of the file,** import it again and click **Import (Overwrite)**. Changes that you made in
Grafana are then lost. To keep one, export the dashboard as JSON and put it in the file.

**From an error to its cause.** Open the row of the area. Its lists have the failed runs, tool calls,
requests and queries. Click the start time of a line. The trace and its log lines are then in the row
**One trace**, at the end of the page. With no trace id, the panel of the trace has a red mark; that is no
error. The log lines need `OTEL_LOGS_EXPORTER=otlp`.

**How to read the numbers**

- An error is a measurement with `error.type`. All others are successes, a 4xx answer of the API too; the
  row "Requests to the API" shows those in orange. A 4xx answer *from* GitHub or Plane is an error.
- Do not use `increase()` or `rate()` in a new panel. Each start of `serve` makes new counters, and a new
  counter has no 0 before its first value, so these functions miss the first minute after a start: an
  error there shows as 0. Copy the query of a panel, which counts from the start of the counter.
- The panels with "Runs" have the runs on your documents and the coding runs only. An improvement and its
  replays are in the row "Improvements of the prompts".
- "Evolution score" has one line for each step and text, and a point covers 10 minutes or more. In the lines
  of the replays each document counts the same. Compare only lines of the same step (`final: current`
  with `final: new`): the final check has more documents than the learning.
- The `real` lines of "Evolution score" are the reviews of your documents: one line for each version of the
  review prompt, for example `real: v12`. Each document type counts the same. A real review that failed has no
  score. Compare these lines only with each other. The text of the judge changed with MERIDIAN-264 (a value
  that an agent invented is now a fault), so a step in a `real` line at that update can come from the judge
  and not from the prompt.
- "Prompts in use" shows the end of the time range. For some minutes after a new start with changed prompts,
  it can show the old and the new version. When `serve` does not run, it is empty.
- A 95% time is an estimate inside a bucket of the histogram.
- The lists of traces have the newest 20, and need a time range of 7 days or less. The numbers are not
  limited in this way.
- A graph over a long range has long steps and leaves out the last one that is not complete. The numbers at
  the top are complete.
- A range that has times from before Tradewind v0.22.1 shows wrong times for the database.
- The page reads the service name `meridian`. With another `OTEL_SERVICE_NAME` it is empty.
- A gap in a graph can be a stop of `serve` or a machine that slept.

**Test it after a change.** It needs Docker and calls no model. It starts Grafana's own image for tests,
sends measurements with known counts, and asks each panel:

```bash
cd packages/meridian-core && MERIDIAN_GRAFANA_LIVE=1 uv run pytest tests/live/test_grafana_live.py
```

### The page-load events of the portal

The portal measures each page with the standard web-vitals package. A measurement is a **log
record**, not a metric. Each record has the event name `browser.web_vital` and these attributes:

| Attribute | Value |
| --- | --- |
| `browser.web_vital.name` | `lcp`, `fcp`, `ttfb`, `cls` or `inp` |
| `browser.web_vital.value` | The value. `lcp`, `fcp`, `ttfb` and `inp` are in milliseconds; `cls` has no unit |
| `browser.web_vital.rating` | `good`, `needs-improvement` or `poor` |
| `browser.web_vital.navigation_type` | For example `navigate` or `reload` |
| `meridian.page` | The page as its route, for example `/documents/[id]`. A path with no page is `other`. An id is never in it |

The resource of the records has `service.name` = `meridian-web`. In Loki the dots of an attribute
are `_`. The 95% value of `lcp` for each page, over the time range of the panel:

```
quantile_over_time(0.95,
  {service_name="meridian-web"}
    | browser_web_vital_name="lcp"
    | unwrap browser_web_vital_value [$__range]
) by (meridian_page)
```

In Explore, the same query with `[15m]` in place of `[$__range]` shows a line for each page.

### The limits of the system traces

- The relay does not use `OTEL_EXPORTER_OTLP_CERTIFICATE`. An own collector with a private
  certificate gets nothing from the portal. The spans, metrics and lines of `serve` itself use it.
- A database span has no server address and no database name: the package that makes it does not
  have them for a connection that is instrumented one by one.
- The page-load events of a page that a link opens (a soft navigation) are measured only in
  Chromium 151 and later. In other browsers the events of the first load of the portal come as usual.
- The fetch span and the `documentLoad` span of the portal have the full URL, with the id of the
  document.
- The portal asks `GET /telemetry` once for each page load. A change of the settings of `serve` needs a
  new start of `serve` and a new load of the page.

### Everything in one place

With your own servers, one address can get all: the traces with the text, the metrics, and the logs.

```bash
export OTEL_EXPORTER_OTLP_ENDPOINT=http://localhost:4318   # your OTEL collector
export MERIDIAN_OTEL_TEXT=1
export OTEL_LOGS_EXPORTER=otlp
```

Leave the LangFuse variables empty. Traces, metrics and logs go to the same address. Tempo, Mimir
and Loki are three servers, so put an OTEL collector before them, which sends the traces to Tempo,
the metrics to Mimir and the logs to Loki.

### The log format

`serve` writes its log lines to stderr, uvicorn's lines for each request too (they were on stdout
before). `scripts/service.sh` puts both in `.run/api.log`. A line has the run id and the trace id,
when there are any:

```
INFO:<logger>:<message> run=<run id> trace=<trace id>
```

With `MERIDIAN_LOG_FORMAT=json` each line is one JSON object: `time`, `level`, `logger`, `message`,
`run_id`, `trace_id`, the extra fields of the line, and `error` and `stack` when there are any.

### Questions to the session history

One row is one opening of a session. A coding session that a fix round opens again has two rows
with the same `session_id`.

The sessions of a run (the id is in the log lines and in `agent_run` or `dev_run`):

```sql
SELECT verb, step, model, turns, outcome, cost_usd, prompts, trace_id
FROM meridian.agent_session
WHERE run_id = '<run id>'
ORDER BY started_at;
```

The sessions that used version 3 of `design.md`:

```sql
SELECT run_kind, run_id, verb, step, outcome, cost_usd, started_at
FROM meridian.agent_session
WHERE prompts @> '[{"title": "design", "version": 3}]'
ORDER BY started_at;
```

The version is a label that a person can forget to change. For the exact text use the hash:
`'[{"title": "design", "hash": "<hash>"}]'`. `outcome` says that the agent answered, not that the
answer was good.

## Document storage

The authoring store is `meridian.adapters.store.MeridianStore`, one PostgreSQL schema
(`meridian` by default). The DDL is one file,
`packages/meridian-core/src/meridian/adapters/store/migrations/0001-authoring.py`
(ARCHITECTURE §4).

### Applying migrations

```python
store = MeridianStore(dsn, schema_name="meridian")
await store.apply_migrations()   # creates the schema if absent; yoyo; idempotent
```

Names in the migrations are unqualified: the adapter points yoyo's connection at the
target schema, so the same file serves `meridian` and a scratch schema. Running it twice
applies nothing the second time.

### The scratch-schema test pattern

Integration tests need a real database (no mocks). Point `MERIDIAN_TEST_DSN` at one:

```
MERIDIAN_TEST_DSN=postgresql://localhost/meridian_test \
  uv run pytest -c packages/meridian-core/pyproject.toml packages/meridian-core/tests/integration
```

The `meridian_store` fixture (`tests/integration/conftest.py`) gives each test its own
`authoring_<hex>` schema, migrates it, and drops it afterwards. Without the variable the
tests skip.

### The acts

`meridian.application.authoring.AuthoringService`; every act that changes a document is
the operator's unless noted (a `RatificationRefused` or `ChecksFailed` leaves nothing
behind).

| Service method | What it does |
|---|---|
| `create_document` | Creates a document (a PRD with its brief) |
| `submit_draft`, `submit_changes` | An assistant submits a whole draft or a change list as the one live proposal; checks run first |
| `reject_proposal` | The operator rejects the live proposal, with a reason |
| `save` | The operator saves a proposal (with optional block edits) as the next revision |
| `comment`, `reply` | Block-anchored comment thread and its messages |
| `accept_item`, `reject_item`, `defer_item`, `close_comment` | Settle a review item or comment thread |
| `ratify` | The operator ratifies the latest revision: appends a ratification event and the outbox row |
| `document_view`, `diff_view` | Read: rendered document with threads and derived state; diff between two revisions, or between the latest revision and the live proposal |

### The outbox drains later

`ratify` writes a `document_ratified` row to `outbox` in the same transaction.
`payload_version` is 1; the payload is frozen at ratification and `occurred_at` is the
ratification time. Nothing drains it yet: the drainer arrives with the FLEET-0001
widening. Rows wait with `drained_at IS NULL`.

### The declaration freeze

Edit `v1.yaml` freely only while no `v2.yaml` exists. Once a v2 is shipped,
`tests/unit/test_declaration_freeze.py` fails if any version below the highest differs
from its pinned sha256 ("add v<N+1>.yaml instead"). When you add `v<N+1>.yaml`, add the
now-frozen `v<N>` hash to `PINS` in that test. Any `v1.yaml` edit (legal while v1 is
the highest) must update `PINS[1]` there too, or the freeze test fails.

## Live agent tests

[LIVE-TESTING.md](LIVE-TESTING.md) is the owner's checklist: these tests, and a portal
walk with sample inputs. To measure a prompt change, run the evals before and after it
([packages/meridian-core/evals/README.md](../packages/meridian-core/evals/README.md)).

`packages/meridian-core/tests/live` holds these tests that call a real model:

- `test_isolation_live.py` proves an isolated turn cannot read a file outside its session
  folder (DEC-0018).
- `test_extract_live.py` proves a real extract run on a ratified PRD creates the FRD and
  claims every PRD goal.
- `test_describe_live.py` proves a real describe run on a fixture repository suggests
  Current Architecture entries with checked evidence. It also proves that the three tools
  cannot read an untracked `.env` or a file outside the repository: the agent tries, and
  the tool refuses. The describe run has a time cap of 1800 seconds, so the describe test
  stops after 2100 seconds.
- `test_options_live.py` proves a real options run on a TDD with no sources suggests 3 to
  5 options with the state `candidate` and every required field filled, and changes
  nothing outside Solution Options and Open Questions. The run has no sources, so it has
  no tools and no time cap; the test stops after 900 seconds.
- `test_design_live.py` has two tests. The design run suggests a Design Summary that
  realizes every REQ, and at least one component. The details run suggests delta entries
  with `driven_by` and `review-only`, and the advisory finding about Sextant. Each test
  stops after 2100 seconds.
- `test_decisions_live.py` proves a real decisions run on a ratified TDD records one waiting
  decision for the chosen option and one for each decided design decision in Binnacle, each
  with the three evidence refs. It builds a Binnacle scratch schema on `MERIDIAN_TEST_DSN`
  and drops it at the end. The test stops after 2100 seconds.
- `test_low_level_design_live.py` proves a real low-level design run on one component of a
  ratified TDD, with a fixture repository as source, succeeds. After Accept, the low-level
  TDD has a Design Summary, an Internal Structure item, a contract item for
  `CON-ACME-01`, and a delta entry with `parent_entry` `DELTA-ACME-001`. The test stops
  after 2100 seconds, times the number of rounds.
- `test_prd_draft_live.py` proves a real PRD draft succeeds, arrives as one suggestion, and
  that the operator can save it as revision 1.
- `test_revise_live.py` proves a real revise run (note: "Make every goal's success metric a
  number.") stores at least one suggestion, and that accepting one makes a new revision.
- `test_review_live.py` proves a real review run succeeds, completes every open review
  request, and raises only `finding` items with a declared class.
- `test_proven_findings_live.py` has two tests with a planted bug that the gate's tests do not catch.
  In the first, the reviewer proves the bug with a run, the coding agent fixes it, and the PR opens
  with no file of the proof. In the second, a PR review keeps a finding with a proof, and the clone is
  at its head. They need `srt`, `gitleaks`, `semgrep` and `uv`. They always use Sonnet for the coding
  agent and Opus for the reviewers: the first test has at least four sessions, the second four of
  Opus. Each test stops after 3600 seconds. Add `-s` to read each finding and its proof; the same
  text is in `proven-findings.json` in the test's temporary folder.
- `test_rule_scenario_live.py` proves a `rule` scenario from the brief to the PR: the coding agent writes a
  test with `hypothesis`, the red proof is good, and the gate plants bugs in the new code. It needs the
  tools of the test above and the network (PyPI), and uses the same models. It stops after 3600 seconds; the
  first run took 1 minute. Its record is `rule-scenario.json` in the test's temporary folder.
- `test_planted_bugs_live.py` calls no model. It runs the planted bugs with the real tools, in `srt`, with the
  real registries. It needs `srt`, `uv`, Node, Go, Rust, Java, Maven, Gradle, the .NET SDK and Swift, and skips unless `MERIDIAN_RUN_SANDBOX_LIVE=1`.
- `test_languages_live.py` calls no model. It builds and tests a small repo of each language in `srt`, with the real
  registries. It skips a language whose tool is not installed, and all unless `MERIDIAN_RUN_SANDBOX_LIVE=1`.
- `test_app_tests_live.py` and `test_app_gate_live.py` call no model. They build a small iPhone and Mac app in `srt` and run its tests
  outside, the second through the gate: a pass, a failure, the switch off, and two runs at the same time. They need Xcode, an iOS
  simulator and `MERIDIAN_RUN_SANDBOX_LIVE=1`; the second also needs `gitleaks` and `semgrep`. Use at most `-n 3`.
  The second leaves the folder `~/Library/Containers/com.example.demo` (36 KB); each run uses it again.
- `test_integration_plan_live.py` proves that a real integration plan run keeps the tests of one repo apart: Orders and Billing are in
  `shop`, and the app is in `mobile`. The first run took 1 minute. Add `-s` to see the attempts and the work orders.
- `test_integration_run_live.py` has two tests of an integration work order. The first calls no model: the scenario step in `srt` with
  a real PostgreSQL in Docker (`MERIDIAN_RUN_SANDBOX_LIVE=1`). The second goes from the start to an open pull request with real agents:
  Orders gives dollars, Billing reads cents, and the test agent finds it (`MERIDIAN_RUN_AGENT_LIVE=1`). Both need Docker.
- `test_earlier_tests_live.py` proves the guard for the tests of earlier scenarios with real agents (Sonnet coder, Opus reviewer and judge).
  A work order that raises a limit from $500 to $1000 stops with one question, and one that only renames the function opens its pull request.
  Three more cases use only the judge. It needs `srt`, `gitleaks`, `semgrep`, `uv` and the network (PyPI). Each test stops after 3600 seconds.
  Add `-s` to read the sessions and the `note` of the judge.
- `test_examples_live.py` proves the surprising examples with a real agent (Opus, or `MERIDIAN_LIVE_MODEL`): a review of an FRD
  with one rule that can surprise gives an example on it, and "Correct" stores it. It needs only `MERIDIAN_TEST_DSN` and takes about
  1 minute. Add `-s` and read the examples: a test cannot say if they surprise.
- `test_start_check_live.py` starts a small HTTP app as a start check does, in `srt`, without Docker and with Compose: green, 404, a
  container that stops, a port that is in use, the switch off. After each check nothing is left (`MERIDIAN_RUN_SANDBOX_LIVE=1`, no model,
  30 seconds). With `MERIDIAN_RUN_AGENT_LIVE=1` an agent makes a proposal for three small repos, and Meridian runs
  two of them; the third is a library and gets no start command (three sessions, 1 minute). Both need Docker and the image `pgvector/pgvector:pg18`. Add `-s` to read the proposals.
- `test_app_session_live.py` proves that a real coder (Sonnet) builds and tests an iPhone app with only what its prompt says. It
  needs the tools of the test above. It stops after 3600 seconds. Add `-s` to read each tool call of the coder.
- `test_traces_live.py` proves that a real describe run writes the row of its session (tokens, cost,
  prompts, trace id) and sends its trace to both addresses with no text. The addresses are a local
  server. The test stops after 2100 seconds.
- `test_base_check_live.py` calls no model. It proves with the real `srt` that a red test on `main` stops
  a run before the coding, and that "Start again" opens the session after the repair. It needs `srt`.

Run them only with the owner's approval, each time. They use the owner's Claude
subscription, so they cost real usage. Each test stops after 300 seconds; only the
describe test (`test_a_real_describe_suggests_entries_with_checked_evidence`), the traces test, the
two design tests, the integration plan test and the decisions test stop after 2100; the options test after 900, the
low-level design test after 2100 times the rounds (4 at most), and the two tests of the proven
findings, the test of the rule scenario, the tests of the earlier scenarios and the test of the app session after 3600. The default model is
`claude-haiku-5-5`; set `MERIDIAN_LIVE_MODEL` to use another.

```
MERIDIAN_RUN_AGENT_LIVE=1 MERIDIAN_TEST_DSN=postgresql://localhost/meridian_test \
  uv run pytest packages/meridian-core/tests/live -q
```

Without `MERIDIAN_RUN_AGENT_LIVE=1` they are skipped, so the gate and CI never call a model.
The scratch folder must be outside any Git repository; the tests check this.

`test_tickets_live.py` calls no model: it calls the real Plane and GitHub APIs. See "The live test of tickets".
