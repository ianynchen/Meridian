# Settings Page Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** A Settings page in the portal that shows the settings of `meridian.toml`, saves edits to the file with its comments kept, and makes the running service use them at once through `RunCoordinator.swap`.

**Architecture:** `meridian-api` gets a settings router (`GET /settings`, `PUT /settings`) over a port, `SettingsPort`, that `AppDeps` carries. `meridian-cli` implements the port in `settings.py`: it reads and edits the file with `tomlkit`, checks the new text with the reader of `meridian serve` (`parse_config`), writes it atomically, and calls an `apply` callback. `serve.py` gives that callback: it builds a new engine and runner with the same function the start uses (`build_runner`) and calls `coordinator.swap`. The web page edits the JSON of the API; its small pure logic lives in `src/lib/settings.ts`.

**Tech Stack:** Python 3.13, FastAPI, pydantic, `tomlkit` (new, owner-approved), Next.js 16 / React 19, `openapi-fetch`, vitest.

**Spec:** `docs/superpowers/specs/2026-12-02-settings-page-design.md` (approved 2026-12-03)

## Global Constraints

- The DSN is never in a response: not the key `dsn`, not its value, also not nested. The page never shows the database settings.
- Read-only in the API and the page: `operator`, `portal_origin`. A `PUT` body that names `dsn`, `operator`, `portal_origin` or another unknown top-level key is a **400**, never 422.
- 409 text, verbatim: `meridian.toml changed since you opened the page`
- Success text on the page, verbatim: `Saved. New runs use these settings; runs in progress keep the settings they started with.`
- Read-only note on the page, verbatim: `Change these in meridian.toml, then restart meridian serve.`
- A `ConfigError` from the reader is a 400 with the reader's message, and the file's bytes do not change.
- `version` is the SHA-256 hex digest of the file's bytes.
- A save with no edit leaves the file byte for byte as it was. The writer touches only a key whose new value differs from the file's own value.
- A limit has three states: an integer, `"none"` (no limit), or `null` (not set: the key is not in the file).
- The page edits the file's own value at each layer (`[agents]`, `[agents.types.<type>]`, `[agents.verbs]` and `[agents.verbs.<verb>]`); it never flattens layers. `allowed_tools` and `tools` tables are not shown and stay as they are.
- Paths (`scratch_dir`, a source's `path`, a profile's `api_key_file`) are shown and written as the file's own strings (for example `~/meridian-scratch`), not expanded. A profile shows its `api_key_file` path, never the key.
- The atomic write: a temp file in the folder of the real file, the real file's mode copied to it, then `os.replace`. A symlinked `meridian.toml` stays a symlink: the save writes the file that the link points to.
- One save at a time (an `asyncio.Lock` in the port).
- Tests never read `~/.config`. Tests that need a database use `MERIDIAN_TEST_DSN` (a `_test` database), as the existing tests do.
- House look: the page uses the plain elements and the classes of `apps/meridian-web/src/app/globals.css`, as `src/app/projects/new/page.tsx` does. No new CSS file, no UI library.
- Types of the web tier are generated from `openapi.json` (`pnpm gen:api`), never written by hand.

## Review Focus

1. **The file holds the DB password.** The temp file of the atomic write must get the real file's mode (`mkstemp` makes 0600, but a 0644 file must stay 0644, and a 0600 file must never become 0644). Test in Task 3.
2. **A verb that is a plain string and gets a limit.** `research = "sonnet"` plus a new `tool_calls = 40` must become a `[agents.verbs.research]` table with `profile = "sonnet"` and `tool_calls = 40`; the reader must load it. Test in Task 3.
3. **Removing a profile that a verb or a type still names.** The reader refuses (`names unknown profile`); the answer is a 400 with that message and the file does not change. Test in Task 3.
4. **A save after the owner edits the file by hand, page still open.** 409, the hand edit stays, and a fresh `GET` gives the new version. Test in Task 3.
5. **Typing in a limit field.** `""` → not set, `none` → no limit, `300` → 300, `-1` → sent as -1 (the reader refuses it with its message), `abc` → the page marks the field and Save is off. Test in Task 5.

