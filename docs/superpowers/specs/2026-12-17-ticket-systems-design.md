# One place to register a ticket system (MERIDIAN-201)

Parent: MERIDIAN-194. Approved by the owner on 2026-12-17.

The owner decided on 2026-12-17 (option B): one entry for each ticket system holds its settings, its
link form, its name on the page, its ticket adapter and, when it has one, its pull request adapter.
No check for GitHub stays outside the entries.

## Why

The code asks "is this GitHub or Plane?" in five Python files and one file of the portal. Most of
these checks treat every system that is not GitHub as Plane. So a third system that is forgotten in
one place does not fail there: it gets Plane's link form or Plane's adapter. GitLab (MERIDIAN-146)
would change all six files.

## Goals

1. A new ticket system is its adapter and one entry. No other product code changes.
2. A test fails when goal 1 is broken.

## Non-goals

- GitLab itself. That is MERIDIAN-146.
- No change of `meridian.toml`, the database, the routes or the calls to GitHub and Plane.
- Speed. This change makes nothing faster or slower.

## Design

### 1. The entry

`application/trackers.py` gets the data of a system, which the services use:

| Field of `TicketSystem` | GitHub | Plane |
|---|---|---|
| `kind`, the word in `meridian.toml` | `github` | `plane` |
| `api_url(host)`, used when the settings give none | `https://api.github.com` | `https://api.plane.so` for `app.plane.so`, else `https://<host>` |
| `link`, the pattern of an issues link's path | `/<owner>/<repo>/issues` | `/<workspace>/projects/<id>/issues` or `/work-items` |
| `link_help`, the text for a wrong link | "A GitHub issues link looks like …" | "A Plane issues link looks like …" |
| `place_name(place, number)` | "GitHub acme/orders" | "Plane BILL", or "Plane acme/0b6f1c2d" before the first ticket |
| `ticket_name(place, number)` | "acme/orders#41" | "Plane BILL-7" |

A new module, `adapters/integrations/ticket_systems.py`, adds the two adapters and holds the table
`TICKET_SYSTEMS` (kind → entry):

| Field of `TicketSystemEntry(TicketSystem)` | GitHub | Plane |
|---|---|---|
| `tracker`, makes the ticket adapter | `GitHubTracker` | `PlaneTracker` |
| `code_host`, makes the pull request adapter, or None | `GitHubPulls` | None |

The class has two parts because the application layer must not import an adapter.

### 2. The place of the tickets

`IssuesTarget` has four optional fields today: `owner` and `repo` for GitHub, `workspace` and
`project` for Plane. They become one text, `place`: everything after the host in the stored target.

- `github.com/acme/orders` → host `github.com`, place `acme/orders`
- `app.plane.so/acme/0b6f…` → host `app.plane.so`, place `acme/0b6f…`

Only the adapter of the system splits its place. The stored text does not change, so there is no
migration. The split into exactly three parts in `tickets/service.py` goes away. A GitLab project in a
nested group (`gitlab.com/acme/team/orders`) then fits with no change here.

### 3. What each check becomes

| Today | After |
|---|---|
| `TrackerSettings.kind` | `TrackerSettings.system`: the entry's data |
| `cli/config.py`: the two permitted words and the API addresses | the keys of `TICKET_SYSTEMS` and `api_url` |
| `parse_issues_link`: one branch for each system | the `link` and `link_help` of the host's system |
| `tickets/service.py`: `_name`, `_target_of` | `place_name`; a split at the first `/` |
| `cli/serve.py`: which ticket adapter | the entry's `tracker` |
| `cli/serve.py`: which hosts have pull requests | the entries with a `code_host` |
| `development/readiness.py`: `kind != "github"` | is the host one of the pull request hosts? |
| `development/prend.py`: writes `github:<login>` | `GitHubPulls` gives `github:<login>`; the stored value is the same |
| `lib/tickets.ts`: `startsWith("GitHub ")` | a new field `ticket_name` in `WaveTicketOut` |

`DevelopmentService` no longer gets the trackers. It used them only for the readiness check, and it
already gets the pull request hosts.

### 4. What the user sees

One text changes, in the three places that show it. "No GitHub token for gitlab.com" becomes
"No token for pull requests on gitlab.com", because GitHub is no longer the only possible host.
All other texts stay the same.

## Proof

1. **A made-up system works.** A test adds one entry for a system "Desk" to the table, with a fake
   ticket adapter and a fake pull request adapter. It then uses the normal path: `[[trackers]]` in a
   settings text, a system with a Desk issues link, "Make tickets", and the status read from the
   stored row. Its place has three parts. The test also checks that the host is a pull request host.
2. **No check outside the entries.** An architecture test reads the product code and fails when a
   comparison or a `match` uses the kind of a system (`"github"`, `"plane"`, or `.kind` of one)
   outside `ticket_systems.py`. The test has its own examples: it must report each of the old checks.
3. **GitHub and Plane do not change.** The present tests of both adapters, of the links and of the
   tickets pass. Only the way they build their settings and targets changes.

## Limits

- The pull request adapter takes one owner and one repo name, and `repo_path` refuses a nested group.
  MERIDIAN-146 decides this for GitLab, with a real GitLab to test against.
- The port `CodeHost` speaks of CI runs and jobs as GitHub has them. MERIDIAN-146 maps them.
- Some code and prompts know only GitHub, but ask no kind: `.github/workflows` in the scan of a
  repo's check command, in the "weakened-check" finding and in the prompts; the refusal of `gh` in a
  coding run; and the domains that a run may reach. They need a decision before another system gives
  pull requests. MERIDIAN-146 has the list.

## Documents

ARCHITECTURE §5.5 (the entry and the table) and the RUNBOOK (`[[trackers]]` and the changed text).
Patch version bump for core, cli, api and web.
