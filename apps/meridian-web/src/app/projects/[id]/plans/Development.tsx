"use client";

import Link from "next/link";
import { useCallback, useEffect, useId, useRef, useState } from "react";
import {
  codingLine,
  gapHref,
  polls,
  prHref,
  startLines,
} from "@/lib/development";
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
  // each read and press takes a number; only the newest sets the view, so a poll asked
  // before a press cannot undo it when it answers after it
  const asked = useRef(0);

  // a failed read keeps the last view: the next read tries again
  const read = useCallback(async () => {
    const n = ++asked.current;
    try {
      const { data, response } = await createApi().GET(
        "/documents/{document_id}/development",
        { params: { path: { document_id: tddId } } },
      );
      if (n !== asked.current) return;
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
    const n = ++asked.current;
    try {
      const { data, error } = await call();
      if (data) {
        // a poll that started during the press is newer: read again, so the newest read is after it
        if (n === asked.current) setView(data);
        else await read();
      } else {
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
    again: (runId: string, skipCheck: boolean) =>
      act(() =>
        createApi().POST(
          "/documents/{document_id}/development/runs/{run_id}/again",
          {
            params: { path: { document_id: tddId, run_id: runId } },
            body: { skip_check: skipCheck },
          },
        ),
      ),
    startCheck: (checkId: string, press: "again" | "skip") =>
      act(() =>
        createApi().POST(
          `/documents/{document_id}/development/start-checks/{check_id}/${press}`,
          { params: { path: { document_id: tddId, check_id: checkId } } },
        ),
      ),
  };
}

/** The "Start wave N" question, in the page: the count of each tier, a warning for each project
 * that this one needs and that is not complete, what an agent can do,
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
      {view.needs.map((n) => (
        <p key={n.id} className="warnline">
          <Link href={`/projects/${n.id}`}>{n.title}</Link> {n.text}
        </p>
      ))}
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
 * as a link to its item), and "Start again" with its reason when it is off. A run that stopped on
 * the check command also has "Start without the check", on and off with "Start again". */
export function DevCell({
  row,
  busy,
  onAgain,
}: {
  row: Row | undefined;
  busy: boolean;
  onAgain: (r: Row, pressed: HTMLButtonElement, skipCheck: boolean) => void;
}) {
  const tagWhy = useId();
  const againWhy = useId();
  if (!row) return null;
  const { tag, again } = row;
  // an integration work order that is not built is hatched, as a part Meridian lacks
  const kind =
    row.component === "integration" && row.run_id === null ? "nb" : tag.kind;
  const gap = gapHref(row);
  const pr = prHref(row);
  const line = codingLine(row, Date.now()); // the minutes at the time of the read
  // an open design gap is the reason of both: the line under the tag says it once
  const same = !!again?.why && again.why === tag.why;
  const start = (text: string, skipCheck: boolean) => (
    <button
      type="button"
      className="small"
      disabled={busy || !again?.on}
      aria-describedby={again?.why ? (same ? tagWhy : againWhy) : undefined}
      onClick={(e) => onAgain(row, e.currentTarget, skipCheck)}
    >
      {text}
      <span className="sr-only"> {row.work_order}</span>
    </button>
  );
  return (
    <>
      <span className={`tag ${kind}`}>{tag.text}</span>
      {line && (
        <span id={tagWhy} className="why">
          {gap ? (
            <Link href={gap}>{line}</Link>
          ) : pr ? (
            <a href={pr} target="_blank" rel="noreferrer">
              {line}
            </a>
          ) : (
            line
          )}
        </span>
      )}
      {again && (
        <>
          {start("Start again", false)}
          {row.skip_check && start("Start without the check", true)}
          {again.why && !same && (
            <span id={againWhy} className="why">
              {again.why}
            </span>
          )}
        </>
      )}
    </>
  );
}
