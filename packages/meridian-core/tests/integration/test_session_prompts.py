"""The list of the prompt files of each agent session (MERIDIAN-247): it holds exactly the files
whose text the session received. The expected sets are written by hand; `heard_files` finds the
files again in the texts that the fake session got, so a list cannot agree with the code alone."""

# ruff: noqa: F811 (a test names the fixture that it imports)

import re
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from datetime import UTC, datetime
from importlib.resources import files
from pathlib import Path
from typing import Any
from uuid import UUID, uuid4

import pytest
from test_builder_pass import built, reviewed, runs_by_verb
from test_consistency_pass import OLD, RISK, STALE, replacing
from test_consistency_pass import fixed as fix_turn
from test_development_decisions import world  # noqa: F401
from test_development_pr_review import World as PrWorld
from test_development_pr_review import lens_of
from test_development_pr_review import world as pr_world  # noqa: F401
from test_development_service import (  # noqa: F401
    FIX_SCHEMA,
    Ask,
    Turn,
    engine,
    gate_tools,
    good,
    host,
    important,
    make,
    ready,
    remotes,
    reviewed_prs,
    tools,
)
from test_draft_runner import FakeEngine, bad, new_prd, nothing, prompts_used, ready_prd, runner
from test_draft_runner import good as drafted
from test_explain_pass import explained, part
from test_integration_plan_checks import design  # noqa: F401
from test_low_level_sources import low
from test_low_level_state import service  # noqa: F401
from test_owner_brief_pass import blocks, brief, low_level
from test_rating_pass import a_quote, finding, rated
from test_research_runner import SubjectEngine, claim, found, joined
from test_research_runner import runner as research_runner
from test_review_runner import review
from test_revise_runner import saved_prd, turn
from test_tdd_ratify import add
from test_ticket_service import hub, queued, shop, systems, tickets  # noqa: F401
from test_work_queue_service import W1

from meridian.adapters.store import MeridianStore
from meridian.application.assistants import prompts
from meridian.application.assistants.budget import Limits
from meridian.application.assistants.check_propose import CheckProposer
from meridian.application.assistants.coordinator import RunCoordinator
from meridian.application.assistants.engine import EngineTurn
from meridian.application.assistants.pin_propose import PinProposer
from meridian.application.assistants.runner import DraftRunner
from meridian.application.assistants.settings import RunnerSettings
from meridian.application.assistants.sources import SourceReads
from meridian.application.authoring import AuthoringService
from meridian.application.decisions.model import UnpinnedRow
from meridian.application.development.coding import _brief_prompts
from meridian.application.development.ports import (
    DECISION,
    PLANTED_BUG,
    RED_PROOF,
    DevEventRow,
    FindingRow,
)
from meridian.application.development.review import Reviewer
from meridian.application.docmodel import load_declaration
from meridian.application.identity import operator
from meridian.application.ports import RepoRow

LOST = EngineTurn(False, None, "API refusal", {}, session_lost=True)


@dataclass
class Heard:
    """One session: the live list at its opening, and each text that it received."""

    verb: str
    wo: str | None
    listed: dict[str, str] | None
    texts: list[str] = field(default_factory=list)


def listen(fake: Any) -> list[Heard]:
    """Each session that `fake` opens from now on."""
    heard: list[Heard] = []
    opens: Callable[..., Awaitable[Any]] = fake.open_session

    async def open_session(**kw: Any) -> Any:
        listed = prompts.current_session_prompts()
        session = await opens(**kw)
        one = Heard(kw["verb"], getattr(session, "wo", None), listed, [kw["system_prompt"]])
        heard.append(one)
        plays = session.turn

        async def told(prompt: str) -> EngineTurn:
            one.texts.append(prompt)
            if "Read the brief in full" in prompt:  # the coding agent reads this file
                one.texts.append((kw["workspace"].cwd.parent / "brief.md").read_text())
            with prompts.session_prompts():  # a fake can read a prompt file to know its caller
                return await plays(prompt)

        session.turn = told
        return session

    fake.open_session = open_session
    return heard


