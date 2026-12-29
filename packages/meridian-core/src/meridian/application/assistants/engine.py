"""The agent engine protocol (DEC-0018): what the assistant runner needs from a model."""

from collections.abc import Awaitable, Callable, Mapping, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Literal, Protocol

from meridian.application.assistants.budget import Limits


@dataclass(frozen=True)
class EngineTurn:
    """One turn's outcome. `ok` only when the turn finished cleanly with structured output."""

    ok: bool
    structured_output: dict[str, object] | None
    reason: str | None
    usage: dict[str, object]
    #: The turn failed in a way that ends its session, such as an API refusal ("Start a new
    #: session to continue"); the next attempt needs a new session.
    session_lost: bool = False
    #: The cost of this turn alone; None when the backend reports none.
    cost_usd: float | None = None


@dataclass(frozen=True)
class EngineTool:
    """A tool the agent may call; `handler` gets the model's arguments as keyword arguments."""

    name: str
    description: str
    input_schema: dict[str, object]
    handler: Callable[..., Awaitable[str]]


@dataclass(frozen=True)
class WebScope:
    """The one web access a lookup gets: `search` (the approved query on a gated backend, the
    fact on an observed one) or `url` (the page); or `open` (any search and page, every one
    recorded) for a design round and a TDD review (tdd-decide-first §2.2)."""

    kind: Literal["search", "url", "open"]
    value: str


@dataclass(frozen=True)
class Workspace:
    """A session that works in a clone with the engine's own file and shell tools."""

    cwd: Path
    profile: str
    #: The folders that the session can write besides `cwd`, and the paths it cannot read.
    writable: tuple[Path, ...]
    deny_read: tuple[Path, ...]
    allowed_domains: tuple[str, ...]
    #: Never a secret: Tradewind stores it.
    env: Mapping[str, str]
    base_branch: str
    #: A command may listen on a local port, and so also reach every local port of the machine.
    local_binding: bool = False
    #: Paths or glob patterns that a sandboxed command can also write, and the file tools cannot: they
    #: do not run in the sandbox, and a link that a command makes there would lead them out.
    sandbox_writable: tuple[str, ...] = ()
    #: A command may use the certificate service of macOS. A program can send data out through it.
    certificate_service: bool = False
    #: The Unix sockets that a command can connect to. The socket of a service gives a command all
    #: rights of that service.
    sockets: tuple[Path, ...] = ()


#: The value of an `open` scope that can search and can read no page.
SEARCH_ONLY = "search"


class AgentSession(Protocol):
    @property
    def tool_limit_reached(self) -> bool: ...

    async def turn(self, prompt: str) -> EngineTurn: ...

    async def web_calls(self) -> list[str]: ...

    async def refusals(self) -> list[str]:
        """One line for each action that a policy rule or the broker refused: the command, or
        the file or the pattern of another tool."""
        ...

    async def pages(self) -> dict[str, str]:
        """The text of each page that the session opened, by its URL: what a quote of a
        research claim is compared with. A backend that keeps no page text gives none."""
        ...

    async def close(self) -> None: ...


class AgentEngine(Protocol):
    async def open_session(
        self,
        *,
        session_id: str,
        system_prompt: str,
        output_schema: dict[str, object],
        tools: Sequence[EngineTool] = (),
        verb: str | None = None,
        web: WebScope | None = None,
        workspace: Workspace | None = None,
        profile: str | None = None,
    ) -> AgentSession:
        """`profile` names the profile of a session without a workspace (else the verb's);
        with a `workspace` it is a `ValueError`. With `workspace`, the session works in its `cwd` with its profile and has the
        engine's file and shell tools; `tools` or `web` with it is a `ValueError`. `verb` sets
        the cap of tool calls, also with a workspace."""
        ...

    def capabilities(self, verb: str) -> "EngineCapabilities": ...


class ClosableEngine(AgentEngine, Protocol):
    async def aclose(self) -> None: ...


DEFAULT_PROFILE = "default"


@dataclass(frozen=True)
class AgentProfile:
    """A backend ("claude", "codex", "langchain" or "cursor") and a model; `api_key` is for
    a backend that bills by key, and stays out of the repr."""

    backend: str
    model: str
    api_key: str | None = field(default=None, repr=False)
    #: The thinking depth: "low", "medium", "high", "xhigh" or "max"; None is the default of
    #: the model. Tradewind passes it to Claude and Codex; LangChain has no such setting.
    effort: str | None = None


@dataclass(frozen=True)
class EngineCapabilities:
    """What a verb's profile can do on the web: "gated", "observed" or None (not at all)."""

    web_search: str | None
    fetch_url: str | None


@dataclass(frozen=True)
class EngineSettings:
    """`profiles` are named; `verbs` maps a verb to a profile name, and `default` is the
    profile of every verb not listed. The runner uses tier "standard"."""

    scratch_dir: Path
    profiles: dict[str, AgentProfile]
    verbs: dict[str, str] = field(default_factory=lambda: {"default": DEFAULT_PROFILE})
    #: Test runs only (evals, live tests, trial instances): delete each session's Claude
    #: transcript when the session closes, so test runs leave no prompt text on disk.
    delete_transcripts: bool = False
    #: Per verb ("default" for none); a verb not listed has its shipped limits.
    limits: Mapping[str, Limits] = field(default_factory=dict)
    #: The trace has the prompts, the answers and the tool texts.
    trace_text: bool = False

    def profile_for(self, verb: str | None) -> str:
        return self.verbs.get(verb or "default", self.verbs["default"])

    def profile_of(self, verb: str | None, profile: str | None, workspace: Workspace | None) -> str:
        """The profile of a session, from what `open_session` gets."""
        return workspace.profile if workspace else profile or self.profile_for(verb)
