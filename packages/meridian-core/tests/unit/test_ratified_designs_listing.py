"""One document that does not parse must not hide the other ratified designs (MERIDIAN-229)."""

from types import SimpleNamespace
from uuid import uuid4

from meridian.application.authoring.reads import DocumentReads
from meridian.application.docmodel.placement import Placement, Ratified


async def test_a_bad_document_does_not_hide_the_others() -> None:
    bad, good = SimpleNamespace(id=uuid4()), SimpleNamespace(id=uuid4())
    wanted = Ratified(good.id, uuid4(), Placement("Shop", "new", [], True))

    class Store:
        async def list_documents(self) -> list[SimpleNamespace]:
            return [bad, good]

    class Reads(DocumentReads):
        async def _ratified(self, doc):  # type: ignore[no-untyped-def]
            if doc is bad:
                raise ValueError("does not parse")
            return wanted

    assert await Reads(Store()).ratified_designs() == [wanted]  # type: ignore[arg-type]