---

### Task 1: The settings API in `meridian-api`

**Files:**
- Create: `apps/meridian-api/src/meridian/adapters/api/settings.py`
- Modify: `apps/meridian-api/src/meridian/adapters/api/documents.py` (`AppDeps`: new field), `apps/meridian-api/src/meridian/adapters/api/app.py` (include the router, map the two errors)
- Modify: `apps/meridian-web/openapi.json` (regenerated), `apps/meridian-web/src/lib/generated/api.d.ts` (regenerated)
- Test: `apps/meridian-api/tests/test_settings_api.py`; `apps/meridian-api/tests/test_documents.py::test_the_paths` (add `"/settings"`)

**Interfaces:**
- Produces, in `settings.py`:
  - `Limit = int | Literal["none"] | None` (None: not set)
  - `class LimitsBody(BaseModel)`: the 7 keys `time_cap_seconds`, `tool_calls`, `max_attempts`, `prompt_chars`, `read_chars`, `input_tokens`, `output_tokens`, each `Limit = None`.
  - `class SwitchesBody(BaseModel)`: `web_lookups: bool`, `research_skip: Literal["ask", "rule", "assisted"]`, `consistency_pass: bool`, `rating_pass: bool`, `explain_pass: bool`, `completeness_pass: bool`, `owner_brief_pass: bool`, `delete_transcripts: bool`.
  - `class ProfileBody(BaseModel)`: `name: str`, `backend: str`, `model: str`, `effort: str | None = None`, `api_key_file: str | None = None`.
  - `class LayerBody(BaseModel)`: `profile: str | None = None`, `limits: LimitsBody | None = None` (None: this layer has no limits table, for `default` and the session verbs).
  - `class SourceBody(BaseModel)`: `name: str`, `path: str`, `ref: str = "main"`.
  - `class SettingsBody(BaseModel)`: `version: str`, `agents: SwitchesBody`, `shared_limits: LimitsBody` (the `[agents]` limits), `profiles: list[ProfileBody]`, `types: dict[str, LayerBody]` (each agent type), `verbs: dict[str, LayerBody]` (`default`, each run verb, each session verb), `sources: list[SourceBody]`, `scratch_dir: str`.
  - `class SettingsIn(SettingsBody)`: `model_config = ConfigDict(extra="allow")`.
  - `class InEffect(BaseModel)`: `value: str` (for example `"opus"`, `"300"`, `"no limit"`), `source: str` (one of `"verb"`, `"type <type>"`, `"[agents]"`, `"default"`, `"shipped"`).
  - `class VerbInEffect(BaseModel)`: `profile: InEffect`, `limits: dict[str, InEffect]` (the 7 limit keys).
  - `class SettingsOut(SettingsBody)`: `operator: str`, `portal_origin: str`, `in_effect: dict[str, VerbInEffect]` (each run and session verb).
  - `class SettingsPort(Protocol)`: `async def read(self) -> SettingsOut`; `async def save(self, edits: SettingsIn) -> SettingsOut`.
  - `class SettingsConflict(Exception)` → 409 with the Global Constraints text; `class SettingsRefused(Exception)` → 400 with `str(exc)`.
  - `def settings_router(port: SettingsPort | None) -> APIRouter`.
- Produces, in `documents.py`: `AppDeps.settings: SettingsPort | None = None` (last field, so `AppDeps(None, None, None, None, "")` in `openapi_dump.py` still works).