#: a session can get one `##` part of these files; it gets each other file whole
IN_PARTS = {"research-web.md", "decisions-code.md"}


def _parts() -> dict[str, list[list[str]]]:
    """The parts of each prompt file; a part is its lines, cut at the placeholders."""
    bodies = {
        path.name: path.read_text(encoding="utf-8").partition("\n---\n")[2]
        for path in files(prompts).iterdir()
        if path.name.endswith(".md")
    }
    del bodies["no-decisions.md"]  # its text is "None.", which many texts have
    return {
        name: [
            pieces
            for part in (re.split(r"(?m)^##+ .*$", body) if name in IN_PARTS else [body])
            if (pieces := [p.strip() for p in re.split(r"\$\{?\w+\}?|\n", part) if p.strip()])
        ]
        for name, body in bodies.items()
    }


PARTS = _parts()


def heard_files(one: Heard) -> set[str]:
    """The files that have a whole part in the texts that the session received."""
    text = "\n".join(one.texts)
    return {
        name
        for name, parts in PARTS.items()
        if any(all(piece in text for piece in part) for part in parts)
    }


def check(heard: list[Heard], *expected: set[str]) -> None:
    """Each session, in the order of opening, received the files of its set and lists them."""
    assert [heard_files(h) for h in heard] == list(expected)
    assert [set(h.listed or {}) for h in heard] == list(expected)
    for h in heard:
        assert h.listed == {name: prompts._load(name).digest for name in h.listed or {}}


# -- the runs on a document

DRAFT = {"ste.md", "prd-draft-system.md", "prd-draft.md"}


async def test_a_draft_with_one_failed_check(service: AuthoringService) -> None:
    doc_id = await ready_prd(service)
    fake = FakeEngine([bad(), drafted()])
    heard = listen(fake)
    runs = runner(service, fake)
    run = await runs.start_prd_draft(doc_id)
    await runs.wait_idle()
    assert await prompts_used(service, run.id) == DRAFT | {"repair.md"}
    check(heard, DRAFT | {"repair.md"})


async def test_a_lost_session_gives_the_next_one_only_its_own_files(
    service: AuthoringService,
) -> None:
    doc_id = await ready_prd(service)
    fake = FakeEngine([bad(), LOST, drafted()])
    heard = listen(fake)
    runs = runner(service, fake)
    run = await runs.start_prd_draft(doc_id)
    await runs.wait_idle()
    assert (await service.get_run(run.id)).state == "succeeded"
    assert await prompts_used(service, run.id) == DRAFT | {"repair.md", "retry.md"}
    check(heard, DRAFT | {"repair.md"}, DRAFT | {"retry.md"})


async def test_a_retry_after_the_last_turn_is_not_sent_and_not_listed(
    service: AuthoringService,
) -> None:
    doc_id = await ready_prd(service)
    fake = FakeEngine([bad(), nothing()])
    heard = listen(fake)
    runs = runner(service, fake, {"draft": Limits(max_attempts=2)})
    run = await runs.start_prd_draft(doc_id)
    await runs.wait_idle()
    assert (await service.get_run(run.id)).state == "failed"
    assert await prompts_used(service, run.id) == DRAFT | {"repair.md", "retry.md"}
    check(heard, DRAFT | {"repair.md"})


