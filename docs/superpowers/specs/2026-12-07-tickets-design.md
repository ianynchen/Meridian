# Tickets from the work queue

Status: for the owner's approval, 2026-12-07. MERIDIAN-140, built as two pieces:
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
- Editing or closing a ticket when a work order changes or leaves the plan (a comment only).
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
- `comment(handle, text)`. `link_back` and `read_status` stay declared, unused here.
- Plane adapter: work items with `external_source = "meridian"` and `external_id = <dedupe key>`
  (`find` lists by `external_id`); relations at `/work-items/{id}/relations/` with
  `relation_type` (the direction is confirmed by a live test before the adapter is final).
  GitHub adapter: issues; `find` searches `"<dedupe key>" in:body` in the repo; native links
  through the issue-dependencies REST API (`/issues/{n}/dependencies/blocked_by`).
- HTTP through `httpx` (added to meridian-core's dependencies; today it is a dev dependency).

**The map.** `ticket_link` (migration `0036-ticket-link`): `tdd_id`, `plan_id`, `work_order`,
`dedupe_key` (unique: `<tdd_id>/<plan_id>/<work_order>`), `tracker_host`, `external_id`,
`number` (the text shown: `#12`, `MERIDIAN-12`), `url`, `state` (`pending`, `made`, `failed`),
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
4. For each `made` link whose work order is no longer in the queue: comment once "This work order
   left the plan on <date>. See Meridian." and set `removed_noted_at`. A link whose plan revision
   changed: comment once "The work order changed (plan revision <n>). See Meridian." and store the
   new revision.

**API.** `GET /documents/{tdd}/tickets` → each queue work order's ticket (number, url, state,
error), the skipped work orders with reasons, whether a run is going, and the counts for the
confirmation; `POST /documents/{tdd}/tickets` → 202 starts a run; 409 when one runs or the queue
does not exist; 400 when nothing can be made.

**The page** (Plans page, the work queue section; mockups `tickets-confirm.png`,
`tickets-made.png`, phone sizes):
- Under the queue's build line: "Make tickets" (off with its reason when no queue, or no work
  order can get a ticket). Pressed, the page asks in place (as the work queue does): "Make 12
  tickets?" with the count for each target ("9 in acme/orders (GitHub)", "3 in Plane
  ACME/BILL"), "4 work orders are skipped:" with the reasons, the note "Waiting work orders get
  their tickets when they enter a wave.", "Make tickets" and "Cancel" (default buttons).
- While a run goes: a status line "Making tickets… 5 of 12". The page reads again every 3 s.
- The waves table gets a "Ticket" column: the ticket's number as a link (`#12`, `BILL-12`),
  "failed" with its line, or nothing.
- After a run: "12 tickets made, 1 failed. Press again to try the failed one."

## Tests (through the real path)

- Part 1: migration names (incl. clashes); repo name rules; v27 loads and is frozen; the code
  checks and the Systems-list checks with their texts; a v26 TDD is not refused; the low-level
  TDD's parent link gets the repo; the prompt carries the Systems list (prompt hash tests).
- Part 2: the adapters against `httpx.MockTransport` with recorded real response shapes; the
  target rules and every skip reason; no duplicate on a retry after a timeout between `pending`
  and `made` (`find` returns the ticket); blocked-by native and text fallback; removed and
  changed work orders comment once; the token never in a log, error or row; API and page
  (vitest + screenshots).
- Live: one run against a real Plane project and a real GitHub repo (the owner names both), with
  a small TDD, checked by hand in both trackers, including the direction of Plane's relation.

## Left to the builder

- The exact JSON shapes, module names and the layout within the house look.
- How the fake trackers record calls.
