# Systems and architecture scans

Status: for the owner's approval, 2026-12-07. MERIDIAN-139. The next tickets wait for it: MERIDIAN-140
(tickets from the work queue) and MERIDIAN-141 (boundary facts into Binnacle).

## Why

Before Meridian can make tickets (the rest of MERIDIAN-118), it must know where the code of a
project lives and where its issues go. The owner may have one service that uses Plane and another
that uses GitLab, so this cannot be one global setting. Also, the TDD's Current Architecture is
written today by agents that read local checkouts (DEC-0023); the owner wants an architecture view
that Sextant makes from the code, with its AI descriptions, kept current after each change of main.

The Systems page is a placeholder today (`apps/meridian-web/src/app/systems/page.tsx`, `NotBuilt`):
"Each system will have its issue tracker ..., where its work orders go, and its call graph, which
Sextant makes from the code."

## Owner decisions (2026-12-07)

- **A system is one or more repos that the owner adds in Meridian.** The system has an issues link.
  Each repo can have its own issues link, or it uses the system's link.
- **Sextant scans the registered repos** and makes the architecture documents.
- **A manual step for now: a Scan button.** A scan records the Sextant version and the main commit
  that it scanned. The button is on only when one of the two changed. Opening a page never starts a
  scan.
- **Keep the AI part** (Sextant's `enrich`: AI descriptions of components; later, business rules
  from code). Drop it only if no way exists to keep it. This is why the scan does not run in the
  repo's CI.
- **A full scan for each change of main is acceptable.** Temporary files are not kept.
- **A scan installs the repo's dependencies** (Python into a temporary `.venv`; JVM with downloads
  allowed), so the documents are complete (owner, A).
- **No call graph (bundle) is kept** for now. A bundle comes back when the PR check (FR-3.6) needs
  it.
- **The documents are Markdown** (Sextant writes Markdown with Mermaid diagrams). They are stored in
  PostgreSQL, newest scan only, and rendered as Markdown on the page, with Export as Markdown.
- **One repo at a time.** A diagram across repos waits for Sextant's linking tier (SEXTANT-180).
- **Access by a token for now** (a GitHub fine-grained token, a GitLab access token). A system or a
  repo names a credential; the token is in config. A GitHub App, webhooks and tenants come with the
  cloud work (MERIDIAN-142).
- **Meridian becomes a cloud service for everyone.** New work is designed for the cloud: no local
  path is stored, a repo is stored by its URL, a credential by its name.

## Goals

1. The Systems page lists the systems. The owner adds, edits and deletes a system: its name, its
   issues link, its credential.
