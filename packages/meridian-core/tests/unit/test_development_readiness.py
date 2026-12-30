"""When a wave can start, and the tag of each work order (pure)."""

from dataclasses import replace
from datetime import UTC, datetime
from typing import Literal
from uuid import uuid4

import pytest

from meridian.application.development.ports import (
    DevRunRow,
    IntegrationRecord,
    RunState,
    StepResult,
)
from meridian.application.development.readiness import (
    NOT_SET_UP,
    Order,
    component_repo,
    integration_repo,
    lowest_wave,
    ssh_host,
    start_reason,
    tag,
    to_start,
)
from meridian.application.docmodel.placement import Component, Placement, Step
from meridian.application.ports import RepoRow
from meridian.application.systems.service import Tag

NOW = datetime.now(UTC)
API = RepoRow(
    uuid4(), "api", "git@github.com:acme/api.git", "main", None,
    check_command="make check", check_confirmed_at=NOW,
)  # fmt: skip


def run(state: RunState, **fields: object) -> DevRunRow:
    row = DevRunRow(
        id=uuid4(), tdd_id=uuid4(), plan_id=uuid4(), plan_revision_id=uuid4(), component="C1",
        work_order="WO-1", title="T", repo_id=API.id, branch="meridian/wo-1", base_ref="main",
        base_sha=None, head_sha=None, state=state, tier_start="standard", tier_now="standard",
        session_id=None, report=None, gap_document_id=None, gap_thread_id=None, stop_reason=None,
        error=None, created_at=NOW, started_at=None, ended_at=None,
        rounds_pre=0, reviewed_sha=None, pr_number=None, pr_url=None,
    )  # fmt: skip
    return replace(row, **fields)  # type: ignore[arg-type]


def order(wo: str = "WO-1", wave: int | None = 1, **fields: object) -> Order:
    made = Order(
        plan_id=uuid4(), component="C1", work_order=wo, title="T", wave=wave, tier="standard",
        repo=API, needs_ticket=False, done=False, run=None,
    )  # fmt: skip
    return replace(made, **fields)  # type: ignore[arg-type]


HAND = "the system has more than one repo"


def iwo(wo: str = "IWO-1", wave: int | None = 1, **fields: object) -> Order:
    return order(wo, wave, component="integration", tier=None, **fields)


def reason(orders: list[Order], wave: int | None = 1, **kw: object) -> str | None:
    args: dict[str, object] = {"set_up": True, "out_of_date": False, "hosts": {"github.com"}}
    return start_reason(orders, wave, **(args | kw))  # type: ignore[arg-type]


def test_a_ready_wave_has_no_reason() -> None:
    assert reason([order(), order("WO-2"), iwo(wave=2, repo=HAND)]) is None


def test_a_start_check_is_a_reason_before_those_of_the_waves() -> None:
    starts = "Meridian starts api on main first"
    assert reason([order()], starts=starts) == starts
    assert reason([order(run=run("merged"))], starts=starts) == starts
    assert reason([order()], 2, starts=starts) == starts
    assert reason([order()], starts=starts, out_of_date=True) != starts
    assert reason([order()], starts=starts, set_up=False) == NOT_SET_UP


def test_each_reason_in_its_order() -> None:
    plain = [order()]
    assert reason(plain, set_up=False, out_of_date=True) == NOT_SET_UP
    assert reason(plain, out_of_date=True) == "The queue is out of date: rebuild it first"
    assert reason([order(run=run("merged"))]) == "Each wave is complete"
    assert reason([order(wave=None)]) == "No work order is in a wave"
    later = [order(), order("WO-2", 2)]
    assert reason(later, 2) == "Wave 1 is not complete"
    assert reason([order(done=True), order("WO-2", 2)], 1) == "Wave 1 is complete"
    assert reason([order(run=run("waiting")), order("WO-2")]) == "A run of wave 1 is going"
    assert reason([order(run=run("coding"))]) == "A run of wave 1 is going"
    assert reason([order(run=run("coded"))]) == "Each work order of wave 1 has a run"
    assert reason([iwo(repo=HAND)]) == "Each work order that an agent can build is complete"
    assert reason([order(repo="The TDD names no system")]) == "The TDD names no system"
    unconfirmed = replace(API, check_confirmed_at=None)
    assert reason([order(repo=unconfirmed)]) == "Confirm the check command of api"
    https = replace(API, url="https://github.com/acme/api.git")
    assert reason([order(repo=https)]) == "Use an SSH URL for api"
    other = replace(API, url="git@gitlab.com:acme/api.git")
    assert reason([order(repo=other)]) == "No token for pull requests on gitlab.com"
    plane = replace(API, url="ssh://git@app.plane.so/acme/api.git")
    assert reason([order(repo=plane)]) == "No token for pull requests on app.plane.so"
    assert reason([order(needs_ticket=True)]) == "Make the tickets first: WO-1 has no ticket"


