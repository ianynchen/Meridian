# Meridian

Meridian is a project tool for the work that comes before code. Agents write the
documents of a project, code checks them, and one person directs and approves each
step.

A project goes through these stages:

```
product brief → PRD → FRD → TDD → low-level TDD → plan → work orders
                                  (one for each component)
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
| Plan, work orders | Not built yet |
| Systems, Decisions and Entities pages | Not built yet |

`CHANGELOG.md` is the current record of what is built. `docs/PROJECT.md` has the
delivery record of the earlier parts; it is behind for the newest stages.

## How it works

- **Agents write and review.** An agent drafts or revises a document. A review run
  raises items, and each item is blocking or advisory.
- **Code decides each approval gate.** A deterministic check comes first, then a recorded
  check, then the person's decision. An agent's opinion never decides an approval gate.
- **One person directs and approves.** The owner answers the questions that block a
  document, reads the list of the decisions in the design, and ratifies the document.
- **The pages show what needs the owner.** A project page shows where each project is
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

`docs/RUNBOOK.md` ("Running Meridian locally") has each configuration key, the agent
limits, and how to work a document in the portal. `docs/LIVE-TESTING.md` has the steps
of a first use and what you must see at each step.

The decision lint and the decision ingestion (`meridian decisions lint`, `meridian
decisions ingest`) need more set-up: the sibling repositories, and the `embeddings`
extra for the ingestion. `meridian serve` needs neither. See `docs/RUNBOOK.md`.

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
