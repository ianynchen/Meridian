"""The isolated Tradewind engine (DEC-0018), driven without a network."""

import dataclasses
import re
import uuid
from collections.abc import AsyncIterator
from dataclasses import dataclass
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
from span_recorder import SpanRecorder
from test_recorded_engine import FakeStore
from tradewind.adapters.claude_backend import ClaudeBackend
from tradewind.application.engine_env import allowlisted_env
from tradewind.application.ports import TurnContext
from tradewind.domain.errors import TurnExecutionFailed
from tradewind.domain.events import Event, TurnCompleted, TurnStarted
from tradewind.domain.models import (
    ApiKeyAuth,
    BuiltinTools,
    Denial,
    SessionOptions,
    SubscriptionAuth,
    TurnResult,
    WebAccess,
)
from tradewind.domain.policy import Matcher, Rule

from meridian.application.assistants.budget import Limits
from meridian.application.assistants.engine import (
    AgentProfile,
    EngineCapabilities,
    EngineSettings,
    EngineTool,
    WebScope,
    Workspace,
)
from meridian.application.assistants.prompts import session_prompts
from meridian.application.assistants.recorded_engine import RecordedEngine
from meridian.application.assistants.run_scope import run_scope
from meridian.application.assistants.tradewind_engine import (
    TOOL_CAP,
    AllowOnly,
    DenyAll,
    TradewindEngine,
    build_config,
)
from meridian.application.assistants.workspace import git_rules

SCHEMA: dict[str, object] = {"type": "object"}
SID = str(uuid.uuid4())
#: The settings of the telemetry (`meridian-cli`); some are keys.
TELEMETRY_VARIABLES = (
    "OTEL_EXPORTER_OTLP_ENDPOINT",
    "OTEL_EXPORTER_OTLP_HEADERS",
    "MERIDIAN_OTEL_TEXT",
    "OTEL_LOGS_EXPORTER",
    "LANGFUSE_BASE_URL",
    "LANGFUSE_PUBLIC_KEY",
    "LANGFUSE_SECRET_KEY",
    "MERIDIAN_LANGFUSE_TEXT",
)


def _settings(tmp_path: Path) -> EngineSettings:
    return EngineSettings(
        scratch_dir=tmp_path / "scratch", profiles={"default": AgentProfile("claude", "claude-x")}
    )


def _result(status: str, end_reason: str, output: dict[str, object] | None) -> TurnResult:
    return TurnResult(
        turn_id="t",
        status=status,  # type: ignore[arg-type]
        end_reason=end_reason,  # type: ignore[arg-type]
        final_text=None,
        usage={"input_tokens": 1},
        cost_usd=None,
        structured_output=output,
    )


@dataclass
class _FakeSession:
    outcome: TurnResult | Exception

    async def run(self, prompt: str, *, output_schema: dict[str, object]) -> TurnResult:
        if isinstance(self.outcome, Exception):
            raise self.outcome
        return self.outcome


class _FakeTradewind:
    def __init__(self, outcome: TurnResult | Exception) -> None:
        self.outcome = outcome
        self.fail: Exception | None = None
        self.ensured: list[tuple[str, SessionOptions]] = []
        self.stored: list[Any] = []

    async def ensure(self, session_id: str, options: SessionOptions) -> _FakeSession:
        self.ensured.append((session_id, options))
        if self.fail is not None:
            raise self.fail
        return _FakeSession(self.outcome)

    async def resume(self, session_id: str, options: SessionOptions) -> _FakeSession:
        return _FakeSession(self.outcome)

    async def history(self, session_id: str) -> list[Any]:
        return self.stored


def _engine(tmp_path: Path, outcome: TurnResult | Exception) -> tuple[TradewindEngine, Any]:
    engine = TradewindEngine(_settings(tmp_path))
    fake = _FakeTradewind(outcome)
    engine._tw = fake  # type: ignore[assignment]
    return engine, fake


def test_the_profile_is_isolated_claude_on_the_subscription(tmp_path: Path) -> None:
    config = build_config(_settings(tmp_path))
    profile = config.profiles["default"]
    assert profile.backend == "claude"
    assert profile.backend_options == {"isolated": True}
    assert isinstance(profile.auth, SubscriptionAuth)
    assert profile.models["standard"].model == "claude-x"
    assert config.store is None


async def test_every_tool_call_is_denied() -> None:
    assert isinstance(await DenyAll().decide("anything", {}), Denial)


async def test_each_session_runs_in_its_own_empty_folder(tmp_path: Path) -> None:
    engine, fake = _engine(tmp_path, _result("completed", "end_turn", {"a": 1}))
    session = await engine.open_session(session_id=SID, system_prompt="sp", output_schema=SCHEMA)
    folder = tmp_path / "scratch" / SID
    (_, options) = fake.ensured[0]
    assert options.cwd == folder
    assert options.tier == "standard"
    assert options.system_prompt == "sp"
    assert folder.is_dir() and list(folder.iterdir()) == []
    await session.close()
    assert not folder.exists()


