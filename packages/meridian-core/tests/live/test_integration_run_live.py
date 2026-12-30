"""An integration run with real parts (MERIDIAN-158): the scenario step in the real sandbox with a
real PostgreSQL, and one whole run with real agents.

- `MERIDIAN_RUN_SANDBOX_LIVE=1`: the real `srt`, Docker and Compose; no model. The image
  `pgvector/pgvector:pg18` must be on this machine.
- `MERIDIAN_RUN_AGENT_LIVE=1`: Orders gives dollars and Billing reads cents, and the tests of both
  modules are green. One integration work order goes from its start to an open pull request, with the
  real `TradewindEngine` (Sonnet agents, Opus reviewer), the real `srt`, `gitleaks` and `semgrep`,
  and a fake code host. No assertion reads the words of a model. It also needs `MERIDIAN_TEST_DSN`.
  The run prints each session (prompts, answers, commands, usage), so `-s` keeps them in a log.
"""

import asyncio
import json
import os
import sys
import time
from collections.abc import Collection
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "integration"))

from test_development_gate import commit
from test_frd import latest
from test_integration_plan_checks import IWO, SYS, W1B
from test_integration_runs import git, one_repo, press, tickets_done
from test_local_services_live import Sandbox, left, sandbox  # noqa: F401
from test_low_level_state import C2, C3
from test_proven_findings_live import (  # noqa: F401
    C1,
    CHECK,
    Host,
    Integration,
    Make,
    base_design,
    edit,
    embedder,
    engine,
    evidence,
    host,
    hub,
    make,
    meridian_store,
    migrated_schema,
    queued,
    real,
    remotes,
    reviewed_prs,
    run_of,
    service,
    shop,
    systems,
    tickets,
)
from test_tdd_ratify import ratify
from test_ticket_service import Hub
from test_work_queue_service import W1, W2, W3

from meridian.adapters.store import MeridianStore
from meridian.application.assistants.engine import EngineTurn
from meridian.application.assistants.prompts import integration_test_system
from meridian.application.assistants.tradewind_engine import TradewindEngine
from meridian.application.authoring import AuthoringService
from meridian.application.development.gate import run_sandbox
from meridian.application.development.integration import Break
from meridian.application.development.ports import SCENARIO_BREAK, SCENARIO_TEST, DevRunRow
from meridian.application.development.scenariostep import ScenarioTest, scenario_step
from meridian.application.development.settings import DevelopmentSettings
from meridian.application.development.workspace import Workspaces
from meridian.application.identity import operator
from meridian.application.systems.service import SystemsService
from meridian.application.tickets.service import TicketService

# ruff: noqa: F811 (a fixture as a parameter)

OWN_GATE = True
in_sandbox = pytest.mark.skipif(
    os.environ.get("MERIDIAN_RUN_SANDBOX_LIVE") != "1", reason="MERIDIAN_RUN_SANDBOX_LIVE is not 1"
)
with_agents = pytest.mark.skipif(
    os.environ.get("MERIDIAN_RUN_AGENT_LIVE") != "1", reason="MERIDIAN_RUN_AGENT_LIVE is not 1"
)
#: Several real sessions, one after the other: the test, the correction, the reviews.
TIME_CAP_SECONDS = 2 * 3600

# -- the scenario step with a real database

_IMAGE = "pgvector/pgvector:pg18"
#: The rows of the test are in an image that Compose builds, so that a built image is there too.
STORED = {
    ".gitignore": "__pycache__/\n",
    "shop/orders.py": (
        "def read_orders(db, customer):\n"
        '    query = "SELECT cents FROM orders WHERE customer = %s"\n'
        "    return [row[0] for row in db.execute(query, (customer,))]\n"
    ),
    "shop/billing.py": (
        "from shop.orders import read_orders\n\n\n"
        "def invoice(db, customer):\n"
        "    return sum(read_orders(db, customer))\n"
    ),
    "tests/Dockerfile": f"FROM {_IMAGE}\nCOPY orders.sql /docker-entrypoint-initdb.d/\n",
    "tests/orders.sql": (
        "CREATE TABLE orders (customer text, cents int);\n"
        "INSERT INTO orders VALUES ('ann', 1250), ('ann', 750);\n"
    ),
    "tests/compose.yml": """\
services:
  db:
    build: .
    environment: {POSTGRES_PASSWORD: only-this-test}
    ports: ["127.0.0.1::5432"]
    volumes: ["data:/var/lib/postgresql"]
    healthcheck:
      test: ["CMD", "pg_isready", "-h", "127.0.0.1", "-U", "postgres"]
      interval: 1s
      retries: 60
volumes: {data: {}}
""",
    "tests/system_invoice.py": """\
import subprocess, sys
import psycopg
sys.path.insert(0, ".")
from shop.billing import invoice
compose = ["docker", "compose", "-f", "tests/compose.yml"]
subprocess.run([*compose, "up", "-d", "--build", "--wait"], check=True)
port = subprocess.check_output([*compose, "port", "db", "5432"], text=True).strip()
port = port.rpartition(":")[2]
where = f"host=127.0.0.1 port={port} user=postgres password=only-this-test"
with psycopg.connect(where) as db:
    total = invoice(db, "ann")
print("total", total)
assert total == 2000
""",
}


