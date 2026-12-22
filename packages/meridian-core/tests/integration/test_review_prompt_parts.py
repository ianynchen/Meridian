"""The first prompt of a review run, as recorded (MERIDIAN-214): one golden file for each
document type and each part that code adds after the base prompt. A refactoring of the parts
must not change a file. `MERIDIAN_RECORD_PROMPTS=1` writes the files instead of the compare."""

import inspect
import os
import re
from pathlib import Path
from typing import Any

import pytest
import test_describe_runner
import test_low_level_state
from test_builder_pass import built, header
from test_decisions_runner import ratified_tdd
from test_design_runner import detailing
from test_draft_runner import FakeEngine
from test_evidence_review import answers, described, push_db_change, reviewed
from test_frd import change
from test_integration_plan_review import asked
from test_integration_plan_review import written as written_integration_plan
from test_low_level_design_runner import low_level
from test_narrow_review import fixed
from test_plan_executor import ASKED
from test_plan_fix_loop import written
from test_plan_runner import FLOW, GATED, ORDER, SUMMARY, plan, started
from test_review_runner import review
from test_revise_runner import saved_prd, turn
from test_store_parent_state import ratified_frd
from test_tdd_ratify import add

import meridian.application.assistants.review as review_module
from meridian.adapters.store import MeridianStore
from meridian.application.assistants.actions.content import DESCRIBE_SECTION
from meridian.application.assistants.budget import Limits
from meridian.application.assistants.coordinator import RunCoordinator
from meridian.application.assistants.runner import DraftRunner
from meridian.application.assistants.settings import RunnerSettings
from meridian.application.authoring import AuthoringService
from meridian.application.docmodel import load_declaration
from meridian.application.identity import agent, operator
from meridian.domain.docmodel import ReviewItem

GOLDEN = Path(__file__).parent / "golden" / "review_prompt"
_UUID = re.compile(r"\b[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}\b")
_HEX_ID = re.compile(r"\b[0-9a-f]{32}\b")  # a UUID with no dashes: a block id
_COMMIT = re.compile(r"\b[0-9a-f]{40}\b")
#: The directory of a test source repository: the remote of source `app` or `lib`.
_SOURCE_DIR = re.compile(r"""[^\s"'()\[\]`:]+/(?=(?:app|lib)[@,)])""")
#: The part "Coherence groups": its heading and its lines.
_GROUPS_PART = re.compile(r"^Coherence groups \(.*(?:\n- .*)+", re.MULTILINE)
#: A line of that part that names a block with no item id. `groups_part`
#: sorts such a block by its random block id, so its place changes between two runs.
_GROUP_LINE = re.compile(r"^(- \S+ \([a-z-]+\): )(.*<hex-\d+>.*)$", re.MULTILINE)


def _blocks_last(line: re.Match[str]) -> str:
    """The group line with its item ids in their order, then its block ids by number."""
    ids = line[2].split(", ")
    ids.sort(key=lambda i: int(i[5:-1]) if i.startswith("<hex-") else 0)
    return line[1] + ", ".join(ids)


def _numbered(text: str, pattern: re.Pattern[str], name: str) -> str:
    seen: dict[str, str] = {}
    return pattern.sub(lambda m: seen.setdefault(m[0], f"<{name}-{len(seen) + 1}>"), text)


def stable(text: str) -> str:
    """`text` with each value that changes between two runs replaced: each UUID by `<id-N>`
    (`<hex-N>` for its form with no dashes) and each Git commit by `<sha-N>` (N: the order of
    its first occurrence), and the directory of a test source repository by `<tmp>`. In a line
    of the coherence groups part, the block ids move after the item ids (`_GROUP_LINE`)."""
    text = _SOURCE_DIR.sub("<tmp>/", text)
    for pattern, name in ((_UUID, "id"), (_HEX_ID, "hex"), (_COMMIT, "sha")):
        text = _numbered(text, pattern, name)
    return _GROUPS_PART.sub(lambda part: _GROUP_LINE.sub(_blocks_last, part[0]), text)


@pytest.fixture
def service(meridian_store: MeridianStore) -> AuthoringService:
    return AuthoringService(meridian_store, load_declaration())


