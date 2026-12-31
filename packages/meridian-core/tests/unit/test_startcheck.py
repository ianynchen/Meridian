"""Which repos need a start check, and why the next wave waits for one (pure)."""

from dataclasses import replace
from datetime import UTC, datetime, timedelta
from uuid import uuid4

import pytest
from test_development_readiness import order, run

from meridian.application.development.ports import DevRunRow, RunState, StartCheckRow, StartState
from meridian.application.development.startcheck import (
    RepoStart,
    barrier_open,
    repo_starts,
    unrecorded,
    wait_reason,
)
from meridian.application.docmodel.placement import Step
from meridian.application.ports import RepoRow

T0 = datetime(2026, 12, 30, tzinfo=UTC)
SHA = "abc1234def"


def at(minute: int) -> datetime:
    return T0 + timedelta(minutes=minute)


def repo(name: str = "shop", command: str | None = "make up", confirmed: int = 10) -> RepoRow:
    return RepoRow(
        uuid4(), name, f"git@github.com:acme/{name}.git", "main", None,
        start_command=command, start_confirmed_at=at(confirmed) if command else None,
    )  # fmt: skip


SHOP = repo()


def merged(minute: int, of: RepoRow = SHOP) -> DevRunRow:
    return run("merged", repo_id=of.id, ended_at=at(minute))


def check(
    state: StartState, created: int = 30, of: RepoRow = SHOP, sha: str | None = SHA
) -> StartCheckRow:
    return StartCheckRow(
        id=uuid4(), tdd_id=uuid4(), repo_id=of.id, state=state, sha=sha, reason=None, output="",
        actor="meridian", skipped_by=None, created_at=at(created), started_at=None, ended_at=None,
    )  # fmt: skip


@pytest.mark.parametrize(
    ("lowest", "first", "is_open"),
    [
        (None, "merged", True),  # after the last wave
        (2, None, True),  # wave 2 did not start
        (2, "coding", False),
        (2, "merged", False),  # a new plan added a work order to a wave with a merge
    ],
)
def test_the_barrier_is_open_between_two_waves(
    lowest: int | None, first: str | None, is_open: bool
) -> None:
    orders = [
        order(run=run("merged")),
        order("WO-2", 2, run=run(first) if first else None),  # type: ignore[arg-type]
        order("WO-3", 2),
    ]
    assert barrier_open(orders, lowest) is is_open


OPEN = "The pull request of WO-API-02 is not merged or closed yet"


@pytest.mark.parametrize(
    ("state", "pr", "done", "of", "lowest", "next_run", "why"),
    [
        ("pr_open", 7, True, SHOP, 2, None, OPEN),
        ("fixing", 7, True, SHOP, 2, None, OPEN),
        ("stopped", 7, True, SHOP, 2, None, OPEN),
        ("pr_open", 7, True, SHOP, None, "merged", OPEN),  # the last wave
        ("merged", 7, True, SHOP, 2, None, None),
        ("closed", 7, True, SHOP, 2, None, None),
        ("failed", None, True, SHOP, 2, None, None),  # no pull request
        ("pr_open", 7, False, SHOP, 1, None, None),  # its wave holds
        ("pr_open", 7, True, SHOP, 1, None, None),  # another order of its wave holds
        ("pr_open", 7, True, SHOP, 2, "coding", None),  # the middle of wave 2
        ("pr_open", 7, True, repo(command=None), 2, None, None),
        ("pr_open", 7, True, "The TDD names no system", 2, None, None),
    ],
)
def test_the_next_wave_waits_for_a_merge_that_is_not_recorded(
    state: RunState, pr: int | None, done: bool, of: RepoRow | str, lowest: int | None,
    next_run: RunState | None, why: str | None,
) -> None:  # fmt: skip
    orders = [
        order("WO-API-01", run=run("merged"), repo=SHOP),
        order("WO-API-02", run=run(state, pr_number=pr), done=done, repo=of),
        order("WO-WEB-01", 2, run=run(next_run) if next_run else None),
    ]
    reason = unrecorded(orders, lowest)
    assert reason == why
    assert not isinstance(reason, Step)


