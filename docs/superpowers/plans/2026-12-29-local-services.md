# Docker and local services in runs: Implementation Plan (MERIDIAN-158, plan 1 of 2)

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development to implement this plan task-by-task.

**Goal:** one switch on the Settings page lets the commands of each run use Docker and the programs that listen on this machine.

**Architecture:** Tradewind gets one general option, a list of Unix sockets. In Meridian, one new part `LocalServices` knows Docker: it finds
the socket, gives the environment, and cleans up after a run. `Permissions` carries the result to the sandbox, so the coder, the
reviewer, the base check and the gate all get it from one place.

**Tech stack:** Python 3.13, `srt` 0.0.83, Docker CLI with Compose; Next.js, Vitest. No new dependency.

**Spec:** `docs/superpowers/specs/2026-12-29-integration-work-orders-design.md`, part 8. Read it with your task.

`D/` = `packages/meridian-core/src/meridian/application/development/`, `CT/` = `packages/meridian-core/tests/`,
`API/` = `apps/meridian-api/src/meridian/adapters/api/`, `CLI/` = `apps/meridian-cli/src/meridian/adapters/cli/`, `W/` = `apps/meridian-web/src/`.

## Pull requests

| PR | Tasks | Needs |
|---|---|---|
| Tradewind | 1 | nothing |
| Meridian "local services" | 2 to 4 | the new Tradewind version |

While the Tradewind pull request waits, tasks 2 and 3 are built with a local install of the Tradewind branch. The tag in `pyproject.toml`
changes after the release.

## Global constraints

- Tradewind knows nothing about Docker, runs or Meridian.
- The key is `local_services` in `[development]`, default `false`. Only on macOS.
- The switch goes on only when no run works. It goes off at once, also for a run that goes: its next session or command has no access.
- Meridian never gives a run the owner's Docker sign-in data, and `~/.docker` stays in the read deny list.
- Meridian removes only containers, networks and volumes of a Compose project with the name `meridian-run-<run id>`. Never an image.
- With the switch off, each `srt` settings file and each session is the same as today.
- Tests first. Start each test run through `$S/run.sh`. Create nothing outside the scratchpad. Run no command that deletes. Only `_test`
  databases.

## Review focus

- Two runs at the same time in repos with the same Compose file: each has its own containers, and the end of one does not stop the other.
- Docker is installed and not started: the run works, with local ports and without Docker, and the brief says so. No long wait.
- An agent with local ports sends a save to the settings API to open the switch: refused.
- The switch goes off while a run goes: the containers of that run are removed at its end all the same.
- A run folder path with a space, and a Docker socket path that is a link.

---

### Task 1: Tradewind: `allow_unix_sockets`

**Repo:** Tradewind, new branch from `origin/main`. **Files:** modify `src/tradewind/domain/models.py`,
`src/tradewind/adapters/claude_backend.py` (`_builtin_sandbox`), `docs/components/08-builtin-tools.md`, `CHANGELOG.md`; test
`tests/unit/test_domain_models.py`, `tests/unit/test_claude_backend.py`.

**Produces:** `BuiltinTools.allow_unix_sockets: tuple[Path, ...] = ()`. Absolute paths, checked by `_paths_absolute`. The Claude backend
sets `sandbox["network"]["allowUnixSockets"]` to the list as strings, and only when it is not empty.

- [ ] **Tests first:** the default gives no `allowUnixSockets` key; one path gives `["/x/docker.sock"]`; a relative path raises
  "path must be absolute"; a snapshot of an old session without the key loads with `()`; a snapshot round trip keeps the path.
- [ ] See them fail, implement, green. The document says: macOS only; the socket of a service can give a command all rights of that service.
- [ ] The Tradewind gate, commit `feat: a sandboxed command can use named Unix sockets (MERIDIAN-158)`.

### Task 2: `LocalServices` and the permissions of a run

**Files:** create `D/services.py`; modify `D/settings.py`, `D/workspace.py` (`Permissions`, `permissions`, `srt_settings`, `folder`),
`D/coding.py` (`_open`, `Job`), `D/reviewers.py`, `D/runs.py`, `D/basecheck.py`, `D/gate.py`, `D/sandbox.py` (`shell`), `D/service.py`
(`_set`, `refusal`, `_run`, `start`), `application/assistants/engine.py` (`Workspace`), `application/assistants/tradewind_engine.py`;
test `CT/unit/test_local_services.py`, `CT/integration/test_development_service.py`, `CT/integration/test_development_gate.py`,
`CT/live/test_local_services_live.py`.

**Produces:**

```python
class LocalServices:            # one for all runs, as AppTests: a save acts at once
    on: bool
    async def access(self, run_id: UUID) -> Access          # reads `on` now
    async def clean(self, run_id: UUID) -> None             # also with the switch off; never raises, logs
    async def clean_left(self, run_ids: Collection[UUID]) -> None    # at the start of Meridian
@dataclass(frozen=True)
class Access:
    local_ports: bool = False
    docker: Path | None = None                              # the socket, resolved
    env: Mapping[str, str] = {}                             # DOCKER_HOST, DOCKER_CONFIG, COMPOSE_PROJECT_NAME
def project_name(run_id: UUID) -> str                       # "meridian-run-<run id>"
# workspace.py
Permissions.docker: Path | None = None; Permissions.env: Mapping[str, str] = {}
Workspaces.permissions(run, *, swift_temp: bool, access: Access = Access()) -> Permissions
# engine.py
Workspace.sockets: tuple[Path, ...] = ()
```

