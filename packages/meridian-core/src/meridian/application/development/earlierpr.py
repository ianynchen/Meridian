"""What a round after the pull request keeps of the check of the earlier tests (MERIDIAN-294),
after its push. The run does not stop there: a changed rule is a `disputed` finding, which waits
for the owner, and each document in question gets its question."""

import logging
from collections.abc import Sequence
from dataclasses import replace
from uuid import UUID

from meridian.application.development.coding import first_line
from meridian.application.development.earlierguard import Checked
from meridian.application.development.earlierquestion import raise_earlier, stop_detail
from meridian.application.development.earlierrules import Case, question_of, waiting_of
from meridian.application.development.findings import KNOWN, sync_findings
from meridian.application.development.ownerquestions import questions
from meridian.application.development.ports import (
    EARLIER_TEST,
    DevelopmentDocuments,
    DevelopmentStore,
    DevRunRow,
    FindingRow,
)
from meridian.application.development.report import clean
from meridian.application.development.sandbox import clean_output
from meridian.domain.docmodel import Declaration

logger = logging.getLogger(__name__)

#: The run does not stop on the question, so no "Start again" waits for the answer.
_NO_ROUND = (
    "An answer here starts no round by itself. The finding on the page of the work order says what"
    " to do next."
)

type _Key = tuple[str, str]  # the document and the scenario


class EarlierRecord:
    def __init__(
        self, store: DevelopmentStore, documents: DevelopmentDocuments, declaration: Declaration,
        run: DevRunRow, hide: Sequence[str],
    ) -> None:  # fmt: skip
        self._store, self._documents, self._declaration = store, documents, declaration
        self._run, self._hide = run, hide

    async def write(self, checked: Checked, head: str, *, round: int, closing: list[UUID]) -> None:
        """The findings, then the questions, then the event, which keeps the questions. `closing`
        gets the ids of the findings that are gone; the caller closes them."""
        rows = await self._findings(checked, head, round=round, closing=closing)
        asked = await self._ask(checked.cases, rows)
        if (event := checked.event) is not None:
            if asked:
                event = replace(event, detail={**event.detail, "asked": asked})
            await self._store.add_event(self._run.id, event)

    async def _findings(
        self, checked: Checked, head: str, *, round: int, closing: list[UUID]
    ) -> dict[_Key, FindingRow]:
        """The findings that wait for the owner now, `disputed` with the reason of the coder."""
        waited = {f.id for f in await self._rows() if "waits" in f.detail}
        waiting = [
            replace(f, scenario=clean_output(f.scenario, self._hide), path=self._clean(f.path or ""))
            for f in waiting_of(checked.cases)
        ]  # fmt: skip
        await sync_findings(
            self._store, self._run.id, [*checked.findings, *waiting], lambda s: s == EARLIER_TEST,
            head=head, round=round, stage="pr", settled=True, closing=closing,
        )  # fmt: skip
        reasons = {_key(c): c.reason for c in checked.cases}
        held = {}
        for f in await self._rows():
            if f.state not in KNOWN or f.id in closing:
                continue
            if "waits" in f.detail:
                key = str(f.detail["document_id"]), str(f.detail["scenario"])
                said = reasons[key] or "The coding agent gave no reason."
                await self._store.set_finding(f.id, "disputed", dispute=said, stage="pr")
                held[key] = f
            elif f.id in waited or f.stage != "pr":
                # it does not wait for the owner now, or no round before the pull request closed it
                state = "open" if f.id in waited else f.state
                await self._store.set_finding(f.id, state, stage="pr")
        return held

    async def _ask(
        self, cases: Sequence[Case], rows: dict[_Key, FindingRow]
    ) -> list[dict[str, object]]:
        """One question for each document, about the texts with no question before. Gives the
        questions that the documents took."""
        known = {
            key for q in questions(await self._store.dev_events(self._run.id)) for key in q.about
        }
        left = [
            c for c in cases
            if c.judged.owner is None and (*_key(c), c.judged.link.text_sha) not in known
        ]  # fmt: skip
        taken = []
        while asked := question_of(left):
            left = [c for c in left if c.judged.link.document_id != asked.document_id]
            asked = replace(asked, question=self._clean(asked.question))
            try:
                thread = await raise_earlier(
                    self._documents, self._declaration, self._run,
                    replace(asked, question=f"{asked.question} {_NO_ROUND}"),
                )  # fmt: skip
            except Exception as error:  # noqa: BLE001 - the finding says it; the next check asks again
                why = clean(first_line(error), self._hide)
                logger.warning("run %s: no question about an earlier test: %s", self._run.id, why)
                for scenario in asked.scenarios:
                    f = rows[str(asked.document_id), scenario]
                    text = f"{f.scenario}\nMeridian did not raise the question: {why}"
                    await self._store.set_finding_detail(f.id, text, f.detail)
                continue
            kept = {"thread_id": str(thread.id), "question": asked.question}
            taken.append(stop_detail(asked) | kept)
        return taken

    async def _rows(self) -> list[FindingRow]:
        return [f for f in await self._store.findings(self._run.id) if f.source == EARLIER_TEST]

    def _clean(self, text: str) -> str:
        return clean(text, self._hide, limit=None, prose=True)


def _key(case: Case) -> _Key:
    return str(case.judged.link.document_id), case.judged.link.scenario
