"""How the current review prompt scores on the control cases of the self-improving prompts, and how
much the score changes between runs (MERIDIAN-259; evals/README.md).

Usage: `improve_eval.py RUNS OUT.json`. `OUT.json` is written again after each review.
"""

import asyncio
import json
import os
import shutil
import sys
import tempfile
import time
from collections.abc import Mapping
from dataclasses import asdict
from pathlib import Path
from statistics import fmean, pstdev
from typing import Any

from common import BACKEND, MODEL, require_test_dsn

from meridian.adapters.store.scratch import ScratchSchemas
from meridian.application.assistants.engine import DEFAULT_PROFILE, AgentProfile, EngineSettings
from meridian.application.assistants.prompts import REVIEW_PARTS, part_texts
from meridian.application.assistants.recorded_engine import RecordedEngine
from meridian.application.assistants.settings import RunnerSettings
from meridian.application.assistants.tradewind_engine import TradewindEngine
from meridian.application.docmodel import load_declaration
from meridian.application.improvement.cases import ReviewCase, control_cases
from meridian.application.improvement.defects import VERB
from meridian.application.improvement.improver import Limits
from meridian.application.improvement.judge import JudgeOfStep, ReviewJudge
from meridian.application.improvement.replay import ReplayFailed, ReviewReplay
from meridian.application.improvement.score import ReviewScore, ReviewScorer
from meridian.application.ports import AgentSessionStore

JUDGE = os.environ.get("MERIDIAN_EVAL_JUDGE", "claude-opus-5-6")

type Row = dict[str, Any]


def summary(rows: list[Row]) -> str:
    lines = ["case | reviews | score (spread) | useful | bad | not asked | defects | min | USD"]
    for name in sorted({row["case"] for row in rows}):
        of = [row for row in rows if row["case"] == name]

        def mean(key: str, of: list[Row] = of) -> float:
            return fmean(row[key] or 0 for row in of)

        lines.append(
            f"{name} | {len(of)} | {mean('value'):.3f} ({pstdev(r['value'] for r in of):.3f}) | "
            f"{mean('useful'):.1f} | {mean('bad'):.1f} {[r['bad'] for r in of]} | "
            f"{mean('not_asked'):.1f} | {fmean(len(r['defects_found']) for r in of):.1f} | "
            f"{mean('seconds') / 60:.1f} | {mean('cost_usd'):.2f}"
        )
    return "\n".join(lines)


async def main(runs: int, out: Path) -> None:
    declaration, settings = load_declaration(), RunnerSettings()
    scratch = Path(tempfile.mkdtemp(prefix="meridian-eval-"))  # outside any Git repository
    engine_settings = EngineSettings(
        scratch_dir=scratch,
        profiles={
            DEFAULT_PROFILE: AgentProfile(BACKEND, MODEL),
            "judge": AgentProfile(BACKEND, JUDGE),
        },
        verbs={"default": DEFAULT_PROFILE, "appraise": "judge", VERB: "judge"},
        delete_transcripts=True,
    )
    engine = TradewindEngine(engine_settings)
    rows: list[Row] = []

    def engine_for(sessions: AgentSessionStore) -> RecordedEngine:
        return RecordedEngine(engine, engine_settings, sessions, declaration.version)

    def timed(review: JudgeOfStep) -> JudgeOfStep:
        async def one(case: ReviewCase, texts: Mapping[str, str], step: str) -> ReviewScore:
            start = time.monotonic()
            score = await review(case, texts, step)
            row = {"case": case.name, "seconds": time.monotonic() - start, **asdict(score)}
            rows.append({**row, "defects_found": sorted(score.defects_found)})
            out.write_text(json.dumps(rows, indent=2, ensure_ascii=False))
            print(time.strftime("%H:%M:%S"), case.name, f"{score.value:.3f}", flush=True)
            return score

        return one

    replay = ReviewReplay(
        ScratchSchemas(require_test_dsn(os.environ["MERIDIAN_TEST_DSN"])),
        engine_for, declaration, settings,
    )  # fmt: skip
    scorer = ReviewScorer(declaration, settings, engine_for)
    judge = ReviewJudge(replay.run, scorer.score, Limits().at_once, timed)
    texts = part_texts(REVIEW_PARTS)
    start = time.monotonic()
    try:
        found = await asyncio.gather(
            *(judge(case, texts, "eval") for _ in range(runs) for case in control_cases()),
            return_exceptions=True,
        )
    finally:
        await engine.aclose()
        shutil.rmtree(scratch, ignore_errors=True)
    print(summary(rows))
    print(f"{len(rows)} reviews in {(time.monotonic() - start) / 60:.0f} min, {MODEL} and {JUDGE}")
    for error in found:
        if isinstance(error, ReplayFailed):
            print("failed two times:", error)
        elif isinstance(error, BaseException):
            raise error


if __name__ == "__main__":
    asyncio.run(main(int(sys.argv[1]), Path(sys.argv[2])))