@pytest.mark.parametrize("delete", [True, False])
async def test_a_test_run_deletes_the_claude_transcript_at_close(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, delete: bool
) -> None:
    monkeypatch.setenv("CLAUDE_CONFIG_DIR", str(tmp_path / "claude"))
    engine, _ = _engine(tmp_path, _result("completed", "end_turn", {"a": 1}))
    engine._settings = dataclasses.replace(engine._settings, delete_transcripts=delete)
    session = await engine.open_session(session_id=SID, system_prompt="sp", output_schema=SCHEMA)
    folder = str((tmp_path / "scratch" / SID).resolve())
    transcripts = tmp_path / "claude" / "projects" / re.sub(r"[^A-Za-z0-9]", "-", folder)
    transcripts.mkdir(parents=True)
    (transcripts / f"{SID}.jsonl").write_text("{}")
    await session.close()
    assert transcripts.exists() is not delete


@pytest.mark.parametrize(
    ("outcome", "ok", "reason"),
    [
        (_result("completed", "end_turn", {"a": 1}), True, None),
        (_result("completed", "max_tokens", {"a": 1}), False, "max_tokens"),
        (_result("completed", "end_turn", None), False, "no structured output"),
        (TurnExecutionFailed("quota"), False, "quota"),
        (_result("interrupted", "interrupted", None), False, "interrupted"),
    ],
)
async def test_outcome_rule(
    tmp_path: Path, outcome: TurnResult | Exception, ok: bool, reason: str | None
) -> None:
    engine, _ = _engine(tmp_path, outcome)
    session = await engine.open_session(session_id=SID, system_prompt="sp", output_schema=SCHEMA)
    turn = await session.turn("go")
    assert turn.ok is ok
    if ok:
        assert turn.structured_output == {"a": 1} and turn.reason is None
    else:
        assert turn.structured_output is None
        assert turn.reason is not None and reason is not None and reason in turn.reason
    # MERIDIAN-86: only a failed turn (an API error such as a refusal) loses the session.
    assert turn.session_lost is isinstance(outcome, TurnExecutionFailed)


async def test_each_turn_with_a_result_has_its_cost(tmp_path: Path) -> None:
    for output in ({"a": 1}, None):
        result = dataclasses.replace(_result("completed", "end_turn", output), cost_usd=0.25)
        engine, _ = _engine(tmp_path, result)
        session = await engine.open_session(
            session_id=str(uuid.uuid4()), system_prompt="sp", output_schema=SCHEMA
        )
        assert (await session.turn("go")).cost_usd == 0.25


async def test_a_session_id_that_is_not_a_uuid_is_refused_and_creates_nothing(
    tmp_path: Path,
) -> None:
    engine, fake = _engine(tmp_path, _result("completed", "end_turn", {"a": 1}))
    with pytest.raises(ValueError):
        await engine.open_session(session_id="../x", system_prompt="sp", output_schema=SCHEMA)
    assert fake.ensured == []
    assert sorted(p.name for p in tmp_path.rglob("*")) == []


async def test_a_failed_ensure_leaves_no_folder_behind(tmp_path: Path) -> None:
    engine, fake = _engine(tmp_path, _result("completed", "end_turn", {"a": 1}))
    fake.fail = RuntimeError("boom")
    with pytest.raises(RuntimeError, match="boom"):
        await engine.open_session(session_id=SID, system_prompt="sp", output_schema=SCHEMA)
    assert not (tmp_path / "scratch" / SID).exists()


async def test_later_turns_reuse_the_same_tradewind_session(tmp_path: Path) -> None:
    engine, fake = _engine(tmp_path, _result("completed", "end_turn", {"a": 1}))
    session = await engine.open_session(session_id=SID, system_prompt="sp", output_schema=SCHEMA)
    await session.turn("one")
    await session.turn("two")
    assert len(fake.ensured) == 1


async def _handler(**arguments: object) -> str:
    return "ok"


_TOOL = EngineTool(
    name="list_files", description="d", input_schema={"type": "object"}, handler=_handler
)


async def test_open_session_without_tools_is_unchanged(tmp_path: Path) -> None:
    engine, fake = _engine(tmp_path, _result("completed", "end_turn", {"a": 1}))
    session = await engine.open_session(session_id=SID, system_prompt="sp", output_schema=SCHEMA)
    (_, options) = fake.ensured[0]
    assert options.tools == [] and options.permission_broker is None
    assert session.tool_limit_reached is False


async def test_open_session_with_tools_passes_them_and_an_allow_only_broker(
    tmp_path: Path,
) -> None:
    engine, fake = _engine(tmp_path, _result("completed", "end_turn", {"a": 1}))
    await engine.open_session(
        session_id=SID, system_prompt="sp", output_schema=SCHEMA, tools=[_TOOL]
    )
    (_, options) = fake.ensured[0]
    assert [(t.name, t.description, t.input_schema, t.handler) for t in options.tools] == [
        ("list_files", "d", {"type": "object"}, _handler)
    ]
    assert isinstance(options.permission_broker, AllowOnly)