async def test_a_builder_pass_and_a_review_with_its_side_sessions(
    service: AuthoringService, meridian_store: MeridianStore
) -> None:
    doc_id = await low_level(service, meridian_store, follows=True)
    cite = (await blocks(service, meridian_store, doc_id)).summary
    quote = await a_quote(meridian_store, doc_id)

    async def last(session: Any) -> EngineTurn:  # these two sessions run at the same time
        return brief(cite) if "# The parent decisions" in session.prompts[0] else explained(part(1))

    fake = FakeEngine([
        built(), reviewed(new_items=[finding(quote)]), turn({"gaps": []}),
        turn(None), rated((1, "advisory")), last, last,
    ])  # fmt: skip
    heard = listen(fake)
    await service.request_review(doc_id, operator())
    settings = RunnerSettings(
        rating_pass=True, explain_pass=True, completeness_pass=True, owner_brief_pass=True
    )
    chains = RunCoordinator(DraftRunner(service, load_declaration(), fake, settings=settings))
    await chains.start_review(doc_id)
    await chains.wait_idle()

    done = await runs_by_verb(service, doc_id)
    assert done["review"].state == "succeeded", done["review"].reason
    builder = {"ste.md", "builder-system.md", "builder.md", "no-sources.md"}
    review = {
        "ste.md", "review-system.md", "review.md", "no-parent-change.md", "no-sources.md",
        "review-no-binnacle.md", "parent-items.md", "review-find.md", "review-worth.md",
        "review-write.md",
    }  # fmt: skip
    complete = {"ste.md", "complete-system.md", "complete.md"}
    rate = {"ste.md", "rate-system.md", "rate.md", "rate-repair.md"}
    explain = {"ste.md", "explain-system.md", "explain.md"}
    owner = {"ste.md", "owner-brief-system.md", "owner-brief.md"}
    # `no-parent.md` is read only to weigh the prompt: the document has a parent
    assert set(done["builder"].usage["prompts"]) == builder | {"no-parent.md"}
    assert set(done["review"].usage["prompts"]) == review | complete | rate | explain | owner
    assert [h.verb for h in heard[:4]] == ["builder", "review", "complete", "rate"]
    check(heard[:4], builder, review, complete, rate)
    check(sorted(heard[4:], key=lambda h: h.verb), explain, owner)


async def test_the_fix_after_a_consistency_pass_does_not_list_the_files_of_the_pass(
    service: AuthoringService, meridian_store: MeridianStore
) -> None:
    doc_id = await low(service, meridian_store)
    await add(service, meridian_store, doc_id, "risks", OLD)
    fake = FakeEngine([built(), reviewed()])
    chains = RunCoordinator(DraftRunner(service, load_declaration(), fake))
    await service.request_review(doc_id, operator())
    await chains.start_review(doc_id)
    await chains.wait_idle()
    latest = await meridian_store.latest_revision(doc_id)
    assert latest is not None
    block = str(latest.content["structured"]["risks"][0]["block_id"])  # type: ignore[index,call-overload]
    await add(service, meridian_store, doc_id, "risks", RISK)
    await service.request_review(doc_id, operator())
    fake.script += [STALE, fix_turn(replacing(block))]
    heard = listen(fake)
    await chains.start_review(doc_id)
    await chains.wait_idle()

    done = await runs_by_verb(service, doc_id)
    assert done["revise"].state == "succeeded", done["revise"].reason
    consistency = {"ste.md", "consistency-system.md", "consistency.md"}
    fix = {"ste.md", "revise-system.md", "revise.md", "consistency-fix.md", "no-sources.md"}
    assert set(done["consistency"].usage["prompts"]) == consistency
    # the fix run has the record of the pass that started it
    assert set(done["revise"].usage["prompts"]) == consistency | fix
    check(heard, consistency, fix)


async def test_a_research_run_with_two_subjects_and_the_join(service: AuthoringService) -> None:
    doc_id = await new_prd(service)
    ask = [{"question": "What is the budget?", "rating": "advisory"}]
    wrong = claim("push_all is removed in 5.0.", quote="push_all is removed in 5.0")
    fake = SubjectEngine({
        "features": [turn(None), found(claim(), wrong, ask=ask)],  # its repair is not sent
        "domain": [found(claim(), wrong, ask=ask), found(claim(), ask=ask)],
        "join": [joined([[1, 9]]), joined([[1, 2]])],
    })  # fmt: skip
    heard = listen(fake)
    runs = research_runner(service, fake)
    run = await runs.start_research(doc_id, [], ["features", "domain"])
    await runs.wait_idle()

    assert (await service.get_run(run.id)).state == "succeeded"
    subject = {
        "ste.md", "research-system.md", "research.md", "research-web.md",
        "research-no-sources.md", "research-brief.md", "no-parent.md",
    }  # fmt: skip
    features = subject | {"research-features.md", "research-retry.md"}
    domain = subject | {"research-domain.md", "research-repair.md"}
    join = {"ste.md", "research-join-system.md", "research-join.md", "research-join-repair.md"}
    assert await prompts_used(service, run.id) == features | domain | join
    assert len(heard) == 3
    first, second = sorted(heard[:2], key=lambda h: "# Your subject: domain" in h.texts[1])
    check([first, second, heard[2]], features, domain, join)


