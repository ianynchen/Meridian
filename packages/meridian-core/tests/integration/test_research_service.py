"""The research of a document is its own service, with no `AuthoringService` (MERIDIAN-212)."""

import ast
from pathlib import Path

from test_draft_runner import new_prd, payload

from meridian.adapters.store import MeridianStore
from meridian.application.authoring import AuthoringService, DocumentReads
from meridian.application.authoring.research import ResearchService
from meridian.application.docmodel import load_declaration
from meridian.application.identity import agent, operator
from meridian.domain.authoring import StoredContent

RESEARCH_METHODS = (
    "research_base",
    "store_research",
    "skip_research",
    "skip_by_rule",
    "creation_skip",
    "skip_reasons",
    "research_check",
    "check_skip",
)


async def test_the_research_service_works_with_no_authoring_service(
    meridian_store: MeridianStore,
) -> None:
    service = AuthoringService(meridian_store, load_declaration())
    prd_id = await new_prd(service)
    # a revision with a draft that has no research: the skip then is a revision of its own
    proposal = await service.submit_draft(prd_id, payload(), agent())
    await service.save(prd_id, base_seq=None, proposal_id=proposal.id, actor=operator())

    research = ResearchService(DocumentReads(meridian_store), meridian_store, load_declaration())
    revision = await research.skip_research(prd_id, "not needed now", operator())

    assert revision is not None
    latest = await meridian_store.latest_revision(prd_id)
    assert latest is not None
    claims = StoredContent.model_validate(latest.content).structured["research"]
    assert [c["subject"] for c in claims] == ["features", "domain", "pitfalls", "existing"]
    assert {c["status"] for c in claims} == {"skipped"}
    assert {c["claim"] for c in claims} == {"Skipped by the owner: not needed now"}


def test_research_does_not_import_the_service() -> None:
    source = Path(__file__).parents[2] / "src/meridian/application/authoring/research.py"
    imported: set[str] = set()
    for node in ast.walk(ast.parse(source.read_text())):
        if isinstance(node, ast.Import):
            imported |= {alias.name for alias in node.names}
        elif isinstance(node, ast.ImportFrom):
            imported |= {f"{node.module}.{alias.name}" for alias in node.names} | {
                node.module or ""
            }
    # a relative import (`from .service import x`) has the module "service"
    assert not {n for n in imported if "service" in n.split(".")}


def test_the_core_has_no_research_method() -> None:
    assert [m for m in RESEARCH_METHODS if hasattr(AuthoringService, m)] == []
