"""The table of the agent's actions: the names, agent types, words and limits of each."""

from collections.abc import Mapping

from meridian.application.assistants.actions.base import Action, WritingAction
from meridian.application.assistants.actions.design import DESIGN
from meridian.application.assistants.actions.details import DESIGN_DETAILS
from meridian.application.assistants.actions.low_level import LOW_LEVEL_DESIGN
from meridian.application.assistants.actions.plans import PLAN, PLAN_FIX
from meridian.application.assistants.actions.writing import DESCRIBE, DETAIL, OPTIONS, REVISE
from meridian.application.assistants.budget import Limits
from meridian.application.authoring.plan_review import SYSTEM_REVIEW_VERB
from meridian.application.authoring.research import RESEARCH_SKIP_VERB, RESEARCH_VERB

_ENTRIES = (
    Action(name="draft", agent_type="drafter", doing="drafting", noun="draft"),
    Action(name="extract", agent_type="drafter", doing="extracting features", noun="extraction"),
    DETAIL,
    OPTIONS,
    DESIGN,
    DESIGN_DETAILS,
    LOW_LEVEL_DESIGN,
    PLAN,
    REVISE,
    PLAN_FIX,
    Action(name="review", agent_type="reviewer", doing="reviewing", noun="review"),
    # of a low-level TDD (the planner) and of a plan (the coding agent, one for each work order)
    Action(
        name="builder",
        agent_type="reviewer",
        doing="listing what a builder would have to guess",
        noun="builder pass",
        next_follows=True,
    ),
    # the sessions of the builder run on a plan
    Action(name="executor", agent_type="reviewer", kind="session"),
    Action(
        name="consistency",
        agent_type="reviewer",
        doing="checking the round's changes against the document",
        noun="consistency pass",
        next_follows=True,
    ),
    # the review of all plans of a TDD
    Action(
        name=SYSTEM_REVIEW_VERB,
        agent_type="reviewer",
        doing="reviewing all plans",
        noun="all-plans review",
    ),
    Action(name="rate", agent_type="reviewer", kind="session"),
    Action(name="complete", agent_type="reviewer", kind="session"),
    # the surprising results of an FRD (MERIDIAN-295)
    Action(name="examples", agent_type="reviewer", kind="session"),
    Action(
        name="decisions",
        agent_type="recorder",
        doing="recording the decisions",
        noun="decision records",
    ),
    Action(name="explain", agent_type="recorder", kind="session"),
    Action(name="owner_brief", agent_type="recorder", kind="session"),
    DESCRIBE,
    # each subject session of a research run
    Action(name=RESEARCH_VERB, agent_type="researcher", doing="researching", noun="research"),
    # the check run of the Research section (research.md §4.5)
    Action(
        name=RESEARCH_SKIP_VERB,
        agent_type="researcher",
        doing="checking which research is needed",
        noun="research check",
    ),
    # after a round: what the agents' items were worth (MERIDIAN-256)
    Action(name="appraise", agent_type="reviewer", kind="session"),
    # which known defects a replayed review found (MERIDIAN-259)
    Action(name="match-defects", agent_type="reviewer", kind="session"),
    # a new text of a prompt, from the faults of its reviews (MERIDIAN-259)
    Action(name="improve", agent_type="editor", kind="session"),
    # the check command that a scan proposes (MERIDIAN-151)
    Action(name="check-propose", agent_type="researcher", kind="session"),
    # the one-time pass over the not-pinned decisions (MERIDIAN-234)
    Action(name="pin-propose", agent_type="recorder", kind="session"),
    Action(name="lookup", agent_type="researcher", doing="looking up a fact", noun="lookup"),
    # its profile comes from `[development.coder]`, by tier
    Action(
        name="code",
        agent_type="coder",
        kind="development",
        limits=Limits(time_cap_seconds=3600.0, tool_calls=400),
    ),
    Action(
        name="code-review",
        agent_type="reviewer",
        kind="development",
        limits=Limits(tool_calls=150),
        configurable=False,
    ),
)

ACTIONS: dict[str, Action] = {action.name: action for action in _ENTRIES}


def writing(verb: str) -> WritingAction:
    """The entry of `verb` with its steps. Raises `ValueError` for any other action."""
    action = ACTIONS.get(verb)
    if not isinstance(action, WritingAction):
        raise ValueError(f"{verb} is not a writing action")  # noqa: TRY004 - a wrong name
    return action


def limits_for(table: Mapping[str, Limits], verb: str | None) -> Limits:
    """The limits of `verb` in `table`, else the shipped ones."""
    verb = verb or "default"
    if limits := table.get(verb):
        return limits
    action = ACTIONS.get(verb)
    return action.limits if action else Limits()


def words(verb: str) -> tuple[str, str]:
    """The `doing` and `noun` of `verb`; its own name when the table has none (an old run)."""
    action = ACTIONS.get(verb)
    if action and action.doing:
        return action.doing, action.noun
    name = verb.replace("-", " ")
    return f"working ({name})", name


def next_follows(verb: str) -> bool:
    """Whether `RunCoordinator` starts the next run by itself after a run of `verb`."""
    action = ACTIONS.get(verb)
    return bool(action and action.next_follows)


def is_run(verb: str) -> bool:
    """Whether `verb` can have a run row."""
    action = ACTIONS.get(verb)
    return bool(action and action.kind == "run")


# Functions, not constants: a test that adds an entry sees it.
def run_names() -> frozenset[str]:
    """The names that `[agents.verbs]` can give a table of limits."""
    return frozenset(
        a.name for a in ACTIONS.values() if a.configurable and a.kind in ("run", "development")
    )


def session_names() -> frozenset[str]:
    """The sessions inside a run (no run row has them): a profile name only, no limits table."""
    return frozenset(a.name for a in ACTIONS.values() if a.kind == "session")


def agent_types() -> dict[str, str]:
    """The agent type of each name of `run_names` and `session_names`, in the table's order:
    `[agents.types.<type>]` sets the profile and the limits of all its names at one place."""
    names = run_names() | session_names()
    return {name: a.agent_type for name, a in ACTIONS.items() if name in names}