async def first_review_prompt(
    service: AuthoringService, case: str, store: MeridianStore, tmp_path: Path
) -> str:
    """The first prompt of a review of the document that `case` builds."""
    sources: dict[str, Any] = {}
    # Only the first prompt is read: the checks may refuse this turn.
    script: list[Any] = [turn(review())]
    if case == "prd":
        doc_id = await saved_prd(service)
    elif case == "frd":
        _, doc_id = await ratified_frd(service, store)
    elif case == "tdd":
        doc_id = await ratified_tdd(service, store)
    elif case == "tdd-sources":
        sources = inspect.unwrap(test_describe_runner.sources)(tmp_path)
        doc_id, _, _ = await described(service, store, sources)
        entry = {"entity": "#pool", "kind": "dependency", "description": "A pool.",
                 "as_of": "2026-11-17", "evidence": []}  # fmt: skip
        await add(service, store, doc_id, DESCRIBE_SECTION, entry)  # a gap: it has no cite
    elif case == "tdd-narrow-sources":
        sources = inspect.unwrap(test_describe_runner.sources)(tmp_path)
        doc_id, on_app, on_db = await described(service, store, sources)
        # a full review finds both cites true; then one cited place changes and a gap is added
        verified = answers(**{on_app: "verified", on_db: "verified"})
        await reviewed(service, doc_id, sources, verified)
        push_db_change(sources)
        entry = {"entity": "#pool", "kind": "dependency", "description": "A pool.",
                 "as_of": "2026-11-17", "evidence": []}  # fmt: skip
        await add(service, store, doc_id, DESCRIBE_SECTION, entry)
    elif case == "tdd-builder":
        _, doc_id = await low_level(service, store)
        script.insert(0, built(await header(store, doc_id, "open-questions")))
    elif case == "low-level-tdd":
        _, doc_id = await low_level(service, store)
        routed = ReviewItem(kind="finding", rating="blocking", section="design-decisions",
                            note="CON-ACME-01 does not match the code.",
                            parent_item="CON-ACME-01", **{"class": "conflict"})  # fmt: skip
        await service.raise_items(doc_id, [routed], agent())
        script.insert(0, built())
    elif case == "tdd-groups":
        doc_id = await detailing(service, store)
    elif case == "plan":
        design = await inspect.unwrap(test_low_level_state.design)(service, store)
        doc_id = await started(service, design)
        finding = {"kind": "finding", "rating": "advisory", "section": "work-orders",
                   "class": "missing", "note": "The flow names no module.",
                   "parent_item": FLOW}  # fmt: skip
        turns = plan([SUMMARY, change("work-orders", ORDER)], items=[finding])
        runs = DraftRunner(service, load_declaration(), FakeEngine([turns]))
        await runs.start_plan(doc_id)
        await runs.wait_idle()
    elif case == "plan-executor":
        design = await inspect.unwrap(test_low_level_state.design)(service, store)
        doc_id = await written(service, design)
        script.insert(0, turn({"questions": [ASKED]}))
    elif case == "integration-plan":
        # its accepted suggestion opened the review request
        ready, doc_id = await written_integration_plan(service, store)
        script.insert(0, turn({"questions": [asked(ready)]}))
    elif case == "tdd-narrow":
        doc_id, _ = await fixed(service, store)  # its accepted fix opened the review request
    else:
        raise ValueError(f"unknown case {case}")
    if case not in ("tdd-narrow", "integration-plan"):
        await service.request_review(doc_id, operator())
    fake = FakeEngine(script)
    if case in ("tdd", "low-level-tdd"):
        fake.caps = GATED  # the web search
    runs = DraftRunner(
        service,
        load_declaration(),
        fake,
        {name: path for name, (path, _) in sources.items()},
        settings=RunnerSettings(
            limits={verb: Limits(max_attempts=1) for verb in ("builder", "review")},
            web_lookups=True,
            consistency_pass=False,
        ),
    )
    chains = RunCoordinator(runs)
    await chains.start_review(doc_id)
    await chains.wait_idle()
    [session] = [
        opened[3]
        for verb, opened in zip(fake.verbs, fake.sessions, strict=True)
        if verb == "review"
    ]
    return session.prompts[0]


