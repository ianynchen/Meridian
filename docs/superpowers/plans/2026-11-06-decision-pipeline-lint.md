# Decision Pipeline — Front-matter and Lint Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development
> (recommended) or superpowers:executing-plans to implement this plan task-by-task.
> Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** `meridian decisions lint` validates the fleet's 20 decision records as one
addressable corpus, resolving cross-repository references through a registry, and reports
that `portolan:0002` cites `meridian:DEC-0001` which `meridian:DEC-0003` superseded.

**Architecture:** Pure domain types and check functions; an application pipeline that
assembles a corpus from an injected `RecordSource` port; filesystem and YAML adapters; a
CLI command. No database, no LLM, no network. Step C adds Binnacle ingestion over the same
resolved corpus; this plan stops short of it deliberately.

**Tech Stack:** Python ≥3.13, pydantic ≥2.9 for front-matter validation, PyYAML, pytest.
Packages `meridian-core` (domain + application), `meridian-cli`.

**Spec:** [DEC-0008](../../decisions/DEC-0008-bootstrap-and-cli.md) (the bootstrap sequence,
the registry and its exit triggers, cross-repository id form, post-ingestion authority),
[ARCHITECTURE.md](../../ARCHITECTURE.md) §3 (layering) and §6 (layout).

## Global Constraints

- **Layering** (ARCHITECTURE §3, enforced by import-linter): `adapters → application →
  domain`. `domain` imports no YAML, no filesystem, no pydantic-settings — pure types and
  pure functions. Reading files and parsing YAML are adapter concerns.
- **The corpus is 20 records** (17 when planned; portolan grew to 6 and binnacle to 2), not 28: meridian 9, portolan 6, tradewind 3, binnacle 2;
  sextant and waypoint have none of their own. Sextant's 14 ADRs live under `examples/`
  and belong to repositories it *analyses* — they MUST NOT enter the corpus.
- **Global id form** is `<source>:<local-id>` (DEC-0008). A bare reference resolves within
  its own source; a prefixed one resolves across sources.
- **Registry is an allowlist, never a glob.** A glob would have ingested those 14 example
  fixtures.
- **Severities:** `error` and `review`. Both exit non-zero — a stale citation is clearable
  by acknowledgement, so an unclearable warning is not needed and would be ignored.
- Every commit passes `bash scripts/check.sh` and `pre-commit run --all-files`.
- Branch, PR, CI green, then merge. No direct pushes to main.
- Commits end with the trailer `Co-Authored-By: Claude Opus 5 <noreply@anthropic.com>`.

## Decided here, recorded for the executor

**Two scopes, both correct — this is not a CI limitation.** CI checks out one
repository because that is what CI is for, and the fleet is six repositories because that
is what the fleet is. The two facts do not conflict; they describe different scopes:

| Scope | What runs | Where |
|---|---|---|
| repo-scoped | the lint's unit tests, over in-memory fixtures | CI, per PR |
| fleet-scoped | the corpus lint over the real records | wherever the fleet is — the operator's machine |

A fleet-level operation running in a fleet-level context is correct, not a workaround.
Multi-repository checkout in CI and a scheduled multi-checkout workflow were both
considered and **rejected**: each gives a repo-scoped context fleet-scoped powers in order
to work around an input shape that step 1b changes anyway. Once records are ingested, the
corpus lint reads Binnacle rather than a filesystem tree and therefore runs anywhere
Binnacle is reachable; the registry's role shrinks to discovery at ingest time, which only
ever needs to run where the repositories are.

DEC-0008's exit trigger #1 has **not** fired. It concerns the ingester needing to run where
the repositories are *not*; it runs where they are.

**Front-matter schema** (the contract every task works against):

```yaml
---
id: DEC-0003                       # local id; must match the source's declared pattern
title: Binnacle and Portolan serve different pieces; no decision projection
status: accepted                   # proposed | accepted | superseded | withdrawn
date: 2026-11-06                   # ISO 8601 date
deciders: [human:yining]           # each `kind:id`, kind in human|agent|engine
domain: architecture
subjects: [component:binnacle, component:portolan]
supersedes:                        # whole: a bare id. partial: id plus a prose `part`
  - DEC-0001                       #   local or `source:id`; target must be `superseded`
  - {id: DEC-0002, part: the retry threshold}   # target stays `accepted`; no mirror
superseded_by: []                  # mirrors WHOLE replacements only
cites:
  - id: meridian:DEC-0001
    reviewed_against: meridian:DEC-0003   # scalar or list; must cover every current head to clear a stale-citation finding
---
```

