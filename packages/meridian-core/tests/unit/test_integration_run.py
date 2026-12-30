"""The rules of an integration run (MERIDIAN-158): who takes a finding, which files are
protected, and what the report of the test agent must hold."""

from dataclasses import replace
from datetime import UTC, datetime
from uuid import uuid4

import pytest

from meridian.application.development.integration import (
    corrects,
    for_tests,
    is_integration,
    next_taker,
    product_changed,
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
    DevEventRow,
    DevRunRow,
    FindingRow,
    IntegrationRecord,
)
from meridian.application.development.scenariodisputes import dispute_gap
from meridian.application.development.scenariostep import break_result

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


def test_a_break_that_waits_for_a_red_test_is_no_work() -> None:
    """The test of the red scenario was accepted, so the correction agent has its turn."""
    red = finding(SCENARIO_TEST)
    waits = finding(SCENARIO_BREAK, not_tried="a system test is red")
    assert next_taker([waits, red], PROTECTED, False) == ("corrector", [red])
    assert next_taker([waits], PROTECTED, False) == ("corrector", [])


@pytest.mark.parametrize(
    ("path", "product", "protected"),
    [
        ("shop/billing.py", True, True),
        ("Sources/Shop/Billing.swift", True, True),
        ("Package.swift", False, False),
        ("vitest.config.ts", False, True),
        ("vite.config.ts", False, False),
        ("eslint.config.js", False, False),
        ("web/package.json", False, False),
        ("pyproject.toml", False, False),
        ("uv.lock", False, False),
        ("tests/data/orders.json", False, True),
        ("tests/conftest.py", False, True),
        ("compose.yaml", False, True),
    ],
)
def test_product_and_protected_files(path: str, product: bool, protected: bool) -> None:
    assert for_tests(path) is not product
    assert protected_of([path, path]) == ((path,) if protected else ())


@pytest.mark.parametrize(
    "path",
    [
        "tests/data/orders.json",
        "e2e/helpers.ts",
        "e2e/shop.e2e.ts",
        "test-utils/db.ts",
        "internal/testutil/db.go",
        "IntegrationTestSupport/Host.cs",
        "Shop.E2ETests/Host.cs",
        "conftest.py",
        "testing/fake_clock.py",
        "src/orderFixtures.ts",
        "compose.yaml",
        "compose.e2e.yml",
        "deploy/docker-compose.ci.yaml",
        "vitest.integration.config.ts",
        "jest.e2e.config.js",
        "playwright.config.ts",
        "pytest.ini",
        "pyproject.toml",
        "go.sum",
    ],
)
def test_the_test_agent_may_change_what_is_for_tests(path: str) -> None:
    assert for_tests(path) and not product_changed([path])


@pytest.mark.parametrize(
    "path",
    [
        "db/migrations/001.sql",
        "src/schema.prisma",
        "src/App.vue",
        "proto/shop.proto",
        "templates/invoice.html",
        "src/main/resources/application.yml",
        "src/main/scala/X.scala",
        "shop/latest.py",
        "shop/contest.py",
        "shop/attestation.py",
        "src/latestOrder.ts",
    ],
)
def test_each_other_file_is_not_for_tests(path: str) -> None:
    assert not for_tests(path) and product_changed(["tests/test_shop.py", path])
    [problem] = problems(GOOD, changed=(path, "tests/test_shop.py"))
    assert "not for tests" in problem and path in problem and "test_shop" not in problem


RUN = DevRunRow(
    id=uuid4(), tdd_id=uuid4(), plan_id=uuid4(), plan_revision_id=uuid4(),
    component="integration", work_order="IWO-1", title="T", repo_id=uuid4(), branch="b",
    base_ref="main", base_sha=None, head_sha=None, state="waiting", tier_start="standard",
    tier_now="standard", session_id=None, report=None, gap_document_id=None,
    gap_thread_id=None, stop_reason=None, error=None, created_at=datetime.now(UTC),
    started_at=None, ended_at=None, rounds_pre=0, reviewed_sha=None, pr_number=None,
    pr_url=None,
)  # fmt: skip


def test_only_the_integration_component_is_an_integration_run() -> None:
    assert is_integration(RUN) and RUN.integration is None
    assert not is_integration(replace(RUN, component="orders"))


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
        ([{**GOOD, "path": "tests/test_shop.py", "old": "x = 1"}], "is for tests"),
        ([{**GOOD, "path": "shop/gone.py"}], "not a file of the last commit"),
    ],
)
def test_a_bad_break_is_a_problem(breaks: list[dict[str, str]], said: str) -> None:
    [problem] = problems(*breaks)
    assert said in problem


