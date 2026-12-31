"""`meridian.toml`: what `meridian serve` reads (journey slice 1, Task 7)."""

import subprocess
import tomllib
from dataclasses import dataclass, field, fields, replace
from pathlib import Path
from typing import Any

from meridian.adapters.integrations.ticket_systems import TICKET_SYSTEMS
from meridian.application.assistants.actions.table import (
    agent_types,
    limits_for,
    run_names,
    session_names,
)
from meridian.application.assistants.budget import (
    DEFAULT_PROMPT_CHARS,
    DEFAULT_READ_CHARS,
    Limits,
    ToolLimits,
)
from meridian.application.assistants.engine import DEFAULT_PROFILE, AgentProfile
from meridian.application.assistants.sources import SOURCE_NAME
from meridian.application.development.settings import (
    DEFAULT_DOMAINS,
    DevelopmentSettings,
    PlantedBugsSettings,
)
from meridian.application.docmodel.queue import TIERS
from meridian.application.identity import operator as parse_operator
from meridian.application.improvement.improvements import ImprovementSettings
from meridian.application.systems.model import SextantSettings
from meridian.application.trackers import TrackerSettings

DEFAULT_CONFIG_PATH = Path("~/.config/meridian/meridian.toml")
DEFAULT_PORTAL_ORIGIN = "http://localhost:3000"
BACKENDS = frozenset({"claude", "codex", "langchain"})
#: The thinking depth of a profile (`effort`), as Tradewind names it.
EFFORTS = ("low", "medium", "high", "xhigh", "max")
#: Each key of `[agents]`: its tables, its switches and its limits. Another key is a wrong
#: spelling, and it stops the start.
AGENTS_KEYS = frozenset(
    {
        "profiles", "verbs", "types", "web_lookups", "research_skip", "delete_transcripts", "consistency_pass",
        "rating_pass", "explain_pass", "completeness_pass", "examples_pass", "owner_brief_pass", "appraisal",
        "improve_start", "improve_after", "improve_rounds",
        "time_cap_seconds", "tool_calls", "max_attempts", "prompt_chars", "read_chars",
        "input_tokens", "output_tokens", "allowed_tools", "tools",
    }
)  # fmt: skip

#: The modes of `[agents] research_skip` (docs/components/research.md §4.5).
RESEARCH_SKIP_MODES = ("ask", "rule", "assisted")
IMPROVE_STARTS = ("manual", "automatic")

#: The limit keys of `[agents]`, of `[agents.types.<type>]` and of `[agents.verbs.<verb>]`;
#: each is an integer or "none".
LIMIT_KEYS = (
    "time_cap_seconds", "tool_calls", "max_attempts", "prompt_chars", "read_chars",
    "input_tokens", "output_tokens",
)  # fmt: skip
#: The tools of a session, by name. `allowed_tools` names them, and `[….tools.<name>]` gives
#: one of them its own limits (`TOOL_LIMIT_KEYS`). The two web tools run in the backend, so
#: Meridian cannot give them limits of their own.
WEB_TOOLS = ("web_search", "fetch_url")
TOOLS = ("read_items", "list_files", "read_file", "search", *WEB_TOOLS)
TOOL_LIMIT_KEYS = ("max_calls", "result_chars", "timeout_seconds")
#: The keys of a type table and of a verb table, with `profile`.
RULE_KEYS = (*LIMIT_KEYS, "allowed_tools", "tools")


class ConfigError(ValueError):
    """The configuration file is missing, unreadable or wrong."""