async def test_a_research_check(service: AuthoringService) -> None:
    doc_id = await new_prd(service)
    fake = FakeEngine([turn(None), turn(None)])
    heard = listen(fake)
    runs = runner(service, fake)
    run = await runs.start_research_check(doc_id, [])
    await runs.wait_idle()
    expected = {
        "ste.md", "research-skip.md", "research-skip-repair.md", "research-brief.md",
        "no-parent.md", "research-features.md", "research-domain.md", "research-prd-pitfalls.md",
    }  # fmt: skip
    assert await prompts_used(service, run.id) == expected
    check(heard, expected)


# -- the proposals


async def test_the_pin_proposal() -> None:
    fake = FakeEngine([turn({"answers": []}), turn({"answers": []})])
    heard = listen(fake)
    row = UnpinnedRow(uuid4(), "Use REST.", "An API style.", "architecture", "", (), None)
    with pytest.raises(ValueError):
        await PinProposer(fake)([row], [], [("architecture", "Design")], {})
    check(heard, {"ste.md", "pin-propose-system.md", "pin-propose.md"})


async def test_the_check_proposal() -> None:
    out = {"command": "make test", "start_command": "", "has_ci": True, "why": [], "unsure": []}
    fake = FakeEngine([turn(out)])
    heard = listen(fake)
    repo = RepoRow(uuid4(), "shop", "https://github.com/acme/shop", "main", None)
    await CheckProposer(fake)(repo, [("Makefile", "test:\n")])
    check(heard, {"ste.md", "check-propose-system.md", "check-propose.md"})


# -- development

CODE = {"code-system.md", "code.md", "decisions-code.md"}  # the agent reads the brief
RESUMED = {"code-system.md", "code-fix.md"}
FRESH = {"code-system.md", "code-fresh.md"}
REVIEW = {"code-review-system.md", "code-review.md"}
CHECK = {"decision-check-system.md", "decision-check.md"}
RE_REVIEW = {"code-review-system.md", "re-review.md"}


class ProfileEngine(FakeEngine):
    """The document engine for a session with a profile."""

    async def open_session(self, *, profile: str, **kw: Any) -> Any:
        return await super().open_session(**kw)


def reviewer(fake: ProfileEngine, root: Path) -> Reviewer:
    reads = SourceReads({"repo": (root, "abc123")}, {"repo": "https://example.com/r.git"})
    return Reviewer(
        fake, "opus", reads, brief="B", instructions="I", limits=Limits(), runs=lambda: None
    )  # type: ignore[arg-type,return-value]


def open_for(rounds: int) -> Callable[[Ask], Awaitable[dict[str, object] | None]]:
    """A review with one finding that `rounds` re-reviews do not see fixed."""
    left = [rounds]

    async def script(ask: Ask) -> dict[str, object] | None:
        if ask.kind == "review":
            return {"spec": [], "findings": [important(ask)]}
        if ask.kind == "re_review" and left[0]:
            left[0] -= 1
            verdicts = [{"id": i, "verdict": "not_addressed", "note": "still"} for i in ask.ids]
            return {"verdicts": verdicts, "new": []}
        return None

    return script


