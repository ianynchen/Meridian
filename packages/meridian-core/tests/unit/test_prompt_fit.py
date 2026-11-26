from meridian.application.assistants.budget import fit


def test_fit_reduces_in_order_until_it_fits() -> None:
    texts, ok = fit([("a" * 50, "a"), ("b" * 50, "b"), ("c" * 50, None)], 60)
    assert texts == ["a", "b", "c" * 50] and ok
    texts, ok = fit([("a" * 50, "a"), ("b" * 50, "b"), ("c" * 50, None)], 110)
    assert texts == ["a", "b" * 50, "c" * 50] and ok


def test_fit_reports_over_budget() -> None:
    assert fit([("c" * 50, None)], 10) == (["c" * 50], False)
