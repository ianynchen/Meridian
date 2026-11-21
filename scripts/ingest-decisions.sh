#!/usr/bin/env bash
set -euo pipefail

# Fleet-scoped decision ingestion (DEC-0008 step 1b): writes the decision records of
# every repository named in decisions-registry.yaml to the Binnacle store.
#
# SCOPE. Same as scripts/lint-decisions.sh, and for the same reason: scripts/check.sh
# gates *this repository* and must not call this. This script reads records in sibling
# repositories (meridian, portolan, tradewind, binnacle) resolved through the registry's
# `fleet_root`, so it needs those checked out beside this one, and a real run needs a
# PostgreSQL database. Run it where the fleet is.
#
# Exit codes pass straight through from `meridian decisions ingest`:
#   0 clean; 1 findings; 2 could not run (no DSN, `embeddings` extra missing, store
#   unusable, unusable registry or counts file). See docs/RUNBOOK.md.
#
# A real run needs the embedder: `uv sync --all-packages --extra embeddings`. This script
# does not install it. A dry run needs neither the extra nor a database.
#
#   ingest-decisions.sh --dry-run         print the plan; write nothing (do this first)
#   ingest-decisions.sh                   ingest (DSN from MERIDIAN_DSN or --dsn)
#   ingest-decisions.sh --json            machine-readable report

cd "$(dirname "$0")/.."

# Preflight: every registered source path must resolve to an existing directory. A missing
# sibling checkout would otherwise surface as `source-shrunk ... yielded 0 records` and
# exit 1, blaming the corpus for a missing directory. Exit 2 = ingestion could not run.
# The check is scripts/decisions-preflight.py.
status=0
uv run python -I scripts/decisions-preflight.py ingest-decisions decisions-registry.yaml || status=$?
[ "$status" -eq 3 ] && exit 2

exec uv run meridian decisions ingest --registry decisions-registry.yaml "$@"
