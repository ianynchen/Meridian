# Component: decision ingestion (DEC-0008 step 1b)

**Status: draft for review.** The design for ingesting the fleet's decision
records into Binnacle's long-term tier. Composes contracts that already exist —
DEC-0008 (registry, global identity, detectors, authority-after-ingestion),
binnacle ADR 0002 (whole and partial replacement, shipped in binnacle-core),
FLEET-0002 (what retires when, the oracle rule) — and settles only what none of
them settled: where the ingester lives, how fleet front matter maps onto
`binnacle_core`'s API, idempotency and re-run semantics, and what the oracle
comparison concretely diffs.

Done looks like: the fleet corpus queryable in Binnacle (`history`, `relevant`,
`precedent` over real records), re-running a no-op, and the post-ingestion
verification pass (§7) clean. The oracle comparison and the RUNBOOK's narrowing
condition wait for the M3 widening, which brings the citation tables they need.

---

## 1. Placement

- **Application logic** in `meridian.application.ingestion` (meridian-core):
  pure orchestration over the existing corpus loader
  (`meridian.domain.corpus.build_corpus` / `resolve_references`) and
  `binnacle_core`'s public client. No new parser: the lint's loader is the
  reader, which is what keeps the two incapable of disagreeing about what a
  record says.
- **Surface**: `meridian decisions ingest` in meridian-cli, beside
  `meridian decisions lint` — operational tooling, which DEC-0010 explicitly
  keeps in the CLI (what is re-deferred is the CLI as a *pipeline* surface).
  Fleet-scoped like the lint: it runs where the fleet is checked out, never in
  repo-scoped CI (`scripts/lint-decisions.sh`'s scope note applies verbatim).
- **Store access**: `binnacle_core.Binnacle(BinnacleConfig(...))` as an
  embedded module through its public client only (DEC-0004 rule 2). The DSN
  comes from a `--dsn` flag or `MERIDIAN_DSN`; there is no config file yet and
  this does not create one.
- **Actor**: the operator, `human:ianynchen`, constructed at the CLI boundary —
  the one-Actor-site rule (DEC-0004 rule 6) applies when `meridian-router`
  exists; until then the CLI is the process's only entry and constructs it in
  one place. The id is **one named constant in meridian-cli**, not a flag, an
  environment variable or a lookup. It is a self-asserted claim: binnacle-core
  validates an Actor's kind and nothing else, so no source available today
  would authenticate it, and a constant is the simplest honest form for a
  single-operator fleet. It is replaced, not extended, when either a second
  operator appears or meridian-web's session identity exists to construct the
  Actor from. `record_long_term` and the link acts are human-only in
  binnacle-core, which is correct: ingestion is a human act performed on
  already-ratified records. The record's own `deciders` are content, not the
  acting identity.

## 2. Identity

- A record's global id is `<source>:<local-id>` (DEC-0008). Its Binnacle
  `decision_id` is **UUIDv5 over a fixed namespace UUID + the global id**,
  passed as `NewDecision.decision_id`. Deterministic ids make every re-run
  address the same rows — idempotency falls out of identity rather than being
  bolted on.
- The namespace UUID is a constant in `meridian.application.ingestion`,
  recorded in this spec once minted. Changing it would re-mint the corpus and
  is forbidden short of a decision record.
- `NewDecision.source` carries the registry source name (`meridian`,
  `portolan`, `tradewind`, `binnacle`); `metadata` carries the global id, the
  repository-relative file path, and the **file content hash** (sha256 over the
  file bytes) — the hook for DEC-0008's "ratified record whose file drifted"
  lint and for re-run skip detection. `NewDecision.content_hash()` is
  Binnacle's own canonical hash and is not a substitute: it hashes the mapped
  fields, not the file.

## 3. Field mapping

Front matter is already schema-valid when ingestion runs (§5 runs the lint
first), so mapping is total on the structured fields:

| Front matter / body | `NewDecision` | Rule |
|---|---|---|
| `date` | `decided_at`, `valid_from` | asserted at the record's own date, never ingestion time — FR-5.6's rule, one layer down |
| `domain` | `domain` | absent → `architecture`, recorded as `metadata.domain_defaulted: true`; every domain used is created first via `add_domain` (human act, once) |
| `deciders`, `status`, `title`, `id` | `metadata` | status is **not** written — a record ends `superseded` only through its replacer's link (§4); the lint's `status-inconsistent` check already guarantees corpus agreement |
| `supersedes` (bare ids) | *deferred to §4* | whole replacement links |
| `supersedes` ({id, part}) | *deferred to §4* | partial replacement links |
| `cites` | `refs` where `Ref`'s shape fits, else `metadata.cites` | resolve the shape question at implementation against `binnacle_core.Ref`; never silently dropped |
| `reviewed_against` | `metadata.reviewed_against` | the staleness acknowledgement set (FLEET-0002 §3), kept losslessly for the citation tables when they land |

Body sections map by a **heading-synonyms table**, because the repos predate
one template (DEC-0008: "some repos' decision records need mapping into the
Binnacle shape"):

| `NewDecision` field | Accepted headings |
|---|---|
| `scenario` (required) | Scenario · Context · The question |
| `outcome` (required) | Outcome · Decision · The decision |
| `reasoning` (required) | Reasoning · Rationale · Why (ranked) |
| `consequences` | Consequences · Consequences and risks · Risks accepted |
| `options_considered` | Options considered · Alternatives rejected · What was evaluated |
| `metadata.revisit_trigger` | Revisit trigger · Revisit when |

The revisit trigger is general — 15 of the 21 records carry one — but it stays
in metadata for now, per FLEET-0001's rule: properties stay untyped until the
first query needs to filter on one. Promotion to a typed binnacle-core field is
additive when that day comes.

**Nothing is lost**: `metadata.body_markdown` carries the complete markdown
body of every record, so record-specific sections ("Ontology scope", "What
stands from DEC-0008") survive in the store, a later better mapping needs no
re-ingest, and full-text search over the corpus stays possible. The whole
corpus is roughly 200 KB, so the duplication costs nothing that matters.

A record with no heading matching a **required** field is an ingestion
finding naming the record and the field — never a guess, never an empty
string. The expected fixes are in the records (adding a heading) or, where a
source's convention is genuinely different, a row in this table — both
reviewable diffs. `--dry-run` (§6) exists to surface the complete mapping
before anything is written.

## 4. Ordering and links

Two phases, so link targets always exist:

1. **Record**: every corpus record via `record_long_term`, with
   `NewDecision.supersedes` left empty — links are phase 2, uniformly, rather
   than some inline and some not.
2. **Link**, in a deterministic order (sorted by replacer id): `supersede(new,
   old)` for whole edges, `partially_supersede(new, old, part)` for partial
   edges, `supplement` if any source ever declares one (none does today).

Deterministic UUIDs make phase 2 independent of phase 1's insert order.
binnacle-core's own guards (`InvalidTransition` on self-replacement, mutual
partials, whole-and-partial pairs) should never fire on a lint-clean corpus —
if one fires, **abort and report it as an oracle disagreement**: the lint and
the engine have different semantics, which is exactly the defect class
FLEET-0002 §4 exists to catch, and it outranks finishing the run.

## 5. Idempotency, re-runs, and drift

- **Pre-flight**: run the fleet lint first; any finding (exit 1) or unusable
  registry (exit 2) refuses ingestion. The count-floor and
  unregistered-sibling detectors therefore gate ingestion exactly as they gate
  the lint. First use runs `Binnacle.migrate()` before anything else.
- **Status filter**: only records with `status: accepted` are ingested. A
  record with any other status is skipped and reported — a non-accepted record
  must never become a current long-term row.
- **Skip unchanged**: a decision whose deterministic UUID already exists with
  the same `metadata` file hash is skipped silently. Same UUID, same hash, new
  file path updates `metadata.path` only — a moved file is not drift.
- **Drift is a finding, with an explicit exit**: same UUID, different file
  hash **skips that record and reports it; the run continues** — one drifted
  file must never block new records from entering the store. The stored
  content never changes either way (DEC-0008's authority ruling: the file of
  an ingested record is a historical artifact; a change of mind is a new
  decision, and binnacle-core deliberately has no content-mutation API).
  Cosmetic drift (a typo fix) is cleared by a recorded human act:
  `meridian decisions ingest --accept-drift <global-id>` re-pins the stored
  file hash and appends who, when, old hash and new hash to
  `metadata.hash_acknowledgements` — the `reviewed_against` idiom, applied to
  files. A meaningful edit acknowledged this way stays traceable through the
  recorded hashes and git history, but the honest repair for one is a new
  decision record.
- **Links are reconciled, not re-fired**: phase 2 reads `history(decision_id)`
  first and applies only links not already present, so a run interrupted
  between phases completes on re-run.
- **Counts**: `decisions-counts.json` is updated only after a fully clean
  ingest, same discipline as `--update-counts` on the lint.

## 6. Modes

- `--dry-run` — load, map, and print the full plan (per record: global id →
  UUID, mapped fields, defaulted domains, links, gaps) with no store touched.
  The first run over the real corpus is a dry run reviewed by the operator.
- default — ingest as specified above.
- `--json` — machine-readable report, same shape discipline as the lint.

## 7. Verification now; the oracle at M3

**The post-ingestion verification pass is part of step 1b** and runs at the end
of every ingest. It asserts the store state against the corpus, through the
public read API only:

- every record the corpus wholly replaces is `superseded` in the store, and
  nothing else is;
- every record the corpus only partially replaces is `current`;
- every whole, partial and supplement link in the corpus is present on
  `history()`, with its `part` text, and no extra link exists;
- per-source counts in the store match `decisions-counts.json`.

Any mismatch fails the run loudly. This checks the *ingestion*, not staleness
semantics — it needs nothing Binnacle does not already have, and it settles
what former OQ-ing-3 asked (the `superseded_by` cross-check is the first
bullet).

**The oracle comparison (FLEET-0002 §4) is deliberately M3 work.** Its two
staleness checks (`stale-citation`, `partially-superseded-citation`) need the
`citation` and `citation_acknowledgement` tables (FLEET-0002 §3) and a
staleness candidate query in the discovery sweep — Binnacle schema work that
belongs to the FLEET-0001 widening, not to ingestion. Until the oracle exists
and passes, the file lint keeps its graph checks (the narrowing condition stays
honestly unmet), the store is authoritative where the two overlap (FLEET-0002
§5), and the raw material is already in place: `cites` and `reviewed_against`
are preserved losslessly at ingest, so populating the citation tables at M3 is
a backfill from metadata, not a re-ingest. Scope note for M3: the comparison
covers Job B (graph coherence) only — the file-shape and field codes are
unrepresentable as rows, so there is nothing of theirs to compare; the Python
lint remains the reference oracle and its test suite becomes the oracle's.

## 8. Out of scope

- **The FLEET-0001 widening** (node catalog, document/section/entity kinds):
  this component writes decisions through today's decision-shaped API; it is
  M3's workload, not a dependency of this one.
- **Publication** (each repo publishing its decisions): the registry remains
  the discovery mechanism until a DEC-0008 exit trigger fires.
- **Continuous ingestion** (on-merge hooks): manual runs are proportionate at
  the current decision rate; a hook is a later convenience.
- **Decisions authored in Meridian's gates** (FR-2.6): those go straight to
  the store and never pass through this path.
- **Embeddings**: `precedent()` needs embeddings, which `backfill_embeddings`
  fills asynchronously through a configured `Embedder`. Ingestion does not
  require one; running the backfill is a follow-up step with its own
  configuration, named here so the gap is a plan item and not a surprise.

## 9. Open questions

- **OQ-ing-1** — `Ref` shape for `cites`: map into `refs` or hold in
  `metadata` until the shape is confirmed against binnacle-core.
- **OQ-ing-2** — domain taxonomy: `architecture` as the single initial domain,
  or one per repo? Settle at the dry-run review, where the real distribution
  is visible.
- ~~OQ-ing-3~~ — **resolved**: the §7 verification pass cross-checks statuses
  and links against the corpus as part of every run.