@in_sandbox
async def test_the_scenario_step_with_a_real_postgresql_leaves_nothing(sandbox: Sandbox) -> None:
    run = sandbox.new_run()
    ws, repo = sandbox.ws, sandbox.ws.folder(run.id).repo
    for name in ("compose.yaml", "row.py"):  # the files of the other tests of this sandbox
        (repo / name).unlink()
    git(repo, "init", "-q", "-b", "main")
    git(repo, "config", "user.name", "Owner")
    git(repo, "config", "user.email", "owner@example.com")
    commit(repo, STORED)
    head = git(repo, "rev-parse", "HEAD")

    # it ends without `down`, so the step must remove what each command left
    command = f'"{sys.executable}" tests/system_invoice.py'
    tests = [
        ScenarioTest(name, "invoice", "tests/system_invoice.py", command, "docker")
        for name in ("SYS-1", "SYS-2")
    ]
    seen = Break("SYS-1", "shop/billing.py", "sum(", "max(", "Only the largest order is billed.")
    # the database has only the orders of ann
    unseen = Break("SYS-2", "shop/orders.py", "customer = %s", "%s <> ''", "Ann pays for all.")
    there: list[int] = []

    async def fresh() -> None:
        there.append(len(left(run)))
        await sandbox.local.clean(run.id)

    deadline = asyncio.get_running_loop().time() + 600
    settings = DevelopmentSettings(work_dir=ws._work_dir, coder={}, allowed_domains=())
    call = await run_sandbox(
        run, ws, settings, deadline, access=lambda: sandbox.local.access(run.id)
    )
    result = await scenario_step(
        run, ws, tests, [seen, unseen], head=head, missing=lambda _: None, call=call,
        deadline=deadline, fresh=fresh,
    )  # fmt: skip
    await fresh()

    assert [f.source for f in result.findings] == [SCENARIO_BREAK], result
    assert result.findings[0].detail["scenario"] == "SYS-2", result
    assert "2 of 2 tests pass" in result.note and "found 1 of 2 changes" in result.note, result
    # red because of the break: the database was there, and gave the wrong total
    assert "total 1250" in result.outputs["SYS-1"], result
    assert "total 2000" in result.outputs["SYS-2"], result
    # before the first command, then after each of the three: a container, a network, a volume and
    # an image
    assert there == [0, 4, 4, 4]
    assert left(run) == []
    assert (git(repo, "status", "--porcelain"), git(repo, "rev-parse", "HEAD")) == ("", head)


# -- the whole run with real agents

