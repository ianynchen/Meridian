"""The research-skip check run (docs/components/research.md §4.5, the rule): one session that
reads what the research reads (for a PRD with no draft, the owner's brief; else the document
and its parents), can search the sources and has no web: it judges the need for research,
not facts. For each subject to judge it gives `research` or `skip` with one sentence of
reason; code checks the verdicts (`check_verdicts`, one repair turn) and stores them in the
run record. The run starts nothing after it: what follows is the caller's.

As each verb module, this one uses `sessions` and no other verb module.
"""

import asyncio
import logging
from collections.abc import Mapping, Sequence
from uuid import UUID, uuid4

from meridian.application.assistants.actions.table import limits_for
from meridian.application.assistants.budget import ReadBudget, governed, size_for
from meridian.application.assistants.engine import AgentEngine, AgentSession
from meridian.application.assistants.item_reads import ItemReads
from meridian.application.assistants.prompts import (
    open_session_prompts,
    prompt_record,
    research_brief_part,
    research_skip_prompt,
    research_skip_repair_prompt,
    research_sources_part,
    research_subject_part,
    ste_system,
)
from meridian.application.assistants.sessions import (
    _TEXT,
    _Sessions,
    _Sources,
    add_usage,
    source_lines,
)
from meridian.application.assistants.settings import RunnerSettings
from meridian.application.assistants.sources import SourceReads
from meridian.application.assistants.system_part import ProjectSystemName, project_system
from meridian.application.authoring import (
    RESEARCH_SKIP_VERB,
    AuthoringService,
    only_research,
    render_markdown,
)
from meridian.application.ports import RunRow
from meridian.domain.docmodel import Declaration

logger = logging.getLogger(__name__)

VERDICTS = ("research", "skip")

#: The output of the check: one verdict for each subject to judge.
SKIP_SCHEMA: dict[str, object] = {
    "type": "object",
    "additionalProperties": False,
    "required": ["verdicts"],
    "properties": {
        "verdicts": {
            "type": "array",
            "items": {
                "type": "object",
                "additionalProperties": False,
                "required": ["subject", "verdict", "reason"],
                "properties": {
                    "subject": _TEXT,
                    "verdict": {"enum": list(VERDICTS)},
                    "reason": _TEXT,
                },
            },
        }
    },
}


def check_verdicts(output: Mapping[str, object], subjects: Sequence[str]) -> list[str]:
    """The problems of the check's `output` over `subjects`, each a sentence for its repair
    turn: a verdict not `research` or `skip`, a subject not in `subjects`, a second verdict
    for a subject, an empty reason, and a subject with no verdict."""
    problems: list[str] = []
    seen: set[str] = set()
    given = output.get("verdicts")
    for n, verdict in enumerate(given if isinstance(given, list) else [], 1):
        verdict = verdict if isinstance(verdict, Mapping) else {}
        subject, says = verdict.get("subject"), verdict.get("verdict")
        if says not in VERDICTS:
            problems.append(f"verdict {n}: the verdict is `{says}`; give `research` or `skip`")
        if subject not in subjects:
            problems.append(
                f"verdict {n}: `{subject}` is not a subject to judge; the subjects are"
                f" {', '.join(subjects)}"
            )
        elif subject in seen:
            problems.append(
                f"verdict {n}: a second verdict for `{subject}`; give one verdict for each subject"
            )
        else:
            seen.add(str(subject))
        if not str(verdict.get("reason") or "").strip():
            problems.append(f"verdict {n}: the reason is empty; give one sentence")
    return problems + [f"subject `{s}` has no verdict; give one" for s in subjects if s not in seen]


