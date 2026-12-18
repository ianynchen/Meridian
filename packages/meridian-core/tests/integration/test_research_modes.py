"""The research-skip modes against the real scratch store, with a fake engine (research-skip
spec): in `rule` and `assisted` the start of a PRD or a TDD runs the check; `rule` acts on its
verdicts, `assisted` waits for the owner's choice; a failed check leaves the `ask` actions."""

# ruff: noqa: F811 (a test names the fixture that it imports)

import asyncio
import logging
from typing import Any
from uuid import UUID

import pytest
from test_coordinator import FakeClose
from test_describe_runner import answer, cite, entry, sources, tdd  # noqa: F401 (fixtures)
from test_draft_runner import good, new_prd
from test_research_check import verdict, verdicts
from test_research_runner import SubjectEngine, claim, found, nothing, research, runner

from meridian.adapters.store import MeridianStore
from meridian.application.assistants.coordinator import RunCoordinator
from meridian.application.authoring import AuthoringService
from meridian.application.docmodel import load_declaration
from meridian.application.identity import operator
from meridian.application.ports import RunInProgress
from meridian.domain.authoring import StoredContent

NO_SERVICE = "The brief names no outside service."
NO_WEB = "No research was possible: web access is off and no source was chosen"


@pytest.fixture
def service(meridian_store: MeridianStore) -> AuthoringService:
    return AuthoringService(meridian_store, load_declaration())


async def verbs(service: AuthoringService, doc_id: UUID) -> list[str]:
    return [r.verb for r in await service.runs_for(doc_id)]  # newest first


async def proposed_research(service: AuthoringService, doc_id: UUID) -> list[tuple[Any, ...]]:
    view = await service.document_view(doc_id)
    assert view.live_proposal is not None
    proposed = StoredContent.model_validate(view.live_proposal.content)
    return [(c["subject"], c["status"], c["claim"]) for c in proposed.structured["research"]]


def tdd_check(says: str = "research") -> Any:
    """The check of a TDD with no source: libraries and architecture as `says`, pitfalls skip."""
    return verdicts(
        verdict("libraries", says),
        verdict("architecture", says, "The parent asks for a new service."),
        verdict("pitfalls", "skip", NO_SERVICE),
    )


async def test_rule_on_a_new_prd_checks_researches_and_drafts(
    service: AuthoringService,
) -> None:
    doc_id = await new_prd(service)
    check = verdicts(
        verdict("features"), verdict("domain"), verdict("pitfalls", "skip", NO_SERVICE)
    )
    fake = SubjectEngine(
        {
            "": [check, good()],  # the check, then the draft
            "features": [found(claim("Comparable trackers show the state of each order."))],
            "domain": [found(nothing("Looked for rules that limit order data."))],
        }
    )
    runs = runner(service, fake, research_skip="rule")

    chains = RunCoordinator(runs)
    run = await chains.start_prd(doc_id, [])
    await chains.wait_idle()

    assert run.verb == "research-skip"
    assert await verbs(service, doc_id) == ["draft", "research", "research-skip"]
    assert all(r.state == "succeeded" for r in await service.runs_for(doc_id))
    # no session for the skipped subject; its claim is in the research's revision
    assert sorted(s.subject for s in fake.sessions if s.subject not in ("", "join")) == [
        "domain",
        "features",
    ]
    assert [(c["subject"], c["status"]) for c in await research(service, doc_id)] == [
        ("features", "cited"),
        ("domain", "nothing-found"),
        ("pitfalls", "skipped"),
    ]
    assert (await proposed_research(service, doc_id))[2] == (
        "pitfalls",
        "skipped",
        f"Skipped by the rule: {NO_SERVICE}",
    )
    assert await service.research.research_check(doc_id) is None  # the research step is done