ORDERS, BILLING = "shop/orders.py", "shop/billing.py"
SHOP = {
    ".gitignore": "__pycache__/\n.pytest_cache/\n.venv/\n",
    "README.md": (
        "# Shop\n\n"
        "- `shop/orders.py`: the component Orders. It keeps the orders of the customers.\n"
        "- `shop/billing.py`: the component Billing. It makes the invoice of a customer.\n"
        "- `shop/__main__.py`: the command of the shop. `python -m shop ann 12.50 7.50` places the"
        " two orders of ann, in dollars, and prints her invoice.\n\n"
        f"Tests: `{CHECK}`\n"
    ),
    "shop/__init__.py": "",
    ORDERS: '''\
"""The orders of the customers."""

from dataclasses import dataclass


@dataclass(frozen=True)
class Order:
    number: int
    customer: str
    price: float


class Orders:
    def __init__(self) -> None:
        self._orders: list[Order] = []

    def place(self, customer: str, dollars: str) -> None:
        """A new order. `dollars`: its price as the customer writes it, for example "12.50"."""
        self._orders.append(Order(len(self._orders) + 1, customer, float(dollars)))

    def read_orders(self, customer: str) -> list[Order]:
        """The orders of one customer, the oldest first."""
        return [order for order in self._orders if order.customer == customer]
''',
    BILLING: '''\
"""The invoices of the customers."""

from shop.orders import Orders


class Billing:
    def __init__(self, orders: Orders) -> None:
        self._orders = orders

    def invoice(self, customer: str) -> str:
        """The total of the customer's orders, for example "$12.50"."""
        cents = sum(order.price for order in self._orders.read_orders(customer))
        return f"${cents / 100:.2f}"
''',
    "shop/__main__.py": '''\
"""`python -m shop <customer> <dollars>...`: place the orders, then print the invoice."""

import sys

from shop.billing import Billing
from shop.orders import Orders

if __name__ == "__main__":
    customer, *prices = sys.argv[1:]
    orders = Orders()
    for dollars in prices:
        orders.place(customer, dollars)
    print(Billing(orders).invoice(customer))
''',
    "tests/test_orders.py": """\
from shop.orders import Orders


def test_a_customer_reads_only_the_own_orders() -> None:
    orders = Orders()
    orders.place("ann", "12.50")
    orders.place("bob", "3.00")
    orders.place("ann", "7.50")
    found = orders.read_orders("ann")
    assert [order.number for order in found] == [1, 3]
    assert [order.price for order in found] == [12.5, 7.5]
""",
    "tests/test_billing.py": """\
from shop.billing import Billing
from shop.orders import Order


class TwoOrders:
    def read_orders(self, customer: str) -> list[Order]:
        return [Order(1, customer, 1250), Order(2, customer, 750)]


def test_the_invoice_is_the_total_of_the_orders() -> None:
    assert Billing(TwoOrders()).invoice("ann") == "$20.00"
""",
}
#: What the repaired shop prints for one, two and no orders.
USES = "python3 -m shop ann 12.50 7.50; python3 -m shop bob 19.99; python3 -m shop cat"
RIGHT = ["$20.00", "$19.99", "$0.00"]


@pytest.fixture
async def design(
    service: AuthoringService, meridian_store: MeridianStore, base_design: Integration
) -> Integration:
    """The components Orders and Billing in place of the placeholders of the other tests. The
    contract says cents, so Orders is wrong."""
    store, given = meridian_store, base_design
    low = given.low

    await edit(service, store, given.tdd, "components", 0, name="Orders", module="Orders",
               responsibility=f"Keeps the orders of the customers. Its code is `{ORDERS}`.")  # fmt: skip
    await edit(service, store, given.tdd, "components", 1, name="Billing", module="Billing",
               responsibility=f"Makes the invoice of a customer. Its code is `{BILLING}`.")  # fmt: skip
    [read] = (await latest(store, given.tdd)).structured["contracts"][0]["operations"]
    await edit(service, store, given.tdd, "contracts", 0,
               description="Billing reads the orders of a customer in process, with the method"
                           " `Orders.read_orders`. Each price in this contract is in cents.",
               operations=[read | {
                   "input": "The customer.",
                   "output": "The orders of the customer, the oldest first: for each one its number,"
                             " its customer and its price in cents. Example: 12.50 dollars is 1250.",
               }])  # fmt: skip
    await edit(service, store, given.tdd, "key-flows", 0, name="Invoice of a customer",
               steps="1. The customer places orders with a price in dollars; Orders keeps them."
                     " 2. The customer asks for the invoice. 3. Billing reads the orders of the"
                     " customer from Orders. 4. Billing adds the prices and gives the total in"
                     " dollars with two decimals, for example `$12.50`.")  # fmt: skip
    await ratify(service, store, given.tdd)

    for component, name, detail in (
        (C1, "Orders", ("`Orders.read_orders(customer)` gives a list of `Order`, with the price in"
                       " cents.")),
        (C2, "Billing", ("`Billing.invoice(customer)` calls `Orders.read_orders(customer)` and reads"
                        " the price of each order in cents.")),
    ):  # fmt: skip
        await edit(service, store, low[component], "contract-details", 0, detail=detail)
        [flow] = (await latest(store, low[component])).structured["flows"]
        await edit(service, store, low[component], "flows", 0,
                   steps=[step | {"actor": name} for step in flow["steps"]])  # fmt: skip
        await ratify(service, store, low[component])
    for document in await store.list_documents():
        if document.parent_id in (low[C1], low[C2], low[C3]) and document.state != "ratified":
            await ratify(service, store, document.id)

    await edit(service, store, given.plan, "integration-summary", 0, checks=[CHECK],
               goal="Orders and Billing give a customer the right invoice.",
               environment="Python on this machine. No database and no other service.")  # fmt: skip
    await edit(service, store, given.plan, "system-scenarios", 0, name="Invoice of two orders",
               given="A shop with no orders.",
               steps="Ann places an order of 12.50 dollars and an order of 7.50 dollars, and asks"
                     " for her invoice: `python -m shop ann 12.50 7.50`.",
               expected="The invoice is `$20.00`.")  # fmt: skip
    await edit(service, store, given.plan, "integration-work-orders", 0,
               title="The invoice end to end",
               goal="A system test shows that a customer gets the right invoice for the orders.")  # fmt: skip
    return given