async def test_a_coding_run_with_decisions_and_three_fix_rounds(world: Any) -> None:
    await world.decide("Retry 3 times")
    world.engine.reviews[W1] = open_for(2)
    heard = listen(world.engine)
    await world.drive()
    run = await world.run()
    assert (run.state, run.error, run.rounds_pre) == ("pr_open", None, 3)
    mine = [h for h in heard if h.wo == W1]
    both = sorted(mine[1:3], key=lambda h: "decision-check.md" in heard_files(h))
    check(
        [mine[0], *both, *mine[3:]],
        CODE, REVIEW, CHECK, RESUMED, RE_REVIEW, RESUMED, RE_REVIEW,
        FRESH | {"decisions-code.md"}, RE_REVIEW,
    )  # fmt: skip


async def test_a_lost_fix_session_starts_a_fresh_one_that_reads_the_brief(world: Any) -> None:
    await world.decide("Retry 3 times")
    world.engine.reviews[W1] = open_for(0)
    lost: list[UUID | None] = []

    async def script(t: Turn) -> EngineTurn:
        if t.session.schema is FIX_SCHEMA and not lost:
            lost.append(None)
            return LOST
        return await good(t)

    world.engine.scripts[W1] = script
    heard = listen(world.engine)
    await world.drive()
    assert (await world.run()).state == "pr_open"
    check(
        [h for h in heard if h.wo == W1 and h.verb == "code"],
        CODE, RESUMED, FRESH | {"decisions-code.md"},
    )  # fmt: skip


async def test_a_fresh_round_lists_the_files_of_the_brief_that_it_reads(world: Any) -> None:
    """A decision promoted after the start is not in the brief of the run."""
    world.engine.reviews[W1] = open_for(2)

    async def script(t: Turn) -> EngineTurn:
        if "Fix round 1" in t.prompt:
            await world.decide("Retry 3 times")
        return await good(t)

    world.engine.scripts[W1] = script
    heard = listen(world.engine)
    await world.drive()
    assert (await world.run()).rounds_pre == 3
    check(
        [h for h in heard if h.wo == W1 and h.verb == "code"],
        CODE - {"decisions-code.md"}, RESUMED, RESUMED, FRESH,
    )  # fmt: skip


