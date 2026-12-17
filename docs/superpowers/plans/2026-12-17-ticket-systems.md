# One Place to Register a Ticket System: Implementation Plan (MERIDIAN-201)

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** A new ticket system is its adapter and one entry in one table; no other product code changes.

**Architecture:** `application/trackers.py` holds the data of a system (`TicketSystem`). `adapters/integrations/ticket_systems.py` adds the adapters (`TicketSystemEntry`), the table `TICKET_SYSTEMS` and the two functions that make the adapters. `TrackerSettings` carries its system, so the services ask it and compare no kind.

**Tech Stack:** Python 3.13, httpx, pytest on a real Postgres, import-linter, Next.js/TypeScript (vitest).

**Spec:** `docs/superpowers/specs/2026-12-17-ticket-systems-design.md` (approved by the owner on 2026-12-17).

Paths: `C` = `packages/meridian-core/src/meridian`, `T` = `packages/meridian-core/tests`.

## Global Constraints

- No change of `meridian.toml`, the database, the routes, or the calls to GitHub and Plane. No migration. `ticket_link.target` keeps its text (`<host>/<place>`).
- Visible changes: only "No GitHub token for <host>" → "No token for pull requests on <host>" (3 places).
- `meridian.application` imports no adapter. `application/trackers.py` imports nothing of `meridian`.
- In a present test, only the construction of `TrackerSettings`, `IssuesTarget` and `DevelopmentService` changes, the changed text above, and `merged_by` (Task 2). No other assertion changes.
- Gate: `./scripts/check.sh` with `MERIDIAN_TEST_DSN` unset. Never hide its exit code.
- Tests use only databases whose name ends in `_test`. Run no command that deletes files. Read nothing under `~/.config`. Never print a DSN or a token.
- Commits: Conventional Commits, `(MERIDIAN-201)` in the subject, trailer `Co-Authored-By: Claude Fable 5.2 <noreply@anthropic.com>`.

## Review Focus

1. **A stored ticket whose host has no tracker now:** `read_status`, `note_pr`, `pr_merged` and `pr_closed` still raise `KeyError` (Task 1).
2. **A host whose `kind` changed after a link was saved:** the Plans page shows the link text of the new system and does not fail (Task 1).
3. **A self-hosted GitHub or Plane, or two hosts of one system:** each host gets its own token and API address, and each GitHub host its own pull request adapter (Tasks 1 and 2).
4. **A place with three parts:** it goes from the link to the stored row and back with no loss (Task 4).
5. **A repo on a Plane host, or on a host with no tracker:** the wave does not start, and the reason names the host (Task 2).

---

### Task 1: The entry, and every use of the kind for tickets

**Files:**
- Create: `C/adapters/integrations/ticket_systems.py`, `T/unit/test_ticket_systems.py`
- Modify: `C/application/trackers.py`, `C/application/tickets/service.py` (`_name`, `_target_of`), `C/adapters/integrations/github.py`, `C/adapters/integrations/plane.py`, `apps/meridian-cli/src/meridian/adapters/cli/config.py` (`_trackers`), `apps/meridian-cli/src/meridian/adapters/cli/serve.py` (`_tickets`, `_development`)
- Test: each test that builds `TrackerSettings` or `IssuesTarget` (`grep -rnE "TrackerSettings\(|IssuesTarget\(|\.kind" packages/*/tests apps/*/tests`), also in `T/live/`

**Interfaces — Produces:**

```python
# application/trackers.py
@dataclass(frozen=True)
class TicketSystem:
    kind: str                                         # the word in meridian.toml
    api_url: Callable[[str], str]                     # host -> the default API address
    link: re.Pattern[str]                             # the path of an issues link; its groups, joined with "/", are the place
    link_help: str                                    # with "{host}"
    place_name: Callable[[str, str | None], str]      # (place, number of a ticket made there)
    ticket_name: Callable[[str, str], str]            # (place, number)

@dataclass(frozen=True)
class TrackerSettings:
    host: str
    system: TicketSystem                              # was `kind`
    api_url: str
    token: str = field(repr=False)

@dataclass(frozen=True)
class IssuesTarget:
    host: str
    place: str                                        # "acme/orders", "acme/<project id>"
    @property
    def target(self) -> str: ...                      # f"{host}/{place}", the stored text

def parse_issues_link(url: str, trackers: Mapping[str, TrackerSettings]) -> IssuesTarget | None: ...  # unchanged

# adapters/integrations/ticket_systems.py
@dataclass(frozen=True)
class TicketSystemEntry(TicketSystem):
    tracker: Callable[[TrackerSettings, IssuesTarget, httpx.AsyncClient], IssueTracker]

TICKET_SYSTEMS: dict[str, TicketSystemEntry]          # "plane", "github", in this order

def tracker_factory(
    trackers: Mapping[str, TrackerSettings], client: httpx.AsyncClient
) -> Callable[[IssuesTarget], IssueTracker]: ...
```