2. On a system's page the owner adds, edits and removes its repos: URL, branch (default `main`),
   an optional issues link, an optional credential (else the system's).
3. A **Scan** button scans each repo that needs it, one after the other, and stores the Markdown
   documents of each.
4. For each repo the page shows: its main commit now, the commit and Sextant version of its last
   scan, and its state. The button is on only when a repo needs a scan.
5. Each document opens on its own page, rendered as Markdown with its Mermaid diagrams drawn, and
   can be exported as a `.md` file.

## Non-goals

- Tickets, and the link from a TDD (and its components) to a system and its repos: MERIDIAN-140.
- Boundary facts into Binnacle: MERIDIAN-141.
- A diagram across repos: SEXTANT-180.
- A scan that starts by itself (polling or webhooks), a GitHub App, tenants, sign-in:
  MERIDIAN-142.
- Bundles, and the PR check (FR-3.6).
- Agent runs that read the systems' repos. DEC-0023's `[[sources]]` stays as it is.
- A Cancel button for a scan (no run in Meridian has one; the time limit stops a scan).
- JavaScript and TypeScript repos: Sextant does not read them yet.

## Anti-goals

- A token appears in a process argument, a URL, a log line, an error text, the database, an API
  response or the page.
- Opening a page starts a scan.
- A failed scan removes the documents of the last good scan.
- Text from the scanned code is rendered as HTML (it is not trusted).

## Approaches

**Where the scan runs**
1. *In Meridian, as a background job (chosen).* Meridian clones the repo into a temporary folder and
   runs Sextant there, with the AI step through Tradewind. In the cloud this job moves into an
   isolated sandbox (MERIDIAN-142); the steps do not change.
2. *In the repo's CI, which uploads the result.* Rejected by the owner: it loses the AI part.
3. *In CI for the build only, AI in Meridian.* Rejected: it still needs CI in each repo, and the AI
   step then needs a Sextant change to read a bundle.

**Where the documents are stored**
1. *PostgreSQL, one row for each document (chosen).* A scan and its documents save in one
   transaction. PostgreSQL compresses long text by itself (TOAST).
2. *A file store, with the path in the database.* Rejected for now: two stores to keep in step,
   and an adapter before any file needs it. It comes back for bundles.
3. *The code repo.* Rejected: an extra commit on main for each scan.

**How Meridian runs Sextant** (my call)
1. *Sextant's command in its own process and environment (chosen).* Sextant pins Tradewind at an
   old commit (`9a23e45`) and Meridian pins `v0.17.0`, so one Python environment cannot hold both.
   A process also keeps the JVM build's memory out of Meridian, and Meridian can stop it at the
   time limit. It is the shape of the cloud sandbox.
2. *`sextant.api` as a library in Meridian's process (FR-24).* Rejected for now: the Tradewind
   conflict, and `enrich` takes its model only from a file in the scanned repo.

## The design

### Configuration (`meridian.toml`)

```toml
[credentials.github-acme]
token_file = "~/.config/meridian/github-acme.token"   # the file holds only the token

[sextant]
command = ["uv", "run", "--project", "~/programming/ai/sextant", "sextant"]
profile = "sextant"   # the agent profile whose model and auth Sextant's enrich uses
```

- A credential has a name (`[a-z0-9][a-z0-9-]*`) and a `token_file`, read and checked as
  `api_key_file` is (`config.py:209-225`): a missing or empty file stops `meridian serve` with the
  credential's name. The token is kept out of every `repr`.
- With no `[sextant]` table, the page works, but the Scan button is off with "Sextant is not set up
  in meridian.toml".
- `profile` names an agent profile of `[agents]`; the scan passes its model and auth to Sextant's
  `enrich` (its `--model` and `--auth` flags). Sextant's `enrich` has two auths: `subscription`
  (the Claude Code login on the host) and `api-key` (Tradewind's langchain backend; the key goes in
  `ANTHROPIC_API_KEY`, and it allows at most 24 turns). So (my call after the builder check) the
  profile must be a `claude` profile (→ `subscription`) or a `langchain` profile with an Anthropic
  model (→ `api-key`, its `api_key_file` read into `ANTHROPIC_API_KEY` of the Sextant process only).
  Any other profile stops `meridian serve` with "[sextant] profile <name> must be a claude profile or
  a langchain profile with an Anthropic model". Without `profile`, the scan skips `enrich` and the
  repo shows "AI descriptions: off (no [sextant] profile)".
- In the cloud, a credential name points to a GitHub App installation or to a token that a user
  enters, stored encrypted (MERIDIAN-142). The systems do not change.

### Data (migration `0033-systems`, or the next free number)

- `system`: `id`, `name` (unique, not empty), `issues_url` (null or an `https://` URL),
  `credential` (null or a name), `created_at`.
- `system_repo`: `id`, `system_id` (on delete cascade), `url` (an `https://` Git URL, unique in its
  system), `branch` (default `main`), `issues_url` (null: use the system's), `credential` (null:
  use the system's), `position`.
- `repo_scan`: one row for each scan of a repo: `id`, `repo_id` (cascade), `state` (`queued`,
  `running`, `succeeded`, `failed`), `commit`, `sextant_version`, `started_at`, `finished_at`,
  `error` (one line, no token), `modules` (how many Sextant found), `enrich` (accepted, refused, the
  reason when partial or failed, as JSON). A partial unique index allows one `queued` or `running`
  scan per repo. At start, `meridian serve` fails each `queued` or `running` scan with "Meridian
  restarted" (as `fail_running_runs` does).
- `repo_document`: the documents of the repo's **newest successful** scan: `id`, `repo_id`
  (cascade), `scan_id`, `name` (the module, as Sextant names it), `markdown` (text), `position`.
  A successful scan replaces the repo's documents in one transaction with its own `succeeded` row.

Only names and URLs are stored. No token, no local path.

### The scan

**Which repos need a scan.** A repo needs one when it has no successful scan, or when its last scan
failed, or when its main commit now differs from the commit of its last successful scan, or when the
Sextant version now differs from that scan's version.

- *Main commit now:* `git ls-remote <url> refs/heads/<branch>` with the credential, at most 10 s.
  It runs when the system's page is read (all repos at the same time), never on the Systems list.
  A failure shows on the repo ("Cannot read main: <first line of the error>") and that repo does
  not count as needing a scan.
- *Sextant version now:* `<command> --version`, read once at start and again after a settings
  change. This needs a small change in Sextant (it has no `--version` flag today; see "Sextant
  changes").

**The button.** "Scan" is on when at least one repo needs a scan, Sextant is set up and no scan
runs in Meridian. Off, it says why ("Every repo is current", "A scan of <system> is running",
"Sextant is not set up in meridian.toml"). Pressed, the page asks in place (as the work queue does),
listing each repo that will be scanned and why ("main moved from `9f8e7d1` to `abc1234`", "Sextant
0.2.0 → 0.3.0", "never scanned", "the last scan failed"), and "Scan now" / "Cancel".

**One scan at a time in Meridian** (my call: a JVM build uses much memory). The repos of the system
are queued and scanned one after the other. A second system's Scan is refused while one runs.

**The steps for one repo** (a background task, as agent runs are, `asyncio.create_task`):
1. Make a temporary folder under `scratch_dir`.
2. Clone the branch with depth 1. The token goes to Git only in the environment
   (`GIT_CONFIG_COUNT`, `http.extraHeader` with basic auth), never in the URL or the arguments.
   Record the commit that was cloned (it can be newer than the one the page showed).
3. Install the repo's dependencies (owner decision A, 2026-12-07: a scan may download and install
   them, so the documents are complete; in the cloud this runs in the sandbox, MERIDIAN-142):
   - Python: a `.venv` where Sextant's Python detector looks for it (`.venv`, `venv` or `env` next to
     the build file; the builder checks how it treats a uv workspace), filled with `uv sync --frozen`
     when the repo has `uv.lock`, else with `uv pip install` of the project (or of
     `requirements.txt`).
   - Java and Kotlin: `module analyze --allow-resolve`, so Maven or Gradle may download.
   - An install that fails does not stop the scan: `analyze` runs without it, and the repo shows
     "Dependencies not installed: <first line>" (the documents then miss calls into libraries).
4. Run Sextant's command, each step in its own process with the folder as its working place:
   `module analyze`, then for each module that `analyze` found `module render`, then `module enrich`
   (model and auth from the profile). This is the order Sextant needs: `enrich` refuses to start
   before `render` has written `render/architecture.md`, and it then writes the Markdown again with
   the AI descriptions in it. The whole repo (the install included) has the time limit of `limits`
   (`time_cap_seconds`, 30 min by default); at the limit Meridian stops the process group and the
   scan fails with "The scan took longer than 30 min".
5. Read the Markdown documents (not the HTML): `enrich`'s when it succeeded, else `render`'s. Save them and the `succeeded`
   row in one transaction.
6. Delete the temporary folder (with the `.venv`), in every case.

**Keep as much as possible:**
- `enrich` fails or is partial: the document that `render` wrote stays, the scan saves it (with
  the AI descriptions that were accepted, if any), and the repo shows "AI descriptions: <reason>".
- `analyze` finds no module that Sextant reads: the scan succeeds with no documents, and the repo
  shows "Sextant found nothing it reads here (it reads Java, Kotlin and Python)".
- `analyze` fails (for example, the build tool is missing): the scan fails with Sextant's first
  error line. The documents of the last good scan stay, and the page says which commit they are from.

The rendered documents are already masked by Sextant (secrets in configuration are replaced at
render). Meridian stores them as they are.

### API (`meridian-api`, a new `systems` router)

- `GET /systems` → the systems with their repo count and, for each repo, its last scan (commit,
  version, state, when). No `ls-remote` here.
- `POST /systems`, `PUT /systems/{id}`, `DELETE /systems/{id}`.
- `GET /systems/{id}` → the system, its repos with their main commit now and their need-scan reason,
  the Sextant version now, the scan state, and the list of documents (names and sizes, no text).
- `POST /systems/{id}/repos`, `PUT /systems/{id}/repos/{repo_id}`,
  `DELETE /systems/{id}/repos/{repo_id}`.
- `POST /systems/{id}/scan` → 202 with the queued repos; 409 with the reason when the button would
  be off.
- `GET /systems/{id}/repos/{repo_id}/documents/{doc_id}` → one document's Markdown and its scan's
  commit and version.
- Refusals are 400 with a text: a name that exists, a URL that is not `https://`, a URL already in
  the system, "No credential named <name> in meridian.toml", an issues link that is not `https://`.
- CORS allows `DELETE` (today it allows `GET`, `POST`, `PUT`).

### The pages (impeccable, in the house look; mockups in `2026-12-07-systems/`)

Mockups: `systems.png` and `systems-phone.png` (the list, with the add form open), `system.png` (a
system, Scan on), `system-confirm.png` and `system-confirm-phone.png` (the confirmation open),
`system-running.png` (a scan runs; one repo cannot read main), `system-current.png` (Scan off:
"Every repo is current"), `document.png` and `document-phone.png`. They were made with impeccable
on the real `globals.css` and checked by its finish reviewer ("aligned after the fixes"; all eight
fixes are in the mockups). Surface brief: `apps/meridian-web/.impeccable/surfaces/src-app-systems-page-tsx.md`.

**State tags** (one meaning each, always with words; the reason in muted text under the tag):
`ok` "current"; `work` "scanning" (with "started <time>") or "queued"; `you` "needs a scan" (with
the reason: "main moved", "Sextant 0.2.0 → 0.3.0", "the last scan failed: <line>"), "cannot read
main" (with the line); `none` "never scanned" (the empty, not-started meaning). A never-scanned repo
still counts for the Scan button and its confirmation.

- **Systems** (`/systems`): the rows of the Projects list (`ul.projects`): the system's name as the
  row link, its tags after it ("1 repo needs a scan" in `you`, "1 never scanned" in `none`,
  "current" in `ok`), then one muted line with its repos and the last scan time. "Add a system" in
  the head (the page's one solid control) opens a form in the page with the Settings form rows
  (`.settings .rows`): name, issues link, credential (a select of the credential names in
  `meridian.toml`, plus "None (public repos)"); "Add the system" and "Cancel" are default buttons.
  With no system: "No systems yet. A system is the code that projects change: one or more repos, and
  where their issues go."
- **A system** (`/systems/[id]`): crumb; the name; at the right the Sextant version and the one
  solid control, Scan (off with its reason, through `aria-describedby`). Under the head, one line
  of facts: issues link, credential, Edit and Delete (Delete asks in place: "Delete <name>? Its repos
  and their documents are deleted too."). Then the Repos table with fixed columns: repo (its URL;
  under it the branch, issues link "the system's" or its own, its credential when it has one, its
  documents as links, and "These documents are from <commit>." when main moved), main now, last scan
  (commit; Sextant version and when, on one line), state, Edit and Remove. "Add a repo" under the
  table. Remove of a repo that is queued or scanning is refused ("Wait for the scan of this repo to
  end").
- **The confirmation** takes the place of nothing: it opens under the facts line, as the work
  queue's does (`.queue-box` look): "Scan N repos now?", one line on what a scan does and how long,
  the list of repos with their reasons, a muted line naming the repos that stay as they are, then
  "Scan now" and "Cancel" as default buttons. While it is open, the head Scan is off; Cancel turns it
  on again before the focus goes back to it.
- **While a scan runs**: a status line under the facts ("Scanning 2 repos, one after the other. You
  can leave this page; the scan goes on."); the page reads the state again every few seconds while a
  repo is queued or scanning.
- **A document** (`/systems/[id]/documents/[docId]`): crumb (Systems / system / repo); the document
  name; "Export as Markdown" as the one solid control; the line "From `abc1234` (main), Sextant
  0.3.0, scanned <when>"; a contents list of its `##` and `###` headings at the top, as house links
  on one wrapping line; then the Markdown, one column. Each `mermaid` code block is drawn with
  Meridian's neutral theme (Mermaid `base` theme, its colours from the house tokens: white boxes,
  `line-strong` borders, `ink` text; `sequence: { wrap: true, mirrorActors: false }`; the flow diagrams use Mermaid's default theme
  today, so this theme is new work, and aligning the flow diagrams is not part of this work), in a
  white box; it fits the column, and below 48rem it keeps a minimum width and
  the box scrolls sideways (the page does not). Mermaid's default colours are not used: a colour in
  Meridian always has a meaning.
- Rendering: `react-markdown` with `remark-gfm`, raw HTML off. A Mermaid block draws when it comes
  into view, so a long document opens fast. A block that Mermaid cannot draw stays as code.
- On a phone, the repo table stacks per repo with its labels, as the work queue's does.

### Sextant changes (a PR in the Sextant repo, before the Meridian work needs them)

- `sextant --version` prints the installed version (`SEXTANT_VERSION`).
- Sextant's version is `0.2.0` in `pyproject.toml` and changes only when Sextant bumps it. A scan
  shows a new version only after a bump. (Recorded so that nobody expects a new commit of Sextant to
  enable the button.)

### The docs at the end

RUNBOOK (systems, credentials, `[sextant]`, what the host needs: Git, `uv`, and a JDK with Gradle or
Maven for JVM repos; a scan runs the repo's build and install code and downloads packages), ARCHITECTURE (the tables, the scan job, Sextant as a process), PROJECT.md, DESIGN.md
(the new pages), the CHANGELOG.

## Tests (each through the real path)

- Config: a credential with a missing or empty token file stops the start with its name; `[sextant]`
  is optional; `profile` must name a profile.
- Systems and repos: create, edit, delete, with each refusal text; deleting a system deletes its
  repos, scans and documents.
- Need-scan: never scanned, failed, commit changed, version changed, and current, each with its
  reason; a failed `ls-remote` shows its line and does not count.
- The scan, against a local bare Git repo served over the file system or a local HTTP server, with a
  fake Sextant command (a small script that writes known Markdown) so the test needs no JDK and no
  model:
  - success saves the documents and the row in one transaction and deletes the folder;
  - `enrich` failure still saves the documents with the AI reason;
  - an install failure still runs `analyze` and shows "Dependencies not installed: …";
  - a repo with `uv.lock` is installed with `uv sync --frozen`, a JVM repo gets `--allow-resolve`;
  - no module gives a success with no documents;
  - `analyze` failure keeps the last good documents;
  - the time limit stops the process and fails the scan;
  - a restart fails a running scan.
- The token: a test greps the arguments of every process the scan starts, the error texts and the
  stored rows for the token and finds none.
- API: every route, 409 for a refused scan, 404s, the OpenAPI file is fresh.
- Web: the need-scan texts and the button state (vitest); the Markdown renderer leaves raw HTML as
  text; screenshots at 1440 px and 390 px.
- One live run on the owner's machine: a real Python repo (for example the Meridian repo itself,
  which gives one document for each Python package that Sextant finds) and, if a JDK is there, a small JVM repo, with the real Sextant and
  `enrich`.

## Left to the builder

- The JSON shapes and the router's module layout.
- How the fake Sextant command is made for tests.
- The exact Sextant arguments for each step (the CLI in `sextant/src/sextant/cli/app.py`), and how
  `render` names its files.
- The exact layout within the house look and the mockups.