**Whole and partial replacement** (inserted as Task 6b; binnacle ADR 0002,
`binnacle/docs/adr/0002-whole-and-partial-replacement.md`). A *ruling* is one position a
decision takes on one question; to *replace* it is for a later decision to take a different
position. A bare `supersedes` id is a **whole** replacement (every ruling; target
`superseded`). A `{id, part}` entry is a **partial** one (some rulings; target stays
`accepted`). `part` is prose, never parsed. `superseded_by` mirrors whole replacements
only, because a non-empty `superseded_by` implies `status: superseded`.

---

### Task 1: Domain types and per-record validation

**Files:**
- Create: `packages/meridian-core/src/meridian/domain/decisions.py`
- Test: `packages/meridian-core/tests/unit/test_decision_records.py`

**Interfaces (produced):**
```python
class Status(StrEnum): PROPOSED; ACCEPTED; SUPERSEDED; WITHDRAWN

@dataclass(frozen=True)
class GlobalId:
    source: str
    local: str
    def __str__(self) -> str: ...          # "meridian:DEC-0003"
    @classmethod
    def parse(cls, raw: str, *, default_source: str) -> "GlobalId": ...

@dataclass(frozen=True)
class Citation:
    target: GlobalId
    reviewed_against: tuple[GlobalId, ...]

@dataclass(frozen=True)
class DecisionRecord:
    id: GlobalId
    title: str
    status: Status
    date: date
    deciders: tuple[Actor, ...]
    domain: str | None
    subjects: tuple[str, ...]
    supersedes: tuple[GlobalId, ...]
    superseded_by: tuple[GlobalId, ...]
    cites: tuple[Citation, ...]
    origin: str                            # the file it came from, for findings

@dataclass(frozen=True)
class Finding:
    code: str                              # e.g. "dangling-reference"
    severity: Literal["error", "review"]
    subject: GlobalId | None
    message: str
    origin: str

def validate_front_matter(raw: Mapping[str, object], *, source: str, origin: str
                          ) -> tuple[DecisionRecord | None, list[Finding]]: ...
```

- [ ] **Step 1: failing tests** — one per rule: required fields present; unknown top-level
      key rejected (catches `supercedes`); `status` outside the set rejected; non-ISO
      `date` rejected; decider not matching `kind:id` rejected; decider with an unknown
      kind rejected; a reference list containing a non-string rejected. Each asserts the
      `Finding.code` and that `DecisionRecord` is `None`.
- [ ] **Step 2: run them** — `uv run pytest -c packages/meridian-core/pyproject.toml
      packages/meridian-core/tests/unit/test_decision_records.py -v`. Expected: import error.
- [ ] **Step 3: implement** the types and `validate_front_matter`. Validation returns
      findings rather than raising: one bad record must not abort a corpus run.
- [ ] **Step 4: GREEN**, then `bash scripts/check.sh`.
- [ ] **Step 5: commit** `feat(decisions): front-matter types and per-record validation`.

---

### Task 2: Corpus assembly and reference resolution

**Files:**
- Create: `packages/meridian-core/src/meridian/domain/corpus.py`
- Test: `packages/meridian-core/tests/unit/test_corpus.py`

**Interfaces (produced):**
```python
@dataclass(frozen=True)
class Corpus:
    records: Mapping[str, DecisionRecord]       # keyed by str(GlobalId)
    def get(self, gid: GlobalId) -> DecisionRecord | None: ...

def build_corpus(records: Sequence[DecisionRecord]) -> tuple[Corpus, list[Finding]]: ...
def resolve_references(corpus: Corpus) -> list[Finding]: ...
```

