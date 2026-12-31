"""The brief of a coding run: the one Markdown file that holds all that the agent may build
from. The agent cannot ask anyone, so the brief has the work order, its proof, the design
that the work order names and the rules of the run. It reads Meridian's record, not the
ticket.

Text of a document is data that can hold Markdown. Each item sits in a code fence that is
longer than any run of backticks in it, so a fence or a heading in an item cannot end or
break a part of the brief."""

import re
from collections.abc import Mapping, Sequence
from typing import Literal

from meridian.application.assistants.prompts import decisions_code_rule
from meridian.application.authoring.render import item_lines, render_markdown
from meridian.application.development.integration import Break
from meridian.application.development.ports import FindingRow
from meridian.application.development.review import findings_text
from meridian.application.development.workspace import NO_ACCESS, Access
from meridian.application.docmodel.integration import any_work_order_section, system_scenarios_id
from meridian.application.docmodel.work_orders import (
    TIER_FIELDS,
    named_ids,
    refs,
    usable_checks,
)
from meridian.domain.authoring import StoredContent
from meridian.domain.authoring.model import ITEM_META
from meridian.domain.docmodel import Declaration, Item

_RULES = """\
- Build test first: write a failing test, see it fail, then write the code.
- Write one test for each `proof` scenario. It runs the scenario through the real path.
- Commit your work in the clone. Do not push, do not open a pull request, do not change the branch.
- A gap inside the component (a private name, an internal data shape, a helper): decide, and write the call in `calls`.
- A gap that touches another component, a contract or a failure path: do not guess. Commit the finished work, then stop with the status `design_gap`.
- A `proof` scenario that has no real test without a service that Compose or Testcontainers can start here, and the run does not have it: first finish and commit all that does not need it, then stop with the status `needs_services`.
- Add to the run report after each commit. End with your answer: `status`, `summary`, `calls`, `tests`, `gap` and `needs`.\
"""

_INTEGRATION_RULES = """\
- Two agents work in this run. The test agent wrote no product code, and it writes the system tests. The correction agent repairs the product code that a test finds wrong.
- Write one test for each `proof` scenario. It goes through the real entry of the system.
- The clone is one repo of the system. The record and the environment describe the whole system. A component that the scenario does not name can be in another repo: do not start it. Use a stand-in for it when the test needs it. Each component in `components` is real.
- The expected value comes from the scenario, never from what the code does now. A red test is a good result.
- The test agent changes only files that are for tests. The correction agent changes product code, can add tests, and changes no protected file: the files that the test agent committed.
- Commit your work in the clone. Do not push, do not open a pull request, do not change the branch.
- The design does not say what a scenario needs: do not guess. Commit the finished work, then stop with the status `design_gap`.\
"""

_REVIEW_QUESTIONS = """\
Answer these questions for each scenario. Raise a finding for each answer that shows a problem.

- Is each component of the scenario real? A stand-in is permitted only for something outside the system, such as a payment provider, and for a component of the system that is in another repo and that the scenario does not name.
- Does the expected value come from the scenario? A value that repeats what the code does now proves nothing.
- When this brief has the part "The breaks that Meridian tried": does the break change what the scenario is about, and did the test fail for that reason? A break that does not compile makes each test red and proves nothing.
- Does a file of the correction agent, for example a new `conftest.py` or a setting of the test runner, change how a protected test runs, or replace a real module?\
"""

#: The summary of an integration plan.
_SUMMARY = "integration-summary"

#: The line after the check command: how the base commit of the run came through it.
_BASE_CHECK = {
    "passed": "It passed on the base commit before you started. A failure now comes from your"
    " change.",
    "skipped": "The owner started this work order without a green check on the base commit. It must"
    " be green at the end of your work.",
}
#: The same for an integration run: a system test that is right can be red.
_BASE_CHECK_INTEGRATION = {
    "passed": "It passed on the base commit before the run started. A system test that shows a defect"
    " can make it red. Each other failure comes from the changes of this run: correct it.",
    "skipped": "The owner started this work order without a green check on the base commit. A system"
    " test that shows a defect can make it red. Correct each other failure that your files cause.",
}


