"""What one entry of the table of actions states."""

from dataclasses import dataclass, field
from typing import Literal

from meridian.application.assistants.budget import Limits

#: "run": it has a run row. "session": a session inside a run. "development": the coding loop.
Kind = Literal["run", "session", "development"]


@dataclass(frozen=True, kw_only=True)
class Action:
    name: str
    #: The job that the agent of the action does (MERIDIAN-25).
    agent_type: str
    kind: Kind = "run"
    doing: str = ""  # "The agent is <doing>…"
    noun: str = ""  # "The <noun> failed: …"
    limits: Limits = field(default_factory=Limits)  # the shipped ones
    next_follows: bool = False  # the runner starts the next run by itself
    configurable: bool = True  # False: `[agents.verbs.<name>]` is refused