async def test_a_fresh_round_lists_the_hash_that_the_brief_was_written_with(
    world: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A deploy changes the rule file after the start; the agent still reads the old text."""
    await world.decide("Retry 3 times")
    world.engine.reviews[W1] = open_for(2)
    rule, load = "decisions-code.md", prompts._load
    written = load(rule).digest

    def deployed(name: str) -> prompts.PromptFile:
        return prompts.PromptFile("Obey.", "000000000000", 99) if name == rule else load(name)

    async def script(t: Turn) -> EngineTurn:
        if "Fix round 1" in t.prompt:
            monkeypatch.setattr(prompts, "_load", deployed)
        return await good(t)

    world.engine.scripts[W1] = script
    heard = listen(world.engine)
    await world.drive()
    assert (await world.run()).rounds_pre == 3
    last = [h for h in heard if h.wo == W1 and h.verb == "code"][-1]
    assert heard_files(last) == FRESH | {rule}
    assert last.listed == {name: load(name).digest for name in FRESH} | {rule: written}


def test_the_files_of_the_brief_are_those_of_the_newest_start() -> None:
    def event(n: int, detail: dict[str, object]) -> DevEventRow:
        return DevEventRow(n, uuid4(), datetime.now(UTC), "meridian", "started", None, detail)

    old, rule, fix = event(1, {"session": "s"}), {"decisions-code.md": "x"}, {"round": 1}
    assert _brief_prompts([old]) == {}  # a run from before the event had the key
    assert _brief_prompts([event(1, {"brief_prompts": rule}), event(2, fix)]) == rule
    assert (
        _brief_prompts([event(1, {"brief_prompts": rule}), event(2, {"brief_prompts": {}})]) == {}
    )


@pytest.mark.parametrize(
    ("source", "expected"),
    [
        ("reviewer", {"code-review-system.md", "dispute-answer.md"}),
        ("reviewer:data", {"pr-review-system.md", "dispute-answer.md", "pr-lens-data.md"}),
        (RED_PROOF, {"code-review-system.md", "dispute-red-proof.md"}),
        (PLANTED_BUG, {"code-review-system.md", "dispute-planted-bug.md"}),
        (DECISION, {"code-review-system.md", "dispute-decision.md"}),
    ],
)
async def test_the_answer_to_a_dispute(tmp_path: Path, source: str, expected: set[str]) -> None:
    fake = ProfileEngine([turn({"decision": "keep", "reason": "r"})])
    heard = listen(fake)
    row = FindingRow(
        uuid4(), uuid4(), "pre_pr", 1, source, "important", "a.py", 3, "x = 1", "it breaks", "",
        {"decision": "Retry 3 times"}, "disputed", None, None, "it holds", None,
    )  # fmt: skip
    assert await reviewer(fake, tmp_path).answer(row, "it holds") == (False, "r")
    check(heard, expected)


async def test_the_verifier(tmp_path: Path) -> None:
    fake = ProfileEngine([turn({"entries": [], "duplicates": []})])
    heard = listen(fake)
    await reviewer(fake, tmp_path).verify("the change", "[]")
    check(heard, {"verify-system.md", "verify.md"})


async def test_a_pr_review_gives_each_lens_its_own_list(pr_world: PrWorld) -> None:
    quiet: list[str] = []

    async def script(ask: Ask) -> dict[str, object] | EngineTurn | None:
        if ask.kind == "lens" and lens_of(ask) == "correctness" and not quiet:
            quiet.append("correctness")
            return EngineTurn(False, None, "no structured output", {})
        return None

    pr_world.engine.reviews[W1] = script
    heard = listen(pr_world.engine)
    after = await pr_world.drive(await pr_world.take())
    assert after.state == "pr_open"
    lens = {"pr-review-system.md", "pr-review.md"}
    check(
        sorted(heard, key=lambda h: sorted(heard_files(h))),
        lens | {"pr-lens-correctness.md", "retry.md"},
        lens | {"pr-lens-security.md"},
        lens | {"pr-lens-spec.md"},
    )


# -- the version in use of the review prompt


def find_versions(heard: list[Heard]) -> list[object]:
    """The version of `review-find.md` in the list of each review session."""
    return [
        p["version"]
        for h in heard
        if h.verb == "review"
        for p in prompts.named_prompts(h.listed or {})
        if p["title"] == "review-find"
    ]


async def test_the_next_review_of_the_same_runner_uses_the_new_version(
    service: AuthoringService,
) -> None:
    doc_id = await saved_prd(service)
    fake = FakeEngine([turn(review()), turn(review()), turn(review())])
    heard = listen(fake)
    chains = RunCoordinator(DraftRunner(service, load_declaration(), fake))
    for texts in (None, {"review-find.md": "Alpha."}, None):  # the third uses a cached verb
        prompts.use_version(texts, 12)
        await service.request_review(doc_id, operator())
        await chains.start_review(doc_id)
        await chains.wait_idle()

    assert find_versions(heard) == [1, 12, 1]
    assert ["Alpha." in h.texts[0] for h in heard] == [False, True, False]


async def test_a_review_at_work_keeps_its_text_also_in_the_repair_turn(
    service: AuthoringService,
) -> None:
    doc_id = await saved_prd(service)
    (question,) = (await service.document_view(doc_id)).open_threads
    wrong = turn(review(answered=[{"item": str(question.id), "quote": "not in the text"}]))

    async def approve(session: Any) -> EngineTurn:
        prompts.use_version({"review-find.md": "Beta."}, 13)
        return wrong

    prompts.use_version({"review-find.md": "Alpha."}, 12)
    fake = FakeEngine([approve, LOST, turn(review())])  # a repair turn, then a new session
    heard = listen(fake)
    chains = RunCoordinator(DraftRunner(service, load_declaration(), fake))
    await service.request_review(doc_id, operator())
    run = await chains.start_review(doc_id)
    await chains.wait_idle()

    assert (await service.get_run(run.id)).state == "succeeded"
    assert find_versions(heard) == [12, 12]
    assert all("Alpha." in h.texts[0] and "Beta." not in "".join(h.texts) for h in heard)
