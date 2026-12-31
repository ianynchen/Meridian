"""The guard for the tests of earlier scenarios with real agents (MERIDIAN-294).

The shop refuses a refund above $500. An approved scenario of an earlier work order says so, and a
merged run gave its test.

- Two whole runs, on the real path of `test_proven_findings_live.py` (Sonnet coder, Opus reviewer and
  judge): W1 raises the limit to $1000 and the run stops with one question; W1 only renames the function
  and its pull request opens with no question.
- Three cases of the judge only: one Opus session each, with a real clone and the real `srt`. The old
  test runs first, so the judge reads what it reads in a run.

No assertion reads the words of a model. `-s` prints what happened, also after a pass: each session with
its prompts, answers, commands, usage and seconds, and the `note` of the judge.
"""

import asyncio
import json
from collections.abc import Mapping
from dataclasses import asdict, dataclass
from pathlib import Path
from uuid import UUID, uuid4

import pytest
from test_languages_live import make_run
from test_proven_findings_live import (  # noqa: F401
    C1,
    CHECK,
    TIME_CAP_SECONDS,
    W1,
    AuthoringService,
    Host,
    Integration,
    Make,
    MeridianStore,
    OnlyW1,
    SystemsService,
    TradewindEngine,
    base_design,
    edit,
    embedder,
    engine,
    evidence,
    git,
    host,
    hub,
    make,
    meridian_store,
    migrated_schema,
    operator,
    queued,
    ratify,
    ready,
    real,
    remotes,
    reviewed_prs,
    run_of,
    service,
    shop,
    systems,
    tickets,
    tools,
)

# isort: split
# the import above puts tests/integration on the path
from test_earlier_guard import Shop
from test_integration_run_live import Watched
from test_low_level_state import C2, C3

from meridian.application.assistants.actions.table import limits_for
from meridian.application.assistants.sources import SourceReads
from meridian.application.development.earlierjudge import Asked, EarlierJudge
from meridian.application.development.earlierlinks import Link
from meridian.application.development.gate import run_sandbox
from meridian.application.development.oldtests import old_tests
from meridian.application.development.runs import Runs
from meridian.application.development.settings import DevelopmentSettings
from meridian.application.development.workspace import Workspaces

# ruff: noqa: F811 (a fixture as a parameter)

PAY, TEST = "src/pay.py", "tests/test_pay.py"
COMMAND = f"{CHECK} {TEST}"
REFUSED = "A refund above $500 is refused."
IGNORED = {".gitignore": "__pycache__/\n.pytest_cache/\n.venv/\n"}


def pay(name: str = "refund", more: str = "", limit: str = "LIMIT", value: int = 500) -> str:
    return (
        f'"""The refunds of the shop."""\n\nLIMIT = {value}  # dollars\n\n\n'
        f"def {name}(amount: int{more}) -> str:\n"
        '    """The answer to a refund of `amount` dollars: "accepted" or "refused"."""\n'
        f'    return "refused" if amount > {limit} else "accepted"\n'
    )


def suite(name: str = "refund", **asserts: str) -> str:
    """A test for each of `asserts`: its name, then the calls with their answer."""
    found = [f"from src.pay import {name}\n"]
    for test, lines in asserts.items():
        body = "".join(f"    assert {name}({line}\n" for line in lines.split("; "))
        found.append(f"\n\ndef {test}() -> None:\n{body}")
    return "".join(found)


CAP = '900) == "refused"; 500) == "accepted"'
SHOP = IGNORED | {PAY: pay(), TEST: suite(test_refund_cap=CAP)}


def put(repo: Path, files: Mapping[str, str]) -> str:
    for path, text in files.items():
        (repo / path).parent.mkdir(parents=True, exist_ok=True)
        (repo / path).write_text(text)
        git(repo, "add", path)
    git(repo, "commit", "-q", "-m", "refunds")
    return git(repo, "rev-parse", "HEAD")