- [ ] **Step 1: failing tests** — duplicate global id yields `duplicate-id` and keeps the
      first; a bare `supersedes: [DEC-0001]` inside source `meridian` resolves to
      `meridian:DEC-0001`; a cross-source `portolan:0002` resolves; an unknown target
      yields `dangling-reference` naming both ends; a reference to an unregistered source
      yields `unknown-source`.
- [ ] **Step 2–4: RED → implement → GREEN → check.sh.** Resolution happens at validation
      time via `GlobalId.parse(default_source=…)`; this task checks that every resolved id
      exists in the corpus.
- [ ] **Step 5: commit** `feat(decisions): corpus assembly and reference resolution`.

---

### Task 3: Graph checks, including the stale-citation rule

**Files:**
- Create: `packages/meridian-core/src/meridian/domain/checks.py`
- Test: `packages/meridian-core/tests/unit/test_graph_checks.py`

**Interfaces (produced):**
```python
def check_supersession_symmetry(corpus: Corpus) -> list[Finding]: ...
def check_status_consistency(corpus: Corpus) -> list[Finding]: ...
def check_no_supersession_cycles(corpus: Corpus) -> list[Finding]: ...
def check_stale_citations(corpus: Corpus) -> list[Finding]: ...
ALL_GRAPH_CHECKS: tuple[Callable[[Corpus], list[Finding]], ...]
```

Rules, exactly:
- **symmetry** — `A.supersedes` (bare ids, **whole replacement only**) contains B ⟹
  `B.superseded_by` contains A, and the converse. Either direction missing is
  `asymmetric-supersession`. Partial replacements have no mirror and are not checked here.
- **status consistency** — `superseded_by` non-empty ⟺ `status == SUPERSEDED`, and: a
  record named in any whole-replacement claim MUST be `superseded`; a record named **only**
  in partial claims MUST NOT be `superseded`; named in both ⟹ `superseded` (partial claims
  are subsumed). Violations are `status-inconsistent`, one per record.
- **cycles** — depth-first over `supersedes`; a revisit is `supersession-cycle`, naming the
  cycle members. Must terminate on a two-cycle.
- **stale citation** — for each record with `status == ACCEPTED`, for each citation whose
  target has `status == SUPERSEDED`: compute the target's **heads**, the transitive closure
  over `superseded_by` keeping only records whose own `superseded_by` is empty (visited-set
  guarded). `reviewed_against` is a **set** of ids (YAML scalar or list; null is empty).
  Emit `stale-citation` at severity `review` unless `reviewed_against` **covers every
  head**; the message names the citing record, the target and the *uncovered* heads. A
  further supersession changes the head set, so an old acknowledgement stops covering and
  the finding returns; acknowledging only an intermediate superseder never clears it. When
  the chain has a cycle, or the superseded target has no heads, emit nothing: those belong
  to `check_no_supersession_cycles` and `check_status_consistency`, and two findings for
  one cause is noise. There is deliberately no separate divergent-supersession rule: an
  acknowledgement must be able to clear what it acknowledges, and covering all heads is
  how a human settles divergence. `stale-citation` covers wholly-replaced targets only.
- **partially-superseded citation** (Task 6b) — for each `ACCEPTED` record citing a target
  that has partial replacers (found by scanning the corpus for `{id, part}` entries naming
  it) and is not itself `SUPERSEDED`, emit `partially-superseded-citation` at severity
  `review`, naming each uncovered replacer and its `part`, unless `reviewed_against` covers
  the **current** replacer set: a replacer that has itself been wholly replaced is
  substituted by its heads (same head walk); a replacer with a cyclic or head-less chain
  stands for itself. A new partial replacement grows the set and re-raises. A record's own
  partial replacement of its target is not reported to it. Added to `ALL_GRAPH_CHECKS`.

- [ ] **Step 1: failing tests** — one per rule above, plus **the regression fixture that is
      this plan's reason to exist**: three records where `portolan:0002` cites
      `meridian:DEC-0001`, `DEC-0001` is `superseded` by `meridian:DEC-0003`, and no
      `reviewed_against` is set. Assert exactly one `stale-citation` finding naming all
      three. Then add `reviewed_against: meridian:DEC-0003` and assert zero findings. Then
      add a further superseder of DEC-0003 and assert the finding returns.