@dataclass(frozen=True)
class MeridianConfig:
    dsn: str
    operator: str
    scratch_dir: Path
    profiles: dict[str, AgentProfile]
    verbs: dict[str, str]
    portal_origin: str = DEFAULT_PORTAL_ORIGIN
    sources: dict[str, Path] = field(default_factory=dict)
    web_lookups: bool = True
    delete_transcripts: bool = False
    source_refs: dict[str, str] = field(default_factory=dict)  # name -> branch read
    prompt_chars: int | None = DEFAULT_PROMPT_CHARS  # None: no limit
    read_chars: int | None = DEFAULT_READ_CHARS
    limits: dict[str, Limits] = field(default_factory=dict)  # every verb and "default"
    consistency_pass: bool = True
    rating_pass: bool = False
    explain_pass: bool = False
    completeness_pass: bool = False
    examples_pass: bool = True
    owner_brief_pass: bool = True
    appraisal: bool = True
    research_skip: str = "ask"
    sextant: SextantSettings | None = None
    trackers: dict[str, TrackerSettings] = field(default_factory=dict)  # by host
    development: DevelopmentSettings | None = None
    improve_start: str = "manual"
    improve_after: int = ImprovementSettings.after
    improve_rounds: int = ImprovementSettings.rounds
    secret_files: tuple[Path, ...] = ()  # each api_key_file and token_file


def _limit(value: object, key: str, where: str) -> int | None:
    """A positive integer, or "none" (returned as None: no limit)."""
    if value == "none":
        return None
    if isinstance(value, bool) or not isinstance(value, int) or value <= 0:
        raise ConfigError(f'{where} {key}: a positive integer or "none" is required')
    return value


def _count(table: dict[str, object], key: str, default: int, most: int) -> int:
    value = table.get(key, default)
    if isinstance(value, bool) or not isinstance(value, int) or not 1 <= value <= most:
        raise ConfigError(f"[agents] {key}: a whole number from 1 to {most} is required")
    return value


def _rules(table: dict[str, object], where: str) -> dict[str, object]:
    """The limits and the tool rules that one table sets (`[agents]`, a type table or a verb
    table), as `Limits` fields: each `LIMIT_KEYS` value, `allowed_tools` as a set of names of
    `TOOLS`, and `tool_limits` from the `tools` tables."""
    rules: dict[str, object] = {k: _limit(table[k], k, where) for k in LIMIT_KEYS if k in table}
    if table.get("allowed_tools") == "none":  # each tool: it takes away the list of a type
        rules["allowed_tools"] = None
    elif "allowed_tools" in table:
        names = table["allowed_tools"]
        if not isinstance(names, list) or not all(isinstance(n, str) for n in names):
            raise ConfigError(
                f'{where} allowed_tools: a list of tool names, or "none", is required'
            )
        for name in names:
            if name not in TOOLS:
                raise ConfigError(
                    f"{where} allowed_tools: unknown tool {name!r}; use {list(TOOLS)}"
                )
        rules["allowed_tools"] = frozenset(names)
    if "tools" in table:
        tools = table["tools"]
        if not isinstance(tools, dict) or not all(isinstance(v, dict) for v in tools.values()):
            raise ConfigError(f"{where}.tools: a table for each tool is required")
        limits = {}
        for name, entry in tools.items():
            at = f"{where[:-1]}.tools.{name}]"
            if name not in TOOLS:
                raise ConfigError(f"{at}: unknown tool {name!r}; use {list(TOOLS)}")
            if name in WEB_TOOLS:
                raise ConfigError(
                    f"{at}: the web tools have no limits of their own; allow them or not"
                    " with allowed_tools"
                )
            for key in entry.keys() - set(TOOL_LIMIT_KEYS):
                raise ConfigError(f"{at}: unknown key {key!r}")
            limits[name] = ToolLimits(
                **{k: _limit(entry[k], k, at) for k in TOOL_LIMIT_KEYS if k in entry}
            )
        rules["tool_limits"] = limits
    return rules


def _merged(*layers: dict[str, object]) -> dict[str, object]:
    """The rules of `layers`, a later one over an earlier one; the limits of tools are joined
    tool by tool."""
    out: dict[str, object] = {}
    tools: dict[str, ToolLimits] = {}
    for layer in layers:
        for key, value in layer.items():
            if key == "tool_limits":
                assert isinstance(value, dict)
                tools |= value
            else:
                out[key] = value
    return out | ({"tool_limits": tools} if tools else {})