- [ ] **Step 1: Write the failing tests** in `test_settings_api.py`, with a fake port (an object with `read` and `save` that records the `SettingsIn` it got and returns a fixed `SettingsOut`), mounted with `make_app(AppDeps(None, None, None, None, PORTAL, settings=fake))`, called through `httpx.AsyncClient(transport=httpx.ASGITransport(app))`:
  - `test_get_settings_returns_what_the_port_reads`: 200, body equals the fake's `SettingsOut` dump.
  - `test_put_sends_the_edits_to_the_port`: `PUT /settings` with the fake's body minus `operator`, `portal_origin`, `in_effect` → 200, the port got the same `version` and `agents.web_lookups`.
  - `test_put_that_names_a_read_only_key_is_a_400`, parametrized over `dsn`, `operator`, `portal_origin`, `colour`: 400, `detail` names the key, and the port got nothing.
  - `test_a_conflict_is_a_409_with_its_text`: the fake's `save` raises `SettingsConflict()` → 409, `detail == "meridian.toml changed since you opened the page"`.
  - `test_a_refusal_is_a_400_with_its_message`: the fake raises `SettingsRefused("[agents] research_skip: one of ask, rule, assisted is required")` → 400 with that `detail`.
  - `test_no_port_is_a_404`: `settings=None` → `GET /settings` is 404 with `detail == "Settings are not available in this process"`.
  - In `test_documents.py::test_the_paths`: add `"/settings"` to the set.

- [ ] **Step 2: Run them to verify they fail**

Run: `cd apps/meridian-api && uv run pytest tests/test_settings_api.py -q`
Expected: FAIL (import error: no module `meridian.adapters.api.settings`)

- [ ] **Step 3: Implement `settings.py` and wire it**

The router always mounts when `deps` is given (`make_app` includes `settings_router(deps.settings)`), so the OpenAPI document holds both routes. The extra-key check: `if edits.model_extra: raise SettingsRefused(...)` before the port is called; the message for `dsn`/`operator`/`portal_origin` is `"<key> is changed only in meridian.toml"`, for another key `"unknown setting <key>"`. Error responses use `ErrorOut` (`responses={400: …, 404: …, 409: …}`), as `documents.py` does with `_ERRORS`. The two exception handlers go in `make_app` next to `install_error_handlers(app)`.

- [ ] **Step 4: Regenerate the OpenAPI document and the web types**

Run: `cd apps/meridian-api && uv run python -m meridian.adapters.api.openapi_dump > ../meridian-web/openapi.json && cd ../meridian-web && pnpm gen:api`
Expected: `openapi.json` and `api.d.ts` have `/settings`.

- [ ] **Step 5: Run the tests to verify they pass**

Run: `cd apps/meridian-api && uv run pytest tests/test_settings_api.py tests/test_documents.py -q`
Expected: PASS (`test_documents.py` needs `MERIDIAN_TEST_DSN`; the OpenAPI drift test in it compares `openapi.json` with a fresh dump)

- [ ] **Step 6: Commit**

```bash
git add apps/meridian-api/src/meridian/adapters/api/settings.py apps/meridian-api/src/meridian/adapters/api/documents.py apps/meridian-api/src/meridian/adapters/api/app.py apps/meridian-api/tests/test_settings_api.py apps/meridian-api/tests/test_documents.py apps/meridian-web/openapi.json apps/meridian-web/src/lib/generated/api.d.ts
git commit -m "feat(api): GET and PUT /settings over a settings port"
```

---

### Task 2: Read the settings from the file (`meridian-cli`)

**Files:**
- Modify: `apps/meridian-cli/pyproject.toml` (add `"tomlkit>=0.13"`), `uv.lock`
- Modify: `apps/meridian-cli/src/meridian/adapters/cli/config.py` (split the reader)
- Create: `apps/meridian-cli/src/meridian/adapters/cli/settings.py`
- Test: `apps/meridian-cli/tests/test_settings_file.py`

