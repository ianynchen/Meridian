# Meridian

Meridian is a project tool that takes a product idea to a merged pull request. Agents
write the documents of a project and then the code, code checks them, and one person
directs and approves each step.

A project goes through these stages:

```
product brief → PRD → FRD → TDD → low-level TDD → plan → work orders → tickets → pull requests
                                  (one low-level TDD and one plan for each component)
```

Each document is checked against the document before it. It is also checked against
the decisions that the organization already made. When you name source repositories in
the configuration, a design is also checked against what the code does. A document must
be ratified before the next one can start from it.

## Status

Meridian is in development and runs on its owner's machine. It is not a released
product.

| Stage | State |
|---|---|
| Product brief, PRD, FRD, TDD, low-level TDD | Built |
| Before an FRD is approved: surprising examples of its text, each with the answer Correct, Change it or Not useful | Built |
| Plans and their work orders, the integration plan, the work queue in waves | Built |
| Projects: the system of each project, its dependencies, its progress, and what waits on the owner | Built |
| Systems: their repositories and the architecture scans | Built |
| Tickets from the work queue, in Plane or GitHub | Built |
| Development: a coding agent for each component work order, the review, the checks, the pull request, and merge or close from the portal | Built |
| Development of the integration work orders whose components are in one repository, by two agents | Built |
| After each wave, the start of the app of each changed repository on `main`; a red start holds the next wave | Built |
| A change of the test of an earlier scenario: a question to you when the change has another rule | Built |
| Defects that an agent sees outside its task: a list on the work order page, each with Make ticket or Drop | Built |
| Development of the integration work orders whose components are in more than one repository | Not built yet: you build them by hand |
| Decisions page: the decisions that wait, and their promotion with scope, domain and relation | Built |
| The "All" and "Not pinned" views of Decisions, the page of one decision, "New decision" | Built |

`docs/PROJECT.md` has the status of each part. `CHANGELOG.md` has each change.

## How it works

- **Agents write and review.** An agent drafts or revises a document. A review run
  raises items, and each item is blocking or advisory.
- **Code decides each approval gate.** A deterministic check comes first, then a recorded
  check, then the person's decision. An agent's opinion never decides an approval gate.
- **One person directs and approves.** The owner answers the questions that block a
  document, reads the list of the decisions in the design, and ratifies the document.
- **Agents write the code too.** On the Plans page the owner starts a wave of work orders.
  A coding agent builds each one in its own clone, another agent reviews it, and code runs
  the checks. Meridian opens the pull request, reads its CI and fixes what is red. The
  owner merges.
- **The pages show what needs the owner.** The Projects page shows, for all projects, what is
  done, where the work is and what the owner can start. A project page shows where the project is
  and what waits on the owner. A design has an owner brief: what it is, how it works,
  the decisions that matter, the risks.

Meridian is one part of a product line named Portolan:

| System | Role |
|---|---|
| Binnacle | The store of documents, entities and decisions |
| Sextant | Makes an architecture model from compiled code |
| Tradewind | The library for each model and agent call |
| Waypoint | The control plane for agent execution |

`docs/REQUIREMENTS.md` §0 says how they fit together. `PRODUCT.md` describes the
product and its user.

## Repository layout

| Path | Content |
|---|---|
| `packages/meridian-core` | The domain, the application services, the store adapter, the agent runner (Python) |
| `apps/meridian-api` | The HTTP API (FastAPI) |
| `apps/meridian-cli` | The `meridian` command: `serve`, the decision lint and ingestion |
| `apps/meridian-web` | The web app (Next.js). It holds no application logic and no data access |
| `packages/meridian-ui` | The shared React components (a placeholder today) |
| `docs/` | Requirements, architecture, decisions, component designs, the runbook |
| `scripts/` | `check.sh` (the quality gate), `service.sh` (start and stop) |

The layers are `adapters → application → domain`. Import-linter contracts and
architecture tests enforce them (`docs/ARCHITECTURE.md` §3).

## Requirements