def test_a_reason_that_the_owner_can_act_on_is_a_step() -> None:
    unconfirmed = replace(API, check_confirmed_at=None)
    https = replace(API, url="https://github.com/acme/api.git")
    for made in (order(repo=unconfirmed), order(repo=https), order(needs_ticket=True)):
        assert isinstance(reason([made]), Step)
    assert isinstance(reason([order(repo=Step("Give the repo"))]), Step)
    for why in (
        reason([order(repo="Build server names no repo")]),
        reason([order(repo=replace(API, url="git@gitlab.com:acme/api.git"))]),
        reason([order(run=run("coding"))]),
    ):
        assert why is not None and not isinstance(why, Step)


def test_the_first_work_order_with_a_reason_wins() -> None:
    orders = [order(), order("WO-2", needs_ticket=True), order("WO-3", repo="C3 names no repo")]
    assert reason(orders) == "Make the tickets first: WO-2 has no ticket"


def test_a_complete_or_started_work_order_needs_no_check() -> None:
    orders = [
        order(),
        order("WO-2", repo="C2 names no repo", done=True),
        order("WO-3", needs_ticket=True, run=run("failed")),
    ]
    assert reason(orders) is None
    assert [o.work_order for o in to_start(orders, 1)] == ["WO-1"]


def test_lowest_wave_skips_complete_ones() -> None:
    orders = [
        order(run=run("merged")),
        order("WO-2", done=True),
        order("WO-3", 2, run=run("coded")),
        order("WO-4", 3),
    ]
    assert lowest_wave(orders) == 2
    assert lowest_wave(orders[:2]) is None
    # a closed run does not complete its work order, and code does not start it again: the
    # owner closes its ticket
    closed = [order(run=run("closed"))]
    assert lowest_wave(closed) == 1
    assert to_start(closed, 1) == []
    assert reason(closed) == "Each work order of wave 1 has a run"


def test_component_repo() -> None:
    place = Placement("Shop", None, [Component("C1", "Api", None, None, "api", None),
                                     Component("C2", "Store", None, None, None, None),
                                     Component("C3", "Web", None, None, "web", "new")], False)  # fmt: skip
    assert component_repo("C1", place, [API]) == API
    assert component_repo("C2", place, [API]) == "Store names no repo"
    assert component_repo("C3", place, [API]) == "The repo web of Web is not in Systems"
    assert (
        component_repo("C1", Placement(None, None, [], False), [API]) == "The TDD names no system"
    )


def test_an_integration_order_of_one_repo_starts_as_the_others() -> None:
    assert [o.work_order for o in to_start([iwo()], 1)] == ["IWO-1"]
    assert reason([iwo()]) is None
    assert reason([iwo(needs_ticket=True)]) == "Make the tickets first: IWO-1 has no ticket"
    unconfirmed = replace(API, check_confirmed_at=None)
    assert reason([iwo(repo=unconfirmed)]) == "Confirm the check command of api"
    assert reason([iwo(run=run("failed"))]) == "Each work order of wave 1 has a run"


def test_an_integration_order_built_by_hand_never_blocks_its_wave() -> None:
    orders = [order(), iwo(repo=HAND, needs_ticket=True)]
    assert [o.work_order for o in to_start(orders, 1)] == ["WO-1"]
    assert reason(orders) is None
    assert reason([order(run=run("failed")), iwo(repo=HAND)]) == (
        "Each work order of wave 1 that an agent can build has a run"
    )
    started = [order(run=run("failed")), iwo(repo=HAND, run=run("failed"))]
    assert reason(started) == "Each work order of wave 1 has a run"


def test_an_order_built_by_hand_with_no_run_does_not_hold_the_later_waves() -> None:
    orders = [iwo(wave=1, repo=HAND), order("WO-2", 2)]
    assert lowest_wave(orders) == 2
    assert reason(orders, wave=2) is None