- [ ] **Step 1: Write the failing test** `T/unit/test_ticket_systems.py`. `GITHUB, PLANE = TICKET_SYSTEMS["github"], TICKET_SYSTEMS["plane"]`; `PROJECT = "0b6f3c2a-5d1e-4f7a-9c3b-2e8d1a4f6b90"`.

```python
def test_the_names_of_a_place_and_a_ticket() -> None:
    assert GITHUB.place_name("acme/orders", None) == "GitHub acme/orders"
    assert GITHUB.place_name("acme/orders", "#41") == "GitHub acme/orders"
    assert GITHUB.ticket_name("acme/orders", "#41") == "acme/orders#41"
    assert PLANE.place_name(f"acme/{PROJECT}", None) == "Plane acme/0b6f3c2a"
    assert PLANE.place_name(f"acme/{PROJECT}", "BILL-7") == "Plane BILL"
    assert PLANE.ticket_name(f"acme/{PROJECT}", "BILL-7") == "Plane BILL-7"

def test_the_default_api_addresses() -> None:
    assert GITHUB.api_url("ghe.corp.example") == "https://api.github.com"  # as before
    assert PLANE.api_url("app.plane.so") == "https://api.plane.so"
    assert PLANE.api_url("plane.corp.example") == "https://plane.corp.example"

async def test_each_host_gets_the_adapter_and_the_token_of_its_own_entry() -> None:
    trackers = {h: TrackerSettings(h, s, f"https://{h}", f"t-{h}")
                for h, s in (("github.com", GITHUB), ("ghe.example", GITHUB), ("app.plane.so", PLANE))}
    async with httpx.AsyncClient() as client:
        make = tracker_factory(trackers, client)
        made = {h: make(IssuesTarget(h, "acme/x")) for h in trackers}
        with pytest.raises(KeyError):
            make(IssuesTarget("gone.example", "acme/x"))
    assert [type(made[h]) for h in trackers] == [GitHubTracker, GitHubTracker, PlaneTracker]
    assert [made[h]._token for h in trackers] == [f"t-{h}" for h in trackers]
```

- [ ] **Step 2:** In `T/integration/test_ticket_service.py` add `test_a_ticket_whose_host_has_no_tracker_is_a_key_error`: a service with `trackers={}` and a `TicketLinkRow` with target `github.com/acme/api`; each of `read_status`, `note_pr`, `pr_merged`, `pr_closed` raises `KeyError`. Add `test_a_changed_kind_gives_the_link_text_of_the_new_system`: `ticket_target` with `github.com` on the system `PLANE` and the saved link `https://github.com/acme/api/issues` returns "A Plane issues link looks like https://github.com/<workspace>/projects/<id>/issues".
- [ ] **Step 3: Run** `uv run pytest packages/meridian-core/tests/unit/test_ticket_systems.py -q`. Expected: FAIL, no module `ticket_systems`.
- [ ] **Step 4: Implement the two modules.** The two regular expressions, the two help texts and the API addresses move as they are. `parse_issues_link` uses only `tracker.system`. Delete `IssuesTarget.kind/owner/repo/workspace/project`.
- [ ] **Step 5: Change the users.**
  - `GitHubTracker`: `/repos/{target.place}`. `PlaneTracker`: `workspace, project = target.place.split("/")`, used in its base address and its ticket link.
  - `tickets/service.py`: `_name` finds the number as today and returns `system.place_name(place, number)`; `_target_of` splits at the first `/` and raises `KeyError` for a host with no tracker.
  - `config.py`: the kind is looked up in `TICKET_SYSTEMS`; the error text is `f"{where} kind: {' or '.join(TICKET_SYSTEMS)} is required"` (the same text as now); the default address is `system.api_url(host)`.
  - `serve.py` `_tickets`: `tracker_factory(config.trackers, client)`. `_development` uses `t.system.kind == "github"` until Task 2.
  - `T/live/test_tickets_live.py`: `tracker_factory` in place of its copy of the choice; `_target` splits at the first `/`.
- [ ] **Step 6: Run** `uv run pytest packages/meridian-core/tests apps/meridian-cli/tests apps/meridian-api/tests -q -m "not live"` (with a `_test` database), `uv run mypy` as `scripts/check.sh` calls it, and `lint-imports`. Expected: all pass.
- [ ] **Step 7: Commit** `refactor: one entry for each ticket system (MERIDIAN-201)`