def brief(
    declaration: Declaration,
    work_order: Mapping[str, object],
    plan: StoredContent,
    ancestors: Mapping[str, StoredContent],
    *,
    base_branch: str,
    check_command: str | None,
    answers: Sequence[tuple[str, str]] = (),
    open_findings: Sequence[FindingRow] = (),
    base_check: Literal["passed", "skipped"] | None = None,
    decisions: Sequence[str] | None = None,
    exceptions: Sequence[str] = (),
    access: Access = NO_ACCESS,
) -> str:
    """The brief of the work order `work_order` of `plan`. `ancestors` holds the documents above the
    plan, by document type; for an integration plan also the low-level TDD of each component of the
    scenarios, as `low-level-tdd-<component>`. `decisions` are the lines of the
    decisions in force (None: no part), and `exceptions` those of their open deferrals. `answers` are the
    question and the answer of each design gap, and `open_findings` the findings still open, on
    a new start. `base_check`: how the base commit came through the check command (None: no
    step). `access`: what the switch for local services gives the run."""
    parts = brief_parts(
        declaration, work_order, plan, ancestors, base_branch=base_branch,
        check_command=check_command, answers=answers, open_findings=open_findings,
        base_check=base_check, decisions=decisions, exceptions=exceptions, access=access,
    )  # fmt: skip
    return render_brief(work_order, parts)


def render_brief(work_order: Mapping[str, object], parts: Mapping[str, Sequence[str]]) -> str:
    title = " ".join(str(work_order.get("title", "")).split())
    out = [f"# {work_order.get('id')}: {title}"]
    for heading, body in parts.items():
        if body:
            out.append(f"## {heading}\n\n" + "\n\n".join(body))
    return "\n\n".join(out) + "\n"


def brief_parts(
    declaration: Declaration,
    work_order: Mapping[str, object],
    plan: StoredContent,
    ancestors: Mapping[str, StoredContent],
    *,
    base_branch: str,
    check_command: str | None,
    answers: Sequence[tuple[str, str]] = (),
    open_findings: Sequence[FindingRow] = (),
    base_check: Literal["passed", "skipped"] | None = None,
    decisions: Sequence[str] | None = None,
    exceptions: Sequence[str] = (),
    access: Access = NO_ACCESS,
) -> dict[str, list[str]]:
    """The parts of the brief by heading (the PR body takes the part "Proof" or "Scenarios")."""
    plan_type = declaration.document_type(plan.document_type)
    section = any_work_order_section(plan_type)
    assert section is not None and section.item is not None
    own = {  # the fields that hold text, without the tier
        k: v
        for k, v in work_order.items()
        if k not in TIER_FIELDS.union(ITEM_META) and v not in (None, "", [], ())
    }
    integration = system_scenarios_id(plan_type) is not None
    make = _integration_parts if integration else _component_parts
    parts = {
        "Work order": [_fenced(item_lines(section.item, own))],
        **make(declaration, work_order, plan, ancestors),
    }
    parts["Rules of the run"] = [_INTEGRATION_RULES if integration else _RULES]
    parts["Checks"] = _checks(
        base_branch,
        check_command,
        plan,
        _BASE_CHECK_INTEGRATION if integration else _BASE_CHECK,
        base_check,
        access,
    )
    if answers:
        parts["Answers"] = [answer_text(q, a) for q, a in answers]
    if open_findings:
        parts["The findings still open"] = [_fenced(findings_text(open_findings))]
    if decisions is not None:  # None: no RunDecisions is wired; []: none applies
        # the lines sit in a fence (text from a document); the rules stay outside it
        known = _fenced("\n".join(exceptions)) if exceptions else ""
        parts["Decisions in force"] = (
            [_fenced("\n".join(decisions)), decisions_code_rule(known)]
            if decisions
            else ["No promoted decision applies."]
        )
    return parts


def review_questions(declaration: Declaration, plan: StoredContent) -> dict[str, list[str]]:
    """The part that only the code reviewer gets, by heading; none for a component plan."""
    if system_scenarios_id(declaration.document_type(plan.document_type)) is None:
        return {}
    return {"Questions for the review": [_REVIEW_QUESTIONS]}


