"use client";

import { useParams } from "next/navigation";
import { useCallback, useEffect, useState } from "react";
import type { components } from "@/lib/generated/api";
import { createApi, errorDetail, getDocument } from "@/lib/generated/client";
import { readable } from "@/lib/readable";
import { runStatusText } from "@/lib/runStatus";

type Detail = components["schemas"]["DocumentDetail"];

const POLL_MS = 2000;

/**
 * One document: saved revision, the agent's suggestion, its items, and the
 * actions. Plain HTML, no editor (DEC-0011); every decision is the API's
 * (DEC-0009) -- this page renders what it returns and calls it.
 */
export default function DocumentPage() {
  const { id } = useParams<{ id: string }>();
  const [detail, setDetail] = useState<Detail | null>(null);
  const [error, setError] = useState("");
  const [reason, setReason] = useState("");
  const [busy, setBusy] = useState(false);

  // A poll that succeeds clears the error; an action reloads with
  // `clearError` false so its own error stays until the next action or poll.
  const load = useCallback(
    async (clearError = true) => {
      try {
        const { data, error: apiError } = await getDocument(id);
        if (data) {
          setDetail(data);
          if (clearError) setError("");
        } else setError(errorDetail(apiError));
      } catch (e) {
        setError(String(e));
      }
    },
    [id],
  );

  const running = detail?.run?.state === "running";

  useEffect(() => {
    void load();
  }, [load]);

  useEffect(() => {
    if (!running) return;
    const timer = setInterval(() => void load(), POLL_MS);
    return () => clearInterval(timer);
  }, [running, load]);

  async function act(
    call: () => Promise<{ error?: unknown }>,
    after?: () => void,
  ) {
    if (busy) return;
    setBusy(true);
    setError("");
    try {
      const result = await call();
      if (result.error) setError(errorDetail(result.error));
      else after?.();
    } catch (e) {
      setError(String(e));
    }
    await load(false);
    setBusy(false);
  }

  if (!detail)
    return <main>{error ? <p role="alert">{error}</p> : "Loading…"}</main>;

  const api = createApi();
  const status = runStatusText(detail.run);
  const canDraft = !running && !detail.revision && !detail.suggestion;

  return (
    <main>
      <h1>{detail.document.title}</h1>
      <p>State: {detail.state}</p>
      {status && <p data-testid="run-status">{status}</p>}
      {running && <p>Actions are off while the agent is working.</p>}
      {error && <p role="alert">{error}</p>}

      {detail.revision && (
        <section>
          <h2>Saved revision {detail.revision.seq}</h2>
          <pre style={{ whiteSpace: "pre-wrap" }}>
            {readable(detail.revision.markdown)}
          </pre>
        </section>
      )}

      {detail.suggestion && (
        <section>
          <h2>Suggestion</h2>
          <pre style={{ whiteSpace: "pre-wrap" }}>
            {readable(detail.suggestion.markdown)}
          </pre>
          <button
            type="button"
            disabled={running || busy}
            onClick={() =>
              detail.suggestion &&
              void act(() =>
                api.POST("/documents/{document_id}/suggestion/accept", {
                  params: { path: { document_id: id } },
                  body: { suggestion_id: detail.suggestion?.id ?? "" },
                }),
              )
            }
          >
            Accept
          </button>
          <p>
            <label>
              Reason for rejecting
              <br />
              <textarea
                value={reason}
                onChange={(e) => setReason(e.target.value)}
                rows={3}
                cols={60}
              />
            </label>
          </p>
          <button
            type="button"
            disabled={running || busy || reason.trim() === ""}
            onClick={() =>
              void act(
                () =>
                  api.POST("/documents/{document_id}/suggestion/reject", {
                    params: { path: { document_id: id } },
                    body: { reason },
                  }),
                () => setReason(""),
              )
            }
          >
            Reject
          </button>
        </section>
      )}

      {detail.items.length > 0 && (
        <section>
          <h2>Items</h2>
          <ul>
            {detail.items.map((item) => (
              <li key={item.id}>
                {item.kind}
                {item.severity ? ` (${item.severity})` : ""}: {item.text}
              </li>
            ))}
          </ul>
        </section>
      )}

      {canDraft && (
        <button
          type="button"
          disabled={busy}
          onClick={() =>
            void act(() =>
              api.POST("/documents/{document_id}/draft", {
                params: { path: { document_id: id } },
              }),
            )
          }
        >
          {detail.run?.state === "failed" ? "Retry" : "Draft again"}
        </button>
      )}
    </main>
  );
}
