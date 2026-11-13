# Decision Ingestion (DEC-0008 step 1b) Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development
> (recommended) or superpowers:executing-plans to implement this plan task-by-task.
> Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** `meridian decisions ingest` writes the fleet's 21 decision records and their
replacement links into Binnacle's long-term tier, a second run changes nothing, a
verification pass proves that the store agrees with the corpus, and the run embeds the
records so that `precedent` can find them.

**Architecture:** The lint's loader stays the only reader; it is extended to hand over
record bodies and file bytes. Pure modules map a record to a `NewDecision` and build an
ordered plan. One thin async runner applies the plan through `binnacle_core`'s public
client in four phases: record, link, verify, embed. An adapter in `meridian-integrations`
is the embedder; it loads the model on its first call only. The CLI is the composition
root: it makes the embedder, opens the store and turns the report into text, JSON and an
exit code.

**Tech Stack:** Python ≥3.13, `binnacle-core` 0.6.0 (git pin), pydantic ≥2.9, PyYAML,
pytest with `asyncio_mode = "auto"`, PostgreSQL 18 with pgvector for integration tests,
`sentence-transformers` 6.2.0 with the model `BAAI/bge-m3` (optional extra `embeddings`;
no test and no CI job installs it). Packages `meridian-core`, `meridian-integrations` and
`meridian-cli`.

**Spec:** [docs/components/decision-ingestion.md](../../components/decision-ingestion.md).
Section numbers below (§1–§9) refer to it. Executors read both documents.

## Global Constraints

- **Layering** (import-linter, `packages/meridian-core/pyproject.toml`): `adapters →
  application → domain`. `meridian.domain` imports no `binnacle_core`. `meridian.application`
  imports no `psycopg` and no `yoyo`.
- **Public client only** (DEC-0004 rule 2): import from `binnacle_core`, never from
  `binnacle_core.adapters`. `tests/architecture/test_module_boundary.py` enforces this in
  `src` and in `tests`.
- **One Actor construction site** (DEC-0004 rule 6): `tests/architecture/test_attestation_site.py`
  permits a call named `Actor(...)` only in `meridian.application.identity`. Do not weaken it.
- **No SQL against the `binnacle` schema** from Meridian code. Read and write through the client.
- **Stored content never changes.** binnacle-core has no content-mutation verb and this plan adds none.
- **Fleet-scoped command.** `decisions ingest` runs where the fleet is checked out. It is never
  called from `scripts/check.sh` or CI. Its tests use temporary fleets and a scratch schema.
- **Exit codes** (RUNBOOK): 0 clean, 1 findings, 2 could not run. Do not catch `Exception`.
- **A missing required section is a finding, never a guess, never an empty string** (§3).
- **No test loads a model or needs the `embeddings` extra.** Tests use a fake embedder. The
  executor does not run `uv sync` with `--extra embeddings` and downloads no model.
- **The model is fixed:** `BAAI/bge-m3`, revision `5617a9f61b028005a4858fdac845db406aefb181`,
  1024 numbers per vector (D5a, D5e). A different model is a fleet decision, not a code edit.
- Every commit passes `bash scripts/check.sh python` and `pre-commit run --all-files`.
- Branch, PR to `main`, CI green, merge. No stacked PRs. Conventional Commits. Commits end
  with `Co-Authored-By: Claude <noreply@anthropic.com>`.

## Decisions needed before execution

