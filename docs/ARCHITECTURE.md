# ARCHITECTURE

Design decisions, technology choices, extension points and C4 views for
Meridian. Consistent with [REQUIREMENTS.md](REQUIREMENTS.md) (GUIDELINES §5);
where this document and an FR disagree, the FR wins.

**Scope: the MVP spine.** Per
[DEC-0005](decisions/DEC-0005-mvp-without-portolan-outbox.md) the first release
ships without graph ingestion (the `FLEET-0001` Binnacle widening is the fast
follow), behind an ingestion outbox. Deferred surfaces are named
in §7 rather than designed here.

---

## 1. Architectural Position

Meridian is the document pipeline of the product line, and the portal through
which the product line is used. It turns product requirements into designs and
designs into work orders, gating every transition, and it is the single UI over
the decision record and (from the fast follow) the knowledge graph.

### Principles

- **P-1 — Gates are mechanical first.** Every gate runs deterministic lint,
  then recorded checks, then a model review, then a human decision (NFR-4). A
  model's opinion is never the deciding input, and a pass in one layer is never
  reported as a pass in another (FR-3.6).
- **P-2 — The structured part is the contract.** Prose is for humans; gates,
  diffs and coverage lints read only the schema-validated structured items
  (FR-1.3). No gate parses narrative.
- **P-3 — Typed content with durable block ids is the storage format.** The
  typed content (blocks carrying authored markdown and frozen normalized text)
  is what is stored, and its canonical normalized serialization is what is
  hashed at ratification (FR-1.8). Markdown is rendered from it; the normalized
  rendering, with `<!-- mdid:… -->` markers, is frozen into the outbox payload
  at ratification. Block identity therefore exists from the first document, and the collaborative-editing decision (OQ-1) stays deferrable.
- **P-4 — Custody is not topology.** Binnacle owns the store — decisions,
  business rules, and document and entity relationships in one vocabulary
  (Portolan `FLEET-0001`, superseding
  [DEC-0003](decisions/DEC-0003-separate-custody-no-projection.md)'s split
  custody). Meridian joins it and owns none of it, even though for the MVP it
  runs in this process
  ([DEC-0004](decisions/DEC-0004-embedded-modules.md)).
- **P-5 — Meridian is the attestation point.** It authenticates the operator
  and constructs the attesting `Actor` in exactly one place; embedded modules
  trust it absolutely, so nothing else may build one (NFR-7, DEC-0004 rule 6).
- **P-6 — Degrade visibly.** A missing grounding source is reported as a gap,
  never synthesised around and never silently omitted (FR-2.1).
- **P-7 — Meridian supervises documents, never code.** Execution supervision
  is Waypoint's; a work order becomes a ticket and the outcome comes back
  ([DEC-0002](decisions/DEC-0002-meridian-waypoint-division.md), FR-4.4).

### What Meridian is not

Not an issue tracker (FR-4.1), not a decision store, not a knowledge graph, not
an execution supervisor, and — for the MVP — not a real-time collaborative
editor (§5 of REQUIREMENTS).

---

## 2. Context (C4 L1)

```mermaid
graph TB
    operator["Operator (human)<br/>authors, reviews, ratifies"]
    agents["Agents<br/>author suggestions, pull context"]
    meridian["<b>Meridian</b><br/>document pipeline + portal<br/><i>embeds Binnacle</i>"]
    pg[("PostgreSQL 18 + pgvector<br/>schemas: meridian · binnacle")]
    tradewind["Tradewind<br/>(library) LLM + agent invocation"]
    sextant["Sextant<br/>(library) ACTUAL architecture from code"]
    tracker["GitHub Issues<br/>(Jira · Plane later)"]
    waypoint["Waypoint<br/>execution supervision, local repo"]

    operator -->|UI over HTTPS, Tailscale-restricted| meridian
    agents -->|MCP + REST| meridian
    meridian --> pg
    meridian -->|every LLM and agent call| tradewind
    meridian -->|re-derive, diff| sextant
    meridian -->|work orders become tickets| tracker
    tracker -->|status flow-back| meridian
    waypoint -->|consumes tickets, reports outcome| tracker
```

An embedding call is not an LLM or agent call (no session, no tools, no reply text),
so the embedder adapter in `meridian.adapters.integrations` calls its library directly and
not through Tradewind.

Binnacle does not appear as an external system: it is a library inside the
Meridian process (§3, §6).

---

## 3. Components (C4 L2)

```mermaid
graph TB
    subgraph ui["meridian-ui (TypeScript)"]
        shell["App shell · editor · gate views · decision & graph views"]
    end
    subgraph router["meridian-api (adapters)"]
        rest["REST API"]
        mcp["MCP surface (all three modules)"]
        bnmount["mounted binnacle-router<br/>make_router(binnacle, get_actor)"]
    end
    subgraph app["meridian-app (application)"]
        gates["Gate pipeline"]
        lints["Deterministic lints"]
        authoring["Authoring · revisions · threads"]
        planning["Work orders · coverage lints"]
        development["Development · coding runs"]
        projects["Projects · system, dependencies, progress"]
        outbox["Outbox writer"]
        identity["Identity → the one Actor factory"]
        assistants["Assistants (Tradewind, called directly)"]
    end
    subgraph domain["meridian-domain (pure)"]
        model["Documents · blocks · structured parts · delta · findings"]
        templates["Templates · schemas · lint rules"]
    end
    subgraph adapters["adapters"]
        store["Postgres store (meridian schema)"]
        trackers["IssueTracker port<br/>Plane adapter · GitHub adapter"]
        clones["Git clones<br/>(work_dir)"]
        sxt["Sextant adapter"]
    end
    subgraph embedded["embedded modules"]
        bn["binnacle-core"]
    end

    shell --> rest
    rest --> gates & authoring & planning & projects
    projects --> development & store
    mcp --> app
    gates --> lints & assistants & store
    gates --> bn
    authoring --> store
    planning --> trackers & store
    development --> clones & store
    outbox --> store
    app --> domain
    adapters --> domain
    gates --> identity
    bnmount --> bn
    identity --> bnmount
```

### Layering, and the contracts that enforce it

`adapters → application → domain`, as in the sibling repos. `domain` imports no
driver and no module. The **architectural test framework is import-linter**
(GUIDELINES §5.2), with these contracts:

| Contract | Rule |
|---|---|
| layers | `meridian.adapters` → `meridian.application` → `meridian.domain` |
| domain is pure | `meridian.domain` may not import `psycopg`, `yoyo`, `fastapi`, `binnacle_core` |
| application is driver-free | `meridian.application` may not import `psycopg` or `yoyo` |
| runner chain | in `meridian.application.assistants`: `runner` → `review`, `revise`, `consistency`, `verbs` (independent of each other) → `passes` → `sessions` → `actions.table` → the entries `actions.writing`, `plans`, `design`, `details`, `low_level` (independent of each other) → `actions.rounds` → `actions.content` → `actions.base` |
| application order | in `meridian.application`: `improvement` → `projects` → `development` → `tickets`, `assistants`, `placement` → `decisions` → `authoring`, `systems`, `domains`, `review_quality` → `sweep` → `ingestion` → `docmodel`, `decision_lint` → `ports`, `subjects`, `identity`, `strict_yaml`, `trackers`, `request_cache`; names in one group do not import each other, and a new package must get a place (DEC-0027) |
| projects reads the stages, and writes its own tables only | `application/projects` (MERIDIAN-277, MERIDIAN-276) is above `development`, which does not know it. `progress.py` with `facts.py` and `ready.py` is one pure function: the facts of a project give its state, its stages, where it is, what waits on the owner and the next step. `overview.py` (`ProjectsOverview`) collects the facts of all projects, `system.py` calculates the system of a project (nothing is stored), and `service.py` (`ProjectsService`) has the acts of a person. It writes `project` and `project_dependency` only; "New project" also writes the PRD and a new system, in the same transaction. A mark pauses the development through `DevelopmentService.halt`. Two functions go the other way, and `meridian serve` connects them: `ProjectsService.hold` (development asks it before a start: a marked project starts nothing) and `ProjectSystems.name_for_document` (the runner puts the system's name in its prompts) |
| placement knows two ports only | `application/placement` (the placement step, MERIDIAN-229) is a state machine over two writes: the ratification (authoring) and the planned entries (Systems). State A: ratified, Systems has no record. State B: Systems has the record. It repeats the second write until state B. It stores no state: the two ports give it (it keeps only the last error of a failed try in memory). It knows authoring and Systems only through `RatifiedDesigns` and `Planner` (`placement/ports.py`); `meridian serve` connects them |
| domains is the only writer of a person's acts on the domain registry | `application/domains` (MERIDIAN-220) holds the proposals for new decision domains and writes Binnacle's domain registry for a person's acts (`add_domain` at approval, `update_domain` for a changed definition), and only a human `Actor` does. Two other places add a domain: `ingestion/run.py` adds the domain of each ingested decision file, and `meridian serve` (`adapters/cli/serve.py`) adds the default domain `architecture` at start-up. `DomainsService` knows Binnacle only through `DomainBinnacle` (`domains/ports.py`) and the store through `DomainProposalStore`. `sweep` is below it and reaches it only through the Protocol `DecisionDomains` (`application/ports.py`: `known`, `propose`, `targets`); `meridian serve` connects them |
| decisions is the only promoter | `application/decisions` (MERIDIAN-231) holds `DocumentScopes` (the system and modules a document offers to its decisions), `ScopeCatalog` (what a decision can apply to: everything, or the registered systems and modules by id), `RunDecisions` (the promoted decisions that a run reads: by its scope, and by its kind of work, design or code), `WaitingDecisions` (the decisions that wait, with the stored proposal, and the promoted decisions a relation can name) and `Promoter` (one Binnacle `promote_refined` call with scope, domain and relation; `replaces`, `supplements` and `partially_replaces` go in the same call, Binnacle 0.7.0). `sweep` stores the proposal and has `promoted_for`; it has no promote any more. `DecisionRecorder` records a decision that a person writes by hand (MERIDIAN-239). See `docs/components/promotion-flow.md` and `docs/components/decisions-pages.md` |
| the authoring parts are free of AuthoringService | `authoring.content`, `evidence`, `plan_review`, `queue`, `reads`, `research` and `runs` do not import `authoring.service` |
| development and tickets are free of AuthoringService | `development` and `tickets` do not import `authoring.service` directly; an AST test also refuses the name `AuthoringService` there and keeps each `Protocol` equal to the calls of its package |
| **modules via client only** | nothing may import `binnacle_core.adapters` — DEC-0004 rule 2 |
| one attestation site | only `meridian.application.identity` may construct `Actor` (enforced by a grep-based test; import-linter cannot express it) |
| no private name across packages | no module imports a name with a leading underscore from another layer, or from another package of `meridian.application` or `meridian.adapters` (an AST test) |
| no decision on the name of an action | no Python code outside `assistants/actions/` compares a run's `verb` or an `action` with the name of an action, or looks a value up by it; a question about a past run uses `RunRow.is_a` (an AST test, DEC-0028) |
| Meridian uses the OTEL API; Tradewind sets up the SDK | no module of `meridian-core` or `meridian-api` imports `opentelemetry.sdk` or `opentelemetry.exporter`; they use `opentelemetry-api` only. `meridian-cli` imports neither the SDK nor `langfuse` itself: `start_telemetry` calls Tradewind's `setup_telemetry`, which loads them only when an address is set (an AST test). It also turns on the standard package that measures the machine (`opentelemetry-instrumentation-system-metrics`), only when metrics go out |
| no question which ticket system is used | no Python code outside `adapters/integrations/ticket_systems.py` compares with a system's `kind`, looks a value up by it in a table of its own, tests a text for a system's name, or imports an adapter; no text literal of the portal is a `kind` or starts with a system's name (§5.5, an AST test and a text test) |

A second architecture test asserts the **schema boundary** (DEC-0004 rule 1,
as amended by `FLEET-0001`): no SQL text in the repository references both of
the two schemas (`meridian`, `binnacle`). A third
audits `meridian-web`'s dependencies (DEC-0009 rule 2): no database driver, no
embedded module, and — per DEC-0006 — `meridian-ui` declares no router or
app-shell dependency and never depends on `meridian-web`.

### The agent runner

`DraftRunner` (`meridian.application.assistants.runner`) holds one object for
each part and has no base class (GUIDELINES §8, composition): the shared session
code (`_Sessions`: the repair loop and what every verb shares), the side passes
(`_Passes`), and one object for each group of verbs (`_ReviewRuns`,
`_ReviseRuns`, `_ConsistencyRuns`, `_ShortRuns`). Each object gets what it reads
when it is made and has no reference to the runner. The runner itself has the
builder run and the `start_*` of each single run; the chains between runs are in
`RunCoordinator` (`coordinator.py`). The `runner chain` contract above holds the order of the modules.

The switches and limits of the runs are one frozen object, `RunnerSettings`
(`assistants/settings.py`). `serve.py`'s `build_runner` makes it from the
configuration and gives it to the runner; each part that needs a switch or a
limit gets the same object and keeps no copy of a field, so a new switch is one
field and its reads (and, for a switch that the owner sets, one configuration
key and one line in `build_runner`).

What one action (a *verb*) does in its own way is in its entry in the table
`ACTIONS` (`assistants/actions/`, [DEC-0028](decisions/DEC-0028-action-entries.md)).
An `Action` gives the agent type, the shipped limits and the status words; the
settings, the API and the service's check of the name read them there. An action
that suggests changes to a document is a `WritingAction`: it also has the steps
of its run (the refusal, the note, the phase, the parts of the prompt, the
sections, the checks and the save). `DraftRunner.start_action` and
`_ReviseRuns.run_revise` call the steps and know no action by its name, so a new
writing action is one entry and needs no migration.

The first prompt of a review is the base prompt and then the parts of the table
`_REVIEW_PARTS` (`assistants/review.py`), in the order of the table. Each part is
a `_ReviewPart`: it reads a `_ReviewContext` and gives its text, or None when this
prompt does not have it. The size rule weighs all parts. A new part is one class
and one entry in the table (MERIDIAN-214).

### Session history, traces and logs

Four components (MERIDIAN-247, MERIDIAN-253). The set-up is in `docs/RUNBOOK.md`, "Session history, traces and
logs".

| Component | Has |
|---|---|
| `RecordedEngine` (`assistants/recorded_engine.py`) | an `AgentEngine` around the real one. Each agent session opens through it. It makes the session span, adds up the turns and writes one row to `agent_session` when the session closes. A row that cannot be written is logged, and the run goes on |
| `RunScope` (`assistants/run_scope.py`) | a context variable with the current run and its step. `run_scope` is set at one place for each kind of run (`DraftRunner`, `DevelopmentService`) and makes the run span; `run_step` sets the step. `own_run` is the same for work on no document, and `marked_runs` makes the document runs below it a part of the caller: with its kind on their spans, and not on the metric. `improvement/telemetry.py` uses both. The session row, the spans and the log lines read the run there |
| `run_ended` (`assistants/run_metrics.py`) | the metric of a run: `run_scope` calls it once at the end of each run that is no part of another one, with the time, the step, the kind, the state and the error. No id is on it: each value would be a new series |
| `measure_prompts` (`assistants/prompt_metrics.py`) | the metric of the prompts that are in use: a callable gives them, and it is asked each time that the metrics are sent. `start_telemetry` calls it with the prompt files. The metric of the scores of an improvement is in `improvement/telemetry.py`, which compares each text with the start text |
| `Telemetry` (Tradewind, `setup_telemetry`) | the sending: traces to the OTLP address and to LangFuse, metrics and log lines to the OTLP address, and the text switch of each. `start_telemetry` (`adapters/cli/telemetry.py`) reads the switches of Meridian, makes it, says which text goes out, and turns on the metrics of the machine. `serve` calls it once, after the log set-up, and closes it last; that close waits 2 s at most. `run_scope` puts the entries of the run in the OTEL baggage, and Tradewind copies them to each span |
| `system_spans` (`adapters/cli/system_spans.py`) | the spans and measurements of the system, by the standard packages `opentelemetry-instrumentation-psycopg` and `-httpx`: the queries of each pooled connection, and the calls of each GitHub and Plane client (the span has the host, not the path). A call that gets no answer is counted too, at the transport. `serve` loads the module only when the OTLP address is set |
| `portal_relay` (`adapters/cli/portal_relay.py`) | sends the OTLP/JSON batches of the portal to the OTLP address with the key of `serve`, so the browser never holds the key. It has its own HTTP client, which is not instrumented, with a time limit of 3 s. Each batch that the address does not take is one warning, with no key. `serve` reads the address and the headers before the Tradewind setup removes them |
| `telemetry_router` (`adapters/api/telemetry.py`) | `GET /telemetry` says whether the relay is on; `POST /telemetry/v1/traces` and `/v1/logs` check a batch and pass it on. The app makes one span for each request, continues the trace of a `traceparent` header, and makes no span for `/telemetry` and for a preflight. A request that starts a run names its run id |
| Portal telemetry (`apps/meridian-web/src/lib/telemetry.ts`, `telemetry-sdk.ts`, `pagePattern.ts`) | the portal asks `GET /telemetry` before its first API call, and starts the OpenTelemetry browser SDK only when it is on. `telemetry-sdk.ts` is the only file that imports the SDK. It sends the page load, the `fetch` calls (with `traceparent` to the API) and the page-load events (LCP and the others) to the relay. `pagePattern.ts` names a page by its folder route, never by an id |

`logs.py` has the format of each log line, with its run id and trace id. Tradewind makes the turn
and tool spans. With no address no SDK is loaded by our code, and each span call does nothing.
With the address set, the system spans (requests, queries, outgoing calls, loaded documents, portal) go to the OTLP address and never to LangFuse (RUNBOOK, "What each address gets").

### The improvement of a prompt

`meridian.application.improvement` writes and tests better texts of the review prompt
(MERIDIAN-259). `Improvements` starts, stops and records; `PromptImprover` has the order of the
steps; each step is a part of its own. `serve` connects them and gives the settings by a function
that is read at each use, so a save needs no restart. `adapters/api/prompts.py` only translates to
HTTP. In the portal, `Evolve.tsx` in the shell bar and the page `/prompts` read the same routes. The
parts and the rules: `docs/components/prompt-improvement.md`.

### The parts of `authoring`

`meridian.application.authoring` has these parts that work on documents (MERIDIAN-197,
MERIDIAN-212, MERIDIAN-213):

| Part | Has |
|---|---|
| `content.py` (functions) | the content rules: build a revision, run the checks, find the new failures; no state |
| `DocumentReads` (`reads.py`) | the reads of documents that more than one part needs; it writes nothing (an AST test) |
| `WorkQueueService` (`queue.py`) | the work queue: build, view, move, set the tier |
| `ResearchService` (`research.py`) | the research of a document: its base, its claims, and the skip of it |
| `EvidenceService` (`evidence.py`) | the evidence of a document: its gaps, the cites that code attaches, the evidence checks of a review run |
| `PlanReviewService` (`plan_review.py`) | the review of all plans of a TDD: what it reads, its result, its status |
| `RunRecords` (`runs.py`) | the run rows of the documents: start, end, usage, reads |
| `AuthoringService` (`service.py`) | the other acts on documents; it inherits from `DocumentReads` and `RunRecords` |

The queue, the research service, the evidence service, the plan-review service and the run
records do not know `AuthoringService`; the first four take a `DocumentReads`, and `RunRecords`
takes only the store (an import contract proves it). The core calls the constructor of each
base class by name; one more base class needs one more call. A new read that more than one part needs
goes to `DocumentReads`.
The core makes the research service and gives it as `service.research`: a caller writes
`service.research.skip_research(...)`, and `AuthoringService` has no research method. The
core makes the evidence service and the plan-review service in the same way (`service.evidence`,
`service.plan_review`). The run methods are different: `AuthoringService` inherits them from
`RunRecords`, so `service.start_run(...)` stays as it is.
`submit_draft` uses the function `skipped_claims` of `research.py`; its caller reads the
item ids that it needs, so the function reads no database.

Development and tickets do not take the service's type. Each states what it needs
in a `Protocol` of its `ports.py`: `DevelopmentDocuments` (only `raise_items`
writes) and `TicketDocuments` (reads only). `serve` gives both the same
`AuthoringService` object. A package that needs a new method adds it to its
`Protocol`.

---

## 4. Domain Model and Schema

The `meridian` schema. Ids are UUIDs except where an ordered sequence is the
natural key. All timestamps are `TIMESTAMPTZ` in UTC. The authoritative DDL is
`packages/meridian-core/src/meridian/adapters/store/migrations/0001-authoring.py`
(yoyo, one source); the snippets below describe each table and are not a second copy.
The rules behind them are in `docs/components/document-storage.md`.

```sql
-- A document is an identity; its content lives in immutable revisions. There is NO
-- state column: state is derived (the document_state view below). The brief lives on
-- the PRD itself.
CREATE TABLE document (
    id          uuid PRIMARY KEY,
    doc_type    text NOT NULL CHECK (doc_type IN ('prd','frd','tdd','low-level-tdd','work_order')),
    stream      text NOT NULL CHECK (stream IN ('requirements','design')),
    parent_id   uuid REFERENCES document(id),   -- FR-1.2, type-constrained in the engine
    prefix      text NOT NULL,                  -- the PREFIX in REQ-[PREFIX]-NNN
    title       text NOT NULL,
    brief_problem  text,                        -- the operator's brief (PRD only)
    brief_proposal text,
    component   text,                           -- the parent item a per-item child starts from (0011)
    created_by  text NOT NULL CHECK (created_by ~ '^(human|agent|engine):.'),
    created_at  timestamptz NOT NULL DEFAULT now(),
    updated_at  timestamptz NOT NULL DEFAULT now(),
    CHECK (doc_type <> 'prd' OR (brief_problem IS NOT NULL AND brief_proposal IS NOT NULL))
);
-- plus (migration 0005, DEC-0021): at most one FRD for each PRD —
--   CREATE UNIQUE INDEX ... ON document (parent_id) WHERE doc_type = 'frd'
-- and an FRD has a parent: CHECK (doc_type <> 'frd' OR parent_id IS NOT NULL).
-- plus (migration 0007): at most one TDD for each FRD (document_one_tdd).
-- plus (migration 0011, DEC-0022): at most one child for each item of its parent —
--   CREATE UNIQUE INDEX document_one_per_component ON document (parent_id, component)
--     WHERE component IS NOT NULL
-- Features are items inside the FRD (FEAT-[PREFIX]-NN), not rows: the
-- feature_node table and document.feature_node_id of migration 0001 were
-- removed by migration 0005 (DEC-0021; no FRD existed).

-- Append-only. The content is structured (blocks with authored markdown plus frozen
-- normalized text); there is NO markdown column: markdown is rendered from `content`.
CREATE TABLE revision (
    id                  uuid PRIMARY KEY,
    document_id         uuid NOT NULL REFERENCES document(id),
    seq                 int  NOT NULL,
    content             jsonb NOT NULL,
    content_hash        text NOT NULL,      -- what ratification pins
    declaration_version int  NOT NULL,      -- the rules it was written under (§3 freeze)
    saved_by            text NOT NULL CHECK (saved_by LIKE 'human:_%'), -- saves are the operator's
    item_hashes         jsonb NOT NULL DEFAULT '{}', -- item id -> hash of its fields (0011)
    cites               jsonb NOT NULL DEFAULT '[]', -- the parent item ids it names (0011)
    created_at          timestamptz NOT NULL DEFAULT now(),
    UNIQUE (document_id, seq)
);

-- An agent's (or the operator's) candidate content; at most one is live per document.
-- Amended by DEC-0020 (2026-11-16): an agent run's output is stored as separate
-- suggestions, each accepted (and saved at once) or rejected on its own; the
-- states and the one-live rule below are replaced in migration 0003.
CREATE TABLE proposal (
    id               uuid PRIMARY KEY,
    document_id      uuid NOT NULL REFERENCES document(id),
    base_revision_id uuid REFERENCES revision(id),
    content          jsonb NOT NULL,
    change_list      jsonb,
    authored_by      text NOT NULL CHECK (authored_by ~ '^(human|agent|engine):.'),
    state            text NOT NULL DEFAULT 'live'
                     CHECK (state IN ('live','superseded','rejected','saved')),
    state_reason     text,                  -- required for 'rejected'
    saved_revision_id uuid REFERENCES revision(id),   -- set exactly when 'saved'
    created_at       timestamptz NOT NULL DEFAULT now(),
    decided_at       timestamptz
);
-- plus: UNIQUE INDEX on (document_id) WHERE state = 'live'

-- FR-1.5/1.6: one substrate for comments, findings and review items. A thread's
-- block_id is immutable but for one move -- an open thread follows a deleted block's
-- same-content successor newly minted in its section, noted by an engine message;
-- "detached" is derived (its block is absent from the latest revision), never stored.
CREATE TABLE thread (
    id                  uuid PRIMARY KEY,
    document_id         uuid NOT NULL REFERENCES document(id),
    block_id            text NOT NULL,
    kind                text NOT NULL CHECK (kind IN
        ('comment','finding','recommendation','question','assumption','confirmation')),
    severity            text CHECK (severity IN ('blocking','major','advisory')),
    class               text,               -- FR-2.2: ambiguous | conflict | missing
    raised_against      text,
    state               text NOT NULL DEFAULT 'open' CHECK (state IN
        ('open','accepted','rejected','edited','answered','addressed','withdrawn','deferred')),
    state_reason        text,
    raised_on_proposal  uuid REFERENCES proposal(id),
    raised_on_revision  uuid REFERENCES revision(id),
    decided_on_revision uuid REFERENCES revision(id),
    anchor_meta         jsonb,
    created_at          timestamptz NOT NULL DEFAULT now(),
    CHECK (state = 'open' OR state_reason IS NOT NULL),
    CHECK ((kind = 'comment') = (severity IS NULL))   -- items are rated, comments never
);
CREATE TABLE thread_message (
    id         uuid PRIMARY KEY,
    thread_id  uuid NOT NULL REFERENCES thread(id) ON DELETE CASCADE,
    body       text NOT NULL,
    author     text NOT NULL CHECK (author ~ '^(human|agent|engine):.'),
    created_at timestamptz NOT NULL DEFAULT now()
);

-- FR-1.6: a review the agent owes (every save; a blocking or major rejection or
-- deferral; a parent's ratification; the operator's request — DEC-0019, DEC-0016).
-- Ratification waits while any is incomplete; only the engine records completion.
CREATE TABLE review_request (
    id           uuid PRIMARY KEY,
    document_id  uuid NOT NULL REFERENCES document(id),
    revision_id  uuid NOT NULL REFERENCES revision(id),  -- the revision to review
    reason       text NOT NULL CHECK (reason IN
        ('save','rejection','deferral','parent_changed','requested')),
    thread_id    uuid REFERENCES thread(id),             -- the rejected or deferred item
    requested_at timestamptz NOT NULL DEFAULT clock_timestamp(),
    completed_at timestamptz,
    completed_by text CHECK (completed_by LIKE 'engine:_%'),
    CHECK ((completed_at IS NULL) = (completed_by IS NULL)),
    CHECK ((reason IN ('rejection','deferral')) = (thread_id IS NOT NULL))
);

-- One agent run (prd-frd-journey.md §2). The partial unique index is the lock:
-- one running run per document; every write act refuses while it exists.
CREATE TABLE agent_run (
    id                 uuid PRIMARY KEY,
    document_id        uuid NOT NULL REFERENCES document(id),
    verb               text NOT NULL,  -- the service refuses an unknown name (migration 0047)
    base_revision_id   uuid REFERENCES revision(id),
    state              text NOT NULL CHECK (state IN ('running','succeeded','failed')),
    reason             text,
    attempts           int  NOT NULL DEFAULT 0,
    usage              jsonb,
    started_at         timestamptz NOT NULL DEFAULT now(),
    ended_at           timestamptz
);
-- CREATE UNIQUE INDEX agent_run_lock ON agent_run (document_id) WHERE state = 'running'

-- FR-1.7/1.8: an event log, not a single row. Each ratification pins the hash of
-- exactly what was approved and, for a child document, the parent ratification it
-- was ratified under.
CREATE TABLE ratification (
    id                      uuid PRIMARY KEY,
    seq                     bigserial NOT NULL UNIQUE,
    document_id             uuid NOT NULL REFERENCES document(id),
    revision_id             uuid NOT NULL REFERENCES revision(id),
    content_hash            text NOT NULL,
    ratified_by             text NOT NULL CHECK (ratified_by LIKE 'human:_%'),  -- P-5
    ratified_at             timestamptz NOT NULL DEFAULT now(),
    items_snapshot          jsonb NOT NULL,  -- the review items as they stood
    parent_ratification_id  uuid REFERENCES ratification(id)
);

-- FR-5.5/5.6: the outbox that makes the ingestion follow safe. Written in the
-- ratification transaction; the drainer is not built (FLEET-0001 widening).
CREATE TABLE outbox (
    id          bigserial PRIMARY KEY,
    event_kind  text NOT NULL,               -- 'document_ratified'
    document_id uuid NOT NULL REFERENCES document(id),
    revision_id uuid NOT NULL REFERENCES revision(id),
    occurred_at timestamptz NOT NULL,        -- the RATIFICATION time, never now()
    payload     jsonb NOT NULL,              -- payload_version 1
    drained_at  timestamptz
);

-- Migration 0046: a read of all rows of one document or one run has a full index; the partial
-- indexes above serve only open, running or waiting rows. document.parent_id has none: an index
-- gave no gain when measured. A test plans these reads
-- (tests/integration/test_store_indexes.py): add each new read of this kind to its list.

-- Document state is derived: 'ratified' when the latest ratification pins the latest
-- revision and still matches the parent's latest ratification; otherwise 'draft'.
-- A low-level TDD (migration 0011, DEC-0022 ruling 2): 'ratified' when the latest
-- ratification pins the latest revision and each item it cites has the same hash in the
-- TDD's latest revision as in the TDD revision that ratification pins.
CREATE VIEW document_state AS …;   -- the lateral joins are in the migration
```

Designed, not yet created (later pieces; the DDL is withheld until a piece needs it):

- `delta_entry` (FR-3.3): the delta of the TDD (technical design document) as columns, not JSON, because the PR
  gate diffs it and coverage lints join it (FR-4.1c).
- `work_order`, `work_order_ac`, `work_order_delta` (FR-4.1): a work order's
  acceptance-criterion and delta coverage, by reference.
- `mention` (FR-5.7): mentions as records so later resolution has context.
- `gate_run` (FR-3.6): the three verification layers, recorded separately.

Notes on shape:

- **No content UPDATE path.** Revisions are append-only; a document's current
  content is its highest `seq`, and a ratified revision is pinned by its hash.
- **No `block_index`.** The design dropped it (spec §3): block order and ids live in
  `revision.content`, and anything derived from them is derived at read time.
- `outbox.occurred_at` carries the ratification timestamp — the FR-5.6 rule
  that keeps the pre-ingestion period's as-of queries honest.

**Systems** (migration `0034-systems`, MERIDIAN-139). Four tables keep the systems, their
repos and Sextant's architecture documents. Only names and URLs are stored: no secret and no
local path.

- `system`: a name (unique) and an optional issues link (`https://` only).
- `system_repo`: a Git URL (unique in its system), a branch (`main` by default), an optional
  issues link (null: the system's) and a position. It is deleted with its system. Migration
  `0037-check-command` adds the check command: `check_command`, `has_ci` and
  `check_confirmed_at` (the owner's, set only by the owner) and `check_proposed` (JSON, the
  agent's proposal or its error; it never changes the confirmed command). Migration `0060-start-check`
  (MERIDIAN-293) adds `start_command` and `start_confirmed_at`, which changes only when the start command
  changes. A new URL clears all six.
- `repo_scan`: one row for each scan of a repo: `state` (`queued`, `running`, `succeeded`,
  `failed`), the commit and Sextant version it scanned, its times, a one-line `error`, the
  number of `modules`, the `enrich` outcome (JSON) and the `install_error`. A partial unique
  index allows one queued or running scan for each repo.
- `repo_document`: the Markdown documents of the repo's newest successful scan, one row for
  each module. A successful scan replaces them in the transaction that writes its
  `succeeded` row, so a failed scan keeps the documents of the last good one.
- Planned systems and modules (migration `0049-planned`, MERIDIAN-229). `system.state` is
  `confirmed` or `planned`: a ratified TDD plans a new system, and a person confirms it
  (`POST /systems/{id}/confirm`); no system gets a member without a person's act. A ratified
  TDD plans a new module as a row in the state `proposed` with `planned_by` (the TDD) and
  `planned_repo` (the repo name that the TDD gave); the row has no repo (`repo_id` is NULL)
  when that repo is new. A person confirms it, and it becomes `planned`; a person gives its
  repo (`PUT /modules/{id}/repo`), before or after the confirm. A scan joins a `planned`
  module with scanned code only in a repo that is one module; in another repo the person
  links them. `plan_record` has one row for each ratification that Systems has planned.
  `application/systems/planned.py` owns this: which system and modules a placement plans
  (`plan_changes`), the write of the entries and the record in one transaction, Confirm,
  Give the repo, and the repo of each component of a TDD (`with_repos`).
- Decision proposals (migration `0051-decision-proposals`, MERIDIAN-231). `decision_proposal`
  holds what the decisions run proposes for a swept decision (keyed by the short-term id): its
  systems and modules, the relation (`new`, `replaces`, `partially_replaces`, `supplements`), the
  target decision and the part. `application/decisions` reads it; see
  `docs/components/promotion-flow.md`. Document model v30 (MERIDIAN-233): the PRD and the FRD
  decide as the TDD does (section Decisions); a decision of a PRD or FRD waits for a design
  (`AwaitingDesign`) until the decisions run of the ratified TDD proposes its scope.
  Document model v31 (MERIDIAN-256): each document type says what it owns (`owns`) and who
  writes next from it (`next_writer`); only the appraisal reads the two keys. Document model v32
  (MERIDIAN-240): an Integration Scenario can be a `rule`, which a test on generated inputs proves.
- Pin proposals (migration `0052-pin-proposals`, MERIDIAN-234). `decision_proposal` gets the columns
  `domain` and `reason`: the one-time pass (`application/decisions/pin_pass.py`, action
  `pin-propose`) proposes what an old decision applies to, and stores it here. "Not pinned" = a
  long-term decision in force with no `system`, `module` or `everything` subject; the rule is in
  `application/subjects.py`. See `docs/components/decisions-pages.md`, section 8. Who reads a decision
  is a `work` subject (`design` or `code`; none: both), section 11. Both values are in Binnacle;
  Meridian has no table for them.
- Domain proposals (migration `0050-domain-proposals`, MERIDIAN-220). `domain_proposal` holds
  a proposal for a new decision domain (`name`, `definition`, `reason`, `state` `open`,
  `approved` or `replaced`, `domain`, the times). Only one open proposal has a name (case-blind).
  `domain_proposal_decision` joins a proposal to the Binnacle decisions that asked for it; no
  foreign key reaches Binnacle. `application/domains` owns the rules (see
  `docs/components/domains.md`); the domain itself lives in Binnacle's registry, not here.
- Surprising examples (migration `0061-examples`, MERIDIAN-295). `thread.example` (jsonb, nullable) holds the parts of an
  example item and the hashes of what it read; NULL for each other item.
- Problems outside a task (migration `0062-outside-problems`, MERIDIAN-296). `outside_problem` has one row for each problem
  that got a press: `key` (SHA-256 of the repo, the file and the text of the line; also the key line of the ticket), the
  problem, the run and finding of the last press, `state` (`pending`, `failed`, `ticket`, `dropped`), the ticket, and who
  pressed. The problem itself is a `dev_finding` with the severity `pre_existing`.
- Session history (migration `0054-agent-session`, MERIDIAN-242). `agent_session` has one row for each
  opening of an agent session: `session_id` (not unique, a coding session opens again for a fix
  round), `run_kind` (`document` or `development`) with `run_id` (no foreign key: two tables; both
  NULL for a session outside a run), the verb and step, the profile (`backend`, `model`, `effort`),
  the `prompts` (title, version, hash), `turns`, `outcome` (`answered`, `failed`, `stopped`),
  `reason`, the summed `usage` and `cost_usd`, the times and the `trace_id`. The store has
  `add_agent_session` and `agent_sessions(run_id)`. `declaration` is the declaration version that
  the session used, and `thread.session_id` is the session that wrote the item (NULL: code or a
  person wrote it, or it is older); no foreign key (both from migration `0055-appraisal`).
- Appraisal (migration `0055-appraisal`, MERIDIAN-256). `appraisal` has the results of the
  appraiser: one row for each item and view (`raised`, `missed`), one `round` row for each judged
  review, and one for each `not-asked` and `later-text` entry, with the owner's correction beside the
  agent's answers. See `docs/components/appraisal.md`.
- Improvements of a prompt (migration `0056-improvement`, MERIDIAN-259). `improvements` has one row for
  each improvement: its state (`running`, `ended`, `failed`, `stopped`), who started it, the texts at
  its start, the best texts, the outcome, the reason of a failure, and the `report` (JSON) that grows
  while it runs. Only one row can be `running`. A replay writes no row here: it runs in a
  schema `improve_<12 hex>` of its own, which is dropped at its end; `serve` drops at its start those
  that a crash left, and sets a `running` row to `stopped`.
- Versions of a prompt (migration `0057-prompt-versions`, MERIDIAN-260). `improvements` also has the
  prompt files at its start (`base_texts`), the owner's decision (`approved` or `refused`, who, when,
  the reason) and, only when approved, the `version`. `prompt_choices` has one row for each choice of
  the text in use: the newest counts, and a NULL `improvement_id` is the file. When a file differs
  from `base_texts`, the file is in use.
- Projects (migration `0058-projects`, MERIDIAN-277). `project` has one row for a root PRD: the system that a person chose
  (`system_id`, NULL when that system is deleted) and the mark (`done` or `stopped`, who, when; all three or none). A PRD
  with no row has no choice and no mark. `project_dependency` has the pairs "this project needs that one"; the check for a circle and
  the write are one transaction under one lock. `ticket_link.done_at` is the time when Meridian saw the ticket done, so a
  restart does not lose it.

---

## 5. Key Interactions

### 5.1 Save

Validate the candidate content against the declaration → append a `revision`
(the operator's save) → settle the proposal it came from. (Amended by DEC-0020:
the candidate is one accepted suggestion or the operator's own edit, and a
save runs the save-level checks only; completeness is checked at Ratify.) Threads keep their
`block_id` for good; a thread whose block is absent from the latest revision is
*detached*, which is derived at read time, never stored.

### 5.2 PRD/FRD gate (FR-2.2)

1. **lint** — convention and completeness rules (FR-1.9, FR-1.13): every REQ
   has an AC, every AC parses as when/shall, every non-goal is tagged, every
   NFR states a measurable target, every open question is classed, no code
   references. Recorded as a `gate_run` (designed, not yet created) with `layer='lint'`.
2. **model review** through Tradewind, classified ambiguous / conflict /
   missing, each landing as a `finding` thread anchored to a block.
3. **human ratification** — refused while any open finding was raised against
   this transition; records actor and hash; appends to `outbox`.

**Surprising examples** (MERIDIAN-295). A review of an FRD opens one more session after its output passes the checks
(`assistants/examples.py`). It gives at most five cases where clear text gives a result that can surprise. Each is stored with the
review, in its transaction, as a blocking item of the class `example`, so the gate refuses Ratify until the owner answers it. The
rules are pure functions in `authoring/examples.py`. See `docs/components/surprising-examples.md`.

### 5.2a Feature extraction (FR-1.14)

Between the PRD gate and any FRD. The **material** is one ratified PRD
revision; everything else is grounding, each optional and reported as a gap
when absent (FR-1.14d): Sextant's ACTUAL architecture so boundaries respect
real seams, Binnacle's current decisions so they respect standing policy — and
so policy is not proposed as a feature — the artifacts the PRD was compressed
from, and later Binnacle's node store for cross-project collision. Extraction never reads
raw code or file paths; its view of the system is Sextant's model, because the
input's altitude determines the output's (FR-1.14e).

**One FRD for each PRD (DEC-0021).** Extraction creates the PRD's FRD and
suggests its features as items (`FEAT-[PREFIX]-NN`) through Tradewind, each
carrying `derived_from` — the blocks of the **ratified** revision that
justify it (FR-1.14f; extracting from a draft would anchor durable ids to
moving text) — and the PRD goals it claims. The operator accepts or rejects
each suggestion (DEC-0020), adds features, and splits, merges or renames
them as changes inside the FRD; block identity keeps one id across a split
and names the survivor of a merge (FR-1.14b). Each feature's requirements and
acceptance criteria come after, from the agent's "detail" run.

A later PRD amendment raises advisory review items on the affected features
(the `parent_changed` review) rather than invalidating their provenance —
FR-5.3's stale-fact pattern one layer up.

The decomposition lint: every PRD goal must be claimed by at least one
feature (FR-1.14c); extraction's output must satisfy it, and Ratify refuses
an FRD with a gap. Details: [prd-frd-journey.md](components/prd-frd-journey.md) §6.

### 5.3 TDD gate (FR-2.3)

Lint, then grounding, then model validation, then ratification. Grounding in
the MVP:

- **Binnacle** — `relevant()` over the entities the delta touches (subject
  refs, one call per ref until FR-6.1a's multi-subject form lands), plus
  `relevant(tier='short_term')` surfaced as explicitly provisional (FR-2.5),
  plus `precedent()` for near-miss history.
- **Sextant** — ACTUAL facts for the composition section's `#mentions`.
- **Binnacle's node store** — absent in the MVP (its widening is the
  `FLEET-0001` fast follow). The gate records a `gate_run` (designed) with
  `outcome='gap'` naming what could not be checked (P-6), and `#mentions`
  remain unresolved `mention` rows (designed, FR-5.7).

Ratification additionally sweeps decisions recorded during the session and
prompts for promotion (FR-2.7), so nothing rots in the short-term tier.

### 5.4 Decisions during a gate

A decision raised while authoring or reviewing is recorded to Binnacle's
short-term tier with evidence refs — the Tradewind session, the document, the
block (FR-2.6). The subject ref is a **string**, canonicalised
opportunistically by the UI's autocomplete but never a node id — resolution is
the ingestion follow's job, not capture's.
Promotion is a human act through the same attestation path as ratification.

### 5.5 Plan generation and hand-off

Coverage lints run first and fail the generation rather than the review: every
AC of the realised FRDs is claimed by some work order (FR-4.1b) and every delta
entry is claimed (FR-4.1c). Then each work order is pushed through the
`IssueTracker` port:

```python
class IssueTracker(Protocol):
    async def create(self, wo: WorkOrderRef, body: TicketBody, *, dedupe_key: str) -> TicketHandle: ...
    async def find(self, dedupe_key: str) -> TicketHandle | None: ...
    async def block(self, ticket: TicketHandle, blocked_by: TicketHandle) -> bool: ...
    async def link_back(self, handle: TicketHandle, refs: BackLinks) -> None: ...  # unused
    async def read_status(self, handle: TicketHandle) -> TicketStatus: ...
    async def comment(self, handle: TicketHandle, text: str) -> None: ...
    async def close(self, handle: TicketHandle, text: str) -> None: ...
    async def complete(self, handle: TicketHandle, text: str) -> None: ...  # a merged PR (§5.9)
```

The port is in `application/tickets/ports.py`; the Plane and GitHub adapters are
`meridian.adapters.integrations.plane` and `.github` (REST over one `httpx` client; the
trackers and tokens of `[[trackers]]` are read once at `meridian serve` start). Which tracker
a work order uses is code: `ticket_target` in `application/tickets/service.py` reads the
issues link of its repo, else its system, against `[[trackers]]`.

**One entry for each ticket system** (MERIDIAN-201). The table `TICKET_SYSTEMS` in
`adapters/integrations/ticket_systems.py` has one `TicketSystemEntry` for each `kind` of
`[[trackers]]`. The entry has two parts, because the application layer must not import an adapter:

- `TicketSystem` (`application/trackers.py`), the data that the services use: `kind`, the default
  API address, the form of an issues link and its help text, and the names of a place and of a
  ticket on the page;
- the adapters: `tracker` makes the ticket adapter, and `code_host` makes the pull request adapter
  (the `CodeHost` port, §5.9). `code_host` is None for a system with no pull requests, as Plane.

`meridian serve` reads the table through two functions: `tracker_factory` gives the ticket adapter
of a target, and `code_hosts` gives the pull request adapter of each host that has one. A target is
a host and a `place`, the rest of the stored text (`github.com/acme/orders`); only the adapter of
the system splits the place. A new system is its adapter and one entry. No other code asks which
system is used: an architecture test checks this, and a made-up system in the tests works from its
entry alone. Some code and prompts of the development stage know only GitHub's CI files, `gh` and
domains; another system with pull requests needs a decision on them first (MERIDIAN-146).

`ticket_link` (migration 0036; FR-4.1d): one row for each work order and target, keyed by
`dedupe_key`. The row is written `pending` **before** the call and set `made` (or `failed`
with one line) after, and the adapter's `find` looks for the key first, so a timeout cannot
double-create. The key is the last line of the ticket body, `meridian-key: <key>`. The row also
holds the blocked-by links done, the revision of the plan that the ticket shows, and whether a
moved ticket was left open. The ticket run (`TicketService`, a background task, one at a time
for a TDD) makes the tickets, then the blocked-by links (native in one tracker, else a text
comment), the moved work orders, and the removed and changed comments; one failure does not
stop the others. The queue must be current, and a rebuild of the queue waits for a run.
Status flow-back (FR-4.3) is still designed: `read_status` is used only to decide whether a
moved ticket can be closed, whether a merged PR's ticket is done already, and whether a wave is
complete (§5.9). A poller per adapter would be needed, because MCP and the REST
APIs offer no subscriptions here.

### 5.6 Outbox drain (the ingestion follow)

With no drainer mounted the outbox accumulates. The `FLEET-0001` Binnacle
widening adds a drainer that reads pending rows oldest-first, calls the batch
ingestion contract with `occurred_at` as the assertion time, resolves
`mention` rows (designed) to native node ids (`FLEET-0001` deleted the `binnacle_ref_map`
correspondence table), and stamps `drained_at`.
Draining is idempotent: re-running over a drained revision is a no-op keyed by
`content_hash`.

### 5.7 Identity and attestation

A request arrives over a Tailscale-restricted listener; the operator's identity
comes from the session. `meridian.application.identity` is the **only** place
that constructs an `Actor`, and it is exactly the `get_actor: ActorResolver`
callable handed to Binnacle's `make_router(binnacle=…, get_actor=…)` — the
seam Binnacle already exposes for this purpose. An agent-initiated request
resolves to `agent:…` and therefore cannot promote, ratify, or change the
registry; those refusals come from Binnacle's own authority checks rather than
from Meridian's judgement.

### 5.8 A scan of a system's repos

The owner presses Scan on a system's page (`POST /systems/{id}/scan`). Code decides which repos
need a scan: never scanned, the last scan failed, main moved since the last good scan
(`git ls-remote`), or Sextant's version changed (`<command> --version`). `SystemsService`
queues those repos and scans them one after the other in one background task
(`asyncio.create_task`, as agent runs are); Meridian runs one scan at a time. For each repo
(`meridian.application.systems.scan`):

1. Clone the branch with depth 1 into a temporary folder under `scratch_dir`. Git never
   waits for a person (`GIT_TERMINAL_PROMPT=0`, `ssh -o BatchMode=yes`).
2. Read the check files of the clone (`check_files`: no symlink is followed; each text is
   cut at 20,000 characters; each lock file at the root is named, with no text). Then
   install the dependencies into a `.venv` in the clone (`uv sync --frozen`, else
   `uv pip install`). A failed install is recorded, and the scan goes on.
3. Run Sextant's command: `module analyze --allow-resolve`, then `module render` and
   `module enrich` for each module that `analyze` found. `enrich` gets the model and auth
   of the `[sextant]` profile.
4. Read each module's `render/architecture.md` and save the documents with the
   `succeeded` row in one transaction.
5. Delete the temporary folder, in every case.
6. After the save, when a proposer is set and the check files changed since the last
   proposal (or the last try was an error), one agent turn (`check-propose`, no tools, no
   web, 300 s, one repair turn) proposes the check command and the start command of the repo. A stored
   proposal with no `start_command` key is from before MERIDIAN-293: the agent is asked again. The service marks
   the repo as proposing before it saves the scan, so a read never sees a gap. A failed
   proposal is stored as one line and never fails the scan. A proposal never changes a
   command that the owner confirmed.

The whole repo has the time cap of `[agents]`; at the cap Meridian kills the process group.
A restart of `meridian serve` fails each queued or running scan. The page reads the state
again every 3 seconds while a repo is queued, scanning or proposing its check command.

### 5.9 A coding run (MERIDIAN-153)

`DevelopmentService` (`meridian.application.development.service`) starts one coding agent for
each work order of a wave. It holds the state of each run. The design is in
`docs/superpowers/specs/2026-12-09-development-stage-design.md`. Migration 0039 adds three tables:

- `dev_queue`: one row for each TDD whose development started. It has `started_from_wave` and
  `paused`.
- `dev_run`: one row for each work order that an agent works on. It holds the plan and its
  revision, the repo, the branch (`meridian/<work order id>`), `base_ref`, `base_sha`,
  `head_sha`, `state`, `tier_start`, `tier_now`, `session_id`, the agent's `report`, the design
  gap (`gap_document_id`, `gap_thread_id`), `stop_reason` and `error`. The states are `waiting`,
  `coding`, `coded`, `stopped`, `failed`, `interrupted`, `merged` and `closed`. A unique index
  allows one run for each work order that is not `merged` or `closed`. `repo_id` is a plain id
  with no link to the repo table, so a removed repo keeps its runs.
- `dev_event`: the record of each event of a run. Rows are only added, never changed. The kinds
  are `started`, `commit`, `refused`, `coded`, `stopped`, `failed`, `interrupted` and `again`.
  Each row has an actor (`agent:<profile>`, `meridian` or `human:<operator>`). A commit row has
  its sha.

**Problems outside the task** (MERIDIAN-296). The report of the first session of a run can name defects in code that the
task does not change. `outsidereport.py` checks them, and the run keeps at most three as `pre_existing` findings of the
source `coder`. No fix round, verdict or pull request takes a `pre_existing` finding. `outsideproblems.py` owns the key,
the two presses of the owner and the decision of each problem; `tickets/service.py` owns the target of the ticket. See
`docs/components/outside-problems.md`.

The parts of a run. Each part has one input and one output:

1. **Readiness** (`readiness.py`, pure code). Its input is the work orders of the queue and their
   runs. It gives the lowest wave that holds the next ones, the reason why "Start wave N" is off,
   and the tag of each work order. A wave holds the next ones until each of its work orders is
   complete. An integration work order that is built by hand and has no run does not count.
2. **Workspaces** (`workspace.py`). Each repo has one bare clone,
   `work_dir/repos/<repo name>-<first 8 of the repo id>.git`. It fetches only the base branch,
   by URL. Each run has one full clone, `work_dir/runs/<run id>/repo`, made with
   `--no-hardlinks`, on the branch of the run. The clone has the owner's `user.name` and
   `user.email` and `commit.gpgsign=false`. Meridian makes it under a temporary name and
   renames it at the end. Each git command names the git folder (`--git-dir`, `--work-tree`).
   The command runs only when the config of the clone has just the keys that Meridian and
   `git clone` write. The agent can write that config, and git can run a program for many other
   keys.
3. **The brief and the record** (`brief.py`). `brief.md` holds the work order, its proof, the
   design that it names, the requirements that the proof cites, the rules of the run, the checks (with a
   line that says if the run has Docker and local services; each fix prompt gives this line again, as it is then)
   and the answers of closed design gaps. Each item is in a code block. The code block has a
   fence that is longer than any run of backticks in the item. So the text of an item cannot
   end the block. The folder `record/` has the full low-level TDD, TDD, FRD and PRD. The brief
   names it.
4. **CodingRun** (`coding.py`). One session of the verb `code` (agent type `coder`, the profile
   of the tier). It writes the files and opens the session. It records each new commit and
   each refusal as an event. It checks the agent's report against the clone (`report.py`) and
   sends repair turns. Its output is `coded`, `stopped` (a design gap) or `failed`. An agent that
   has no real test of a proof scenario without a service answers `needs_services`: the run is then
   `failed` with a text that names the service and what the owner does (`services_reason`).
5. **DevelopmentService** (`service.py`). The press `start_wave` makes a `waiting` run for each
   work order that can start. The store method `take_waiting` moves the oldest `waiting` run of
   an unpaused queue to `coding`. It does this only when fewer than `parallel` runs are
   `coding`, so two callers never pass the limit. Each run is a background task. A poll (every
   60 s) stops a run whose work order left the plan. It also starts the next wave when no earlier
   wave holds it. A design gap becomes a blocking item on the low-level TDD, or on the TDD for an integration run (`raise_items`, author
   `agent:coder`). The final state write is tried again until it lands. At `meridian serve`
   start and stop, each `coding` run becomes `interrupted`.
6. **Review and gate** (MERIDIAN-154). `findings.py`: the findings of a run and
   their states. `languages.py`: what the gate knows about each language, one entry for each: test files,
   how a test starts, what silences a check, the config files of the checks (MERIDIAN-273). `review.py`: the reviewer, one turn that reads and runs commands, one tier above the coder. `gate.py`:
   the check command, the red proof, the planted bugs and the scanners. `publish.py`: the push (under the repo lock) and the
   pull request. `loop.py`: the order of them. A `coded` run takes a slot as `review`. The loop
   goes from `review` to `fixing` and back while an Important finding is open, also one that
   the gate found. Then it goes to `gate` and `pr_open`. A failure ends in `failed`.
   **The check against the decisions** (MERIDIAN-223). `decisionstep.py` (`DecisionStep`) is the one way
   to run it: it gathers the decisions with their links, the earlier findings and the open deferrals,
   asks `DecisionCheck` and gives the answer to `DecisionFindings`. The full check (all decisions
   for code of the work order) goes at the same time as the first review, and alone after "Start again" on a new
   head; `dev_run.decisions_sha` is its head. After a fix round that answered `fixed` for a finding of
   source `decision`, only the decisions of those findings, and those that links join to them, are
   checked. With no decision no session starts; a full check then writes its `decision_check` event
   with zero results (actor `meridian`). With no Binnacle there is no event.
   After the PR, the same step runs at three places. The PR review runs the full check with its lenses
   when its head is not `decisions_sha`. A fix round checks the decision findings that it answered
   `fixed`, on the whole change. `prdecisions.py` (`PrDecisions`, run state `pr_decisions`) checks the
   unsettled decision findings after a decision changed. `decisionchanges.py` (`DecisionChanges`, no
   agent and no write) finds the changes: each poll, before the verdict, compares the state of each
   decision now with `detail.seen` and `detail.tried` of its finding. A decision that is discarded, or
   that does not apply to the work order now: the finding is `fixed` with no session (also at "Start
   again", before the first fix round). Another change: `ask_decision_check` stores `detail.tried` and
   sets `check_asked`, so a check that failed does not start again for the same state.
   A check that gives no answer writes a `failed` event with `detail.decisions` on the head, also when it
   is the full check of the PR review, or when a lens of that review fails before the full check ends.
   So does a `pr_decisions` check that answers `not_checked` for a
   decision or gives no verdict on an unsettled finding: its `decision_check` event stays before the
   `failed` one. In the PR review and in a fix round, the `decision_check` event alone says it:
   `detail.unanswered` has each unsettled finding with no answer, and the reason. After the push of such a
   round `check_asked` is set, one time for each push, so a check comes before the next round.
   `failed_check` reads the events. The owner can then ask for it again (`check_again`): `PrDecisions`
   checks the unsettled findings, or all decisions when the PR review ended with no full check on the
   head (`full_left`). `look_soon` makes the next poll come at once; the API calls it after a decision
   was changed, so `application/decisions` knows no work order.
   A check knows a `deferred` finding by its open deferral only (`DecisionFindings.earlier` leaves it
   out). After a person closed the deferral, the next check reports the difference as a new finding.
   **The section "Decisions" of the page** (`decisionview.py`, no write). The last full check with the
   later partial ones over it, and what happened to the findings since: a deferred one shows `deferred`,
   a sent-back one `not_obeyed`. Null (no section) means that no check ran; a check of zero decisions gives
   `checked: 0`, and the page says that no decision applies. A decision finding is only here, not in the
   findings of the page.
   **The commands of a reviewer** (MERIDIAN-170). `sandbox.py` runs one command in the clone under `srt`:
   `shell` is the one way for the gate, the red proof and a reviewer. It waits for the command, not for
   its output (files in place of pipes), then kills the process group: a background child holds neither a
   gate check nor a reviewer. `runs.py` (`Runs`) is the tool `run` of one reviewer session. Its input is a
   command and new files; its output is `run <n>: exit <code>` and the last 200 lines. It holds the two
   time limits. A refused path, a file that cannot be written or a NUL in a file gives the reviewer a
   text, and the run takes no number. `Runs.check` compares the `proof` of a finding (run, line, expected)
   with the output that the reviewer saw, and gives `proof` or `proof_refused` for the `detail` of the
   finding. `ReviewSessions` (`reviewsession.py`) closes the runs before the session ends: no command runs after it, and the
   clone is at its head. Each session gets the tool except the one of the review brief.
   `Workspaces.scratch` lends the clone to one command: it waits for its turn, puts the clone at the head,
   writes the new files, and at the end puts the clone back and removes the files. The sandbox profile of
   these commands has `.git` read-only.
   **The permissions of the sandbox** (MERIDIAN-168, MERIDIAN-274, MERIDIAN-278, MERIDIAN-280). `Workspaces.permissions` gives three, from the files
   of the base commit only: `local_ports` for Gradle at the root and for a `*.csproj` in any folder, and `certificates`
   (the certificate service of macOS) only for a `*.csproj`. `swift_temp` holds the names in the account's temp folder that Swift
   writes, only on macOS, for a `Package.swift` in any folder, and with the owner's switch `swift_temp_folder` on; an `.xcodeproj` also gets
   the names of Xcode. It is never the whole folder: `xcrun_db` and the sockets of `srt` are there. The agent's session, the check on the base commit, the gate
   and the commands of a reviewer use the same value.
   **The app tests** (MERIDIAN-280). A run builds an app in the sandbox, and only its finished tests run outside. `bin/xcodebuild`, first
   in the `PATH` of each command on macOS (`command-env.sh`), adds what a build needs in the sandbox, and removes the test products of
   earlier builds. `bin/meridian-app-test` writes a request in the run folder; `AppTests` (`apptests.py`) answers it in
   `<work_dir>/app-tests/<run id>`, which the sandbox can only read. `apprequest.py` reads the request and the product, which are
   untrusted and follow no link. `appletools.py` starts the programs of Xcode with an argument list of Meridian's own and no key in the
   environment. `app_tests_open` (`appserve.py`) opens this for one step of a run, and only when the base commit has an Xcode
   project: the coding session with the check on the base commit, a fix round, the reviewers, and the checks and the red proof of the
   gate. It is closed for the planted bugs. Each start is an `app_tests` event. `DevelopmentService` keeps one `AppTests` for each work
   folder. They share the lock for Mac tests, and a save sets `on` in all, because the owner's switch
   `app_tests_outside_sandbox` acts at once. A save can switch it on only when no run works (`DevelopmentService.refusal`),
   so an agent that reaches the settings API cannot open the way out of its own sandbox while its run works. At its start the service deletes the simulators that a crash left.
   **Docker and local services** (MERIDIAN-158, `services.py`). With the owner's switch `local_services` on, only on macOS, each
   session and command of a run gets the local ports and the Unix socket of Docker. `LocalServices` finds the socket, Compose
   and buildx outside the sandbox, and gives them with the variables `DOCKER_HOST`, `DOCKER_CONFIG` (a folder of the run, without the
   owner's sign-in data) and `COMPOSE_PROJECT_NAME` as an `Access`; `Workspaces.permissions` adds it to the permissions of the repo.
   When Docker does not answer in 5 seconds, a run gets only the ports. Each command of the gate, of a reviewer and
   of the base check reads the switch when it starts, so off acts on the next one. A coding session reads it when it opens, and keeps its access until
   it ends. The switch goes on only when no run works (`DevelopmentService.refusal`). At the end of each pass of a run, also after a cancel, and at the start of
   Meridian for the runs that a hard stop left, Meridian removes the containers, networks, volumes and built images of the Compose project
   `meridian-run-<run id>`, and nothing else: a pulled image stays. The next pass of a run waits for this. The gate does the same before its checks, and before each command of the red
   proof on the new and on the old code: a proof starts with nothing that an earlier command left. It gets this as one callable (`fresh`) and knows no Docker.
   **The repo of an integration work order** (MERIDIAN-299). It is the one repo of the components of its scenarios (`order_components` in
   `docmodel/integration_repos.py`, `integration_repo` in `readiness.py`). Meridian finds it at each read of the queue, and stores it nowhere. With
   more than one repo, or a component with no repo, the order has no repo and is built by hand. The plan runs on an integration plan get the repo of each
   component (`component_repos`, a function that `serve` gives to `DraftRunner`), and `check_repos` gives its findings to their repair loop. Ratify does not call it.
   **An integration run** (MERIDIAN-158). A run of an integration work order uses the same states, loop, gate and poll. It has two agents
   with the verb `code`, and a session for each. The test agent did not write the code. It writes one system test for each `proof` scenario, and one
   break: a small change of the product code that the test must find. The correction agent changes the product code. `integration.py` has the
   rules, with no store and no clone: which files each agent may change (`for_tests`, `protected_of`), and which agent has the next round (`next_taker`;
   the test agent goes first). `agentround.py` (`AgentRound`) is one fix round of one agent: its session, its prompt and the check of its files.
   The protected files are the files that the test agent committed, but not manifests, lock files and the configuration of the checks. Code compares their
   blob ids before and after each round of the correction agent.
   `scenariostep.py` (`scenario_step`) is the proof. Its input is the head, the tests and the breaks. It runs each test, and when all are green it
   makes each break in the clone (`Workspaces.lent`: the clone goes back to its head) and runs the test of that scenario again, which must be red.
   Its findings are a red test, a break that its test does not find, and a break that is not valid. It runs before the first review, after each
   fix round, and in the gate, where it takes the place of the red proof. The finding of a red test keeps its head: at that head it stays
   red, so a test that is not stable cannot hide its own red result. The exception is a finding with the owner's answer to a dispute. `systemtests.py` (`SystemTests`) connects the step to the loop and to the fix round after the PR.
   The two agents share the 5 rounds before the PR. An agent can give a finding to the other one, one time for each finding.
   `scenariodisputes.py`: a dispute about a red test stops the run before the PR and becomes a question on the TDD. After the PR it stays on the page of the PR.
   `dev_run.integration` (migration 0059, `IntegrationRecord`) keeps the protected files, the plan revision, the last head that Meridian checked, the
   session of the correction agent, and the head and the result of each break of the last scenario step (only for the page). After a stop or a
   failed session, the next start puts the clone back to that head; after the PR, each round starts from the head of the PR.
   A service that is missing (`ServicesMissing`) is no finding. After the PR, a round that it stops before an agent works does not count.
   **The start check** (MERIDIAN-293). After each wave Meridian starts the app of each changed repo on its branch. `startcheck.py` (pure) says
   which repos are due and why the next wave waits. The barrier is open when no wave holds, or no work order of the lowest wave that holds
   has a run; only then is a repo due. It is due when a run of the TDD was merged in it after the confirmation of the start command and after its
   last check was made, or when that check is `interrupted`. The table `start_check` (migration 0060) has one row for each check: `waiting`, `running`,
   `passed`, `red`, `skipped` or `interrupted`. The rows are the only state, so a restart loses nothing. `DevelopmentService._step` makes the
   `waiting` rows before it starts a wave. `take_start_check` takes the oldest one when none runs, because two apps can use one port. `StartSlot`
   (`startslot.py`) holds one check from its `running` row to its end, with its trace and its metrics (`start_metrics.py`). `run_start` (`startrun.py`) is the
   check: a new clone with the id of the check, a look at the ports that the command calls (`portcheck.py`: one that is in use is red, and the command does not run), the command through `in_clone` (`basecheck.py`, shared with the check command on the base commit), and after
   a red one the lines of each container (`LocalServices.logs`). The containers and the clone go at the end, also after a cancel; the start of
   Meridian does it for a check that a hard stop left, and no check begins before that. `unrecorded` holds the next wave while a ticket is done
   and its pull request has no end yet: the ticket is completed before the run is `merged`, so the repo would not be due yet.
   **The tests of earlier scenarios** (MERIDIAN-294). `EarlierGuard.check` (`earlierguard.py`) puts the parts in order and writes nothing.
   `earlierlinks.py` makes the links from the reports of the merged runs of the repo and the latest ratified documents: there is no table.
   `oldtests.py` runs the old test on the head and knows no agent and no store. It also leaves out a test that another run merged after the start of this run, when the fork does not have it (`earlier_links`). `earlierjudge.py` is one session, one tier above the coder,
   for each scenario that is not `held`. For each `proves`, code runs the command of the test that the judge named: a red one is `fails`. `earlierrules.py` and `earlierback.py` (pure) make the findings, the question and the entries of the event
   `earlier_tests`. The events of the run are the only state (`ownerquestions.py` reads the questions from them), and the last `earlier_tests` event holds
   all places: a later check uses an answer of the judge again while the text, the files and the owner's answer are the same. `loop.py` calls the guard before the first review and after each round, and a question stops the run (`earlierquestion.py`). `prfix.py` calls it
   in a round with a new head, and `earlierpr.py` writes the findings, the questions and the event only after the push. `earlier_metrics.py` counts the results.
   **The red proof** (MERIDIAN-169, `redproof.py`, `red_proof`) is a step of `run_gate`, after the
   check commands and before the scans. Its input is the clone at the head, the base commit and the
   test entries of the proof scenarios (`proof_tests`: each has the `command` of the agent's
   report). It runs each command on the head, then inside `Workspaces.old_code`, which restores each
   file that `base..head` adds, changes or deletes to the base, except the test files (`is_test`,
   and the paths of the entries). The clone goes back to its head at the end, also after an error or
   a cancel. `old_code` and `scratch` share the marker file `.meridian-old-code` in the run folder: it
   says that the clone is lent to a command, with the old code or with new files. It is written first
   and removed last: `Workspaces.restore_left` repairs each folder with the marker at
   `meridian serve` start (`DevelopmentService.start`), and `prepare` does it at "Start again". Its output is
   the findings `gate:red-proof` (green on the old code, with the output of that run) and
   `gate:proof-command` (red on the new code), and one note. `finding_key` knows them by source,
   path, scenario and test name, not by text. The answer of a fix round has a list `proof`:
   `FixOutcome.proof` holds its entries, and `merge_proof` replaces the entries of the scenarios
   that changed in `run.report`. After the PR, `prfix.py` stores them only when the round's commits
   are in the PR.
   One exception to "no reviewer answers a finding that code raised" (a finding of source `decision`
   also goes to `Reviewer.answer`, prompt `dispute-decision.md`): `record_answers` gives a
   dispute of a source in `JUDGED_BY_CHANGE` (`gate:red-proof`, `gate:planted-bug`) to
   `Reviewer.answer` (prompts `dispute-red-proof.md` and `dispute-planted-bug.md`, with the brief
   and the package of the run's own change). Accepted is `dispute_accepted`, rejected is
   `dispute_rejected`; `sync_findings` raises neither again, and closes a rejected one that the
   check no longer gives. A known `gate:*` finding takes the check's new text and detail; an answered
   one keeps its text.
   **The planted bugs** (MERIDIAN-240, `plantedbugs.py`, `planted_bugs`) are a step of `run_gate`, after
   the red proof and before the scans. Its input is the clone at the head, the base commit, the proof
   tests and the known findings of this step. It chooses the lines (added lines of code files, those of
   open findings first), gives them to an `Adapter`, and makes the note, the numbers and, with
   `plantedfindings.py`, the findings `gate:planted-bug`. An adapter only starts its tool and reads its
   report: `cosmicray.py` (with `pythontests.py`, `pyteststart.py` and `cosmic_ray_pick.py`),
   `strykerjs.py` (with `jspackages.py`), `strykernet.py` (with `dotnetprojects.py`, which finds the project of a file and its
   solution; `mutationreport.py` reads the reports of both Stryker tools), `gremlins.py`, `cargomutants.py` (with `cargobuild.py`, which
   asks the compiler if the code of a bug is in the build, and `cargofeatures.py`, which takes the features from the proof
   commands), `xcmutate.py` (Swift packages) and `pit.py` (with `pitreport.py`, which reads its report, `jvmbuild.py`, which gets the classes, the class path and the test settings of each module from Maven or
   Gradle, and `javasource.py` and `kotlinsource.py`, which read the package and the types of a file and say which bugs are only in code that the compiler makes). `planters.py` has the list of adapters: a new language is one new
   adapter there. A tool with no result raises `NotDone`: a note and no finding, never a failed gate. The
   clone is lent by `Workspaces.lent`, with the marker file of the red proof. Only a command that asks for
   local ports gets them (StrykerJS, Stryker.NET, and a build with Gradle), and only one that gives a folder for Unix sockets gets it (PIT), each from a
   settings file of its own; in a Gradle or C# repo, and with the switch for local services, each command has the local ports. The step also returns the known
   findings that it did not try (`untried`): `sync_findings` keeps those open, because no test showed
   that they are fixed. `planted_metrics.py` counts the bugs and the steps, with no file name and no code.
   `strykernet.py` has two rules, because Stryker.NET ties code that runs once to one test only. With VSTest, a second run tries each
   bug that no test caught with all tests; with no second result the project is `NotDone`. With Microsoft.Testing.Platform, whose one
   process stays for all bugs, the coverage is `perTestInIsolation`, and a bug that the report marks `static` makes the project `NotDone`.
   `xcmutate.py` runs the tool once for each package, in a copy that the tool makes of the repo. It downloads the tool for each run and
   checks its checksum, because the tests of the package before could change it. It gives the tool a config of its own, because a file
   of the repo could turn the bugs off. The tool writes its logs in the account's temp folder, so `swift_temp` has the name `xcmutate-*.log`.
   After each tool the step ends every process whose command line has the folder of that tool (`processes.py`): a planted bug can make a
   test that never ends, and `swift test` starts it in a process group of its own.
7. **The PR and its verdict** (MERIDIAN-155). Two modules. `verdict.py` (pure code): the CI
   result of the Actions runs and the commit statuses (`running`, `green`, `red`), the verdict
   (`checking`, `passes`, `has_issues`) and its reasons, the text of the commit status and the
   text of the PR comment. `watch.py` (`PrWatch`): one poll of one `pr_open` run, in this
   order: the PR's state (a merged or closed PR goes to the end step, see 10), a
   head pushed from outside (recorded and followed in the clone), the merge of the base when
   the PR is `behind` or `dirty` (pushed, never forced; a conflict is a finding), CI (a finding
   for each failed job, with its log tail), the decisions that changed (see 6), then the verdict. A PR that cannot merge does not wait
   for CI: GitHub runs no `pull_request` workflow during a conflict (MERIDIAN-182). The verdict
   goes to GitHub first (the status `meridian/review` and one comment that Meridian edits), then to the run in one
   transaction; nothing is written when it did not change. The service's poll runs one
   `PrWatch` for each open PR, each in its own `try`. The GitHub calls go through the
   `CodeHost` port (`GitHubPulls`); the job log is read from its redirect without the token.
   Migration 0041 adds `verdict`, `verdict_sha`, `verdict_reasons`, `verdict_comment_id`,
   `merged_by` and `merged_at` to `dev_run`. The poll's findings have the stage `pr`. Its
   events are `push`, `ci`, `verdict`, `merged` and `closed`. A red CI run with no failed job
   is a finding too, and a CI log that is missing is read once more.
8. **The loop after the PR** (MERIDIAN-173). `prfix.py` (`PrFixLoop`) is one round after the
   PR. It resets the clone to the PR head. A due conflict starts a base merge that stays open
   for the agent. `CodingRun.fix(base_tier=, base=)` runs the session: rounds 1 and 2 resume
   it, rounds 3 to 5 start a new one a tier above `tier_pr`. A merge that the agent left is
   aborted. Then: the no-CI gate (`run_gate(base=)`), the weakened-check scan over the run's
   own change (`fork..head`), a scoped re-review, the push (never forced), and back to
   `pr_open`. What these checks close becomes `fixed` only after the push. A round that fails or
   pushes nothing also goes back to `pr_open`. The cap is 5
   rounds after the PR (`rounds_post`). Migration 0042 adds `rounds_post` and `tier_pr` to
   `dev_run`. `take_waiting` takes, in this order, a due `pr_open` run (verdict `has_issues`
   on its head, an open Important finding of stage `pr`, under the cap or `asked`,
   see 10), then `coded`, then `waiting` (the PR review and the decision check come first; see 9); a no-CI head with no gate gets a gate-only pass. The functions that the loop
   before the PR and this loop share are in `findings.py`: `sync_findings`,
   `record_answers`, `weakened_findings`, `check_quotes`, `lines_at`, `merge_same` and
   `add_reviewer_findings`. The set-up of a reviewer and of the decision check (`make_judge`) is in `reviewers.py`. At a restart a `fixing` run with a PR goes
   back to `pr_open`; "Start again" is refused for a run with a PR.
9. **The PR review** (MERIDIAN-174). `prreview.py` (`PrReview`) is one review of the PR head, in
   the style of `PrFixLoop`: code picks the lenses (`pick_lenses`), the lenses run at the same
   time under one slot, code checks each finding (path, line, quote; `outside_hunks`; a
   wrong line number becomes that of the one line with the quote), one
   verifier session keeps or drops each finding and groups duplicates (`apply_verify` drops a proven one
   only with a `proof_wrong`, and the kept one of a group takes the proof of another), and the findings are
   stored with the source `reviewer:<lens>`, the stage `pr` and the verifier's severity. The check
   against the decisions stores its own findings, and the verifier does not judge them. Any
   failure of a lens, of that check or of the verifier stores no lens finding and writes a `failed` event
   (`{"pr_review": true, "reason": ...}`) on the head. `take_waiting` takes, in this order: a
   `pr_open` run with `pr_review_sha IS NULL` and no failed review on its head (`pr_review`),
   one with `check_asked` (`pr_decisions`), a due fix round or gate-only pass (`fixing`), `coded` (`review`), `waiting` (`coding`). A
   restart moves a `pr_review` run to `pr_open`. `decide` takes `reviewed` and `review_failed`:
   the review rules come before the CI wait, so a run that is not reviewed is `checking` with
   the reason "The PR review has not run yet", and a failed review is the first reason (a
   `checking` verdict while CI runs, `has_issues` after). The re-review of `PrFixLoop` takes the
   open lens findings that are not `pre_existing`. A dispute of a lens finding goes to
   `Reviewer.answer` with the lens text. Migration 0043 adds `pr_review_sha` to `dev_run` and
   `pr_review` to the state check.
10. **The end of a PR and the owner's presses** (MERIDIAN-178).
    - **The end step** (`prend.py`, `PrEnd`) is the one place for the steps after a merge or a close.
      Its input is the run, its ticket and the closed PR as GitHub gives it. Its order is: the ticket
      (merged: `TicketService.pr_merged` completes it; closed: `pr_closed` only comments), the run
      folder (`Workspaces.remove`, MERIDIAN-172), then the state `merged` or `closed` with its event.
      The state is last. So a stop of Meridian in the middle leaves the run in `pr_open`, and the
      next poll runs the step again. A ticket error does not stop the end: it goes into the event as
      `ticket_error`. `PrWatch` calls the step when the poll sees the PR closed, and a press calls it
      at once. The poll also reads the PR of a `stopped` run (its work order left the plan), only for
      its end.
    - **The poll's order.** `poll_once` stops the runs that left the plan, watches the PRs, steps the
      queues, then fills the slots. So a merge starts the next wave in the same poll.
    - **The lock.** One `asyncio.Lock` in `DevelopmentService` (`_prs`) is held by each call of
      `take_waiting`, each poll of one PR, each press on a PR, and each stop of a run that left the
      plan. So the agent never takes a run that the owner merges. No agent session holds it. One lock
      in the process is enough, because one `meridian serve` changes the runs of a database.
    - **The buttons** (`actions.py`, pure code). `actions(run, fix_due, has_ci)` says which of
      "Merge", "Add a note", "Close the PR" and the retry button are on, and why one is off. The page
      shows its answer and the presses refuse with it, so the rule has one copy. The owner can overrule
      the verdict reasons of the kinds `findings`, `tests` and `review`, never `ci`, `mergeable` or
      `decisions` (the unsettled decision findings, which are not in `findings`). In a
      repo with no CI, a counted `gate:check` finding is a `ci` reason (`decide`).
    - **The presses** (`service.py`). `merge` runs one full poll of the PR, refuses a head that is not
      the one of the page, calls `PUT …/merge` with that `sha` and `squash`, then writes the `merge`
      event, sets the counted findings to `overruled` and runs the end step. After a failed call it
      reads the PR once, so a lost answer of a merge is a merge. `close_pr` comments, closes and runs
      the end step; it reads the PR after a failed close in the same way. `add_note` adds an Important
      finding with the source `owner`. `retry` opens the counted `conflict` and `ci` findings again, and
      in a repo with no CI the `gate:*` ones; a `pre_pr` one moves to the stage `pr`.
    - **The presses on a decision finding** (MERIDIAN-223). `check_act` says when "Check again" is on: the PR
      is open, and no round and no check is due. "Send back" and "Defer" also need a finding that waits
      for the owner (`waits`; `decision_acts` for the page). An open finding under the cap does not wait,
      also while CI runs and no round is due yet: the agent acts first. `send_back` opens the finding again with
      `detail.refused`, so the agent may not dispute it, and asks for a round. `defer` settles it and
      stores the deferral in one transaction. After each of the two, one poll of the PR runs.
      `check_again` asks for a check after a failed one on the head.
    - **`asked`** (migration 0045, a column of `dev_run`). A note, a retry and a "send back" set it. An asked run with
      `has_issues` on its head is due for a fix round also past the cap. `take_waiting` clears it when
      it takes the run for `fixing`, so one ask gives one round. A round past the cap that a rejected push
      or a restart ended is `asked` again; so is the last round under the cap when it had an owner's
      note or a sent-back finding.

The routes (`meridian.adapters.api.development`) are transport only. A refusal is
`DevelopmentRefused` (409).

| Route | Does |
|---|---|
| `GET /documents/{id}/development` | the runs of a TDD's work orders and the presses (404 before the queue) |
| `POST /documents/{id}/development/start` | start a wave |
| `POST /documents/{id}/development/pause` and `/resume` | pause and resume the TDD |
| `POST /documents/{id}/development/runs/{run_id}/again` | start a stopped, failed or interrupted run again |
| `GET /documents/{id}/development/work/{work_order}` | the work order page: the newest run, its brief, findings, events and buttons |
| `POST /documents/{id}/development/work/{work_order}/merge` | merge the PR at `sha`, with `overrule` for open issues |
| `POST /documents/{id}/development/work/{work_order}/note` | add the owner's note and ask for a round |
| `POST /documents/{id}/development/work/{work_order}/retry` | ask for one more round for a conflict or red checks |
| `POST /documents/{id}/development/work/{work_order}/close` | close the PR with a reason |
| `POST /documents/{id}/development/work/{work_order}/decisions/{finding_id}/send-back` | refuse the exception: one more round for the finding |
| `POST /documents/{id}/development/work/{work_order}/decisions/{finding_id}/defer` | permit this one difference, with a reason |
| `POST /documents/{id}/development/work/{work_order}/decisions/check` | check again after a check that failed |

The deferrals are on the routes of the decisions: `GET /decisions/{id}/deferrals` (the open ones, also
of the decisions that it replaced) and `POST /deferrals/{id}/close`.

The route `POST /documents/{id}/queue/tier` answers 409 "The run has started" for a work order
that has a run that is not `merged` or `closed`. Meridian reads `[development]` of
`meridian.toml` once, at `meridian serve` start (`apps/meridian-cli/.../config.py`).

### 5.10 A page request (MERIDIAN-128)

- **The cache.** One middleware of the API opens a local cache for each `GET` request
  (`application/request_cache.py`, a `ContextVar`) and closes it when the request ends. In that
  time `MeridianStore` reads the same thing once: the same read gives the same result in one page.
  There is no cache between requests. `POST`, `PUT` and `DELETE`, the agent runs, the poll of the
  development stage and the CLI have none. Each write empties the open cache.
- **Reads without a transaction.** A read method uses `_read()`: a connection of the pool in
  autocommit mode, with no `BEGIN` and no `COMMIT`. A write, and a read with a row lock, use `_tx()`.
- **The rule: a new read method of the store has `@cached_read`.** A test of the source fails when
  it is missing, or when a method that writes has it.
- **Shared data.** The functions of a page get the same cached object, so code that changes one
  makes its own copy first. The API tests fail when a page changes a cached result.
- **The queries of a page.** `apps/meridian-api/tests/test_page_queries.py` fails when a page sends
  the same query to Meridian's tables twice (it does not count the queries of Binnacle), and when a
  new `GET` route has no case in its table `PAGES`. It also fails when a component adds more than 10
  queries, or not the same number each time, to the TDD, low-level TDD, components, queue or plan
  page. This test covers components with no plan and with a draft plan. With ratified plans or an
  integration plan, the growth of the components page and the integration plan page is 11 to 17
  (MERIDIAN-211).

---

## 6. Package Layout and Technology

Meridian is a **polyglot monorepo**: Python services and libraries alongside
TypeScript UI packages. Libraries live under `packages/`; runnable
applications live under `apps/` (reorganised 2026-11-14 after the owner's
review: Meridian is the top-level product, not a library others embed, so the
earlier five-way Python package split — copied from `binnacle`'s
library-shaped layout — bought boundaries that folders and import-linter
already enforce, at the price of five `pyproject.toml` files):

```
meridian/
  pyproject.toml · uv.lock              # uv workspace (Python members)
  package.json · pnpm-workspace.yaml    # pnpm workspace (TS members)
  scripts/check.sh                       # one section per member, both toolchains
  packages/
    meridian-core/          # py   the library: meridian.domain + meridian.application
                            #      + the adapter modules meridian.adapters.store
                            #      (Postgres `meridian` schema, yoyo set) and
                            #      meridian.adapters.integrations (embedder,
                            #      the Plane and GitHub adapters, and ticket_systems:
                            #      one entry for each ticket system, §5.5)
    meridian-ui/            # ts   React component library (Vite lib build)
  apps/
    meridian-api/           # py   FastAPI app, REST + MCP, mounts binnacle-router
    meridian-cli/           # py   operational tooling (decisions lint, decisions
                            #      ingest, docmodel show); as a pipeline surface,
                            #      re-deferred (DEC-0010). Still an adapter,
                            #      never a second implementation
    meridian-web/           # ts   the application shell; a RUNNING tier in the
                            #      MVP (DEC-0009), with no application logic.
                            #      Carries the MVP surface: the FR-6.4 views
                            #      (DEC-0010, DEC-0011)
```

Tradewind and Sextant are the fleet's own libraries and are called directly
from the application layer — a dedicated adapter package around a library that
is already a port would be a second abstraction over the first. The adapter
*modules* that remain exist for real seams: the store is a driver, the
embedder is an optional heavyweight dependency, and an issue tracker has
interchangeable providers.

**Sextant runs as a process.** The architecture scan (§5.8) runs Sextant's command
(`[sextant] command`) in its own process and environment, not `sextant.api` in Meridian's
process. Sextant pins Tradewind at an old commit and Meridian pins `v0.18.0`, so one Python
environment cannot hold both. A process also keeps the memory of a JVM build out of
Meridian, and Meridian can stop it at the time cap. It is the shape of the cloud sandbox
(MERIDIAN-142).

**One importable namespace across three distributions.** The Python members
(`meridian-core`, `meridian-api`, `meridian-cli`) are separate distributions
that share a single `meridian` namespace (PEP 420): `meridian.domain`,
`meridian.application`, `meridian.adapters`. This is not cosmetic — §3's
layering contracts are expressed over that root package, and separate
top-level names would make them inexpressible. The cost is `mypy_path` plus
`explicit_package_bases` in the mypy configuration, and the import-linter
contracts living in one package's `pyproject.toml` rather than three, since
each contract concerns the root package as a whole.

**One §3 contract cannot be an import-linter contract.** DEC-0004 rule 2 —
nothing may import `binnacle_core.adapters` — is
implemented as an AST import test instead, because import-linter's forbidden
contracts require the target to be installed as a root package and the embedded
module is neither a PyPI distribution nor a dependency yet. The reason is
recorded where the contract would otherwise sit.

Each package owns its own tool configuration — Python packages a `pyproject.toml`
carrying their mypy, import-linter and pytest config; TS packages a
`package.json`, `tsconfig.json`, `biome.json` and Vite/Vitest config — and its
own `CHANGELOG.md`. `check.sh` orchestrates: `uv run …` with the per-package
config for Python members, `pnpm --filter <pkg> lint|typecheck|test|build` for TS
members. CI splits into a **python** job and a **web** job behind one required
gate, so a failure names its toolchain.

### The Node tier runs, and cannot attest

`meridian-web` is a running presentation tier in the MVP
([DEC-0009](decisions/DEC-0009-node-tier-in-mvp.md)), not a build step. Three
rules keep the attestation invariant that NFR-7 and DEC-0004 rule 6 establish:

1. **Node may authenticate; Python never accepts an asserted kind.** The Node
   tier may own the login flow and mint an internal token. Python derives the
   `Actor`'s kind from that token's *provenance* — a token stands for a human
   only because a human authentication event produced it — and never reads a
   caller-supplied `kind` or user id. Agents authenticate with their own
   credential and resolve to `agent:<id>`; no server-side render may carry the
   operator's credential into work the operator did not request. Deployment
   binds `meridian-api` to local-only connections so the Node tier is the
   sole ingress. The threat here is custody of "a human did this", not an
   external attacker: a false audit entry is undetectable because it is
   internally consistent, and both realistic causes — a session defect, agent
   traffic on a human credential — sit inside the perimeter.
2. **Node holds no application logic and no data access.** No gate logic, no
   lint logic, no document mutation, no database driver in its `package.json`,
   no embedded module. Its only backend dependency is the generated OpenAPI
   client. Server-side *rendering* is permitted; server-side *data access* is
   not. Note the tension this creates with idiomatic server components and
   server actions, which fetch data directly — following a framework tutorial
   will violate this rule.
3. **Types are generated, never mirrored** (below).

NFR-1's "never a second backend" is clarified by rule 2 rather than
contradicted: this tier is not a backend precisely because it has neither
application logic nor data access. One that acquired either would be.

### The MVP surface is authoring by direction (DEC-0010, DEC-0011)

`meridian-web`'s first views let the operator direct the pipeline and review
its proposals
([DEC-0010](decisions/DEC-0010-web-review-surface-and-db-stored-documents.md),
widened by
[DEC-0011](decisions/DEC-0011-authoring-by-direction-in-the-browser.md),
FR-6.4): list documents, render one, start a PRD from a brief, comment on a
block, ask for a revision, diff a proposed revision, accept/reject, close a
finding, ratify, accept/reject a feature set, ask for an FRD draft. The
operator types briefs, comments and reasons, never document text. It is **not
an editor**: BlockNote and the OQ-1 spike stay deferred, and every proposal is
written by one of Meridian's own agents through the application layer. Accept
makes a proposed revision the current draft; ratify is the separate act of
§5.2/§5.3, through the same application layer and attestation path — the
browser replaces the terminal, not the pipeline. If the views slip, proposed
revisions additionally render to markdown gated via PR until they land (the DB
stays authoritative; the files are a mirror). The revisit triggers for this
surface growing into an editor by accretion are recorded in DEC-0010 and
DEC-0011. DEC-0011 names two additions §4 does not yet have — a state on a
revision and a stored brief per document; they land with the storage design.

### Two cross-language rules

- **Types are generated, never mirrored.** FastAPI emits OpenAPI;
  `meridian-web`'s and `meridian-ui`'s request/response types are generated from
  it. Hand-maintained TS mirrors of pydantic models are the same
  one-rule-two-homes defect FR-1.16 exists to remove, at the language boundary.
- **DEC-0006's component-library constraint is enforced by the package
  boundary.** `meridian-ui` may not depend on `meridian-web`, and its
  `package.json` declares no router or app-shell dependency — a check, not a
  convention. The dependency runs one way only, which is also what keeps the
  library consumable by a future standalone Binnacle UI.

| Choice | Decision | Why |
|---|---|---|
| Backend | Python ≥ 3.13 | NFR-1; matches `binnacle-core`'s floor, which this process embeds |
| Web | FastAPI ≥ 0.115 | `binnacle-router` already returns an `APIRouter`, so mounting is native |
| DB | PostgreSQL 18 + pgvector, one database, two schemas | DEC-0004 rule 1, as amended by `FLEET-0001` |
| Driver | psycopg3 async, **one pool owned by Meridian** and passed to each module | DEC-0004 rule 4 — Binnacle's own pool hardcodes `max_size=4` |
| Migrations | yoyo, per module, invoked separately | DEC-0004 rule 5 |
| Models | pydantic ≥ 2.9 | house choice across the fleet |
| LLM | Tradewind only, cost attributed per document and gate | NFR-3 |
| Embeddings | `sentence-transformers` in process, model `BAAI/bge-m3` (1024 numbers, pinned revision), optional `embeddings` extra of `meridian-core` | decision D5 of the decision-ingestion plan (`docs/superpowers/plans/2026-11-09-decision-ingestion.md`); an embedding call is not an LLM turn |
| UI | TypeScript · React 19 · Vite · BlockNote (MPL-2.0) + Mantine · Biome 2 | NFR-2. React 19 and Biome 2 deliberately diverge from parked `binnacle-ui` (18 / Biome 1): a React major skew against Next in `meridian-web` would be a real defect. `binnacle-ui` aligns when it is un-parked (DEC-0006). |
| JS package manager | pnpm workspaces | matches `binnacle`'s `pnpm-workspace.yaml` |
| Python workspace | uv | fleet standard |
| Quality gate (py) | ruff, ruff-format, mypy strict, import-linter, pytest | fleet standard |
| Quality gate (ts) | biome, `tsc --noEmit`, vitest, `vite build` | matches `binnacle-ui`'s `check.sh` section |
| Secrets | gitleaks pre-commit, file-scoped hooks so each language's hooks run only on its files | fleet standard |
| CI | GitHub Actions, split python/web jobs, no database: the database tests run in the local gate (DEC-0015) | fleet standard |

### Extension points

| Seam | Shape | First implementation |
|---|---|---|
| Ticket systems | one entry in `TICKET_SYSTEMS`: its link and names, its `IssueTracker` adapter and, when it has pull requests, its `CodeHost` adapter (§5.5) | Plane and GitHub (REST, MERIDIAN-145); others later |
| LLM / agents | Tradewind backend selection | subscription-backed SDK locally |
| Grounding sources | each optional, gap-aware (FR-2.1) | Binnacle + Sextant; the node store from the fast follow |
| Document types | closed set, template + schema + lint rules per type | the four of FR-1.1 |
| Feature decomposition | agent proposes, human confirms; FRDs flat (DEC-0007) | Tradewind-backed extraction |
| Delta kinds | registry with a coverage map (FR-3.5) | OQ-3's starter set |
| Module UIs | React component library, host-injected client, no `Actor` | none ([DEC-0006](decisions/DEC-0006-ui-ownership.md)) |
| Embedder | `binnacle_core.Embedder` Protocol, chosen in `open_store` (rules below) | `sentence-transformers` in process |

### Embedding rules

Embeddings are made in process today. A second implementation — for example an
adapter that calls an embedding service — may be added later. These rules are not
checked by a test; they are binding all the same, and a change that breaks one needs
the operator's approval first (GUIDELINES §1.1).

1. **One interface.** Every embedding goes through `binnacle_core.Embedder`: texts in,
   one vector per text out. Only an adapter in `meridian.adapters.integrations` may import an
   embedding library or call an embedding service. No other package does either.
2. **One place chooses.** `open_store` (`meridian.adapters.cli.store`) is the only
   place that constructs an embedder. When a second implementation exists, one
   setting read there selects it. No other code constructs an embedder or reads that
   setting. Tests pass a fake through the `embedder` argument.
3. **One contract for every implementation.** `embed` returns exactly one vector per
   text, in order, each of 1024 numbers, and the adapter checks both. Every failure
   is an `EmbedderError`. Nothing is loaded and no connection is opened before the
   first `embed` call, and no call blocks the event loop.
4. **One model.** Every implementation produces `BAAI/bge-m3` vectors, because
   vectors from different models cannot be compared. An implementation that calls a
   service must state, in its module docstring and in the RUNBOOK, how it confirms
   that the service serves that model; a build that changes the numbers (for example
   a quantized one) is a different model. A change of model is a fleet decision and a
   re-embed of everything.
5. **Adding an implementation.** It takes one adapter module in
   `meridian.adapters.integrations`, one setting read in `open_store`, tests against a fake
   (no network, no model), and a RUNBOOK entry. The ingestion modules
   (`meridian.application.ingestion`) and Binnacle do not change; if they must, the
   design is wrong and the work stops for a ruling.

---

## 7. Pending Decisions

- **OQ-1 — collaborative editing.** Deferred by DEC-0006 and §5 of
  REQUIREMENTS. The seams that keep it cheap are normative now (NFR-6):
  API-only writes, identity on every mutation, block-granular addressing. The
  spike precedes any collaboration code.
- **OQ-3 — delta schema.** `delta_entry.kind` and the FR-3.5 coverage map are
  confirmed against Sextant's export schema and COVERAGE.md; Sextant's glossary
  prefers `module`/`service` over `component`, to be adopted at resolution.
- **Embedding convention** (FR-5.8). Decided for Meridian: one model and dimension
  across the corpus, `BAAI/bge-m3` at 1024 numbers (decision D5a of the decision-ingestion
  plan). Meridian owns one implementation, the adapter in `meridian.adapters.integrations`,
  under §6's embedding rules. Still pending outside this repository: the fleet
  decision record in portolan, and the Binnacle text (OQ-3, OQ-4 and the `Embedder`
  docstring) that names the earlier model.
- **The Binnacle widening cut.** Derived from §5.3's grounding needs and §5.6's
  drain contract, owned by the Binnacle repo (`FLEET-0001`).
- **Auth beyond Tailscale.** NFR-7 fixes network-level trust for the MVP; SSO
  (not Google) is a later decision with its own record.
- **PR-time Sextant diff gate.** Specified in FR-3.6 but implemented as a
  Waypoint function node (DEC-0002), so Meridian only consumes outcomes.