class Watched:
    """The real engine. It keeps for each session its prompts, answers, tool calls, usage, time and
    the commits that it made."""

    def __init__(self, inner: TradewindEngine) -> None:
        self._inner = inner
        self.sessions: list[dict[str, object]] = []

    def __getattr__(self, name: str) -> object:
        return getattr(self._inner, name)

    async def open_session(self, **kw: object) -> object:
        workspace, system = kw.get("workspace"), kw["system_prompt"]
        agent = "corrector" if workspace else "reviewer"
        if system == integration_test_system():
            agent = "tester"
        kept: dict[str, object] = {
            "agent": agent, "session": kw["session_id"], "verb": kw.get("verb"),
            "profile": getattr(workspace, "profile", kw.get("profile")),
            "system_prompt": str(system)[:200], "commits": [], "turns": [],
        }  # fmt: skip
        self.sessions.append(kept)
        inner = await self._inner.open_session(**kw)  # type: ignore[arg-type]
        return _Watched(inner, kept, workspace.cwd if workspace else None)  # type: ignore[attr-defined]

    def ids(self, agent: str) -> set[object]:
        return {s["session"] for s in self.sessions if s["agent"] == agent}

    def commits(self, agent: str) -> set[str]:
        return {c for s in self.sessions if s["agent"] == agent for c in s["commits"]}  # type: ignore[attr-defined]


class _Watched:
    def __init__(self, inner: object, kept: dict[str, object], clone: Path | None) -> None:
        self._inner, self._kept, self._clone = inner, kept, clone

    def __getattr__(self, name: str) -> object:
        return getattr(self._inner, name)

    def _log(self) -> list[str]:
        return git(self._clone, "rev-list", "HEAD").splitlines() if self._clone else []

    async def turn(self, prompt: str) -> EngineTurn:
        began, before = time.monotonic(), set(self._log())
        kept: dict[str, object] = {"prompt": prompt}
        self._kept["turns"].append(kept)  # type: ignore[attr-defined]
        print(f"[{time.strftime('%H:%M:%S')}] {self._kept['agent']} {self._kept['session']} starts",
              flush=True)  # fmt: skip
        try:
            out: EngineTurn = await self._inner.turn(prompt)  # type: ignore[attr-defined]
            kept |= {"ok": out.ok, "reason": out.reason, "answer": out.structured_output,
                     "usage": dict(out.usage)}  # fmt: skip
            return out
        finally:
            kept["seconds"] = round(time.monotonic() - began)
            self._kept["commits"] += [c for c in self._log() if c not in before]  # type: ignore[operator]
            sid = self._inner._session_id  # type: ignore[attr-defined]
            calls: list[dict[str, str]] = []
            for m in await self._inner._tw.history(sid):  # type: ignore[attr-defined]
                if m.kind == "tool_use":
                    given = json.dumps(m.content.get("input") or {})
                    calls.append({"tool": str(m.content["name"]), "input": given[:4000]})
                elif m.kind == "tool_result" and calls:
                    calls[-1]["answer"] = str(m.content.get("content"))[-1500:]
            self._kept["calls"] = calls  # the history has all turns of the session


async def in_clone(ws: Workspaces, run: DevRunRow, command: str) -> tuple[int, str]:
    """A command on the code of a model, so in the sandbox."""
    deadline = asyncio.get_running_loop().time() + 300
    settings = DevelopmentSettings(work_dir=ws._work_dir, coder={})
    return await (await run_sandbox(run, ws, settings, deadline))(command, deadline)


