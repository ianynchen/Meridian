# One Settings Object for the Runner: Implementation Plan (MERIDIAN-215)

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development to
> implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** The 11 switches and limits of `DraftRunner` are one frozen dataclass `RunnerSettings`, so
a new switch is one field.

**Architecture:** `RunnerSettings` is in a new module `assistants/settings.py`. `DraftRunner` and the
run classes that it makes take the object and read its fields. `serve.build_runner` makes it from
the configuration in one place. The old keyword parameters go away: there is one way to construct.

**Tech Stack:** Python 3.13, dataclasses, pytest, mypy strict.

**Spec:** `docs/superpowers/specs/2026-12-17-authoring-split-design.md`, "Part 4" and "Proof" 6.

## Global Constraints

- The defaults are the defaults of today: `web_lookups=False`, `source_refs={}`,
  `prompt_chars=DEFAULT_PROMPT_CHARS`, `read_chars=DEFAULT_READ_CHARS`, `limits={}`,
  `consistency_pass=True`, `rating_pass=False`, `explain_pass=False`, `completeness_pass=False`,
  `owner_brief_pass=False`, `research_skip="ask"`.
- No change of behaviour, of a route, a response, a message, a prompt or the database. The
  configuration file and the settings page do not change.
- `service`, `declaration`, `engine`, `sources`, `sweep` and `systems_text` stay parameters of
  `DraftRunner`.
- In tests, evals and live tests only constructions change. No assertion changes.
- The default test run skips `tests/live` and `evals`: search them too, and check that they still
  import and collect (`pytest --collect-only`).
- `mypy --strict` and `ruff` are clean. Do not run `ruff format .` at the repository root.
- Versions and the CHANGELOG: the controller sets them before the PR. Do not change them.

## Review Focus

1. A construction that gave `limits=None` or `source_refs=None`: the field has no `None`. The
   caller leaves the field out. Task 1's default test and mypy cover it.
2. A test that reads a private field of the runner (`runner._limits`, `runner._web_lookups`):
   it reads `runner.settings.<field>`. Search for `runner\._` in tests.
3. A settings save in the portal builds a new runner (`build_runner`): a saved value must reach the
   new runner. The present tests of the settings save cover it; they must pass with no change of an
   assertion.
4. `RunCoordinator` reads `runner.research_skip`: the property stays.
5. A mutable default: `source_refs` and `limits` use `field(default_factory=dict)`; the object is
   frozen.

---

### Task 1: `RunnerSettings`, and every construction

**Files:**
- Create: `packages/meridian-core/src/meridian/application/assistants/settings.py`
- Modify: `packages/meridian-core/src/meridian/application/assistants/runner.py` (the constructor,
  lines 275 to 353, and each use of `self._limits`, `self._read_chars`, `self._source_refs`,
  `self._web_lookups`, `self._research_skip`, `self._consistency_pass`)
- Modify in the same package: `review.py` (`_ReviewRuns.__init__` and the four `runner._*_pass`
  reads of the tasks), `revise.py` (`_ReviseRuns`), `sessions.py` (`_Sessions`), `passes.py`
  (`_Passes`), `research_run.py`, `research_check.py`, `system_review.py`
- Modify: `apps/meridian-cli/src/meridian/adapters/cli/serve.py` (`build_runner`)
- Modify: each construction of `DraftRunner` with one of the 11 keywords: `packages/meridian-core/
  tests/integration` (28 files), `tests/unit` (1), `tests/live` (10), `evals` (3),
  `apps/meridian-api/tests` (3), and any other that a search finds
- Create: `packages/meridian-core/tests/unit/test_runner_settings.py`
- Modify: `docs/ARCHITECTURE.md` (the section of the assistants: one paragraph on the settings object)

