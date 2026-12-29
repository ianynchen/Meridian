"""What is known of a project, and the documents that it needs. Pure."""

from dataclasses import dataclass
from typing import Literal
from uuid import UUID

from meridian.application.development.standing import Standing
from meridian.application.projects.ports import Mark

WORDS = {
    "prd": "PRD",
    "frd": "FRD",
    "tdd": "TDD",
    "low-level-tdd": "low-level TDD",
    "plan": "plan",
    "integration-plan": "integration plan",
}


@dataclass(frozen=True)
class DocFact:
    """A document of the project. `component`: of a low-level TDD; `waiting`: its open items;
    `running`: a run works on it."""

    id: UUID
    doc_type: str
    title: str
    state: Literal["draft", "ratified"]
    component: str | None
    has_text: bool
    waiting: int
    running: bool
    parent_id: UUID | None


@dataclass(frozen=True)
class Facts:
    """`components`: (id, name) of the latest TDD, None when there is no TDD. `standing`: None
    before the work queue is built."""

    documents: tuple[DocFact, ...]
    components: tuple[tuple[str, str], ...] | None
    standing: Standing | None
    mark: Mark | None


@dataclass(frozen=True)
class Place:
    """A text of the page and what it links to. `count`, only of a place that waits for the
    owner: the open items of the document, or 1 for a work order. `kind`: "step" is what the owner
    does next, "reason" is why nothing can start, "count" is how many work orders are done; None
    for each other place. `tag` and `repo`, only of a work order: its state and its repo."""

    text: str
    document_id: UUID | None = None
    tdd_id: UUID | None = None
    work_order: str | None = None
    count: int = 0
    kind: Literal["step", "reason", "count"] | None = None
    tag: str | None = None
    repo: str | None = None


@dataclass(frozen=True)
class Open:
    """A document of the chain that is a draft (`doc`) or is not there (`parent` starts it)."""

    doc_type: str
    words: str
    doc: DocFact | None
    parent: DocFact | None = None


def chain(facts: Facts) -> list[Open]:
    """Each document that the project needs, stage by stage: also the ones that are not there."""
    docs = facts.documents
    first = {d.doc_type: d for d in reversed(docs)}
    prd, frd, tdd = first.get("prd"), first.get("frd"), first.get("tdd")
    needed = [
        Open("prd", "PRD", prd),
        Open("frd", "FRD", frd, prd),
        Open("tdd", "TDD", tdd, frd),
    ]
    lows = {d.component: d for d in docs if d.doc_type == "low-level-tdd"}
    plans = {d.parent_id: d for d in docs if d.doc_type == "plan"}
    components = facts.components or ()
    needed += [
        Open("low-level-tdd", f"low-level TDD of {name}", lows.get(c), tdd)
        for c, name in components
    ]
    needed += [
        Open("plan", f"plan of {name}", plans.get(low.id) if low else None, low)
        for c, name in components
        for low in [lows.get(c)]
    ]
    integration = first.get("integration-plan")
    needed.append(Open("integration-plan", "integration plan", integration, tdd))
    return needed


def tdd_id(facts: Facts) -> UUID | None:
    return next((d.id for d in facts.documents if d.doc_type == "tdd"), None)
