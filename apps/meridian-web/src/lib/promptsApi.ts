import { createApi, errorDetail } from "./generated/client";

/** What a read gives: `data`, or what failed. */
export type Read<T> = { data?: T; error: string };

export async function read<T>(
  call: Promise<{ data?: T; error?: unknown }>,
): Promise<Read<T>> {
  try {
    const { data, error } = await call;
    return data === undefined
      ? { error: errorDetail(error) }
      : { data, error: "" };
  } catch (e) {
    return { error: String(e) };
  }
}

/** Whether an improvement can start, and where the running one is. */
export const readReadiness = (fetchImpl?: typeof fetch) =>
  read(createApi(fetchImpl).GET("/prompts/review/readiness"));

/** All that the page "Prompts" shows. */
export const readPrompt = (fetchImpl?: typeof fetch) =>
  read(createApi(fetchImpl).GET("/prompts/review"));

/** What failed of an act; "" when it is done. */
export async function send(
  call: Promise<{ error?: unknown }>,
): Promise<string> {
  try {
    const { error } = await call;
    return error === undefined ? "" : errorDetail(error);
  } catch (e) {
    return String(e);
  }
}

/** Start an improvement. Gives the reason of a refusal; "" when it started. */
export const startImprovement = (fetchImpl?: typeof fetch) =>
  send(createApi(fetchImpl).POST("/prompts/review/improvements"));

/** Stop it, and wait until nothing of it is at work. Gives what failed; "" when it stopped. */
export const stopImprovement = (id: string, fetchImpl?: typeof fetch) =>
  send(
    createApi(fetchImpl).POST(
      "/prompts/review/improvements/{improvement_id}/stop",
      { params: { path: { improvement_id: id } } },
    ),
  );

/** Use the text of an improvement from the next review on. Gives the reason of a refusal, as the two below. */
export const approveText = (id: string, fetchImpl?: typeof fetch) =>
  send(
    createApi(fetchImpl).POST(
      "/prompts/review/improvements/{improvement_id}/approve",
      { params: { path: { improvement_id: id } } },
    ),
  );

/** Refuse it. The next improvement gets the reason. */
export const refuseText = (
  id: string,
  reason: string,
  fetchImpl?: typeof fetch,
) =>
  send(
    createApi(fetchImpl).POST(
      "/prompts/review/improvements/{improvement_id}/refuse",
      { params: { path: { improvement_id: id } }, body: { reason } },
    ),
  );

/** Use the version of an approved improvement; null: the file of Meridian. */
export const chooseVersion = (id: string | null, fetchImpl?: typeof fetch) =>
  send(
    createApi(fetchImpl).POST("/prompts/review/version", {
      body: { improvement_id: id },
    }),
  );

/** `work` with one request at a time: a second press gets the answer of the first. */
export function oneAtATime<A extends unknown[], T>(
  work: (...args: A) => Promise<T>,
): (...args: A) => Promise<T> {
  let going: Promise<T> | null = null;
  return (...args) => {
    going ??= work(...args).finally(() => {
      going = null;
    });
    return going;
  };
}
