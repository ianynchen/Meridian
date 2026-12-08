# Tickets from the work queue

Status: approved by the owner, 2026-12-07. MERIDIAN-140, built as two pieces:
MERIDIAN-144 (part 1: repo names, the repo field in the TDD) and MERIDIAN-145 (part 2: the
tickets), in that order. Later tickets: MERIDIAN-146 (GitLab), MERIDIAN-147 (the low-level
TDD's runs read its repo).

## Why

This is the last job of the end step before development (MERIDIAN-118). After the work queue is
built, the work orders must reach the place where coding agents (Waypoint) and the owner take
work: the issue tracker of each repo, in the right order. A work order becomes a ticket, and
the queue's needs become "blocked by" links, so the tracker shows what can start. The next steps
after this are progress tracking (status flow-back, FR-4.3) and code writing.

FR-4.1: work orders become tickets with stable back-links; Meridian is not an issue tracker.
FR-4.1d: a narrow `IssueTracker` port; the work order → ticket map is stored in Meridian with a
dedupe key and written before the call. The port is declared in
`adapters/integrations/issue_tracker.py` with empty types and no adapter.

## Owner decisions (2026-12-07)

- **All at once (A).** After the queue is built, one button makes a ticket for each work order
  in a wave. A waiting work order gets no ticket yet. A rebuild and a second press add tickets
  for new work orders and comment on the tickets of removed ones. No duplicates.
- **Which repo holds a component is a design decision, made in the TDD.** The TDD names its
  system, and each component names its repo. The low-level TDD knows its repo (filled from the
  TDD, not decided again).
- **A repo is named by a short stable name** in the Systems list, not by its URL, so a URL or
  branch change does not touch a ratified TDD, and a new repo can be named in the TDD before it
  exists.
- **Trackers: Plane and GitHub only** in this work. GitLab is MERIDIAN-146.
- **Access by token**, not OAuth and not a CLI: a Plane personal access token (`X-API-Key`), a
  GitHub fine-grained token, each in a token file named in `meridian.toml`.
- **Where a ticket goes:** the component's repo issues link, else its system's; an integration
  work order goes to the system's issues link.
- **Blocked-by links:** native on Plane and GitHub; between two trackers, a text link.
- **A moved work order** (its target changed after its ticket was made: a new TDD revision puts
  the component in another repo, or a repo gets its own issues link): Meridian makes a new ticket
  at the new target and **closes** the old one with "This work order moved to <url>" (owner,
  2026-12-07) — **only when no work has started on it** (owner, 2026-12-07): Meridian reads the old
  ticket's status first (Plane: its state group; GitHub: an assignee or a linked pull request or
  branch). Started: it comments and leaves the ticket open. Done or closed: it only comments. Closing a ticket that Meridian made, because Meridian moved it, is not issue
  management (FR-4.1).
- **Live test with a minimal set** (owner): a small Plane test project and a small private
  GitHub test repo, made for the test; 3 work orders in 2 waves; the test tickets are closed after.
- Accepted cost: TDDs ratified before v27 get a new revision to add the repos, and go back to
  draft with their children (parent-change rule).

## Goals

1. Each repo in the Systems list has a name; the owner sets it and can change it.
2. The TDD names its system and, for each component, its repo (existing or new); the TDD agent
   proposes them from the Systems list; Ratify checks them.
3. A low-level TDD shows its component's repo.
4. On the Plans page, "Make tickets" makes the tickets of the queue's work orders, with their
   blocked-by links, and shows each work order's ticket.
5. Pressing it again (after a rebuild, after a failure) makes only what is missing and never a
   second ticket for a work order.

## Non-goals

- Status flow-back (FR-4.3), closing tickets, and Waypoint taking tickets.
- GitLab (MERIDIAN-146).
- The low-level TDD's agent runs reading the repo's code (MERIDIAN-147).
- Editing a ticket when a work order changes or leaves the plan (a comment only); closing is only
  for a moved work order.
- A GitHub App, OAuth, webhooks (MERIDIAN-142).

## Anti-goals

- A work order gets two tickets (a retry, a timeout, two presses).
- A token appears in a log, an error text, the database, an API reply or the page.
- A ratified TDD changes without a new revision.
- The ticket text becomes the record: Meridian stays the record; the ticket links back (FR-4.2).

## Approaches