### Task 2: The pull request adapter is in the entry

**Files:**
- Modify: `C/adapters/integrations/ticket_systems.py`, `C/adapters/integrations/github_pulls.py:73`, `C/application/development/readiness.py` (`start_reason`, `_repo_reason`), `C/application/development/service.py` (constructor, `_host_of`, the call of `start_reason`), `C/application/development/loop.py:282`, `C/application/development/prend.py:50`, `C/application/development/ports.py` (docstrings of `PullState.merged_by`, `CodeHost`), `serve.py` (`_development`), `docs/RUNBOOK.md` (the text of the reason)
- Test: `T/unit/test_ticket_systems.py`, `T/unit/test_development_readiness.py`, `T/unit/test_github_pulls.py`, and each test that builds `DevelopmentService` or a `PullState` with `merged_by`

**Interfaces:**
- Consumes: `TicketSystemEntry`, `TICKET_SYSTEMS`, `TrackerSettings.system`.
- Produces:

```python
class TicketSystemEntry(TicketSystem):
    tracker: ...
    code_host: Callable[[TrackerSettings, httpx.AsyncClient], CodeHost] | None = None

def code_hosts(trackers: Mapping[str, TrackerSettings], client: httpx.AsyncClient) -> dict[str, CodeHost]: ...

# readiness.py: `trackers` becomes
def start_reason(orders, wave, *, set_up: bool, out_of_date: bool, hosts: Collection[str]) -> str | None: ...
# DevelopmentService: the parameter `trackers` goes away; `hosts` stays as it is
```

- [ ] **Step 1: Write the failing tests.**
  - `test_ticket_systems.py`: `code_hosts` of the three hosts of Task 1 has the keys `{"github.com", "ghe.example"}`, each a `GitHubPulls` with its own token.
  - `test_development_readiness.py`: `hosts={"github.com"}`; the two present assertions become "No token for pull requests on gitlab.com" and "No token for pull requests on app.plane.so".
  - `test_github_pulls.py`: `state.merged_by == "github:octo"`; a PR that is not merged gives None.
- [ ] **Step 2: Run** the three files. Expected: FAIL.
- [ ] **Step 3: Implement.** `GitHubPulls.pull` writes `github:<login>`; `prend.py` stores `pull.merged_by` as it is. The fakes in the tests give `merged_by="github:octo"` (and `github:me`, `github:octocat`), so each assertion on a stored row stays the same. The text "No token for pull requests on {name}" comes from one function or constant in `readiness.py`, used in the three places.
- [ ] **Step 4: Run** the development tests (`-k "development or github_pulls or ticket_systems"`), the CLI and API tests, mypy, `lint-imports`. `grep -rn "No GitHub token" packages apps docs/RUNBOOK.md` finds nothing.
- [ ] **Step 5: Commit** `refactor: a ticket system's entry gives its pull request adapter (MERIDIAN-201)`

### Task 3: The API gives the name of a ticket

