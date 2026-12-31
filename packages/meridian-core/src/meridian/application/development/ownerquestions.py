"""The questions of a run to the owner, as its events keep them (pure)."""

from collections.abc import Iterator, Mapping, Sequence
from dataclasses import dataclass
from typing import Any
from uuid import UUID

from meridian.application.development.ports import DevEventRow

type About = tuple[str, str, str]  # the document, the scenario and the sha of its text


@dataclass(frozen=True)
class OwnerQuestion:
    thread_id: UUID
    question: str
    about: tuple[About, ...]  # the earlier scenarios; none for a design gap


def questions(events: Sequence[DevEventRow]) -> Iterator[OwnerQuestion]:
    """Those that stopped the run, and those after the pull request, where the run does not stop.
    Oldest first."""
    for event in events:
        detail: Any = event.detail
        if event.kind == "stopped" and isinstance(detail.get("thread_id"), str):
            yield _question(detail, detail.get("earlier"))
        elif event.kind == "earlier_tests":
            for asked in detail.get("asked", []):
                yield _question(asked, asked)


def _question(asked: Mapping[str, Any], earlier: Mapping[str, Any] | None) -> OwnerQuestion:
    about = zip(earlier["scenarios"], earlier["text_shas"], strict=True) if earlier else ()
    return OwnerQuestion(
        UUID(asked["thread_id"]), str(asked.get("question", "")),
        tuple((earlier["document_id"], *of) for of in about) if earlier else (),
    )  # fmt: skip
