"""`meridian.toml` as the settings of the portal's Settings page: the port `SettingsPort`."""

import asyncio
import hashlib
import os
import shutil
import tempfile
from collections.abc import Awaitable, Callable
from pathlib import Path
from typing import Any

import tomlkit
from tomlkit.container import Container
from tomlkit.items import InlineTable, Table

from meridian.adapters.api.settings import (
    DevelopmentBody,
    InEffect,
    LayerBody,
    LimitsBody,
    ProfileBody,
    SettingsConflict,
    SettingsIn,
    SettingsOut,
    SettingsRefused,
    SourceBody,
    SwitchesBody,
    VerbInEffect,
)
from meridian.adapters.cli.config import (
    LIMIT_KEYS,
    ConfigError,
    MeridianConfig,
    parse_config,
)
from meridian.application.assistants.actions.table import (
    agent_types,
    run_names,
    session_names,
)

#: What a save calls with the new configuration.
Apply = Callable[[MeridianConfig], Awaitable[None]]
#: Why the running service does not take the new configuration now; None when it does.
Refusal = Callable[[MeridianConfig], str | None]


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

    def __init__(self, path: Path, apply: Apply, refusal: Refusal = lambda _: None) -> None:
        self._path = path.expanduser()
        self._apply = apply
        self._refusal = refusal
        self._lock = asyncio.Lock()

    async def read(self) -> SettingsOut:
        data = self._bytes()
        text, cfg = self._parse(data)
        return _settings(tomlkit.parse(text).unwrap(), cfg, version_of(data))

    async def save(self, edits: SettingsIn) -> SettingsOut:
        """Write the values of `edits` that differ from the file's, after the reader accepts
        them; then give the new configuration to `apply`, also when the file does not change:
        what runs can differ from the file after an edit by hand."""
        async with self._lock:
            data = self._bytes()
            if version_of(data) != edits.version:
                raise SettingsConflict()
            names = [p.name for p in edits.profiles]
            for name in names:
                if names.count(name) > 1:  # one table per name: the second would overwrite
                    raise SettingsRefused(f"two profiles are named {name}")
            text, cfg = self._parse(data)
            doc = tomlkit.parse(text)
            _write(doc, edits, _settings(doc.unwrap(), cfg, edits.version))
            new_text = doc.as_string()
            try:
                new_cfg = parse_config(new_text, str(self._path))
            except ConfigError as error:
                raise SettingsRefused(str(error)) from error
            if (reason := self._refusal(new_cfg)) is not None:
                raise SettingsRefused(reason)
            try:  # the reader does not check it; the new runner's build would fail after the write
                new_cfg.scratch_dir.mkdir(parents=True, exist_ok=True)
            except OSError as error:
                path = str(new_cfg.scratch_dir)
                raise SettingsRefused(f"scratch_dir {path!r} cannot be made: {error}") from error
            if new_text != text:
                _replace(self._path.resolve(), new_text.encode("utf-8"))
            await self._apply(new_cfg)  # an error here leaves the new file (a known issue)
            return await self.read()

    def _bytes(self) -> bytes:
        try:
            return self._path.read_bytes()
        except OSError as error:
            raise SettingsRefused(str(error)) from error

    def _parse(self, data: bytes) -> tuple[str, MeridianConfig]:
        try:
            text = data.decode("utf-8")
            return text, parse_config(text, str(self._path))
        except (UnicodeDecodeError, ConfigError) as error:
            raise SettingsRefused(str(error)) from error


def _replace(real: Path, data: bytes) -> None:
    """Write `data` to `real` at once: a temp file beside it, with its mode, then a rename."""
    fd, tmp = tempfile.mkstemp(dir=real.parent, prefix=f".{real.name}.")
    try:
        with os.fdopen(fd, "wb") as file:
            file.write(data)
            file.flush()
            os.fsync(file.fileno())
        shutil.copymode(real, tmp)  # the file holds the DSN: a 0600 file stays 0600
        os.replace(tmp, real)
    except BaseException:
        Path(tmp).unlink(missing_ok=True)
        raise


def _child(parent: Any, key: str, super_table: bool = False) -> Any:
    """The table `key` of `parent`; made when it is not there."""
    if key not in parent:
        parent[key] = tomlkit.table(is_super_table=super_table)
    return parent[key]


def _put(table: Any, key: str, new: object, old: object) -> None:
    """Set `key` to `new` only when it differs from `old`; `None` removes the key."""
    if new == old:
        return
    if new is None:
        table.pop(key, None)
    else:
        table[key] = new


def _put_limits(table: Any, new: LimitsBody | None, old: LimitsBody | None) -> None:
    new_values = (new or LimitsBody()).model_dump()
    old_values = (old or LimitsBody()).model_dump()
    for key in LIMIT_KEYS:
        _put(table, key, new_values[key], old_values[key])


#: The parts of the settings that live in `[agents]`.
_AGENTS_FIELDS = ("agents", "shared_limits", "profiles", "types", "verbs")


