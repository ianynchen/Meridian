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
# Existence only: a repo that is present on an unmigrated branch legitimately yields
# `no-front-matter` findings and exit 1. Paths come from the registry, not a hardcoded list.
# An unreadable registry is left for the CLI to report (it exits 2 itself).
status=0
uv run python -I - decisions-registry.yaml <<'PY' || status=$?
import sys
from pathlib import Path

import yaml

registry_file = Path(sys.argv[1]).resolve()
try:
    data = yaml.safe_load(registry_file.read_text(encoding="utf-8"))
    root = (registry_file.parent / str(data.get("fleet_root") or "..")).resolve()
    paths = [str(s["path"]) for s in data["sources"]]
except Exception:
    sys.exit(0)
missing = [p for p in paths if not (root / p).is_dir()]
if missing:
    print(f"ingest-decisions: missing source directories under {root}:", file=sys.stderr)
    for p in missing:
        print(f"  {p}", file=sys.stderr)
    print("Check out the sibling repositories (see docs/RUNBOOK.md).", file=sys.stderr)
    sys.exit(3)
PY
[ "$status" -eq 3 ] && exit 2

exec uv run meridian decisions ingest --registry decisions-registry.yaml "$@"