One sensible way; the others are ruled out:
- *An MCP server as the adapter:* FR-4.1d says MCP is one adapter behind the port, never the port,
  and gives no idempotency.
- *A tracker CLI:* Plane's only official CLI manages self-hosted installs; work-item CLIs are
  community wrappers of the same REST API (owner: no CLI).
- *The repo map outside the documents* (a table next to the plans): rejected by the owner — the
  repo is a design decision and belongs in the TDD.

## Part 1 — repo names and the repo field (MERIDIAN-144)

**Systems.** `system_repo` gets `name` (migration `0035-repo-names`): `[a-z0-9][a-z0-9-]*`,
unique in its system. The migration fills existing rows from the URL's last part without `.git`
(`git@github.com:acme/orders.git` → `orders`), adding `-2`, `-3` for a clash. The repo form gets
a "Name" field (required; proposed from the URL when empty); the repo table shows the name first,
the URL under it. A name change is allowed; a TDD that names the old name then fails its checks
(below), which says so.

**Declaration v27** (a full copy of v26 with these changes; `test_declaration_freeze.py` pins it):
- TDD `design-summary` gets `{name: system, type: text, required: false}` — the name of the
  system that this design changes.
- TDD `components` gets `{name: repo, type: text, required: false}` (a repo name of that system)
  and `{name: repo_op, type: tag, values: [existing, new], required: false}` (`new`: the repo does
  not exist yet; `repo` is its proposed name). Guidance: "`repo` is the repo where the
  component's code is built: for `op: change`, the repo that holds the existing code; for
  `op: add`, an existing repo or a new one (`repo_op: new`)."
- Low-level TDD `parent-tdd-link` gets `{name: repo, type: text, required: false}`, filled by
  Meridian from the component's `repo` when the low-level TDD is made (`start_child`). The fill
  in `_first_content` must copy the repo, not the parent id (today it writes the parent id into
  every non-ref field). A low-level TDD made before v27 shows nothing there.
- The fields are `required: false` in YAML so a TDD saved under v27 for the first time is not
  refused; the checks below require them at Ratify.

**Checks** (only for revisions under v27; a v26 revision keeps its v26 checks):
- Code checks on the document (completeness codes: the gate reads them, a save is not refused):
  `system-missing` "Name the system that this design changes" (Design Summary);
  `repo-missing` "Name the repo of <component>" (each component without `repo`).
- Checks against the Systems list, in the Ratify gate (`_gate`, next to `_rests_on_no_fact`),
  through a small lookup given to `AuthoringService` (`system_repos(name) -> list[str] | None`):
  `system-unknown` "No system named <name> in Systems"; `repo-unknown` "<component>: no repo
  named <repo> in <system>; add it to the system or mark it new"; `repo-exists` "<component>:
  <repo> exists in <system>; mark it existing".

**The TDD agent.** The design prompts (`design.md`, `design-details.md`, and `revise.md` where it
covers components) get the Systems list as context (`$systems`: each system with its repos: name,
URL, and the Current Architecture link when known) and the rule in the guidance above. The runner
fills it from the systems service. With no system in Meridian, the text says "No systems in
Meridian yet: propose a system name and new repos".

**Pages.** The TDD page shows the new fields as the generic structured sections do (no new
component). The low-level TDD page shows `repo` in its parent link. The Systems page shows repo
names (mockup `system-names.png`).

## Part 2 — the tickets (MERIDIAN-145)

**Configuration** (`meridian.toml`):

```toml
[[trackers]]
host = "app.plane.so"            # the host of the issues links that this tracker serves
kind = "plane"                   # plane | github
token_file = "~/.config/meridian/plane.token"
# api_url = "https://api.plane.so"   # optional; default: github → https://api.github.com,
#                                     # plane on app.plane.so → https://api.plane.so, else https://<host>
```

A token file is read and checked as `api_key_file` is (missing or empty stops `meridian serve`
with the host). Tokens stay out of every `repr`, log and error text.

**Issues links.** GitHub: `https://github.com/<owner>/<repo>/issues` → owner and repo. Plane:
`https://<host>/<workspace>/projects/<project-id>/issues` (or `/work-items`) → workspace slug and
project id. The Systems page refuses an issues link of a known tracker host that does not parse
("A Plane issues link looks like https://app.plane.so/<workspace>/projects/<id>/issues").

