"use client";

import Link from "next/link";
import { useParams } from "next/navigation";
import { useEffect, useId, useRef, useState } from "react";
import {
  statusLine as devLine,
  showDevColumn,
  tierOff,
} from "@/lib/development";
import type { components } from "@/lib/generated/api";
import { createApi, errorDetail } from "@/lib/generated/client";
import { readinessLine } from "@/lib/systemReview";
import {
  showTicketColumn,
  statusLine,
  type TicketCell,
  ticketCell,
  confirmLines as ticketLines,
  ticketsOff,
} from "@/lib/tickets";
import { workOrderHref } from "@/lib/workOrder";
import {
  builtLine,
  builtStatus,
  confirmLines,
  tierNote,
  waitingLines,
  waveHeader,
  woRange,
} from "@/lib/workQueue";
import {
  DevCell,
  type DevView,
  StartConfirm,
  useDevelopment,
} from "./Development";
import { pressId, StartChecks } from "./StartChecks";

type ComponentsOut = components["schemas"]["ComponentsOut"];
type Queue = components["schemas"]["QueueOut"];
type Entry = components["schemas"]["QueueEntryOut"];
type Preview = components["schemas"]["QueuePreviewOut"];
type Tickets = components["schemas"]["TicketsOut"];
type Direction = "earlier" | "later";
type Tier = components["schemas"]["TierIn"]["tier"];
type DevRow = components["schemas"]["DevelopmentRunOut"];

const POLL_MS = 3000;
const TIERS: Tier[] = ["small", "standard", "complex"];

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

/** The tier of a work order as a choice, then the plan's reason or "set by you"; off with
 * its reason once a run started. */
