"""The markdown normalizer and paragraph splitting (spec §2: content identity).

The rule set comes from the declaration, so the table runs against v1's rules
and the selectable-rules test against a made-up one.
"""

import random
import time

import pytest
from docmodel_fixtures import SYNTHETIC

from meridian.application.docmodel import DeclarationError, load_declaration, parse_declaration
from meridian.domain.authoring import MAX_BLOCK_LENGTH, normalize_markdown, split_paragraphs
from meridian.domain.docmodel import Normalization

V1 = load_declaration(1).normalization


def _fastest(markdown: str, runs: int = 15) -> float:
    """The quickest of `runs` normalizations, in seconds of this thread's processor time: the
    time that another process has the processor does not count, and the minimum drops the
    rest of the noise."""
    best = float("inf")
    for _ in range(runs):
        started = time.thread_time()
        normalize_markdown(markdown, V1)
        best = min(best, time.thread_time() - started)
    return best


CASES = [
    ("the cost is **unbounded** drift", "the cost is unbounded drift"),
    ("a *subtle* _point_", "a subtle point"),
    ("~~gone~~ kept", "gone kept"),
    ("run `uv run *not emphasis*` now", "run `uv run *not emphasis*` now"),
    ("see [the **spec**](https://x.y/spec)", "see [the spec](https://x.y/spec)"),
    ("spaced   out\n\ttext", "spaced out text"),
    ("snake_case_name stays", "snake_case_name stays"),
]


@pytest.mark.parametrize(("markdown", "text"), CASES)
def test_normalize(markdown: str, text: str) -> None:
    assert normalize_markdown(markdown, V1) == text


@pytest.mark.parametrize(("markdown", "text"), CASES)
def test_normalize_is_idempotent(markdown: str, text: str) -> None:
    once = normalize_markdown(markdown, V1)
    assert normalize_markdown(once, V1) == once


def test_rules_are_selectable() -> None:
    rules = parse_declaration(SYNTHETIC).normalization
    assert rules.strip == ("strong",)
    assert normalize_markdown("*italics* and **bold**", rules) == "*italics* and bold"


def test_no_rules_only_collapses_whitespace() -> None:
    assert normalize_markdown(" **a**  b ", Normalization(strip=())) == "**a** b"


def test_v1_declares_the_rules() -> None:
    assert load_declaration(1).normalization.strip == ("emphasis", "strong", "strikethrough")


def test_unknown_rule_is_a_declaration_error() -> None:
    mutated = SYNTHETIC.replace("strip: [strong]", "strip: [ruthless]")
    with pytest.raises(
        DeclarationError, match=r"normalization\.strip\[0\]: Input should be 'emphasis'"
    ):
        parse_declaration(mutated)


def test_split_paragraphs() -> None:
    assert split_paragraphs("one\n\ntwo\n\n\nthree\n") == ["one", "two", "three"]
    assert split_paragraphs("  \n\n") == []


@pytest.mark.parametrize(
    ("markdown", "text"),
    [
        ("**a *b* c**", "a b c"),
        ("**a *b**", "a *b"),
        ("*a*b*", "ab*"),
        ("*a* *b*", "a b"),
        ("``code *x*`` and *y*", "``code *x*`` and y"),
        ("`unterminated *x* ", "`unterminated x"),
    ],
)
def test_adversarial_cases_are_idempotent(markdown: str, text: str) -> None:
    once = normalize_markdown(markdown, V1)
    assert once == text
    assert normalize_markdown(once, V1) == once


def test_strong_only_keeps_nested_emphasis() -> None:
    rules = Normalization(strip=("strong",))
    once = normalize_markdown("**a *b* c**", rules)
    assert once == "a *b* c"
    assert normalize_markdown(once, rules) == once


def test_bare_url_excludes_trailing_markers() -> None:
    assert normalize_markdown("**https://x.y/a_b_c**", V1) == "https://x.y/a_b_c"
    assert normalize_markdown("*see https://x.y/a_b*", V1) == "see https://x.y/a_b"


def test_input_sentinels_do_not_corrupt_restoration() -> None:
    hostile = "\ue0000\ue001 and `code` **b**"
    assert normalize_markdown(hostile, V1) == "\ue0000\ue001 and `code` b"


def test_stripping_that_re_pairs_code_spans_still_reaches_a_fixed_point() -> None:
    """Stripping an emphasis marker can change which backticks pair into a code span, so
    one protect-and-strip pass is not a fixed point; the identity must be one anyway."""
    once = normalize_markdown("__`__`_`_", V1)
    assert normalize_markdown(once, V1) == once


def test_normalize_is_idempotent_under_fuzz() -> None:
    """Content identity is a fixed point: re-normalizing the normalized layer (as a
    downstream consumer recomputing identity would) never moves it."""
    rng = random.Random(42)
    alphabet = [*"*_~`ab c\n()[]:/.h1", "**", "~~", "__", "](x)", "http://a"]
    for _ in range(5000):
        markdown = "".join(rng.choice(alphabet) for _ in range(rng.randrange(1, 30)))
        once = normalize_markdown(markdown, V1)
        assert normalize_markdown(once, V1) == once, markdown


def _backtick_runs(count: int) -> str:
    """Backtick runs of the lengths 1 to `count`, each a different length: no span closes."""
    return "".join("`" * i + "x" for i in range(1, count + 1))


