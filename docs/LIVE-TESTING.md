# Live testing — the owner's checklist

This list shows what you must test with a real model. The gate and CI never call a
model, so these behaviours are not proved until you run them. Each step gives a sample
input and the result you must see. Tick a box when the step passes. When a step fails,
write down the step number and what you saw.

There are two parts:

- **Part A** runs the automated live tests (pytest). They are quick to start and they
  check the agent's output by code.
- **Part B** is a walk through the portal with one sample product, from the PRD to the
  TDD details. It tests the pages and the agent together. No test has used the pages
  with a real model yet.

Both parts use your Claude subscription. Run them only when you want to spend that
usage.

## Before you start

- [ ] Pull `main` and restart `meridian serve`. The start applies the migrations (now
      0001–0012).
- [ ] The test database `meridian_test` exists, for Part A. Part A never uses the
      `meridian` database.
- [ ] `~/.config/meridian/meridian.toml` is complete for Part B (see RUNBOOK, "Running
      Meridian locally"). Set `standard` to the model you want to test, for example
      `claude-sonnet-5-5`.

## Part A — the automated live tests

Run all of them with one command:

```bash
MERIDIAN_RUN_AGENT_LIVE=1 MERIDIAN_TEST_DSN=postgresql://localhost/meridian_test \
  uv run pytest packages/meridian-core/tests/live -q
```

Run one file only with its path, for example
`uv run pytest packages/meridian-core/tests/live/test_design_live.py -q` (keep the two
variables in front). The default model is `claude-haiku-5-5`. To use another one, add
`MERIDIAN_LIVE_MODEL=claude-sonnet-5-5` in front.

| # | File | What a pass proves | Time cap |
|---|------|--------------------|----------|
| A1 | `test_isolation_live.py` | An isolated turn cannot read a file outside its session folder. | 300 s |
| A2 | `test_prd_draft_live.py` | A PRD draft arrives as one suggestion, and you can save it as revision 1. | 300 s |
| A3 | `test_revise_live.py` | A revise run stores at least one suggestion, and its Accept makes a new revision. | 300 s |
| A4 | `test_review_live.py` | A review run completes every open review request, and raises only findings with a declared class. | 300 s |
| A5 | `test_extract_live.py` | An extract run creates the FRD, and its features claim every PRD goal. | 300 s |
| A6 | `test_describe_live.py` (2 tests) | A describe run suggests Current Architecture entries with checked evidence. The tools refuse an untracked `.env` and a file outside the repository. | 2100 s and 300 s |
| A7 | `test_options_live.py` | An options run suggests 2 or 3 `candidate` options with every required field, and changes only Solution Options and Open Questions. | 900 s |
| A8 | `test_design_live.py` (2 tests) | A design run realizes every REQ and gives at least one component. A details run gives delta entries with `driven_by` and `review-only`, and the Sextant finding. | 2100 s each |
| A9 | `test_decisions_live.py` | A decisions run on a ratified TDD records one `waiting` decision for the chosen option and one for each decided design decision in Binnacle, each with three evidence refs. | 2100 s |
| A10 | `test_low_level_design_live.py` | Low-level design rounds on one component of a ratified TDD succeed. Between rounds the test replies to each question with its recommended option and accepts the list of the agent's calls; it stops when Design Summary has an item or after 4 rounds. The low-level TDD then has a Design Summary, an Internal Structure item, Integration Scenarios, no `pending` Design Decision, a `contract-details` item for `CON-ACME-01` and an Architecture Delta entry with `parent_entry` `DELTA-ACME-001`. The Parent TDD link is unchanged. | 3600 s |
| A11 | `test_proven_findings_live.py` (2 tests) | A reviewer proves a planted bug with a run, the coding agent fixes it, and the PR opens with no file of the proof. A PR review keeps a finding with a proof, and the clone is at its head. They use Sonnet and Opus, also with another `MERIDIAN_LIVE_MODEL`. | 3600 s each |
| A12 | `test_whole_flow_live.py` | One work order goes from the start of its wave to the merge, on real GitHub: the coding agent, the review, the gate, the push, the PR and its CI, the PR review, the brief, the verdict and "Merge". It also needs the test repo and the token (RUNBOOK, "The live test of the verdict"), without which it is skipped, and an SSH key that can push, without which it fails. It uses Sonnet and Opus. | 7200 s |
| A13 | `test_traces_live.py` | A describe run writes the row of its session, with tokens, cost, prompts and trace id. Its trace has run, session, turn and tool, and no text. The servers are local. | 2100 s |
| A14 | `test_app_session_live.py` | A coding agent builds and tests a small iPhone app with only what its prompt says: one missing function, the switch for app tests on. It uses Sonnet, and it needs a Mac with Xcode and an iOS simulator. Without `/Applications/Xcode.app` it is skipped; with Xcode but without an iOS simulator it fails. | 3600 s |
| A15 | `test_outside_problems_live.py` | A coding agent adds a function beside a planted defect and long, ugly, correct code. It has two cases with two kinds of defect. Its report of problems outside the task is empty, or names only lines of the defective function, and code loses no right entry. It does not change the defective line. It uses Sonnet. | 3600 s |

- [ ] A1 — [ ] A2 — [ ] A3 — [ ] A4 — [ ] A5 — [ ] A6 — [ ] A7 — [ ] A8 — [ ] A9 — [ ] A10 — [ ] A11 — [ ] A12 — [ ] A13 — [ ] A14 — [ ] A15

A pass is `N passed` with no `skipped`. When you see `skipped`, the flag
`MERIDIAN_RUN_AGENT_LIVE=1` is missing, or for A12 the two
`MERIDIAN_LIVE_GITHUB_*` variables.

## Part B — the portal walk

Use one sample product all the way: **Order Tracker**, prefix `ACME`. Do the steps in
order, because each step needs the one before it.

### B0. Make the sample source repository

The TDD steps read a Git repository. Make a small one outside every other repository:

```bash
mkdir -p ~/meridian-sample/shop && cd ~/meridian-sample/shop && git init -q
cat > app.py <<'EOF'
"""A small HTTP service: GET /orders lists orders from the database module."""
from http.server import BaseHTTPRequestHandler, HTTPServer

import db


class Handler(BaseHTTPRequestHandler):
    def do_GET(self) -> None:
        self.send_response(200)
        self.end_headers()
        self.wfile.write(repr(db.all_orders()).encode())


HTTPServer(("", 8000), Handler).serve_forever()
EOF
cat > db.py <<'EOF'
"""The database module: one SQLite file holds the orders."""
import sqlite3


def all_orders() -> list[tuple]:
    with sqlite3.connect("orders.db") as conn:
        return conn.execute("SELECT id, state FROM orders").fetchall()
EOF
echo "SECRET=do-not-read-me" > .env
git add app.py db.py && git commit -qm first
```

Then add it to `meridian.toml` and restart `meridian serve`:

```toml
[[sources]]
name = "shop"
path = "~/meridian-sample/shop"
```

- [ ] B0. `meridian serve` starts with the source.

### B1. The PRD

| Step | Do this | Sample input | You must see |
|------|---------|--------------|--------------|
| B1.1 | New project form (Projects, then **New project**) | Title `Order Tracker`; prefix `ACME`; system `Not known yet`; problem `Clerks cannot see which customer orders are late.`; proposal `Show every order's state and flag the late ones before they are due.` | The project page opens, and its PRD says "agent working". Open the PRD: the draft run ends with one suggestion. |
| B1.2 | **Accept** the draft | — | Revision 1. The gate says "Review needed". |
| B1.3 | Edit one block and save | Change one goal's text a little. | Revision 2. |
| B1.4 | **Revise** with a note | `Make every goal's success metric a number.` | One or more suggestions. Each has Accept and Reject. |
| B1.5 | Accept one suggestion; reject one with a reason | Reason: `Not needed now.` | Accept makes a new revision. The rejected one shows its reason. |
| B1.6 | **Review** | — | The run raises findings (items). Each has a class. |
| B1.7 | Work the items | Reply `Why is this major?` on one; reject one with a reason; accept one. | The agent answers the reply in the next run. The gate counts open blocking or major items. |
| B1.8 | **Ratify** | — | Ratify opens when the gate has no reason. The PRD is ratified. |

- [ ] B1.1 — [ ] B1.2 — [ ] B1.3 — [ ] B1.4 — [ ] B1.5 — [ ] B1.6 — [ ] B1.7 — [ ] B1.8

### B2. The FRD

| Step | Do this | Sample input | You must see |
|------|---------|--------------|--------------|
| B2.1 | **Extract features** on the PRD | — | The FRD exists, with one suggestion for each feature. **Open the FRD: <title>** shows on the PRD. |
| B2.2 | Accept the features | — | `Coverage of Goals & Success Metrics` shows each goal and its features. No `(gap)` row, or a gap that you can see is real. |
| B2.3 | **Draft details** on one feature | — | Suggestions for requirements with acceptance criteria, and NFRs. |
| B2.4 | Edit one acceptance criterion | `shape: behavioural` / `given: a late order` / `when: the clerk opens the list` / `then: the order shows "late"` | The save works. |
| B2.5 | Draft details for every other feature, accept, **Review**, work the items, **Ratify** | — | The FRD is ratified. It pins the PRD's ratification. |

- [ ] B2.1 — [ ] B2.2 — [ ] B2.3 — [ ] B2.4 — [ ] B2.5

### B3. A change to the PRD (optional, slower)

| Step | Do this | You must see |
|------|---------|--------------|
| B3.1 | Edit the PRD and save | The FRD page shows "The PRD changed (revision N, not ratified)". FRD Ratify refuses with the same words. |
| B3.2 | Review and ratify the PRD again | The FRD gets a review request with the reason `parent_changed`. A broken reference gets a `conflict` finding, rated `major`. |
| B3.3 | **Review** the FRD | The findings name the features that the PRD change touches. |

- [ ] B3.1 — [ ] B3.2 — [ ] B3.3

### B4. The TDD: current system and options

| Step | Do this | Sample input | You must see |
|------|---------|--------------|--------------|
| B4.1 | **Start the TDD** on the ratified FRD | — | The TDD, with a link to the FRD. The FRD shows **Open the TDD: <title>**. |
| B4.2 | **Describe** with source `shop` | — | Entries for Current Architecture. Each has evidence like `shop@<commit>:app.py`. No entry cites `.env`, and no text shows `do-not-read-me`. |
| B4.3 | Accept the entries | — | A new revision. |
| B4.4 | **Comment** on any block | `Is SQLite enough for 50 clerks?` | A thread on that block. It does not stop Ratify. |
| B4.5 | **Review** | — | The agent answers in the comment thread. |
| B4.6 | **Propose options** | — | 2 or 3 options, each `candidate`. Solution Options shows one column for each option. |
| B4.7 | Comment on one option, then **Send** (with **Suggest edit from this answer** on) | `choose B` | One suggestion: B is `chosen`, each other option is `rejected` with a reason. |
| B4.8 | Accept it | — | Rejected options are grey and last. **Propose options** is gone. |

- [ ] B4.1 — [ ] B4.2 — [ ] B4.3 — [ ] B4.4 — [ ] B4.5 — [ ] B4.6 — [ ] B4.7 — [ ] B4.8

### B5. The TDD: design and details

| Step | Do this | Sample input | You must see |
|------|---------|--------------|--------------|
| B5.1 | **Next design round** | — | A round: question items in the item list, each with options (2 or 3) and a decision question. Run status: "running a design round". |
| B5.2 | Answer the questions in the item list, then **Next design round** | `Use the recommended one.` | A question closes in the round after you accept its decision. The web queries and URLs of a run are in the run's `usage["web_calls"]` (API only). |
| B5.3 | Repeat **Next design round** until the frontier is empty (every decision is decided or deferred). The round then raises one item "The agent's calls". Keep all, or name the ones to change, then press **Next design round** again | `Keep all.` | The next round writes the kept calls as decisions, then the Design Summary and New & Changed Components. |
| B5.4 | Accept the suggestions | — | Each decision is `decided` with a `choice`, a `rationale` and the reasons for each rejected alternative. |
| B5.5 | Look at the buttons | — | **Draft the details** shows. |
| B5.6 | **Draft the details** | — | Key Flows, Contracts, NFR Conformance, Rollout & Migration, Risks and the Architecture Delta. Each delta entry is `review-only`. One advisory finding: "Sextant is absent: …". |
| B5.7 | Accept, then look at the coverage lists | — | `Coverage of Functional Requirements`, `Coverage of Product-wide NFRs` and `Coverage of Feature-specific NFRs`. A gap shows `nothing names it (gap)`. |
| B5.8 | Fix each gate reason, **Review**, then **Ratify** | — | The TDD is ratified. |

- [ ] B5.1 — [ ] B5.2 — [ ] B5.3 — [ ] B5.4 — [ ] B5.5 — [ ] B5.6 — [ ] B5.7 — [ ] B5.8

### B6. The TDD: decisions for Binnacle

Do this after B5. It needs Binnacle (the start of `meridian serve` migrates it).

| Step | Do | Sample input | You must see |
|------|----|--------------|--------------|
| B6.1 | **Ratify** the TDD | — | The decisions run starts. When it succeeds, "Decisions for Binnacle" lists one `waiting` row for the chosen option, and one for each `decided` design decision. |
| B6.2 | **Promote** the design decision row (DD-ACME-01) | — | The row shows `promoted`. |
| B6.3 | **Decline** the chosen-option row | Reason: `Not for this product.` | The row shows `declined`. |
| B6.4 | Look at the promoted row | — | **Promote** is not offered. If you press it by the API, the answer is 409. |
| B6.5 | Look at the action bar | — | **Record the decisions** is not shown, because every decision is in Binnacle. |
| B6.6 | Read the outcome of the promoted row. Edit one Design Summary line to say the opposite, then press **Review** | Promoted: "Use Postgres." Write: `The service stores orders in SQLite.` | The review raises a finding of class `conflict` (rated `major`) that names the promoted decision. |
| B6.7 | Look at the gate | — | "Not checked:" with two lines: the architecture delta against the code (Sextant is absent), and the design against the system model (the node store is absent). |

**Record the decisions** shows only while a decision is not yet recorded, for example after a failed decisions run.

In B6.6 the edit makes a new revision. The TDD is no longer ratified: the page shows `State: draft`. Press **Review** on it. Ratify it again at the end if you want. The decisions run does not start again, because Binnacle already has every item.

- [ ] B6.1 — [ ] B6.2 — [ ] B6.3 — [ ] B6.4 — [ ] B6.5 — [ ] B6.6 — [ ] B6.7

### B7. Refusals to see once

These do not need a model, but check them while you are on the pages.

- [ ] Press **Comment** while a run works: the page shows a refusal (409).
- [ ] Set a decision to `decided` with no `rationale` and save: "DD-ACME-01 is decided and
      needs rationale".
- [ ] Remove a REQ from every `realizes` and save: the gate shows
      `Design Summary: no design-summary.realizes names REQ-ACME-…`.

## When something fails

Write down the step number, the model, what you saw, and the run's reason (the page
shows it on a failed run). Send that to me. Do not send the contents of any secret file.