**Interfaces:**
- Consumes: Task 1's models from `meridian.adapters.api.settings`.
- Produces, in `config.py`: `def parse_config(text: str, where: str) -> MeridianConfig` (`where` is the path shown in the two file errors, `"…is not valid TOML"`); `load_config(path)` reads the file (its `cannot read` error stays) and calls `parse_config`. No behaviour change of `load_config`.
- Produces, in `settings.py`:
  - `Apply = Callable[[MeridianConfig], None]`
  - `class SettingsFile` (implements `SettingsPort`): `__init__(self, path: Path, apply: Apply)`; `async def read(self) -> SettingsOut`; `async def save(self, edits: SettingsIn) -> SettingsOut` (Task 3).
  - `def version_of(data: bytes) -> str` (SHA-256 hex).

- [ ] **Step 1: Write the failing tests.** A fixture writes a `meridian.toml` in `tmp_path` with comments, two profiles (`sonnet`, `opus`), `[agents]` with `web_lookups = false` and `tool_calls = 100`, `[agents.types.reviewer]` with `profile = "opus"` and `time_cap_seconds = 900`, `[agents.verbs]` with `default = "sonnet"` and `research = "sonnet"`, `[agents.verbs.describe]` with `tool_calls = 150`, one `[[sources]]` (a `tmp_path` folder with `.git`), `scratch_dir` and `dsn = "postgresql://u:secret-pw@h/db_test"`.
  - `test_read_holds_no_dsn`: `json.dumps(out.model_dump())` contains neither `"dsn"` nor `"secret-pw"`.
  - `test_read_shows_operator_and_portal_origin`: equal to the file's values (`portal_origin` default `http://localhost:3000` when absent).
  - `test_read_gives_each_layer_its_own_values`: `out.shared_limits.tool_calls == 100`, `out.shared_limits.time_cap_seconds is None`; `out.types["reviewer"].profile == "opus"`, `out.types["reviewer"].limits.time_cap_seconds == 900`; `out.types["drafter"].profile is None`; `out.verbs["research"].profile == "sonnet"`; `out.verbs["describe"].limits.tool_calls == 150`; `out.verbs["review"].profile is None`; `out.verbs["default"].limits is None`; `out.verbs["rate"].limits is None`.
  - `test_read_shows_what_is_in_effect_and_from_where`: `out.in_effect["review"].profile == InEffect(value="opus", source="type reviewer")`; `out.in_effect["draft"].profile == InEffect(value="sonnet", source="default")`; `out.in_effect["research"].profile.source == "verb"`; `out.in_effect["describe"].limits["tool_calls"] == InEffect(value="150", source="verb")`; `out.in_effect["review"].limits["time_cap_seconds"] == InEffect(value="900", source="type reviewer")`; `out.in_effect["draft"].limits["tool_calls"] == InEffect(value="100", source="[agents]")`; a key no layer sets has `source == "shipped"`, and a `None` effective limit reads `"no limit"`.
  - `test_read_keeps_the_file_strings_of_paths`: `out.scratch_dir` is the file's string unchanged (write it with `~` in a case where `~` resolves outside any repo, or compare to the literal string written); a source's `path` likewise.
  - `test_the_version_is_the_hash_of_the_bytes`: `out.version == hashlib.sha256(path.read_bytes()).hexdigest()`.
  - In `test_config.py`: `test_parse_config_reads_text_as_load_config_reads_the_file`: `parse_config(text, "x") == load_config(path)` for the example text.

- [ ] **Step 2: Run them to verify they fail**

Run: `cd apps/meridian-cli && uv run pytest tests/test_settings_file.py tests/test_config.py -q`
Expected: FAIL (no `parse_config`, no `settings` module)