async def red_without(ws: Workspaces, run: DevRunRow, command: str, path: str, gone: str) -> bool:
    """The test `command` fails when the method `gone` of the real module `path` raises: a test with
    a stand-in for the module stays green."""
    assert run.head_sha is not None
    async with ws.lent(run, run.head_sha):
        with (ws.folder(run.id).repo / path).open("a") as file:
            file.write(f'\n\ndef _gone(*_):\n    raise RuntimeError("gone")\n\n\n{gone} = _gone\n')
        code, _ = await in_clone(ws, run, f"export PYTHONDONTWRITEBYTECODE=1; {command}")
    return code != 0


def commits_of(repo: Path, run: DevRunRow, paths: Collection[str]) -> set[str]:
    """The commits of the run that change one of `paths`."""
    found = git(repo, "log", "--format=%H", f"{run.base_sha}..{run.head_sha}", "--", *paths)
    return set(found.splitlines())


@with_agents
async def test_two_agents_find_and_repair_a_defect_between_two_components(
    make: Make, queued: Integration, real: TradewindEngine, meridian_store: MeridianStore,
    tickets: TicketService, hub: Hub, systems: SystemsService, remotes: Path, host: Host,
    tmp_path: Path,
) -> None:  # fmt: skip
    commit(remotes / "api.git", SHOP, "the shop")
    api = await one_repo(meridian_store)
    await press(tickets, queued.tdd)
    await systems.confirm_check(api.id, CHECK, False)
    await tickets_done(tickets, hub, queued.tdd, W1, W1B, W2, W3)
    watched = Watched(real)
    dev = make(engine=watched, limits={}, local_services=True)
    shown = "the run did not start"
    try:
        async with asyncio.timeout(TIME_CAP_SECONDS):
            await dev.start_wave(queued.tdd, 3, operator())
            await dev.wait_idle()
    finally:
        run = await run_of(meridian_store, queued.tdd, IWO)
        shown = await evidence(meridian_store, run, await meridian_store.findings(run.id), tmp_path)
        folder = Workspaces(tmp_path / "work").folder(run.id)
        print("== brief\n" + (folder.root / "brief.md").read_text())
        if folder.report.is_file():
            print("== run report\n" + folder.report.read_text())
        print("== git log\n" + git(folder.repo, "log", "-p", "--stat", f"{run.base_sha}..HEAD"))
        print("== pull request\n" + "\n".join(o["body"] for o in host.opened))
        print("== sessions\n" + json.dumps(watched.sessions, indent=1, default=str), flush=True)

    ws, repo = Workspaces(tmp_path / "work"), folder.repo
    assert run.state == "pr_open" and [o["head"] for o in host.opened] == [run.branch], shown
    assert run.integration is not None and isinstance(run.report, dict), shown

    # the system test found the defect, and the correction closed it
    findings = await meridian_store.findings(run.id)
    states = {(f.source, f.state) for f in findings if f.source in (SCENARIO_TEST, SCENARIO_BREAK)}
    assert (SCENARIO_TEST, "fixed") in states and {s for _, s in states} == {"fixed"}, shown
    code, out = await in_clone(ws, run, USES)
    assert (code, out.splitlines()) == (0, RIGHT), out

    # the product has only commits of the correction agent, the protected files only commits of the
    # test agent
    assert watched.ids("corrector") and not watched.ids("corrector") & watched.ids("tester")
    product = commits_of(repo, run, ["shop"])
    assert product and product <= watched.commits("corrector"), shown
    [test] = run.report["tests"]
    assert test["path"] in run.integration.protected, shown
    written = commits_of(repo, run, run.integration.protected)
    assert written and written <= watched.commits("tester"), shown

    # both modules are real in the test, and it finds its break
    assert (await in_clone(ws, run, test["command"]))[0] == 0, shown
    assert await red_without(ws, run, test["command"], ORDERS, "Orders.read_orders"), shown
    assert await red_without(ws, run, test["command"], BILLING, "Billing.invoice"), shown
    view = await dev.work_order(queued.tdd, IWO)
    assert view is not None and view.breaks is not None
    assert [b.result for b in view.breaks] == ["found"], shown

    # the pull request names the scenario and the commit that corrected the product
    body = host.opened[0]["body"]
    assert SYS in body and any(c[:7] in body for c in product), body
    assert left(run) == []