def _text(data: dict[str, object], key: str) -> str:
    value = data.get(key)
    if not isinstance(value, str) or not value.strip():
        raise ConfigError(f"{key}: a non-empty string is required")
    return value


def _api_key(name: str, entry: dict[str, object]) -> str | None:
    backend = entry["backend"]
    raw = entry.get("api_key_file")
    if backend != "langchain":
        if raw is not None:
            raise ConfigError(f"[agents.profiles.{name}]: api_key_file is for langchain only")
        return None
    if not isinstance(raw, str) or not raw.strip():
        raise ConfigError(f"[agents.profiles.{name}]: a langchain profile needs api_key_file")
    path = Path(raw).expanduser()
    try:
        key = path.read_text(encoding="utf-8").strip()
    except (OSError, UnicodeDecodeError) as error:
        raise ConfigError(f"[agents.profiles.{name}]: cannot read {str(path)!r}") from error
    if not key:
        raise ConfigError(f"[agents.profiles.{name}]: {str(path)!r} is empty")
    return key


def _profiles(raw: object) -> dict[str, AgentProfile]:
    if not isinstance(raw, dict) or not raw or not all(isinstance(v, dict) for v in raw.values()):
        raise ConfigError("[agents.profiles]: a table of named profile tables is required")
    profiles: dict[str, AgentProfile] = {}
    for name, entry in raw.items():
        where = f"[agents.profiles.{name}]"
        for key in entry.keys() - {"backend", "model", "effort", "api_key_file"}:
            raise ConfigError(f"{where}: unknown key {key!r}")
        try:
            backend = _text(entry, "backend")
            model = _text(entry, "model")
        except ConfigError as error:
            raise ConfigError(f"{where}: {error}") from error
        if backend == "cursor":
            raise ConfigError(
                f"{where}: backend 'cursor' is not supported yet: "
                "Tradewind's Cursor backend gives no structured output"
            )
        if backend not in BACKENDS:
            raise ConfigError(f"{where}: backend {backend!r} must be one of {sorted(BACKENDS)}")
        effort = entry.get("effort")
        if effort is not None and effort not in EFFORTS:
            raise ConfigError(f"{where}: effort must be one of {', '.join(EFFORTS)}")
        if effort is not None and backend == "langchain":
            raise ConfigError(f"{where}: effort has no effect on a langchain profile; remove it")
        profiles[name] = AgentProfile(backend, model, _api_key(name, entry), effort)
    return profiles


def _verbs(
    raw: object | None, profiles: dict[str, AgentProfile]
) -> tuple[dict[str, str], dict[str, dict[str, object]]]:
    """The verb to profile name map, and the limits each verb table sets. A verb is a profile
    name, or a table with an optional `profile` and the `LIMIT_KEYS`."""
    if raw is None:
        raw = {} if len(profiles) > 1 else {"default": next(iter(profiles))}
    if not isinstance(raw, dict) or not all(isinstance(v, str | dict) for v in raw.values()):
        raise ConfigError(
            "[agents.verbs]: a table of verb = profile name strings (or verb tables) is required"
        )
    for verb in raw:
        if verb != "default" and verb not in run_names() | session_names():
            raise ConfigError(f"[agents.verbs]: unknown verb {verb!r}")
    tables = {verb: v for verb, v in raw.items() if isinstance(v, dict)}
    for verb, table in tables.items():
        where = f"[agents.verbs.{verb}]"
        if verb == "default" or verb in session_names():
            raise ConfigError(f"{where}: {verb} is a profile name, not a table")
        for key in table.keys() - {"profile", *RULE_KEYS}:
            raise ConfigError(f"{where}: unknown key {key!r}")
    verb_limits = {verb: _rules(t, f"[agents.verbs.{verb}]") for verb, t in tables.items()}
    raw = {v: (t.get("profile") if isinstance(t, dict) else t) for v, t in raw.items()}
    raw = {v: name for v, name in raw.items() if name is not None}
    for verb, name in raw.items():
        if name not in profiles:
            raise ConfigError(f"[agents.verbs]: {verb} names unknown profile {name!r}")
    if "default" not in raw:
        if len(profiles) > 1:
            raise ConfigError("[agents.verbs]: default is required with more than one profile")
        raw = {**raw, "default": next(iter(profiles))}
    return dict(raw), verb_limits