async def test_rule_skips_all_and_the_prd_drafts(service: AuthoringService) -> None:
    doc_id = await new_prd(service)
    reasons = {
        "features": "The brief names no comparable product.",
        "domain": "Orders here carry no personal data.",
        "pitfalls": NO_SERVICE,
    }
    check = verdicts(*(verdict(s, "skip", why) for s, why in reasons.items()))
    fake = SubjectEngine({"": [check, good()]})
    runs = runner(service, fake, research_skip="rule")

    chains = RunCoordinator(runs)
    await chains.start_prd(doc_id, [])
    await chains.wait_idle()

    # no source: `existing` cannot run, so no subject runs; the rule's skip is a research run
    assert await verbs(service, doc_id) == ["draft", "research", "research-skip"]
    assert len(fake.sessions) == 2  # the check and the draft
    assert await proposed_research(service, doc_id) == [
        *((s, "skipped", f"Skipped by the rule: {why}") for s, why in reasons.items()),
        ("existing", "skipped", "Skipped by the rule: no source was chosen"),
    ]


async def test_rule_with_web_off_and_no_source_skips_and_the_prd_drafts(
    service: AuthoringService,
) -> None:
    """No research is possible (research.md §4.7): the rule does not start a research run
    that fails; it records the skip, and the draft follows."""
    doc_id = await new_prd(service)
    check = verdicts(
        verdict("features"), verdict("domain"), verdict("pitfalls", "skip", NO_SERVICE)
    )
    fake = SubjectEngine({"": [check, good()]})
    runs = runner(service, fake, web=False, research_skip="rule")

    chains = RunCoordinator(runs)
    await chains.start_prd(doc_id, [])
    await chains.wait_idle()

    assert await verbs(service, doc_id) == ["draft", "research", "research-skip"]
    assert all(r.state == "succeeded" for r in await service.runs_for(doc_id))
    assert await proposed_research(service, doc_id) == [
        ("features", "skipped", f"Skipped by the rule: {NO_WEB}"),
        ("domain", "skipped", f"Skipped by the rule: {NO_WEB}"),
        ("pitfalls", "skipped", f"Skipped by the rule: {NO_SERVICE}"),
        ("existing", "skipped", "Skipped by the rule: no source was chosen"),
    ]


async def test_rule_always_runs_the_local_subjects(
    service: AuthoringService, sources: dict[str, Any]
) -> None:
    doc_id = await new_prd(service)
    check = verdicts(*(verdict(s, "skip", NO_SERVICE) for s in ("features", "domain", "pitfalls")))
    fake = SubjectEngine(
        {"": [check, good()], "existing": [found(nothing("Looked for the current order code."))]}
    )
    runs = runner(service, fake, sources, research_skip="rule")

    chains = RunCoordinator(runs)
    await chains.start_prd(doc_id, ["app", "app"])
    await chains.wait_idle()

    assert await verbs(service, doc_id) == ["draft", "research", "research-skip"]
    assert [s.subject for s in fake.sessions] == ["", "existing", ""]
    assert [(c["subject"], c["status"]) for c in await research(service, doc_id)] == [
        ("existing", "nothing-found"),
        ("features", "skipped"),
        ("domain", "skipped"),
        ("pitfalls", "skipped"),
    ]


async def test_assisted_on_a_new_tdd_checks_and_waits(
    service: AuthoringService, meridian_store: MeridianStore, sources: dict[str, Any]
) -> None:
    doc_id = await tdd(service, meridian_store)
    fake = SubjectEngine({"": [tdd_check()]})
    chains = RunCoordinator(runner(service, fake, sources, research_skip="assisted"))

    run = await chains.start_research_step(doc_id)
    await chains.wait_idle()

    assert run is not None and run.verb == "research-skip"
    assert await verbs(service, doc_id) == ["research-skip"]  # no research run
    check = await service.research.research_check(doc_id)
    assert check is not None
    assert (check.run_id, check.state, check.reason) == (run.id, "succeeded", None)
    assert [(v["subject"], v["verdict"]) for v in check.verdicts] == [
        ("libraries", "research"),
        ("architecture", "research"),
        ("pitfalls", "skip"),
    ]
    # with a source, code always runs `existing` and `decisions`: no verdict for them
    assert (check.always, check.sources) == (["existing", "decisions"], ["app", "lib"])


async def assisted_tdd(
    service: AuthoringService, meridian_store: MeridianStore, **steps: list[Any]
) -> tuple[UUID, Any]:
    """A TDD with no source whose `assisted` check has run, and its coordinator."""
    doc_id = await tdd(service, meridian_store)
    chains = RunCoordinator(
        runner(service, SubjectEngine({"": [tdd_check()], **steps}), research_skip="assisted")
    )
    await chains.start_research_step(doc_id)
    await chains.wait_idle()
    return doc_id, chains