**Files:**
- Modify: `C/application/tickets/service.py` (`WaveTicket`, `tickets_view`), `apps/meridian-api/src/meridian/adapters/api/schemas.py` (`WaveTicketOut`), `apps/meridian-web/openapi.json`, `apps/meridian-web/src/lib/generated/api.d.ts` (made with the repo's own commands), `apps/meridian-web/src/lib/tickets.ts`
- Test: `T/integration/test_ticket_service.py`, `apps/meridian-api/tests/test_tickets_api.py`, `apps/meridian-web/src/lib/tickets.test.ts`

**Interfaces:**
- Consumes: `TicketSystem.ticket_name`.
- Produces: `WaveTicket.ticket_name: str | None` and `WaveTicketOut.ticket_name: str | None  # "acme/orders#41", "Plane BILL-7"`; None with no number.

- [ ] **Step 1: Write the failing tests.** Service: after `press`, the ticket of W1 has `ticket_name == f"acme/api{number}"`, and the one of W2 `f"Plane {number}"`; before it, None. API: the field is in the JSON after a press. Portal: `ticketCell` gives `label` = the ticket's `ticket_name` ("acme/orders#41", "Plane BILL-7"); the test factory gets the field.
- [ ] **Step 2: Run** them. Expected: FAIL.
- [ ] **Step 3: Implement.** `ticketCell` uses `t.ticket_name ?? t.number`; the branch on `"GitHub "` goes away.
- [ ] **Step 4: Run** the three test files, `pnpm` type check and lint of `apps/meridian-web`, and the check of the generated types in `scripts/check.sh`. Expected: pass. The accessible name on the page is the same text as before.
- [ ] **Step 5: Commit** `refactor: the API names a ticket, not the portal (MERIDIAN-201)`

### Task 4: The proofs and the documents

**Files:**
- Create: `T/integration/test_made_up_system.py`, `apps/meridian-cli/tests/test_made_up_system.py`, `T/architecture/test_ticket_system_kinds.py`
- Modify: `docs/ARCHITECTURE.md` (§5.5, the package tree, the table of extension points), `docs/RUNBOOK.md` (`[[trackers]]`), `C/adapters/integrations/__init__.py` (docstring), `CHANGELOG.md`, the versions: core, cli and web 0.9.2, api 0.3.2 (then `uv lock`, `uv sync --all-packages --reinstall-package` for the changed ones, and `openapi.json` again)

The made-up system **Desk**, in each test file that needs it: kind `desk`; link `^/(.+)/board/?$`; `link_help` "A Desk link looks like https://{host}/<team>/<group>/<list>/board"; `place_name` → `Desk <place>`; `ticket_name` → `<place>!<number>`; a fake ticket adapter and a fake pull request adapter. It is put in the table with `monkeypatch.setitem(TICKET_SYSTEMS, "desk", DESK)`.

The queue fixtures are in the core tests and the settings are in the CLI, so the path is proved in two halves that use the same table and the same two functions.

- [ ] **Step 1: The core half** (real services and database, `tracker_factory` on the trackers). A system with the link `https://desk.example/acme/ops/orders/board`; build the queue; press "Make tickets". Assert: each ticket of the system's link is `made`; its `target` is "Desk acme/ops/orders" and its `ticket_name` "acme/ops/orders!<number>"; the stored row's `target` is `desk.example/acme/ops/orders`; `read_status(row)` gives the status that the fake holds for that place. `add_repo` with the link `https://desk.example/x` is refused with the Desk help text.
- [ ] **Step 2: The CLI half.** A settings text with `[[trackers]]`, `host = "desk.example"`, `kind = "desk"` and a `token_file`, through `load_config` and `prepare`. Assert: the system link above is accepted; `deps.tickets._tracker_for(IssuesTarget("desk.example", "acme/ops/orders"))` is the Desk adapter with the token of the file; `desk.example` is one of the development service's `_hosts` (with `[development]` in the text, as `test_serve.py` does). An unknown kind gives "kind: plane or github or desk is required".
- [ ] **Step 3: The architecture test.** An AST walk over `packages/*/src` and `apps/*/src`, without `adapters/integrations/ticket_systems.py` and `adapters/store/migrations/`. The style is that of `test_action_names.py`. It reports a line with:
  - a comparison (`==`, `!=`, `in`, `not in`) or a `match` case with a text that is a key of `TICKET_SYSTEMS`;
  - a comparison or a `match` on `.kind` of something called `system`, `tracker`, `target` or `settings`;
  - a look-up by such a key: `{"github": …}[kind]`, `.get(kind)`;
  - `startswith` with a text that begins with the name of a system ("GitHub ", "Plane ").

  A second test reads `apps/meridian-web/src` without `*.test.ts` and `generated/`, and reports a text literal that is or begins with `GitHub `, `Plane `, or is exactly `github` or `plane`.

  Examples that must be reported: `tracker.kind == "github"`, `kind not in ("plane", "github")`, `GitHubTracker if target.kind == "github" else PlaneTracker`, `tracker is None or tracker.kind != "github"`, `{"github": 1}[tracker.kind]`, `match kind:\n    case "plane": ...`, and the old portal line `t.target.startsWith("GitHub ")`. Examples that must not be: `".github" in path`, `with_retry("GitHub", token, call)`, `if section.kind == "list": ...`.
- [ ] **Step 4: Prove that the tests can fail.** Put one old check back in `readiness.py`, see the architecture test fail, and take it out. Remove the Desk entry's `code_host`, see the CLI half fail, and put it back. Write both outputs in the report.
- [ ] **Step 5: The documents and the versions.** ARCHITECTURE §5.5: the entry, the table, the two functions, and "a new system = its adapter and one entry". CHANGELOG under `[Unreleased]`: the change, and the changed text.
- [ ] **Step 6: Run** the new tests, `uv run pytest packages/meridian-core/tests/architecture -q`, ruff, mypy, `lint-imports`.
- [ ] **Step 7: Commit** `test: a made-up ticket system works from its entry alone (MERIDIAN-201)`

### After Task 4

The final review of the whole branch, one fix wave, the full gate, and the PR. The live test of the tickets runs once with `MERIDIAN_LIVE_FAKE_TRACKERS=1`, because this work changes its setup.
