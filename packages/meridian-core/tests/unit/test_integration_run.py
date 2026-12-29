"""The rules of an integration run (MERIDIAN-158): who takes a finding, which files are
protected, and what the report of the test agent must hold."""

from dataclasses import replace
from datetime import UTC, datetime
from uuid import uuid4

import pytest

from meridian.application.development.integration import (
    is_integration,
    next_taker,
    product_code,
    protected_of,
    protected_problems,
    taker,
)
from meridian.application.development.integration import (
    tester_problems as problems_of_tester,
)
from meridian.application.development.ports import (
    SCENARIO_BREAK,
    SCENARIO_TEST,
    DevRunRow,
    FindingRow,
)

PROTECTED = ("tests/test_shop.py", "tests/data/orders.json", "compose.yaml")


def finding(source: str, path: str | None = None, **detail: object) -> FindingRow:
    return FindingRow(
        id=uuid4(), run_id=uuid4(), stage="pre_pr", round=1, source=source,
        severity="important", path=path, line=None, quote=None, scenario="s", why="",
        detail=detail, state="open", raised_sha=None, closed_sha=None, dispute=None, answer=None,
    )  # fmt: skip


@pytest.mark.parametrize(
    ("found", "code_changed", "expected"),
    [
        (finding(SCENARIO_TEST, "tests/test_shop.py"), False, "corrector"),
        (finding(SCENARIO_BREAK), True, "tester"),
        (finding("gate:check", "tests/test_shop.py"), True, "tester"),
        (finding("reviewer", "shop/billing.py"), False, "corrector"),
        (finding("gate:check"), False, "corrector"),
        (finding("owner"), False, "tester"),
        (finding("owner"), True, "corrector"),
        (finding(SCENARIO_TEST, taker="tester"), False, "tester"),
        (finding("reviewer", "compose.yaml", taker="corrector"), False, "corrector"),
    ],
)
def test_who_takes_a_finding(found: FindingRow, code_changed: bool, expected: str) -> None:
    assert taker(found, PROTECTED, code_changed) == expected


def test_the_test_agent_goes_first_and_takes_only_its_own() -> None:
    red, weak = finding(SCENARIO_TEST), finding(SCENARIO_BREAK)
    assert next_taker([red, weak], PROTECTED, False) == ("tester", [weak])
    assert next_taker([red], PROTECTED, False) == ("corrector", [red])


@pytest.mark.parametrize(
    ("path", "product", "protected"),
    [
        ("shop/billing.py", True, True),
        ("Sources/Shop/Billing.swift", True, True),
        ("Package.swift", False, False),
        ("vitest.config.ts", False, False),
        ("web/package.json", False, False),
        ("pyproject.toml", False, False),
        ("uv.lock", False, False),
        ("tests/data/orders.json", False, True),
        ("tests/conftest.py", False, True),
        ("compose.yaml", False, True),
    ],
)
def test_product_code_and_protected_files(path: str, product: bool, protected: bool) -> None:
    assert product_code(path) is product
    assert protected_of([path, path]) == ((path,) if protected else ())


def test_only_the_integration_component_is_an_integration_run() -> None:
    run = DevRunRow(
        id=uuid4(), tdd_id=uuid4(), plan_id=uuid4(), plan_revision_id=uuid4(),
        component="integration", work_order="IWO-1", title="T", repo_id=uuid4(), branch="b",
        base_ref="main", base_sha=None, head_sha=None, state="waiting", tier_start="standard",
        tier_now="standard", session_id=None, report=None, gap_document_id=None,
        gap_thread_id=None, stop_reason=None, error=None, created_at=datetime.now(UTC),
        started_at=None, ended_at=None, rounds_pre=0, reviewed_sha=None, pr_number=None,
        pr_url=None,
    )  # fmt: skip
    assert is_integration(run) and run.integration is None
    assert not is_integration(replace(run, component="orders"))


TEXTS = {"shop/billing.py": "cents = price\ntax = 1\ntax = 1\n", "tests/test_shop.py": "x = 1\n"}
GOOD = {"scenario": "SYS-1", "path": "shop/billing.py", "old": "cents = price", "new": "c = 0"}


def problems(*breaks: dict[str, str], changed: tuple[str, ...] = ()) -> list[str]:
    report = {"breaks": [{**b, "why": "w"} for b in breaks]}
    return problems_of_tester(report, changed, TEXTS, ["SYS-1"])


def test_a_good_report_has_no_problem() -> None:
    assert problems(GOOD, changed=("tests/test_shop.py", "pyproject.toml", "uv.lock")) == []


@pytest.mark.parametrize(
    ("breaks", "said"),
    [
        ([], "no break for the scenario SYS-1"),
        ([GOOD, {**GOOD, "scenario": "SYS-9"}], "SYS-9 is not a scenario"),
        ([GOOD, GOOD], "2 breaks for the scenario SYS-1"),
        ([{**GOOD, "old": "dollars"}], "0 times"),
        ([{**GOOD, "old": "tax = 1"}], "2 times"),
        ([{**GOOD, "old": ""}], "`old` is empty"),
        ([{**GOOD, "new": GOOD["old"]}], "`new` is equal to `old`"),
        ([{**GOOD, "path": "tests/test_shop.py", "old": "x = 1"}], "is not product code"),
        ([{**GOOD, "path": "shop/gone.py"}], "not a file of the last commit"),
    ],
)
def test_a_bad_break_is_a_problem(breaks: list[dict[str, str]], said: str) -> None:
    [problem] = problems(*breaks)
    assert said in problem


def test_a_change_of_product_code_is_a_problem() -> None:
    [problem] = problems(GOOD, changed=("shop/billing.py", "tests/test_shop.py"))
    assert "shop/billing.py" in problem and "tests/test_shop.py" not in problem


@pytest.mark.parametrize(
    ("after", "said"),
    [
        ({"tests/test_shop.py": "a1"}, []),
        ({"tests/test_shop.py": "a1", "tests/test_new.py": "c3"}, []),
        ({"tests/test_shop.py": "b2"}, ["changed"]),
        ({}, ["deleted or moved"]),
        ({"tests/test_moved.py": "a1"}, ["deleted or moved"]),
    ],
)
def test_a_protected_file_stays_as_it_was(after: dict[str, str], said: list[str]) -> None:
    found = protected_problems({"tests/test_shop.py": "a1"}, after)
    assert len(found) == len(said)
    for problem, word in zip(found, said, strict=True):
        assert "tests/test_shop.py" in problem and word in problem
