"""One review of one saved document with the prompt texts under test, in a scratch schema
(MERIDIAN-259): the normal review with its checks, and nothing of the owner's documents changes."""

import logging
from collections.abc import AsyncIterator, Awaitable, Callable, Mapping, Sequence
from contextlib import AbstractAsyncContextManager, asynccontextmanager
from dataclasses import dataclass, replace
from typing import Protocol
from uuid import UUID, uuid4

from meridian.application.assistants.engine import AgentEngine
from meridian.application.assistants.prompts import open_prompt_record, texts_under_test
from meridian.application.assistants.runner import DraftRunner
from meridian.application.assistants.settings import RunnerSettings
from meridian.application.authoring import AuthoringService
from meridian.application.authoring.content import new_revision
from meridian.application.authoring.service import STREAMS, content_reasons
from meridian.application.identity import engine, operator
from meridian.application.improvement.cases import ReviewCase, SavedDocument
from meridian.application.improvement.to_its_end import to_its_end
from meridian.application.ports import (
    AgentSessionStore,
    AppraisalStore,
    DocumentStore,
    NewDocument,
    NewRevision,
    RunRow,
)
from meridian.application.systems.model import strip_userinfo
from meridian.domain.authoring import StoredContent
from meridian.domain.docmodel import Declaration

logger = logging.getLogger(__name__)


class ReplayStore(DocumentStore, AppraisalStore, Protocol):
    """A store with the ports that the review and the appraiser of a replay need."""


class ScratchStores(Protocol):
    def open(self) -> AbstractAsyncContextManager[ReplayStore]:
        """A new, empty store that is gone after the block, also when the block raises or its task
        is cancelled. Blocks can be open at the same time; each has its own store."""
        ...


class ReplayFailed(Exception):
    """The replay ended for a reason outside the prompt; the message is the reason of the run, or
    the error that came before the run, with no user and no password of a URL."""


def failure_of(error: Exception) -> ReplayFailed:
    """The failed replay that `error` means. Raise it `from None`: a traceback would print the
    text of `error`, which can hold the DSN."""
    first_line = str(error).partition("\n")[0]
    return ReplayFailed(f"{type(error).__name__}: {strip_userinfo(first_line)}")


async def once_more[T](work: Callable[[], Awaitable[T]], what: str) -> T:
    """`work`, repeated one time after a `ReplayFailed`. `what` names it in the log."""
    try:
        return await work()
    except ReplayFailed as error:
        logger.warning("%s failed, and is repeated: %s", what, strip_userinfo(str(error)))
    return await work()


@dataclass(frozen=True)
class Replayed:
    """A replay that ended. `refused`: the last answer failed the checks of the review, so no
    finding is stored. All of it is gone after the block of `ReviewReplay.run`."""

    service: AuthoringService
    store: ReplayStore
    document_id: UUID
    run: RunRow
    refused: bool