**Interfaces:**
- Produces:

  ```python
  # assistants/settings.py
  @dataclass(frozen=True)
  class RunnerSettings:
      """The switches and limits of the runs."""
      web_lookups: bool = False
      source_refs: Mapping[str, str] = field(default_factory=dict)
      prompt_chars: int | None = DEFAULT_PROMPT_CHARS
      read_chars: int | None = DEFAULT_READ_CHARS
      limits: Mapping[str, Limits] = field(default_factory=dict)
      consistency_pass: bool = True
      rating_pass: bool = False
      explain_pass: bool = False
      completeness_pass: bool = False
      owner_brief_pass: bool = False
      research_skip: str = "ask"

  # assistants/runner.py
  class DraftRunner:
      def __init__(
          self,
          service: AuthoringService,
          declaration: Declaration,
          engine: AgentEngine,
          sources: Mapping[str, Path] | None = None,
          sweep: DecisionSweep | None = None,
          settings: RunnerSettings | None = None,   # None: RunnerSettings()
          systems_text: Callable[[], Awaitable[str]] | None = None,
      ) -> None: ...

      @property
      def settings(self) -> RunnerSettings: ...
  ```

  `DEFAULT_PROMPT_CHARS` and `DEFAULT_READ_CHARS` stay where they are defined today; if
  `settings.py` cannot import them without a cycle, move the two constants to `settings.py` and
  import them back at the old place, so no other import changes. `assistants/__init__.py` exports
  `RunnerSettings` if it exports `DraftRunner`.

- The run classes (`_Passes`, `_Sessions`, `_ReviewRuns`, `_ReviseRuns`, `_ResearchRuns`,
  `_ResearchChecks`, `_SystemReviewRuns`) take `settings: RunnerSettings` in the place of their
  separate `limits`, `prompt_chars`, `read_chars`, `web_lookups` and `*_pass` parameters, and read
  `self._settings.<field>`. No class keeps a copy of a field.

- [ ] **Step 1: Write the failing tests** in `tests/unit/test_runner_settings.py`:

  ```python
  def test_the_defaults_are_the_defaults_of_today():
      s = RunnerSettings()
      assert (s.web_lookups, s.consistency_pass, s.research_skip) == (False, True, "ask")
      assert (s.rating_pass, s.explain_pass, s.completeness_pass, s.owner_brief_pass) == (
          False, False, False, False,
      )
      assert (s.prompt_chars, s.read_chars) == (DEFAULT_PROMPT_CHARS, DEFAULT_READ_CHARS)
      assert (dict(s.source_refs), dict(s.limits)) == ({}, {})

  def test_the_settings_are_frozen():
      with pytest.raises(dataclasses.FrozenInstanceError):
          RunnerSettings().web_lookups = True  # type: ignore[misc]

  def test_the_runner_has_no_switch_or_limit_as_a_parameter():
      names = list(inspect.signature(DraftRunner.__init__).parameters)
      assert names == [
          "self", "service", "declaration", "engine", "sources", "sweep", "settings", "systems_text",
      ]

  def test_a_run_class_has_no_switch_or_limit_as_a_parameter():
      fields = {f.name for f in dataclasses.fields(RunnerSettings)}
      for cls in (_Passes, _Sessions, _ReviewRuns, _ReviseRuns, _ResearchRuns, _ResearchChecks,
                  _SystemReviewRuns):
          assert not fields & set(inspect.signature(cls.__init__).parameters), cls.__name__
  ```

- [ ] **Step 2: Run them.** Expected: FAIL (no module `settings`).

- [ ] **Step 3: Write `RunnerSettings`; change `DraftRunner` and the run classes; change
  `build_runner`.** `build_runner` makes one `RunnerSettings(...)` from the same 11 configuration
  values as today and gives it as `settings=`.

- [ ] **Step 4: Change every construction.** Example:
  `DraftRunner(s, d, e, limits=x, web_lookups=True)` becomes
  `DraftRunner(s, d, e, settings=RunnerSettings(limits=x, web_lookups=True))`. A construction that
  gave `sweep` or `sources` keeps them as they are. Search `packages` and `apps` (with `tests/live`
  and `evals`) for `DraftRunner(` and for each of the 11 names.

- [ ] **Step 5: Run the checks.** In the foreground, one pytest process at a time: the new unit
  test; `mypy` on core, CLI and API; `ruff check`; `lint-imports`; `pytest --collect-only` on
  `tests/live` and `evals`; then the core suite in parts (unit, architecture, integration in
  groups of files), the CLI suite and the API suite. Expected: all pass.

- [ ] **Step 6: Commit:** `refactor: one settings object for the runner (MERIDIAN-215)`.