async def test_assisted_choice_runs_the_ticked_subjects_and_skips_the_others(
    service: AuthoringService, meridian_store: MeridianStore
) -> None:
    doc_id, chains = await assisted_tdd(service, meridian_store, libraries=[found(claim())])
    owner = "The parent  fixes the architecture."

    run = await chains.choose_research(doc_id, ["libraries"], [], owner, operator())
    await chains.wait_idle()

    assert run is not None and run.verb == "research"
    assert (await service.get_run(run.id)).state == "succeeded"
    assert [(c["subject"], c["status"], c["claim"]) for c in await research(service, doc_id)] == [
        ("libraries", "cited", "push_all is deprecated since version 4.0."),
        # the owner's skip against the agent's advice; the agent's skip that the owner kept
        ("architecture", "skipped", "Skipped by the owner: The parent fixes the architecture."),
        ("pitfalls", "skipped", f"Skipped by the rule: {NO_SERVICE}"),
    ]
    assert await service.research.research_check(doc_id) is None


async def test_skipping_a_subject_the_agent_said_to_research_needs_a_reason(
    service: AuthoringService, meridian_store: MeridianStore
) -> None:
    doc_id, chains = await assisted_tdd(
        service, meridian_store, libraries=[found(claim())], architecture=[found(nothing())]
    )
    for reason in (None, " "):
        with pytest.raises(ValueError, match="^Skipping architecture, which the agent said"):
            await chains.choose_research(doc_id, ["libraries"], [], reason, operator())
    assert await verbs(service, doc_id) == ["research-skip"]

    # the agent's own skip needs no reason
    run = await chains.choose_research(doc_id, ["libraries", "architecture"], [], None, operator())
    await chains.wait_idle()
    assert run is not None and (await service.get_run(run.id)).state == "succeeded"
    assert [c["subject"] for c in await research(service, doc_id)] == [
        "libraries",
        "architecture",
        "pitfalls",
    ]


async def test_no_subject_chosen_records_the_owners_skip(
    service: AuthoringService, meridian_store: MeridianStore
) -> None:
    doc_id, chains = await assisted_tdd(service, meridian_store)

    assert await chains.choose_research(doc_id, [], [], "Small change.", operator()) is None

    assert await verbs(service, doc_id) == ["research-skip"]
    assert {c["claim"] for c in await research(service, doc_id)} == {
        "Skipped by the owner: Small change."
    }


async def test_a_choice_on_a_new_prd_drafts_after_the_skip(service: AuthoringService) -> None:
    doc_id = await new_prd(service)
    check = verdicts(
        verdict("features"), verdict("domain"), verdict("pitfalls", "skip", NO_SERVICE)
    )
    chains = RunCoordinator(
        runner(service, SubjectEngine({"": [check, good()]}), research_skip="assisted")
    )
    await chains.start_prd(doc_id, [])
    await chains.wait_idle()
    assert await verbs(service, doc_id) == ["research-skip"]

    run = await chains.choose_research(doc_id, [], [], "A small internal tool.", operator())
    await chains.wait_idle()

    assert run is not None and run.verb == "draft"
    assert await verbs(service, doc_id) == ["draft", "research", "research-skip"]
    assert {s for s, *_ in await proposed_research(service, doc_id)} == {
        "features",
        "domain",
        "pitfalls",
        "existing",
    }


async def test_the_owner_who_keeps_the_agents_skip_of_every_subject_needs_no_reason(
    service: AuthoringService,
) -> None:
    doc_id = await new_prd(service)
    reasons = {
        "features": "The brief names no comparable product.",
        "domain": "Orders here carry no personal data.",
        "pitfalls": NO_SERVICE,
    }
    check = verdicts(*(verdict(s, "skip", why) for s, why in reasons.items()))
    chains = RunCoordinator(
        runner(service, SubjectEngine({"": [check, good()]}), research_skip="assisted")
    )
    await chains.start_prd(doc_id, [])
    await chains.wait_idle()

    # Confirm with no change and no reason
    run = await chains.choose_research(doc_id, [], [], None, operator())
    await chains.wait_idle()

    assert run is not None and run.verb == "draft"
    assert (await service.get_run(run.id)).state == "succeeded"
    assert await proposed_research(service, doc_id) == [
        *((s, "skipped", f"Skipped by the rule: {why}") for s, why in reasons.items()),
        ("existing", "skipped", "Skipped by the rule: no source was chosen"),
    ]