async def test_allow_only_counts_and_refuses_at_the_cap() -> None:
    broker = AllowOnly({"list_files"})
    for _ in range(TOOL_CAP):
        assert await broker.decide("list_files", {}) == "allow"
    denial = await broker.decide("list_files", {})
    assert isinstance(denial, Denial)
    assert denial.reason == "tool limit reached; write your answer now"
    assert denial.terminate is False
    assert TOOL_CAP == 60


async def test_allow_only_with_no_limit_never_refuses() -> None:
    broker = AllowOnly({"list_files"}, limit=None)
    for _ in range(TOOL_CAP * 3):
        assert await broker.decide("list_files", {}) == "allow"
    assert broker.limit_reached is False


async def test_the_session_broker_takes_the_limit_of_its_verb(tmp_path: Path) -> None:
    limits = {
        "describe": Limits(tool_calls=1),
        "design": Limits(tool_calls=None),
        "draft": Limits(),
    }
    settings = EngineSettings(
        scratch_dir=tmp_path / "scratch",
        profiles={"default": AgentProfile("claude", "claude-x")},
        limits=limits,
    )
    engine = TradewindEngine(settings)
    fake = _FakeTradewind(_result("completed", "end_turn", {"a": 1}))
    engine._tw = fake  # type: ignore[assignment]
    for verb in ("describe", "design", "draft"):
        await engine.open_session(
            session_id=str(uuid.uuid4()),
            system_prompt="sp",
            output_schema=SCHEMA,
            tools=[_TOOL],
            verb=verb,
        )
    one, none, default = (o.permission_broker for _, o in fake.ensured)
    assert await one.decide("list_files", {}) == "allow"
    assert isinstance(await one.decide("list_files", {}), Denial)
    for _ in range(500):
        assert await none.decide("list_files", {}) == "allow"
    for _ in range(TOOL_CAP):
        assert await default.decide("list_files", {}) == "allow"
    assert isinstance(await default.decide("list_files", {}), Denial)


async def test_the_shipped_tool_limit_of_a_describe_run_is_150(tmp_path: Path) -> None:
    engine, fake = _engine(tmp_path, _result("completed", "end_turn", {"a": 1}))
    await engine.open_session(
        session_id=SID, system_prompt="sp", output_schema=SCHEMA, tools=[_TOOL], verb="describe"
    )
    broker = fake.ensured[0][1].permission_broker
    for _ in range(150):
        assert await broker.decide("list_files", {}) == "allow"
    assert isinstance(await broker.decide("list_files", {}), Denial)


async def test_the_broker_denies_after_its_own_limit() -> None:
    broker = AllowOnly({"read_file"}, limit=2)
    assert await broker.decide("read_file", {}) == "allow"
    assert await broker.decide("read_file", {}) == "allow"
    denial = await broker.decide("read_file", {})
    assert isinstance(denial, Denial)
    assert denial.reason == "tool limit reached; write your answer now"
    assert broker.limit_reached is True


async def test_allow_only_refuses_other_names() -> None:
    broker = AllowOnly({"list_files"})
    denial = await broker.decide("Bash", {})
    assert isinstance(denial, Denial) and denial.reason == "Meridian agents have no tools."
    assert broker.limit_reached is False


async def test_tool_limit_reached_flag(tmp_path: Path) -> None:
    engine, fake = _engine(tmp_path, _result("completed", "end_turn", {"a": 1}))
    session = await engine.open_session(
        session_id=SID, system_prompt="sp", output_schema=SCHEMA, tools=[_TOOL]
    )
    broker = fake.ensured[0][1].permission_broker
    for _ in range(TOOL_CAP):
        await broker.decide("list_files", {})
    assert session.tool_limit_reached is False
    await broker.decide("list_files", {})
    assert session.tool_limit_reached is True


def _profile_config(backend: str, key: str | None = None) -> Any:
    settings = EngineSettings(
        scratch_dir=Path("s"), profiles={"default": AgentProfile(backend, "m", key)}
    )
    return build_config(settings).profiles["default"]


def test_a_codex_profile_is_read_only() -> None:
    profile = _profile_config("codex")
    assert profile.backend == "codex" and profile.backend_options == {"sandbox": "read-only"}


def test_a_langchain_profile_carries_its_key() -> None:
    profile = _profile_config("langchain", "k")
    assert isinstance(profile.auth, ApiKeyAuth)
    assert profile.auth.api_key.get_secret_value() == "k"
    assert profile.backend_options == {}


def test_a_cursor_profile_has_no_options() -> None:
    assert _profile_config("cursor").backend_options == {}


async def test_the_verb_picks_the_profile(tmp_path: Path) -> None:
    settings = EngineSettings(
        scratch_dir=tmp_path / "scratch",
        profiles={"a": AgentProfile("claude", "m"), "b": AgentProfile("claude", "m")},
        verbs={"default": "a", "review": "b"},
    )
    engine = TradewindEngine(settings)
    fake = _FakeTradewind(_result("completed", "end_turn", {"a": 1}))
    engine._tw = fake  # type: ignore[assignment]
    for verb, name in [("review", "b"), (None, "a"), ("draft", "a")]:
        await engine.open_session(
            session_id=str(uuid.uuid4()), system_prompt="sp", output_schema=SCHEMA, verb=verb
        )
        assert fake.ensured[-1][1].profile == name


