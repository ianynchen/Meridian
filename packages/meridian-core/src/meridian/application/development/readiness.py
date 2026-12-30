"""When a wave of a TDD's work queue can start, and the tag of each work order on the Plans
page (development stage spec, "The flow of one work order": a wave is a barrier). Pure: the
service reads the rows."""

from collections.abc import Collection, Sequence
from dataclasses import dataclass
from typing import Literal
from urllib.parse import urlsplit
from uuid import UUID

from meridian.application.development.integration import break_results, is_integration
from meridian.application.development.ports import ACTIVE, CAP, DevRunRow
from meridian.application.docmodel.placement import Placement, Step
from meridian.application.docmodel.queue import INTEGRATION, Tier
from meridian.application.ports import RepoRow
from meridian.application.systems.service import Tag
from meridian.application.tickets.service import OUT_OF_DATE

NOT_SET_UP = "Development is not set up in meridian.toml"
#: The states of a run that holds a slot, or waits for one.
GOING = frozenset({"waiting", "coding"})


@dataclass(frozen=True)
class Order:
    """A work order of a wave of the queue. `repo` is its component's repo, or why it has
    none (for an integration work order: `integration_repo`); `needs_ticket`: it has a ticket
    target and no ticket there yet; `done`: its ticket reads done; `run`: its newest run; `waits`:
    why it is in no wave (None: it is in one)."""

    plan_id: UUID
    component: str
    work_order: str
    title: str
    wave: int | None
    tier: Tier | None
    repo: RepoRow | str
    needs_ticket: bool
    done: bool
    run: DevRunRow | None
    waits: str | None = None


def complete(order: Order) -> bool:
    """Merged, or done outside Meridian."""
    return order.done or (order.run is not None and order.run.state == "merged")


def lowest_wave(orders: Sequence[Order]) -> int | None:
    """The lowest wave that holds; None when no wave does."""
    return min((o.wave for o in orders if o.wave is not None and holds(o)), default=None)


def holds(order: Order) -> bool:
    """The wave waits for this order: it is not complete, and it is not an order built by hand
    with no run."""
    return not complete(order) and not (by_hand(order) and order.run is None)


def by_hand(order: Order) -> bool:
    """An integration work order with no repo: the owner builds it."""
    return order.component == INTEGRATION and isinstance(order.repo, str)


def to_start(orders: Sequence[Order], wave: int | None) -> list[Order]:
    """The work orders of `wave` that an agent can build, are not complete and have no run.
    A run whose PR was closed on GitHub is not started again: the owner closes its ticket."""
    return [
        o for o in orders if o.wave == wave and not by_hand(o) and not complete(o) and o.run is None
    ]


def start_reason(
    orders: Sequence[Order],
    wave: int | None,
    *,
    set_up: bool,
    out_of_date: bool,
    hosts: Collection[str],
    starts: str | None = None,
) -> str | None:
    """Why "Start wave `wave`" is off, or None; the first reason wins (a `Step`: the owner can act on
    it). `hosts`: the
    hosts with a pull request adapter; `starts`: why the start checks hold the next wave."""
    if not set_up:
        return NOT_SET_UP
    if out_of_date:
        return OUT_OF_DATE
    if starts is not None:
        return starts
    lowest = lowest_wave(orders)
    if lowest is None:
        waved = [o for o in orders if o.wave is not None]
        if not waved:
            return "No work order is in a wave"
        if all(complete(o) for o in waved):
            return "Each wave is complete"
        return "Each work order that an agent can build is complete"
    if wave != lowest:
        return (
            f"Wave {lowest} is not complete"
            if wave is None or wave > lowest
            else (f"Wave {wave} is complete")
        )
    if any(o.wave == wave and o.run is not None and o.run.state in GOING for o in orders):
        return f"A run of wave {wave} is going"
    todo = to_start(orders, wave)
    if not todo:  # the wave holds, so what holds it has a run
        for_owner = any(o.wave == wave and by_hand(o) and o.run is None for o in orders)
        which = " that an agent can build" if for_owner else ""
        return f"Each work order of wave {wave}{which} has a run"
    for order in todo:
        if (why := _repo_reason(order.repo, hosts)) is not None:
            return why
        if order.needs_ticket:
            return Step(f"Make the tickets first: {order.work_order} has no ticket")
    return None


def _repo_reason(repo: RepoRow | str, hosts: Collection[str]) -> str | None:
    if isinstance(repo, str):
        return repo
    if repo.check_confirmed_at is None:
        return Step(f"Confirm the check command of {repo.name}")
    host = ssh_host(repo.url)
    if host is None:  # the scan's git has no credential for HTTPS
        return Step(f"Use an SSH URL for {repo.name}")
    return None if host in hosts else no_code_host(host)


def no_code_host(host: str) -> str:
    """The reason when no tracker gives a pull request adapter for `host`."""
    return f"No token for pull requests on {host}"


def component_repo(component: str, place: Placement, repos: Sequence[RepoRow]) -> RepoRow | str:
    """The repo of `component` in the TDD's system, or why it has none."""
    if (why := place.why_of(component)) is not None:
        return why
    if place.system is None:
        return "The TDD names no system"
    name, repo, _ = place.repo_of(component)
    if repo is None:
        return f"{name} names no repo"
    row = next((r for r in repos if r.name == repo), None)
    return row or f"The repo {repo} of {name} is not in Systems"


