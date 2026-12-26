"""The text that was in use before Meridian changed, as the first new text (MERIDIAN-260)."""

import logging
from collections.abc import Mapping, Sequence

from meridian.application.improvement.cases import ReviewCase
from meridian.application.improvement.learner import Proposer
from meridian.application.improvement.proposer import Proposal, text_problems
from meridian.application.improvement.score import Fault

logger = logging.getLogger(__name__)

_WHY = "The text that was in use before Meridian changed."


class StoredFirst:
    """Proposes `first` one time, and then what `proposer` writes. `first` is left out when it is
    the text of now or does not pass the checks, which are those of `PromptProposer`. For one
    improvement."""

    def __init__(
        self,
        first: Mapping[str, str],
        proposer: Proposer,
        originals: Mapping[str, str],
        cases: Sequence[ReviewCase],
    ) -> None:
        # a part that the prompt no longer has goes
        self._first: dict[str, str] | None = {n: first[n] for n in originals if n in first}
        self._proposer = proposer
        self._originals = originals
        self._cases = cases

    async def propose(
        self, texts: Mapping[str, str], faults: Mapping[str, Sequence[Fault]]
    ) -> Proposal:
        first, self._first = self._first, None
        if first is None or first == texts:
            return await self._proposer.propose(texts, faults)
        if text_problems(first, self._originals, self._cases):
            logger.info("The text that was in use before does not pass the checks: it is not tried")
            return await self._proposer.propose(texts, faults)
        return Proposal(first, _WHY)
