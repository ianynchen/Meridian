"""`meridian.toml`: what `meridian serve` reads (journey slice 1, Task 7)."""

import tomllib
from dataclasses import dataclass, field
from pathlib import Path

from meridian.application.assistants.sources import SOURCE_NAME
from meridian.application.identity import operator as parse_operator

DEFAULT_CONFIG_PATH = Path("~/.config/meridian/meridian.toml")
DEFAULT_PORTAL_ORIGIN = "http://localhost:3000"


class ConfigError(ValueError):
    """The configuration file is missing, unreadable or wrong."""


@dataclass(frozen=True)
class MeridianConfig:
    dsn: str
    operator: str
    scratch_dir: Path
    models: dict[str, str]
    portal_origin: str = DEFAULT_PORTAL_ORIGIN
    sources: dict[str, Path] = field(default_factory=dict)


def _text(data: dict[str, object], key: str) -> str:
    value = data.get(key)
    if not isinstance(value, str) or not value.strip():
        raise ConfigError(f"{key}: a non-empty string is required")
    return value


def _inside_git_repository(path: Path) -> bool:
    return any((parent / ".git").exists() for parent in (path, *path.parents))


def _sources(raw: object) -> dict[str, Path]:
    if not isinstance(raw, list) or not all(isinstance(entry, dict) for entry in raw):
        raise ConfigError("[[sources]]: an array of tables with name and path is required")
    sources: dict[str, Path] = {}
    for entry in raw:
        name = entry.get("name")
        if not isinstance(name, str) or not SOURCE_NAME.fullmatch(name) or name in sources:
            raise ConfigError(f"source name {name!r} must match [a-z0-9][a-z0-9-]* and be unique")
        path = Path(_text(entry, "path")).expanduser()
        if not (path / ".git").exists():
            raise ConfigError(f"source {name!r}: {str(path)!r} is not the top of a Git repository")
        sources[name] = path
    return sources


def load_config(path: Path) -> MeridianConfig:
    path = path.expanduser()
    try:
        data = tomllib.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError) as error:
        raise ConfigError(f"cannot read {str(path)!r}: {error}") from error
    except tomllib.TOMLDecodeError as error:
        raise ConfigError(f"{str(path)!r} is not valid TOML: {error}") from error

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
    raw_models = data.get("models")
    if not isinstance(raw_models, dict) or not all(
        isinstance(k, str) and isinstance(v, str) for k, v in raw_models.items()
    ):
        raise ConfigError("[models]: a table of tier = model id strings is required")
    if "standard" not in raw_models:
        raise ConfigError("[models]: the key 'standard' is required")
    portal_origin = data.get("portal_origin", DEFAULT_PORTAL_ORIGIN)
    if not isinstance(portal_origin, str) or not portal_origin:
        raise ConfigError("portal_origin: a non-empty string is required")
    return MeridianConfig(
        dsn,
        operator,
        scratch_dir,
        dict(raw_models),
        portal_origin,
        _sources(data.get("sources", [])),
    )
