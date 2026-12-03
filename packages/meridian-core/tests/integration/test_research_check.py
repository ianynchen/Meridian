"""The research-skip check run against the real scratch store and real Git sources, with a fake
engine (docs/components/research.md §4.5, the rule): one session reads what the research
reads, can search the sources, has no web, and gives `research` or `skip` with a reason for
each subject that a research run with these sources would run and that code does not always
run. Code checks the verdicts (one repair turn) and stores them in the run record."""

# ruff: noqa: F811 (a test names the fixture that it imports)

from typing import Any

import pytest
from test_describe_runner import sources, tdd  # noqa: F401 (fixtures)
from test_draft_runner import new_prd, prompts_used
from test_research_runner import SubjectEngine, runner
from test_revise_runner import turn

from meridian.adapters.store import MeridianStore
from meridian.application.authoring import AuthoringService
from meridian.application.docmodel import load_declaration


@pytest.fixture
def service(meridian_store: MeridianStore) -> AuthoringService:
    return AuthoringService(meridian_store, load_declaration())


def verdict(subject: str, says: str = "research", reason: str = "The brief asks for it.") -> dict:
    return {"subject": subject, "verdict": says, "reason": reason}


def verdicts(*given: dict[str, str]) -> Any:
    return turn({"verdicts": list(given)})


async def test_the_check_stores_a_verdict_for_each_subject_that_can_run(
    service: AuthoringService, meridian_store: MeridianStore, sources: dict[str, Any]
) -> None:
    doc_id = await tdd(service, meridian_store)
    given = [
        verdict("libraries"),
        verdict("pitfalls", "skip", "The sources show a strong pattern for queues."),
        verdict("architecture", reason="The parent asks for a new service."),
    ]
    fake = SubjectEngine({"": [verdicts(*given)]})  # the check names no one subject
    runs = runner(service, fake, sources)

    run = await runs.start_research_check(doc_id, ["app"])
    await runs.wait_idle()

    done = await service.get_run(run.id)
    assert (done.verb, done.state, done.reason) == ("research-skip", "succeeded", None)
    # one session, of its own verb, with the source tools and no web
    [session] = fake.sessions
    assert fake.verbs == ["research-skip"] and fake.webs == [None]
    assert [t.name for t in session.tools] == ["list_files", "read_file", "search", "read_items"]
    assert session.closed and len(session.prompts) == 1
    # with a source, `existing` and `decisions` can run: code always runs them, so the check
    # judges only the other subjects
    prompt = session.prompts[0]
    assert "## libraries" in prompt and "## pitfalls" in prompt
    assert "## existing" not in prompt and "## decisions" not in prompt
    usage = done.usage or {}
    assert usage["research_skip"] == {
        "verdicts": [given[0], given[2], given[1]],  # the order of the declaration
        "sources": ["app"],
        "always": ["existing", "decisions"],
    }
    assert usage["result"] == (
        "Research suggested: libraries, architecture."
        " Skip suggested: pitfalls (the sources show a strong pattern for queues)."
    )
    assert {"ste.md", "research-skip.md"} <= await prompts_used(service, run.id)
    # the check starts nothing after it
    assert [r.verb for r in await service.runs_for(doc_id)] == ["research-skip"]


async def test_a_bad_check_output_is_repaired_once_then_fails(
    service: AuthoringService, meridian_store: MeridianStore
) -> None:
    doc_id = await tdd(service, meridian_store)
    bad = verdicts(verdict("libraries"), verdict("libraries"), verdict("architecture"))
    fake = SubjectEngine({"": [bad, bad]})
    runs = runner(service, fake)

    run = await runs.start_research_check(doc_id, [])
    await runs.wait_idle()

    done = await service.get_run(run.id)
    assert done.state == "failed"
    assert done.reason is not None
    assert "subject `pitfalls` has no verdict" in done.reason
    assert "a second verdict for `libraries`" in done.reason
    [session] = fake.sessions
    assert len(session.prompts) == 2 and session.closed
    assert "subject `pitfalls` has no verdict" in session.prompts[1]
    assert "research_skip" not in (done.usage or {})


async def test_the_check_of_a_prd_reads_the_brief(service: AuthoringService) -> None:
    doc_id = await new_prd(service)
    fake = SubjectEngine(
        {"": [verdicts(verdict("features"), verdict("domain"), verdict("pitfalls", "skip"))]}
    )
    runs = runner(service, fake)

    run = await runs.start_research_check(doc_id, [])
    await runs.wait_idle()

    done = await service.get_run(run.id)
    assert done.state == "succeeded"
    prompt = fake.sessions[0].prompts[0]
    assert "50% of complaints" in prompt  # the brief's problem (test_draft_runner.BRIEF_PROBLEM)
    # no source: `existing` cannot run, so it gets no verdict
    assert "## existing" not in prompt
    record = (done.usage or {})["research_skip"]
    assert [v["subject"] for v in record["verdicts"]] == ["features", "domain", "pitfalls"]  # type: ignore[index]
    assert record["sources"] == []  # type: ignore[index]


async def test_the_check_refuses_as_the_research_does(
    service: AuthoringService, meridian_store: MeridianStore
) -> None:
    doc_id = await tdd(service, meridian_store)
    view = await service.document_view(doc_id)
    assert view.document.parent_id is not None
    runs = runner(service, SubjectEngine({}))

    with pytest.raises(ValueError, match="^Only a document with a Research section"):
        await runs.start_research_check(view.document.parent_id, [])  # the FRD
    with pytest.raises(ValueError, match="^unknown source 'nope'$"):
        await runs.start_research_check(doc_id, ["nope"])
    assert await service.runs_for(doc_id) == []