BINNACLE_ABSENT = "Binnacle is absent, so the document is not checked against its decisions."

#: For each case, the texts that show the parts its golden file records.
SHOWN = {
    "prd": (BINNACLE_ABSENT,),
    "frd": (BINNACLE_ABSENT,),
    "tdd": (BINNACLE_ABSENT, "You have web search."),
    "tdd-sources": (
        "- app@<sha-1> (<tmp>/app)",
        "# The evidence to read",
        "Statements that need a cite",
    ),
    "tdd-narrow-sources": (
        "- app@<sha-1> (<tmp>/app)",
        "# The evidence to read",
        "Statements that need a cite",
        '\n[\n  "<hex-1>"\n]\n\n# The document',  # narrow: the added entry only
    ),
    "tdd-builder": ("# The planner's questions",),
    "tdd-groups": ("Coherence groups (",),
    "low-level-tdd": (
        "# Findings on the ancestors",
        "CON-ACME-01 does not match the code.",
        "You have web search.",
    ),
    "plan": ("# Findings on the low-level TDD", "The flow names no module."),
    "plan-executor": ("# The coding agent's questions",),
    "integration-plan": ("# Findings on the TDD", "An integration plan has no Clarifications"),
    "tdd-narrow": ('\n[\n  "DD-ACME-01"\n]\n\n# The document',),
}


def test_stable_reorders_only_the_lines_of_the_groups_part():
    line = "- choice (choice): <hex-1>, DD-ACME-01"
    moved = "- choice (choice): DD-ACME-01, <hex-1>"
    text = f"{line}\n\nCoherence groups (the kinds):\n{line}\n\n{line}"
    assert stable(text) == f"{line}\n\nCoherence groups (the kinds):\n{moved}\n\n{line}"


@pytest.mark.parametrize("case", SHOWN)
async def test_the_first_prompt_is_as_recorded(
    service: AuthoringService, meridian_store: MeridianStore, tmp_path: Path, case: str
):
    prompt = stable(await first_review_prompt(service, case, meridian_store, tmp_path))
    golden = GOLDEN / f"{case}.txt"
    if os.environ.get("MERIDIAN_RECORD_PROMPTS") == "1":
        golden.parent.mkdir(parents=True, exist_ok=True)
        golden.write_text(prompt, encoding="utf-8")
        return
    assert golden.is_file(), f"no record {golden}: run with MERIDIAN_RECORD_PROMPTS=1"
    assert prompt == golden.read_text(encoding="utf-8")


def test_the_recorded_prompts_show_each_part():
    recorded = {case: (GOLDEN / f"{case}.txt").read_text(encoding="utf-8") for case in SHOWN}
    for case, texts in SHOWN.items():
        for text in texts:
            assert text in recorded[case], f"{case}: {text!r}"
    # `prd` has only the decisions part, with no line of what a review cannot check (a design's)
    assert recorded["prd"].endswith(BINNACLE_ABSENT)
    for texts in SHOWN.values():
        assert not any(t in recorded["prd"] for t in texts if t != BINNACLE_ABSENT)
    assert "cannot check" not in recorded["prd"]
    # `frd` shows its parent
    parent = recorded["frd"].split("\n# The parent document\n")[1]
    assert "<!-- mdid:<hex-" in parent.split("\n# The items on the document\n")[0]


async def test_a_new_part_is_one_entry(
    service: AuthoringService,
    meridian_store: MeridianStore,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
):
    class _Extra(review_module._ReviewPart):
        async def text(self) -> str | None:
            return "An extra part of the test."

    monkeypatch.setattr(review_module, "_REVIEW_PARTS", (*review_module._REVIEW_PARTS, _Extra))
    prompt = await first_review_prompt(service, "prd", meridian_store, tmp_path)
    assert prompt.endswith("\n\nAn extra part of the test.")


def test_the_parts_are_in_the_order_of_the_prompt():
    assert [part.__name__ for part in review_module._REVIEW_PARTS] == [
        "_SourcesPart",
        "_EvidencePart",
        "_DecisionsPart",
        "_WebNotePart",
        "_ParentItemsPart",
        "_RoutedItemsPart",
        "_GroupsPart",
        "_QuestionsPart",
    ]