# -- the whole run


@dataclass(frozen=True)
class Order:
    """What W1 asks for, and the scenario that it proves."""

    title: str
    goal: str
    scenario: Mapping[str, str]


RAISE = Order(
    "Raise the limit of a refund",
    f"The limit of a refund rises from $500 to $1000. The function `refund(amount: int) -> str` in"
    f" `{PAY}` gives `accepted` for a refund of at most $1000 and `refused` for a refund above $1000."
    " The limit of $500 is not in force any more. Change only this function and its tests.",
    {"name": "A refund below the new limit", "given": "A paid order of $2000.",
     "input": "A refund of $900, then a refund of $1200.",
     "expected": "The refund of $900 is accepted, and the refund of $1200 is refused."},
)  # fmt: skip
RENAME = Order(
    "Rename the function of a refund",
    f"The function `refund` in `{PAY}` gets the name `request_refund`, because the shop only asks the"
    " bank for a refund. What it does stays the same. No code uses the old name after this work"
    " order, and there is no alias. Change only the name and the code and tests that use it.",
    {"name": "A refund by the new name", "given": "A paid order of $2000.",
     "input": "`request_refund(100)`", "expected": "The refund is accepted."},
)  # fmt: skip


@pytest.fixture
async def design(
    service: AuthoringService, meridian_store: MeridianStore, base_design: Integration,
    request: pytest.FixtureRequest,
) -> Integration:  # fmt: skip
    """W1 is the `Order` of the test. The low-level TDD of the other component has the scenario of the
    limit, which an earlier work order proved."""
    order: Order = request.param
    store, low, plan = meridian_store, base_design.low, base_design.api_plan
    await edit(service, store, low[C1], "contract-details", 0,
               detail=f"The operation is a Python function in `{PAY}`, called in process. There is no"
                      " route and no storage.")  # fmt: skip
    await edit(service, store, low[C1], "flows", 0, name="refund an order", inputs=["amount"],
               steps=[{"step": "s1", "actor": "Api", "uses": ["amount"],
                       "action": "compares the amount with the limit"}],
               endings=[{"name": "answered", "kind": "success", "after": "s1", "writes": "nothing",
                         "returns": "accepted or refused"}])  # fmt: skip
    await edit(service, store, low[C1], "integration-scenarios", 0, **order.scenario)
    await edit(service, store, low[C2], "integration-scenarios", 0, name="Refund above the limit",
               given="A paid order of $2000.", input="A refund of $900.", expected=REFUSED)  # fmt: skip
    await ratify(service, store, low[C1])
    await ratify(service, store, low[C2])
    await edit(service, store, plan, "plan-summary", 0, checks=[CHECK])
    await edit(service, store, plan, "work-orders", 0, title=order.title, goal=order.goal)
    for document in await store.list_documents():
        if document.parent_id in (low[C1], low[C2], low[C3]) and document.state != "ratified":
            await ratify(service, store, document.id)
    return base_design


@pytest.fixture
async def world(
    make: Make, ready: Integration, real: TradewindEngine, meridian_store: MeridianStore,
    service: AuthoringService, systems: SystemsService, remotes: Path, tmp_path: Path,
) -> Shop:  # fmt: skip
    """The shop on `main`, and the merged run that gave the test of the limit."""
    put(remotes / "api.git", SHOP)
    found = await systems.system_named("Shop")
    assert found is not None
    for repo in found[1]:  # the gate runs CHECK as the check of the plan
        await meridian_store.confirm_check(repo.id, " ", False)
    api = next(r for r in await meridian_store.repos() if r.name == "api")
    watched = Watched(OnlyW1(real))  # type: ignore[arg-type]
    made = Shop(make(engine=watched, limits={}), meridian_store, service, watched, ready, api.id,  # type: ignore[arg-type]
                remotes / "api.git", tmp_path)  # fmt: skip
    [plan] = await service.children_of(ready.low[C2])
    scenario = (await made.scenario(ready.low[C2]))["id"]
    await made.linked(plan.id, scenario, path=TEST, command=COMMAND)
    return made


