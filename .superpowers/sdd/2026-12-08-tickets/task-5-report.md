# Task 5 report: `TicketService`, the targets and the run (MERIDIAN-145)

## What I implemented

- `packages/meridian-core/src/meridian/application/tickets/service.py` (new):
  - `ticket_target(component, placement, (system, repos) | None, trackers) -> IssuesTarget | str`
    is a pure function. It gives the repo's issues link, else the system's. An integration work
    order (`component == "integration"`) gets the system's link. Else it gives the exact skip
    reason: "the TDD names no system", "<name> names no repo", "the repo <repo> of <name> is new
    and not yet in <system>", "no issues link for <repo>" (for an integration work order:
    "no issues link for <system>"), "no tracker for <host> in meridian.toml". When a known host
    has a link that does not parse, the reason is the parse text.
  - `TicketService(store, authoring, systems, trackers, tracker_for, portal_origin)`:
    - `tickets_view(tdd_id) -> TicketsView | None` (None before a queue). `tickets` holds one
      `WaveTicket` for each wave work order that has a target, with: plan_id, component,
      work_order, title, target display name ("GitHub acme/api", "Plane <project id>"),
      state/number/url/error, left_open and old_url. `skipped` holds `SkippedOrder` items with
      the reason. `counts` holds a `TargetCount(name, n)` for each target, for the tickets that
      a press would make (state not `made`). Then `running` and `off_reason` (in this order:
      "The queue is out of date: rebuild it first", "Tickets are being made", "No work order
      can get a ticket").
    - `start(tdd_id)`: raises `TicketsRefused("No work queue yet")` or `TicketsRefused` with
      the off reason; then `store.start_ticket_run` (when it gives False: `TicketsRefused(RUNNING)`);
      then it schedules `_run`. `_run` always calls `end_ticket_run` in a `finally`.
      `wait_idle()` and `aclose()` work as in SystemsService.
    - The run follows spec steps 1-5 in order:
      1. It reads the queue again; it stops when the queue has notices. It reads the latest
         revision of each queued plan (with a current queue, this is the revision that the
         queue was built from).
      2. For each wave work order with a target: `begin_ticket` (the row is `pending`), then
         `find` and, when find gives nothing, `create`, then `ticket_made`. Any error gives
         `ticket_failed(key, one line)`, and the run goes on. A `failed` or `pending` row
         calls `find` first on a later press.
      3. Blocked by: for each need that has a made ticket and is not yet in `blocked_by_done`.
         In one tracker (the same host) it calls `block`. When `block` gives False or raises
         `TrackerError` (ruling R3), and between two trackers, it writes the comment
         "Blocked by <url>". Then it records the blocker's dedupe key. The key is used (not
         the WO id) so that a blocker that moves gets its link again.
      4. Moved: an old `made` row whose work order now has a made ticket at another target.
         It calls `read_status` first. not_started: `close`. started: a comment, and
         left_open. done: a comment only. Then `ticket_moved`.
      5. Removed and changed: this step reads the rows again. Only rows of plans that are
         queued now are checked, so a plan back in draft is never a removal. Removed: the
         work order is not in the queue entries of its plan (all work orders of a queued plan
         are entries), so one comment, then `removed_noted_at`. Changed: `plan_revision_id`
         is not the current revision, so one comment with the revision `seq`, then
         `ticket_revision`.
      If steps 3-5 fail for one ticket, the error is logged and the run goes on. The next
      press tries again.
  - Body: the goal, a blank line, "Builds: …", "Proof: …", "Depends on: WO (url), …" (each
    line only when it has ids), "In Meridian: <origin>/documents/<plan_id>#<wo>", a blank
    line, and the last line `meridian-key: <key>`. The text is plain, not Markdown links,
    because the Plane adapter HTML-escapes the body.
- `AuthoringService.ratified_placement(tdd_id) -> Placement`: the placement of the TDD's
  latest ratified revision, under that revision's declaration version.
- `SystemsService.system_named(name) -> (SystemRow, repos) | None`. `repo_names` now uses it.

## Tests (TDD)

`packages/meridian-core/tests/integration/test_ticket_service.py`. These tests use the real
AuthoringService, MeridianStore and SystemsService. The fake trackers (`Hub`/`FakeTracker`)
record the calls. They can refuse the token (401 text), lose a create reply once, give
`block` False or raise, report a status, and hold `create` on an event.

The fixture `queued` is the `design` fixture of the integration plan tests, with the
integration plan ratified and the queue built. W1, W1B and W3 are in GitHub; W2 (no repo link,
so the system's link) and IWO (integration) are in Plane.

Tests: the skip reasons (pure function, each text); the targets and counts in the view, and
skipped work orders when the system's link is removed; one ticket for each wave work order with
the exact body lines; native block IWO→W2 and the "Blocked by" text for W2/IWO→W1/W1B; a second
press makes no calls; 401 on GitHub fails only the GitHub tickets, with no text link to blockers
that have no ticket, and the next press links them (RF3, RF4); block False and block TrackerError
both give the text link; a lost create reply is found on the next press (one create); removed
(W1B dropped) and changed (W1) each comment once; a plan back in draft gives no comment and its
row stays `made`, then ratified again gives "changed" once (RF5); moved × 3 statuses; out-of-date
queue refused with the exact text; two starts at once give one run, then a start while it runs
is refused (RF2) and the guard is released; waiting work orders get nothing; "No work queue yet".

- RED: `withdb.sh uv run pytest packages/meridian-core/tests/integration/test_ticket_service.py -q`
  → `ModuleNotFoundError: No module named 'meridian.application.tickets.service'`. This was
  expected: the module did not exist yet.
- GREEN: the same command with `tests/architecture`, `test_tdd_placement_gate.py` and
  `test_systems_service.py` → `61 passed`.
- Full gate: `withdb.sh bash scripts/check.sh` → exit 0 (core 3089 passed, 16 skipped; api
  163; cli 280; web 294; lint, mypy strict and the build are clean. The 4 biome warnings are
  old CSS specificity notes.)

## Files changed

- packages/meridian-core/src/meridian/application/tickets/service.py (new)
- packages/meridian-core/src/meridian/application/authoring/service.py (`ratified_placement`)
- packages/meridian-core/src/meridian/application/systems/service.py (`system_named`)
- packages/meridian-core/tests/integration/test_ticket_service.py (new)

## Notes and concerns

- "Plan deleted" as a removal is not built: Meridian has no document deletion. Today, a plan
  that is not queued is never a removal.
- `running` is kept in memory (`self._running`). The store guard has no read method. With one
  `serve` process and `clear_ticket_runs` at start, the two agree.
- The Plane display name is the project id ("Plane p1"). The identifier ("ACME/BILL") needs an
  API call, and the port has no method for it (the brief allows "or id").
- The "changed" comment fires when the plan revision changes, even when this work order's own
  text did not change (the spec's literal rule).
- When a rebuild puts a ticketed work order back into waiting, it keeps its ticket. Removed
  and changed still apply to it.