def _agents(
    data: dict[str, object],
) -> tuple[dict[str, AgentProfile], dict[str, str], dict[str, dict[str, object]]]:
    agents = data.get("agents")
    if isinstance(agents, dict) and "verbs" in agents and "profiles" not in agents:
        raise ConfigError("[agents.verbs] needs [agents.profiles]")
    if "models" in data:
        if isinstance(agents, dict) and "profiles" in agents:
            raise ConfigError("[agents.profiles] replaces [models]; keep one")
        raw_models = data["models"]
        if not isinstance(raw_models, dict) or not all(
            isinstance(k, str) and isinstance(v, str) for k, v in raw_models.items()
        ):
            raise ConfigError("[models]: a table of tier = model id strings is required")
        if "standard" not in raw_models:
            raise ConfigError("[models]: the key 'standard' is required")
        return (
            {DEFAULT_PROFILE: AgentProfile("claude", raw_models["standard"])},
            {"default": DEFAULT_PROFILE},
            {},
        )
    if not isinstance(agents, dict) or "profiles" not in agents:
        raise ConfigError("[agents.profiles]: required (or the older [models])")
    profiles = _profiles(agents["profiles"])
    return profiles, *_verbs(agents.get("verbs"), profiles)


def _types(
    raw: object | None, profiles: dict[str, AgentProfile]
) -> tuple[dict[str, str], dict[str, dict[str, object]]]:
    """`[agents.types]`: the profile name that each type names, and the limits that each
    type sets. A type table has an optional `profile` and the `LIMIT_KEYS`."""
    if raw is None:
        return {}, {}
    if not isinstance(raw, dict) or not all(isinstance(v, dict) for v in raw.values()):
        raise ConfigError("[agents.types]: a table of agent type tables is required")
    names: dict[str, str] = {}
    limits: dict[str, dict[str, object]] = {}
    for kind, table in raw.items():
        where = f"[agents.types.{kind}]"
        kinds = set(agent_types().values())
        if kind not in kinds:
            raise ConfigError(f"{where}: unknown agent type; use one of {sorted(kinds)}")
        for key in table.keys() - {"profile", *RULE_KEYS}:
            raise ConfigError(f"{where}: unknown key {key!r}")
        if "profile" in table:
            if not isinstance(table["profile"], str) or table["profile"] not in profiles:
                raise ConfigError(f"{where}: names unknown profile {table['profile']!r}")
            names[kind] = table["profile"]
        limits[kind] = _rules(table, where)
    return names, limits


def _limits(
    agents: dict[str, object],
    verb_limits: dict[str, dict[str, object]],
    type_limits: dict[str, dict[str, object]],
) -> dict[str, Limits]:
    """Per verb: its own table, else the table of its type, else `[agents]`, else the
    shipped limits."""
    shared = _rules(agents, "[agents]")
    types = agent_types()
    return {
        verb: replace(
            limits_for({}, verb),
            **_merged(  # type: ignore[arg-type]
                shared, type_limits.get(types.get(verb, ""), {}), verb_limits.get(verb, {})
            ),
        )
        # a session verb has no table of its own, but it takes the limits of its type
        for verb in ("default", *run_names(), *session_names())
    }


def _inside_git_repository(path: Path) -> bool:
    return any((parent / ".git").exists() for parent in (path, *path.parents))