def _write(doc: Container, edits: SettingsIn, old: SettingsOut) -> None:
    """Change `doc` where `edits` differ from `old`, the settings that `doc` holds now."""
    _put(doc, "scratch_dir", edits.scratch_dir, old.scratch_dir)
    _write_sources(doc, edits, old)
    _write_development(doc, edits.development, old.development)
    if all(getattr(edits, f) == getattr(old, f) for f in _AGENTS_FIELDS):
        return  # so an older `[models]` file with no edit here gets no `[agents]` table
    agents = _child(doc, "agents")
    for key, value in edits.agents.model_dump().items():
        _put(agents, key, value, getattr(old.agents, key))
    _put_limits(agents, edits.shared_limits, old.shared_limits)
    _write_profiles(agents, edits.profiles, old.profiles)
    for kind, layer in edits.types.items():
        before = old.types.get(kind, LayerBody())
        if layer == before:
            continue
        types = _child(agents, "types", super_table=True)
        made = kind not in types
        table = _child(types, kind)
        _put(table, "profile", layer.profile, before.profile)
        _put_limits(table, layer.limits, before.limits)
        if not table:
            del agents["types"][kind]
        elif made:
            table.add(tomlkit.nl())  # a blank line before the next table
    for verb, layer in edits.verbs.items():
        if layer != old.verbs.get(verb, LayerBody()):
            _write_verb(_child(agents, "verbs"), verb, layer)


def _write_profiles(agents: Any, new: list[ProfileBody], old: list[ProfileBody]) -> None:
    before = {p.name: p for p in old}
    after = {p.name: p for p in new}
    if before == after:
        return
    table = _child(agents, "profiles", super_table=True)
    for name in before.keys() - after.keys():
        table.pop(name, None)
    for name, profile in after.items():
        if profile == before.get(name):
            continue
        made = name not in table
        entry = _child(table, name)
        own = entry.unwrap()
        for key, value in profile.model_dump(exclude={"name"}).items():
            _put(entry, key, value, own.get(key))
        if made:
            entry.add(tomlkit.nl())  # a blank line before the next table


def _write_verb(verbs: Any, verb: str, layer: LayerBody) -> None:
    """A verb with a profile only stays (or becomes) `verb = "name"`; a verb with a limit,
    or a verb that is a table in the file, is a table."""
    entry = verbs.get(verb)
    limits = (layer.limits or LimitsBody()).model_dump()
    if isinstance(entry, Table | InlineTable):
        own = entry.unwrap()
        _put(entry, "profile", layer.profile, own.get("profile"))
        for key in LIMIT_KEYS:
            _put(entry, key, limits[key], own.get(key))
        if not entry:
            del verbs[verb]
    elif any(value is not None for value in limits.values()):
        table = tomlkit.table()
        if layer.profile is not None:
            table["profile"] = layer.profile
        for key in LIMIT_KEYS:
            if limits[key] is not None:
                table[key] = limits[key]
        table.add(tomlkit.nl())  # a blank line before the next table
        verbs.pop(verb, None)  # a new key, so tomlkit puts the table after the plain keys
        verbs[verb] = table
    else:
        _put(verbs, verb, layer.profile, entry)


def _write_development(
    doc: Container, new: DevelopmentBody | None, old: DevelopmentBody | None
) -> None:
    if new is None:  # also a client that does not know the key
        return
    if old is None:
        raise SettingsRefused("development is not set up in meridian.toml")
    for key, value in new.model_dump(exclude_none=True).items():
        _put(doc["development"], key, value, getattr(old, key))


def _write_sources(doc: Container, edits: SettingsIn, old: SettingsOut) -> None:
    if edits.sources == old.sources:
        return
    if not edits.sources:
        doc.pop("sources", None)
        return
    array = tomlkit.aot()
    for source in edits.sources:
        table = tomlkit.table()
        table["name"] = source.name
        table["path"] = source.path
        if source.ref != "main":
            table["ref"] = source.ref
        array.append(table)
    doc["sources"] = array  # in place of the old array, when there is one


def _settings(raw: dict[str, Any], cfg: MeridianConfig, version: str) -> SettingsOut:
    """`raw` gives the file's own value at each layer; `cfg` gives the value in effect."""
    runs, sessions, verb_types = run_names(), session_names(), agent_types()
    agents = _table(raw.get("agents"))
    types = {
        kind: _table(_table(agents.get("types")).get(kind))
        for kind in sorted(set(verb_types.values()))
    }
    entries = _table(agents.get("verbs"))
    verb_tables = {v: _table(entries.get(v)) for v in runs}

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
        kind = verb_types[verb]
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
            examples_pass=cfg.examples_pass,
            owner_brief_pass=cfg.owner_brief_pass,
            appraisal=cfg.appraisal,
            delete_transcripts=cfg.delete_transcripts,
            improve_start=cfg.improve_start,  # type: ignore[arg-type]  # the reader checked it
            improve_after=cfg.improve_after,
            improve_rounds=cfg.improve_rounds,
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
                limits=_limits(verb_tables[verb]) if verb in runs else None,
            )
            for verb in ("default", *sorted(runs), *sorted(sessions))
        },
        sources=[SourceBody(**entry) for entry in raw.get("sources", [])],
        scratch_dir=raw["scratch_dir"],
        development=(
            DevelopmentBody(
                swift_temp_folder=cfg.development.swift_temp_folder,
                app_tests_outside_sandbox=cfg.development.app_tests_outside_sandbox,
                local_services=cfg.development.local_services,
            )
            if cfg.development
            else None
        ),
        operator=cfg.operator,
        portal_origin=cfg.portal_origin,
        in_effect={verb: in_effect(verb) for verb in sorted(runs | sessions)},
        verb_types=verb_types,
    )