class _ResearchChecks:
    """The research-skip check run: an object that the runner holds. Concurrency: it keeps
    no state of a run."""

    def __init__(
        self,
        service: AuthoringService,
        declaration: Declaration,
        engine: AgentEngine,
        sessions: _Sessions,
        settings: RunnerSettings,
        project_system: ProjectSystemName | None = None,
    ) -> None:
        self._project_system = project_system
        self._service = service
        self._declaration = declaration
        self._engine = engine
        self._sessions = sessions
        self._settings = settings

    async def run_research_check(
        self,
        run: RunRow,
        subjects: Sequence[str],
        reads: SourceReads | None,
        sources: Sequence[str],
        always: Sequence[str] = (),
    ) -> RunRow:
        """Do the work of check run `run`: one session judges each of `subjects`, with the read
        tools over `reads` (the chosen `sources` at their commits; None: no source) and no
        web. On success `usage["research_skip"]` holds the verdicts (in the order of
        `subjects`), `sources` and `always` (the subjects that code always runs with them), and
        `usage["result"]` the line for the owner. A turn with
        no output or with verdicts that code refuses gets one more turn; after it the run
        fails with the reason. Does not raise."""
        usage: dict[str, object] = {"prompts": prompt_record()}
        open_session_prompts()  # each file is for the one session of the run
        attempts = 0
        try:
            view = await self._service.document_view(run.document_id)
            doc = view.document
            # a PRD before its draft has no revision: the check reads its brief
            stored = self._service.research.research_base(doc, view.latest_revision)
            document = render_markdown(self._declaration, doc.title, stored)
            if only_research(stored) and (doc.brief_problem or doc.brief_proposal):
                document += "\n\n" + research_brief_part(
                    doc.brief_problem or "", doc.brief_proposal or ""
                )
            if part := await project_system(self._project_system, doc):
                document += "\n\n" + part
            _, parents = await self._sessions.fit_first(
                doc, stored, [document], f"run {run.id}", verb=RESEARCH_SKIP_VERB, with_items=False
            )
            budget = ReadBudget(
                size_for(
                    self._settings.limits,
                    RESEARCH_SKIP_VERB,
                    "read_chars",
                    self._settings.read_chars,
                )
            )
            own = (
                None
                if reads is None
                else SourceReads(reads.sources, reads.remotes, reads.stale, budget=budget)
            )
            items = ItemReads(
                self._declaration, doc.title, stored, await self._service.ancestors(doc.id), budget
            )
            first = research_skip_prompt(
                "\n\n".join(
                    f"## {s}\n\n{research_subject_part(s, doc_type=doc.doc_type)}" for s in subjects
                ),
                "none" if own is None else research_sources_part(source_lines(own)),
                document,
                parents,
            )
            verdicts, attempts, reason = await self._session(
                run.document_id, first, subjects, _Sources(own, items=items), items, usage
            )
            if verdicts is None:
                return await self._sessions.fail(run, reason, attempts, usage)
            usage["research_skip"] = {
                "verdicts": verdicts,
                "sources": list(sources),
                "always": list(always),
            }
            usage["result"] = _result(verdicts)
            await self._service.succeed_run(run.id, run.document_id, attempts, usage)
        except Exception as exc:  # noqa: BLE001 - any error fails the run; `fail` logs it
            return await self._sessions.fail(
                run, f"{type(exc).__name__}: {exc}", attempts, usage, exc
            )
        return await self._service.get_run(run.id)

    async def _session(
        self,
        document_id: UUID,
        first: str,
        subjects: Sequence[str],
        sources: _Sources,
        items: ItemReads,
        usage: dict[str, object],
    ) -> tuple[list[dict[str, str]] | None, int, str]:
        """The check's session: the first prompt `first`, then at most one more turn. Returns
        the checked verdicts (None: none passed), the turns made and why it failed. The
        time of the session is the time cap of the verb; the tokens are added to `usage`. It
        never raises; the session is closed."""
        limits = limits_for(self._settings.limits, RESEARCH_SKIP_VERB)
        session: AgentSession | None = None
        reason = "no turn"
        attempts = 0
        cap = asyncio.timeout(limits.time_cap_seconds)
        try:
            tools = governed((*sources.tools(), items.tool()), limits, RESEARCH_SKIP_VERB)
            async with cap:
                session = await self._engine.open_session(
                    session_id=str(uuid4()),
                    system_prompt=ste_system(),
                    output_schema=SKIP_SCHEMA,
                    tools=tuple(tools),
                    verb=RESEARCH_SKIP_VERB,
                )
                prompt = first
                for attempts in (1, 2):  # the first turn and one repair
                    turn = await session.turn(prompt)
                    add_usage(usage, turn.usage)
                    output = turn.structured_output
                    if not turn.ok or output is None:
                        reason = turn.reason or "no structured output"
                        problem = f"your last turn gave no usable output: {reason}"
                        prompt = research_skip_repair_prompt([problem]) + "\n\n" + first
                        continue
                    if problems := check_verdicts(output, subjects):
                        reason = "; ".join(problems)
                        prompt = research_skip_repair_prompt(problems)
                        continue
                    given = output["verdicts"]
                    assert isinstance(given, list)  # `check_verdicts` passed
                    skips = {v["subject"]: v["reason"] for v in given if v["verdict"] == "skip"}
                    try:  # the rule stores these reasons: a bad one fails here, in the repair turn
                        await self._service.research.skip_reasons(document_id, skips)
                    except ValueError as exc:
                        problems = [f"a skip reason is refused: {exc}"]
                        reason = "; ".join(problems)
                        prompt = research_skip_repair_prompt(problems)
                        continue
                    by = {v["subject"]: v for v in given}
                    return (
                        [
                            {"subject": s, "verdict": by[s]["verdict"], "reason": by[s]["reason"]}
                            for s in subjects
                        ],
                        attempts,
                        "",
                    )
        except Exception as exc:  # any engine error too: the run fails with the reason
            if isinstance(exc, TimeoutError) and cap.expired():
                reason = f"the check stopped at its time cap of {limits.time_cap_seconds:g} seconds"
            else:
                logger.exception("the research-skip check failed")
                reason = f"{type(exc).__name__}: {exc}"
        finally:
            if session is not None:
                try:  # a close error never fails the check
                    await session.close()
                except Exception:
                    logger.exception("the research-skip check did not close")
        return None, attempts, reason


def _result(verdicts: Sequence[Mapping[str, str]]) -> str:
    """The result line of a check run for the owner (Compound: announce the decision and the
    intent briefly): the subjects to research, and the subjects to skip with their reasons."""
    research = [v["subject"] for v in verdicts if v["verdict"] == "research"]
    skip = [f"{v['subject']} ({_clause(v['reason'])})" for v in verdicts if v["verdict"] == "skip"]
    parts = [f"Research suggested: {', '.join(research)}."] if research else []
    return " ".join(parts + ([f"Skip suggested: {', '.join(skip)}."] if skip else []))


def _clause(reason: str) -> str:
    """`reason`, a sentence, as a clause in brackets: no last full stop, and a small first
    letter unless the first word is an acronym ("API")."""
    reason = reason.strip().rstrip(".")
    return reason[:1].lower() + reason[1:] if reason[1:2].islower() else reason
