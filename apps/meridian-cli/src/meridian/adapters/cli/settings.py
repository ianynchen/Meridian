"""`meridian.toml` as the settings of the portal's Settings page: the port `SettingsPort`."""

import hashlib
from collections.abc import Callable
from pathlib import Path
from typing import Any

import tomlkit

from meridian.adapters.api.settings import (
    InEffect,
    LayerBody,
    LimitsBody,
    ProfileBody,
    SettingsOut,
    SettingsRefused,
    SourceBody,
    SwitchesBody,
    VerbInEffect,
)
from meridian.adapters.cli.config import (
    AGENT_TYPES,
    LIMIT_KEYS,
    RUN_VERBS,
    SESSION_VERBS,
    VERB_TYPES,
    ConfigError,
    MeridianConfig,
    parse_config,
)

#: What a save calls with the new configuration (Task 3).
Apply = Callable[[MeridianConfig], None]


def version_of(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _table(value: object) -> dict[str, Any]:
    return value if isinstance(value, dict) else {}


def _limits(table: dict[str, Any]) -> LimitsBody:
    return LimitsBody(**{k: table[k] for k in LIMIT_KEYS if k in table})


def _shown(value: float | None) -> str:
    if value is None:
        return "no limit"
    return str(int(value)) if float(value).is_integer() else str(value)


class SettingsFile:
    """The settings in `meridian.toml`, at `path`."""

    def __init__(self, path: Path, apply: Apply) -> None:
        self._path = path.expanduser()
        self._apply = apply

    async def read(self) -> SettingsOut:
        try:
            data = self._path.read_bytes()
            text = data.decode("utf-8")
            cfg = parse_config(text, str(self._path))
        except (OSError, UnicodeDecodeError, ConfigError) as error:
            raise SettingsRefused(str(error)) from error
        return _settings(tomlkit.parse(text).unwrap(), cfg, version_of(data))


def _settings(raw: dict[str, Any], cfg: MeridianConfig, version: str) -> SettingsOut:
    """`raw` gives the file's own value at each layer; `cfg` gives the value in effect."""
    agents = _table(raw.get("agents"))
    types = {kind: _table(_table(agents.get("types")).get(kind)) for kind in sorted(AGENT_TYPES)}
    entries = _table(agents.get("verbs"))
    verb_tables = {v: _table(entries.get(v)) for v in RUN_VERBS}

    def own_profile(verb: str) -> str | None:
        entry = entries.get(verb)
        return entry.get("profile") if isinstance(entry, dict) else entry

    raw_profiles = _table(agents.get("profiles"))
    profiles = (
        [ProfileBody(name=name, **entry) for name, entry in raw_profiles.items()]
        if raw_profiles  # an older `[models]` file: the one profile that the reader makes
        else [
            ProfileBody(name=name, backend=p.backend, model=p.model, effort=p.effort)
            for name, p in cfg.profiles.items()
        ]
    )

    def in_effect(verb: str) -> VerbInEffect:
        kind = VERB_TYPES[verb]
        if own_profile(verb) is not None:
            profile_source = "verb"
        elif "profile" in types[kind]:
            profile_source = f"type {kind}"
        else:
            profile_source = "default"
        limits = {}
        for key in LIMIT_KEYS:
            if key in verb_tables.get(verb, {}):
                source = "verb"
            elif key in types[kind]:
                source = f"type {kind}"
            elif key in agents:
                source = "[agents]"
            else:
                source = "shipped"
            limits[key] = InEffect(value=_shown(getattr(cfg.limits[verb], key)), source=source)
        return VerbInEffect(
            profile=InEffect(
                value=cfg.verbs.get(verb, cfg.verbs["default"]), source=profile_source
            ),
            limits=limits,
        )

    return SettingsOut(
        version=version,
        agents=SwitchesBody(
            web_lookups=cfg.web_lookups,
            research_skip=cfg.research_skip,  # type: ignore[arg-type]  # the reader checked it
            consistency_pass=cfg.consistency_pass,
            rating_pass=cfg.rating_pass,
            explain_pass=cfg.explain_pass,
            completeness_pass=cfg.completeness_pass,
            owner_brief_pass=cfg.owner_brief_pass,
            delete_transcripts=cfg.delete_transcripts,
        ),
        shared_limits=_limits(agents),
        profiles=profiles,
        types={
            kind: LayerBody(profile=t.get("profile"), limits=_limits(t))
            for kind, t in types.items()
        },
        verbs={
            verb: LayerBody(
                profile=own_profile(verb),
                limits=_limits(verb_tables[verb]) if verb in RUN_VERBS else None,
            )
            for verb in ("default", *sorted(RUN_VERBS), *sorted(SESSION_VERBS))
        },
        sources=[SourceBody(**entry) for entry in raw.get("sources", [])],
        scratch_dir=raw["scratch_dir"],
        operator=cfg.operator,
        portal_origin=cfg.portal_origin,
        in_effect={verb: in_effect(verb) for verb in sorted(RUN_VERBS | SESSION_VERBS)},
    )