- The socket: `docker context inspect --format '{{.Endpoints.docker.Host}}'` by Meridian outside the sandbox, `unix://` only. Then
  `docker info` with a limit of 5 seconds decides if Docker answers. The result is kept for 30 seconds.
- `DOCKER_CONFIG` is `<run folder>/cache/docker`. It holds `config.json` with `{}` and `cli-plugins/docker-compose`, a link to the resolved
  path that `docker info` gives for the plugin `compose`. Meridian's own Docker commands never use this folder: the agent can write it.
- `Permissions.env` goes into the environment of each sandboxed command and of the session, after `folder.env`.
- `clean` runs `docker compose -p <name> down --volumes --remove-orphans` with a limit of 60 seconds. `_run` calls it at each end of a pass,
  also after a cancel. `clean_left` reads the project names once with `docker compose ls -a --format json` and cleans only the names of the
  given run ids that it finds.
- `refusal(settings)`: the rule of the app tests now also holds for `local_services`, with the text "Docker and local services can go on only
  when no run works". On a system that is not macOS: "Docker and local services in runs work only on macOS".

- [ ] **Unit tests first**, with a fake `docker` program on `PATH`: off gives an empty `Access`; on gives ports, socket and the three
  variables; Docker that does not answer gives ports and no socket in at most 5 seconds; a `tcp://` host gives no socket; no Compose
  program gives no link and no error; `clean` calls `down` with the exact name; `clean_left` leaves a project of an unknown id.
- [ ] **Integration tests first:** the session's `Workspace` and the `srt` file have the ports and the socket with the switch on, and are
  equal to today's with it off; a run that goes gets no access after the switch goes off; `clean` is called after success, failure and
  cancel; the two refusal texts; a save that only keeps an open switch open is not refused while a run works.
- [ ] **Live test** (`MERIDIAN_RUN_SANDBOX_LIVE=1`): a command in the sandbox starts PostgreSQL with a Compose file, reads one row through a
  published port, and ends without `down`; after `clean`, no container, network or volume with this project name is left. Two run ids at the
  same time do not share a container. With the switch off, Docker and the port are refused.
- [ ] Green, static checks, commit `feat: the commands of a run can use Docker and local services (MERIDIAN-158)`.

### Task 3: The brief and the status `needs_services`

**Files:** modify `D/brief.py`, `D/coding.py` (`read_brief`, `Outcome` of `_code`), `D/report.py` (`SCHEMA`, `report_problems`),
`application/assistants/prompts/code-system.md`, `code.md`; test `CT/unit/test_development_brief.py`, `CT/unit/test_development_report.py`,
`CT/integration/test_development_service.py`.

**Produces:**

- The part "Checks" of each brief has one more line: `Docker: yes. Local services: yes.`, `Docker: does not answer. Local services: yes.` or
  `Docker: no. Local services: no.`
- `SCHEMA.status` gets `needs_services`; a new required property `needs`: `{"scenario": text, "service": text}` or null.
- `def services_reason(needs: Mapping[str, str], access: Access) -> str` in `D/services.py`:
  - switch off: "<scenario> needs <service>. Switch on 'Docker and local services in runs' on the Settings page, then press Start again."
  - switch on, no Docker: "<scenario> needs <service>, and Docker does not answer. Start Docker, then press Start again."

- [ ] **Tests first:** the three lines; `needs_services` without `needs` is a problem; with a scenario that is not in `proof` is a problem;
  with Docker and ports present is a problem ("the run has Docker and local services"); a good one ends the run as `failed` with each of
  the two texts, and "Start again" works after it.
- [ ] The prompts: use the status only when a `proof` scenario has no real test without the service. Compose or Testcontainers, a free port
  that Docker chooses, no plain `docker run`, no service that already runs on the machine, stop what you start.
- [ ] Green, static checks, commit `feat: a run says which service it needs (MERIDIAN-158)`.

### Task 4: The switch on the Settings page

**Files:** modify `CLI/config.py`, `CLI/settings.py`, `API/settings.py`, `W/app/settings/DevelopmentFields.tsx`,
`W/lib/generated/api.d.ts` (generated), `docs/RUNBOOK.md` (the lines about Docker, `localhost` and local ports, and the new key); tests
`apps/meridian-cli/tests/test_config.py`, `test_settings_file.py`, `apps/meridian-api/tests/test_settings_api.py`,
`W/app/settings/DevelopmentFields.test.ts`, `W/lib/settings.test.ts`.

**Consumes:** `DevelopmentSettings.local_services: bool = False` from task 2. **Produces:** `DevelopmentBody.local_services: StrictBool | None`
(None in a save changes nothing), as `app_tests_outside_sandbox`.

The row label is "Services". The switch is "Docker and local services in runs". The hint, exact: "Runs can then use Docker and each program
that listens on this machine, for example a database. With Docker, an agent can read, change and delete each file of this account, also
Meridian's keys. Use it only for repos you trust. The switch goes on only when no run works, and off at once. Only on macOS."

- [ ] **Tests first**, each one as for `app_tests_outside_sandbox`: the config default and both values; a save writes only this line and
  keeps comments; an old client without the key changes nothing; the checkbox shows and sends the value; the refusal shows on the page.
- [ ] Implement with impeccable, and check a rendered screenshot in the light and the dark theme.
- [ ] Set the Tradewind tag to the new version, `uv lock`. Green, static checks, commit
  `feat: a switch for Docker and local services in runs (MERIDIAN-158)`.

## At the end

Whole-branch review, full gate with the live sandbox tests, pull request.
