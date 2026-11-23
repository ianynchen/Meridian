# Agent Profiles (web lookups slice 2) Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** The owner chooses in `meridian.toml` which profile (backend and model) each verb uses, on every backend that Tradewind connects to, to mix and match.

**Architecture:**
- `meridian.toml` gets `[agents.profiles.<name>]` (backend, model, optional `api_key_file`) and `[agents.verbs]` (verb → profile, with `default`). A file that has only `[models]` keeps working as one Claude profile.
- `EngineSettings` carries the profiles and the verb table. `TradewindEngine` builds one Tradewind profile for each, and opens each session on the profile of the run's verb.
- The runner passes `run.verb` to `open_session`. The engine also answers `capabilities(verb)` for slice 3.

**Tech Stack:** Python 3.12+, Tradewind `v0.16.0` (git tag), the existing fake engines and the `_test` DB tests.

**Spec:** `docs/components/web-lookups.md` §0 (owner decisions 15, 16, 18, 19, 20), slice 2.

## Global Constraints

- GUIDELINES.md binds (§7 for the config shape). No migration in this slice.
- Backends: `claude`, `codex`, `langchain`, `cursor` (Tradewind's `BackendName`).
- Each profile's one model is Tradewind tier `standard` (Tradewind requires the same tier names in every profile).
- Backend options, whatever the file says: Claude `{"isolated": True}` (as today); Codex `{"sandbox": "read-only"}` (owner decision 20); LangChain and Cursor `{}`.
- Verb keys allowed in `[agents.verbs]`: `default`, `draft`, `revise`, `review`, `extract`, `detail`, `describe`, `options`, `design`, `design-details`, `low-level-design`, `decisions`, `lookup`. An unknown verb, or a verb that names an unknown profile, is a `ConfigError` at start.
- Cursor only for `draft`, `extract`, `detail` (owner decision 19): if the profile that any other verb resolves to (its own entry, else `default`) is a Cursor profile, that is a `ConfigError` that names the verb and the profile.
- Keys (owner decision 18): `api_key_file` is a path (`~` expanded), read once at start, stripped; missing, unreadable or empty → `ConfigError` that names the profile and the path, never the key. A profile with a key gets Tradewind `ApiKeyAuth`; one without gets `SubscriptionAuth`. For `claude` and `codex` with a key, the engine also sets the process environment variable the engine reads: `ANTHROPIC_API_KEY` (claude), `OPENAI_API_KEY` (codex). Two profiles of the same one of those backends with different keys → `ConfigError` (one process environment).
- A key never appears in a `repr`, a log line or an error message (`field(repr=False)`).
- `[models]` only → one profile `default` = `claude` with `[models].standard`, verbs `{"default": "default"}`. Both `[models]` and `[agents.profiles]` → `ConfigError` ("[agents.profiles] replaces [models]; keep one"). Neither → `ConfigError`.
- `[agents.profiles]` with no `[agents.verbs]` and exactly one profile → that profile is `default`; with more than one profile, `[agents.verbs].default` is required.
- Live tests and evals stay out of CI. Implementers never run them.
- Gate: `bash scripts/check.sh > log 2>&1 && git commit …` — never `;`, never a pipe on the gate.

## Review Focus

- An owner's existing `meridian.toml` with only `[models]` must start and behave exactly as today (Task 2 test: the legacy file gives the one Claude profile, and the engine config equals today's).
- A typo in a verb name (`reveiw = "codex"`) must fail at start, not silently use `default` (Task 2).
- `default = "cursor-fast"` with no other entries must fail at start, naming a tool-using verb (Task 2).
- A Codex profile whose file says nothing about the sandbox must still run read-only (Task 1: the built Tradewind profile has `sandbox = "read-only"`).
- An `api_key_file` error must not print the key, and `repr(config)` must not hold it (Task 2).

---

### Task 1: The engine — profiles, the verb's profile, capabilities

**Files:**
- Modify: `packages/meridian-core/pyproject.toml` and the root `pyproject.toml` (Tradewind tag `v0.14.0` → `v0.16.0`), `uv.lock` (only the tradewind lines; if `uv lock` changes anything else, restore and edit by hand; confirm with `uv lock --check`)
- Modify: `packages/meridian-core/src/meridian/application/assistants/engine.py`
- Modify: `packages/meridian-core/src/meridian/application/assistants/tradewind_engine.py`
- Modify: `packages/meridian-core/src/meridian/application/assistants/runner.py` (`_attempts`: the `open_session` call)
- Modify (callers of `EngineSettings(models=…)`): `apps/meridian-cli/src/meridian/adapters/cli/serve.py` (for now: `profiles={"default": AgentProfile("claude", config.models["standard"])}`; Task 2 replaces it), `packages/meridian-core/evals/common.py`, `packages/meridian-core/tests/live/conftest.py`
- Modify (fakes): `apps/meridian-api/tests/conftest.py` `FakeEngine`, `packages/meridian-core/tests/integration/test_draft_runner.py` `FakeEngine` — accept `verb`, record it, and answer `capabilities`
- Test: `packages/meridian-core/tests/unit/test_tradewind_engine.py`, `packages/meridian-core/tests/integration/test_draft_runner.py`

**Interfaces:**
- Produces in `engine.py`:
  - `DEFAULT_PROFILE = "default"`
  - `@dataclass(frozen=True) class AgentProfile: backend: str; model: str; api_key: str | None = field(default=None, repr=False)`
  - `@dataclass(frozen=True) class EngineSettings: scratch_dir: Path; profiles: dict[str, AgentProfile]; verbs: dict[str, str] = field(default_factory=lambda: {"default": DEFAULT_PROFILE})` — replaces `models`; `verbs` always holds `default`
  - `def profile_for(self, verb: str | None) -> str` on `EngineSettings`: `verbs.get(verb, verbs["default"])`
  - `@dataclass(frozen=True) class EngineCapabilities: web_search: str | None; fetch_url: str | None` (`"gated"`, `"observed"` or `None`)
  - `AgentEngine.open_session(..., verb: str | None = None)` and `AgentEngine.capabilities(verb: str) -> EngineCapabilities`