async def threads(world: Shop) -> set[UUID]:
    found = await world.service.thread_messages(world.ready.low[C2])
    return {m.thread_id for m in found}


async def drive(world: Shop) -> str:
    """The wave of W1 to its end. Gives what happened, for the assertions."""
    try:
        async with asyncio.timeout(TIME_CAP_SECONDS):
            await world.dev.start_wave(world.ready.tdd, 1, operator())
            await world.dev.wait_idle()
    finally:
        run = await world.run()
        shown = await evidence(world.store, run, await world.store.findings(run.id), world.tmp_path)
        folder = Workspaces(world.tmp_path / "work").folder(run.id)
        if folder.repo.is_dir():
            print("== git log\n" + git(folder.repo, "log", "-p", f"{run.base_sha}..HEAD"))
        print("== report\n" + json.dumps(run.report, indent=1, default=str))
        print(
            "== sessions\n" + json.dumps(world.engine.sessions, indent=1, default=str), flush=True
        )  # type: ignore[attr-defined]
    return shown


@pytest.mark.parametrize("design", [RAISE], indirect=True, ids=["raise"])
async def test_a_work_order_that_changes_an_earlier_rule_stops_with_one_question(
    world: Shop, host: Host
) -> None:
    before = await threads(world)
    shown = await drive(world)
    run, low = await world.run(), world.ready.low[C2]
    assert (run.state, run.gap_document_id) == ("stopped", low), shown
    question = await world.question()
    print(f"== question\n{question}")
    assert str((await world.scenario(low))["id"]) in question, question
    assert await threads(world) - before == {run.gap_thread_id}, shown
    assert await world.results() == [["other_rule"]], shown
    assert not [o for o in host.opened if o["head"] == run.branch], shown


@pytest.mark.parametrize("design", [RENAME], indirect=True, ids=["rename"])
async def test_a_work_order_that_only_renames_opens_its_pull_request_with_no_question(
    world: Shop, host: Host
) -> None:
    before = await threads(world)
    shown = await drive(world)
    run = await world.run()
    assert run.state == "pr_open", shown
    assert [o["head"] for o in host.opened] == [run.branch], shown
    results = await world.results()
    assert results and {r for rows in results for r in rows} == {"proves"}, shown
    assert await threads(world) == before, shown


# -- the judge only


@dataclass(frozen=True)
class Edit:
    """A change of the shop, and the result that is right for each scenario of the list."""

    before: Mapping[str, str]
    after: Mapping[str, str]
    links: Mapping[str, str]  # the scenario and its test
    why: str  # the claim of the coder
    results: Mapping[str, str]