async def test_a_choice_after_the_research_step_is_done_is_refused(
    service: AuthoringService, meridian_store: MeridianStore
) -> None:
    doc_id, chains = await assisted_tdd(service, meridian_store, libraries=[found(claim())])

    # the owner runs the research from the page while the dialog is open
    await chains.start_research(doc_id, [], ["libraries"])
    with pytest.raises(RunInProgress):
        await chains.choose_research(doc_id, ["libraries"], [], "Fine.", operator())
    await chains.wait_idle()
    with pytest.raises(ValueError, match="^No research check waits for a choice"):
        await chains.choose_research(doc_id, ["libraries"], [], "Fine.", operator())
    assert await verbs(service, doc_id) == ["research", "research-skip"]


async def test_a_choice_with_an_unknown_source_or_subject_is_refused(
    service: AuthoringService, meridian_store: MeridianStore
) -> None:
    doc_id, chains = await assisted_tdd(service, meridian_store)

    with pytest.raises(ValueError, match="^unknown subject 'weather'"):
        await chains.choose_research(doc_id, ["weather"], [], "Fine.", operator())
    with pytest.raises(ValueError, match="^unknown source 'nope'$"):
        await chains.choose_research(doc_id, ["libraries"], ["nope"], "Fine.", operator())
    with pytest.raises(ValueError, match="^The subject existing needs a source"):
        await chains.choose_research(doc_id, ["existing"], [], "Fine.", operator())
    assert await verbs(service, doc_id) == ["research-skip"]


async def test_a_failed_check_gives_the_ask_actions_and_rule_starts_nothing(
    service: AuthoringService, meridian_store: MeridianStore
) -> None:
    doc_id = await tdd(service, meridian_store)
    bad = verdicts(verdict("libraries"))  # architecture and pitfalls have no verdict
    fake = SubjectEngine({"": [bad, bad]})
    chains = RunCoordinator(runner(service, fake, research_skip="rule"))

    await chains.start_research_step(doc_id)
    await chains.wait_idle()

    assert await verbs(service, doc_id) == ["research-skip"]
    check = await service.research.research_check(doc_id)
    assert check is not None and (check.state, check.verdicts) == ("failed", [])
    assert check.reason is not None and "has no verdict" in check.reason
    with pytest.raises(ValueError, match="^No research check waits for a choice"):
        await chains.choose_research(doc_id, ["libraries"], [], "Fine.", operator())

    # a check that the start sweep fails (the server restarted while it ran)
    gate = asyncio.Event()

    async def held(session: Any) -> Any:
        await gate.wait()
        return tdd_check()

    fake.steps[""] = [held]
    run = await chains.start_research_step(doc_id)
    assert run is not None
    await service.fail_running_runs("Meridian restarted")
    gate.set()
    await chains.wait_idle()

    assert await verbs(service, doc_id) == ["research-skip", "research-skip"]
    check = await service.research.research_check(doc_id)
    assert check is not None
    assert (check.run_id, check.state, check.verdicts, check.reason) == (
        run.id,
        "failed",
        [],
        "Meridian restarted",
    )
    # the `ask` actions: the owner's skip
    await service.research.skip_research(doc_id, "Not needed.", operator())
    assert await service.research.research_check(doc_id) is None


async def test_ask_mode_starts_no_check(
    service: AuthoringService, meridian_store: MeridianStore
) -> None:
    doc_id = await tdd(service, meridian_store)
    chains = RunCoordinator(runner(service, SubjectEngine({})))
    assert await chains.start_research_step(doc_id) is None
    assert await verbs(service, doc_id) == []

    prd = await new_prd(service)
    chains = RunCoordinator(runner(service, SubjectEngine({}), web=False))
    assert (await chains.start_prd(prd, [])).verb == "research"  # as today
    await chains.wait_idle()
    assert await verbs(service, prd) == ["research"]
    assert await service.research.research_check(prd) is None


