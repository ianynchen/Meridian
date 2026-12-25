import type { components } from "./generated/api";
import { createApi, errorDetail } from "./generated/client";
import type { Quality } from "./reviewQuality";

export type Correction = Partial<components["schemas"]["CorrectionIn"]>;

/** The results of one document type. */
export const readQuality = (docType: string, fetchImpl?: typeof fetch) =>
  createApi(fetchImpl).GET("/review-quality", {
    params: { query: { doc_type: docType } },
  });

/** Save the owner's answer, then read the results again. Without `quality`, `error` says what
 * failed; `saved` says if the answer is saved all the same. */
export async function saveAnswer(
  docType: string,
  id: string,
  answer: Correction,
  fetchImpl?: typeof fetch,
): Promise<{ saved: boolean; quality?: Quality; error: string }> {
  try {
    const { error } = await createApi(fetchImpl).PUT(
      "/review-quality/{appraisal_id}/correction",
      {
        params: { path: { appraisal_id: id } },
        body: { right: false, ...answer },
      },
    );
    if (error) return { saved: false, error: errorDetail(error) };
  } catch (e) {
    return { saved: false, error: String(e) };
  }
  const read = await readQuality(docType, fetchImpl).catch(() => null);
  if (read?.data) return { saved: true, quality: read.data, error: "" };
  return {
    saved: true,
    error:
      "Your answer is saved, but the page could not read the results again.",
  };
}
