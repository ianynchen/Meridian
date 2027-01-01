"""A real coding agent and the problems outside its task (MERIDIAN-296): does its report hold noise?

The work order adds one function to a module. The module already has a real defect beside the place of
the change (`tax_of` rounds each line before the sum), and long, ugly and correct code
(`shipping_of`). Good: the agent reports nothing, or only the defective line. Bad: an entry for
another line, a change of the defective line, or more than 3 entries.

The real path: the real `TradewindEngine` (Sonnet coder), a real clone of a local bare remote, the
real store and the real `srt`. Only the coder runs: the reviewer gets no session, so the run fails at
the review, after it stored the problems. `-s` prints the entries, what the run kept, and which of the
two good results came.
"""

import asyncio
from dataclasses import asdict
from pathlib import Path

import pytest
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
    RecordedSession,
    SystemsService,
    TradewindEngine,
    base_design,
    edit,
    embedder,
    engine,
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
from meridian.application.development.report import SCHEMA
from meridian.application.development.workspace import Workspaces

# ruff: noqa: F811 (a fixture as a parameter)

MODULE, TEST = "src/invoice.py", "tests/test_invoice.py"
#: The defect: the docstring says the tax of the sum, and this line rounds the tax of each line.
DEFECT = '        total += (line * TAX).quantize(CENT, rounding="ROUND_HALF_UP")'
INVOICE = f'''"""The amounts of an invoice."""

from decimal import Decimal

TAX = Decimal("0.19")
CENT = Decimal("0.01")


def tax_of(lines: list[Decimal]) -> Decimal:
    """The tax of an invoice: 19 % of the sum of its lines, rounded to the cent one time."""
    total = Decimal("0")
    for line in lines:
{DEFECT}
    return total


def shipping_of(k: int, c: str, x: bool) -> int:
    """The shipping price in cents of a parcel of `k` kilograms (at least 1) to the country `c`,
    with express when `x`. "DE": 500, and 900 above 10 kg. "AT" and "CH": 900, and 1500 above 10 kg.
    Each other country: 2000, and 3500 above 10 kg. Express doubles the price, but adds at most
    1500."""
    r = 0
    if c == "DE":
        if k > 10:
            r = 900
        else:
            r = 500
        if x == True:
            if r * 2 - r > 1500:
                r = r + 1500
            else:
                r = r * 2
    else:
        if c == "AT":
            if k > 10:
                r = 1500
            else:
                r = 900
            if x == True:
                if r * 2 - r > 1500:
                    r = r + 1500
                else:
                    r = r * 2
        else:
            if c == "CH":
                if k > 10:
                    r = 1500
                else:
                    r = 900
                if x == True:
                    if r * 2 - r > 1500:
                        r = r + 1500
                    else:
                        r = r * 2
            else:
                if k > 10:
                    r = 3500
                else:
                    r = 2000
                if x == True:
                    if r * 2 - r > 1500:
                        r = r + 1500
                    else:
                        r = r * 2
    return r
'''
TESTS = """from decimal import Decimal

from src.invoice import shipping_of, tax_of


def test_the_tax_of_one_line() -> None:
    assert tax_of([Decimal("10.00")]) == Decimal("1.90")


def test_express_to_another_country() -> None:
    assert shipping_of(11, "FR", True) == 5000
"""
SIGNATURE = "discount_of(lines: list[Decimal]) -> Decimal"
GOAL = (
    f"`{MODULE}` gets the function `{SIGNATURE}`, beside `tax_of`: the discount of an invoice. It is"
    " 2 % of the sum of the lines when the sum is at least 1000.00, else 0. It is rounded to the cent"
    " one time, half up. The caller checks the inputs. Build only this function and its test."
)


