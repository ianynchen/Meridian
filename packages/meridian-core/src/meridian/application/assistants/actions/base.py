"""What one entry of the table of actions states: its data (`Action`) and, for an action that
suggests changes to a document, its steps (`WritingAction`).

A new writing action is one `WritingAction` in the table. Each step has a default, the
behaviour of `revise`, so an action with no rule of its own gives only its data. An action with
a rule is a subclass that overrides the step that the rule belongs to.
"""

from collections.abc import Awaitable, Callable, Mapping, Sequence
from dataclasses import dataclass, field
from typing import Literal
from uuid import UUID

from meridian.application.assistants.budget import Limits
from meridian.application.assistants.groups import Group
from meridian.application.authoring import AuthoringService
from meridian.application.identity import agent
from meridian.application.ports import DocumentRow, RunRow, ThreadRow
from meridian.domain.authoring import StoredContent
from meridian.domain.docmodel import Declaration, DocFinding, DocumentType, ReviewItem

#: "run": it has a run row. "session": a session inside a run. "development": the coding loop.
Kind = Literal["run", "session", "development"]

#: One suggestion of an answer: its reason and its changes.
type Suggestion = tuple[str, Sequence[Mapping[str, object]]]

#: The id of a TDD -> component id -> its repo in Systems, only the known ones: `systems` is a
#: higher layer, so the runner gets the function when it is made.
type ComponentRepos = Callable[[UUID], Awaitable[Mapping[str, str]]]


@dataclass(frozen=True, kw_only=True)
class Action:
    name: str
    #: The job that the agent of the action does (MERIDIAN-25).
    agent_type: str
    kind: Kind = "run"
    doing: str = ""  # "The agent is <doing>…"
    noun: str = ""  # "The <noun> failed: …"
    limits: Limits = field(default_factory=Limits)  # the shipped ones
    next_follows: bool = False  # `RunCoordinator` starts the next run by itself
    configurable: bool = True  # False: `[agents.verbs.<name>]` is refused


@dataclass(frozen=True)
class StartContext:
    """What the steps of a start read: the document at its latest revision, before any run
    exists. Nothing holds the document yet: the run lock comes after these steps."""

    service: AuthoringService
    declaration: Declaration
    document: DocumentRow
    doc_type: DocumentType
    stored: StoredContent | None  # None: the document has no revision
    #: The open items that the document raised on its ancestors, as JSON.
    routed_items: Callable[[], Awaitable[str]]
    #: Why the integration plan of the TDD with this id cannot be written now, or None.
    integration_refusal: Callable[[UUID], Awaitable[str | None]]
    component_repos: ComponentRepos | None = None  # None: the runner does not know the repos

    @property
    def structured(self) -> Mapping[str, Sequence[Mapping[str, object]]]:
        """The items of each section; empty when the document has no revision."""
        return {} if self.stored is None else self.stored.structured


@dataclass
class RunContext:
    """One writing run, as its first prompt read it. The run lock refuses every other writer of
    the document until the run ends, so a step may use these values after each turn. Other
    documents, such as the parent, can change: read them from `service` when a step needs them."""

    service: AuthoringService
    declaration: Declaration
    run: RunRow
    document: DocumentRow
    doc_type: DocumentType
    stored: StoredContent
    #: The prompt part with the open items that the document raised on its ancestors.
    parent_items: Callable[[], Awaitable[str]]
    phase: str = ""  # what `phase_of` gave; "" for an action with no phases
    threads: Sequence[ThreadRow] = ()  # every item of the document
    #: A round sets it in `prompt_parts`: the group of every Design Decision. The agent then
    #: answers for that group, with quotes, and the shared coherence check does not run.
    decision_group: Group | None = None
    component_repos: ComponentRepos | None = None  # as in `StartContext`


@dataclass
class Answer:
    """What one turn of the agent gave. `check` may change it: what is in `suggestions` and
    `items` after the checks is what `save` stores. The shared run adds items of its own after
    `check`: those of `own_items`, the conflicts that the owner chose, and the tool limit."""

    output: Mapping[str, object]
    suggestions: list[Suggestion]
    items: list[ReviewItem]
    calls: ReviewItem | None = None  # the one of `items` that is the list "The agent's calls"


def scope_findings(
    ctx: RunContext, sections: Sequence[str], key: str, suggestions: Sequence[Suggestion]
) -> list[DocFinding]:
    """The findings (`{key}-scope`) of each change outside `sections` and the gate sections (a
    missing fact is an Open Questions entry; owner ruling, 2026-11-17)."""
    allowed = [s for s in ctx.doc_type.sections if s.id in sections or s.role == "gate"]
    titles = [s.title for s in allowed]
    scope = " and ".join([", ".join(titles[:-1]), titles[-1]] if len(titles) > 1 else titles)
    article = "an" if key[0] in "aeiou" else "a"
    who = "a round that asks" if key.endswith("-round") else f"{article} {key} run"
    return [
        DocFinding(
            code=f"{key}-scope",
            section=str(change.get("section")),
            item=None,
            field=None,
            message=f"{who} changes only {scope}",
        )
        for _, changes in suggestions
        for change in changes
        if change.get("section") not in {s.id for s in allowed}
    ]


