"""The switches and limits of the runs, as one object that the runner and its parts read."""

from collections.abc import Mapping
from dataclasses import dataclass, field

from meridian.application.assistants.budget import (
    DEFAULT_PROMPT_CHARS,
    DEFAULT_READ_CHARS,
    Limits,
)


@dataclass(frozen=True)
class RunnerSettings:
    """The switches and limits of the runs."""

    #: A verb whose profile can search gets the web search.
    web_lookups: bool = False
    #: The branch that a source is read at, by its name; a source not named is read at "main".
    source_refs: Mapping[str, str] = field(default_factory=dict)
    #: The prompt budget and the read budget of a run (None: no limit).
    prompt_chars: int | None = DEFAULT_PROMPT_CHARS
    read_chars: int | None = DEFAULT_READ_CHARS
    #: The limits of each verb ("default" for none); a verb not listed has its shipped ones.
    limits: Mapping[str, Limits] = field(default_factory=dict)
    #: The side passes: each switch turns one on.
    consistency_pass: bool = True
    rating_pass: bool = False
    explain_pass: bool = False
    completeness_pass: bool = False
    #: A review of an FRD shows surprising examples (MERIDIAN-295).
    examples_pass: bool = False
    owner_brief_pass: bool = False
    #: After a round, an agent says what each item was worth (MERIDIAN-256).
    appraisal: bool = True
    #: The research step's mode: `ask`, `rule` or `assisted` (research-skip spec).
    research_skip: str = "ask"
