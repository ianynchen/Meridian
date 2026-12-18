"""The evidence of a document is its own service, with no `AuthoringService` (MERIDIAN-213)."""

from typing import Any

import pytest
import test_describe_runner
from test_claims import POOL, pool
from test_evidence_review import described
from test_tdd_ratify import add

from meridian.adapters.store import MeridianStore
from meridian.application.assistants.actions.content import DESCRIBE_SECTION
from meridian.application.authoring import AuthoringService, DocumentReads
from meridian.application.authoring.evidence import EvidenceService
from meridian.application.docmodel import load_declaration

sources = test_describe_runner.sources  # app.py and db.py in source `app`

EVIDENCE_METHODS = (
    "evidence_gaps",
    "attach_evidence",
    "insert_evidence_checks",
    "verified_evidence",
    "open_evidence_findings",
    "latest_evidence_checks",
)


async def test_the_evidence_service_works_with_no_authoring_service(
    meridian_store: MeridianStore, sources: dict[str, Any]
) -> None:
    service = AuthoringService(meridian_store, load_declaration())
    doc_id, _, _ = await described(service, meridian_store, sources)
    entry = {"entity": "#pool", "kind": "dependency", "description": POOL,
             "as_of": "2026-11-17", "evidence": []}  # fmt: skip
    await add(service, meridian_store, doc_id, DESCRIBE_SECTION, entry)  # a gap: no cite

    evidence = EvidenceService(DocumentReads(meridian_store), meridian_store, load_declaration())

    block = (await pool(meridian_store, doc_id))["block_id"]
    assert await evidence.evidence_gaps(doc_id) == {block: "evidence"}


@pytest.mark.parametrize("name", EVIDENCE_METHODS)
def test_the_core_has_no_evidence_method(name: str) -> None:
    assert not hasattr(AuthoringService, name)
