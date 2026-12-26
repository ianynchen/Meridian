"""What one improvement did so far (MERIDIAN-259): the report that the database keeps and the page
shows."""

from collections.abc import Awaitable, Callable, Mapping, Sequence
from dataclasses import dataclass
from statistics import fmean
from typing import Any, Literal

from pydantic import TypeAdapter

from meridian.application.improvement.final_check import Verdict
from meridian.application.improvement.score import ReviewScore

type Step = Literal["learn", "repeat", "check"]


@dataclass(frozen=True)
class TriedText:
    """One text, `{file: text}`. `why`: the reason of the agent, empty for the start text. `scores`:
    one review of each learning case, by its name: the latest one, and after the learning the one
    that the search used. `repeated`: the average score of the repeats; None: it was not repeated."""

    texts: dict[str, str]
    why: str
    scores: dict[str, float]
    repeated: float | None


@dataclass(frozen=True)
class ReviewCounts:
    """The reviews of one case with one text: how many `runs` there were, how many of them were
    `refused` by the checks, and the average of one run for all else."""

    runs: int
    findings: float
    useful: float
    bad: float
    not_asked: float
    defects_found: float
    refused: int
    score: float


@dataclass(frozen=True)
class CheckedCase:
    """The final check of one case. `defects`: how many known defects it has. `old` is the start
    text, `new` the best one."""

    case: str
    use: Literal["learn", "check"]
    defects: int
    old: ReviewCounts
    new: ReviewCounts


@dataclass(frozen=True)
class ImprovementReport:
    """`round`: the round of the learning, 0 before the first; it stays after the learning.
    `rounds`: the most rounds. `reviews`: how many got a score. `cost_usd`: what is known of the
    cost of them and of the new texts. `tried`: the start text first. `best`: the index in `tried`
    of the text with the best average, 0 when no new text is better; None: not known yet."""

    step: Step
    round: int
    rounds: int
    reviews: int
    cost_usd: float | None
    tried: tuple[TriedText, ...]
    best: int | None
    checked: tuple[CheckedCase, ...]
    verdict: Verdict | None

    @property
    def best_texts(self) -> dict[str, str] | None:
        return None if self.best is None else self.tried[self.best].texts


# Gets the report after each change; its error ends the improvement.
type Progress = Callable[[ImprovementReport], Awaitable[None]]


def first_report(texts: Mapping[str, str], rounds: int) -> ImprovementReport:
    """The report before the first review of the start `texts`."""
    start = TriedText(dict(texts), "", {}, None)
    return ImprovementReport("learn", 0, rounds, 0, None, (start,), None, (), None)


def review_counts(scores: Sequence[ReviewScore]) -> ReviewCounts:
    """The averages of `scores`, which has one or more."""
    return ReviewCounts(
        runs=len(scores),
        findings=fmean(s.items for s in scores),
        useful=fmean(s.useful for s in scores),
        bad=fmean(s.bad for s in scores),
        not_asked=fmean(s.not_asked for s in scores),
        defects_found=fmean(len(s.defects_found) for s in scores),
        refused=sum(any(f.fault == "refused" for f in s.faults) for s in scores),
        score=fmean(s.value for s in scores),
    )


_JSON = TypeAdapter(ImprovementReport)


def report_to_json(report: ImprovementReport) -> dict[str, Any]:
    found: dict[str, Any] = _JSON.dump_python(report, mode="json")
    return found


def report_from_json(data: Mapping[str, Any]) -> ImprovementReport:
    return _JSON.validate_python(data)