def test_an_order_with_a_run_whose_components_moved_to_a_second_repo_holds_its_wave() -> None:
    orders = [iwo(wave=1, repo=HAND, run=run("pr_open")), order("WO-2", 2)]
    assert lowest_wave(orders) == 1
    assert reason(orders, wave=2) == "Wave 1 is not complete"
    assert reason(orders, wave=1) == "Each work order of wave 1 has a run"


SHOP = RepoRow(uuid4(), "shop", "git@github.com:acme/shop.git", "main", None)


def placed(*repos: str | None) -> Placement:
    parts = [Component(f"C{n}", f"Part{n}", None, None, r, None) for n, r in enumerate(repos, 1)]
    return Placement("Shop", None, parts, False)


@pytest.mark.parametrize(
    ("components", "place", "repos", "found"),
    [
        (("C1", "C2"), placed("api", "api", "shop"), [API, SHOP], API),
        (("C1", "C2"), placed("api", "api", None), [API], API),  # C3 is not needed
        (
            ("C1", "C2"),
            placed("shop", "api"),
            [API, SHOP],
            "its components are in more than one repo (api, shop)",
        ),
        (("C1", "C2"), placed("api", "new"), [API], "The repo new of Part2 is not in Systems"),
        (("C1", "C2"), placed("api", None), [API], "Part2 names no repo"),
        ((), placed("api"), [API], "its scenarios name no component"),
    ],
)
def test_integration_repo(
    components: tuple[str, ...], place: Placement, repos: list[RepoRow], found: RepoRow | str
) -> None:
    assert integration_repo(components, place, repos) == found


def test_component_repo_gives_why_first() -> None:
    why = "Give the repo of the module Checkout in Systems"
    place = Placement("Shop", "new", [Component("C1", "Cart", "Checkout", "new", "shop", "new", why)], True)  # fmt: skip
    assert component_repo("C1", place, [API]) == why


@pytest.mark.parametrize(
    ("url", "host"),
    [
        ("git@github.com:acme/api.git", "github.com"),
        ("git@GitHub.com:acme/api.git", "github.com"),
        ("ssh://git@github.com:22/acme/api.git", "github.com"),
        ("ssh://github.com/acme/api.git", "github.com"),
        ("https://github.com/acme/api.git", None),
        ("/tmp/api.git", None),
    ],
)
def test_ssh_host(url: str, host: str | None) -> None:
    assert ssh_host(url) == host


def test_tags() -> None:
    assert tag(None) == Tag("none", "not started")
    assert tag(None, waits=2) == Tag("none", "not started", "waits for wave 2")
    assert tag(None, by_hand=HAND) == Tag("none", "not built yet", f"built by hand: {HAND}")
    assert tag(None, done=True) == Tag("ok", "done outside Meridian")
    assert tag(run("failed"), done=True) == Tag("ok", "done outside Meridian")
    assert tag(run("merged")) == Tag("ok", "merged")
    assert tag(run("closed")) == Tag("none", "closed", "the wave waits for its ticket")
    assert tag(run("closed"), done=True) == Tag("ok", "done outside Meridian")
    assert tag(run("waiting")) == Tag("none", "waiting for a slot")
    assert tag(run("waiting"), paused=True) == Tag(
        "none", "waiting for a slot", "Development is paused"
    )
    # no session yet: the check command runs
    assert tag(run("coding"), profile="sonnet") == Tag(
        "work", "coding", "the check command runs on main first"
    )
    # "Start without the check": it does not run
    assert tag(run("coding"), profile="sonnet", skips_check=True) == Tag(
        "work", "coding", "standard · sonnet"
    )
    # the tier and the profile; the page adds the minutes and the commits (the view has them)
    assert tag(run("coding", base_sha="a1")) == Tag("work", "coding", "standard")
    assert tag(run("coding", base_sha="a1", tier_now="complex"), profile="opus") == Tag(
        "work", "coding", "complex · opus"
    )
    assert tag(run("coding", base_sha="a1"), profile="sonnet", done=True) == Tag(
        "work", "coding", "standard · sonnet"
    )
    assert tag(run("coded")) == Tag("work", "coded", "waits for a slot for the review")
    assert tag(run("review")) == Tag("work", "review")
    assert tag(run("review", rounds_pre=2)) == Tag("work", "review", "round 2 of 5")
    assert tag(run("fixing", rounds_pre=3, tier_now="complex")) == Tag(
        "work", "fixing", "round 3 of 5 · complex"
    )
    # a round after the PR counts `rounds_post`, apart from the rounds before it
    after = run("fixing", pr_number=7, rounds_pre=4, rounds_post=2, tier_now="complex")
    assert tag(after) == Tag("work", "fixing", "round 2 of 5 after the PR · complex")
    assert tag(after, gate_only=True) == Tag("work", "fixing", "the gate on the new head")
    assert tag(run("gate"), done=True) == Tag("work", "gate", "the checks and the scans")
    checking = Tag("work", "checking", "CI is running")
    assert tag(run("pr_open", pr_number=7)) == checking
    assert tag(run("pr_open", verdict="checking")) == checking
    assert tag(run("pr_open", verdict="passes")) == Tag("you", "passes", "ready to merge")
    reasons = [{"kind": "ci", "text": "CI failed on the head: test"},
               {"kind": "mergeable", "text": "The PR cannot be merged (dirty)"}]  # fmt: skip
    assert tag(run("pr_open", verdict="has_issues", verdict_reasons=reasons)) == Tag(
        "you", "has issues", "CI failed on the head: test"
    )
    for state, text in (("stopped", "The work order left the plan"),
                        ("interrupted", "Meridian stopped")):  # fmt: skip
        assert tag(run(state, stop_reason=text)) == Tag("you", state, text)  # type: ignore[arg-type]
    assert tag(run("failed", error="The session reached its limit of 400 tool calls.")) == Tag(
        "you", "failed", "The session reached its limit of 400 tool calls."
    )