function TierLine({
  entry,
  tier,
  off,
  busy,
  onTier,
}: {
  entry: Entry;
  tier: Tier;
  off: string | null;
  busy: boolean;
  onTier: (e: Entry, t: Tier) => Promise<void>;
}) {
  const offId = useId();
  // the owner's choice while its request runs, so the control does not jump back
  const [picked, setPicked] = useState<Tier | null>(null);
  const select = useRef<HTMLSelectElement>(null);
  const note = tierNote(entry);

  async function onPick(next: Tier) {
    setPicked(next);
    await onTier(entry, next);
    setPicked(null);
    // a disabled control loses the focus: give it back, if the owner did not go elsewhere
    setTimeout(() => {
      if (document.activeElement === document.body) select.current?.focus();
    });
  }

  return (
    <div className="tier">
      <select
        ref={select}
        aria-label={`Tier of ${entry.work_order}`}
        value={picked ?? tier}
        disabled={busy || !!off}
        aria-describedby={off ? offId : undefined}
        onChange={(ev) => onPick(ev.target.value as Tier)}
      >
        {TIERS.map((t) => (
          <option key={t}>{t}</option>
        ))}
      </select>
      {off ? (
        <span id={offId} className="why">
          {off}.
        </span>
      ) : (
        note && (
          <span className={entry.tier_set ? "tag moved" : "why"}>{note}</span>
        )
      )}
    </div>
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

/** The tickets question, in the page: the count at each target and the skipped work orders. */
function TicketsConfirm({
  tickets,
  busy,
  onMake,
  onCancel,
}: {
  tickets: Tickets;
  busy: boolean;
  onMake: () => void;
  onCancel: () => void;
}) {
  const { title, lead, targets, skipped } = ticketLines(tickets);
  const heading = useRef<HTMLHeadingElement>(null);
  const id = useId();
  useEffect(() => heading.current?.focus(), []);
  return (
    <section className="queue-box" aria-labelledby={id}>
      <h3 id={id} ref={heading} tabIndex={-1}>
        {title}
      </h3>
      <p>{lead}</p>
      {targets.length > 0 && (
        <ul>
          {targets.map((t) => (
            <li key={t}>{t}</li>
          ))}
        </ul>
      )}
      {skipped.length > 0 && (
        <>
          <p>
            {skipped.length === 1
              ? "1 work order is skipped:"
              : `${skipped.length} work orders are skipped:`}
          </p>
          <ul>
            {skipped.map((s) => (
              <li key={`${s.id} ${s.name}`}>
                {s.name} <span className="id">{s.id}</span>: {s.reason}
              </li>
            ))}
          </ul>
        </>
      )}
      <p className="muted">
        Waiting work orders get their tickets when they enter a wave.
      </p>
      <button type="button" disabled={busy} onClick={onMake}>
        Make tickets
      </button>
      <button type="button" onClick={onCancel}>
        Cancel
      </button>
    </section>
  );
}

/** A work order's ticket: its number as a link, or "failed" with the reason. */
function Ticket({ cell }: { cell: TicketCell }) {
  if (!cell) return null;
  if (cell.kind === "failed")
    return (
      <>
        <span className="tag you">failed</span>
        <span className="why">{cell.reason}</span>
      </>
    );
  return (
    <>
      <a href={cell.url} aria-label={cell.label}>
        {cell.number}
      </a>
      {cell.oldUrl && (
        <span className="why">
          <a href={cell.oldUrl}>old ticket still open</a>
        </span>
      )}
    </>
  );
}

/** The status text with each work-order id of `ids` in the id face. */
function withIds(text: string, ids: string[]) {
  if (ids.length === 0) return text;
  const pattern = new RegExp(
    `(${ids.map((i) => i.replace(/[.*+?^${}()|[\]\\]/g, "\\$&")).join("|")})`,
  );
  return text.split(pattern).map((part, i) =>
    i % 2 ? (
      // biome-ignore lint/suspicious/noArrayIndexKey: the parts of one fixed text
      <span key={i} className="id">
        {part}
      </span>
    ) : (
      part
    ),
  );
}

/** The waves: a header row for each wave, then a row for each of its work orders. */
function Waves({
  tddId,
  queue,
  tickets,
  dev,
  busy,
  onMove,
  onTier,
  onAgain,
}: {
  tddId: string;
  queue: Queue;
  tickets: Tickets | null;
  dev: DevView | null;
  busy: boolean;
  onMove: (e: Entry, d: Direction) => void;
  onTier: (e: Entry, t: Tier) => Promise<void>;
  onAgain: (r: DevRow, pressed: HTMLButtonElement, skipCheck: boolean) => void;
}) {
  const { id: projectId } = useParams<{ id: string }>();
  const column = !!tickets && showTicketColumn(tickets);
  const devColumn = showDevColumn(dev);
  const rowOf = new Map(
    (dev?.runs ?? []).map((r) => [`${r.plan_id} ${r.work_order}`, r]),
  );
  const byOrder = new Map(
    (tickets?.tickets ?? []).map((t) => [`${t.plan_id} ${t.work_order}`, t]),
  );
  const cellOf = (e: Entry) => {
    const t = byOrder.get(`${e.plan_id} ${e.work_order}`);
    return t ? ticketCell(t) : null;
  };
  return (
    <table className="queue-waves">
      <thead>
        <tr>
          <th scope="col">Work order</th>
          <th scope="col">Component</th>
          <th scope="col">Needs</th>
          {column && <th scope="col">Ticket</th>}
          {devColumn && <th scope="col">Development</th>}
          <th scope="col">
            <span className="sr-only">Move</span>
          </th>
        </tr>
      </thead>
      {queue.waves.map((w) => (
        <tbody key={w.wave}>
          <tr className="wave">
            <th scope="rowgroup" colSpan={4 + +column + +devColumn}>
              Wave {w.wave} <span>{waveHeader(w)}</span>
            </th>
          </tr>
          {w.entries.map((e) => (
            <tr key={`${e.component} ${e.work_order}`}>
              <th scope="row">
                {e.title}{" "}
                {rowOf.get(`${e.plan_id} ${e.work_order}`)?.run_id ? (
                  <Link
                    className="id"
                    href={workOrderHref(projectId, tddId, e.work_order)}
                  >
                    {e.work_order}
                  </Link>
                ) : (
                  <span className="id">{e.work_order}</span>
                )}
                {e.moved && (
                  <>
                    {" "}
                    <span className="tag moved">moved by you</span>
                  </>
                )}
                {e.tier && (
                  <TierLine
                    entry={e}
                    tier={e.tier}
                    off={tierOff(dev, e)}
                    busy={busy}
                    onTier={onTier}
                  />
                )}
              </th>
              <td data-label="Component">{e.component_name}</td>
              <td data-label="Needs" className="id">
                {e.needs.length ? woRange(e.needs) : "—"}
              </td>
              {column && (
                <td data-label="Ticket" className="ticket">
                  <Ticket cell={cellOf(e)} />
                </td>
              )}
              {devColumn && (
                <td data-label="Development" className="dev">
                  <DevCell
                    row={rowOf.get(`${e.plan_id} ${e.work_order}`)}
                    busy={busy}
                    onAgain={onAgain}
                  />
                </td>
              )}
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
  // undefined: not read yet; null: no queue
  const [tickets, setTickets] = useState<Tickets | null | "failed">();
  const [askTickets, setAskTickets] = useState(false);
  const build = useRef<HTMLButtonElement>(null);
  const ticketsWhy = useId();
  const make = useRef<HTMLButtonElement>(null);
  const statusLineRef = useRef<HTMLParagraphElement>(null);
  const wasRunning = useRef(false);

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

  /** Take a tickets answer; the status line follows a run while it goes and once after. */
  function takeTickets(view: Tickets) {
    setTickets(view);
    if (view.running || wasRunning.current) setStatus(statusLine(view));
    wasRunning.current = view.running;
  }

  // a failed read while a run goes keeps the last answer: the next read tries again
  function failed() {
    if (!wasRunning.current) setTickets("failed");
  }

  async function readTickets() {
    try {
      const { data, response } = await createApi().GET(
        "/documents/{document_id}/tickets",
        {
          params: { path: { document_id: tddId } },
        },
      );
      if (data) takeTickets(data);
      else if (response.status === 404) setTickets(null);
      else failed();
    } catch {
      failed();
    }
  }

  // biome-ignore lint/correctness/useExhaustiveDependencies: read again only when the id changes
  useEffect(() => {
    readTickets();
  }, [tddId]);

  // The page reads the tickets again every 3 s while a run goes.
  const view = tickets && tickets !== "failed" ? tickets : null;
  const running = view?.running ?? false;
  // biome-ignore lint/correctness/useExhaustiveDependencies: the reads follow the run only
  useEffect(() => {
    if (!running) return;
    const timer = setInterval(readTickets, POLL_MS);
    return () => clearInterval(timer);
  }, [running]);

  const dev = useDevelopment(tddId, running, setBusy, setError);
  const devView = dev.view;
  const [askStart, setAskStart] = useState(false);
  const startButton = useRef<HTMLButtonElement>(null);
  const startWhy = useId();
  // the red start check whose question is open; a check that is no longer red closes it
  const [askSkip, setAskSkip] = useState<string | null>(null);
  const asked =
    devView?.starts.find((s) => s.state === "red" && s.check_id === askSkip)
      ?.check_id ?? null;
  const pauseButton = useRef<HTMLButtonElement>(null);
  const devStatus = useRef<HTMLParagraphElement>(null);

  /** After a press: on `button` while it is there and on, else on the development status
   * line. A ref is read after the render: a button hidden by a question is back by then. */
  function focusAfter(
    button: { current: HTMLButtonElement | null } | null,
    keep = true,
  ) {
    setTimeout(() => {
      const b = button?.current;
      (keep && b && !b.disabled ? b : devStatus.current)?.focus();
    });
  }

  async function act(call: () => Promise<{ data?: Queue; error?: unknown }>) {
    setBusy(true);
    setError("");
    setStatus("");
    try {
      const { data, error: apiError } = await call();
      if (data) {
        setQueue(data);
        dev.read(); // the waves changed: the start and its reason follow
      } else setError(errorDetail(apiError));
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
      readTickets(); // a rebuild changes what can get a ticket
    }
  }

  async function onMakeTickets() {
    setBusy(true);
    setError("");
    let started = false;
    try {
      const { data, error: apiError } = await createApi().POST(
        "/documents/{document_id}/tickets",
        { params: { path: { document_id: tddId } } },
      );
      if (data) {
        started = true;
        wasRunning.current = true; // a run that ended before this reply still gets its line
        takeTickets(data);
      } else {
        setError(errorDetail(apiError));
        await readTickets(); // before the focus moves: a run elsewhere turns the button off
      }
    } catch (e) {
      setError(String(e));
    } finally {
      setBusy(false);
      setAskTickets(false);
      // refused: the focus goes back to the button; started (or the button is off, since a
      // run goes): the status line takes it
      setTimeout(() => {
        const button = make.current;
        (started || !button || button.disabled
          ? statusLineRef.current
          : button
        )?.focus();
      });
    }
  }

  function onCancelTickets() {
    setAskTickets(false);
    setTimeout(() => make.current?.focus());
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

  /** A change of one work order: a move or a tier. */
  async function change(call: Parameters<typeof act>[0]) {
    if (await act(call)) return;
    // refused: the queue may have changed in another tab; the refusal stays shown
    createApi()
      .GET("/documents/{document_id}/queue", {
        params: { path: { document_id: tddId } },
      })
      .then(({ data }) => data && setQueue(data))
      .catch(() => undefined);
  }

  function onMove(e: Entry, direction: Direction) {
    return change(() =>
      createApi().POST("/documents/{document_id}/queue/move", {
        params: { path: { document_id: tddId } },
        body: { work_order: e.work_order, plan_id: e.plan_id, direction },
      }),
    );
  }

  function onTier(e: Entry, tier: Tier) {
    return change(() =>
      createApi().POST("/documents/{document_id}/queue/tier", {
        params: { path: { document_id: tddId } },
        body: { work_order: e.work_order, plan_id: e.plan_id, tier },
      }),
    );
  }

  function onCancel() {
    setPreview(null);
    setTimeout(() => build.current?.focus());
  }

  async function onStart(wave: number) {
    const started = await dev.start(wave);
    setAskStart(false);
    // started: the status line takes the focus; refused: the button, if it is still on
    focusAfter(startButton, !started);
  }

  function onCancelStart() {
    setAskStart(false);
    setTimeout(() => startButton.current?.focus());
  }

  async function onPause(paused: boolean) {
    await dev.pause(paused);
    focusAfter(pauseButton); // the same button, now with the other word
  }

  async function onAgain(
    r: DevRow,
    pressed: HTMLButtonElement,
    skipCheck: boolean,
  ) {
    // started: the button goes; refused: it stays, with the reason
    if (r.run_id)
      focusAfter({ current: pressed }, !(await dev.again(r.run_id, skipCheck)));
  }

  /** A press of a start check, or Cancel (`press` null) of its question: the focus goes to the
   * status line after a press that worked, else back to the button. */
  async function onCheckStart(checkId: string, press: "again" | "skip" | null) {
    const done = press !== null && (await dev.startCheck(checkId, press));
    setAskSkip(null);
    const id = pressId(checkId, press ?? "skip");
    const button = {
      get current() {
        return document.getElementById(id) as HTMLButtonElement | null;
      },
    };
    focusAfter(button, !done);
  }

  if (queue === undefined)
    return <p className="lead">Reading the work queue…</p>;
  if (queue === "failed")
    return <p role="alert">The work queue could not be read.</p>;

  const lines = queue ? waitingLines(queue) : [];
  const waiting = queue
    ? queue.waiting.reduce((n, g) => n + g.work_orders.length, 0)
    : 0;
  const boxOpen = !!preview || askTickets || askStart || asked !== null;
  const startAt = devView?.start;
  const offReason = ticketsOff(view, !!queue, tickets === "failed");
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
      {preview && (
        <Confirm
          preview={preview}
          busy={busy}
          onBuild={onBuild}
          onCancel={onCancel}
        />
      )}
      {/* one box at a time: while a question is open, both openers are off */}
      <div className="tk-line">
        {!preview && (
          <button
            type="button"
            ref={build}
            disabled={busy || boxOpen || running}
            aria-describedby={running ? ticketsWhy : undefined}
            onClick={onAsk}
          >
            {queue ? "Rebuild the work queue" : "Build the work queue"}
          </button>
        )}
        {!askTickets && (
          <>
            <button
              type="button"
              ref={make}
              disabled={busy || boxOpen || !view || !!offReason}
              aria-describedby={offReason ? ticketsWhy : undefined}
              onClick={() => setAskTickets(true)}
            >
              Make tickets
            </button>
            {/* while a run goes the status line says it: the reason is for screen readers */}
            {offReason && (
              <p id={ticketsWhy} className={running ? "sr-only" : undefined}>
                {offReason}.
              </p>
            )}
          </>
        )}
        {startAt && !askStart && (
          <>
            {startAt.wave !== null && (
              <button
                type="button"
                ref={startButton}
                disabled={busy || boxOpen || !startAt.on}
                aria-describedby={startAt.why ? startWhy : undefined}
                onClick={() => {
                  setAskStart(true);
                  dev.read(); // the needed projects can be complete now
                }}
              >
                Start wave {startAt.wave}
              </button>
            )}
            {startAt.why && <p id={startWhy}>{startAt.why}.</p>}
          </>
        )}
        {devView && devView.started_from !== null && (
          <button
            type="button"
            ref={pauseButton}
            disabled={busy || boxOpen}
            onClick={() => onPause(devView.paused)}
          >
            {devView.paused ? "Resume development" : "Pause development"}
          </button>
        )}
      </div>
      {askStart && devView && queue && devView.start.wave !== null && (
        <StartConfirm
          view={devView}
          queue={queue}
          busy={busy}
          onStart={() => onStart(devView.start.wave as number)}
          onCancel={onCancelStart}
        />
      )}
      {askTickets && view && (
        <TicketsConfirm
          tickets={view}
          busy={busy}
          onMake={onMakeTickets}
          onCancel={onCancelTickets}
        />
      )}
      <StartChecks
        view={devView}
        asked={asked}
        busy={busy}
        off={boxOpen}
        onAgain={(id) => onCheckStart(id, "again")}
        onAsk={setAskSkip}
        onSkip={(id) => onCheckStart(id, "skip")}
        onCancel={() => asked && onCheckStart(asked, null)}
      />
      {/* always there, so a screen reader announces the text put in it */}
      <p role="status" className="tk-status" ref={statusLineRef} tabIndex={-1}>
        {view
          ? withIds(
              status,
              view.tickets.map((t) => t.work_order),
            )
          : status}
      </p>
      {/* always there, so a screen reader announces the slots as they change */}
      <p role="status" className="tk-status" ref={devStatus} tabIndex={-1}>
        {devView ? devLine(devView) : ""}
      </p>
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
                of one wave can run at the same time. The tier sets the model
                that starts a work order.
              </p>
              <Waves
                tddId={tddId}
                queue={queue}
                tickets={view}
                dev={devView}
                busy={busy}
                onMove={onMove}
                onTier={onTier}
                onAgain={onAgain}
              />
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