@pytest.mark.parametrize("path", ["src/App.vue", "db/migrations/001.sql"])
def test_a_break_may_change_the_product_in_each_format(path: str) -> None:
    report = {"breaks": [{**GOOD, "path": path, "why": "w"}]}
    assert problems_of_tester(report, (), {path: "cents = price\n"}, ["SYS-1"]) == []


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


@pytest.mark.parametrize(
    "path",
    [
        "vitest.setup.ts",
        "web/jest.setup.js",
        "global-setup.ts",
        "web/global-teardown.ts",
        "globalSetup.ts",
        "web/globalTeardown.js",
        "src/mocks/handlers.ts",
        "__mocks__/fs.ts",
        "src/paymentMock.ts",
    ],
)
def test_a_support_file_of_the_tests_is_for_tests_and_protected(path: str) -> None:
    assert for_tests(path) and protected_of([path]) == (path,)


@pytest.mark.parametrize(
    ("path", "tests_may"),
    [("src/setup.ts", False), ("scripts/setup-db.ts", False), ("setup.py", True)],
)
def test_a_set_up_file_of_the_product_is_as_before(path: str, tests_may: bool) -> None:
    assert for_tests(path) is tests_may and protected_of([path]) == (() if tests_may else (path,))


def test_the_question_of_a_dispute_has_the_words_of_both_agents() -> None:
    row = finding(SCENARIO_TEST, scenario="SYS-1", taker="tester", handed_over="The fee is kept.")
    assert dispute_gap([row]) is None
    asked = dispute_gap([replace(row, state="disputed", dispute="The test is right.")])
    assert asked is not None and asked["scenarios"] == "SYS-1"
    assert asked["question"].endswith(
        "SYS-1 is red. The test agent says: The test is right. The correction agent says: The fee"
        " is kept."
    )
    # the test agent repaired the test, and the correction agent disputes it now
    back = finding(SCENARIO_TEST, scenario="SYS-1", handed_over="A wrong path.")
    asked = dispute_gap([replace(back, state="disputed", dispute="The fee is kept.")])
    assert asked is not None
    assert asked["question"].endswith("SYS-1 is red. The correction agent says: The fee is kept.")


def started(**detail: object) -> DevEventRow:
    return DevEventRow(1, uuid4(), datetime.now(UTC), "meridian", "started", None, detail)


def test_the_session_of_the_round_says_what_it_corrects() -> None:
    own = replace(RUN, session_id="t", integration=IntegrationRecord((), uuid4(), "h", "c"))
    first = [started(wave=1), started(session="t", profile="sonnet")]
    assert corrects(own, first) is None  # the first round has no session yet
    assert corrects(own, [*first, started(session="t", round=1)]) == "test"
    assert corrects(own, [*first, started(session="c", round=1)]) == "code"
    assert corrects(replace(own, integration=None), [started(session="t", round=1)]) is None


def test_the_result_of_a_break() -> None:
    weak = finding(SCENARIO_BREAK, scenario="SYS-1")
    red = finding(SCENARIO_TEST, scenario="SYS-2")

    def result(scenario: str, *rows: FindingRow, reviewed: bool = False) -> str | None:
        return break_result(scenario, rows, reviewed=reviewed)

    assert result("SYS-1") is None  # no result yet
    assert result("SYS-1", finding("reviewer")) is None
    assert result("SYS-1", reviewed=True) == "found"
    assert (result("SYS-1", weak), result("SYS-2", weak)) == ("not_found", "found")
    assert result("SYS-1", replace(weak, state="disputed"), reviewed=True) == "not_found"
    # a red test: no break is tried, also not that of a green test
    assert (result("SYS-1", red, weak), result("SYS-2", red)) == ("not_tried", "not_tried")
    # its text is not in the file any more
    assert result("SYS-1", finding(SCENARIO_BREAK, scenario="SYS-1", taker="tester")) == "not_tried"
    corrected = replace(red, state="fixed", closed_sha="a1")
    assert result("SYS-2", corrected) == "found"
    # the owner answered a dispute: the test did not run again
    assert result("SYS-2", replace(red, state="fixed")) is None