**The port.** `IssueTracker` gets real types and one more method:
- `create(wo, body, *, dedupe_key) -> TicketHandle` (the handle: tracker host, external id,
  number or sequence key for the text, URL);
- `find(dedupe_key) -> TicketHandle | None` (the adapter's way to be safe on a retry);
- `block(ticket, blocked_by) -> bool` (true when the tracker made a native link; false when it
  cannot, then the caller writes a text link);
- `comment(handle, text)`;
- `close(handle, text) -> None` (comment, then close: GitHub `state=closed`,
  `state_reason=not_planned`; Plane: the project's first state in the `cancelled` group).
- `read_status(handle) -> TicketStatus` (`not_started`, `started`, `done`): Plane — the state's
  group (`backlog`/`unstarted` → not started, `started` → started, `completed`/`cancelled` →
  done); GitHub — closed → done; open with an assignee, or a linked pull request or branch (the
  issue's timeline: `connected` and `cross-referenced` events from a pull request) → started;
  else not started. It is the first piece of status flow-back (FR-4.3).
- `link_back` stays declared, unused here.
- A handle keeps the tracker's REST id **and** the number shown: GitHub's blocked-by call takes
  the blocking issue's REST `id`, not its number.
- Rate limits: Plane allows 60 requests a minute for a key; GitHub has its own limits. On HTTP
  429 (or a GitHub secondary-limit 403) the adapter waits (`Retry-After` or the reset header, at
  most 60 s) and tries again, up to 3 times, before the call fails.
- Plane adapter: work items with `external_source = "meridian"` and `external_id = <dedupe key>`
  (`find` lists the project's work items filtered by `external_id`); relations at `/work-items/{id}/relations/` with
  `relation_type` (the direction is confirmed by a live test before the adapter is final).
  GitHub adapter: issues; `find` lists the repo's issues with `creator` = the token's user,
  `state=all`, newest first (the list, not the search API: search reads a delayed index, drops
  punctuation and has a lower limit), and matches the `meridian-key:` line in each body; native
  links through the issue-dependencies REST API (`POST /issues/{n}/dependencies/blocked_by` with
  the blocking issue's `issue_id`). Whether GitHub allows the link between two repos is checked in
  the live test; when it refuses, the text-link fallback applies.
- HTTP through `httpx`, added to meridian-core's runtime dependencies (today only meridian-api's
  dev extra has it).

**The map.** `ticket_link` (migration `0036-ticket-link`): `tdd_id`, `plan_id`, `work_order`,
`target` (the tracker host and its repo or project, e.g. `github.com/acme/orders`,
`app.plane.so/acme/<project id>`), `dedupe_key` (unique: `<tdd_id>/<plan_id>/<work_order>@<target>`
— stable for a work order and tracker, as the port's contract says), `tracker_host`, `external_id`,
`external_id` (the REST id), `number` (the text shown: `#12`, `BILL-12`), `url`, `state` (`pending`,
`made`, `failed`, `moved`),
`error` (one line, no token), `plan_revision_id`, `made_at`, `removed_noted_at`,
`blocked_by_done` (jsonb: the needs linked). The row is written `pending` before `create`, and
set `made` from the handle after. A `pending` row on a later press calls `find` first.

**Where each ticket goes.** For a component work order: the TDD's ratified revision names the
component's `repo` and the TDD's `system`; the repo's issues link, else the system's. For an
integration work order: the system's issues link. A work order is skipped, with its reason, when:
the TDD names no system or the component no repo; the repo is `new` and not yet in the system;
no issues link; no `[[trackers]]` entry for the link's host.

**The ticket.** Title: the work order's title. Body (Markdown): the goal; "Builds: …", "Proof:
…" (ids); "Depends on: …" (ids, with ticket links when made); "In Meridian: <portal URL of the
plan, `#<work order id>`>"; a last line `meridian-key: <dedupe key>`. Meridian stays the record
(FR-4.2).

**The run** (a background task, as scans are; one run at a time for a TDD):
1. Read the queue (wave entries only) and each entry's plan revision; work out the targets and
   the skipped work orders.
2. For each work order with no `made` link: write `pending`, `find`, else `create`; set `made`
   (or `failed` with one line, and go on).
3. For each made ticket, for each need that has a made ticket and is not yet in
   `blocked_by_done`: `block`; when it returns false or the two tickets are in different
   trackers, add a comment "Blocked by <url>". Record it.
4. Moved: a `made` link whose work order's target is now different: make the ticket at the new
   target (a new link row), then `read_status` of the old one:
   - not started: `close` it with "This work order moved to <url>.";
   - started: comment "This work order moved to <url>. Work has started here, so this ticket stays
     open: close it when the work moves." and leave it open;
   - done: comment "This work order moved to <url>." only.
   Set the old row `moved` (with `left_open` true when it was started). The Ticket column shows
   the new ticket, and under it "old ticket still open" with its link when `left_open`.
5. Removed: a `made` link whose work order is gone from its plan's **latest revision**, or whose
   plan is deleted: comment once "This work order left the plan on <date>. See Meridian." and set
   `removed_noted_at`. A plan that went back to draft (its component is in the queue's "not in the
   queue" list) is **not** a removal: nothing is written, and its links stay as they are (my call
   after the builder check: the parent-change rule makes this frequent). Changed: a `made` link
   whose plan revision changed: comment once "The work order changed (plan revision <n>). See
   Meridian." and store the new revision.

**The queue must be current.** "Make tickets" is off while the queue has an out-of-date notice:
"The queue is out of date: rebuild it first" (my call: tickets are never made from plan
revisions that the owner replaced). The API refuses with 409 and the same text.

**API.** `GET /documents/{tdd}/tickets` → each queue work order's ticket (number, url, state,
error), the skipped work orders with reasons, whether a run is going, and the counts for the
confirmation; `POST /documents/{tdd}/tickets` → 202 starts a run; 409 when one runs or the queue
does not exist; 400 when nothing can be made.

**The page** (Plans page, the work queue section; mockups `tickets-confirm.png`,
`tickets-made.png`, phone sizes):
- "Make tickets" next to "Rebuild the work queue" (off with its reason, as its accessible
  description: no queue, the queue is out of date, a run goes, no work order can get a ticket).
  One box at a time: while the tickets question or the rebuild question is open, both buttons are
  off.
- Pressed, the page asks in place (as the work queue does): "Make 12 tickets?", one line on what
  happens, the count for each target in one form ("9 in GitHub acme/orders", "3 in Plane
  ACME/BILL"), "1 work order is skipped:" with a list, one item each, name first then the id
  (small, muted, monospace), then the reason; the note "Waiting work orders get their tickets
  when they enter a wave."; "Make tickets" and "Cancel" (default buttons).
- The status line under the buttons (the existing `role="status"` line): "Making tickets… 5 of
  12" while a run goes (the page reads again every 3 s); after it, "4 tickets made, 1 failed: Bill
  an order `WO-BIL-01` (Plane refused the token). Press again to try the failed one." (names
  before ids).
- The waves table gets a "Ticket" column only when at least one work order has a ticket or a
  failure: the ticket's number as a link in the id size (`#41`, `BILL-7`) with the target in its
  accessible name ("acme/orders#41"), or the `you` tag "failed" with its reason under it, or
  nothing.
- DESIGN.md gets the Ticket cell and the tickets question; the Systems repo row shows the name
  first (plain), the URL under it (muted).

## Tests (through the real path)

- Part 1: migration names (incl. clashes); repo name rules; v27 loads and is frozen; the code
  checks and the Systems-list checks with their texts; a v26 TDD is not refused; the low-level
  TDD's parent link gets the repo; the prompt carries the Systems list (prompt hash tests).
- Part 2: the adapters against `httpx.MockTransport` with recorded real response shapes; the
  target rules and every skip reason; no duplicate on a retry after a timeout between `pending`
  and `made` (`find` returns the ticket); blocked-by native and text fallback; removed and
  changed work orders comment once; the token never in a log, error or row; API and page
  (vitest + screenshots).
- Live (owner: a minimal set): a small Plane test project and a small private GitHub test repo,
  made for the test; 3 work orders in 2 waves, with one blocked-by link in each tracker and one
  across the two; checked by hand in both trackers, including the direction of Plane's relation
  and whether GitHub links issues of two repos; then a moved work order (close of the old ticket
  when not started; left open when it has an assignee);
  the test tickets are closed after.
- No duplicate on GitHub after a lost reply: a create that times out after GitHub made the issue,
  then a press again finds it by the list and does not make a second one.
- A 429 from Plane waits and succeeds on a retry.

## Left to the builder

- The exact JSON shapes, module names and the layout within the house look.
- How the fake trackers record calls.