async def test_the_reasons_of_a_runs_skipped_subjects_are_checked_before_it_starts(
    service: AuthoringService, meridian_store: MeridianStore
) -> None:
    doc_id = await tdd(service, meridian_store)
    fake = SubjectEngine({"libraries": [found(claim())]})
    runs = runner(service, fake)

    with pytest.raises(ValueError, match="^a skip needs a reason"):
        await runs.start_research(doc_id, [], ["libraries"], skipped={"pitfalls": " "})
    with pytest.raises(ValueError, match="^the reason names an id of no item"):
        await runs.start_research(
            doc_id, [], ["libraries"], skipped={"pitfalls": "As DD-ACME-77 says."}
        )
    assert await verbs(service, doc_id) == []

    await runs.start_research(doc_id, [], ["libraries"], skipped={"pitfalls": " No  service. "})
    await runs.wait_idle()
    assert (await research(service, doc_id))[1]["claim"] == "Skipped by the rule: No service."


async def test_rule_on_a_tdd_with_sources(
    service: AuthoringService, meridian_store: MeridianStore, sources: dict[str, Any]
) -> None:
    doc_id = await tdd(service, meridian_store)

    async def describes(session: Any) -> Any:
        tools = {t.name: t for t in session.tools}
        await tools["read_file"].handler(source="app", path="app.py")
        return answer(entry([cite(sources, "app.py")]))

    fake = SubjectEngine(
        {
            "": [tdd_check(), describes],
            "libraries": [found(nothing())],
            "architecture": [found(nothing())],
            "decisions": [found(nothing())],
        }
    )
    chains = RunCoordinator(runner(service, fake, sources, research_skip="rule"))

    await chains.start_research_step(doc_id)
    await chains.wait_idle()

    assert await verbs(service, doc_id) == ["describe", "research", "research-skip"]
    claims = {c["subject"]: (c["status"], c["claim"]) for c in await research(service, doc_id)}
    assert {"libraries", "architecture", "decisions"} <= set(claims)
    assert claims["pitfalls"][0] == "skipped"
    assert claims["pitfalls"][1] == f"Skipped by the rule: {NO_SERVICE}"


