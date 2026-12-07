"use client";

import Link from "next/link";
import { useEffect, useId, useRef, useState } from "react";
import type { components } from "@/lib/generated/api";
import { createApi, errorDetail } from "@/lib/generated/client";
import { readinessLine } from "@/lib/systemReview";
import {
  builtLine,
  builtStatus,
  confirmLines,
  waitingLines,
  waveHeader,
  woRange,
} from "@/lib/workQueue";

type ComponentsOut = components["schemas"]["ComponentsOut"];
type Queue = components["schemas"]["QueueOut"];
type Entry = components["schemas"]["QueueEntryOut"];
type Preview = components["schemas"]["QueuePreviewOut"];
type Direction = "earlier" | "later";

/** "Earlier" or "Later": off when the API refuses the move, with its reason as the title
 * and the accessible description. */
function MoveButton({
  entry,
  direction,
  busy,
  onMove,
}: {
  entry: Entry;
  direction: Direction;
  busy: boolean;
  onMove: (e: Entry, d: Direction) => void;
}) {
  const why = entry[direction];
  const id = useId();
  return (
    <>
      <button
        type="button"
        disabled={busy || why !== null}
        title={why ?? undefined}
        aria-describedby={why ? id : undefined}
        onClick={() => onMove(entry, direction)}
      >
        {direction === "earlier" ? "Earlier" : "Later"}
        <span className="sr-only"> {entry.work_order}</span>
      </button>
      {why && (
        <span id={id} className="sr-only">
          {why}
        </span>
      )}
    </>
  );
}

/** The confirmation before a build, in the page: what is not in the queue, and why. */
function Confirm({
  preview,
  busy,
  onBuild,
  onCancel,
}: {
  preview: Preview;
  busy: boolean;
  onBuild: () => void;
  onCancel: () => void;
}) {
  const { lead, groups } = confirmLines(preview);
  const heading = useRef<HTMLHeadingElement>(null);
  const id = useId();
  useEffect(() => heading.current?.focus(), []);
  return (
    <section className="queue-box" aria-labelledby={id}>
      <h3 id={id} ref={heading} tabIndex={-1}>
        Build the work queue now?
      </h3>
      <p>{lead}</p>
      {groups.length > 0 && (
        <>
          <ul>
            {groups.map((g) => (
              <li key={g}>{g}</li>
            ))}
          </ul>
          <p>
            Work orders that need them will show as waiting. Build again when
            their plans are ratified.
          </p>
        </>
      )}
      <button type="button" disabled={busy} onClick={onBuild}>
        Build anyway
      </button>
      <button type="button" onClick={onCancel}>
        Cancel
      </button>
    </section>
  );
}

/** The waves: a header row for each wave, then a row for each of its work orders. */
function Waves({
  queue,
  busy,
  onMove,
}: {
  queue: Queue;
  busy: boolean;
  onMove: (e: Entry, d: Direction) => void;
}) {
  return (
    <table className="queue-waves">
      <thead>
        <tr>
          <th scope="col">Work order</th>
          <th scope="col">Component</th>
          <th scope="col">Needs</th>
          <th scope="col">
            <span className="sr-only">Move</span>
          </th>
        </tr>
      </thead>
      {queue.waves.map((w) => (
        <tbody key={w.wave}>
          <tr className="wave">
            <th scope="rowgroup" colSpan={4}>
              Wave {w.wave} <span>{waveHeader(w)}</span>
            </th>
          </tr>
          {w.entries.map((e) => (
            <tr key={`${e.component} ${e.work_order}`}>
              <th scope="row">
                {e.title} <span className="id">{e.work_order}</span>
                {e.moved && (
                  <>
                    {" "}
                    <span className="tag moved">moved by you</span>
                  </>
                )}
              </th>
              <td data-label="Component">{e.component_name}</td>
              <td data-label="Needs" className="id">
                {e.needs.length ? woRange(e.needs) : "—"}
              </td>
              <td className="moves">
                <MoveButton
                  entry={e}
                  direction="earlier"
                  busy={busy}
                  onMove={onMove}
                />
                <MoveButton
                  entry={e}
                  direction="later"
                  busy={busy}
                  onMove={onMove}
                />
              </td>
            </tr>
          ))}
        </tbody>
      ))}
    </table>
  );
}

/** The work queue of one TDD (spec "The page"): built and moved only by the owner's
 * buttons; the API decides every rule, so a refused move comes with its reason. */