def test_capabilities_map_what_tradewind_reports(tmp_path: Path) -> None:
    engine, _ = _engine(tmp_path, _result("completed", "end_turn", None))
    seen: list[str | None] = []

    def capabilities(profile: str | None) -> Any:
        seen.append(profile)
        return SimpleNamespace(web_search="observed", fetch_url="gated")

    engine._tw.capabilities = capabilities  # type: ignore[attr-defined]
    assert engine.capabilities("lookup") == EngineCapabilities("observed", "gated")
    assert seen == ["default"]


def test_a_cursor_profile_reports_no_capabilities() -> None:
    # Tradewind's cursor backend may not build here; the mapping is Meridian's.
    engine = TradewindEngine(
        EngineSettings(scratch_dir=Path("s"), profiles={"default": AgentProfile("cursor", "m")})
    )
    engine._tw.capabilities = lambda profile: SimpleNamespace(web_search=None, fetch_url=None)  # type: ignore[method-assign]
    assert engine.capabilities("lookup") == EngineCapabilities(None, None)


def test_the_key_is_not_in_the_repr() -> None:
    assert "secret-k" not in repr(AgentProfile("langchain", "m", "secret-k"))


def _web_engine(tmp_path: Path, backend: str, search: str | None, fetch: str | None) -> Any:
    settings = EngineSettings(
        scratch_dir=tmp_path / "scratch", profiles={"default": AgentProfile(backend, "m")}
    )
    engine = TradewindEngine(settings)
    engine._tw = _FakeTradewind(_result("completed", "end_turn", None))  # type: ignore[assignment]
    engine._tw.capabilities = lambda profile: SimpleNamespace(  # type: ignore[attr-defined]
        web_search=search, fetch_url=fetch
    )
    return engine


async def _web_options(engine: Any, web: WebScope | None) -> SessionOptions:
    await engine.open_session(
        session_id=SID, system_prompt="sp", output_schema=SCHEMA, verb="lookup", web=web
    )
    return engine._tw.ensured[0][1]


_DENY = Rule("lookup-deny", "any", {}, "deny", record=True)


async def test_a_gated_search_allows_only_the_approved_query(tmp_path: Path) -> None:
    engine = _web_engine(tmp_path, "claude", "gated", "gated")
    options = await _web_options(engine, WebScope("search", "q"))
    assert options.web == WebAccess(search=True, fetch=False)
    assert options.policy_rules == [
        Rule(
            "lookup-query",
            "web_search",
            {"query": Matcher("equals", "q")},
            "allow",
            record=True,
        ),
        _DENY,
    ]


async def test_an_observed_search_records_every_search_and_page(tmp_path: Path) -> None:
    engine = _web_engine(tmp_path, "codex", "observed", "observed")
    options = await _web_options(engine, WebScope("search", "fact"))
    assert options.web == WebAccess(search=True, fetch=True, observed=True)
    assert options.policy_rules == [
        Rule("lookup-search", "web_search", {}, "allow", record=True),
        Rule("lookup-pages", "fetch_url", {}, "allow", record=True),
        _DENY,
    ]


async def test_a_url_allows_only_that_page(tmp_path: Path) -> None:
    engine = _web_engine(tmp_path, "langchain", None, "gated")
    options = await _web_options(engine, WebScope("url", "https://e.com/a"))
    assert options.web == WebAccess(search=False, fetch=True)
    assert options.policy_rules == [
        Rule(
            "lookup-url",
            "fetch_url",
            {"url": Matcher("equals", "https://e.com/a")},
            "allow",
            record=True,
        ),
        _DENY,
    ]


async def test_a_scope_the_profile_does_not_offer_is_refused(tmp_path: Path) -> None:
    engine = _web_engine(tmp_path, "langchain", None, "gated")
    with pytest.raises(ValueError):
        await _web_options(engine, WebScope("search", "q"))
    assert engine._tw.ensured == []
    assert not (tmp_path / "scratch" / SID).exists()


async def test_no_web_scope_leaves_the_options_unchanged(tmp_path: Path) -> None:
    engine = _web_engine(tmp_path, "claude", "gated", "gated")
    options = await _web_options(engine, None)
    assert options.web is None and not options.policy_rules


def _recorded(kind: str, summary: str, outcome: str) -> Any:
    return SimpleNamespace(
        kind="event",
        content={
            "type": "policy_recorded",
            "action_kind": kind,
            "summary": summary,
            "outcome": outcome,
            "rule_ids": [],
        },
    )


async def test_web_calls_are_the_recorded_searches_and_pages_with_refusals(tmp_path: Path) -> None:
    engine, fake = _engine(tmp_path, _result("completed", "end_turn", None))
    fake.stored = [
        _recorded("web_search", "q1", "allow"),
        _recorded("web_search", "q2", "deny"),
        _recorded("bash", "ls", "allow"),
        _recorded("bash", "rm", "deny"),
        SimpleNamespace(kind="event", content={"type": "other"}),
        SimpleNamespace(kind="assistant", content={"type": "policy_recorded"}),
        _recorded("fetch_url", "https://e.com", "allow"),
    ]
    session = await engine.open_session(session_id=SID, system_prompt="sp", output_schema=SCHEMA)
    assert await session.web_calls() == ["q1", "refused: q2", "https://e.com"]


