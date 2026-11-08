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
exec uv run meridian decisions lint --registry decisions-registry.yaml "$@"
