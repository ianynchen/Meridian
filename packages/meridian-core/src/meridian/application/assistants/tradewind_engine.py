"""The Tradewind engine: an isolated, tool-less Claude session per run (DEC-0018)."""

import os
import re
import shutil
import uuid
from collections.abc import Sequence
from pathlib import Path
from typing import Any

from tradewind import Tradewind, TradewindConfig
from tradewind.application.web_fetch import FETCH_TOOL_NAME
from tradewind.domain.errors import TurnExecutionFailed
from tradewind.domain.models import (
    ApiKeyAuth,
    BrokerDecision,
    BuiltinTools,
    CustomizationDecision,
    Denial,
    ModelSpec,
    Profile,
    SessionOptions,
    SubscriptionAuth,
    Tool,
    WebAccess,
)
from tradewind.domain.policy import Matcher, Rule

from meridian.application.assistants.actions.table import limits_for
from meridian.application.assistants.budget import DEFAULT_TOOL_CALLS
from meridian.application.assistants.engine import (
    SEARCH_ONLY,
    AgentProfile,
    AgentSession,
    EngineCapabilities,
    EngineSettings,
    EngineTool,
    EngineTurn,
    WebScope,
    Workspace,
)
from meridian.application.assistants.workspace import BUILTIN, ENV_ALLOW, git_rules

TIER = "standard"
TOOL_CAP = DEFAULT_TOOL_CALLS
NO_TOOLS = "Meridian agents have no tools."
LIMIT_REACHED = "tool limit reached; write your answer now"
#: Claude Code's own texts for a call that a deny rule of the workspace refuses (live check,
#: 2026-12-10). The OS sandbox's "Operation not permitted" is free text in a command's output,
#: and can be harmless, so it is no refusal here.
_DENIED = re.compile(
    r"^Permission to use \w+ with .* has been denied\.$"
    r"|<tool_use_error>File is in a directory that is denied by your permission settings\.",
    re.DOTALL,
)


class DenyAll:
    """Meridian agents have no tools: every tool call is refused."""

    async def decide(self, tool_name: str, tool_input: dict[str, Any]) -> Denial:
        return Denial(reason=NO_TOOLS)


class AllowOnly:
    """Allows the named tools up to `limit` calls (None: no limit); refuses every call after."""

    def __init__(self, names: set[str], limit: int | None = TOOL_CAP) -> None:
        self._names = names
        self._limit = limit
        self._count = 0
        self.limit_reached = False

    async def decide(self, tool_name: str, tool_input: dict[str, Any]) -> BrokerDecision:
        if tool_name not in self._names:
            return Denial(reason=NO_TOOLS)
        if self._limit is not None and self._count >= self._limit:
            self.limit_reached = True
            return Denial(reason=LIMIT_REACHED)
        self._count += 1
        return "allow"


_BACKEND_OPTIONS: dict[str, dict[str, object]] = {
    "claude": {"isolated": True},
    "codex": {"sandbox": "read-only"},
}


def _profile(p: AgentProfile) -> Profile:
    auth = ApiKeyAuth(api_key=p.api_key) if p.api_key else SubscriptionAuth()
    return Profile(
        backend=p.backend,
        auth=auth,
        models={TIER: ModelSpec(model=p.model, effort=p.effort)},
        backend_options=dict(_BACKEND_OPTIONS.get(p.backend, {})),
    )


def build_config(settings: EngineSettings) -> TradewindConfig:
    return TradewindConfig(
        profiles={name: _profile(p) for name, p in settings.profiles.items()},
        default_profile=settings.profile_for(None),
        permission_broker=DenyAll(),
        trace_text=settings.trace_text,
    )


_WEB_KINDS = {"web_search", "fetch_url"}


def _web_options(web: WebScope, caps: EngineCapabilities) -> dict[str, Any]:
    """`SessionOptions` fields for a web scope: every allow records; for a lookup everything
    else is denied and recorded, for `open` the broker decides the rest."""
    if web.kind == "open":
        if caps.web_search is None:
            raise ValueError("this profile cannot search the web")
        # No deny-all rule: the run's source tools still go to its broker.
        rules = [Rule("open-search", "web_search", {}, "allow", record=True)]
        # ("open", "search"): the owner did not allow `fetch_url` for the verb
        pages = caps.fetch_url is not None and web.value != SEARCH_ONLY
        if pages:
            rules.append(Rule("open-pages", "fetch_url", {}, "allow", record=True))
        return {
            "web": WebAccess(
                search=True,
                fetch=pages,
                observed=caps.web_search == "observed",
            ),
            "policy_rules": rules,
        }
    deny = Rule("lookup-deny", "any", {}, "deny", record=True)
    if web.kind == "url":
        if caps.fetch_url is None:
            raise ValueError("this profile cannot fetch a URL")
        rule = Rule(
            "lookup-url", "fetch_url", {"url": Matcher("equals", web.value)}, "allow", record=True
        )
        return {"web": WebAccess(search=False, fetch=True), "policy_rules": [rule, deny]}
    if caps.web_search == "observed":
        # Codex opens pages as part of its search; they map to fetch_url.
        return {
            "web": WebAccess(search=True, fetch=True, observed=True),
            "policy_rules": [
                Rule("lookup-search", "web_search", {}, "allow", record=True),
                Rule("lookup-pages", "fetch_url", {}, "allow", record=True),
                deny,
            ],
        }
    if caps.web_search is None:
        raise ValueError("this profile cannot search the web")
    rule = Rule(
        "lookup-query", "web_search", {"query": Matcher("equals", web.value)}, "allow", record=True
    )
    return {"web": WebAccess(search=True, fetch=False), "policy_rules": [rule, deny]}