def _sources(raw: object) -> tuple[dict[str, Path], dict[str, str]]:
    if not isinstance(raw, list) or not all(isinstance(entry, dict) for entry in raw):
        raise ConfigError("[[sources]]: an array of tables with name and path is required")
    sources: dict[str, Path] = {}
    refs: dict[str, str] = {}
    for entry in raw:
        name = entry.get("name")
        if not isinstance(name, str) or not SOURCE_NAME.fullmatch(name) or name in sources:
            raise ConfigError(f"source name {name!r} must match [a-z0-9][a-z0-9-]* and be unique")
        path = Path(_text(entry, "path")).expanduser()
        if not (path / ".git").exists():
            raise ConfigError(f"source {name!r}: {str(path)!r} is not the top of a Git repository")
        ref = entry.get("ref", "main")
        if not isinstance(ref, str) or not ref or ref.startswith("-") or ":" in ref or "\0" in ref:
            raise ConfigError(f"source {name!r}: ref must be a branch name")
        sources[name], refs[name] = path, ref
    return sources, refs


def _sextant(raw: object, profiles: dict[str, AgentProfile]) -> SextantSettings | None:
    """`[sextant]`: the command that runs Sextant, and the profile that `enrich` uses: a claude
    profile (subscription) or a langchain profile with an Anthropic model (API key)."""
    if raw is None:
        return None
    if not isinstance(raw, dict):
        raise ConfigError("[sextant]: a table is required")
    for key in raw.keys() - {"command", "profile"}:
        raise ConfigError(f"[sextant]: unknown key {key!r}")
    command = raw.get("command")
    if (
        not isinstance(command, list)
        or not command
        or not all(isinstance(c, str) and c for c in command)
    ):
        raise ConfigError("[sextant] command: a non-empty list of strings is required")
    argv = tuple(str(Path(c).expanduser()) if c.startswith("~") else c for c in command)
    name = raw.get("profile")
    if name is None:
        return SextantSettings(argv, None, None)
    if not isinstance(name, str) or name not in profiles:
        raise ConfigError(f"[sextant] profile: unknown profile {name!r}")
    p = profiles[name]
    if p.backend == "claude":
        return SextantSettings(argv, "subscription", p.model)
    if p.backend == "langchain" and p.model.startswith(("claude", "anthropic:")):
        return SextantSettings(argv, "api-key", p.model, p.api_key)
    raise ConfigError(
        f"[sextant] profile {name} must be a claude profile or a langchain profile"
        " with an Anthropic model"
    )


