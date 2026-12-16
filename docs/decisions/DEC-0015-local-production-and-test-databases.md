---
id: "DEC-0015"
title: "The local Postgres is production; Docker Postgres is for tests only"
status: accepted
date: 2026-11-15
deciders: [human:ianynchen]
domain: architecture
subjects: [component:meridian, concept:bootstrap]
---

# DEC-0015 — The local Postgres is production; Docker Postgres is for tests only

## Context

Milestone 1 ([prd-frd-journey.md](../components/prd-frd-journey.md)) runs
Meridian on the owner's machine, which has a Homebrew Postgres installed, and
the test suite already runs on Docker Postgres in CI. The two must never be
confused: the owner's real PRDs and FRDs must not be reached by a test.

## Decision

The owner's ruling (2026-11-15): "We should treat the locally installed
Postgres as local production. Use docker Postgres only for testing and
integration testing."

1. **The locally installed Postgres is local production.** `meridian serve`
   uses the DSN in `meridian.toml`. The owner creates the database once;
   `serve` applies migrations and never creates or drops a database.
2. **Docker Postgres (`pgvector/pgvector:pg18`, the CI image) is for unit and
   integration tests only.** `scripts/check.sh` starts a throwaway container
   when `MERIDIAN_TEST_DSN` is not set.
3. **Tests refuse any DSN whose database name does not end in `_test`.** So a
   test cannot reach the production database by mistake, whatever the host
   or port.

## Reasoning

The data in the local database is the owner's real work. A name rule is
enough to protect it, and it needs no knowledge of the production
configuration in the tests.

## Consequences

- RUNBOOK documents `createdb meridian` and `CREATE EXTENSION vector`.
- The test fixtures check the name rule before they connect.

## Amendment (2026-12-16): no database in CI

The owner's ruling (2026-12-16): remove the Postgres run from the CI pipeline. The image download
from Docker Hub failed at the sign-in, before any test ran. CI now runs the checks and the tests that
need no database. The database tests skip there (`MERIDIAN_SKIP_TEST_DB`). So **the local
`scripts/check.sh` is the proof for a PR**; a green CI run alone does not cover the store, the runs or
most of the API.

## Revisit triggers

- Meridian runs on a shared server, where "production" needs its own
  deployment rules.