@dataclass(frozen=True, kw_only=True)
class WritingAction(Action):
    """An action that suggests changes to a document: its data and its steps. The shared run
    (`_ReviseRuns.run_revise`) calls the steps. An entry is one object for all runs, so a step
    keeps nothing on `self`; what a run has read is in its `RunContext`.

    The start, when the owner presses the button (`DraftRunner.start_action`): `refusal`, then
    `start_note`; then the run exists. An action that needs a value from its caller, such as
    the owner's words for `revise`, has a start method of its own in the runner, and these two
    steps are not called.

    The first prompt: `phase_of`, then `prompt_parts`. After each turn: `check`, then
    `own_items`. Then `save`, only when no check, the shared ones included, found a problem;
    else the findings go back to the agent, which answers again."""

    #: Gives the note of a run, the text that asks the agent for the work, when it is the same
    #: for every document. A function, called at each start: the run records the prompt files
    #: that it reads. None: the action has its own `start_note`, or its caller gives the note.
    note: Callable[[], str] | None = None
    #: The sections that the action may change, besides the gate sections; None: every section.
    scope: tuple[str, ...] | None = None
    #: The output schema of the session; "design" adds the closes and the replies of a round.
    form: Literal["revise", "design"] = "revise"
    web: bool = False  # the session gets the open web search, when the settings permit it
    sources_part: bool = True  # False: the note of the action lists the sources itself
    #: The run describes the code: it may change only the section Current Architecture
    #: (`check_evidence(describe=…)`). The entries of that section need evidence in every run.
    evidence_required: bool = False
    #: The codes of the save's own findings that `check` already gives in full.
    gap_codes: frozenset[str] = frozenset()

    async def refusal(self, start: StartContext) -> str | None:
        """May the action start on this document now? None: yes; else the reason, which the
        owner reads as the answer to the button. Called first at a start, before the run is
        stored. When more than one reason holds, give the one that the owner must act on
        first. Not for this step: a document with no revision (`start.structured` is empty
        then) and one that another run works on; the start refuses both after the two steps."""
        return None

    async def start_note(self, start: StartContext) -> str:
        """What is the agent asked to do? Called once at a start, after `refusal` gave no
        reason; the answer goes into the first prompt. The default is `note()`. Override it
        when the note depends on the document, such as the checks of its type."""
        if self.note is None:
            raise ValueError(f"{self.name} needs a note")
        return self.note()

    def phase_of(self, ctx: RunContext) -> str:
        """Which phase does the content ask for? Called once, for the first prompt, before any
        part is built; the answer is `ctx.phase` from then on. "" is no phase; "rounds" is a
        round that asks the owner. In any other phase the run gets the coherence groups."""
        return ""

    async def prompt_parts(self, ctx: RunContext, groups: list[str]) -> list[str]:
        """Which parts follow the document, in which order? Called once, for the first prompt.
        `groups` is the shared part with the coherence groups (empty when the run has none): put
        it where it belongs. The sources and the list of systems come before these parts. Each
        part starts with an empty line."""
        return groups

    def scope_key(self, ctx: RunContext) -> str:
        """Under which name does a finding on the scope speak of the run? An action with phases
        names the phase here. A key that ends in "-round" is a round that asks the owner, and
        the finding says so."""
        return self.name

    def sections(self, ctx: RunContext) -> tuple[str, ...] | None:
        """Which sections may the run change, besides the gate sections? None: every section.
        Override it when the document or the phase decides; else set `scope`."""
        return self.scope

    async def check(self, ctx: RunContext, answer: Answer) -> list[DocFinding]:
        """What is wrong with the answer? Called after each turn. The findings go back to the
        agent together with those of the shared checks; raise `ChecksFailed` for a problem that
        makes the other checks useless. It may change `answer`, for example set `calls`. The
        default holds the changes to `sections`: an action that overrides this step adds the
        findings of `super().check`, else the agent may change every section."""
        sections = self.sections(ctx)
        if sections is None:
            return []
        return scope_findings(ctx, sections, self.scope_key(ctx), answer.suggestions)

    async def own_items(self, ctx: RunContext) -> list[ReviewItem]:
        """Which items does Meridian itself add to the answer? Called after each `check`."""
        return []

    async def save(
        self, ctx: RunContext, answer: Answer, attempt: int, usage: dict[str, object]
    ) -> object:
        """How is the answer stored? Called once the answer has no findings; it ends the run as
        succeeded. `usage["result"]` is the text that the page shows for the run. A
        `ChecksFailed` sends the answer back, as a finding of `check` does."""
        return await ctx.service.submit_suggestions(
            ctx.run.document_id,
            answer.suggestions,
            answer.items,
            agent(),
            run_id=ctx.run.id,
            attempts=attempt,
            usage=usage,
        )