async def test_open_scope_allows_search_and_records(tmp_path: Path) -> None:
    engine = _web_engine(tmp_path, "claude", "gated", "gated")
    options = await _web_options(engine, WebScope("open", ""))
    assert options.web == WebAccess(search=True, fetch=True)
    # No deny-all rule: the source tools still go to the broker.
    assert options.policy_rules == [
        Rule("open-search", "web_search", {}, "allow", record=True),
        Rule("open-pages", "fetch_url", {}, "allow", record=True),
    ]
    engine = _web_engine(tmp_path / "observed", "codex", "observed", None)
    options = await _web_options(engine, WebScope("open", ""))
    assert options.web == WebAccess(search=True, fetch=False, observed=True)
    assert options.policy_rules == [Rule("open-search", "web_search", {}, "allow", record=True)]


async def test_open_scope_for_search_only_allows_no_page(tmp_path: Path) -> None:
    # Reviewer finding: with `web_search` allowed and `fetch_url` not, a design round still
    # read pages. The scope ("open", "search") is a search with no page read.
    engine = _web_engine(tmp_path, "claude", "gated", "gated")
    options = await _web_options(engine, WebScope("open", "search"))
    assert options.web == WebAccess(search=True, fetch=False)
    assert options.policy_rules == [Rule("open-search", "web_search", {}, "allow", record=True)]


def test_the_thinking_depth_of_a_profile_reaches_the_model() -> None:
    # Intent: the `effort` of the configuration is what Tradewind sends to the backend.
    settings = EngineSettings(
        scratch_dir=Path("s"),
        profiles={"default": AgentProfile("claude", "m", effort="xhigh")},
    )
    [spec] = build_config(settings).profiles["default"].models.values()
    assert (spec.model, spec.effort) == ("m", "xhigh")
    [plain] = _profile_config("claude").models.values()
    assert plain.effort is None  # no setting: the default of the model


@pytest.mark.parametrize("effort", ["low", "medium", "high", "xhigh", "max"])
def test_each_thinking_depth_of_the_configuration_is_one_that_tradewind_takes(effort: str) -> None:
    # The reader accepts these five values, so the installed Tradewind must take each one:
    # v0.16.2 refused "max" with a validation error at the start of the server.
    settings = EngineSettings(
        scratch_dir=Path("s"), profiles={"default": AgentProfile("codex", "m", effort=effort)}
    )
    [spec] = build_config(settings).profiles["default"].models.values()
    assert spec.effort == effort


def test_the_installed_tradewind_sends_the_thinking_depth_to_claude() -> None:
    # v0.16.2 read `effort` for Codex only. The Claude backend must name it in its options.
    import inspect

    from tradewind.adapters import claude_backend

    assert "effort=ctx.model_spec.effort" in inspect.getsource(claude_backend)


async def test_pages_are_the_text_of_each_page_that_the_session_opened(tmp_path: Path) -> None:
    engine, fake = _engine(tmp_path, _result("completed", "end_turn", None))

    def use(tool_id: str, name: str, **given: str) -> Any:
        return SimpleNamespace(
            kind="tool_use", content={"id": tool_id, "name": name, "input": given}
        )

    def result(tool_id: str, text: str, is_error: bool = False) -> Any:
        return SimpleNamespace(
            kind="tool_result",
            content={"tool_use_id": tool_id, "content": text, "is_error": is_error},
        )

    fake.stored = [
        use("1", "mcp__tradewind__tradewind_fetch_url", url="https://e.com/a"),
        result("1", "Page A."),
        use("2", "read_file", path="a.py"),
        result("2", "not a page"),
        use("3", "tradewind_fetch_url", url="https://e.com/b"),
        result("3", "HTTP 404", is_error=True),
        _recorded("web_search", "q1", "allow"),
        use("4", "tradewind_fetch_url", url="https://e.com/a"),
        result("4", "Page A, read again."),
    ]
    session = await engine.open_session(session_id=SID, system_prompt="sp", output_schema=SCHEMA)
    # a page that was read two times has both texts; a failed read is no page
    assert await session.pages() == {"https://e.com/a": "Page A.\nPage A, read again."}


# Intent (MERIDIAN-153): a coding session works in the clone of its run, with the engine's own
# file and shell tools, and it can reach only what the run gives it.
def _workspace(tmp_path: Path) -> Workspace:
    run = tmp_path / "runs" / "r1"
    (run / "repo" / ".git").mkdir(parents=True)
    (run / "brief.md").write_text("brief")
    return Workspace(
        cwd=run / "repo",
        profile="haiku",
        writable=(run,),
        deny_read=(tmp_path / "repos", tmp_path / "runs" / "r2"),
        allowed_domains=("pypi.org",),
        env={"GIT_TERMINAL_PROMPT": "0"},
        base_branch="trunk",
    )


def _coding_settings(tmp_path: Path, **more: Any) -> EngineSettings:
    return EngineSettings(
        scratch_dir=tmp_path / "scratch",
        profiles={"default": AgentProfile("claude", "m"), "haiku": AgentProfile("claude", "h")},
        **more,
    )


