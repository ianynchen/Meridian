# PROJECT — delivery status

Per GUIDELINES §5. Statuses: planned | in-progress | delivered | deferred | cancelled.

| Item | Requirement | Status |
|---|---|---|
| Requirements seed | docs/REQUIREMENTS.md | delivered (2026-09-03, seed; amended 2026-11-06 for portal scope, outbox, IssueTracker port, identity) |
| Decision records DEC-0001/0002 | docs/decisions/ | delivered (2026-09-03) |
| Decision records DEC-0003..0008 | docs/decisions/ | delivered (2026-11-06) — custody, embedded topology, MVP sequencing, UI ownership, FRD boundary, bootstrap |
| Monorepo scaffold (7 packages, both toolchains, gates, CI, architecture tests) | ARCHITECTURE §3, §6 | delivered (2026-11-06) — skeleton only: no schema, no gates, no endpoints beyond `/health`; the architecture tests pass vacuously by design |
| Step 1a — decision front matter + lints | DEC-0008; `docs/superpowers/plans/2026-11-06-decision-pipeline-lint.md` | delivered (2026-11-08) — schema, corpus lints, registry, `meridian decisions lint`, 20 migrated records across the fleet, `scripts/lint-decisions.sh`, RUNBOOK. Registry PR #9 and the wiring PR may still be open |
| Decision record DEC-0012 | docs/decisions/ | delivered (2026-11-15) — the operator may edit block text; proposals and saves replace per-round accept (partially replaces DEC-0011) |
| Decision records DEC-0009/0010/0011 | docs/decisions/ | delivered (2026-11-06 / 2026-11-09 / 2026-11-13) — Node tier in MVP; web review surface + DB-stored documents (partially replaces DEC-0008); authoring by direction in the browser (partially replaces DEC-0010) |
| Step 1b — Binnacle ingestion of the corpus | DEC-0008; FLEET-0002 | delivered (2026-11-12) — `meridian decisions ingest` (record, link, verify, embed) with `--dry-run` and `--json`, `scripts/ingest-decisions.sh`, the bge-m3 embedder adapter (optional `embeddings` extra), RUNBOOK. The eleven records that had no reasoning heading got one (PRs in the four repositories, 2026-11-12), and the first real ingest ran on 2026-11-13 into the local `meridian` database: 21 records, 11 links, 21 embeddings, verification clean; a second run changed nothing. Deferred: `--accept-drift` and the moved-path update (need a Binnacle metadata verb). The graph checks retire only after ingestion plus an oracle comparison (RUNBOOK). Spec: `docs/components/decision-ingestion.md` — step 1b ships ingestion plus a verification pass; the oracle comparison is M3 work |
| Step 2 — document-model declaration + generated templates/lints/prompts | FR-1.16; `docs/components/document-model-declaration.md` | delivered (2026-11-14) — designed 2026-11-13, amended 2026-11-14 after the owner's review (blocks and review items in the content model, vendor-strict output schema, pydantic declaration models, directional grouping, system-populated parent link), then built: `v1.yaml` as package data with PRD and FRD; generated template, single-document checks (26 finding codes incl. stem matching and forced ratings), output schema and format instructions, all from code that names no document type; `meridian docmodel show`. The workspace is reorganised into `packages/` and `apps/` (store and integrations folded into meridian-core; meridian-router is now apps/meridian-api). Deferred: cross-document checks and the version-freeze test (the storage piece). Plan: `docs/superpowers/plans/2026-11-13-document-model-declaration.md`. The later pieces and the decisions already taken for them: `docs/components/authoring-pipeline.md` |
| Step 3 — document storage (documents, revisions, proposals, briefs, items as threads, every authoring act as a service) | `docs/components/document-storage.md`; DEC-0012 | delivered (2026-11-15) — the `meridian` schema with yoyo migrations, the `MeridianStore` adapter and every authoring act (create, submit, reject, save, comment and item settling, ratify with the outbox, rendering and diffs), tested against real PostgreSQL, plus the declaration freeze test; deferred: assistants (piece 4), HTTP and pages (piece 5), extraction, mentions and cross-document checks (piece 6), the outbox drainer (FLEET-0001 widening). Designed 2026-11-15 through the owner's design conversation and an adversarial review (1 critical, 7 major findings, all resolved). Two-layer blocks (authored markdown + frozen normalized text), proposals/saves, derived document state, ratification as an event log, header-block anchors |
| Milestone 1 — the PRD → FRD journey (authoring-pipeline pieces 4–6: the agent runner, the verbs, the pages, extraction, consistency) | `docs/components/prd-frd-journey.md`; DEC-0014 to DEC-0021 | designed (2026-11-16) — awaiting the owner's approval; two adversarial reviews: 3 critical and 14 major findings, each decided by the owner; one FRD for each PRD; four slices, one PR each |
| Tradewind `output_schema` wiring (claude and langchain backends) | FR-1.15; the tradewind repo | delivered — Tradewind passes `output_schema` on its claude, codex and langchain backends; the remaining precondition is the Claude isolation option (Tradewind 0.14, DEC-0018) |
| Meridian CLI | §5, DEC-0008 | re-deferred (DEC-0010) — the MVP surface is meridian-web's views |
| Web surface: authoring by direction (list, render, brief, block comments, revise, diff, accept/reject, close finding, ratify, feature set, draft FRD) | DEC-0010, DEC-0011 | planned — the MVP surface |
| ARCHITECTURE.md (MVP spine) | GUIDELINES §5 | delivered (2026-11-06) — principles, C4 L1/L2, `meridian` schema, interactions, stack, extension points |
| Collaborative-editing spike (OT vs Yjs; Google Docs & Docmost survey) | OQ-1 | planned |
| Delta schema (from Sextant export) | FR-3.1–3.3, OQ-3 | in-progress — Sextant-side requirements drafted (sextant/docs/meridian-integration.md) |
| Document model + editor (BlockNote) | FR-1.x, FR-6.x, NFR-2 | planned |
| UI ownership: Meridian builds it; module UIs deferred | DEC-0006 | delivered (2026-11-06, decision) |
| Gates: PRD/FRD, TDD (technical design document) | FR-2.x | planned |
| Component specs (`docs/components/`) | GUIDELINES §5.1 | in-progress — first spec: `decision-ingestion.md` (2026-11-09) |
| Ingestion outbox | FR-5.5–5.7 | planned — MVP, unblocks the Portolan follow |
| Portolan ingestion (batch contract) | FR-5.1–5.4 | deferred to fast follow (DEC-0005) |
| Binnacle integration (record + read) | FR-2.5–2.7 | planned |
| Work orders → tickets (IssueTracker port, GitHub adapter) | FR-4.1–4.3, FR-4.1d | planned |
| Waypoint Sextant-diff node | DEC-0002 | planned — owned by waypoint repo |
| Workflow generality · multi-tenancy | §5 | deferred |
