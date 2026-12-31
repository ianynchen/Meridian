"""The rules of a surprising example (MERIDIAN-295): its parts, the item's text, the criterion
that "Correct" adds, when it is out of date, and which requirements to examine. Pure functions;
nothing here does I/O."""

from collections.abc import Collection, Sequence
from dataclasses import asdict, dataclass
from typing import Final

from meridian.application.authoring.render import quoted
from meridian.application.ports import ThreadRow
from meridian.domain.authoring import StoredContent, block_hashes
from meridian.domain.docmodel import Normalization

EXAMPLE_CLASS: Final = "example"

#: Why "Correct" and "Change it" are refused.
OUT_OF_DATE: Final = "The text changed after this example. Press Review."

#: An example the owner answered: its requirement gets no new one.
_ANSWERED: Final = frozenset({"accepted", "answered", "rejected"})


@dataclass(frozen=True)
class Example:
    """The parts of an example, as the column `example` holds them."""

    requirement: str  # REQ-LIB-007
    quote: str
    given: str
    when: str
    then: str
    why: str
    proposal: str
    read: dict[str, str]  # block id -> hash: the requirement's block and each criterion of it

    def as_json(self) -> dict[str, object]:
        return asdict(self)

    @classmethod
    def of(cls, thread: ThreadRow) -> "Example | None":
        """The example of `thread`; None: the thread is no example."""
        return None if thread.example is None else cls(**thread.example)


def read_of(stored: StoredContent, requirement: str, rules: Normalization) -> dict[str, str]:
    """{block id: hash} of the block of `requirement` and of each of its criteria."""
    hashes = block_hashes(stored, rules)
    items = [
        *(
            i
            for i in stored.structured.get("functional-requirements", ())
            if i.get("id") == requirement
        ),
        *(
            i
            for i in stored.structured.get("acceptance-criteria", ())
            if i.get("requirement") == requirement
        ),
    ]
    return {str(i["block_id"]): hashes[str(i["block_id"])] for i in items}


def is_current(
    example: Example, stored: StoredContent, texts: Sequence[str], rules: Normalization
) -> bool:
    """Whether the requirement and its criteria are as `example` read them, and its quote is
    still in `texts` (the FRD and its ancestors)."""
    return read_of(stored, example.requirement, rules) == example.read and quoted(
        example.quote, texts, rules
    )


def criterion_change(example: Example) -> dict[str, object]:
    """The change that "Correct" makes, in the form `to_change_ops` takes."""
    criterion = {
        "shape": "behavioural",
        "given": example.given,
        "when": example.when,
        "then": example.then,
    }
    return {
        "section": "acceptance-criteria",
        "action": "insert",
        "item": {"label": "NEW-1", "requirement": example.requirement, "criterion": criterion},
    }


def added_criterion(final: StoredContent) -> str:
    """The id of the criterion that `criterion_change` added: the insert is at the end."""
    return str(final.structured["acceptance-criteria"][-1]["id"])


def note_of(example: Example) -> str:
    """The text of the item: what an answer run and "Waiting on you" read."""
    return "\n".join(
        (
            f'"{example.quote}"',
            f"Given: {example.given}",
            f"When: {example.when}",
            f"Then: {example.then}",
            f"Why look at it: {example.why}",
        )
    )


def to_examine(
    stored: StoredContent,
    changed: Collection[str] | None,
    examples: Sequence[tuple[Example, str]],
    stale: Collection[str],
) -> list[str]:
    """The ids of the requirements to examine, in document order: each one whose own block is
    in `changed` (None: every requirement) or whose id is in `stale`, but none with an answered
    example, and none with an open example that is not stale. `examples` is each example with
    its thread's state."""
    out = {
        e.requirement
        for e, state in examples
        if state in _ANSWERED or (state == "open" and e.requirement not in stale)
    }
    return [
        str(item["id"])
        for item in stored.structured.get("functional-requirements", ())
        if item["id"] not in out
        and (changed is None or item["block_id"] in changed or item["id"] in stale)
    ]