export function WorkQueue({
  tddId,
  data,
}: {
  tddId: string;
  data: ComponentsOut;
}) {
  const [queue, setQueue] = useState<Queue | null | "failed">();
  const [preview, setPreview] = useState<Preview | null>(null);
  const [busy, setBusy] = useState(false);
  const [status, setStatus] = useState("");
  const [error, setError] = useState("");
  const build = useRef<HTMLButtonElement>(null);

  useEffect(() => {
    let live = true;
    createApi()
      .GET("/documents/{document_id}/queue", {
        params: { path: { document_id: tddId } },
      })
      .then(({ data, response }) => {
        if (live) setQueue(data ?? (response.status === 404 ? null : "failed"));
      })
      .catch(() => live && setQueue("failed"));
    return () => {
      live = false;
    };
  }, [tddId]);

  async function act(call: () => Promise<{ data?: Queue; error?: unknown }>) {
    setBusy(true);
    setError("");
    setStatus("");
    try {
      const { data, error: apiError } = await call();
      if (data) setQueue(data);
      else setError(errorDetail(apiError));
      return data;
    } catch (e) {
      setError(String(e));
    } finally {
      setBusy(false);
    }
  }

  async function onBuild() {
    const built = await act(() =>
      createApi().POST("/documents/{document_id}/queue", {
        params: { path: { document_id: tddId } },
      }),
    );
    if (built) {
      setPreview(null);
      setStatus(builtStatus(built.notes));
      setTimeout(() => build.current?.focus());
    }
  }

  /** The confirmation counts what the build will read: the TDD's latest ratified revision. */
  async function onAsk() {
    setBusy(true);
    setError("");
    try {
      const { data, error: apiError } = await createApi().GET(
        "/documents/{document_id}/queue/preview",
        { params: { path: { document_id: tddId } } },
      );
      if (data) setPreview(data);
      else setError(errorDetail(apiError));
    } catch (e) {
      setError(String(e));
    } finally {
      setBusy(false);
    }
  }

  async function onMove(e: Entry, direction: Direction) {
    const moved = await act(() =>
      createApi().POST("/documents/{document_id}/queue/move", {
        params: { path: { document_id: tddId } },
        body: { work_order: e.work_order, plan_id: e.plan_id, direction },
      }),
    );
    if (moved) return;
    // refused: the queue may have changed in another tab; the refusal stays shown
    createApi()
      .GET("/documents/{document_id}/queue", {
        params: { path: { document_id: tddId } },
      })
      .then(({ data }) => data && setQueue(data))
      .catch(() => undefined);
  }

  function onCancel() {
    setPreview(null);
    setTimeout(() => build.current?.focus());
  }

  if (queue === undefined)
    return <p className="lead">Reading the work queue…</p>;
  if (queue === "failed")
    return <p role="alert">The work queue could not be read.</p>;

  const lines = queue ? waitingLines(queue) : [];
  const waiting = queue
    ? queue.waiting.reduce((n, g) => n + g.work_orders.length, 0)
    : 0;
  const notReady = readinessLine(
    data,
    !!queue && (queue.waves.length > 0 || waiting > 0),
  );
  return (
    <div className="work-queue">
      {notReady && (
        <p className="not-ready">
          <Link href={notReady.href}>{notReady.text}</Link>
        </p>
      )}
      <p className="lead">
        {queue
          ? builtLine(queue)
          : "No work queue yet. The queue puts the work orders of the ratified plans in one order. It changes only when you build it again."}
      </p>
      {queue && queue.notices.length > 0 && (
        <p className="queue-box">
          <strong>{queue.notices.join(" ")}</strong> The queue shows the plan as
          it was. Rebuild to take the change.
        </p>
      )}
      {preview ? (
        <Confirm
          preview={preview}
          busy={busy}
          onBuild={onBuild}
          onCancel={onCancel}
        />
      ) : (
        <button type="button" ref={build} disabled={busy} onClick={onAsk}>
          {queue ? "Rebuild the work queue" : "Build the work queue"}
        </button>
      )}
      {/* always there, so a screen reader announces the text put in it */}
      <p role="status">{status}</p>
      {error && <p role="alert">{error}</p>}

      {queue && (
        <>
          <h3>Can start, in waves</h3>
          {queue.waves.length === 0 ? (
            <p className="lead">No work order can start yet.</p>
          ) : (
            <>
              <p className="lead">
                A wave starts when the waves before it are done. The work orders
                of one wave can run at the same time.
              </p>
              <Waves queue={queue} busy={busy} onMove={onMove} />
            </>
          )}
          {lines.length > 0 && (
            <>
              <h3>Waiting ({waiting})</h3>
              <ul className="queue-waiting">
                {lines.map((l) => (
                  <li key={`${l.who} ${l.what}`}>
                    <p>
                      <strong>{l.who}</strong> {l.what}.
                    </p>
                    <p>
                      {l.workOrders}
                      {l.waitsOn && <> → need {l.waitsOn}</>}
                      {l.fixes.map((f) => (
                        <span key={f.id}>
                          {" · "}
                          <Link href={`/documents/${f.id}`}>{f.text}</Link>
                        </span>
                      ))}
                    </p>
                  </li>
                ))}
              </ul>
            </>
          )}
        </>
      )}
    </div>
  );
}