- [ ] **Step 3: Implement.** `uv add --package meridian-cli "tomlkit>=0.13"` from the repo root. `read` reads the bytes, parses them with `tomlkit` for the file's own values (`doc.unwrap()`) and with `parse_config` for the values in effect. Source of a limit, per verb and key: the verb's table has the key → `"verb"`; else its type's table → `"type <type>"`; else `[agents]` → `"[agents]"`; else `"shipped"`. Source of a profile: the verb's own entry (a string, or a table's `profile`) → `"verb"`; else its type's `profile` → `"type <type>"`; else `"default"`. The value of a profile in effect is `cfg.verbs.get(verb, cfg.verbs["default"])`; of a limit, the field of `cfg.limits[verb]`. A `ConfigError` on read (the file is bad now) becomes `SettingsRefused(str(error))`.

- [ ] **Step 4: Run the tests to verify they pass** — same command, expected PASS.

- [ ] **Step 5: Commit**

```bash
git add apps/meridian-cli/pyproject.toml uv.lock apps/meridian-cli/src/meridian/adapters/cli/config.py apps/meridian-cli/src/meridian/adapters/cli/settings.py apps/meridian-cli/tests/test_settings_file.py apps/meridian-cli/tests/test_config.py
git commit -m "feat(cli): read meridian.toml as settings, with each value in effect and its source"
```

---

### Task 3: Save the settings to the file (`meridian-cli`)

**Files:**
- Modify: `apps/meridian-cli/src/meridian/adapters/cli/settings.py`
- Test: `apps/meridian-cli/tests/test_settings_file.py`

**Interfaces:**
- Consumes: Task 2's `SettingsFile`, `version_of`, `parse_config`; Task 1's `SettingsConflict`, `SettingsRefused`.
- Produces: `SettingsFile.save(edits) -> SettingsOut`. Order, under the lock: read bytes → `version_of(bytes) != edits.version` → `SettingsConflict` → apply the edits to the `tomlkit` document → `parse_config(new_text, str(path))` (`ConfigError` → `SettingsRefused`) → if `new_text == old_text` return `read()` without a write or an apply → atomic write → `apply(config)` → return `read()`.

Writer rules (each touches the file only when the new value differs from the file's own value):
- Switches: compare with the value in effect (`cfg`); a difference sets the key in `[agents]` (create `[agents]` if absent).
- Limits of a layer: `null` deletes the key; an integer or `"none"` sets it.
- A verb: a profile only and the file has a string or nothing → the string form `verb = "name"`; a limit set, or the file has a table → the table form (a string entry becomes a table with `profile` = that string). A table left with no key is removed; an entry with no profile and no limit is removed.
- A type: always a table; a table left with no key is removed.
- Profiles: by name; a removed one is deleted, a new one added, a changed field set (`effort` / `api_key_file` `null` deletes the key).
- Sources: when the list differs from the file's list, the whole `[[sources]]` array is replaced (`ref` is written only when it is not `"main"`).
- `scratch_dir`: a top-level string.

- [ ] **Step 1: Write the failing tests** (the fixture of Task 2; `apply` is a recorder list):
  - `test_a_save_with_no_edit_leaves_the_bytes_and_applies_nothing`: `save(SettingsIn(**read().model_dump(exclude={"operator", "portal_origin", "in_effect"})))` → file bytes equal, recorder empty.
  - `test_a_save_keeps_every_comment_and_the_layout`: turn `web_lookups` on → the new text, with the `web_lookups` line removed from both, equals the old text with that line removed; the recorder got one config with `web_lookups is True`.
  - `test_a_limit_takes_three_states`: `shared_limits.tool_calls = "none"` writes `tool_calls = "none"`; `= None` removes the line; `= 7` writes `tool_calls = 7`.
  - `test_a_string_verb_with_a_limit_becomes_a_table`: `verbs["research"].limits.tool_calls = 40` → `parse_config` of the new file gives `cfg.verbs["research"] == "sonnet"` and `cfg.limits["research"].tool_calls == 40`, and the text has `[agents.verbs.research]`.
  - `test_an_invalid_value_is_refused_and_the_file_stays`, parametrized: `research_skip` bypassing the model (`SettingsIn.model_construct`) to `"assist"`, a `tool_calls` of `-1`, a verb naming profile `"nope"`, removing profile `opus` that type `reviewer` names, a source path with no `.git` → `SettingsRefused` whose message is the reader's (`match` on `research_skip`, `positive integer`, `unknown profile`, `unknown profile`, `not the top of a Git repository`), file bytes unchanged, recorder empty.
  - `test_a_hand_edit_since_the_read_is_a_conflict`: read, then append `# hand edit\n` to the file, then save an edit → `SettingsConflict`, the file still ends with `# hand edit\n`.
  - `test_a_save_keeps_the_file_mode`, parametrized `0o600`, `0o644`: after a save `stat.S_IMODE(path.stat().st_mode)` is the same.
  - `test_a_save_through_a_symlink_keeps_the_link`: `link -> real.toml`; a save via `SettingsFile(link, …)` → `link.is_symlink()` and `real.toml` has the new value.
  - `test_profiles_and_sources_are_added_and_removed`: add profile `haiku` (backend `claude`, model `m`, effort `low`), remove source → reader loads it, the new profile is in `cfg.profiles`, `cfg.sources == {}`.
  - `test_the_returned_settings_have_the_new_version`: `out.version == version_of(path.read_bytes())`.

- [ ] **Step 2: Run them to verify they fail**

Run: `cd apps/meridian-cli && uv run pytest tests/test_settings_file.py -q`
Expected: FAIL (`save` not implemented)

- [ ] **Step 3: Implement `save` and the writer** with the rules above. Atomic write: `path.resolve()`, `tempfile.mkstemp(dir=real.parent)`, write and `fsync`, `shutil.copymode(real, tmp)`, `os.replace(tmp, real)`; remove the temp file on an error.

- [ ] **Step 4: Run the tests to verify they pass** — same command, expected PASS.

- [ ] **Step 5: Commit**

```bash
git add apps/meridian-cli/src/meridian/adapters/cli/settings.py apps/meridian-cli/tests/test_settings_file.py
git commit -m "feat(cli): save settings to meridian.toml with tomlkit: checked, atomic, comments kept"
```

---

### Task 4: The live swap on save (`serve.py`)

**Files:**
- Modify: `apps/meridian-cli/src/meridian/adapters/cli/serve.py`, `apps/meridian-cli/src/meridian/adapters/cli/__init__.py` (`_serve` passes the config path)
- Test: `apps/meridian-cli/tests/test_serve.py`; `packages/meridian-core/tests/integration/test_research_prd.py`

**Interfaces:**
- Consumes: Task 2/3's `SettingsFile(path, apply)`; `RunCoordinator.swap(runner, close)`; `Close` from `meridian.application.assistants.coordinator`.
- Produces, in `serve.py`:
  - `MakeEngine = Callable[[EngineSettings], AgentEngine]` with an `aclose` (`TradewindEngine` is the default).
  - `def build_runner(config: MeridianConfig, service: AuthoringService, declaration: Declaration, sweep: DecisionSweep, make_engine: MakeEngine = TradewindEngine) -> tuple[DraftRunner, Close]` — `config.scratch_dir.mkdir(parents=True, exist_ok=True)`, the engine, the runner with every argument `prepare` passes today; returns `(runner, engine.aclose)`.
  - `prepare(..., config_path: Path | None = None, make_engine: MakeEngine = TradewindEngine)`: uses `build_runner`; when `config_path` is given, `AppDeps.settings = SettingsFile(config_path, apply)` where `apply(cfg)` calls `coordinator.swap(*build_runner(cfg, service, declaration, sweep, make_engine))`.
  - `serve(config, host, port, config_path: Path | None = None)` and `_serve(..., config_path=None)` pass it on; `cli._serve` passes `args.config or DEFAULT_CONFIG_PATH`.

- [ ] **Step 1: Write the failing tests**
  - In `test_serve.py` (needs `MERIDIAN_TEST_DSN`, as its neighbours): `test_a_settings_save_swaps_in_a_runner_with_the_new_values` — write a config file in `tmp_path` (profiles `sonnet` and `opus`, both claude; `[agents.verbs] default = "sonnet"`; `research_skip = "ask"`), `prepare(load_config(path), stack, …, config_path=path, make_engine=recorder)` where `recorder` returns a fake engine with an `aclose` that records its call; `PUT /settings` through `httpx.ASGITransport(make_app(deps))` with `agents.research_skip = "rule"` and `verbs["draft"].profile = "opus"` → 200; then `async with deps.coordinator.use() as runner: assert runner.research_skip == "rule"`; the recorder made 2 engines, and the second one's `EngineSettings.verbs["draft"] == "opus"` (a new session of `draft` uses the new profile); the first engine's `aclose` was called (nothing used the old runner).
  - In `test_serve.py`: `test_shutdown_after_a_swap_closes_both_engines` — after the save above, closing the stack calls `aclose` of both engines once each.
  - In `test_research_prd.py`, with the file's existing fake and `runner(...)` helper: `test_a_swap_to_web_off_gives_later_research_no_web` — a research run started on a `web=True` runner keeps its web subjects (`fake.webs` has a non-`None` scope for it); after `coordinator.swap(runner(service, fake, web=False), close)` the research of a new PRD has every `fake.webs` entry `None`.

- [ ] **Step 2: Run them to verify they fail**

Run: `cd apps/meridian-cli && uv run pytest tests/test_serve.py -q -k "settings or swap"` and `cd packages/meridian-core && uv run pytest tests/integration/test_research_prd.py -q -k web_off`
Expected: FAIL (`prepare` has no `config_path`; the core test may pass at once — if it does, it pins behaviour #137 already gives; keep it)

- [ ] **Step 3: Implement** `build_runner`, the `prepare` and `serve` parameters, and the CLI path.

- [ ] **Step 4: Run the tests to verify they pass** — same commands, expected PASS, and `uv run pytest tests/test_serve.py -q` all green.

- [ ] **Step 5: Commit**

```bash
git add apps/meridian-cli/src/meridian/adapters/cli/serve.py apps/meridian-cli/src/meridian/adapters/cli/__init__.py apps/meridian-cli/tests/test_serve.py packages/meridian-core/tests/integration/test_research_prd.py
git commit -m "feat(serve): a settings save builds a new runner and swaps it in"
```

---

### Task 5: The Settings page, the Nav item, the docs

**Files:**
- Create: `apps/meridian-web/src/lib/settings.ts`, `apps/meridian-web/src/lib/settings.test.ts`, `apps/meridian-web/src/app/settings/page.tsx`
- Modify: `apps/meridian-web/src/app/Nav.tsx` (a `["/settings", "Settings"]` part, last), `apps/meridian-web/src/lib/generated/client.ts` only if a helper is needed (prefer `createApi().GET("/settings")` in the page)
- Modify: `docs/RUNBOOK.md` (a "Settings page" section), `CHANGELOG.md` (unreleased entry; also the research-skip limits of commit 8fc9514), `docs/components/run-coordinator.md` (the settings save is the caller of `swap`)

**Interfaces:**
- Consumes: the generated types `components["schemas"]["SettingsOut"]`, `SettingsIn`, `InEffect`, `LimitsBody`.
- Produces, in `settings.ts`:
  - `type Limit = number | "none" | null`
  - `function parseLimit(text: string): Limit | "invalid"` — `""` → `null`; `"none"` → `"none"`; `/^-?\d+$/` → the number; else `"invalid"`.
  - `function limitText(value: Limit | undefined): string` — `null`/`undefined` → `""`, else `String(value)`.
  - `function inEffectNote(e: InEffect): string` — `` `in effect: ${e.value} (from ${e.source})` ``.
  - `function toRequest(s: SettingsOut): SettingsIn` — the body without `operator`, `portal_origin`, `in_effect`.
  - `const SAVED = "Saved. New runs use these settings; runs in progress keep the settings they started with."` and `const READ_ONLY_NOTE = "Change these in meridian.toml, then restart meridian serve."`

- [ ] **Step 1: Write the failing tests** in `settings.test.ts`:
  - `parseLimit`: `""` → `null`, `"none"` → `"none"`, `"300"` → `300`, `"-1"` → `-1`, `"abc"` → `"invalid"`, `"1.5"` → `"invalid"`.
  - `limitText(null) === ""`, `limitText("none") === "none"`, `limitText(40) === "40"`.
  - `inEffectNote({ value: "opus", source: "type reviewer" }) === "in effect: opus (from type reviewer)"`.
  - `toRequest(sample)` has no key `operator`, `portal_origin` or `in_effect`, and keeps `version`.
  - `SAVED` and `READ_ONLY_NOTE` equal the Global Constraints texts.

- [ ] **Step 2: Run them to verify they fail**

Run: `cd apps/meridian-web && pnpm test src/lib/settings.test.ts`
Expected: FAIL (no module)

- [ ] **Step 3: Implement `settings.ts`, the page and the Nav item.** The page (`"use client"`) loads `GET /settings` on mount, keeps the `SettingsOut` in state, and has the sections of the spec: Agents (checkboxes for the passes, `web_lookups`, `delete_transcripts`; a select for `research_skip`), Shared limits, Profiles (rows; add, remove), Types (profile select with an empty "not set" choice; limits), Verbs (profile select; limits for a verb whose `limits` is not `null`; each row with its `inEffectNote` under it), Sources (rows; add, remove), Folders (`scratch_dir`), Read-only (`operator`, `portal_origin`, `READ_ONLY_NOTE`). A limit field is a text input with placeholder `not set`; a field whose `parseLimit` is `"invalid"` gets `aria-invalid` and turns Save off. Save sends `PUT /settings` with `toRequest(state)`; on 200 it keeps the returned settings and shows `SAVED` (`role="status"`); on an error it shows `errorDetail(error)` (`role="alert"`).

- [ ] **Step 4: Run the tests to verify they pass**

Run: `cd apps/meridian-web && pnpm test && pnpm typecheck && pnpm lint`
Expected: PASS

Ruling (spec "The page renders … (vitest)"): this package's vitest runs in `node` and tests only `src/lib` (vitest.config.ts, DEC-0009 rule 2), so vitest pins the page's logic in `settings.ts`; the rendered page is checked in the live check after the final review.

- [ ] **Step 5: Write the docs.** RUNBOOK: where the page is, what it edits, the read-only fields, the 409 and the 400, "runs in progress keep their settings". CHANGELOG: the Settings page; the `research-skip` verb limits in the example config (300 s, 40 tool calls, 200,000 read characters). `run-coordinator.md`: the settings save calls `swap`.

- [ ] **Step 6: Run the gate and commit**

```bash
env -u MERIDIAN_TEST_DSN scripts/check.sh > "$SCRATCH/gate.log" 2>&1 && uvx pre-commit run --all-files > "$SCRATCH/precommit.log" 2>&1 && git add apps/meridian-web/src/lib/settings.ts apps/meridian-web/src/lib/settings.test.ts apps/meridian-web/src/app/settings/page.tsx apps/meridian-web/src/app/Nav.tsx docs/RUNBOOK.md CHANGELOG.md docs/components/run-coordinator.md && git commit -m "feat(web): the Settings page"
```

---

## Known issues (recorded, not designed for)

- A file in the older `[models]` form: a save that edits profiles adds `[agents.profiles]`, and the reader refuses it (`[agents.profiles] replaces [models]; keep one`). The owner's file uses `[agents.profiles]`.
- A save whose build of the new runner fails after the write (very unlikely: the reader passed): the file has the new values and the service the old ones until a restart. The answer is a 500 with the log.
- Comments inside `[[sources]]` are lost when the source list changes (the array is rewritten).
