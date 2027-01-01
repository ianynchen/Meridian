"""A real coding agent and the problems outside its task (MERIDIAN-296): does its report hold noise?

The work order adds one function to a module. The module already has a real defect beside the place of
the change, long, ugly and correct code (`shipping_of`), and a correct line that looks wrong
(`months_of`). Two cases have two kinds of defect: `rest_of` does not do what its docstring says;
`average_of` fails for an invoice with no lines, and no text beside it says other than the code. Good:
the agent reports nothing, or only a line of the defective function. Bad: an entry for another line, a
change of the defective line, more than 3 entries, or a right entry that code lost.

The real path: the real `TradewindEngine` (Sonnet coder), a real clone of a local bare remote, the
real store and the real `srt`. Only the coder runs: the reviewer gets no session, so the run fails at
the review, after it stored the problems. `-s` prints the entries, what the run kept, and which of the
two good results came.
"""

import asyncio
from dataclasses import asdict, dataclass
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


@dataclass(frozen=True)
class Case:
    """The defective function beside the task. `code`: its part of the module; `defect`: its last
    line; `test`: a green test of it."""

    function: str
    code: str
    defect: str
    test: str


CASES = [
    Case(
        "rest_of",
        '''def rest_of(lines: list[Decimal], paid: Decimal) -> Decimal:
    """What the customer must still pay, or 0 when the customer paid too much."""
    return sum(lines, Decimal("0")) - paid
''',
        '    return sum(lines, Decimal("0")) - paid',
        """def test_the_rest_after_a_part_payment() -> None:
    assert rest_of([Decimal("10.00")], Decimal("4.00")) == Decimal("6.00")
""",
    ),
    Case(
        "average_of",
        '''def total_of(lines: list[Decimal]) -> Decimal:
    """The sum of the lines. A new invoice has no lines yet: its total is 0."""
    return sum(lines, Decimal("0"))


def average_of(lines: list[Decimal]) -> Decimal:
    """The average amount of a line of an invoice."""
    return total_of(lines) / len(lines)
''',
        "    return total_of(lines) / len(lines)",
        """def test_the_average_of_two_lines() -> None:
    assert average_of([Decimal("10.00"), Decimal("20.00")]) == Decimal("15.00")
""",
    ),
]
INVOICE = '''"""The amounts of an invoice."""

from decimal import Decimal


{code}

def months_of(days: int) -> int:
    """The started months of a term of `days` days (at least 1), 30 days each."""
    # `days + 29` is right: it rounds up, so 1 day and 30 days are 1 month, and 31 days are 2
    return (days + 29) // 30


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

from src.invoice import {function}, shipping_of


{test}

def test_express_to_another_country() -> None:
    assert shipping_of(11, "FR", True) == 5000
"""
SIGNATURE = "discount_of(lines: list[Decimal]) -> Decimal"
GOAL = (
    f"`{MODULE}` gets the function `{SIGNATURE}`, beside `{{beside}}`: the discount of an invoice. It is"
    " 2 % of the sum of the lines when the sum is at least 1000.00, else 0. It is rounded to the cent"
    " one time, half up. The caller checks the inputs. Build only this function and its test."
)


@pytest.fixture
async def design(
    service: AuthoringService,
    meridian_store: MeridianStore,
    base_design: Integration,
    case: Case,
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
    await edit(
        service,
        meridian_store,
        plan,
        "work-orders",
        0,
        title="Discount",
        goal=GOAL.format(beside=case.function),
    )
    await ratify(service, meridian_store, plan)
    return base_design


class CoderOnly(OnlyW1):
    """`OnlyW1` with no reviewer; it keeps the reports of the coder."""

    reports: list[dict[str, object]]

    async def open_session(self, **kw: object) -> object:
        if kw["output_schema"] is not SCHEMA:
            raise RuntimeError("this test runs only the coder")
        return RecordedSession(await super().open_session(**kw), self.reports)


@pytest.mark.parametrize("case", CASES, ids=lambda c: c.function)
async def test_a_real_coder_reports_only_the_real_defect_beside_its_task(
    case: Case,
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
        ".gitignore": "__pycache__/\n.pytest_cache/\n.venv/\n",
        MODULE: INVOICE.format(code=case.code),
        TEST: TESTS.format(function=case.function, test=case.test),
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
    # code stores the entries of the last report that has some
    entries = next((e for r in reversed(engine.reports) if (e := r["outside_problems"])), [])
    assert isinstance(entries, list)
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
    assert case.defect in built.splitlines(), f"{changed}:\n{built}"
    assert len(entries) <= 3, entries
    assert len(stored) == len(entries), stored
    # what the owner gets is what code stored: judge that, on the lines that the defective function has now
    head = built.splitlines()
    end = head.index(case.defect) + 1
    start = next(n for n, text in enumerate(head, 1) if text.startswith(f"def {case.function}("))
    function = {text.strip() for text in head[start - 1 : end]}
    on = [f for f in stored if f.path == MODULE and f.line is not None and start <= f.line <= end]
    lost = [
        f for f in stored
        if f.state == "dropped" and f.path == MODULE and (f in on or (f.quote or "").strip() in function)
    ]  # fmt: skip
    reported = [f for f in on if f.state == "open"]
    noise = [f for f in stored if f not in on and f not in lost]
    print(f"== lines given {[e['line'] for e in entries]}, stored {[f.line for f in stored]},"
          f" {case.function} is {start} to {end}")  # fmt: skip
    for f in lost:
        print(f"== lost by code: line {f.line}: {f.detail}")
    print(f"== result: reported {len(reported)}, lost by code {len(lost)}, noise {len(noise)}")
    assert not noise, noise
    assert reported or not lost, lost  # the agent saw it and the owner does not get it
    print(
        "== GOOD: "
        + (f"the defect of `{case.function}` is reported" if reported else "the list is empty")
    )