async def _coding_session(engine: TradewindEngine, workspace: Workspace) -> Any:
    return await engine.open_session(
        session_id=SID, system_prompt="sp", output_schema=SCHEMA, verb="code", workspace=workspace
    )


async def test_a_workspace_session_gets_the_tools_and_the_limits_of_its_run(
    tmp_path: Path,
) -> None:
    engine = TradewindEngine(_coding_settings(tmp_path))
    fake = _FakeTradewind(_result("completed", "end_turn", {"a": 1}))
    engine._tw = fake  # type: ignore[assignment]
    workspace = _workspace(tmp_path)
    await _coding_session(engine, workspace)
    (_, options) = fake.ensured[0]
    assert (options.cwd, options.profile, options.tier) == (workspace.cwd, "haiku", "standard")
    assert options.builtin == BuiltinTools(
        tools=("Read", "Edit", "Write", "Glob", "Grep", "Bash"),
        writable=workspace.writable,
        deny_read=workspace.deny_read,
        allowed_domains=("pypi.org",),
        env_allow=("PATH", "HOME", "USER", "LANG", "LC_*", "TERM", "TZ", "TMPDIR"),
        env={"GIT_TERMINAL_PROMPT": "0"},
    )
    assert options.policy_rules == git_rules("trunk")
    assert options.tools == [] and options.mcp_servers == [] and options.web is None
    assert not (tmp_path / "scratch").exists()


@pytest.mark.parametrize("name", TELEMETRY_VARIABLES)
async def test_a_coding_session_gets_no_telemetry_variable(tmp_path: Path, name: str) -> None:
    engine = TradewindEngine(_coding_settings(tmp_path))
    fake = _FakeTradewind(_result("completed", "end_turn", {"a": 1}))
    engine._tw = fake  # type: ignore[assignment]
    await _coding_session(engine, _workspace(tmp_path))
    builtin = fake.ensured[0][1].builtin
    # Tradewind's own rule for the engine's environment; an empty value removes the variable
    assert allowlisted_env(builtin.env_allow, builtin.env, {name: "k3y", "PATH": "/bin"}) == {
        name: "",
        "GIT_TERMINAL_PROMPT": "0",
    }


@pytest.mark.parametrize("on", [False, True])
def test_text_is_on_the_spans_only_when_an_address_gets_it(tmp_path: Path, on: bool) -> None:
    settings = dataclasses.replace(_settings(tmp_path), trace_text=on)
    assert build_config(_settings(tmp_path)).trace_text is False
    assert build_config(settings).trace_text is on


async def test_the_turn_and_the_tool_of_a_real_tradewind_lie_under_the_session(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, spans: SpanRecorder
) -> None:
    # Tradewind's own turn, tool host and spans; only the engine is replaced
    async def run(self: ClaudeBackend, ctx: TurnContext) -> AsyncIterator[Event]:
        yield TurnStarted(ctx.turn_id)
        assert (await ctx.tools.call("read_items", {})).content == "an item"
        result = _result("completed", "end_turn", {"a": 1})
        yield TurnCompleted(dataclasses.replace(result, turn_id=ctx.turn_id))

    async def read_items() -> str:
        return "an item"

    monkeypatch.setattr(ClaudeBackend, "run", run)
    settings = _settings(tmp_path)
    engine = RecordedEngine(TradewindEngine(settings), settings, FakeStore(), 56)
    documents: Any = SimpleNamespace()  # it cannot be read, so the run has no project
    async with run_scope(
        documents, "document", uuid.uuid4(), uuid.uuid4(), "run: draft", step="draft"
    ):
        with session_prompts():
            session = await engine.open_session(
                session_id=SID, system_prompt="sp", output_schema=SCHEMA,
                tools=[EngineTool("read_items", "Reads.", SCHEMA, read_items)],
            )  # fmt: skip
            assert (await session.turn("go")).ok
            await session.close()
    await engine.aclose()

    [run_span] = spans.runs()
    [session_span] = spans.sessions(run_span)
    turn, tool = spans.one("turn"), spans.one("tool: read_items")
    assert turn.parent is not None and turn.parent.span_id == session_span.context.span_id
    assert tool.parent is not None and tool.parent.span_id == turn.context.span_id
    # LangFuse's library takes the spans that have a `gen_ai.*` attribute
    for span in (turn, tool):
        assert "gen_ai.operation.name" in (span.attributes or {})


async def test_a_gradle_workspace_gets_local_binding(tmp_path: Path) -> None:
    engine = TradewindEngine(_coding_settings(tmp_path))
    fake = _FakeTradewind(_result("completed", "end_turn", {"a": 1}))
    engine._tw = fake  # type: ignore[assignment]
    await _coding_session(engine, dataclasses.replace(_workspace(tmp_path), local_binding=True))
    (_, options) = fake.ensured[0]
    assert options.builtin.allow_local_binding is True
    assert options.builtin.allow_certificate_service is False