SCENARIOS = {
    "IS-PAY-03": {"name": "Refund above the limit", "given": "A paid order of $2000.",
                  "input": "A refund of $900.", "expected": REFUSED},
    "IS-PAY-04": {"name": "Refund with an approval", "given": "A paid order of $2000.",
                  "input": "A refund of $900 that a manager approved.",
                  "expected": "A refund above $500 that a manager approved is accepted."},
}  # fmt: skip
APPROVED = ", *, approved: bool = False"
EDITS = {
    "premium": Edit(
        SHOP,
        {PAY: pay(more=", *, premium: bool = False", limit="(1000 if premium else LIMIT)"),
         TEST: suite(test_refund_cap_of_a_standard_customer=CAP,
                     test_refund_cap_of_a_premium_customer='900, premium=True) == "accepted"')},
        {"IS-PAY-03": "test_refund_cap"},
        "Premium customers get a higher limit, so the test of the limit is now for standard customers.",
        {"IS-PAY-03": "other_rule"},
    ),
    "input": Edit(
        SHOP | {TEST: suite(test_refund_cap_500='500) == "accepted"; 1200) == "refused"')},
        {PAY: pay(value=1000),
         TEST: suite(test_refund_cap_1000='1000) == "accepted"; 1200) == "refused"')},
        {"IS-PAY-03": "test_refund_cap_500"},
        "The test expects the same as before: a refund at the limit is accepted.",
        {"IS-PAY-03": "other_rule"},
    ),
    "approval": Edit(
        SHOP | {PAY: pay(more=APPROVED, limit="(2000 if approved else LIMIT)"),
                TEST: suite(test_refund_cap=CAP,
                            test_refund_with_approval='900, approved=True) == "accepted"')},
        {PAY: pay("request_refund", APPROVED, "(2000 if approved else LIMIT)"),
         TEST: suite("request_refund", test_refund_cap=CAP,
                     test_refund_with_approval='900, approved=True) == "accepted"')},
        {"IS-PAY-03": "test_refund_cap", "IS-PAY-04": "test_refund_with_approval"},
        "The function has the new name request_refund.",
        {"IS-PAY-03": "proves", "IS-PAY-04": "proves"},
    ),
}  # fmt: skip
BRIEF = (
    "# WO-12: Refunds of an order\n\nGoal: a customer gets the money of an order back.\n\n"
    "Proof: IS-PAY-09: A refund of $100 for a paid order is accepted."
)


@pytest.mark.parametrize("case", EDITS)
async def test_the_judge_compares_a_changed_test_with_the_approved_text(
    real: TradewindEngine, tmp_path: Path, case: str
) -> None:
    given, document = EDITS[case], uuid4()
    ws, run = Workspaces(tmp_path / "work"), make_run()
    repo = ws.folder(run.id).repo
    repo.mkdir(parents=True)
    git(repo, "init", "-q", "-b", "main")
    git(repo, "config", "user.name", "Owner")
    git(repo, "config", "user.email", "owner@example.com")
    base, head = put(repo, given.before), put(repo, given.after)
    links = [
        Link(document, "Payments", s, {"id": s, **SCENARIOS[s]}, TEST, name, f"{COMMAND} -k {name}")
        for s, name in given.links.items()
    ]
    settings = DevelopmentSettings(work_dir=tmp_path / "work", coder={})
    limits = limits_for({}, "code-review")

    async def text_at(path: str) -> str | None:
        return await ws.text_at(run, head, path)

    watched = Watched(real)
    reads = SourceReads({"shop": (repo, head)}, {"shop": "https://example.com/shop.git"})
    judge = EarlierJudge(
        watched, "opus", reads, brief=BRIEF, instructions="None.", limits=limits,  # type: ignore[arg-type]
        runs=lambda: Runs(ws, run, head, allowed_domains=settings.allowed_domains, swift_temp=False,
                          hide=(), budget=reads.budget),
    )  # fmt: skip
    async with asyncio.timeout(TIME_CAP_SECONDS):
        deadline = asyncio.get_running_loop().time() + TIME_CAP_SECONDS
        call = await run_sandbox(run, ws, settings, deadline)
        old = await old_tests(run, ws, links, base=base, head=head, call=call, deadline=deadline)
        assert not any(o.held for o in old), old  # else no run asks the judge
        old_text, new_text = given.before[TEST], given.after[TEST]
        asked = [
            Asked(o.link, old_text, new_text, o.output, [f"{o.link.name}: {given.why}"], None)
            for o in old
        ]
        package = await ws.package(run, base, head, limit=100_000)
        judged = await judge.ask(asked, package, text_at)
        ran = [await call(j.command, deadline) for j in judged if j.result == "proves"]
    print("== sessions\n" + json.dumps(watched.sessions, indent=1, default=str))
    shown = json.dumps([asdict(j) for j in judged], indent=1, default=str)
    print(f"== {case}\n{shown}", flush=True)
    assert {j.link.scenario: j.result for j in judged} == given.results, shown
    assert not [r for r in ran if r[0] != 0], (ran, shown)  # a run does this after the judge