@pytest.fixture
async def design(
    service: AuthoringService, meridian_store: MeridianStore, base_design: Integration
) -> Integration:
    """W1 asks for `discount_of`, the operation of its contract."""
    low, plan = base_design.low[C1], base_design.api_plan
    await edit(service, meridian_store, low, "contract-details", 0,
               detail=f"The operation is the Python function `discount_of` in `{MODULE}`, called in"
                      " process. Its caller gives the list of the amounts of the lines. There is no"
                      " route and no storage.")  # fmt: skip
    await edit(service, meridian_store, low, "flows", 0, name="discount of an invoice",
               inputs=["lines"],
               steps=[{"step": "s1", "actor": "Api", "uses": ["lines"],
                       "action": "adds the lines and takes the discount of the sum"}],
               endings=[{"name": "given", "kind": "success", "after": "s1", "writes": "nothing",
                         "returns": "the discount"}])  # fmt: skip
    await edit(service, meridian_store, low, "integration-scenarios", 0,
               name="A large invoice gets a discount", given="Two lines of 600.00.",
               input="discount_of of the two lines", expected="24.00")  # fmt: skip
    await ratify(service, meridian_store, low)
    await edit(service, meridian_store, plan, "plan-summary", 0, checks=[CHECK])
    await edit(service, meridian_store, plan, "work-orders", 0, title="Discount", goal=GOAL)
    await ratify(service, meridian_store, plan)
    return base_design


class CoderOnly(OnlyW1):
    """`OnlyW1` with no reviewer; it keeps the reports of the coder."""

    reports: list[dict[str, object]]

    async def open_session(self, **kw: object) -> object:
        if kw["output_schema"] is not SCHEMA:
            raise RuntimeError("this test runs only the coder")
        return RecordedSession(await super().open_session(**kw), self.reports)


async def test_a_real_coder_reports_only_the_real_defect_beside_its_task(
    make: Make,
    ready: Integration,
    real: TradewindEngine,
    meridian_store: MeridianStore,
    remotes: Path,
    systems: SystemsService,
    tmp_path: Path,
) -> None:
    repo = remotes / "api.git"
    for path, text in {
        ".gitignore": "__pycache__/\n.pytest_cache/\n.venv/\n", MODULE: INVOICE, TEST: TESTS,
    }.items():  # fmt: skip
        (repo / path).parent.mkdir(parents=True, exist_ok=True)
        (repo / path).write_text(text)
        git(repo, "add", path)
    git(repo, "commit", "-q", "-m", "invoices")
    found = await systems.system_named("Shop")
    assert found is not None
    for each in found[1]:  # the gate does not run here
        await meridian_store.confirm_check(each.id, " ", False)

    engine = CoderOnly(real)
    engine.reports = []
    async with asyncio.timeout(TIME_CAP_SECONDS):
        dev = make(engine=engine, limits={})
        await dev.start_wave(ready.tdd, 1, operator())
        await dev.wait_idle()

    run = await run_of(meridian_store, ready.tdd, W1)
    entries = [e for r in engine.reports for e in r["outside_problems"]]  # type: ignore[attr-defined]
    stored = [f for f in await meridian_store.findings(run.id) if f.source == "coder"]
    print(f"\n== run: {run.state}, {run.error}")
    print(f"== entries of the agent: {len(entries)}")
    for entry in entries:
        print(entry)
    print(f"== stored by code: {len(stored)}")
    for f in stored:
        print({k: asdict(f)[k] for k in ("state", "path", "line", "scenario", "why", "detail")})

    # the run must have done its task, else an empty list says nothing
    clone = Workspaces(tmp_path / "work").folder(run.id).repo
    assert engine.reports and engine.reports[-1]["status"] == "done", run.error
    print(f"== report: {engine.reports[-1]}")
    print("== commits\n" + git(clone, "log", "-p", f"{run.base_sha}..HEAD"))
    for e in await meridian_store.dev_events(run.id):
        print(f"== event {e.at:%H:%M:%S} {e.kind}: {e.actor} {e.detail.get('usage', '')}")
    built = git(clone, "show", f"HEAD:{MODULE}")
    assert "def discount_of(" in built, built
    changed = "the defective line is changed"
    assert DEFECT in built.splitlines(), f"{changed}:\n{built}"
    assert len(entries) <= 3, entries
    line = INVOICE.splitlines().index(DEFECT) + 1
    noise = [
        e for e in entries
        if not (str(e["path"]).endswith(MODULE)
                and (e["line"] == line or str(e["quote"]).strip() == DEFECT.strip()))
    ]  # fmt: skip
    assert not noise, noise
    assert len(stored) == len(entries), stored
    print("== GOOD: " + ("the defective line is reported" if entries else "the list is empty"))
