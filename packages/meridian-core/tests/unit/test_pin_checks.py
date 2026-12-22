"""The checks of one batch answer of the pin pass (MERIDIAN-234): pure functions."""

from uuid import uuid4

from meridian.application.decisions.model import ScopeEntry
from meridian.application.decisions.pin_checks import PinAnswer, check
from meridian.application.ports import NewDomain, ScopeProposal

SYSTEM = ScopeEntry(uuid4(), "system", "Shop")
MODULE = ScopeEntry(uuid4(), "module", "api")
ENTRIES = [SYSTEM, MODULE]
DOMAINS = ["architecture", "security"]
ONE, TWO = uuid4(), uuid4()


def answer(did: object = ONE, **over: object) -> PinAnswer:
    fields: dict[str, object] = {
        "id": str(did),
        "systems": (),
        "modules": ("api",),
        "domain": "architecture",
        "new_domain": None,
        "reason": "It is about the API.",
    } | over
    return PinAnswer(**fields)  # type: ignore[arg-type]


def problems(answers: list[PinAnswer], wanted: set = {ONE}) -> list[str]:  # noqa: B006
    got = check(answers, wanted, ENTRIES, DOMAINS)
    assert isinstance(got, list)
    return got


def test_a_good_answer_gives_one_proposal_by_decision_id() -> None:
    got = check(
        [answer(), answer(TWO, systems=("Shop",), modules=())], {ONE, TWO}, ENTRIES, DOMAINS
    )
    assert got == {
        ONE: (
            ScopeProposal(
                (), (MODULE.id,), "new", None, None, "architecture", "It is about the API."
            ),
            None,
        ),
        TWO: (
            ScopeProposal(
                (SYSTEM.id,), (), "new", None, None, "architecture", "It is about the API."
            ),
            None,
        ),
    }


def test_no_system_and_no_module_is_a_good_answer() -> None:
    got = check([answer(modules=())], {ONE}, ENTRIES, DOMAINS)
    assert not isinstance(got, list) and got[ONE][0].modules == ()


def test_a_new_domain_goes_with_the_proposal() -> None:
    new = NewDomain("privacy", "How data is kept.", "No domain fits.")
    got = check([answer(domain="", new_domain=new)], {ONE}, ENTRIES, DOMAINS)
    assert not isinstance(got, list)
    proposal, made = got[ONE]
    assert made == new and proposal.domain == "privacy"


def test_an_id_that_was_not_sent() -> None:
    (p,) = problems([answer(), answer(TWO)])
    assert str(TWO) in p and "not" in p
    assert problems([answer("nonsense"), answer()])


def test_a_decision_with_no_answer_or_two() -> None:
    assert "no answer" in problems([], {ONE})[0] and str(ONE) in problems([], {ONE})[0]
    assert "two answers" in problems([answer(), answer()])[0]


def test_a_name_that_is_no_system_or_module() -> None:
    assert "`ghost`" in problems([answer(modules=("ghost",))])[0]
    assert "`api`" in problems([answer(systems=("api",), modules=())])[0]  # api is a module


def test_a_domain_that_is_not_registered() -> None:
    assert "`nope`" in problems([answer(domain="nope")])[0]


def test_both_or_none_of_domain_and_new_domain() -> None:
    new = NewDomain("privacy", "d", "r")
    assert "both" in problems([answer(new_domain=new)])[0]
    assert "domain" in problems([answer(domain="")])[0]
    assert "already" in problems([answer(domain="", new_domain=NewDomain("security", "d", "r"))])[0]


def test_an_empty_reason() -> None:
    assert "reason" in problems([answer(reason="  ")])[0]


def test_a_new_domain_name_follows_the_name_rule_of_the_registry() -> None:
    for name, word in (("Privacy", "valid"), ("Security", "valid"), ("bad name", "valid")):
        assert word in problems([answer(domain="", new_domain=NewDomain(name, "d", "r"))])[0]
    text = problems([answer(domain="", new_domain=NewDomain("security", "d", "r"))])[0]
    assert "already" in text


def test_a_new_domain_name_that_is_no_text_is_a_problem() -> None:
    new = NewDomain(7, "d", "r")  # type: ignore[arg-type]
    assert "not valid" in problems([answer(domain="", new_domain=new)])[0]
