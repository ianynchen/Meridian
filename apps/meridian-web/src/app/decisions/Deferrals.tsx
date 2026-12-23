"use client";

import Link from "next/link";
import { useEffect, useRef, useState } from "react";
import type { components } from "@/lib/generated/api";
import { createApi, errorDetail } from "../../lib/generated/client";
import { shortDay } from "../../lib/systems";
import { workOrderHref } from "../../lib/workOrder";

type Deferral = components["schemas"]["DeferralOut"];

/** A row for each exception. `closing` is the id of the one that is closed now, or "". */
export function DeferralTable({
  rows,
  closing,
  onClose,
}: {
  rows: Deferral[];
  closing: string;
  onClose: (id: string) => void;
}) {
  return (
    <table className="queue-waves deferrals">
      <thead>
        <tr>
          <th scope="col">Module</th>
          <th scope="col">Where</th>
          <th scope="col">Your reason</th>
          <th scope="col">Deferred</th>
          <th scope="col">
            <span className="sr-only">Action</span>
          </th>
        </tr>
      </thead>
      <tbody>
        {rows.map((r) => {
          const place = `${r.path}:${r.line}`;
          return (
            <tr key={r.id}>
              <th scope="row">{r.module?.name ?? "not in a module"}</th>
              <td data-label="Where">
                <code>{place}</code>
                <span className="sys-meta">
                  found in the review of{" "}
                  {/* The page of a project opens with the id of each document in it. */}
                  <Link href={workOrderHref(r.tdd_id, r.tdd_id, r.work_order)}>
                    {r.title}
                  </Link>{" "}
                  <span className="id">{r.work_order}</span>
                </span>
              </td>
              <td data-label="Your reason">{r.reason}</td>
              <td data-label="Deferred">{shortDay(r.deferred_at)}</td>
              <td className="moves">
                <button
                  type="button"
                  aria-disabled={closing !== "" || undefined}
                  onClick={() => closing === "" && onClose(r.id)}
                >
                  Close
                  <span className="sr-only"> the exception at {place}</span>
                </button>
              </td>
            </tr>
          );
        })}
      </tbody>
    </table>
  );
}

/** The section "Code that does not obey it": the open exceptions of a decision; nothing at all
 * when it has none. It reads and closes them itself, so the form of the page keeps its state. */
export function Deferrals({ decisionId }: { decisionId: string }) {
  const [rows, setRows] = useState<Deferral[]>([]);
  const [readError, setReadError] = useState(false);
  const [closing, setClosing] = useState("");
  const [closed, setClosed] = useState<Deferral | null>(null);
  const [error, setError] = useState("");
  const note = useRef<HTMLParagraphElement>(null);

  useEffect(() => {
    let live = true;
    createApi()
      .GET("/decisions/{decision_id}/deferrals", {
        params: { path: { decision_id: decisionId } },
      })
      .then(({ data }) => {
        if (!live) return;
        if (data) setRows(data);
        else setReadError(true);
      })
      .catch(() => live && setReadError(true));
    return () => {
      live = false;
    };
  }, [decisionId]);

  // The button goes away with its row: the focus goes to the line that says what was closed.
  useEffect(() => {
    if (closed) note.current?.focus();
  }, [closed]);

  async function close(id: string) {
    const row = rows.find((r) => r.id === id);
    if (!row) return;
    setClosing(id);
    setError("");
    try {
      const { error: e } = await createApi().POST(
        "/deferrals/{deferral_id}/close",
        { params: { path: { deferral_id: id } } },
      );
      if (e) setError(errorDetail(e));
      else {
        setRows((now) => now.filter((r) => r.id !== id));
        setClosed(row);
      }
    } catch (e) {
      setError(String(e));
    }
    setClosing("");
  }

  if (rows.length === 0 && !closed && !readError) return null;
  return (
    <section>
      <h2>Code that does not obey it</h2>
      {rows.length > 0 && (
        <>
          <p className="lead">
            A review found the difference and you deferred it. A later review of
            the same repository does not report it again.
          </p>
          <DeferralTable rows={rows} closing={closing} onClose={close} />
        </>
      )}
      {readError && (
        <p role="alert">The exceptions could not be read. Reload the page.</p>
      )}
      {error && <p role="alert">{error}</p>}
      {closed && (
        <p className="status-line" ref={note} tabIndex={-1}>
          Closed:{" "}
          <code>
            {closed.path}:{closed.line}
          </code>
          . The next check that touches this code reports it.
        </p>
      )}
    </section>
  );
}
