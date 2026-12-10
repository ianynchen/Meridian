"use client";

import Link from "next/link";
import { useCallback, useEffect, useId, useRef, useState } from "react";
import { gapHref, polls, startLines } from "@/lib/development";
import type { components } from "@/lib/generated/api";
import { createApi, errorDetail } from "@/lib/generated/client";

export type DevView = components["schemas"]["DevelopmentOut"];
type Row = components["schemas"]["DevelopmentRunOut"];
type Queue = components["schemas"]["QueueOut"];

const POLL_MS = 3000;

/** The development view of a TDD (null: no queue), read again every 3 s while a run codes
 * or waits, and after `ticketsRunning` turns false (a ticket run changes the start reason).
 * `act` sends a press; its answer is the view, a refusal goes to `setError`. */
export function useDevelopment(
  tddId: string,
  ticketsRunning: boolean,
  setBusy: (b: boolean) => void,
  setError: (e: string) => void,
) {
  const [view, setView] = useState<DevView | null>(null);

  // a failed read keeps the last view: the next read tries again
  const read = useCallback(async () => {
    try {
      const { data, response } = await createApi().GET(
        "/documents/{document_id}/development",
        { params: { path: { document_id: tddId } } },
      );
      if (data) setView(data);
      else if (response.status === 404) setView(null);
    } catch {}
  }, [tddId]);

  useEffect(() => {
    if (!ticketsRunning) read();
  }, [ticketsRunning, read]);

  const polling = polls(view);
  useEffect(() => {
    if (!polling) return;
    const timer = setInterval(read, POLL_MS);
    return () => clearInterval(timer);
  }, [polling, read]);

  async function act(
    call: () => Promise<{ data?: DevView; error?: unknown }>,
  ): Promise<boolean> {
    setBusy(true);
    setError("");
    try {
      const { data, error } = await call();
      if (data) setView(data);
      else {
        setError(errorDetail(error));
        await read(); // the page may be old: the reasons follow the store
      }
      return !!data;
    } catch (e) {
      setError(String(e));
      return false;
    } finally {
      setBusy(false);
    }
  }

  const path = { params: { path: { document_id: tddId } } };
  return {
    view,
    read,
    start: (wave: number) =>
      act(() =>
        createApi().POST("/documents/{document_id}/development/start", {
          ...path,
          body: { wave },
        }),
      ),
    pause: (paused: boolean) =>
      act(() =>
        paused
          ? createApi().POST(
              "/documents/{document_id}/development/resume",
              path,
            )
          : createApi().POST(
              "/documents/{document_id}/development/pause",
              path,
            ),
      ),
    again: (runId: string) =>
      act(() =>
        createApi().POST(
          "/documents/{document_id}/development/runs/{run_id}/again",
          { params: { path: { document_id: tddId, run_id: runId } } },
        ),
      ),
  };
}

/** The "Start wave N" question, in the page: the count of each tier, what an agent can do,
 * then the act and Cancel. Escape cancels. */
export function StartConfirm({
  view,
  queue,
  busy,
  onStart,
  onCancel,
}: {
  view: DevView;
  queue: Queue;
  busy: boolean;
  onStart: () => void;
  onCancel: () => void;
}) {
  const { title, lead } = startLines(view, queue);
  const heading = useRef<HTMLHeadingElement>(null);
  const id = useId();
  useEffect(() => heading.current?.focus(), []);
  return (
    <section
      className="queue-box"
      aria-labelledby={id}
      onKeyDown={(e) => {
        if (e.key === "Escape") onCancel();
      }}
    >
      <h3 id={id} ref={heading} tabIndex={-1}>
        {title}
      </h3>
      <p>{lead}</p>
      <p>An agent writes code in its own clone and commits. It cannot push.</p>
      <button type="button" disabled={busy} onClick={onStart}>
        Start wave {view.start.wave}
      </button>
      <button type="button" onClick={onCancel}>
        Cancel
      </button>
    </section>
  );
}

/** A work order's Development cell: the state tag, the line under it (the design gap's
 * as a link to its item), and "Start again" with its reason when it is off. */
export function DevCell({
  row,
  busy,
  onAgain,
}: {
  row: Row | undefined;
  busy: boolean;
  onAgain: (r: Row) => void;
}) {
  const tagWhy = useId();
  const againWhy = useId();
  if (!row) return null;
  const { tag, again } = row;
  // an integration work order that is not built is hatched, as a part Meridian lacks
  const kind =
    row.component === "integration" && row.run_id === null ? "nb" : tag.kind;
  const gap = gapHref(row);
  // an open design gap is the reason of both: the line under the tag says it once
  const same = !!again?.why && again.why === tag.why;
  return (
    <>
      <span className={`tag ${kind}`}>{tag.text}</span>
      {tag.why && (
        <span id={tagWhy} className="why">
          {gap ? <Link href={gap}>{tag.why}</Link> : tag.why}
        </span>
      )}
      {again && (
        <>
          <button
            type="button"
            className="small"
            disabled={busy || !again.on}
            aria-describedby={
              again.why ? (same ? tagWhy : againWhy) : undefined
            }
            onClick={() => onAgain(row)}
          >
            Start again<span className="sr-only"> {row.work_order}</span>
          </button>
          {again.why && !same && (
            <span id={againWhy} className="why">
              {again.why}.
            </span>
          )}
        </>
      )}
    </>
  );
}