def test_the_line_of_an_integration_run_says_who_works() -> None:
    def line(
        state: RunState, corrects: Literal["code", "test"] | None = None, **f: object
    ) -> str | None:
        one = run(state, component="integration", **f)
        return tag(one, profile="sonnet", corrects=corrects).why

    assert line("coding") == "the check command runs on main first"
    assert line("coding", base_sha="a1") == "the test agent"
    kept = IntegrationRecord((), uuid4(), "h", step=StepResult("h", {}))
    assert line("review", rounds_pre=2, head_sha="h2", integration=kept) == "the scenarios run"
    assert line("review", head_sha="h", integration=kept) is None
    assert line("review", rounds_pre=2, head_sha="h", integration=kept) == "round 2 of 5"
    assert line("fixing", "code", rounds_pre=1) == "corrects the code · round 1 of 5"
    assert line("fixing", "test", rounds_pre=1) == "corrects the test · round 1 of 5"
    after = {"pr_number": 7, "rounds_pre": 4, "rounds_post": 2}
    assert line("fixing", "code", **after) == "corrects the code · round 2 of 5 after the PR"
    # before the session of the first round opens
    assert line("fixing", rounds_pre=1) == "round 1 of 5 · standard"


def test_the_pr_review_tag() -> None:
    assert tag(run("pr_review", pr_number=7, tier_now="complex")) == Tag(
        "work", "PR review", "complex"
    )


def test_the_tag_of_pr_brief() -> None:
    assert tag(run("pr_brief", pr_number=7, tier_now="complex")) == Tag(
        "work", "Writing the review brief", "complex"
    )


def test_the_tag_of_pr_decisions() -> None:
    assert tag(run("pr_decisions", pr_number=7, tier_now="complex")) == Tag(
        "work", "Checking the decisions", "complex"
    )


def test_repo_path_gives_the_owner_and_the_repo_of_an_ssh_url() -> None:
    from meridian.application.development.readiness import repo_path

    assert repo_path("git@github.com:o/r.git") == ("o", "r")
    assert repo_path("ssh://git@github.com/o/r.git") == ("o", "r")
    assert repo_path("ssh://git@github.com/o/r") == ("o", "r")
    with pytest.raises(ValueError):
        repo_path("https://github.com/o/r")


def test_a_checking_tag_shows_its_first_reason() -> None:
    reasons = [{"kind": "review", "text": "The PR review has not run yet"}]
    assert tag(run("pr_open", verdict="checking", verdict_reasons=reasons)) == Tag(
        "work", "checking", "The PR review has not run yet"
    )


def test_component_repo_gives_the_no_module_text() -> None:
    why = "No module named Checkout in Systems"
    place = Placement("Shop", "new", [Component("C1", "Cart", "Checkout", "new", "shop", "new", why)], True)  # fmt: skip
    assert component_repo("C1", place, [API]) == why