def integration_repo(
    components: Sequence[str], place: Placement, repos: Sequence[RepoRow]
) -> RepoRow | str:
    """The one repo of `components` (those of the order's scenarios), or why an integration
    work order has none."""
    if not components:
        return "its scenarios name no component"
    found = []
    for component in components:
        repo = component_repo(component, place, repos)
        if isinstance(repo, str):
            return repo
        found.append(repo)
    names = sorted({r.name for r in found})
    if len(names) > 1:
        return f"its components are in more than one repo ({', '.join(names)})"
    return found[0]


def ssh_host(url: str) -> str | None:
    """The host of an SSH URL (`ssh://…` or `git@host:path`), lower case; None for another."""
    if url.startswith("ssh://"):
        return urlsplit(url).hostname
    if url.startswith("git@") and ":" in url:
        return url[len("git@") :].partition(":")[0].lower()
    return None


def repo_path(url: str) -> tuple[str, str]:
    """The owner and the repo of an SSH URL: `git@github.com:o/r.git` or
    `ssh://git@github.com/o/r.git` gives `("o", "r")`. Raises `ValueError` for another form."""
    if url.startswith("ssh://"):
        path = urlsplit(url).path
    elif url.startswith("git@"):
        path = url.partition(":")[2]
    else:
        raise ValueError(f"Not an SSH URL: {url}")
    owner, _, name = path.strip("/").removesuffix(".git").partition("/")
    if not owner or not name or "/" in name:
        raise ValueError(f"No owner and repo in {url}")
    return owner, name


def tag(
    run: DevRunRow | None,
    *,
    by_hand: str | None = None,
    done: bool = False,
    waits: int | None = None,
    profile: str | None = None,
    paused: bool = False,
    queued: bool = True,
    gate_only: bool = False,
    skips_check: bool = False,
    corrects: Literal["code", "test"] | None = None,
) -> Tag:
    """The state tag of a work order and the line under it. `waits`: the lowest wave that is
    not complete, when the work order is in a later one; `profile`: of a coding run's session
    (the page adds its minutes and its commits); `queued`: the work order is in a wave of the queue,
    so the wave waits for the ticket of its `closed` run. A `fixing` run's round is `rounds_pre`, which
    counts the round from its start, or `rounds_post` after the PR; `gate_only`: the pass
    that runs only the gate on a new head, which is not a round; `skips_check`: the newest press
    was "Start without the check"; `corrects`: what the agent of an integration run's round works
    on, when its session is open."""
    state = None if run is None else run.state
    if state == "merged":
        return Tag("ok", "merged")
    if done and state not in ACTIVE:
        return Tag("ok", "done outside Meridian")
    if run is None:
        if by_hand is not None:
            return Tag("none", "not built yet", f"built by hand: {by_hand}")
        return Tag("none", "not started", None if waits is None else f"waits for wave {waits}")
    if state == "waiting":
        return Tag("none", "waiting for a slot", "Development is paused" if paused else None)
    if state == "coding":
        if run.base_sha is None and not skips_check:  # no session yet
            return Tag("work", "coding", f"the check command runs on {run.base_ref} first")
        if is_integration(run):
            return Tag("work", "coding", "the test agent")
        return Tag("work", "coding", " · ".join(p for p in (run.tier_now, profile) if p))
    if state == "coded":
        return Tag("work", "coded", "waits for a slot for the review")
    if state == "review":
        if is_integration(run) and break_results(run) is None:
            return Tag("work", "review", "the scenarios run")
        return Tag("work", "review", f"round {run.rounds_pre} of {CAP}" if run.rounds_pre else None)
    if state == "fixing":
        if run.pr_number is not None:  # a round after the PR
            if gate_only:
                return Tag("work", "fixing", "the gate on the new head")
            count = f"round {run.rounds_post} of {CAP} after the PR"
        else:
            count = f"round {run.rounds_pre} of {CAP}"
        if corrects is not None:
            return Tag("work", "fixing", f"corrects the {corrects} · {count}")
        return Tag("work", "fixing", f"{count} · {run.tier_now}")
    if state == "gate":
        return Tag("work", "gate", "the checks and the scans")
    if state == "pr_review":
        return Tag("work", "PR review", run.tier_now)
    if state == "pr_decisions":
        return Tag("work", "Checking the decisions", run.tier_now)
    if state == "pr_brief":
        return Tag("work", "Writing the review brief", run.tier_now)
    if state == "pr_open":
        if run.verdict == "passes":
            return Tag("you", "passes", "ready to merge")
        if run.verdict == "has_issues":
            first = run.verdict_reasons[0]["text"] if run.verdict_reasons else None
            return Tag("you", "has issues", first)
        first = run.verdict_reasons[0]["text"] if run.verdict_reasons else "CI is running"
        return Tag("work", "checking", first)
    if state in ("stopped", "failed", "interrupted"):
        return Tag("you", run.state, run.error if state == "failed" else run.stop_reason)
    if state == "closed":
        return Tag("none", "closed", "the wave waits for its ticket" if queued else None)
    return Tag("none", run.state)