- `TradewindEngine`: `build_config(settings)` builds one Tradewind `Profile` per entry (names kept), `default_profile=settings.profile_for(None)`; `open_session` sets `SessionOptions.profile=settings.profile_for(verb)`; `capabilities(verb)` maps `Tradewind.capabilities(profile)`; `__init__` sets the key environment variables (Global Constraints).

- [ ] **Step 1: failing tests** in `test_tradewind_engine.py`:
  - `build_config` with `{"default": AgentProfile("claude", "m")}` equals today's profile (backend claude, `SubscriptionAuth`, tier `standard` → `m`, `{"isolated": True}`), under the name `default`;
  - a `codex` profile → `backend_options == {"sandbox": "read-only"}`; `langchain` with key `"k"` → `ApiKeyAuth` whose secret is `"k"`, `backend_options == {}`; `cursor` → `{}`;
  - `open_session(verb="review")` with `verbs={"default": "a", "review": "b"}` gives `SessionOptions.profile == "b"`; `verb=None` and `verb="draft"` give `"a"`;
  - `capabilities("lookup")` on a claude profile → `EngineCapabilities("gated", "gated")`; on cursor → `(None, None)`;
  - a codex profile with key `"k"`: after `TradewindEngine(settings)`, `os.environ["OPENAI_API_KEY"] == "k"` (use `monkeypatch.delenv(..., raising=False)` first); a subscription profile sets nothing;
  - `"k" not in repr(AgentProfile("langchain", "m", "k"))`.
  In `test_draft_runner.py`: one run of verb `review` → the fake recorded `verb == "review"`.
- [ ] **Step 2:** run them; they fail. **Step 3:** implement; bump the Tradewind tag. **Step 4:** `uv run pytest packages/meridian-core/tests/unit packages/meridian-core/tests/integration apps -q` (with `MERIDIAN_TEST_DSN` for the `_test` DB); PASS. **Step 5:** commit after the gate (`feat(engine): a Tradewind profile for each agent profile; the verb picks it`).

### Task 2: `meridian.toml` — the profile and verb tables

**Files:**
- Modify: `apps/meridian-cli/src/meridian/adapters/cli/config.py` (`MeridianConfig.models` → `profiles: dict[str, AgentProfile]` and `verbs: dict[str, str]`; the parser)
- Modify: `apps/meridian-cli/src/meridian/adapters/cli/serve.py` (`EngineSettings(scratch_dir=…, profiles=config.profiles, verbs=config.verbs)`)
- Test: `apps/meridian-cli/tests/test_config.py`, `apps/meridian-cli/tests/test_serve.py`

**Interfaces:**
- Consumes: `AgentProfile`, `DEFAULT_PROFILE`, `EngineSettings` (Task 1).
- Produces: `RUN_VERBS: frozenset[str]` in `config.py` (the verb keys of Global Constraints except `default`); `TOOL_FREE_VERBS = frozenset({"draft", "extract", "detail"})`.

- [ ] **Step 1: failing tests** in `test_config.py`, one per rule of Global Constraints:
  - the legacy `GOOD` file → `profiles == {"default": AgentProfile("claude", "claude-sonnet-5-5")}`, `verbs == {"default": "default"}`;
  - two profiles (`sonnet` claude, `codex` codex) and `verbs` `default = "sonnet"`, `review = "codex"` → read as written;
  - one profile, no `[agents.verbs]` → `verbs == {"default": "<that name>"}`;
  - errors (`pytest.raises(ConfigError, match=…)`): both `[models]` and `[agents.profiles]`; neither; unknown backend `"gemini"`; missing `model`; unknown verb `reveiw`; a verb naming an unknown profile; two profiles and no `default`; `default` = a cursor profile (message names a tool-using verb and the profile); `review` = a cursor profile;
  - cursor allowed: `default = "sonnet"`, `draft = "cur"`, `extract = "cur"`, `detail = "cur"` → loads;
  - `api_key_file`: a file holding `"k\n"` → `api_key == "k"`, `~` expanded; a missing file and an empty file → `ConfigError` naming the profile; `"k" not in repr(config)`;
  - two `codex` profiles with different keys → `ConfigError`; the same key file twice → loads.
  In `test_serve.py`: update the `models=` uses to the new fields.
- [ ] **Step 2:** run them; they fail. **Step 3:** implement (the cursor check walks `RUN_VERBS` and resolves each verb with `verbs.get(v, verbs["default"])`). **Step 4:** `uv run pytest apps/meridian-cli -q`; PASS. **Step 5:** commit after the gate (`feat(config): agent profiles and a profile for each verb`).

### Task 3: Evals per profile, and docs

**Files:**
- Modify: `packages/meridian-core/evals/common.py` (`MERIDIAN_EVAL_BACKEND`, default `claude`, with `MERIDIAN_EVAL_MODEL`; the engine built with that one profile), `packages/meridian-core/evals/README.md`
- Modify: `docs/RUNBOOK.md` (the `meridian.toml` example: `[agents.profiles]` and `[agents.verbs]` with a Claude and a Codex profile, `api_key_file`, the Cursor rule, Codex always read-only; `[models]` still read), `docs/components/web-lookups.md` (status line: slice 2 implemented)

- [ ] **Step 1:** the eval change, then the docs. **Step 2:** `bash scripts/check.sh`; all pass. **Step 3:** commit after the gate (`docs(agents): profiles per verb; evals per backend`).