def _development(raw: object, profiles: dict[str, AgentProfile]) -> DevelopmentSettings | None:
    """`[development]`: where the clones of the coding runs are, and the profile of each tier
    in `[development.coder]`. With no table, development is not set up."""
    if raw is None:
        return None
    where = "[development]"
    if not isinstance(raw, dict):
        raise ConfigError(f"{where}: a table is required")
    for key in raw.keys() - {f.name for f in fields(DevelopmentSettings)}:
        raise ConfigError(f"{where}: unknown key {key!r}")
    try:
        work_dir = Path(_text(raw, "work_dir")).expanduser()
    except ConfigError as error:
        raise ConfigError(f"{where} {error}") from error
    if not work_dir.is_absolute():
        raise ConfigError(f"{where} work_dir: an absolute path is required")
    if _inside_git_repository(work_dir.resolve()):
        raise ConfigError(
            f"{where} work_dir {str(work_dir)!r} is inside a Git repository; "
            "choose a folder outside every repository"
        )
    parallel = raw.get("parallel", 2)
    if isinstance(parallel, bool) or not isinstance(parallel, int) or parallel < 1:
        raise ConfigError(f"{where} parallel: a positive integer is required")
    domains = raw.get("allowed_domains", list(DEFAULT_DOMAINS))
    if not isinstance(domains, list) or not all(isinstance(d, str) and d for d in domains):
        raise ConfigError(f"{where} allowed_domains: a list of host names is required")
    swift_temp_folder = raw.get("swift_temp_folder", True)
    app_tests = raw.get("app_tests_outside_sandbox", False)
    if not isinstance(swift_temp_folder, bool):
        raise ConfigError(f"{where} swift_temp_folder: true or false is required")
    if not isinstance(app_tests, bool):
        raise ConfigError(f"{where} app_tests_outside_sandbox: true or false is required")
    local_services = raw.get("local_services", False)
    if not isinstance(local_services, bool):
        raise ConfigError(f"{where} local_services: true or false is required")
    coder, at = raw.get("coder"), "[development.coder]"
    if not isinstance(coder, dict):
        raise ConfigError(f"{at}: a table of tier = profile name is required")
    for key in coder.keys() - set(TIERS):
        raise ConfigError(f"{at}: unknown key {key!r}")
    for tier in TIERS:
        name = coder.get(tier)
        if not isinstance(name, str):
            raise ConfigError(f"{at} {tier}: a profile name is required")
        if name not in profiles:
            raise ConfigError(f"{at} {tier}: unknown profile {name!r}")
        if profiles[name].backend != "claude":
            raise ConfigError(f"{at} {tier}: the profile {name} must have the backend claude")
    return DevelopmentSettings(
        work_dir,
        {t: coder[t] for t in TIERS},
        parallel,
        tuple(domains),
        _planted_bugs(raw.get("planted_bugs", {})),
        swift_temp_folder,
        app_tests,
        local_services,
    )


def _planted_bugs(raw: object) -> PlantedBugsSettings:
    """`[development.planted_bugs]`: each key is optional."""
    where = "[development.planted_bugs]"
    if not isinstance(raw, dict):
        raise ConfigError(f"{where}: a table is required")
    for key in raw.keys() - {f.name for f in fields(PlantedBugsSettings)}:
        raise ConfigError(f"{where}: unknown key {key!r}")
    severity = raw.get("severity", "important")
    if severity not in ("important", "nit", "off"):
        raise ConfigError(f'{where} severity: "important", "nit" or "off" is required')
    for key, value in raw.items():
        if key != "severity" and (
            isinstance(value, bool) or not isinstance(value, int) or value < 1
        ):
            raise ConfigError(f"{where} {key}: a positive integer is required")
    return PlantedBugsSettings(**raw)


TOKEN_COMMAND_SECONDS = 10
TRACKER_KEYS = {"host", "kind", "token_file", "token_command", "api_url"}


def _token(where: str, entry: dict[str, object], run_command: bool) -> str:
    """The token of a tracker, from `token_file` or `token_command`. An error names the host
    and never holds the token or the command output."""
    file, command = entry.get("token_file"), entry.get("token_command")
    if (file is None) == (command is None):
        raise ConfigError(f"{where}: exactly one of token_file or token_command is required")
    if file is not None:
        if not isinstance(file, str) or not file.strip():
            raise ConfigError(f"{where}: token_file must be a path")
        path = Path(file).expanduser()
        try:
            token = path.read_text(encoding="utf-8").strip()
        except (OSError, UnicodeDecodeError) as error:
            raise ConfigError(f"{where}: cannot read {str(path)!r}") from error
        if not token:
            raise ConfigError(f"{where}: {str(path)!r} is empty")
        return token
    if (
        not isinstance(command, list)
        or not command
        or not all(isinstance(c, str) and c for c in command)
    ):
        raise ConfigError(f"{where} token_command: a non-empty list of strings is required")
    if not run_command:  # a settings read or save only checks the shape
        return ""
    try:
        done = subprocess.run(
            command,
            capture_output=True,
            text=True,
            stdin=subprocess.DEVNULL,
            timeout=TOKEN_COMMAND_SECONDS,
            check=False,
        )
    except (OSError, subprocess.SubprocessError) as error:
        raise ConfigError(f"{where}: token_command cannot run ({type(error).__name__})") from None
    if done.returncode != 0:
        raise ConfigError(f"{where}: token_command failed (exit code {done.returncode})")
    if not done.stdout.strip():
        raise ConfigError(f"{where}: token_command output is empty")
    return done.stdout.strip()


