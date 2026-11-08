#!/usr/bin/env bash
set -euo pipefail

# Fleet-scoped decision lint (DEC-0008): checks the decision records of every
# repository named in decisions-registry.yaml.
#
# SCOPE. scripts/check.sh gates *this repository*: its tests exercise the lint's logic
# against fixtures and need nothing outside the checkout. This script checks *the
# fleet*: it reads records in sibling repositories (meridian, portolan, tradewind,
# binnacle) resolved through the registry's `fleet_root`, so it needs those checked out
# beside this one. The two must not be conflated. Calling this from check.sh would make a
# repo-scoped gate (and CI, which has one checkout) depend on repositories it has no
# business knowing about. Run it where the fleet is.
#
# Exit codes pass straight through from `meridian decisions lint`:
#   0 no findings; 1 findings (of either severity); 2 unusable registry or counts file.
# 1 and 2 are different failures and must not be conflated (see docs/RUNBOOK.md).
#
#   lint-decisions.sh                   lint the fleet
#   lint-decisions.sh --json            machine-readable findings
#   lint-decisions.sh --update-counts   after a clean run, record counts in
#                                       decisions-counts.json

cd "$(dirname "$0")/.."

# Preflight: every registered source path must resolve to an existing directory. A missing
# sibling checkout would otherwise surface as `source-shrunk ... yielded 0 records` and
# exit 1, blaming the corpus for a missing directory. Exit 2 = the lint could not run.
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
    print(f"lint-decisions: missing source directories under {root}:", file=sys.stderr)
    for p in missing:
        print(f"  {p}", file=sys.stderr)
    print("Check out the sibling repositories (see docs/RUNBOOK.md).", file=sys.stderr)
    sys.exit(3)
PY
[ "$status" -eq 3 ] && exit 2

exec uv run meridian decisions lint --registry decisions-registry.yaml "$@"