def tried_breaks(breaks: Sequence[Break], outputs: Mapping[str, str]) -> str:
    """The part of the reviewers' brief with each break that Meridian tried and the end of its
    output, by scenario; "" when none ran."""
    parts = [
        f"{b.scenario}, in {_code(b.path)}. Why: {b.why}\n\nThis text:\n\n{_fenced(b.old)}\n\nbecame:"
        f"\n\n{_fenced(b.new)}\n\nThe end of the output of the test:\n\n{_fenced(outputs[b.scenario])}"
        for b in breaks
        if b.scenario in outputs
    ]
    return "\n\n".join(["\n## The breaks that Meridian tried", *parts]) + "\n" if parts else ""


def _component_parts(
    declaration: Declaration,
    work_order: Mapping[str, object],
    plan: StoredContent,
    ancestors: Mapping[str, StoredContent],
) -> dict[str, list[str]]:
    design = _items(declaration, ancestors.get("low-level-tdd"))
    requirements = _items(declaration, ancestors.get("frd"))
    clarifications = _items(declaration, plan)

    proof = refs(work_order, "proof")
    cited = list(
        dict.fromkeys(r for p in proof if p in design for r in refs(design[p][1], "requirements"))
    )
    # the clarifications that the work order keeps are read too: the item that one is about comes in
    read = {i: v for i, (_, v) in (design | clarifications).items()}
    named = named_ids(work_order, read, ("builds", "follows", "keeps", "proof"))
    shown = [i for i in design if i in named and i not in proof]  # in the order of the design
    unheld = [  # what a scenario names in the design, and the design does not hold
        i
        for p in proof
        if p in design
        for f in design[p][0].fields
        if f.type == "ref" and _local(f.to)
        for i in refs(design[p][1], f.name)
        if i not in design
    ]
    missing = [
        i for i in (*refs(work_order, "builds"), *refs(work_order, "follows")) if i not in design
    ]

    return {
        "Proof": [*_shown(proof, design), *_not_found(list(dict.fromkeys(unheld)))],
        "Requirements and criteria": _shown(cited, requirements),
        "Design": [
            *(_fenced(item_lines(*design[i])) for i in shown),
            *_not_found(missing),
            *_record_note(ancestors),
        ],
        "Clarifications": _shown(refs(work_order, "keeps"), clarifications),
    }


def _integration_parts(
    declaration: Declaration,
    work_order: Mapping[str, object],
    plan: StoredContent,
    ancestors: Mapping[str, StoredContent],
) -> dict[str, list[str]]:
    """The scenarios are in the plan itself; the flows that they name, with their contracts, are in
    the TDD. The low-level TDDs give the detail of a contract."""
    own = _items(declaration, plan)
    proof = refs(work_order, "proof")

    def named(field: str) -> list[str]:
        return list(dict.fromkeys(r for p in proof if p in own for r in refs(own[p][1], field)))

    design = _items(declaration, ancestors.get("tdd"))
    flows = named("flows")
    uses = [u for f in flows if f in design for u in refs(design[f][1], "uses")]
    contracts = list(dict.fromkeys(u.partition(".")[0] for u in uses))  # without the operation
    details = [
        _fenced(item_lines(*item))
        for name, document in ancestors.items()
        if name.startswith("low-level-tdd")
        for item in _items(declaration, document).values()
        if item[1].get("contract") in contracts
    ]
    summary = declaration.document_type(plan.document_type).section(_SUMMARY)
    assert summary.item is not None
    return {
        "Scenarios": _shown(proof, own),
        "Key flows": [
            *_shown(flows, design),
            *_record_note(ancestors),
        ],
        "Contracts": [*_shown(contracts, design), *details],
        "Criteria": _shown(named("criteria"), _items(declaration, ancestors.get("frd"))),
        "Integration Summary": [
            # the checks have their own part, without the "not given" line
            _fenced(
                item_lines(
                    summary.item, {k: v for k, v in item.items() if k in ("goal", "environment")}
                )
            )
            for item in plan.structured.get(_SUMMARY, ())
        ],
    }


def plan_checks(plan: StoredContent) -> list[str]:
    """The commands that the summary of a plan of either type gives."""
    return [
        c
        for section in ("plan-summary", _SUMMARY)
        for item in plan.structured.get(section, ())
        for c in usable_checks(item)
    ]