def _trackers(raw: object, run_command: bool) -> dict[str, TrackerSettings]:
    """`[[trackers]]`: the hosts that Meridian files tickets in."""
    if raw is None:
        return {}
    if not isinstance(raw, list) or not all(isinstance(e, dict) for e in raw):
        raise ConfigError("[[trackers]]: an array of tables is required")
    trackers: dict[str, TrackerSettings] = {}
    for entry in raw:
        for key in entry.keys() - TRACKER_KEYS:
            raise ConfigError(f"[[trackers]]: unknown key {key!r}")
        host = entry.get("host")
        if not isinstance(host, str) or not host.strip():
            raise ConfigError("[[trackers]] host: a non-empty string is required")
        host = host.strip().lower()
        where = f"[[trackers]] {host}"
        kind = entry.get("kind")
        system = TICKET_SYSTEMS.get(kind) if isinstance(kind, str) else None
        if system is None:
            raise ConfigError(f"{where} kind: {' or '.join(TICKET_SYSTEMS)} is required")
        if host in trackers:
            raise ConfigError(f"{where}: the host is listed twice")
        api_url = entry.get("api_url")
        if api_url is None:
            api_url = system.api_url(host)
        elif not isinstance(api_url, str) or not api_url.startswith("https://"):
            raise ConfigError(f"{where} api_url: a link that starts with https:// is required")
        trackers[host] = TrackerSettings(
            host, system, api_url.rstrip("/"), _token(where, entry, run_command)
        )
    return trackers


def _secret_files(data: dict[str, Any]) -> tuple[Path, ...]:
    """The files of the keys and the tokens in `data`, which the readers accepted."""
    names = [p.get("api_key_file") for p in data.get("agents", {}).get("profiles", {}).values()]
    names += [t.get("token_file") for t in data.get("trackers", [])]
    return tuple(dict.fromkeys(Path(n).expanduser().absolute() for n in names if n is not None))


def load_config(path: Path) -> MeridianConfig:
    path = path.expanduser()
    try:
        text = path.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError) as error:
        raise ConfigError(f"cannot read {str(path)!r}: {error}") from error
    return parse_config(text, str(path), resolve_tokens=True)


