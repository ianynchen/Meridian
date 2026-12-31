"""GET and PUT /settings: the settings page's API, over a port the CLI implements."""

from typing import Any, Literal, Protocol

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, ConfigDict, StrictBool

from meridian.adapters.api.schemas import ErrorOut

Limit = int | Literal["none"] | None  # None: not set (the key is not in the file)

_READ_ONLY = ("dsn", "operator", "portal_origin")
#: Keys of `SettingsOut` that the server computes; a client may send them back by mistake.
_COMPUTED = ("in_effect", "verb_types")


class LimitsBody(BaseModel):
    time_cap_seconds: Limit = None
    tool_calls: Limit = None
    max_attempts: Limit = None
    prompt_chars: Limit = None
    read_chars: Limit = None
    input_tokens: Limit = None
    output_tokens: Limit = None


class SwitchesBody(BaseModel):
    web_lookups: bool
    research_skip: Literal["ask", "rule", "assisted"]
    consistency_pass: bool
    rating_pass: bool
    explain_pass: bool
    completeness_pass: bool
    examples_pass: bool
    owner_brief_pass: bool
    appraisal: bool
    delete_transcripts: bool
    improve_start: Literal["manual", "automatic"]
    improve_after: int
    improve_rounds: int


class ProfileBody(BaseModel):
    name: str
    backend: str
    model: str
    effort: str | None = None
    api_key_file: str | None = None


class LayerBody(BaseModel):
    profile: str | None = None
    limits: LimitsBody | None = None  # None: no limits table (`default`, session verbs)


class SourceBody(BaseModel):
    name: str
    path: str
    ref: str = "main"


class DevelopmentBody(BaseModel):
    """The keys of `[development]` that the page changes; the others stay in the file only."""

    swift_temp_folder: bool
    #: An answer always has it. None in a save (a client from before the key): change nothing.
    app_tests_outside_sandbox: StrictBool | None = None
    local_services: StrictBool | None = None  # None as above


class SettingsBody(BaseModel):
    version: str
    agents: SwitchesBody
    shared_limits: LimitsBody
    profiles: list[ProfileBody]
    types: dict[str, LayerBody]
    verbs: dict[str, LayerBody]
    sources: list[SourceBody]
    scratch_dir: str
    #: None in an answer: development is not set up. None in a save: change nothing.
    development: DevelopmentBody | None = None


class SettingsIn(SettingsBody):
    model_config = ConfigDict(extra="allow")


class InEffect(BaseModel):
    value: str
    source: str  # "verb", "type <type>", "[agents]", "default" or "shipped"


class VerbInEffect(BaseModel):
    profile: InEffect
    limits: dict[str, InEffect]


class SettingsOut(SettingsBody):
    operator: str
    portal_origin: str
    in_effect: dict[str, VerbInEffect]
    #: The agent type of each run and session verb (read-only), so the page can group them.
    verb_types: dict[str, str]


class SettingsPort(Protocol):
    async def read(self) -> SettingsOut: ...

    async def save(self, edits: SettingsIn) -> SettingsOut: ...


class SettingsConflict(Exception):
    """meridian.toml changed after the page read it."""


class SettingsRefused(Exception):
    """The reader refused the edit; `str(exc)` is its message."""


_ERRORS: dict[int | str, dict[str, Any]] = {code: {"model": ErrorOut} for code in (400, 404, 409)}


def settings_router(port: SettingsPort | None) -> APIRouter:
    router = APIRouter()

    def need() -> SettingsPort:
        if port is None:
            raise HTTPException(404, "Settings are not available in this process")
        return port

    @router.get("/settings", responses=_ERRORS, summary="The settings in meridian.toml")
    async def get_settings() -> SettingsOut:
        return await need().read()

    @router.put("/settings", responses=_ERRORS, summary="Save settings to meridian.toml")
    async def put_settings(edits: SettingsIn) -> SettingsOut:
        target = need()
        if edits.model_extra:
            raise SettingsRefused(
                "; ".join(
                    f"{key} is changed only in meridian.toml"
                    if key in _READ_ONLY
                    else f"{key} is read-only"
                    if key in _COMPUTED
                    else f"unknown setting {key}"
                    for key in edits.model_extra
                )
            )
        return await target.save(edits)

    return router