@pytest.mark.parametrize(
    ("hostile", "quarter"),
    [
        # Half as many runs is a quarter of the characters. A cut of the text is not the same
        # shape: its last, cut run closes the tail of an earlier run, so one long span is
        # protected and the cut costs much less than a quarter (MERIDIAN-42).
        (_backtick_runs(139), _backtick_runs(69)),
        ("**a " * 2500, "**a " * 625),  # unclosed strong openers
        ("~~a " * 2500, "~~a " * 625),  # unclosed strikethrough openers
        ("__a " * 2500, "__a " * 625),  # unclosed underscore-strong openers
        ("](" * 5000, "](" * 1250),  # link targets that never close
        # a bare url with no valid last character
        ("http://" + "." * 9990, "http://" + "." * 2492),
    ],
)
def test_pathological_blocks_normalize_in_linear_time(hostile: str, quarter: str) -> None:
    """One hostile paragraph must not stall the service (regex backtracking DoS): every
    shape that used to rescan the rest of the block per opener is one linear scan now.
    The check is a ratio, so a slow machine cannot fail it: `hostile` is four times
    `quarter`, the same shape, and costs about four times as much when linear, and about
    sixteen when quadratic, as the lazy regexes were (80-330 ms at the size bound)."""
    assert len(hostile) <= MAX_BLOCK_LENGTH
    assert 3.9 < len(hostile) / len(quarter) < 4.1
    full = _fastest(hostile)
    small = _fastest(quarter)
    assert full < 8 * small + 0.002
    assert full < 1.0


@pytest.mark.parametrize(
    "hostile",
    [
        (" __x" * (MAX_BLOCK_LENGTH // 8) + "x__ " * (MAX_BLOCK_LENGTH // 8))[:MAX_BLOCK_LENGTH],
        (" _x" * (MAX_BLOCK_LENGTH // 6) + "x_ " * (MAX_BLOCK_LENGTH // 6))[:MAX_BLOCK_LENGTH],
    ],
)
def test_markers_nested_past_the_pass_cap_are_refused_fast(hostile: str) -> None:
    """Same-marker nesting peels one level per strip pass, so a block nested thousands
    deep took a third of a second. Passes are capped: real prose nests two or three deep,
    so its identity never moves, and the hostile block is refused within the budget."""
    # The refusal is the guard: without the cap this block normalizes, slowly. The time
    # bound only catches a gross stall, so a slow machine cannot fail it.
    started = time.perf_counter()
    with pytest.raises(ValueError, match="nested too deeply"):
        normalize_markdown(hostile, V1)
    assert time.perf_counter() - started < 1.0


@pytest.mark.parametrize(
    ("markdown", "text"),
    [
        ("**a __b *c _d ~~e~~ d_ c* b__ a**", "a b c d e d c b a"),
        (" __x" * 10 + "x__ " * 10, " ".join(["x"] * 9 + ["xx"] + ["x"] * 9)),
        (" _x" * 10 + "x_ " * 10, " ".join(["x"] * 9 + ["xx"] + ["x"] * 9)),
    ],
)
def test_nesting_far_past_real_prose_is_within_the_pass_cap(markdown: str, text: str) -> None:
    assert normalize_markdown(markdown, V1) == text


@pytest.mark.parametrize(
    ("markdown", "text"),
    [
        ("_" * (MAX_BLOCK_LENGTH - 1), "___"),  # a thematic break at the size bound
        ("see " + "_" * 200, "see ____"),
        ("Name: " + "_" * 125 + " Date: " + "_" * 70 + ".", "Name: _ Date: __."),
        ("a " + "_" * 3001 + " *b* " + "_" * 402, "a _ b __"),
        ("*" * MAX_BLOCK_LENGTH, "****"),
        ("~" * MAX_BLOCK_LENGTH, "~~~~"),
    ],
)
def test_long_marker_runs_keep_their_identity_and_are_fast(markdown: str, text: str) -> None:
    """A run of underscores strips four per pass (its first two pair with its last two),
    so a long `___` rule or fill-in blank needs a pass per four characters. Those passes
    are fast-forwarded, not counted: the identity is the one the uncapped normalizer gave
    (the expected texts are its output). Without the fast-forward the long underscore runs
    meet the pass cap and are refused, so the identity check is the guard; the time bound
    only catches a gross stall, so a slow machine cannot fail it."""
    started = time.perf_counter()
    assert normalize_markdown(markdown, V1) == text
    assert time.perf_counter() - started < 1.0


def test_a_block_over_the_size_bound_is_refused() -> None:
    normalize_markdown("a" * MAX_BLOCK_LENGTH, V1)
    with pytest.raises(ValueError, match="longer than"):
        normalize_markdown("a" * (MAX_BLOCK_LENGTH + 1), V1)


def test_normalization_strips_emphasis_in_a_sub_field() -> None:  # R2
    from docmodel_fixtures import OATH

    from meridian.domain.authoring import StoredContent, canonical_form

    stored = StoredContent(
        document_type="saga",
        prefix="AB",
        document_header="h",
        section_headers={},
        narrative={},
        structured={"oaths": ({"block_id": "b", "authored_by": "agent:x", **OATH},)},
    )
    form = canonical_form(stored, Normalization(strip=("strong", "emphasis")))
    assert form["structured"]["oaths"][0]["terms"][0]["price"] == "a life"
