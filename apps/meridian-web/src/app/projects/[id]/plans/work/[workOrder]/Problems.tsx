"use client";

import { useEffect, useId, useRef, useState } from "react";
import { createApi } from "@/lib/generated/client";
import {
  type ProblemAct,
  press,
  problemPlace,
  problemPress,
  type WorkOrder,
} from "@/lib/workOrder";
import { Proof, ProvenTag } from "./Proof";
import { useNextFocus } from "./useNextFocus";

type Problem = WorkOrder["problems"][number];

const SEEN: Record<string, string> = {
  coder: "the coding agent",
  reviewer: "the reviewer",
  gate: "the checks",
};
const and = new Intl.ListFormat("en-GB");
/** "the coding agent and the reviewer": a source is a kind, or a kind and its part after a colon. */
function seenBy(sources: string[]): string {
  const names = sources.map((s) => SEEN[s.split(":", 1)[0]] ?? s);
  return and.format(new Set(names));
}

/** One problem: its place, text, effect and sources, then its ticket or its buttons. It holds no
 * state. `offId`: the id of the reason that no ticket can be made; `off`: a press runs or another
 * panel is open; `going`: the press that runs on this problem; `error`: of its last press. */
export function ProblemRow({
  p,
  offId,
  off,
  going,
  error,
  onPress,
}: {
  p: Problem;
  offId: string | undefined;
  off: boolean;
  going: ProblemAct | null;
  error: string | null;
  onPress: (act: ProblemAct, from: HTMLButtonElement) => void;
}) {
  const place = problemPlace(p);
  // the buttons have the same names in each row
  const about = <span className="sr-only"> for {place ?? p.scenario}</span>;
  return (
    <li className="wo-finding">
      {place && <p className="wo-where">{place}</p>}
      <p>{p.scenario}</p>
      {p.why.trim() && <p>{p.why}</p>}
      <p className="sys-meta">
        Seen by {seenBy(p.sources)} <ProvenTag f={p} />
      </p>
      <Proof f={p} />
      {!going && p.state !== "ticket" && error && <p role="alert">{error}</p>}
      {p.state === "ticket" ? (
        <p>
          Ticket{" "}
          <a href={p.ticket_url ?? undefined} target="_blank" rel="noreferrer">
            {p.ticket_number}
          </a>
        </p>
      ) : (
        <div className="wo-acts">
          <button
            type="button"
            disabled={off || offId !== undefined}
            aria-describedby={offId}
            onClick={(e) => onPress("ticket", e.currentTarget)}
          >
            {going === "ticket" ? "Making the ticket…" : "Make ticket"}
            {about}
          </button>
          {p.state === "open" && (
            <button
              type="button"
              disabled={off}
              onClick={(e) => onPress("drop", e.currentTarget)}
            >
              {going === "drop" ? "Dropping…" : "Drop"}
              {about}
            </button>
          )}
        </div>
      )}
    </li>
  );
}

/** The section "Problems outside this task": what the agents and the checks saw in code that the
 * change does not touch, and the owner's two presses; nothing at all when there is none. */
export function Problems({
  v,
  tddId,
  onView,
  reread,
  locked,
  onBusy,
}: {
  v: WorkOrder;
  tddId: string;
  /** Takes the answer of a press. */
  onView: (v: WorkOrder) => void;
  /** Reads the page after a refusal. */
  reread: () => Promise<void>;
  /** Another panel of the page is open. */
  locked: boolean;
  /** Tells the page that a press runs. */
  onBusy: (busy: boolean) => void;
}) {
  const [going, setGoing] = useState<{ act: ProblemAct; id: string } | null>(
    null,
  );
  // a press that the API refused; the page itself has the error of the tracker
  const [refused, setRefused] = useState<{ id: string; text: string }>();
  const heading = useRef<HTMLHeadingElement>(null);
  const next = useNextFocus();
  const why = useId();

  const busy = going !== null;
  useEffect(() => onBusy(busy), [busy, onBusy]);

  async function send(act: ProblemAct, id: string, from: HTMLElement) {
    setGoing({ act, id });
    setRefused(undefined);
    const r = await press(
      () => problemPress(createApi(), tddId, v.work_order, act, id),
      "",
    );
    if (!r.view) await reread(); // the page may be old: the buttons follow the store
    next.current = [from, heading.current];
    if (r.view) onView(r.view);
    else setRefused({ id, text: r.error });
    setGoing(null);
  }

  const { problems } = v;
  // after a refusal the problem can be gone: its error is then below the title
  const lost = refused && !problems.some((p) => p.id === refused.id);
  // while a press goes, the title stays: it can take the focus
  if (problems.length === 0 && !lost && !going) return null;
  const dropped = problems.filter((p) => p.state === "dropped");
  const shown = problems.filter((p) => p.state !== "dropped");
  const reason = problems.some((p) => p.state !== "ticket") && v.ticket_off;
  const row = (p: Problem) => (
    <ProblemRow
      key={p.id}
      p={p}
      offId={reason ? why : undefined}
      off={busy || locked}
      going={going?.id === p.id ? going.act : null}
      error={refused?.id === p.id ? refused.text : p.error}
      onPress={(act, from) => send(act, p.id, from)}
    />
  );
  return (
    <section className="wo-problems">
      <h2 ref={heading} tabIndex={-1}>
        {`Problems outside this task (${problems.filter((p) => p.state === "open").length})`}
      </h2>
      {lost && <p role="alert">{refused.text}</p>}
      {shown.length > 0 && <ul className="wo-findings">{shown.map(row)}</ul>}
      {dropped.length > 0 && (
        <details>
          <summary>Dropped ({dropped.length})</summary>
          <ul className="wo-findings">{dropped.map(row)}</ul>
        </details>
      )}
      {reason && (
        <p className="sys-meta wo-others" id={why}>
          Make ticket is off: {reason}
        </p>
      )}
    </section>
  );
}
