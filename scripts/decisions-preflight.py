"""Preflight of lint-decisions.sh and ingest-decisions.sh: exit 3 when a registered source
directory is missing (`decisions-preflight.py <script name> <registry>`).

A missing sibling checkout would otherwise surface as `source-shrunk ... yielded 0 records`
and exit 1, blaming the corpus for a missing directory. Existence only: a repo that is
present on an unmigrated branch legitimately yields `no-front-matter` findings and exit 1.
Paths come from the registry, not a hardcoded list. An unreadable registry is left for the
CLI to report (it exits 2 itself).
"""

import sys
from pathlib import Path

import yaml

label, registry_file = sys.argv[1], Path(sys.argv[2]).resolve()
try:
    data = yaml.safe_load(registry_file.read_text(encoding="utf-8"))
    root = (registry_file.parent / str(data.get("fleet_root") or "..")).resolve()
    paths = [str(s["path"]) for s in data["sources"]]
except Exception:  # noqa: BLE001 -- an unreadable registry is the CLI's to report
    sys.exit(0)
missing = [p for p in paths if not (root / p).is_dir()]
if missing:
    print(f"{label}: missing source directories under {root}:", file=sys.stderr)
    for p in missing:
        print(f"  {p}", file=sys.stderr)
    print("Check out the sibling repositories (see docs/RUNBOOK.md).", file=sys.stderr)
    sys.exit(3)