def built_sections(
    declaration: Declaration,
    work_order: Mapping[str, object],
    ancestors: Mapping[str, StoredContent],
) -> dict[str, str]:
    """Each id of `builds` with the id of the section of the low-level TDD that holds it. An id
    that the TDD does not hold is left out."""
    low = ancestors.get("low-level-tdd")  # the only type that `builds` points into
    if low is None:
        return {}
    held = {
        v["id"]: section.id
        for section in declaration.document_type(low.document_type).sections
        for v in low.structured.get(section.id, ())
        if isinstance(v.get("id"), str)
    }
    return {i: held[i] for i in refs(work_order, "builds") if i in held}


def _items(
    declaration: Declaration, content: StoredContent | None
) -> dict[str, tuple[Item, Mapping[str, object]]]:
    """The items of `content` by id, each with its item declaration, in document order."""
    if content is None:
        return {}
    found: dict[str, tuple[Item, Mapping[str, object]]] = {}
    for section in declaration.document_type(content.document_type).sections:
        if section.item is None:
            continue
        for values in content.structured.get(section.id, ()):
            if isinstance(item_id := values.get("id"), str):
                found[item_id] = (
                    section.item,
                    {k: v for k, v in values.items() if k not in ITEM_META},
                )
    return found


def _shown(ids: Sequence[str], held: Mapping[str, tuple[Item, Mapping[str, object]]]) -> list[str]:
    return [_fenced(item_lines(*held[i])) if i in held else _not_found([i])[0] for i in ids]


def _not_found(ids: Sequence[str]) -> list[str]:
    return [f"Not found: {' '.join(i.split())}" for i in ids]


def _checks(
    base_branch: str,
    check_command: str | None,
    plan: StoredContent,
    said: Mapping[str, str],
    base_check: Literal["passed", "skipped"] | None,
    access: Access,
) -> list[str]:
    lines = [f"The base branch: {_code(base_branch)}", services_line(access)]
    if check_command and check_command.strip():
        lines.append(f"The check command of the repository: {_code(check_command)}")
        if base_check is not None:
            lines.append(said[base_check])
    else:
        lines.append("The repository has no check command.")
    if commands := plan_checks(plan):
        lines.append("The checks of the plan. Run them before you give the status `done`:")
        lines += [f"- {_code(c)}" for c in commands]
    return ["\n".join(lines)]


def services_line(access: Access) -> str:
    """If a session has Docker and the local ports now."""
    if access.docker:
        return "Docker: yes. Local services: yes."
    if access.local_ports:
        return "Docker: does not answer. Local services: yes."
    return "Docker: no. Local services: no."


def _longest_run(text: str) -> int:
    return max((len(m) for m in re.findall(r"`+", text)), default=0)


def answer_text(question: str, answer: str) -> str:
    return _fenced(f"Question: {question}\nAnswer: {answer}")


def _fenced(text: str) -> str:
    fence = "`" * max(3, _longest_run(text) + 1)
    return f"{fence}\n{text}\n{fence}"


def _code(text: str) -> str:
    ticks = "`" * (_longest_run(text) + 1)
    return f"{ticks} {text} {ticks}" if len(ticks) > 1 else f"`{text}`"


def _local(to: str | tuple[str, ...] | None) -> bool:
    """Whether a ref field points into the same document: no target has an ancestor prefix."""
    return to is not None and not any("." in t for t in ([to] if isinstance(to, str) else to))


def _record_note(ancestors: Mapping[str, StoredContent]) -> list[str]:
    if not ancestors:
        return []
    files = ", ".join(f"`{t}.md`" for t in ancestors)
    note = (
        f"The full documents are in the folder `record` beside this brief: {files}. When an item"
        " names an id that this brief does not show, find it there with Grep. They describe the"
        " whole system: build only this work order."
    )
    return [note]


def record(
    declaration: Declaration, titles: Mapping[str, str], ancestors: Mapping[str, StoredContent]
) -> dict[str, str]:
    """The files of the folder `record`: each ancestor document in full, by file name. The plan
    is not here: it holds the other work orders."""
    return {
        f"{doc_type}.md": render_markdown(declaration, titles[doc_type], content)
        for doc_type, content in ancestors.items()
    }
