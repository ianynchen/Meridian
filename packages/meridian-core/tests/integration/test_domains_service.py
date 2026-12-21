"""The domains service against a real Binnacle and the proposal store (MERIDIAN-220)."""

from uuid import UUID, uuid4

import pytest
from binnacle_core import AuthorityViolation, Binnacle, NewDecision

from meridian.adapters.store import MeridianStore
from meridian.application.domains.model import BadName, NotOpen, UnknownDomainName
from meridian.application.domains.service import DomainsService
from meridian.application.identity import agent, operator
from meridian.application.ports import DomainTarget, NameTaken, NewDomain


@pytest.fixture
async def svc(store: Binnacle, meridian_store: MeridianStore) -> DomainsService:
    await store.migrate()
    await store.add_domain("architecture", "Design decisions", operator())
    return DomainsService(meridian_store, store)


async def _propose(svc: DomainsService, name: str = "security") -> tuple[UUID, UUID]:
    did = uuid4()
    await svc.propose(NewDomain(name, "Data protection", "no fit"), did)
    (view,) = await svc.proposals()
    return view.row.id, did


async def test_approve_adds_the_domain_and_settles(svc: DomainsService, store: Binnacle) -> None:
    pid, _ = await _propose(svc)
    row = await svc.approve(
        pid, "security", "Rules that protect data; not login screens", operator()
    )
    assert "security" in {d.name for d in await store.domains()}
    assert (row.state, row.domain) == ("approved", "security")
    assert [n for n, _ in await svc.known()] == ["architecture", "security"]


async def test_approve_with_a_registered_name_changes_nothing(
    svc: DomainsService, store: Binnacle
) -> None:
    pid, _ = await _propose(svc, "arch")
    with pytest.raises(NameTaken, match='Choose "Use an existing domain"'):
        await svc.approve(pid, "architecture", "x", operator())
    await store.add_domain("Legacy", "Old", operator())  # registered with a capital
    with pytest.raises(NameTaken):
        await svc.approve(pid, "legacy", "x", operator())
    registry = {d.name: d.description for d in await store.domains()}
    assert registry == {"architecture": "Design decisions", "Legacy": "Old"}
    assert len(await svc.proposals()) == 1


async def test_approve_refuses_a_bad_name_and_an_empty_definition(svc: DomainsService) -> None:
    pid, _ = await _propose(svc)
    with pytest.raises(BadName):
        await svc.approve(pid, "Security Rules", "x", operator())
    with pytest.raises(ValueError, match="Give a definition"):
        await svc.approve(pid, "security", "  ", operator())
    with pytest.raises(LookupError):
        await svc.approve(uuid4(), "security", "x", operator())


async def test_use_existing_settles_with_that_domain(svc: DomainsService) -> None:
    pid, _ = await _propose(svc)
    row = await svc.use_existing(pid, "architecture", operator())
    assert (row.state, row.domain, row.name) == ("replaced", "architecture", "security")


async def test_use_existing_refuses_an_unknown_domain(svc: DomainsService) -> None:
    pid, _ = await _propose(svc)
    with pytest.raises(UnknownDomainName, match="No active domain named nope"):
        await svc.use_existing(pid, "nope", operator())
    assert len(await svc.proposals()) == 1


async def test_a_settled_proposal_cannot_be_settled_again(svc: DomainsService) -> None:
    pid, _ = await _propose(svc)
    await svc.use_existing(pid, "architecture", operator())
    with pytest.raises(NotOpen, match="Only an open proposal can be settled"):
        await svc.use_existing(pid, "architecture", operator())
    with pytest.raises(NotOpen):
        await svc.approve(pid, "security", "x", operator())


async def test_targets(svc: DomainsService) -> None:
    pid, did = await _propose(svc)
    other = uuid4()
    assert await svc.targets([did, other]) == {did: DomainTarget(True, "security", None)}
    await svc.approve(pid, "security", "Data", operator())
    assert await svc.targets([did]) == {did: DomainTarget(False, "security", "security")}


async def test_proposals_show_what_each_is_for(svc: DomainsService, store: Binnacle) -> None:
    pid, did = await _propose(svc)
    missing = uuid4()  # proposed before Binnacle holds the decision
    await svc.propose(NewDomain("security", "ignored", "no fit"), missing)
    await store.record(
        NewDecision(
            decision_id=did,
            domain="architecture",
            source="meridian-portal",
            scenario="s",
            outcome="Encrypt at rest",
            reasoning="r",
            consequences="c",
            options_considered=[],
            metadata={"document": "Storage design"},
            refs=[],
        ),
        agent(),
    )
    (view,) = await svc.proposals()
    assert view.row.id == pid
    assert [(p.decision_id, p.outcome, p.document) for p in view.decisions] == [
        (did, "Encrypt at rest", "Storage design")
    ]
    assert await svc.proposals("approved") == []


async def test_an_agent_cannot_approve(svc: DomainsService, store: Binnacle) -> None:
    pid, _ = await _propose(svc)
    with pytest.raises(AuthorityViolation):
        await svc.approve(pid, "security", "Data", agent())
    assert len(await svc.proposals()) == 1
    assert "security" not in {d.name for d in await store.domains()}


async def test_redefine_and_listing(svc: DomainsService) -> None:
    await svc.redefine("architecture", "New text", operator())
    assert [(d.name, d.description) for d in await svc.listing()] == [("architecture", "New text")]
    with pytest.raises(ValueError):
        await svc.redefine("architecture", " ", operator())
    with pytest.raises(Exception, match="nope"):
        await svc.redefine("nope", "x", operator())
