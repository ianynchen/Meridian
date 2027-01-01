"""The key of an outside problem and the text of its ticket (MERIDIAN-296)."""

from dataclasses import replace
from uuid import UUID, uuid4

import pytest

from meridian.adapters.integrations.plane import _html
from meridian.application.development.outsideproblems import problem_body, problem_key
from meridian.application.development.ports import FindingRow, NewFinding

REPO = UUID("00000000-0000-0000-0000-000000000001")
TAX = NewFinding(
    "coder", "pre_existing", "Tax is rounded before the sum.", "The total can be wrong by some cents.",
    path="billing/invoice.py", line=88, quote="    total = round(tax) + net",
)  # fmt: skip
AUDIT = NewFinding(
    "gate:audit", "pre_existing", "lodash 4.17.20: GHSA-35jh-r3h4-6jhm (fixed in 4.17.21)",
    detail={"problem": "lodash GHSA-35jh-r3h4-6jhm"},
)  # fmt: skip


def row(f: NewFinding, sha: str | None = "abc1234") -> FindingRow:
    return FindingRow(
        uuid4(), uuid4(), "pre_pr", 0, f.source, f.severity, f.path, f.line, f.quote, f.scenario,
        f.why, f.detail, "open", sha, None, None, None,
    )  # fmt: skip


def body(f: NewFinding, title: str = "Cancel a booking") -> tuple[str, str]:
    made = problem_body(row(f), key="k1", title=title, link="https://meridian.test/wo")
    return made.title, made.markdown


def test_a_moved_line_keeps_its_problem() -> None:
    key = problem_key(REPO, TAX)
    assert len(key) == 64 and int(key, 16)
    assert problem_key(REPO, row(TAX)) == key
    assert problem_key(REPO, replace(TAX, line=3, quote="total = round(tax) + net  ")) == key
    # another source and another text of the same line
    assert problem_key(REPO, replace(TAX, source="reviewer", scenario="Bad sum.")) == key


@pytest.mark.parametrize("over", [{"path": "billing/tax.py"}, {"quote": "total = 0"}])
def test_another_file_or_line_text_is_another_problem(over: dict[str, str]) -> None:
    assert problem_key(REPO, replace(TAX, **over)) != problem_key(REPO, TAX)  # type: ignore[arg-type]


def test_another_repo_is_another_problem() -> None:
    assert problem_key(uuid4(), TAX) != problem_key(REPO, TAX)
    assert problem_key(uuid4(), AUDIT) != problem_key(REPO, AUDIT)


@pytest.mark.parametrize("quote", [None, "", "  "])
def test_with_no_quote_the_first_line_of_the_scenario_counts(quote: str | None) -> None:
    f = replace(TAX, quote=quote, scenario="No lock.\nOutput 1")
    assert problem_key(REPO, f) == problem_key(REPO, replace(f, scenario="No lock.\nOutput 2"))
    assert problem_key(REPO, f) != problem_key(REPO, replace(f, scenario="No key.\nOutput 1"))


def test_the_named_problem_of_a_finding_is_its_key() -> None:
    later = replace(AUDIT, scenario="lodash 4.17.22: GHSA-35jh-r3h4-6jhm (fixed in 5)")
    assert problem_key(REPO, later) == problem_key(REPO, AUDIT)
    assert problem_key(REPO, replace(AUDIT, path="a", quote="b")) == problem_key(REPO, AUDIT)
    other = replace(AUDIT, detail={"problem": "lodash GHSA-other"})
    assert problem_key(REPO, other) != problem_key(REPO, AUDIT)


def test_the_ticket_has_the_problem_its_place_and_its_origin() -> None:
    title, text = body(TAX)
    assert title == "invoice.py: Tax is rounded before the sum."
    assert text == (
        "Tax is rounded before the sum.\n\n"
        "The total can be wrong by some cents.\n\n"
        "`billing/invoice.py:88`\n`total = round(tax) + net`\nCommit: abc1234\n\n"
        "Found during the work order: Cancel a booking\nIn Meridian: https://meridian.test/wo\n\n"
        "meridian-key: k1"
    )
    # Plane gets the same text as paragraphs, with the key line on its own
    html = _html(text)
    assert html.count("<p>") == 5 and html.endswith("<p>meridian-key: k1</p>")
    assert "<p>`billing/invoice.py:88`<br>`total = round(tax) + net`<br>Commit: abc1234</p>" in html


def test_an_audit_problem_has_no_place() -> None:
    title, text = body(replace(AUDIT, scenario=f"{AUDIT.scenario}\nmore"))
    assert title == AUDIT.scenario
    assert text.startswith(f"{AUDIT.scenario}\nmore\n\nCommit: abc1234\n\nFound during")


def test_a_title_has_at_most_120_characters() -> None:
    title, _ = body(replace(TAX, scenario="@" * 300))
    assert len(title) == 120


def test_agent_text_is_harmless_and_a_backtick_ends_no_code() -> None:
    bad = "ask @octocat <!-- x"
    title, text = body(replace(TAX, scenario=bad, why=bad, quote="run(`ls`)"), title=bad)
    assert "`run('ls')`" in text
    for said in (title, text):
        assert "@octocat" not in said and "<!--" not in said
        assert "@\u200boctocat" in said


def test_the_ticket_cuts_a_long_quote_and_the_key_has_the_full_one() -> None:
    long = replace(TAX, quote="  " + "a" * 300 + "TAIL")
    _, text = body(long)
    assert "`" + "a" * 300 + "`" in text and "TAIL" not in text
    assert problem_key(UUID(int=1), long) != problem_key(
        UUID(int=1), replace(long, quote="a" * 300)
    )