The operator answered each item on 2026-11-09 (GUIDELINES §1.1, §7). The tasks below are
written to those answers. Items D1–D3, D5–D8 and D10 change the spec text; the spec edit is
part of Task 8. The operator also approved the embedder design items E1–E11 ("Decided
here") on 2026-11-09.

| # | Problem | Options | Recommendation |
|---|---|---|---|
| D1 | §5 says only `status: accepted` is ingested. §4 and §7 need replaced records in the store. Three real records are `superseded` (`meridian:DEC-0003`, `portolan:0001`, `portolan:0004`); if they are skipped, seven of the eleven links lose their replacer or their target. | (a) ingest `accepted` and `superseded`, skip and report `proposed` and `withdrawn`; (b) ingest `accepted` only and drop the links to skipped records; (c) ingest all statuses | **(a) — approved 2026-11-09.** A superseded record was ratified. It becomes `superseded` in the store only through its replacer's link, as §3 says. |
| D2 | `--accept-drift` and "a moved file updates `metadata.path`" need a metadata write. binnacle-core has no such verb. Drift will be common: the lint's symmetry rule makes the operator edit a replaced record's file (`status`, `superseded_by`), and that changes its hash. | (a) add a metadata verb to binnacle-core first (Binnacle PR, new pin), then do both features here; (b) defer both features: drift stays a reported finding, a moved file is reported and not written; the Binnacle verb is the next work item; (c) keep acknowledgements in a Meridian table | **(b) — approved 2026-11-09.** It keeps step 1b inside one repository. Cost: after the first whole replacement of an ingested record, each run reports one `file-drift` finding until the verb exists. (c) conflicts with FLEET-0001's one store. |
| D3 | §1 puts the operator constant in meridian-cli. The architecture test permits `Actor(...)` only in `meridian.application.identity`. | (a) create `application/identity.py` with the constant and `operator()`; amend §1 by one line; (b) keep §1 and widen the test's allow-list | **(a) — approved 2026-11-09.** The test states the long-term rule; the spec line was written without it. |
| D4 | `binnacle-core` is not a dependency yet and is not published. | (a) uv git source pinned to Binnacle `main` commit `c26cefc7f04357de1034f498a96276ee724b5754` (the repository is public, so CI can fetch it); (b) path source `../binnacle` (breaks CI's single checkout) | **(a) — approved 2026-11-09.** The source line is in the root `pyproject.toml` only, so the pin has one copy. `meridian-core` declares `binnacle-core`; `meridian-cli` declares `binnacle-core` and `psycopg[binary,pool]==3.3.5` (same pin as `meridian-store`) because it opens the store and catches the connection error. New transitive package: `pgvector==0.5.0`. |
| D5 | `BinnacleConfig.embedder` is required. §8 says ingestion needs no embedder. | (a) an embedder whose `embed` raises with a message that names `backfill_embeddings`; (b) configure a real embedder now | **(b) — approved 2026-11-09 (the operator selected the real embedder; the recommendation was (a)).** `record_long_term` never embeds (checked in `recorder.py` and `lifecycle.py`), so the embedder is used by the backfill, not by the record phase. **D5a — approved 2026-11-09: `BAAI/bge-m3`, `embedding_dim=1024`, as the one fleet embedding model.** This settles Binnacle OQ-4 and replaces OQ-3; it needs a fleet decision record in the portolan repository and an edit to Binnacle's OQ-3/OQ-4 text (other repositories, own PRs, not written yet). bge-m3 needs no task prefix, so D5c needs no work. **D5b placement — approved 2026-11-09: a Meridian adapter calls the embedding runtime directly; the call does not go through Tradewind.** Tradewind 0.11.2 has no embedding function and none of its four backends can embed. An embedding call is not an LLM turn (no session, no tools, no reply text), so `docs/ARCHITECTURE.md` line 75 ("every LLM and agent call") gets one sentence that says so (Task 8). **D5b runtime — approved 2026-11-09: the in-process library `sentence-transformers` (the operator selected it; the recommendation was Ollama).** No service runs beside Meridian. Its hard dependencies (`torch`, `transformers`, `scikit-learn`, `scipy`, `numpy`) go into `uv.lock`. **D5e — approved 2026-11-09: an optional extra.** `meridian-integrations` declares `embeddings = ["sentence-transformers==6.2.0"]`; the adapter imports the library only when it makes the embedder; the install command is `uv sync --all-packages --extra embeddings`; CI does not install it. mypy gets one narrow override for `sentence_transformers.*` (precedent: `yoyo.*` in `meridian-store`). A missing extra stops the command with a message that names the install command. The adapter pins the model revision `5617a9f61b028005a4858fdac845db406aefb181` and checks that each vector has 1024 numbers. `meridian-cli` gets `meridian-integrations` as a dependency. **D5d — approved 2026-11-09: inside `ingest`, as the last phase** (record, link, verify, embed). The command calls `backfill_embeddings` again until it returns `embedded=0`, and the report shows the embedded count and a backlog of 0. The adapter loads the model on the first `embed` call only, so a run with no backlog does not load it. An embedding failure leaves the records and links as they are; the next run completes the backfill. All D5 sub-decisions are closed. Tasks 1, 2, 6, 7 and 8 carry them. |
| D6 | `options_considered` is a typed list of `(option, why_rejected)`. The sections are prose, and Meridian's records also list the chosen option there. | (a) keep the section text in `metadata.options_considered_markdown`, leave the typed list empty; (b) parse bullets | **(a) — approved 2026-11-09.** Parsing would be a guess and would record chosen options as rejected. |
| D7 | `subjects` (10 records, all `kind:identifier`) is not in §3's table. | (a) `Ref(role="subject", kind, identifier)` per entry; (b) metadata only | **(a) — approved 2026-11-09.** `by_source` and `relevant` return subject refs. The split is at the first colon; an entry with no colon is an ingestion finding and that record is not written. The RUNBOOK says that only Meridian's records have `subjects`. |
| D8 | OQ-ing-1: the shape of `cites`. | (a) `Ref(role="evidence", kind="decision", identifier="<global id>")`, and `metadata.reviewed_against` as a map from cited id to its acknowledgement list; (b) metadata only | **(a) — approved 2026-11-09.** `RefRole` is `subject` or `evidence`; a citation is evidence. The identifier is the global id. One record has `cites` today (Portolan 0002). |
| D9 | Version numbers (GUIDELINES §11). | (a) `meridian-core` and `meridian-cli` 0.1.0 → 0.2.0; (b) no bump | **(a) — approved 2026-11-09, for three packages:** `meridian-core`, `meridian-cli` and `meridian-integrations` go 0.1.0 → 0.2.0 (the embedder decisions added `meridian-integrations`). `meridian-store` and `meridian-router` stay at 0.1.0. Each package changes on the commit where its behaviour arrives. |
| D10 | §7 compares the store's per-source counts with `decisions-counts.json`. The lint's floor accepts a file that is lower than reality, so the file is stale each time a record is added: the file says `meridian: 10`, an eleventh record is ingested, and the literal check fails on a correct run. | (a) compare the store with the records this run planned, then write the file after a clean run; (b) keep §7's text and make the operator run `lint --update-counts` before each ingest | **(a) — approved 2026-11-09.** It checks the same thing (no record lost, no extra row) against a number that is true at that moment. |
| D11 | DEC-0004 rule 2 ("public client only") is enforced by `test_module_boundary.py`. A pyproject comment and the test's docstring say that it moves into import-linter the day `binnacle-core` is a declared dependency. | (a) keep the rule in the test and correct the two texts; (b) make `binnacle_core` a second root package and add a forbidden contract | **(a) — approved 2026-11-09.** Option (b) needs `allow_indirect_imports = true` on the new contract and on "application is driver-free", because `binnacle_core` → `binnacle_core.client` → `binnacle_core.adapters.postgres_store` → `psycopg`. The test also reads the `tests` directories, which import-linter does not. |

**Facts for the first dry run (no decision now).** Eleven records have no heading for
`reasoning`: meridian DEC-0004, DEC-0005; portolan 0003, 0004, FLEET-0001, FLEET-0002;
tradewind ADR-0001..0003; binnacle 0001, 0002. The first dry run reports eleven
`mapping-gap` findings and writes nothing. The fix is a heading in each record or a row in
§3's table (§3); that review also settles OQ-ing-2 (eleven records have no `domain`).

## Decided here, recorded for the executor

- **Namespace UUID:** `1801c4ed-265d-446c-8941-985904fa2d5f`. Task 8 records it in §2.
- **Reader.** `lint_corpus` keeps its signature. A new `run_lint` returns the report, the
  corpus and each record's body; `lint_corpus` returns `run_lint(...).report`. The port gains
  `read_bytes(origin)`, so the hash covers the file bytes and not the decoded text
  (`discover` strips a BOM and normalises newlines).
- **Sections.** Only `## ` lines open a section, and not inside a fenced code block. A
  heading matches a table entry after `strip()` and `casefold()`, exactly. Text before the
  first heading belongs to no field (it is still in `metadata.body_markdown`). Two headings
  for one field (`meridian:DEC-0008` has `## Risks accepted` and `## Consequences`) are joined
  in document order, each with its heading line. A section with only whitespace counts as missing.
- **Dates.** `decided_at` and `valid_from` are the record's date at 00:00 UTC.
- **`metadata.path`** is the origin without its first segment (the repository directory):
  `meridian/docs/decisions/DEC-0001-x.md` → `docs/decisions/DEC-0001-x.md`.
- **Gaps stop the write phase.** Any lint finding, `mapping-gap` or `invalid-subject` means
  nothing is written (exit 1). Drift is different: one drifted record is skipped and the run
  continues (§5).
- **Links between two ingested records only.** A link whose replacer or target is not in
  this run's ingestable set is a `link-end-not-ingested` finding and stops the write phase.
- **Supplements are not implemented.** The front-matter schema has no field for one (§4:
  "none does today").
- **Count check (D10).** The store's per-source count is compared with the records this run
  planned. The CLI writes `decisions-counts.json` after a clean run (§5).
- **Unreachable store.** `Binnacle.migrate()` connects with `psycopg.connect`, which raises
  `psycopg.OperationalError`. binnacle-core does not wrap it. The CLI catches exactly that
  type and `binnacle_core.BinnacleError` around the store calls, and exits 2.
- **A schema made with a different dimension.** `migrate()` reads the `embeddings.embedding`
  column and raises `EmbeddingDimensionMismatch` (a `BinnacleError`) when it is not
  `VECTOR(1024)`. That is exit 2. The command does not repair the schema.
- **Tests with a store** read `MERIDIAN_TEST_DSN` (CI sets it). They skip only when the
  variable is unset. Each test gets a scratch schema through `BinnacleConfig.schema_name`.
- **Finding codes** (all severity `error`): `skipped-status`, `mapping-gap`, `invalid-subject`,
  `link-end-not-ingested`, `file-drift`, `oracle-disagreement`, `verify-status`,
  `verify-link-missing`, `verify-link-extra`, `verify-count`, `embedding-failed`.
  `skipped-status` is reported and does not stop the write phase; it still makes the exit
  code 1. The real corpus has none.

### Embedder design — approved by the operator 2026-11-09

D5–D5e settle the model, the library, the extra and the phase. The items below are the
design choices that those decisions left open. The operator approved all eleven on
2026-11-09 ("Approve all"), together with two task rules: the finding code
`invalid-subject` (Task 4) and "a record with a gap is still a valid link end" (Task 5).

- **E1 — one error type.** `EmbedderError(RuntimeError)` in `meridian.application.ports`.
  The adapter (adapters layer) raises it; the runner (application layer) catches it. The
  runner never catches `Exception`.
- **E2 — a missing extra is exit 2.** The adapter's constructor calls
  `importlib.util.find_spec("sentence_transformers")`, which imports nothing. No library →
  `EmbedderError` whose message contains `uv sync --all-packages --extra embeddings`. The CLI
  makes the embedder when it opens the store, before any store call, and exits 2. A dry run
  never opens the store, so it needs no extra.
- **E3 — device `cpu`.** The model always runs on the CPU. The library's default selects a
  GPU when one is present, so two machines would not use the same code path. 21 records
  need no GPU.
- **E4 — no blocking call in the event loop.** The model load and each `encode` call run in
  `asyncio.to_thread`.
- **E5 — an embedding failure is a finding, exit 1.** `EmbedderError` or
  `binnacle_core.EmbeddingDimensionMismatch` in the embed phase → one `embedding-failed`
  finding. Records and links stay. `decisions-counts.json` is not written (§5: only after a
  fully clean ingest). The next run embeds the backlog.
- **E6 — when the embed phase runs.** On each run that got to verification, also when
  verification has findings (an embedding is derived data). It calls
  `backfill_embeddings(100)` again until the result is `embedded == 0`. Binnacle's backlog is
  every decision in the schema with no embedding, from all tiers and sources, not only this
  run's records.
- **E7 — mypy.** D5e names one override. Two configurations need it: `meridian-integrations`
  (owns the adapter) and `meridian-cli` (its `mypy_path` must include the adapter's source,
  and mypy reports errors in sources on that path). The override is necessary because CI
  does not install the extra.
- **E8 — version commits.** `meridian-integrations` 0.2.0 on the adapter commit (Task 2),
  `meridian-core` 0.2.0 on the runner commit (Task 6), `meridian-cli` 0.2.0 on the command
  commit (Task 7). Each bump runs `uv lock`.
- **E9 — ARCHITECTURE text.** Line 75 is inside a diagram. The sentence goes directly after
  that diagram's closing fence. The comment at line 488 (`meridian-integrations/`) gets the
  word "embedder".
- **E10 — `load_model` has no automated test.** It is the only function that imports the
  library, and a test would download the model (about 2.3 GB). The first real run is its
  test. All other adapter behaviour is tested with a fake model.
- **E11 — one PR.** The adapter is Task 2 of this plan and merges with the rest.

**Not verified. The executor reports what occurs:** which exception type a failed model
download raises with `huggingface-hub` 2.4.0 (E1 wraps `ImportError` and `OSError`; an
unwrapped type ends the command with a traceback and leaves the store correct); mypy's
result with the extra installed (the 6.2.0 wheel was not opened to look for `py.typed`);
the time of the first model load; import-linter's result when `meridian.application`
imports `binnacle_core` (Task 1 Step 5 has the stop rule).

## Review Focus

1. **The embedder fails after the records are written** (first run with no network, model not in the cache) — records and links stay, one `embedding-failed` finding, exit 1, and the next run embeds them. Tests in Task 6 and Task 7.
2. **The `embeddings` extra is not installed** — a real run stops with exit 2 and the install command before any store call; a dry run still works. Tests in Task 2 and Task 7.
3. **A run stopped between the two phases** (records present, links absent) — the next run adds only the links and ends clean. Test in Task 6.
4. **A file with a BOM or CRLF line ends** — the hash must be of the bytes on disk, so an editor that only changes line ends produces drift, and a re-read of the same bytes never does. Test in Task 3.
5. **A `## ` line inside a fenced code block** — it must not start a section; the text stays in the surrounding section. Test in Task 4.

---

### Task 1: Dependencies and operator identity

**Files:**
- Modify: `pyproject.toml` (root: `[tool.uv.sources]`, the one copy of the pin), `packages/meridian-core/pyproject.toml` (dependency, the DEC-0004 comment), `packages/meridian-cli/pyproject.toml` (dependencies, source), `packages/meridian-integrations/pyproject.toml` (the extra), `uv.lock` (by `uv lock`)
- Create: `packages/meridian-core/src/meridian/application/identity.py`
- Test: `packages/meridian-core/tests/unit/test_identity.py`
- Modify: `packages/meridian-core/tests/architecture/test_module_boundary.py` and `.../architecture/test_attestation_site.py` (docstrings only)

**Interfaces (produced):**

```python
# meridian/application/identity.py
OPERATOR_ID: Final = "ianynchen"
def operator() -> binnacle_core.Actor: ...          # Actor("human", OPERATOR_ID)
```

Dependency lines, exactly:

```toml
# pyproject.toml (root) — and in no package file; a root source serves each workspace member
[tool.uv.sources]
binnacle-core = { git = "https://github.com/ianynchen/Binnacle.git", subdirectory = "packages/binnacle-core", rev = "c26cefc7f04357de1034f498a96276ee724b5754" }

# packages/meridian-core/pyproject.toml
dependencies = ["pydantic>=2.9", "pyyaml>=6", "binnacle-core"]

# packages/meridian-cli/pyproject.toml
dependencies = ["meridian-core", "meridian-integrations", "binnacle-core", "psycopg[binary,pool]==3.3.5"]
[tool.uv.sources]
meridian-core = { workspace = true }
meridian-integrations = { workspace = true }

# packages/meridian-integrations/pyproject.toml
[project.optional-dependencies]
embeddings = ["sentence-transformers==6.2.0"]
```

- [ ] **Step 1:** make the four pyproject edits; run `uv lock`. Expected (measured on a scratch copy, 2026-11-09): `uv.lock` goes from 60 to 110 packages; 50 are added (among them `binnacle-core 0.6.0`, `pgvector 0.5.0`, `sentence-transformers 6.2.0`, `torch 2.15.0`, `transformers 5.22.2`, `numpy 2.5.4`, `huggingface-hub 2.4.0`); none is removed; no existing version changes. Check: `git show HEAD:uv.lock | grep -c '^name = '` → 60; `grep -c '^name = ' uv.lock` → 110; `git diff HEAD -- uv.lock | grep -E '^-(name|version) = '` → no output. **If a count is different or a line is removed, stop and report.**
- [ ] **Step 2:** `uv sync --all-packages`. Expected: `binnacle-core` and `pgvector` are installed; `uv pip list | grep -i -E 'torch|sentence|transformers'` → no output. **Do not pass `--extra embeddings`; no task needs it.**
- [ ] **Step 3:** failing test `test_operator_is_the_human_operator`: `operator().as_str() == "human:ianynchen"`. Run `uv run pytest -c packages/meridian-core/pyproject.toml packages/meridian-core/tests/unit/test_identity.py -v`. Expected: FAIL, module not found.
- [ ] **Step 4:** implement `identity.py`. Correct three texts (D11), words only: the comment above the import-linter contracts in `packages/meridian-core/pyproject.toml` and the docstring of `test_module_boundary.py` both say that the rule "moves" into import-linter when `binnacle-core` is a dependency — replace that with: the rule stays in the test, because `binnacle_core` is an external package to import-linter and the test also reads the `tests` directories; delete "Currently vacuous" from `test_module_boundary.py` and `test_attestation_site.py`. Change no check.
- [ ] **Step 5:** `bash scripts/check.sh python`. Expected: PASS, including `lint-imports` (application imports `binnacle_core`; no `psycopg` path is reported) and `test_attestation_site`. **If `lint-imports` reports a driver import through `binnacle_core`, stop and report; do not edit a contract.**
- [ ] **Step 6:** two commits: `build(deps): add binnacle-core (git pin c26cefc) and the embeddings extra`, then `feat(identity): operator actor`.

### Task 2: The embedder adapter

**Files:**
- Modify: `packages/meridian-core/src/meridian/application/ports.py` (the error type)
- Create: `packages/meridian-integrations/src/meridian/adapters/integrations/embedding.py`
- Test: `packages/meridian-integrations/tests/test_embedding.py`
- Modify: `packages/meridian-integrations/pyproject.toml` (mypy override, version `0.2.0`), `uv.lock`

**Interfaces (produced):**

```python
# meridian/application/ports.py
class EmbedderError(RuntimeError): ...     # library absent, model not loaded, or a wrong vector

# meridian/adapters/integrations/embedding.py
MODEL_NAME: Final = "BAAI/bge-m3"
MODEL_REVISION: Final = "5617a9f61b028005a4858fdac845db406aefb181"
EMBEDDING_DIM: Final = 1024
INSTALL_COMMAND: Final = "uv sync --all-packages --extra embeddings"
type Encode = Callable[[list[str]], list[list[float]]]
def load_model() -> Encode: ...            # the only function that imports sentence_transformers
class SentenceTransformerEmbedder:         # satisfies binnacle_core.Embedder by its shape; imports no binnacle_core
    def __init__(self, load: Callable[[], Encode] | None = None) -> None: ...
    async def embed(self, texts: list[str]) -> list[list[float]]: ...
```

Rules, exactly:
- The module has `from importlib.util import find_spec` at the top (the tests replace that name). `__init__` with `load=None` uses `load_model`, and first raises `EmbedderError` when `find_spec("sentence_transformers")` is `None`; the message contains `INSTALL_COMMAND`. With a `load` argument there is no library check. The constructor loads nothing.
- The first `embed` call runs `load` in `asyncio.to_thread` and keeps the result; later calls use it again. `ImportError` or `OSError` from `load` → `EmbedderError` that names `MODEL_NAME` and `MODEL_REVISION`, with the cause chained.
- Each `embed` call runs the encode function in `asyncio.to_thread`. A result whose length is not `len(texts)`, or a vector whose length is not `EMBEDDING_DIM`, → `EmbedderError`.
- `load_model` makes `SentenceTransformer(MODEL_NAME, revision=MODEL_REVISION, device="cpu")` and returns a function that calls `model.encode(texts, show_progress_bar=False)` and converts each number with `float()` (the code must type-check with the library present and absent). No normalisation: Binnacle compares with cosine distance (`<=>`). No query prefix: bge-m3 needs none.
- mypy override, the same form as `yoyo.*` in `packages/meridian-store/pyproject.toml`: `module = "sentence_transformers.*"`, `ignore_missing_imports = true`, with a comment that CI does not install the extra.
- No test imports `sentence_transformers` or loads a model.

- [ ] **Step 1:** failing tests, each with a fake `load` that counts its calls and returns a fake encode function: `test_embed_returns_one_vector_for_each_text_in_order` (the fake puts `float(len(text))` at index 0 of a 1024-number vector; three texts of different lengths come back in order); `test_model_loads_on_the_first_embed_only` (0 load calls after construction, 1 after two `embed` calls); `test_wrong_vector_length_is_an_embedder_error` (fake returns 768 numbers); `test_wrong_vector_count_is_an_embedder_error`; `test_load_failure_is_an_embedder_error` (fake `load` raises `OSError("no network")` → `EmbedderError`, message contains `BAAI/bge-m3`, `__cause__` is the `OSError`); `test_missing_library_names_the_install_command` (**Review Focus 2**: `monkeypatch.setattr(embedding, "find_spec", lambda name: None)`; `SentenceTransformerEmbedder()` raises `EmbedderError` whose message contains `uv sync --all-packages --extra embeddings`); `test_embedder_satisfies_binnacle_port` is **not** written here (`binnacle_core` is not a dependency of this package; Task 7's store test proves it).
- [ ] **Step 2:** run `uv run pytest -c packages/meridian-integrations/pyproject.toml packages/meridian-integrations/tests/test_embedding.py -v`. Expected: FAIL, module not found.
- [ ] **Step 3:** implement. Set `version = "0.2.0"` in `packages/meridian-integrations/pyproject.toml`; run `uv lock`. Expected: only the `meridian-integrations` version line changes in `uv.lock`.
- [ ] **Step 4:** GREEN, then `bash scripts/check.sh python` (mypy for `meridian-integrations` passes without the library installed).
- [ ] **Step 5:** commit `feat(integrations): bge-m3 embedder adapter (sentence-transformers, optional extra)`.

### Task 3: The reader hands over bodies and bytes

**Files:**
- Modify: `packages/meridian-core/src/meridian/application/decision_lint.py`, `.../application/ports.py`, `.../adapters/record_files.py`
- Test: `packages/meridian-core/tests/unit/test_decision_lint.py`, `packages/meridian-core/tests/integration/test_record_files.py`

**Interfaces (produced):**

```python
# decision_lint.py
def split_record(text: str) -> tuple[SplitKind, str, str]: ...   # (kind, front matter, body); body is "" unless kind == "ok"
@dataclass(frozen=True)
class LoadedRecord:
    record: DecisionRecord
    source: Source
    body: str                      # text after the closing '---' line, newlines normalised to "\n"
@dataclass(frozen=True)
class LintRun:
    report: LintReport
    corpus: Corpus
    loaded: Mapping[str, LoadedRecord]   # keyed by str(GlobalId), same keys as corpus.records
def run_lint(registry: Registry, source: RecordSource, last_counts: Mapping[str, int] | None = None) -> LintRun: ...

# ports.py — RecordSource gains
def read_bytes(self, origin: str) -> bytes: ...   # origin as yielded by discover()
```

Rules, exactly: `split_front_matter(text)` returns the first two items of `split_record(text)`. `lint_corpus(...)` returns `run_lint(...).report`; every existing lint test passes unchanged. `FilesystemRecordSource.read_bytes` resolves `origin` under the fleet root and raises `ValueError` when the resolved path is outside it.

- [ ] **Step 1:** failing tests. `test_split_record_returns_the_body`: `split_record("---\nid: X\n---\n\nPreamble\n\n## Scenario\ntext\n")` → `("ok", "id: X", "\nPreamble\n\n## Scenario\ntext\n")`. `test_split_record_normalises_crlf_in_body`. `test_run_lint_loads_every_corpus_record`: `set(run.loaded) == set(run.corpus.records)` and `run.loaded[gid].body` contains the fixture's heading. `test_run_lint_report_equals_lint_corpus`.
- [ ] **Step 2:** failing integration tests (real temp files). `test_read_bytes_returns_disk_bytes`: write `b"\xef\xbb\xbf---\r\nid: X\r\n---\r\n"`; `read_bytes(origin)` returns the same bytes while `discover` yields text without BOM (**Review Focus 4**). `test_read_bytes_refuses_origin_outside_fleet_root`: `read_bytes("../outside.md")` raises `ValueError`.
- [ ] **Step 3:** run `uv run pytest -c packages/meridian-core/pyproject.toml packages/meridian-core/tests/unit/test_decision_lint.py packages/meridian-core/tests/integration/test_record_files.py -v`. Expected: the new tests FAIL.
- [ ] **Step 4:** implement. Move the body of `lint_corpus` into `run_lint`; do not change its order of checks or its sort.
- [ ] **Step 5:** GREEN, then `bash scripts/check.sh python`.
- [ ] **Step 6:** commit `feat(decisions): expose record bodies and file bytes to ingestion`.

### Task 4: Sections and field mapping (pure)

**Files:**
- Create: `packages/meridian-core/src/meridian/application/ingestion/__init__.py`, `.../ingestion/sections.py`, `.../ingestion/mapping.py`
- Test: `packages/meridian-core/tests/unit/test_ingestion_sections.py`, `.../unit/test_ingestion_mapping.py`

**Interfaces:**
- Consumes: `LoadedRecord` (Task 3); `binnacle_core.NewDecision`, `Ref`.
- Produces:

```python
# ingestion/__init__.py
NAMESPACE: Final = UUID("1801c4ed-265d-446c-8941-985904fa2d5f")
DEFAULT_DOMAIN: Final = "architecture"
INGESTED_STATUSES: Final = frozenset({Status.ACCEPTED, Status.SUPERSEDED})   # D1
def decision_uuid(global_id: str) -> UUID: ...     # uuid5(NAMESPACE, global_id)

# sections.py
FIELD_HEADINGS: Final[Mapping[str, tuple[str, ...]]]   # keys: scenario, outcome, reasoning, consequences, options_considered, revisit_trigger
REQUIRED_FIELDS: Final = ("scenario", "outcome", "reasoning")
def split_sections(body: str) -> list[tuple[str, str]]: ...            # (heading text, section text), document order
def field_text(sections: Sequence[tuple[str, str]], field: str) -> str | None: ...

# mapping.py
@dataclass(frozen=True)
class MappedRecord:
    global_id: str
    decision_id: UUID
    new: NewDecision
    file_sha256: str
    path: str                      # repository-relative
    domain_defaulted: bool
def map_record(loaded: LoadedRecord, file_bytes: bytes) -> tuple[MappedRecord | None, list[Finding]]: ...
```

Rules, exactly:
- `FIELD_HEADINGS` holds §3's table verbatim: scenario ← `Scenario`, `Context`, `The question`; outcome ← `Outcome`, `Decision`, `The decision`; reasoning ← `Reasoning`, `Rationale`, `Why (ranked)`; consequences ← `Consequences`, `Consequences and risks`, `Risks accepted`; options_considered ← `Options considered`, `Alternatives rejected`, `What was evaluated`; revisit_trigger ← `Revisit trigger`, `Revisit when`.
- `field_text` returns one section's stripped text, or for several matches each `## <heading>` line plus its text joined with a blank line, or `None` when no match has non-whitespace text.
- `map_record` returns `(None, findings)` when there is a finding: one `mapping-gap` per missing required field (subject = the record id, message names the field and the accepted headings), and one `invalid-subject` per `subjects` entry that has no `:` or has an empty part before or after the first `:` (D7; the lint accepts any string there). Otherwise `NewDecision` carries: `decision_id`; `source` = `loaded.source.name`; `domain` = the record's or `DEFAULT_DOMAIN`; `scenario`, `outcome`, `reasoning`; `consequences` or `None`; `options_considered=[]` (D6); `decided_at` = `valid_from` = the date at 00:00 UTC; `supersedes=[]`, `supplements=[]` (§4); `refs` = one `Ref("subject", kind, identifier)` per subject split at the first `:` (D7), then one `Ref("evidence", "decision", str(target))` per citation (D8).
- `metadata` keys, exactly: `global_id`, `path`, `file_sha256`, `id` (local id), `title`, `status` (the file's value), `deciders` (list of `kind:id`), `subjects`, `reviewed_against` (map of cited id → list of ids; `{}` when none), `body_markdown`; plus `domain_defaulted: true`, `revisit_trigger` and `options_considered_markdown` only when they apply.

- [ ] **Step 1:** failing section tests, one per rule: `test_level_two_headings_split`, `test_level_three_heading_stays_in_its_section`, `test_heading_inside_code_fence_does_not_split` (**Review Focus 5**: body with a fenced block that contains `## Outcome` → one section, and the fence text is inside it), `test_preamble_belongs_to_no_section`, `test_heading_match_ignores_case_and_outer_spaces`, `test_two_headings_for_one_field_are_joined_in_order` (`Risks accepted` then `Consequences` → text contains both heading lines in that order), `test_whitespace_only_section_is_missing`, `test_every_spec_synonym_is_accepted` (parametrised over the 17 headings above).
- [ ] **Step 2:** failing mapping tests: `test_uuid_is_stable` (`decision_uuid("meridian:DEC-0001") == uuid5(NAMESPACE, "meridian:DEC-0001")`, and differs from `"portolan:0001"`); `test_missing_reasoning_is_a_gap_not_an_empty_string` (result `None`, one finding, code `mapping-gap`, message contains `reasoning`); `test_three_missing_fields_give_three_findings`; `test_absent_domain_defaults_and_is_flagged`; `test_present_domain_is_not_flagged` (key absent from metadata); `test_dates_are_the_record_date_utc`; `test_status_is_metadata_only`; `test_subjects_and_cites_become_refs` (`"component:meridian-core"` → `Ref("subject", "component", "meridian-core")`; `"url:https://x.test/a"` → identifier `"https://x.test/a"`); `test_subject_without_a_colon_is_a_finding_and_no_record` (`subjects: ["meridian-core"]` → result `None`, one finding, code `invalid-subject`, message contains `meridian-core`); `test_reviewed_against_is_kept`; `test_options_section_is_kept_as_text` (`options_considered == []`, `metadata["options_considered_markdown"]` is the section text); `test_body_markdown_is_the_whole_body`; `test_path_drops_the_repository_segment`; `test_hash_is_of_the_bytes` (`file_sha256 == hashlib.sha256(file_bytes).hexdigest()`); `test_supersedes_is_left_empty`.
- [ ] **Step 3:** run `uv run pytest -c packages/meridian-core/pyproject.toml packages/meridian-core/tests/unit/test_ingestion_sections.py packages/meridian-core/tests/unit/test_ingestion_mapping.py -v`. Expected: FAIL, package not found.
- [ ] **Step 4:** implement the three files.
- [ ] **Step 5:** GREEN, then `bash scripts/check.sh python`.
- [ ] **Step 6:** commit `feat(ingestion): heading synonyms and NewDecision mapping`.

### Task 5: Plan, classification and verification (pure)

**Files:**
- Create: `packages/meridian-core/src/meridian/application/ingestion/plan.py`
- Test: `packages/meridian-core/tests/unit/test_ingestion_plan.py`

**Interfaces:**
- Consumes: `LintRun`, `MappedRecord`, `map_record`, `decision_uuid`, `INGESTED_STATUSES`; `binnacle_core.Decision`, `Link`.
- Produces:

```python
@dataclass(frozen=True)
class PlannedLink:
    kind: Literal["SUPERSEDES", "PARTIALLY_SUPERSEDES"]
    new: str                 # replacer global id
    old: str                 # replaced global id
    part: str | None         # stripped; None for SUPERSEDES
@dataclass(frozen=True)
class IngestPlan:
    records: tuple[MappedRecord, ...]     # sorted by global_id
    links: tuple[PlannedLink, ...]        # sorted by (new, old)
    domains: tuple[str, ...]              # sorted, distinct
    findings: tuple[Finding, ...]         # skipped-status, mapping-gap, invalid-subject, link-end-not-ingested
    def blocked(self) -> bool: ...        # any finding other than skipped-status
RecordState = Literal["new", "unchanged", "moved", "drifted"]
def build_plan(run: LintRun, read_bytes: Callable[[str], bytes]) -> IngestPlan: ...
def classify(mapped: MappedRecord, stored: Decision | None) -> RecordState: ...
def missing_links(planned: Sequence[PlannedLink], present: Collection[tuple[str, UUID, UUID, str | None]]) -> list[PlannedLink]: ...
def verify(plan: IngestPlan, statuses: Mapping[UUID, str], links: Collection[tuple[str, UUID, UUID, str | None]], store_counts: Mapping[str, int]) -> list[Finding]: ...
```

A link tuple is `(kind, from_id, to_id, part)`.

Rules, exactly:
- `build_plan` maps only records whose status is in `INGESTED_STATUSES`; any other record gives one `skipped-status` finding. Links come from `record.supersedes` (whole) and `record.supersedes_partial` (partial) of ingestable records. "Ingestable" is decided by the status only: a record with a `mapping-gap` or `invalid-subject` finding is not in `records`, but it is still a valid link end (the plan is blocked by its finding; it gets no second finding for its links).
- `classify`: `stored is None` → `new`; stored `metadata["file_sha256"]` equal and `metadata["path"]` equal → `unchanged`; hash equal, path different → `moved`; hash different **or key absent** → `drifted`.
- `verify` (§7): every planned `old` of a `SUPERSEDES` link has status `superseded`, every other planned record has `current`, else `verify-status`; each planned link absent from `links` → `verify-link-missing`; each `SUPERSEDES` or `PARTIALLY_SUPERSEDES` link in `links` that is not planned → `verify-link-extra`; a source whose `store_counts` value differs from its number of planned records → `verify-count`. Parts are compared stripped.

- [ ] **Step 1:** failing tests over an in-memory corpus of four records, all in source `alpha` (A accepted; B accepted, partially replaces A with part `" rule 2 "`; C accepted, wholly replaces D; D superseded): `test_superseded_record_is_planned` (D1); `test_proposed_record_is_skipped_and_reported`; `test_links_sorted_by_replacer_then_target`; `test_partial_link_part_is_stripped` (Binnacle stores a part stripped: `part == "rule 2"`, and `missing_links` returns `[]` when the store holds `("PARTIALLY_SUPERSEDES", B, A, "rule 2")`); `test_link_to_skipped_record_blocks`; `test_gap_blocks_and_skipped_status_does_not`; `test_link_to_a_record_with_a_gap_is_still_planned` (D has no reasoning section → one `mapping-gap`, no `link-end-not-ingested`, the C → D link is in `links`); `test_domains_are_distinct_and_sorted`.
- [ ] **Step 2:** failing tests: `test_classify_new_unchanged_moved_drifted` (four cases); `test_stored_row_without_hash_is_drift` (a row with this UUID that something else wrote: `metadata={}` → `drifted`, never overwritten, never a crash); `test_missing_links_returns_only_absent`; one `verify` test per finding code, plus `test_verify_clean_on_matching_state` and `test_verify_ignores_other_link_kinds` (a `SUPPLEMENTS` link in the store is not an extra).
- [ ] **Step 3:** run `uv run pytest -c packages/meridian-core/pyproject.toml packages/meridian-core/tests/unit/test_ingestion_plan.py -v`. Expected: FAIL.
- [ ] **Step 4:** implement.
- [ ] **Step 5:** GREEN, then `bash scripts/check.sh python`.
- [ ] **Step 6:** commit `feat(ingestion): ordered plan, re-run classification, verification rules`.

### Task 6: The runner, against a real store

**Files:**
- Create: `packages/meridian-core/src/meridian/application/ingestion/run.py`
- Create: `packages/meridian-core/tests/integration/conftest.py`
- Test: `packages/meridian-core/tests/integration/test_ingestion_store.py`
- Modify: `packages/meridian-core/pyproject.toml` (version `0.2.0`), `uv.lock`

**Interfaces:**
- Consumes: Task 5's functions; `EmbedderError` (Task 2); `binnacle_core.Binnacle`, `Actor`, `InvalidTransition`, `EmbeddingDimensionMismatch`.
- Produces:

```python
@dataclass(frozen=True)
class IngestReport:
    plan: IngestPlan
    states: Mapping[str, RecordState]      # by global id; empty when the plan is blocked
    recorded: tuple[str, ...]              # global ids written this run
    linked: tuple[PlannedLink, ...]        # links written this run
    moved: tuple[str, ...]                 # reported, not written (D2)
    embedded: int                          # decisions embedded this run
    backlog_empty: bool                    # True only when the embed phase ended with nothing left
    findings: tuple[Finding, ...]          # plan findings + file-drift + oracle-disagreement + verify-* + embedding-failed
    def clean(self) -> bool: ...           # no findings
async def ingest(plan: IngestPlan, store: Binnacle, actor: Actor, *, embed_batch: int = 100) -> IngestReport: ...
```

Sequence, exactly:
1. `plan.blocked()` → return a report with the plan's findings; the store is not touched.
2. `await store.migrate()`; then `add_domain(name, "Fleet decision records", actor)` for each plan domain not in `await store.domains()`.
3. `get_many` of all planned UUIDs; `classify` each. `new` → `record_long_term(mapped.new, actor)`. `drifted` → one `file-drift` finding (stored hash, file hash, path); no write. `moved` → listed, no write.
4. Present links: `history(id).links` for each planned UUID that exists, as tuples. For each of `missing_links(...)` in plan order: `supersede(new, old, actor)` or `partially_supersede(new, old, part, actor)`.
5. `InvalidTransition` in step 4 → one `oracle-disagreement` finding (both global ids, kind, the engine's message); stop; no verification, no embed phase; return.
6. Read statuses (`get_many`), links (`history`), counts (`len(by_source(name, tier="long_term", limit=10_000))` per source); append `verify(...)` findings.
7. Embed (D5d, E6): repeat `summary = await store.backfill_embeddings(embed_batch)` and add `summary.embedded` to the total; stop when `summary.embedded == 0` and set `backlog_empty`. `EmbedderError` or `EmbeddingDimensionMismatch` → one `embedding-failed` finding (the error text and the count embedded before it); stop. This step runs after step 6 on each run, with or without `verify-*` findings.

`conftest.py`: a class `FakeEmbedder` with `calls: list[list[str]]` and `fail: bool = False`; `embed` appends its argument to `calls`, raises `EmbedderError("down")` when `fail` is true, else returns one vector of 8 numbers per text, not all zero. Fixtures: `embedder` (a `FakeEmbedder`); `store`: skip when `MERIDIAN_TEST_DSN` is unset; create `Binnacle(BinnacleConfig(dsn=..., schema_name=f"ingest_{uuid4().hex[:12]}", embedder=embedder, embedding_dim=8))`; yield; `aclose()`; drop the scratch schema with `psycopg` (`DROP SCHEMA <name> CASCADE`). `actor` returns `operator()`.

- [ ] **Step 1:** failing tests, each building a plan from in-memory records: `test_first_run_records_and_links` (four-record corpus of Task 5: D ends `superseded`, A, B, C `current`, `history(A).partial_replacers[0].part == "rule 2"`, `report.clean()`); `test_second_run_is_a_no_op` (`recorded == ()`, `linked == ()`, clean); `test_dates_survive` (`decided_at` equals the record date); `test_blocked_plan_touches_nothing` (pass a store whose DSN points at a closed port; no exception).
- [ ] **Step 2:** failing tests: `test_interrupted_run_completes` (**Review Focus 3**: record all four with `record_long_term` directly, then `ingest` → `recorded == ()`, both links in `linked`, `embedded == 4`, clean); `test_drift_skips_one_record_and_continues` (ingest A only; then a plan where A has other bytes and E is new → E recorded, one `file-drift` for A, stored A unchanged); `test_moved_file_is_reported_not_written`; `test_engine_refusal_is_an_oracle_disagreement` (seed `partially_supersede(C, D, "x")`, then ingest the plan where C wholly replaces D → one `oracle-disagreement`, no `verify-*` finding, `embedder.calls == []`); `test_extra_store_row_fails_the_count` (a fifth long-term row with `source="alpha"` → `verify-count`).
- [ ] **Step 3:** failing embed tests: `test_first_run_embeds_each_record` (`embedded == 4`, `backlog_empty`); `test_run_with_no_backlog_does_not_call_the_embedder` (second run: `embedded == 0`, `backlog_empty`, and `len(embedder.calls)` is the same as after the first run); `test_embed_repeats_until_the_backlog_is_empty` (`embed_batch=3` → `embedded == 4`, two embedder calls with 3 and 1 texts); `test_embedder_failure_keeps_records_and_links` (**Review Focus 1**: `embedder.fail = True` → one `embedding-failed` finding, `embedded == 0`, `backlog_empty` is false, the four rows and both links are in the store; then `embedder.fail = False` and a second run → `recorded == ()`, `embedded == 4`, clean); `test_ingested_records_answer_precedent` (after a clean run, `await store.precedent("any question")` returns four hits — the spec's "done" names `precedent`).
- [ ] **Step 4:** run `MERIDIAN_TEST_DSN=postgresql://postgres:postgres@localhost:5432/meridian_test uv run pytest -c packages/meridian-core/pyproject.toml packages/meridian-core/tests/integration/test_ingestion_store.py -v`. Expected: FAIL, `run` not found. (Local database needs `CREATE EXTENSION vector`, as CI does.)
- [ ] **Step 5:** implement `ingest`. Set `version = "0.2.0"` in `packages/meridian-core/pyproject.toml`; run `uv lock` (only that version line changes).
- [ ] **Step 6:** GREEN with the DSN set, then `bash scripts/check.sh python` (`test_schema_boundary` must stay green).
- [ ] **Step 7:** commit `feat(ingestion): record, link, verify and embed against the store`.

### Task 7: `meridian decisions ingest`

**Files:**
- Create: `packages/meridian-cli/src/meridian/adapters/cli/store.py`
- Modify: `packages/meridian-cli/src/meridian/adapters/cli/__init__.py`
- Create: `packages/meridian-cli/tests/conftest.py`, `packages/meridian-cli/tests/test_store.py`, `packages/meridian-cli/tests/test_decisions_ingest_cli.py`
- Modify: `packages/meridian-cli/pyproject.toml` (mypy, version `0.2.0`), `uv.lock`

**Interfaces:**
- Consumes: `run_lint`, `build_plan`, `ingest`, `IngestReport`, `operator`, `EmbedderError`, `SentenceTransformerEmbedder`, `EMBEDDING_DIM`.
- Produces:

```python
# meridian/adapters/cli/store.py
def open_store(dsn: str, *, schema_name: str = "binnacle", embedder: binnacle_core.Embedder | None = None) -> binnacle_core.Binnacle: ...
```

and the subcommand `decisions ingest` with `--registry` (default `DEFAULT_REGISTRY`), `--dsn` (default: environment `MERIDIAN_DSN`), `--dry-run`, `--json`.

Behaviour, exactly:
- `open_store` builds `BinnacleConfig(dsn=dsn, schema_name=schema_name, embedder=embedder or SentenceTransformerEmbedder(), embedding_dim=EMBEDDING_DIM)`. It does no I/O. With no `embedder` argument and no library, `EmbedderError` leaves it (E2).
- mypy for `meridian-cli`: append `:$MYPY_CONFIG_FILE_DIR/../meridian-integrations/src` to `mypy_path` and add the same `sentence_transformers.*` override as Task 2 (E7).
- Reuse `_decisions_lint`'s registry and counts loading by extracting it into one private function used by both commands; the lint's behaviour and messages do not change. Update the module docstring: the command list gains `decisions ingest`, and the sentence about data access names the store.
- Lint findings → print them as the lint does, exit 1, store not opened.
- `--dry-run` → print the plan, never read `--dsn`, never make an embedder; exit 1 when the plan has findings, else 0.
- A blocked plan on a real run → print it, exit 1, store not opened.
- No DSN on a real run → `_could_not_run("no DSN: pass --dsn or set MERIDIAN_DSN")`, exit 2.
- `EmbedderError` from `open_store` → `_could_not_run(str(error))`, exit 2, before any store call.
- `psycopg.OperationalError` or `BinnacleError` from the store → `_could_not_run`, exit 2. No wider `except`.
- One `asyncio.run` per invocation; the store is closed with `aclose()` in `finally`.
- Clean real run → write `decisions-counts.json` with `render_counts(run.report.counts)`; exit 0. Any finding (also `embedding-failed`) → exit 1 and the file is not written.
- Human output: one line per record `"<global id>  <uuid>  <state>  domain=<d>[ (defaulted)]  fields=<names, comma-separated>"` (the state is `-` in a dry run; §6 wants the mapped fields in the plan), one per link `"<new> -> <old>  <kind>[  part: <part>]"`, then findings through `_format_human`, then a summary line `"recorded <n>, linked <n>, embedded <n>[, backlog 0]"` (the last part only when `backlog_empty`).
- `--json`: one object with exactly the keys `mode` (`"dry-run"` or `"ingest"`), `records` (`global_id`, `decision_id`, `state` or `null`, `source`, `domain`, `domain_defaulted`, `path`, `file_sha256`, `fields` = names of the mapped body fields), `links` (`kind`, `new`, `old`, `part`), `recorded`, `linked`, `moved`, `embedded`, `backlog_empty` (both `null` on a dry run), `findings` (through `_as_json`), `clean`.
- The private ingest function takes `schema_name` and `embedder` as keywords (defaults `"binnacle"` and `None`); tests use them. They are not flags.

- [ ] **Step 1:** failing tests without a store (reuse the `fleet` fixture style of `test_decisions_lint_cli.py`): `test_open_store_does_no_io` (`open_store("postgresql://localhost:1/none", embedder=<fake>)` returns a `Binnacle`; this also proves that a class with the adapter's shape passes `BinnacleConfig`'s validation); `test_open_store_accepts_the_real_adapter_class` (`open_store(dsn, embedder=SentenceTransformerEmbedder(load=<fake>))` does not raise); `test_dry_run_prints_the_plan_and_needs_no_dsn` (exit 0, output contains the UUID of `alpha:0001`); `test_dry_run_reports_gaps_and_exits_one`; `test_lint_finding_refuses_ingest`; `test_no_dsn_is_exit_two`; `test_missing_extra_is_exit_two_before_the_store` (**Review Focus 2**: patch `find_spec` in the embedding module to return `None`; `--dsn postgresql://localhost:1/none`; exit 2; stderr contains `uv sync --all-packages --extra embeddings` and no connection error); `test_unreachable_store_is_exit_two` (private function with a fake embedder and DSN `postgresql://localhost:1/none?connect_timeout=2`); `test_json_dry_run_has_the_fixed_keys`.
- [ ] **Step 2:** failing tests with fixtures in `conftest.py`: a fake embedder as in Task 6 but with 1024 numbers per vector, and a synchronous fixture that skips when `MERIDIAN_TEST_DSN` is unset, yields a scratch schema name and drops that schema afterwards: `test_ingest_writes_and_updates_counts` (exit 0, counts file equals `render_counts`, summary line contains `embedded 2, backlog 0` for a two-record fleet); `test_rerun_is_clean` (`embedded 0, backlog 0`); `test_drift_exits_one_and_keeps_counts_file`; `test_embedding_failure_exits_one_and_keeps_counts_file` (**Review Focus 1**: failing fake → exit 1, output contains `embedding-failed`, counts file unchanged; a second run with a working fake → exit 0).
- [ ] **Step 3:** run `uv run pytest -c packages/meridian-cli/pyproject.toml packages/meridian-cli/tests/test_store.py packages/meridian-cli/tests/test_decisions_ingest_cli.py -v`. Expected: FAIL, module and subcommand not found.
- [ ] **Step 4:** implement. Set `version = "0.2.0"` in `packages/meridian-cli/pyproject.toml`; run `uv lock` (only that version line changes).
- [ ] **Step 5:** GREEN, then `bash scripts/check.sh python` and `pre-commit run --all-files`.
- [ ] **Step 6:** commit `feat(cli): meridian decisions ingest`.

### Task 8: Documents

**Files:**
- Modify: `docs/RUNBOOK.md`, `docs/PROJECT.md`, `docs/ARCHITECTURE.md`, `docs/components/decision-ingestion.md`, `CHANGELOG.md`, and `CHANGELOG.md` in `packages/meridian-core`, `packages/meridian-cli`, `packages/meridian-integrations`
- Create: `scripts/ingest-decisions.sh`

- [ ] **Step 1:** `scripts/ingest-decisions.sh`: the same source-directory preflight and scope note as `scripts/lint-decisions.sh`, then `exec uv run meridian decisions ingest --registry decisions-registry.yaml "$@"`. The script does not install the extra.
- [ ] **Step 2:** RUNBOOK section "Decision ingestion (DEC-0008 step 1b)":
  - prerequisites: PostgreSQL with `vector`; `MERIDIAN_DSN`; `uv sync --all-packages --extra embeddings` (a later `uv sync --all-packages` without the flag removes those packages, because `uv sync` is exact; `uv run` does not remove them); the first real run downloads the model (about 2.3 GB) into the Hugging Face cache;
  - always a dry run first; it needs no store and no extra;
  - the exit-code table, with the three causes of exit 2: no DSN, no extra, store not reachable or made with a dimension other than 1024;
  - each finding code and its repair (`mapping-gap`: add a heading or a table row; `invalid-subject`: write the entry as `kind:identifier`; `file-drift`: the stored record stands, a change of mind is a new decision; `oracle-disagreement`: stop and file a defect, do not retry; `embedding-failed`: the records are stored, repair the cause and run again);
  - embeddings: the run embeds every decision in the schema that has no embedding, not only the fleet records; model, revision and dimension are constants in the adapter, and a change of model is a fleet decision plus a re-embed;
  - only Meridian's records have `subjects`, so `by_source` and `relevant` return subject refs for those records only.
- [ ] **Step 3:** spec amendments, only those approved: status line "accepted"; §1 Actor location (D3) and one bullet for the embedder adapter (D5b, D5e); §2 namespace UUID; §3 rows for `subjects`, `cites`, `options_considered` (D6–D8) and the measured corpus size (140 KB, not "roughly 200 KB"); §4 a third phase, embed, after verification (D5d); §5 status filter (D1), drift and moved-file text (D2); §7 count line (D10); §8 the "Embeddings" entry is removed and an entry for the deferred metadata verb is added (D2); §9 OQ-ing-1 resolved.
- [ ] **Step 4:** `docs/ARCHITECTURE.md` (E9): one sentence after the diagram that holds line 75 — an embedding call is not an LLM or agent call (no session, no tools, no reply text), so the embedder adapter in `meridian-integrations` calls its library directly and not through Tradewind; and the word "embedder" in the `meridian-integrations/` comment at line 488.
- [ ] **Step 5:** PROJECT.md step 1b row → `delivered (<date>)` with the caveat that the first real ingest waits for the eleven reasoning headings; root CHANGELOG `[Unreleased]` → `### Added` entry (command, embedder adapter, new dependencies with the reason for each); one `[Unreleased]` entry in each of the three package CHANGELOGs.
- [ ] **Step 6:** `bash scripts/check.sh python` and `pre-commit run --all-files`. Commit `docs(ingestion): runbook, spec amendments, status`.

## After merge (operator, fleet-scoped)

1. `bash scripts/ingest-decisions.sh --dry-run`. Expected with today's corpus (counted from the files, 2026-11-09): eleven `mapping-gap` findings (reasoning), ten mapped records (two of them with a defaulted domain: portolan 0001 and 0002), eleven links (eight partial, three whole), exit 1, nothing written. A record with a gap has no record line, so its domain is not shown yet. This step needs no database and no extra.
2. Review the dry run: fix the eleven records or add table rows (PRs in four repositories); settle OQ-ing-2. The next dry run must show 21 records, eleven defaulted domains (all records of portolan, tradewind and binnacle), eleven links and exit 0.
3. `uv sync --all-packages --extra embeddings`. Expected: 28 more packages (87 in total), among them `torch 2.15.0`.
4. `bash scripts/ingest-decisions.sh` against the real database. The `binnacle` schema must be new or made with dimension 1024; a schema made with 768 gives exit 2. The first run downloads the model. Expected: 21 records, 11 links, verification clean, `embedded 21` or more (more when the schema holds other decisions with no embedding), `backlog 0`, and `decisions-counts.json` holds this run's counts.
5. Follow-up work items, not in this plan:
   - the Binnacle metadata verb with `--accept-drift` and the moved-path update (D2);
   - a typed connection error in binnacle-core;
   - a fleet decision record in the portolan repository for the embedding model (`BAAI/bge-m3`, 1024, library `sentence-transformers`), and the edit of Binnacle's OQ-3/OQ-4 text and of the `Embedder` docstring that names `nomic-embed-text-v1.5` (D5a).