class ReviewReplay:
    """Reviews the documents of a case with texts that are not in use.

    `engine_for` gives the engine that writes its sessions to the store of the replay; the caller
    closes it. Of `settings` only the limits count: a replay has no sources, no web and no side
    pass. Concurrency: replays can run at the same time.
    """

    def __init__(
        self,
        stores: ScratchStores,
        engine_for: Callable[[AgentSessionStore], AgentEngine],
        declaration: Declaration,
        settings: RunnerSettings,
    ) -> None:
        self._stores = stores
        self._engine_for = engine_for
        self._declaration = declaration
        self._settings = replace(
            settings,
            web_lookups=False,
            consistency_pass=False,
            rating_pass=False,
            explain_pass=False,
            completeness_pass=False,
            examples_pass=False,
            owner_brief_pass=False,
            appraisal=False,
        )

    @asynccontextmanager
    async def run(self, case: ReviewCase, texts: Mapping[str, str]) -> AsyncIterator[Replayed]:
        """The first, full review of the last document of `case`, with `texts` (`{file: text}`) in
        place of those prompt files. The store lives as long as the block, and the block itself has
        the normal prompts. Raises `ReplayFailed`, for each error before the block; an error of the
        block stays as it is. A cancel closes the agent session first."""
        in_block = False
        try:
            async with self._stores.open() as store:
                replayed = await self._replay(store, case, texts)
                in_block = True
                yield replayed
        except ReplayFailed:
            raise
        except Exception as error:
            if in_block:
                raise
            raise failure_of(error) from None

    async def _replay(
        self, store: ReplayStore, case: ReviewCase, texts: Mapping[str, str]
    ) -> Replayed:
        service = AuthoringService(store, self._declaration)
        reviewed = await self._copy(service, store, case.documents)
        # a runner keeps the prompts that it built, so each replay has its own
        runner = DraftRunner(
            service, self._declaration, self._engine_for(store), settings=self._settings
        )
        run = await to_its_end(_review(service, runner, reviewed, texts), stoppable=True)
        refused = _refused(run)
        if run.state != "succeeded" and not refused:
            # the lines below can have a refused row, with the text of the document
            raise ReplayFailed((run.reason or "").partition("\n")[0])
        return Replayed(service, store, reviewed.document_id, run, refused)

    async def _copy(
        self, service: AuthoringService, store: ReplayStore, documents: Sequence[SavedDocument]
    ) -> NewRevision:
        """Store each document as revision 1 below the one before it, and ratify each parent.
        It gives the revision of the last one. `check_copy` must follow a change here."""
        top, *below = documents
        # shortcut: a low-level TDD needs its component too; add it when such a document is a case.
        created = await service.create_document(
            doc_type=top.doc_type,
            title=top.title,
            prefix=top.prefix,
            brief_problem=top.brief_problem or "",
            brief_proposal=top.brief_proposal or "",
            actor=operator(),
        )
        revision = self._revision(created.id, top, StoredContent.model_validate(top.content))
        await store.save_revision(revision, None, [])
        parent = top
        for document in below:
            parent_id = revision.document_id
            await _ratify(service, parent_id)
            revision = self._revision(uuid4(), document, _linked(document, parent, parent_id))
            await store.insert_child(
                NewDocument(
                    id=revision.document_id,
                    doc_type=document.doc_type,
                    stream=STREAMS[document.doc_type],
                    prefix=document.prefix,
                    title=document.title,
                    created_by=operator().as_str(),
                    parent_id=parent_id,
                ),
                revision,
            )
            parent = document
        return revision

    def _revision(
        self, document_id: UUID, document: SavedDocument, content: StoredContent
    ) -> NewRevision:
        return new_revision(
            self._declaration, uuid4(), document_id, document.doc_type, None, content, operator()
        )


def check_copy(declaration: Declaration, documents: Sequence[SavedDocument]) -> None:
    """Raises `ValueError` or `LookupError` when the content of one of `documents` does not fit
    `declaration`, so that a replay cannot store it, or cannot ratify it as a parent."""
    above: dict[str, StoredContent] = {}
    parent: SavedDocument | None = None
    for document in documents:
        if parent is None:
            content = StoredContent.model_validate(document.content)
        else:
            content = _linked(document, parent, uuid4())
        new_revision(declaration, uuid4(), uuid4(), document.doc_type, None, content, operator())
        is_parent = document is not documents[-1]
        if is_parent and (reasons := content_reasons(declaration, content, above)):
            raise ValueError(reasons[0])
        above = {document.doc_type: content, **above}
        parent = document


async def _ratify(service: AuthoringService, document_id: UUID) -> None:
    for request in await service.review_requests(document_id):
        await service.complete_review(document_id, request.id, actor=engine())
    await service.ratify(document_id, revision_seq=1, actor=operator())


def _linked(document: SavedDocument, parent: SavedDocument, parent_id: UUID) -> StoredContent:
    """The content of `document`, with the id of the copied parent in its link to the parent."""
    content = StoredContent.model_validate(document.content)
    section, field = f"parent-{parent.doc_type}-link", parent.doc_type.replace("-", "_")
    links = tuple({**link, field: str(parent_id)} for link in content.structured[section])
    return content.model_copy(update={"structured": {**content.structured, section: links}})


async def _review(
    service: AuthoringService, runner: DraftRunner, revision: NewRevision, texts: Mapping[str, str]
) -> RunRow:
    with texts_under_test(texts):
        open_prompt_record()
        run = await service.start_run(revision.document_id, "review", revision.id)
        return await runner.run_review(run)


def _refused(run: RunRow) -> bool:
    """Whether the run failed because its last answer failed the checks. The log has no entry for
    an attempt that a time limit or an error ended, so its last entry can be an older one."""
    log = (run.usage or {}).get("attempt_log")
    if run.state != "failed" or not isinstance(log, list) or not log:
        return False
    return bool(log[-1]["outcome"] == "checks-failed" and log[-1]["attempt"] == run.attempts)