@pytest.mark.parametrize(
    ("runs", "checks", "due"),
    [
        ([merged(20)], [], True),
        ([merged(5)], [], None),  # before the confirmation
        ([run("merged", repo_id=uuid4(), ended_at=at(20))], [], None),  # of another repo
        ([run("closed", repo_id=SHOP.id, ended_at=at(20))], [], None),
        ([], [], None),
        ([merged(20)], [check("passed")], False),
        ([merged(20), merged(40)], [check("passed")], True),
        ([merged(20)], [check("skipped")], False),
        ([merged(40)], [check("skipped")], True),
        ([merged(20)], [check("red")], False),
        ([merged(20)], [check("waiting")], False),
        ([merged(20)], [check("running")], False),
        ([merged(20)], [check("interrupted")], True),
        ([merged(5)], [check("interrupted", 6)], True),  # also with an old merge
        ([merged(20)], [check("interrupted", 25), check("passed")], False),  # the last one counts
        ([merged(8)], [check("passed", 7)], False),  # a new command, and no merge after it
    ],
)
def test_when_a_check_is_due(
    runs: list[DevRunRow], checks: list[StartCheckRow], due: bool | None
) -> None:
    """`due` None: the repo has no line."""
    last = checks[-1] if checks else None
    expected = () if due is None else (RepoStart(SHOP, last, due),)
    assert repo_starts([SHOP], runs, checks, open=True) == expected
    # in the middle of a wave nothing is due, and the last check still shows
    closed = () if last is None else (RepoStart(SHOP, last, False),)
    assert repo_starts([SHOP], runs, checks, open=False) == closed


def test_a_repo_with_no_command_or_not_in_systems_holds_nothing() -> None:
    bare = replace(SHOP, start_command=None, start_confirmed_at=None)
    assert repo_starts([bare], [merged(20)], [check("red")], open=True) == ()
    assert repo_starts([], [merged(20)], [check("red")], open=True) == ()


def test_each_repo_has_its_own_check() -> None:
    web = repo("web")
    red = check("red", of=web)
    assert repo_starts([SHOP, web], [merged(20), merged(20, web)], [red], open=True) == (
        RepoStart(SHOP, None, True), RepoStart(web, red, False),
    )  # fmt: skip


@pytest.mark.parametrize(
    ("last", "due", "why"),
    [
        (None, True, "Meridian starts shop on main first"),
        (check("interrupted"), True, "Meridian starts shop on main first"),
        (check("waiting"), False, "Meridian starts shop on main first"),
        (check("running"), False, "Meridian starts shop on main first"),
        (check("passed"), False, None),
        (check("skipped"), False, None),
        (check("red"), False, "shop does not start on main (abc1234)"),
        (check("red"), True, "Meridian starts shop on main first"),  # not the step of the owner
        (check("red", sha=None), False, "shop does not start on main"),  # no clone
    ],
)
def test_why_the_next_wave_waits(last: StartCheckRow | None, due: bool, why: str | None) -> None:
    reason = wait_reason([RepoStart(SHOP, last, due)])
    assert reason == why
    assert isinstance(reason, Step) is (last is not None and last.state == "red" and not due)


def test_a_red_check_is_the_first_reason_and_the_branch_is_that_of_the_repo() -> None:
    web = replace(repo("web"), branch="trunk")
    going = RepoStart(SHOP, check("running"), False)
    red = RepoStart(web, check("red", of=web), False)
    assert wait_reason([going, red]) == "web does not start on trunk (abc1234)"
    assert wait_reason([RepoStart(web, None, True)]) == "Meridian starts web on trunk first"
    assert wait_reason([]) is None