class _TradewindSession:
    def __init__(
        self,
        tw: Any,
        session_id: str,
        session: Any,
        folder: Path | None,
        output_schema: dict[str, object],
        broker: AllowOnly | None,
        transcripts: Path | None = None,
    ) -> None:
        """`folder` is the session's own scratch folder, which `close` deletes; None: the
        session works in the clone of a run, which stays."""
        self._tw = tw
        self._session_id = session_id
        self._session = session
        self._broker = broker
        self._folder = folder
        self._output_schema = output_schema
        self._transcripts = transcripts

    @property
    def tool_limit_reached(self) -> bool:
        return self._broker is not None and self._broker.limit_reached

    async def turn(self, prompt: str) -> EngineTurn:
        options: dict[str, Any] = {}
        if self._folder is None:
            # A session with built-in tools loads no settings or MCP servers of the clone.
            scan = self._session.scan_customizations()
            options["customizations"] = CustomizationDecision(
                action="proceed", fingerprint=scan.fingerprint
            )
        try:
            result = await self._session.run(prompt, output_schema=self._output_schema, **options)
        except TurnExecutionFailed as exc:
            return EngineTurn(
                ok=False, structured_output=None, reason=str(exc), usage={}, session_lost=True
            )
        usage: dict[str, object] = dict(result.usage)
        if result.status != "completed":
            reason = f"turn {result.status} ({result.end_reason})"
        elif result.end_reason != "end_turn":
            reason = f"turn ended early: {result.end_reason}"
        elif result.structured_output is None:
            reason = "no structured output"
        else:
            return EngineTurn(
                ok=True,
                structured_output=result.structured_output,
                reason=None,
                usage=usage,
                cost_usd=result.cost_usd,
            )
        return EngineTurn(
            ok=False, structured_output=None, reason=reason, usage=usage, cost_usd=result.cost_usd
        )

    async def web_calls(self) -> list[str]:
        """The query or URL of each recorded web action, in history order: an allowed one as
        it is, a refused one as `refused: <summary>`."""
        calls: list[str] = []
        for m in await self._tw.history(self._session_id):
            c = m.content
            if (
                m.kind != "event"
                or c.get("type") != "policy_recorded"
                or c.get("action_kind") not in _WEB_KINDS
            ):
                continue
            if c.get("outcome") == "allow":
                calls.append(c["summary"])
            elif c.get("outcome") == "deny":
                calls.append(f"refused: {c['summary']}")
        return calls

    async def refusals(self) -> list[str]:
        """The action of each refusal, in history order: a rule's from its record, the
        broker's from the tool result, which starts with its reason, and a deny rule's of
        Claude Code as `<tool>: <command or path>`."""
        asked: dict[str, tuple[str, str]] = {}  # tool use id -> (tool, what the call was for)
        lines: list[str] = []
        for m in await self._tw.history(self._session_id):
            c = m.content
            if m.kind == "tool_use":
                given = c.get("input") or {}
                keys = ("command", "file_path", "pattern")
                what = next((str(given[k]) for k in keys if k in given), c["name"])
                asked[str(c.get("id"))] = (c["name"], what)
            elif m.kind == "tool_result" and c.get("is_error"):
                text = str(c.get("content"))
                tool, what = asked.get(str(c.get("tool_use_id")), ("", "a tool call"))
                if text.startswith((NO_TOOLS, LIMIT_REACHED)):
                    lines.append(what)
                elif _DENIED.search(text):
                    lines.append(f"{tool}: {what}" if tool else what)
            elif c.get("type") == "policy_recorded" and c.get("outcome") == "deny":
                lines.append(c["summary"])
        return [" ".join(line.split()) for line in lines]

    async def pages(self) -> dict[str, str]:
        """The text that Tradewind's fetch tool gave for each URL, in history order (a URL
        read more than once has each text); a failed fetch is no page. A page that a
        backend opens inside its own search (Codex) has no text here."""
        asked: dict[str, str] = {}  # tool use id -> URL
        pages: dict[str, str] = {}
        for m in await self._tw.history(self._session_id):
            c = m.content
            if m.kind == "tool_use" and str(c.get("name", "")).endswith(FETCH_TOOL_NAME):
                asked[str(c.get("id"))] = str((c.get("input") or {}).get("url", ""))
            elif m.kind == "tool_result" and not c.get("is_error"):
                url = asked.get(str(c.get("tool_use_id")))
                if url:
                    pages[url] = "\n".join(filter(None, [pages.get(url), str(c.get("content"))]))
        return pages

    async def close(self) -> None:
        if self._folder is not None:
            shutil.rmtree(self._folder, ignore_errors=True)
        if self._transcripts is not None:
            shutil.rmtree(self._transcripts, ignore_errors=True)