- [ ] **Step 2–4: RED → implement → GREEN → check.sh.** Cycle detection carries a visited
      set; a two-cycle must not hang (wrap the test in a timeout).
- [ ] **Step 5: commit** `feat(decisions): supersession and stale-citation checks`.

---

### Task 4: The registry and its two detectors

**Files:**
- Create: `packages/meridian-core/src/meridian/domain/registry.py`,
  `packages/meridian-core/src/meridian/application/ports.py` (add `RecordSource`)
- Test: `packages/meridian-core/tests/unit/test_registry.py`

**Interfaces (produced):**
```python
@dataclass(frozen=True)
class Source:
    name: str
    path: str                 # relative to the fleet root
    id_pattern: str           # regex, e.g. r"DEC-\d{4}" or r"\d{4}"
    last_count: int | None

@dataclass(frozen=True)
class Registry:
    fleet_root: str
    sources: tuple[Source, ...]
    known_empty: tuple[str, ...]      # repos deliberately carrying no decisions

class RecordSource(Protocol):                      # application port
    def discover(self, source: Source) -> Iterable[tuple[str, str]]: ...   # (origin, text)
    def siblings_with_decisions(self, fleet_root: str) -> Iterable[str]: ...

def check_count_floor(source: Source, found: int) -> list[Finding]: ...
def check_unregistered_siblings(registry: Registry, seen: Sequence[str]) -> list[Finding]: ...
```

Rules:
- **count floor** — `found < source.last_count` is `source-shrunk`, naming both numbers.
  `last_count is None` (first run) passes.
