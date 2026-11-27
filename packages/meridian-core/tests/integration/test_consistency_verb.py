"""Migration 0022: the store accepts a `consistency` run."""

from test_store_documents import prd

from meridian.adapters.store import MeridianStore
from meridian.application.authoring import AuthoringService
from meridian.application.docmodel import load_declaration


async def test_the_store_records_a_consistency_run(meridian_store: MeridianStore) -> None:
    doc_id = (await meridian_store.create_document(prd())).id
    service = AuthoringService(meridian_store, load_declaration())
    run = await service.start_run(doc_id, "consistency", None)
    assert run.verb == "consistency"