def _transcripts(folder: Path, config_dir: str | None) -> Path:
    """The Claude CLI's transcript folder of the sessions run in `folder`; `config_dir` is
    the `CLAUDE_CONFIG_DIR` that the session gets."""
    # shortcut: mirrors the CLI's layout (projects/<cwd, each non-alphanumeric as "-">);
    # test runs only. Upgrade to a Tradewind delete-session if production needs it.
    root = Path(config_dir or "~/.claude").expanduser()
    return root / "projects" / re.sub(r"[^A-Za-z0-9]", "-", str(folder.resolve()))


class TradewindEngine:
    def __init__(self, settings: EngineSettings) -> None:
        self._settings = settings
        self._tw = Tradewind(build_config(settings))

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
        # A canonical UUID keeps the folder directly under the scratch folder.
        if str(uuid.UUID(session_id)) != session_id:
            raise ValueError(f"session_id must be a canonical UUID string: {session_id!r}")
        if workspace is not None and (tools or web is not None):
            raise ValueError("a session with a workspace takes no tools and no web")
        if workspace is not None and profile is not None:
            raise ValueError("a session with a workspace takes its profile from the workspace")
        limit = limits_for(self._settings.limits, verb).tool_calls
        if workspace is not None:
            return await self._open_workspace(
                session_id, system_prompt, output_schema, workspace, AllowOnly(set(BUILTIN), limit)
            )
        web_options = _web_options(web, self.capabilities(verb or "default")) if web else {}
        folder = self._settings.scratch_dir / session_id
        folder.mkdir(parents=True)
        profile = self._settings.profile_of(verb, profile, None)
        broker = AllowOnly({t.name for t in tools}, limit) if tools else None
        if broker is None:
            options = SessionOptions(
                system_prompt=system_prompt,
                cwd=folder,
                tier=TIER,
                profile=profile,
                **web_options,
            )
        else:
            options = SessionOptions(
                system_prompt=system_prompt,
                cwd=folder,
                tier=TIER,
                profile=profile,
                tools=[
                    Tool(
                        name=t.name,
                        description=t.description,
                        input_schema=t.input_schema,
                        handler=t.handler,
                    )
                    for t in tools
                ],
                permission_broker=broker,
                **web_options,
            )
        try:
            session = await self._tw.ensure(session_id, options)
        except BaseException:
            shutil.rmtree(folder, ignore_errors=True)
            raise
        config_dir = os.environ.get("CLAUDE_CONFIG_DIR")
        transcripts = (
            _transcripts(folder, config_dir) if self._settings.delete_transcripts else None
        )
        return _TradewindSession(
            self._tw, session_id, session, folder, output_schema, broker, transcripts
        )

    async def _open_workspace(
        self,
        session_id: str,
        system_prompt: str,
        output_schema: dict[str, object],
        workspace: Workspace,
        broker: AllowOnly,
    ) -> AgentSession:
        options = SessionOptions(
            system_prompt=system_prompt,
            cwd=workspace.cwd,
            tier=TIER,
            profile=self._settings.profile_of(None, None, workspace),
            permission_broker=broker,
            builtin=BuiltinTools(
                tools=BUILTIN,
                writable=workspace.writable,
                sandbox_writable=workspace.sandbox_writable,
                deny_read=workspace.deny_read,
                allowed_domains=workspace.allowed_domains,
                env_allow=ENV_ALLOW,
                env=dict(workspace.env),
                allow_local_binding=workspace.local_binding,
                allow_certificate_service=workspace.certificate_service,
                allow_unix_sockets=workspace.sockets,
            ),
            policy_rules=git_rules(workspace.base_branch),
        )
        await self._tw.ensure(session_id, options)
        # `ensure` keeps the first options of a session that is there; a fix round has its own
        session = await self._tw.resume(session_id, options)
        # ENV_ALLOW does not keep CLAUDE_CONFIG_DIR
        transcripts = (
            _transcripts(workspace.cwd, None) if self._settings.delete_transcripts else None
        )
        return _TradewindSession(
            self._tw, session_id, session, None, output_schema, broker, transcripts
        )

    def capabilities(self, verb: str) -> EngineCapabilities:
        found = self._tw.capabilities(self._settings.profile_for(verb))
        return EngineCapabilities(web_search=found.web_search, fetch_url=found.fetch_url)

    async def aclose(self) -> None:
        await self._tw.aclose()