- **unregistered sibling** — a sibling repository with a **top-level** `docs/decisions` or
  `docs/adr` that is not a registered source is `unregistered-source` (matched on the
  first segment of each source's `path`). A `known_empty` repo that carries decisions is
  flagged too, with a distinct message: `known_empty` is a declaration, and a violated
  declaration is exactly what should surface. Top-level only, which is what keeps sextant's
  `examples/*/docs/adr` out without an exclusion list; record that reason in a comment.

- [ ] **Step 1: failing tests** — count floor passes on first run, passes on equal, fails on
      fewer; unregistered sibling detected; a `known_empty` repo acquiring decisions is
      detected; a nested `examples/*/docs/adr` is NOT detected.
- [ ] **Step 2–4: RED → implement → GREEN → check.sh.**
- [ ] **Step 5: commit** `feat(decisions): source registry and its detectors`.

---

### Task 5: Adapters and the application pipeline

**Files:**
- Create: `packages/meridian-core/src/meridian/adapters/record_files.py`,
  `packages/meridian-core/src/meridian/application/decision_lint.py`
- Test: `packages/meridian-core/tests/unit/test_decision_lint.py`,
  `packages/meridian-core/tests/integration/test_record_files.py`

**Interfaces (produced):**
```python
class FilesystemRecordSource:                      # implements RecordSource
    def __init__(self, fleet_root: Path) -> None: ...

def load_registry(text: str) -> tuple[Registry, list[Finding]]: ...   # YAML → Registry
def render_registry(registry: Registry) -> str: ...                   # for count updates

def lint_corpus(registry: Registry, source: RecordSource) -> LintReport: ...

@dataclass(frozen=True)
class LintReport:
    findings: tuple[Finding, ...]
    counts: Mapping[str, int]        # per source, for the floor update
    def worst_severity(self) -> Literal["error", "review"] | None: ...
```

- [ ] **Step 1: failing tests** — `lint_corpus` with a stub `RecordSource` runs every check
      and aggregates findings in a deterministic order (severity, then code, then subject);
      front-matter splitting handles a file with no front matter, with unterminated front
      matter, and with CRLF line endings; the filesystem adapter reads a temp tree and
      ignores non-markdown files.
- [ ] **Step 2–4: RED → implement → GREEN → check.sh.** `lint_corpus` MUST NOT read the
      filesystem itself — it takes the port, which is what lets every check test stay
      in-memory.
- [ ] **Step 5: commit** `feat(decisions): filesystem adapter and lint pipeline`.

---

### Task 6: The CLI command

**Files:**
- Modify: `packages/meridian-cli/src/meridian/cli/__init__.py` (replace the placeholder
  `lint` that exits 3)
- Test: `packages/meridian-cli/tests/test_decisions_lint_cli.py`

**Interface:** `meridian decisions lint [--registry PATH] [--json] [--update-counts]`

- Exit **0** no findings; **1** any finding (both severities — acknowledgement is the way to
  clear a `review`); **2** usage or registry error.
- Human output groups by source, one line per finding: `severity code subject — message`.
- `--json` emits the findings array for later machine consumption.
- `--update-counts` rewrites the registry's `last_count` values after a clean run only.

- [ ] **Step 1: failing tests** — exit codes for clean, review-only, error, and bad
      registry path; `--json` parses and carries every field; `--update-counts` is refused
      when findings exist.
- [ ] **Step 2–4: RED → implement → GREEN → check.sh.**
- [ ] **Step 5: commit** `feat(cli): meridian decisions lint`.

---

### Task 6b (inserted): Whole and partial replacement

Inserted between Tasks 6 and 7 after surveying the fleet's real records: every replacement
relationship among them is partial and none is whole (meridian `DEC-0003` replaces only
`DEC-0001`'s projection ruling; portolan `0002` and `0004` each replace part of `0001`), so
the whole-only model could not record them without asserting falsehoods. The definition is
binnacle ADR 0002; this task implements it over front matter (`PartialReplacement`,
`DecisionRecord.supersedes_partial`, the status invariants, and
`check_partially_superseded_citations` with code `partially-superseded-citation`). Task 7
therefore records partial replacement as `supersedes: [{id, part}]`, not as a `cites` edge.
Commit `feat(decisions): whole and partial replacement`.

---

### Task 6b/6c (INSERTED): whole and partial replacement, and the date rule

Inserted after Task 6 because surveying the real records showed **every** replacement
relationship among the fleet's 20 decisions is partial and none is whole, so the migration
could not have recorded any of them truthfully. Canonical definition: binnacle
`ADR 0002`, widened to all node kinds by portolan `FLEET-0001`.

- **Whole replacement** — `supersedes: [X]`, no part named. X's status MUST be
  `superseded`.
- **Partial replacement** — `supersedes: [{id: X, part: "<prose>"}]`. X stays `accepted`,
  remaining the authority for what was untouched. `part` is prose; nothing parses it.
- `superseded_by` mirrors **whole** replacements only — partial is recorded once, on the
  replacing record, because a non-empty `superseded_by` is what implies `superseded`.
  Partial replacers are derived by scanning the corpus.
- New finding `partially-superseded-citation` (severity `review`), clearing through the
  existing `reviewed_against` covering mechanism.
- **The date rule.** A replacement enters a citation's required set only when it is dated
  **strictly after** the citing record. A replacement that predates a record was context
  its author had; one arriving later is new information, which is what "stale" means.
  Found by the real data: portolan `0002` and `0004` each cite `0001` *and* each partially
  replace it, so without this rule the lint demanded that `0002` acknowledge a record from
  its own future. The rule also subsumes the self-exclusion — a record cannot postdate
  itself — so that special case was deleted.
- A record partially replacing **itself** is refused (`invalid-reference`). So is a
  **mutual** partial pair — A replaces part of B while B replaces part of A —
  reported as `mutual-partial-replacement` (error). Replacement is defined over
  primitives in binnacle `ADR 0002`: it needs a ruling that **was in force** and a later
  decision taking a different position on the question that ruling answered. For two
  records that each replace part of the other, neither was ever in force before the other,
  so replacement between them is **undefined**, not merely rare. Records written together
  partition scope; they do not replace each other. Dates are irrelevant to the refusal: a
  shared `date` never made the pair coherent, it only made the field too coarse to show
  which record came first. One finding per pair (the pair is the defect; neither half is
  individually at fault), subject the lexicographically smaller id, naming both records
  and both parts, because the repair is to delete one of the two declarations.
  **One-directional** same-day partial replacement stays legal — a decision written in the
  morning and partly replaced that afternoon is real, and `date` cannot distinguish it.
- `accepted` here maps to binnacle's `current`; same concept, two vocabularies.

---

### Task 7: Migrate the 20 real records and prove the finding

**Files:**
- Create: `decisions-registry.yaml` (fleet root is `..` from meridian)
- Modify: front matter of all 20 records across four repositories

**This is the acceptance task.** Each repository's records are migrated in that
repository, on its own branch and PR, because no repository takes direct pushes to main.

- [ ] **Step 1:** write `decisions-registry.yaml` — sources meridian (`DEC-\d{4}`),
      portolan (`\d{4}|FLEET-\d{4}` — the fleet series lives there and a bare `\d{4}`
      would reject `FLEET-0001`), tradewind (`ADR-\d{4}`), binnacle (`\d{4}`, path
      `docs/adr`);
      `known_empty: [sextant, waypoint]` with a comment recording that sextant's
      `examples/*/docs/adr` are fixtures of analysed repositories.
- [ ] **Step 2:** migrate meridian's 9 records (the binnacle-shaped table already carries
      most fields; `cites` comes from the prose "Supersedes / superseded by" sections and
      the inline cross-references). Keep the prose; front matter is additive.
- [ ] **Step 3:** migrate portolan's 4, tradewind's 3, binnacle's 1 — three further PRs.
      Tradewind's inline `Date · Status · Drives` line and binnacle's ADR shape both map by
      hand; no format adapters (they would be used once and maintained forever).
- [ ] **Step 4: the acceptance check** — run `meridian decisions lint` over the real fleet
      and assert the output contains exactly the expected `stale-citation`:
      `portolan:0002` cites `meridian:DEC-0001`, superseded by `meridian:DEC-0003`.
      **If this finding does not appear, the implementation is wrong, not the record.**
      Record the full output in the task report.
- [ ] **Step 5:** resolve it the intended way — add `reviewed_against: meridian:DEC-0003`
      to portolan 0002's citation, confirm the run goes clean, then `--update-counts`.
- [ ] **Step 6: commit** per repository; `docs: decision front matter` in each.

---

### Task 8: Wire it into the local gate and document it

**Files:**
- Modify: `scripts/check.sh`, `docs/PROJECT.md`, `CHANGELOG.md`
- Create: `docs/RUNBOOK.md` (GUIDELINES §5 names it; this is its first entry)

- [ ] **Step 1:** add the lint's **unit tests** to `check.sh` (they already run via pytest).
      The real-corpus run is fleet-scoped and belongs in a separate
      `scripts/lint-decisions.sh`, whose header states the scope distinction: `check.sh`
      gates this repository, that script checks the fleet, and conflating them would make a
      repo-scoped gate depend on five repositories it has no business knowing about.
- [ ] **Step 2:** RUNBOOK's first entries — how to run the corpus lint; that a
      `stale-citation` is cleared by `reviewed_against` rather than by editing the
      superseded record; that `--update-counts` only follows a clean run.
- [ ] **Step 3:** PROJECT.md marks step 1 delivered and names step C (Binnacle ingestion)
      next; CHANGELOG `[Unreleased]`.
- [ ] **Step 4: commit** `docs: decision lint runbook and delivery status`.

---

## Self-Review

**Spec coverage.** DEC-0008's step 1 ("structured front-matter on decision records,
deterministic lints over it, ingestion into Binnacle on merge") is covered except
ingestion, which is step C by design. The registry's two detectors are Task 4; the
`<source>:<local-id>` form is Task 1; the post-ingestion authority rule needs ingestion and
is therefore out of scope here — its hash-drift lint belongs to step C.

**Placeholder scan.** Clean. Every task names its files, its produced interfaces and its
test cases. The one deliberately unspecified value is each source's `id_pattern`, which
Task 7 Step 1 fixes from the real records.

**Type consistency.** `GlobalId`, `Finding`, `DecisionRecord`, `Corpus`, `Source`,
`Registry`, `RecordSource` and `LintReport` are each defined once, in the task that
produces them, and referenced by name thereafter. `Actor` is reused from the existing
domain rather than redefined.

**No known gap on the scope question.** The corpus lint is fleet-scoped and runs where the
fleet is; the unit tests are repo-scoped and run in CI. Step 1b moves the corpus into
Binnacle, after which the fleet-scoped check no longer needs a filesystem view of six
repositories at all. Nothing here is deferred work.