async def test_a_session_that_opens_again_has_the_permissions_of_now(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A fix round opens the coding session again: the owner can have changed the switch for
    Docker and local services since."""
    seen: list[BuiltinTools | None] = []

    async def run(self: ClaudeBackend, ctx: TurnContext) -> AsyncIterator[Event]:
        seen.append(ctx.builtin)
        yield TurnStarted(ctx.turn_id)
        result = _result("completed", "end_turn", {"a": 1})
        yield TurnCompleted(dataclasses.replace(result, turn_id=ctx.turn_id))

    monkeypatch.setattr(ClaudeBackend, "run", run)
    engine = TradewindEngine(_coding_settings(tmp_path))
    plain = _workspace(tmp_path)
    sockets, env = (Path("/x/docker.sock"),), {"DOCKER_HOST": "unix:///x/docker.sock"}
    docker = dataclasses.replace(plain, local_binding=True, sockets=sockets, env=env)
    for workspace in (docker, plain, docker):
        session = await _coding_session(engine, workspace)
        assert (await session.turn("go")).ok
        await session.close()
    await engine.aclose()
    on = (True, sockets, env)
    assert [b and (b.allow_local_binding, b.allow_unix_sockets, dict(b.env)) for b in seen] == [
        on, (False, (), {"GIT_TERMINAL_PROMPT": "0"}), on,
    ]  # fmt: skip


async def test_a_csharp_workspace_gets_the_certificate_service(tmp_path: Path) -> None:
    engine = TradewindEngine(_coding_settings(tmp_path))
    fake = _FakeTradewind(_result("completed", "end_turn", {"a": 1}))
    engine._tw = fake  # type: ignore[assignment]
    workspace = dataclasses.replace(_workspace(tmp_path), certificate_service=True)
    await _coding_session(engine, workspace)
    (_, options) = fake.ensured[0]
    assert options.builtin.allow_certificate_service is True


async def test_the_paths_of_the_sandbox_only_do_not_open_for_the_file_tools(tmp_path: Path) -> None:
    engine = TradewindEngine(_coding_settings(tmp_path))
    fake = _FakeTradewind(_result("completed", "end_turn", {"a": 1}))
    engine._tw = fake  # type: ignore[assignment]
    workspace = _workspace(tmp_path)
    await _coding_session(engine, dataclasses.replace(workspace, sandbox_writable=("/t/x.*",)))
    (_, options) = fake.ensured[0]
    assert options.builtin.sandbox_writable == ("/t/x.*",)
    assert options.builtin.writable == workspace.writable


async def test_a_workspace_session_has_the_six_tools_up_to_the_cap_of_code(
    tmp_path: Path,
) -> None:
    engine = TradewindEngine(_coding_settings(tmp_path))
    fake = _FakeTradewind(_result("completed", "end_turn", {"a": 1}))
    engine._tw = fake  # type: ignore[assignment]
    session = await _coding_session(engine, _workspace(tmp_path))
    broker = fake.ensured[0][1].permission_broker
    assert isinstance(await broker.decide("WebFetch", {}), Denial)
    names = ("Read", "Edit", "Write", "Glob", "Grep", "Bash")
    for n in range(400):
        assert await broker.decide(names[n % 6], {}) == "allow"
    assert session.tool_limit_reached is False
    assert isinstance(await broker.decide("Read", {}), Denial)
    assert session.tool_limit_reached is True


async def test_a_workspace_takes_no_other_tool_and_no_web(tmp_path: Path) -> None:
    engine, fake = _engine(tmp_path, _result("completed", "end_turn", {"a": 1}))
    workspace = _workspace(tmp_path)
    for more in ({"tools": [_TOOL]}, {"web": WebScope("open", "")}):
        with pytest.raises(ValueError, match="workspace"):
            await engine.open_session(
                session_id=SID,
                system_prompt="sp",
                output_schema=SCHEMA,
                workspace=workspace,
                **more,  # type: ignore[arg-type]
            )
    assert fake.ensured == []


@pytest.mark.parametrize("fails", [True, False])
async def test_the_folders_of_a_run_stay_after_a_close_and_after_a_failed_open(
    tmp_path: Path, fails: bool
) -> None:
    engine, fake = _engine(tmp_path, _result("completed", "end_turn", {"a": 1}))
    workspace = _workspace(tmp_path)
    before = sorted(tmp_path.rglob("*"))
    if fails:
        fake.fail = RuntimeError("boom")
        with pytest.raises(RuntimeError, match="boom"):
            await _coding_session(engine, workspace)
    else:
        await (await _coding_session(engine, workspace)).close()
    assert sorted(tmp_path.rglob("*")) == before


@pytest.mark.parametrize("delete", [True, False])
async def test_the_transcript_of_a_workspace_session_follows_the_same_rule(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, delete: bool
) -> None:
    # the session does not get CLAUDE_CONFIG_DIR of Meridian, so its folder is the default one
    monkeypatch.setenv("CLAUDE_CONFIG_DIR", str(tmp_path / "other"))
    monkeypatch.setenv("HOME", str(tmp_path / "home"))
    engine, _ = _engine(tmp_path, _result("completed", "end_turn", {"a": 1}))
    engine._settings = _coding_settings(tmp_path, delete_transcripts=delete)
    workspace = _workspace(tmp_path)
    session = await _coding_session(engine, workspace)
    name = re.sub(r"[^A-Za-z0-9]", "-", str(workspace.cwd.resolve()))
    transcripts = tmp_path / "home" / ".claude" / "projects" / name
    transcripts.mkdir(parents=True)
    await session.close()
    assert transcripts.exists() is not delete
    assert workspace.cwd.is_dir()


async def test_a_clone_with_mcp_servers_still_runs(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # Through Tradewind's own scan and turn check, which stops a turn with no right decision;
    # only the engine is replaced. The agent can change the file between two turns.
    seen: list[BuiltinTools | None] = []

    async def run(self: ClaudeBackend, ctx: TurnContext) -> AsyncIterator[Event]:
        seen.append(ctx.builtin)
        yield TurnStarted(ctx.turn_id)
        result = _result("completed", "end_turn", {"a": 1})
        yield TurnCompleted(dataclasses.replace(result, turn_id=ctx.turn_id))

    monkeypatch.setattr(ClaudeBackend, "run", run)
    engine = TradewindEngine(_coding_settings(tmp_path))
    workspace = _workspace(tmp_path)
    session = await _coding_session(engine, workspace)
    for servers in ("{}", '{"x": {"command": "y"}}'):
        (workspace.cwd / ".mcp.json").write_text(f'{{"mcpServers": {servers}}}')
        turn = await session.turn("go")
        assert turn.ok, turn.reason
    await engine.aclose()
    assert [b.tools[-1] for b in seen if b] == ["Bash", "Bash"]
    assert (workspace.cwd / ".mcp.json").exists()


def call(n: str, name: str, result: str, error: bool, **arguments: str) -> list[Any]:
    return [
        SimpleNamespace(kind="tool_use", content={"id": n, "name": name, "input": arguments}),
        SimpleNamespace(
            kind="tool_result", content={"tool_use_id": n, "content": result, "is_error": error}
        ),
    ]


async def test_the_refusals_are_what_a_rule_or_the_broker_refused(tmp_path: Path) -> None:
    engine, fake = _engine(tmp_path, _result("completed", "end_turn", None))
    limit = "tool limit reached; write your answer now"
    fake.stored = [
        _recorded("shell", "git commit --amend -m 'a\nb'", "deny"),
        *call("1", "Bash", "commit only", True, command="git commit --amend -m 'a\nb'"),
        _recorded("web_search", "q", "allow"),
        *call("2", "Bash", "Exit code 1\n" + limit, True, command="grep -r limit ."),
        *call("3", "Read", limit, False, file_path="/w/limit.txt"),
        *call("4", "Bash", limit, True, command="ls"),
        *call("5", "Edit", limit, True, file_path="/w/a.py", old_string="a", new_string="b"),
        *call("6", "Grep", limit, True, pattern="def x", path="/w"),
        _recorded("file_write", "/w/.git/config", "deny"),
    ]
    session = await engine.open_session(session_id=SID, system_prompt="sp", output_schema=SCHEMA)
    assert await session.refusals() == [
        "git commit --amend -m 'a b'",
        "ls",
        "/w/a.py",
        "def x",
        "/w/.git/config",
    ]


async def test_a_read_that_a_deny_rule_refuses_is_a_refusal(tmp_path: Path) -> None:
    # Claude Code refuses these itself, with these texts (live check, 2026-12-10)
    secret = "/w/runs/r2/secret.txt"
    bash = f"Permission to use Bash with command cat {secret} has been denied."
    read = (
        "<tool_use_error>File is in a directory that is denied by your permission settings."
        "</tool_use_error>"
    )
    engine, fake = _engine(tmp_path, _result("completed", "end_turn", None))
    fake.stored = [
        *call("1", "Bash", bash, True, command=f"cat {secret}"),
        *call("2", "Read", read, True, file_path=secret),
        # the OS sandbox's refusal is free text in a command's output: not recorded
        *call("3", "Bash", "touch: x: Operation not permitted", True, command="touch x"),
        *call("4", "Bash", "has been denied.", False, command="echo has been denied."),
    ]
    session = await engine.open_session(session_id=SID, system_prompt="sp", output_schema=SCHEMA)
    assert await session.refusals() == [f"Bash: cat {secret}", f"Read: {secret}"]


async def test_a_session_on_a_named_profile(tmp_path: Path) -> None:
    engine = TradewindEngine(_coding_settings(tmp_path))
    fake = _FakeTradewind(_result("completed", "end_turn", {"a": 1}))
    engine._tw = fake  # type: ignore[assignment]
    await engine.open_session(
        session_id=SID, system_prompt="sp", output_schema=SCHEMA, verb="code-review",
        profile="opus",
    )  # fmt: skip
    assert fake.ensured[0][1].profile == "opus"
    with pytest.raises(ValueError, match="profile"):
        await engine.open_session(
            session_id=str(uuid.uuid4()), system_prompt="sp", output_schema=SCHEMA,
            verb="code-review", profile="opus", workspace=_workspace(tmp_path),
        )  # fmt: skip