- Python 3.13 or later, with [uv](https://docs.astral.sh/uv/)
- Node.js 22, with [pnpm](https://pnpm.io/) 11
- PostgreSQL with the `vector` extension (pgvector)
- Docker, for the quality gate only: it starts a database that it removes afterwards
- Access to one model backend: `claude`, `codex` or `langchain` (`langchain` needs an API
  key file)
- Network access to GitHub for the first install: one dependency, `binnacle-core`, comes
  from there

The development stage needs more: `git` with SSH access to your repositories, `srt`,
`gitleaks` and `semgrep`, a GitHub token, and the tables `[development]` and `[[trackers]]`
in the configuration. `docs/RUNBOOK.md` has the list. The rest of Meridian runs without them.

## Quick start

1. Make the database:

   ```bash
   createdb meridian
   psql meridian -c 'CREATE EXTENSION vector'
   ```

2. Write the configuration file `~/.config/meridian/meridian.toml`:

   ```toml
   dsn = "postgresql://localhost/meridian"
   operator = "human:you"                  # who acts in the portal; must start with human:
   scratch_dir = "~/meridian-scratch"      # agent work folders; outside every Git repository
   portal_origin = "http://localhost:3000"

   [agents.profiles.sonnet]
   backend = "claude"
   model = "claude-sonnet-5-5"

   [agents.verbs]
   default = "sonnet"
   ```

3. Start the API and the web app:

   ```bash
   scripts/service.sh start
   ```

   The start installs the dependencies and applies the database migrations. Binnacle's
   tables go into the same database, so no other step is necessary. The API is on port
   8000 and the web app is on port 3000.

4. Open <http://localhost:3000>, select **Projects**, then **New project**.

Other commands: `scripts/service.sh status`, `stop`, `restart api`, `logs api`.

"Configuration" below says what you can set, and `docs/meridian.example.toml` shows each
setting. `docs/RUNBOOK.md` ("Running Meridian locally") has each configuration key, the
agent limits, and how to work a document in the portal. `docs/LIVE-TESTING.md` has the steps
of a first use and what you must see at each step.

The decision lint and the decision ingestion (`meridian decisions lint`, `meridian
decisions ingest`) need more set-up: the sibling repositories, and the `embeddings`
extra for the ingestion. `meridian serve` needs neither. See `docs/RUNBOOK.md`.

## Configuration

Meridian reads one file, `~/.config/meridian/meridian.toml`. `meridian serve --config
<path>` reads another one.

- **The smallest file** is in "Quick start": the database, the operator, the scratch
  folder and one profile.
- **Each possible setting** is in [`docs/meridian.example.toml`](docs/meridian.example.toml),
  with a comment for each key. Copy the parts that you need. A test loads that file with
  the real reader, so it is always correct for this version.

What you can set:

| What | Where | Example |
| --- | --- | --- |
| A model | `[agents.profiles.<name>]`: `backend` (`claude`, `codex`, or `langchain` for Claude by API key), `model` | `model = "claude-opus-5-5"` |
| The thinking depth of a model | `effort` in the profile: `low`, `medium`, `high`, `xhigh`, `max` (Claude and Codex) | `effort = "high"` |
| The model for a kind of agent | `[agents.types.<type>]`: `drafter`, `designer`, `editor`, `reviewer`, `recorder`, `researcher`, `coder` (limits only) | `[agents.types.reviewer]` `profile = "opus"` |
| The model for one verb | `[agents.verbs]`, a profile name or a table | `review = "codex"` |
| The limits of a run | `time_cap_seconds`, `tool_calls`, `max_attempts`, `prompt_chars`, `read_chars` in `[agents]`, a type table or a verb table | `time_cap_seconds = 900` |
| The soft token caps | `input_tokens`, `output_tokens`, in the same three places | `output_tokens = 20000` |
| The tools that an agent can use | `allowed_tools`, in the same three places | `allowed_tools = ["read_items", "read_file"]` |
| The limits of one tool | `[agents.types.<type>.tools.<tool>]`: `max_calls`, `result_chars`, `timeout_seconds` | `max_calls = 40` |
| The passes of a review | `[agents]`: `consistency_pass`, `rating_pass`, `explain_pass`, `completeness_pass`, `examples_pass`, `owner_brief_pass`; `appraisal` (after a round, what each item was worth) | `explain_pass = true` |
| The source repositories | `[[sources]]`: `name`, `path`, `ref` | `path = "~/code/my-service"` |
| The architecture scans | `[sextant]`: `command`, `profile` | `profile = "sonnet"` |
| The coding runs | `[development]`: `work_dir`, `parallel`, `allowed_domains`, and `[development.coder]`, a profile for each tier | `parallel = 2` |
| The ticket systems | `[[trackers]]`: `host`, `kind` (`plane` or `github`), `token_file` or `token_command` | `kind = "github"` |

Rules:

- A limit is a positive integer or `"none"` (no limit). As shipped, a run has a time cap
  (1,800 seconds), a number of tool calls (60), a number of attempts (3) and the two sizes
  (300,000 characters each). It has no token cap, each tool is allowed, and no tool has a
  limit of its own.
- A run that needs a tool that `allowed_tools` does not have stops before it calls a model,
  and its reason names the tool.
- A value is taken in this order: the verb, then its agent type, then `[agents]`, then the
  shipped default.
- To get a second opinion from another model, give the type `reviewer` another profile
  than the types that write (`drafter`, `designer`, `editor`).
- An unknown verb, agent type or profile stops the start, and so does an unknown key in
  `[agents]`, in a profile, in a type table or in a verb table. The message names it.
- A model that does not have a thinking depth uses a lower one, or refuses the run.
- After a change, start the API again: `scripts/service.sh restart api`.

`docs/RUNBOOK.md` ("Running Meridian locally") has the full description of each key.

## Development

Run the quality gate before each commit:

```bash
scripts/check.sh            # every package
scripts/check.sh python     # the Python packages only
scripts/check.sh web        # the TypeScript packages only
uvx pre-commit run --all-files
```

The gate runs the formatters, the linters, the type checks, the architecture checks
and the tests. The Python tests need a database; the script starts one in Docker and
removes it.

Rules:

- The owner's rule: no push to `main`. Make a branch, open a pull request, and merge
  when CI is green.
- Commit messages follow [Conventional Commits](https://www.conventionalcommits.org/).
- `GUIDELINES.md` has the engineering rules. An agent that works in this repository
  must follow it (`CLAUDE.md`, `AGENTS.md`).
- The tests never use the `meridian` database. They use a database whose name ends in
  `_test`.

## Documentation

| File | Content |
|---|---|
| `PRODUCT.md` | The product, its user, its terms and its principles |
| `docs/REQUIREMENTS.md` | What Meridian must do |
| `docs/ARCHITECTURE.md` | The structure, the layers and the checks that hold them |
| `docs/PROJECT.md` | The delivery status of each part |
| `docs/RUNBOOK.md` | How to run Meridian and work a document |
| `docs/LIVE-TESTING.md` | The manual test steps with a real model |
| `docs/decisions/` | The decision records (`DEC-0001` and later) |
| `docs/components/` | The design of each feature |
| `docs/research/` | Research that informed a design |
| `apps/meridian-web/DESIGN.md` | The design system of the web app |
| `CHANGELOG.md` | Each change |

## Contributing

Meridian has one owner and no outside contributors today. An issue or an idea goes
into the project's issue tracker (Plane, project `MERIDIAN`).

## License

No license is set. The repository has no license file.