async def test_a_check_that_cannot_start_is_logged_as_a_warning(
    service: AuthoringService,
    meridian_store: MeridianStore,
    sources: dict[str, Any],
    caplog: pytest.LogCaptureFixture,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    doc_id = await tdd(service, meridian_store)
    chains = RunCoordinator(runner(service, SubjectEngine({}), sources, research_skip="assisted"))

    async def refuse(*_: Any) -> None:
        raise ValueError("source 'app' has no origin remote")

    monkeypatch.setattr(chains.runner, "prepare_research_check", refuse)
    with caplog.at_level(logging.INFO, logger="meridian.application.assistants.runner"):
        assert await chains.start_research_step(doc_id) is None
    assert [r.levelno for r in caplog.records] == [logging.WARNING]


async def test_a_skip_reason_with_an_invented_id_is_repaired_and_the_rule_runs(
    service: AuthoringService, meridian_store: MeridianStore, sources: dict[str, Any]
) -> None:
    doc_id = await tdd(service, meridian_store)
    bad = verdicts(
        verdict("libraries", "research"),
        verdict("architecture", "research"),
        verdict("pitfalls", "skip", "Nothing to check, as RS-ACME-99 says."),
    )

    async def describes(session: Any) -> Any:
        tools = {t.name: t for t in session.tools}
        await tools["read_file"].handler(source="app", path="app.py")
        return answer(entry([cite(sources, "app.py")]))

    fake = SubjectEngine(
        {
            "": [bad, tdd_check(), describes],
            "libraries": [found(nothing())],
            "architecture": [found(nothing())],
            "decisions": [found(nothing())],
        }
    )
    chains = RunCoordinator(runner(service, fake, sources, research_skip="rule"))

    await chains.start_research_step(doc_id)
    await chains.wait_idle()

    check = fake.sessions[0]
    assert len(check.prompts) == 2 and "names an id of no item" in check.prompts[1]
    assert await verbs(service, doc_id) == ["describe", "research", "research-skip"]


async def test_a_swap_to_assisted_during_a_rule_check_starts_no_research(
    service: AuthoringService, meridian_store: MeridianStore
) -> None:
    """The mode is read when the check ends, from the runner current then (run-coordinator
    spec): a swap to `assisted` while a `rule` check works leaves the owner's choice."""
    doc_id = await tdd(service, meridian_store)
    gate = asyncio.Event()

    async def held(session: Any) -> Any:
        await gate.wait()
        return tdd_check()

    new = SubjectEngine({})  # no session may start on the new runner
    chains = RunCoordinator(runner(service, SubjectEngine({"": [held]}), research_skip="rule"))
    run = await chains.start_research_step(doc_id)
    chains.swap(runner(service, new, research_skip="assisted"), FakeClose())
    gate.set()
    await chains.wait_idle()

    assert run is not None and (await service.get_run(run.id)).state == "succeeded"
    assert await verbs(service, doc_id) == ["research-skip"]  # no research run
    assert new.sessions == []
    check = await service.research.research_check(doc_id)
    assert check is not None and check.run_id == run.id  # it waits for the owner's choice


async def test_a_swap_to_rule_during_an_assisted_check_starts_the_research_on_the_new_runner(
    service: AuthoringService, meridian_store: MeridianStore, sources: dict[str, Any]
) -> None:
    """The other way: a swap to `rule` while an `assisted` check works. The check ends on the
    old runner; the mode, read when it ends, is `rule`: the research starts on the new one."""
    doc_id = await tdd(service, meridian_store)
    gate = asyncio.Event()

    async def held(session: Any) -> Any:
        await gate.wait()
        return tdd_check()

    async def describes(session: Any) -> Any:
        tools = {t.name: t for t in session.tools}
        await tools["read_file"].handler(source="app", path="app.py")
        return answer(entry([cite(sources, "app.py")]))

    old = SubjectEngine({"": [held]})
    new = SubjectEngine(
        {
            "": [describes],
            "libraries": [found(nothing())],
            "architecture": [found(nothing())],
            "decisions": [found(nothing())],
        }
    )
    chains = RunCoordinator(runner(service, old, sources, research_skip="assisted"))
    run = await chains.start_research_step(doc_id)
    chains.swap(runner(service, new, sources, research_skip="rule"), FakeClose())
    gate.set()
    await chains.wait_idle()

    assert run is not None and (await service.get_run(run.id)).state == "succeeded"
    assert await verbs(service, doc_id) == ["describe", "research", "research-skip"]
    assert len(old.sessions) == 1  # the check alone
    assert {"libraries", "architecture", "decisions"} <= {s.subject for s in new.sessions}


async def test_a_swap_to_web_off_during_the_check_gives_the_next_step_no_web(
    service: AuthoringService, sources: dict[str, Any]
) -> None:
    """The check works on a web runner; a swap to web off happens during it; the research
    step after it runs on the new runner and opens no web."""
    doc_id = await new_prd(service)
    gate = asyncio.Event()

    async def held(session: Any) -> Any:
        await gate.wait()
        return verdicts(verdict("features"), verdict("domain"), verdict("pitfalls"))

    old = SubjectEngine({"": [held]})
    new = SubjectEngine(
        {
            "": [good()],
            "existing": [found(nothing("Looked for the current order code."))],
            "features": [found(nothing())],
            "domain": [found(nothing())],
            "pitfalls": [found(nothing())],
        }
    )
    chains = RunCoordinator(runner(service, old, sources, research_skip="rule"))
    await chains.start_prd(doc_id, ["app"])
    chains.swap(runner(service, new, sources, web=False, research_skip="rule"), FakeClose())
    gate.set()
    await chains.wait_idle()

    assert len(old.sessions) == 1  # the check alone, on the old runner
    assert {"existing", "features", "domain", "pitfalls"} <= {s.subject for s in new.sessions}
    researching = [w for s, w in zip(new.sessions, new.webs, strict=True) if s.subject]
    assert len(researching) == 4 and all(w is None for w in researching)
