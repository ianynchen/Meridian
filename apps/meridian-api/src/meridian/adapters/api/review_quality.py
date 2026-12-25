"""The review quality routes (MERIDIAN-256): the counts of one document type, and the owner's
correction of a result.

Transport only: `ReviewQuality` holds every rule and text.
"""

from typing import Any
from uuid import UUID

from binnacle_core import Actor
from fastapi import APIRouter, HTTPException

from meridian.adapters.api.schemas import (
    CorrectionIn,
    ErrorOut,
    QualityAgreementOut,
    QualityFormOut,
    QualityPromptOut,
    QualityResultOut,
    QualityRowOut,
    ReviewQualityOut,
)
from meridian.application.review_quality import (
    BadCorrection,
    Correction,
    QualityReport,
    Result,
    ReviewQuality,
)

_ERRORS: dict[int | str, dict[str, Any]] = {code: {"model": ErrorOut} for code in (404, 422, 503)}


def _result(result: Result) -> QualityResultOut:
    return QualityResultOut.model_validate({**vars(result.row), **vars(result)})


def _shown(report: QualityReport) -> ReviewQualityOut:
    form = report.most_frequent
    return ReviewQualityOut(
        rows=[QualityRowOut.model_validate({**vars(r), **vars(r.counts)}) for r in report.rows],
        prompts=[
            QualityPromptOut.model_validate({**vars(p), **vars(p.counts)}) for p in report.prompts
        ],
        most_frequent=None if form is None else QualityFormOut.model_validate(form),
        not_asked=[_result(r) for r in report.not_asked],
        later_text=[_result(r) for r in report.later_text],
        results=[_result(r) for r in report.results],
        agreement=QualityAgreementOut.model_validate(report.agreement),
        verified=report.verified,
    )


def review_quality_router(quality: ReviewQuality | None, operator: Actor) -> APIRouter:
    router = APIRouter(tags=["review quality"], responses=_ERRORS)

    def need() -> ReviewQuality:
        if quality is None:  # only the OpenAPI dump builds the app without it
            raise HTTPException(503, "The review quality is not set up")
        return quality

    @router.get("/review-quality", summary="What the reviews of one document type were worth")
    async def report(doc_type: str) -> ReviewQualityOut:
        return _shown(await need().report(doc_type))

    @router.put(
        "/review-quality/{appraisal_id}/correction",
        status_code=204,
        summary="Put the owner's answer in place of the agent's",
    )
    async def correct(appraisal_id: UUID, body: CorrectionIn) -> None:
        try:
            # LookupError: the global handler, 404
            await need().correct(appraisal_id, Correction(**body.model_dump()), operator)
        except BadCorrection as e:
            raise HTTPException(422, str(e)) from e

    return router
