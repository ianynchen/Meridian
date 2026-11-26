from meridian.application.assistants.budget import ReadBudget, fit


def test_fit_reduces_in_order_until_it_fits() -> None:
    texts, ok = fit([("a" * 50, "a"), ("b" * 50, "b"), ("c" * 50, None)], 60)
    assert texts == ["a", "b", "c" * 50] and ok
    texts, ok = fit([("a" * 50, "a"), ("b" * 50, "b"), ("c" * 50, None)], 110)
    assert texts == ["a", "b" * 50, "c" * 50] and ok


def test_fit_reports_over_budget() -> None:
    assert fit([("c" * 50, None)], 10) == (["c" * 50], False)


def test_fit_with_no_limit_never_reduces() -> None:
    assert fit([("c" * 50, "c")], None) == (["c" * 50], True)


def test_a_read_budget_with_no_limit_never_refuses() -> None:
    budget = ReadBudget(None)
    assert all(budget.charge("x" * 1000) for _ in range(100))
    assert not budget.reached
