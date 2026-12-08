# meridian-core

Meridian's library (ARCHITECTURE §6): the **domain** and **application** layers
— the pure document model, the document-model declaration (FR-1.16) and the
services that gate it — plus the adapter *modules* with a real seam:
`meridian.adapters.store` (PostgreSQL, the `meridian` schema) and
`meridian.adapters.integrations` (the embedder behind the optional
`embeddings` extra, the tracker adapters behind the IssueTracker port of
`meridian.application.tickets.ports`). Layering inside the package is
enforced by import-linter: `adapters → application → domain`, the domain pure,
the application driver-free.

This distribution contributes `meridian.domain`, `meridian.application` and
those adapter modules to the `meridian` namespace package; the runnable entry
points live in `apps/` (`meridian-api`, `meridian-cli`).

Delivered so far: decision lint and ingestion, and the document-model
declaration with its generators (template, checks, output schema, format
instructions). The `Actor` factory is `meridian.application.identity`, the
single attestation site of P-5.
