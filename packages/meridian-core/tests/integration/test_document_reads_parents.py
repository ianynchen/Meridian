"""The reads of parents and of a TDD's documents are on `DocumentReads`, with no service
(MERIDIAN-212)."""

from test_low_level_state import Design, design, service  # noqa: F401 (fixtures)
from test_tdd_ratify import chain

from meridian.adapters.store import MeridianStore
from meridian.application.authoring import AuthoringService, DocumentReads


async def test_a_document_reads_its_ancestors_without_a_service(
    service: AuthoringService,  # noqa: F811
    meridian_store: MeridianStore,
) -> None:
    _, frd_id, _ = await chain(service, meridian_store)
    reads = DocumentReads(meridian_store)
    found = await reads.ancestors(frd_id)
    assert found == await service.ancestors(frd_id)
    assert "prd" in found
    assert (await reads.document(frd_id)).id == frd_id


async def test_the_documents_of_a_tdd_start_with_the_tdd(
    meridian_store: MeridianStore,
    design: Design,  # noqa: F811
) -> None:
    reads = DocumentReads(meridian_store)
    found = await reads.tdd_documents(design.tdd)
    assert found[0].id == design.tdd
    assert {d.id for d in found} >= set(design.low.values())
    assert set(await reads.tdd_latest(design.tdd)) == {d.id for d in found}