def parse_config(text: str, where: str, *, resolve_tokens: bool = False) -> MeridianConfig:
    """The configuration in `text`; `where` is the path that an error names. A `token_command`
    runs only with `resolve_tokens` (`meridian serve` start): the settings page parses on every
    read and save, and a token is then empty."""
    try:
        data = tomllib.loads(text)
    except tomllib.TOMLDecodeError as error:
        raise ConfigError(f"{where!r} is not valid TOML: {error}") from error

    dsn = _text(data, "dsn")
    operator = _text(data, "operator")
    try:
        parse_operator(operator)
    except ValueError as error:
        raise ConfigError(f"operator: {error}") from error
    scratch_dir = Path(_text(data, "scratch_dir")).expanduser()
    if _inside_git_repository(scratch_dir.resolve()):
        raise ConfigError(
            f"scratch_dir {str(scratch_dir)!r} is inside a Git repository; "
            "choose a folder outside every repository"
        )
    profiles, verbs, verb_limits = _agents(data)
    agents = data.get("agents")
    if isinstance(agents, dict):
        for key in agents.keys() - AGENTS_KEYS:
            raise ConfigError(f"[agents]: unknown key {key!r}")
    # on by default (owner ruling 2026-12-01, docs/components/research.md §2, ruling 7)
    web_lookups = agents.get("web_lookups", True) if isinstance(agents, dict) else True
    if not isinstance(web_lookups, bool):
        raise ConfigError("[agents] web_lookups: true or false is required")
    research_skip = agents.get("research_skip", "ask") if isinstance(agents, dict) else "ask"
    if research_skip not in RESEARCH_SKIP_MODES:
        modes = ", ".join(RESEARCH_SKIP_MODES)
        raise ConfigError(f"[agents] research_skip: one of {modes} is required")
    delete_transcripts = (
        agents.get("delete_transcripts", False) if isinstance(agents, dict) else False
    )
    if not isinstance(delete_transcripts, bool):
        raise ConfigError("[agents] delete_transcripts: true or false is required")
    table = agents if isinstance(agents, dict) else {}
    consistency_pass = table.get("consistency_pass", True)
    if not isinstance(consistency_pass, bool):
        raise ConfigError("[agents] consistency_pass: true or false is required")
    rating_pass = table.get("rating_pass", False)
    if not isinstance(rating_pass, bool):
        raise ConfigError("[agents] rating_pass: true or false is required")
    explain_pass = table.get("explain_pass", False)
    if not isinstance(explain_pass, bool):
        raise ConfigError("[agents] explain_pass: true or false is required")
    completeness_pass = table.get("completeness_pass", False)
    if not isinstance(completeness_pass, bool):
        raise ConfigError("[agents] completeness_pass: true or false is required")
    examples_pass = table.get("examples_pass", True)
    if not isinstance(examples_pass, bool):
        raise ConfigError("[agents] examples_pass: true or false is required")
    owner_brief_pass = table.get("owner_brief_pass", True)
    if not isinstance(owner_brief_pass, bool):
        raise ConfigError("[agents] owner_brief_pass: true or false is required")
    appraisal = table.get("appraisal", True)
    if not isinstance(appraisal, bool):
        raise ConfigError("[agents] appraisal: true or false is required")
    improve_start = table.get("improve_start", "manual")
    if improve_start not in IMPROVE_STARTS:
        starts = ", ".join(IMPROVE_STARTS)
        raise ConfigError(f"[agents] improve_start: one of {starts} is required")
    prompt_chars = _limit(
        table.get("prompt_chars", DEFAULT_PROMPT_CHARS), "prompt_chars", "[agents]"
    )
    read_chars = _limit(table.get("read_chars", DEFAULT_READ_CHARS), "read_chars", "[agents]")
    type_profiles, type_limits = _types(table.get("types"), profiles)
    # a verb with no entry of its own takes the profile of its type
    verbs = {
        **{v: type_profiles[t] for v, t in agent_types().items() if t in type_profiles},
        **verbs,
    }
    limits = _limits(table, verb_limits, type_limits)
    portal_origin = data.get("portal_origin", DEFAULT_PORTAL_ORIGIN)
    if not isinstance(portal_origin, str) or not portal_origin:
        raise ConfigError("portal_origin: a non-empty string is required")
    sources, source_refs = _sources(data.get("sources", []))
    sextant = _sextant(data.get("sextant"), profiles)
    trackers = _trackers(data.get("trackers"), resolve_tokens)
    development = _development(data.get("development"), profiles)
    return MeridianConfig(
        dsn,
        operator,
        scratch_dir,
        profiles,
        verbs,
        portal_origin,
        sources,
        web_lookups,
        delete_transcripts,
        source_refs,
        prompt_chars,
        read_chars,
        limits,
        consistency_pass,
        rating_pass,
        explain_pass,
        completeness_pass,
        examples_pass,
        owner_brief_pass,
        appraisal,
        research_skip,
        sextant,
        trackers,
        development,
        improve_start=improve_start,
        improve_after=_count(table, "improve_after", ImprovementSettings.after, 1000),
        improve_rounds=_count(table, "improve_rounds", ImprovementSettings.rounds, 50),
        secret_files=_secret_files(data),
    )
