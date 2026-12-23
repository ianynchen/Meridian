"use client";

import Link from "next/link";
import { useEffect, useId, useRef, useState } from "react";
import {
  actsOff,
  type Decisions as DecisionsView,
  leadLine,
  othersLine,
  RESULT,
} from "@/lib/decisionResults";
import { createApi } from "@/lib/generated/client";
import {
  type DecisionPress,
  decisionPress,
  press,
  type WorkOrder,
} from "@/lib/workOrder";
import { DecisionFinding } from "./DecisionFinding";
import { useNextFocus } from "./useNextFocus";
import { WordsForm } from "./WordsForm";

const DEFER = {
  opener: "Defer with a reason",
  label: "Reason",
  hint: "The code stays as it is. The page of the decision shows this, and a later review of this repository does not report it again, until you close it.",
  submit: "Defer",
  going: "Deferring…",
};
const GONE = "The finding of the open form is closed now.";

type Props = {
  v: WorkOrder;
  tddId: string;
  /** Takes the answer of a press. */
  onView: (v: WorkOrder) => void;
  /** Reads the page after a refusal. */
  reread: () => Promise<void>;
  /** Another panel of the page is open. */
  locked: boolean;
  /** Tells the page that a form is open here or a press runs. */
  onBusy: (busy: boolean) => void;
};

/** The section "Decisions": the change against the promoted decisions, and the person's acts on
 * what is left; nothing at all when no check ran. */
export function Decisions(props: Props) {
  const d = props.v.decisions;
  return d && <Section {...props} d={d} />;
}

function Section({
  v,
  tddId,
  onView,
  reread,
  locked,
  onBusy,
  d,
}: Props & { d: DecisionsView }) {
  // the finding whose form is open: a read of the page keeps the form and its text
  const [open, setOpen] = useState<string | null>(null);
  const [text, setText] = useState("");
  const [going, setGoing] = useState<DecisionPress | null>(null);
  // `at`: the finding that the refused press was for, null for Check again
  const [error, setError] = useState<{ at: string | null; text: string }>();
  const heading = useRef<HTMLHeadingElement>(null);
  const opener = useRef<HTMLButtonElement | null>(null);
  const next = useNextFocus();
  const why = useId();

  const has = (id: string | null) => d.findings.some((f) => f.id === id);
  const gone = open !== null && !has(open);
  useEffect(() => {
    if (!gone) return;
    next.current = [heading.current];
    setOpen(null);
    setError({ at: null, text: GONE });
  }, [gone, next]);

  const busy = going !== null || open !== null;
  useEffect(() => {
    onBusy(busy);
    return () => onBusy(false);
  }, [busy, onBusy]);
  const off = busy || locked;

  function show(id: string, from: HTMLButtonElement) {
    opener.current = from;
    setText("");
    setError(undefined);
    setOpen(id);
  }
  function cancel() {
    next.current = [opener.current, heading.current];
    setOpen(null);
    setError(undefined);
  }
  async function send(p: DecisionPress, from: HTMLElement) {
    setGoing(p);
    setError(undefined);
    const r = await press(
      () => decisionPress(createApi(), tddId, v.work_order, p),
      text,
    );
    if (!r.view) await reread(); // the page may be old: the buttons follow the store
    next.current = [from, heading.current];
    if (r.view) {
      onView(r.view);
      setOpen(null);
      setError(undefined); // a read during the press can have set GONE
    } else setError({ at: "finding" in p ? p.finding : null, text: r.error });
    setText(r.text);
    setGoing(null);
  }

  const alert = error && <p role="alert">{error.text}</p>;
  const lead = leadLine(d);
  const others = othersLine(d);
  return (
    <section>
      <h2 ref={heading} tabIndex={-1}>
        Decisions
      </h2>
      {lead && <p className="lead">{lead}</p>}
      {d.failed !== null && (
        <>
          <p>{d.failed}</p>
          <div className="wo-acts">
            <button
              type="button"
              disabled={off || !d.check_again.on}
              aria-describedby={d.check_again.why ? why : undefined}
              onClick={(e) => send({ act: "check" }, e.currentTarget)}
            >
              {going?.act === "check" ? "Asking for a check…" : "Check again"}
            </button>
            {d.check_again.why && (
              <span className="sys-meta" id={why}>
                {d.check_again.why}
              </span>
            )}
          </div>
        </>
      )}
      {error && !has(error.at) && alert}
      {d.findings.length > 0 && (
        <ul className="wo-findings wo-decisions">
          {d.findings.map((f) => (
            <DecisionFinding
              key={f.id}
              f={f}
              why={actsOff(d.acts, f)}
              off={off}
              sending={going?.act === "send_back" && going.finding === f.id}
              onSendBack={(from) =>
                send({ act: "send_back", finding: f.id }, from)
              }
              onDefer={(from) => show(f.id, from)}
            >
              {open === f.id ? (
                <WordsForm
                  {...DEFER}
                  text={text}
                  busy={going !== null}
                  onText={setText}
                  onSend={(from) =>
                    send({ act: "defer", finding: f.id, reason: text }, from)
                  }
                  onCancel={cancel}
                >
                  {alert}
                </WordsForm>
              ) : (
                error?.at === f.id && alert
              )}
            </DecisionFinding>
          ))}
        </ul>
      )}
      {d.results.length > 0 && (
        <table className="queue-waves">
          <thead>
            <tr>
              <th scope="col">Decision</th>
              <th scope="col">Applies to</th>
              <th scope="col">Result</th>
            </tr>
          </thead>
          <tbody>
            {d.results.map((r) => (
              <tr key={r.decision_id}>
                <th scope="row">
                  <Link href={`/decisions/${r.decision_id}`}>{r.outcome}</Link>
                </th>
                <td data-label="Applies to">
                  {r.applies.map((a) => a.name).join(", ")}
                </td>
                <td data-label="Result">
                  <span className={`tag ${RESULT[r.result].kind}`}>
                    {RESULT[r.result].text}
                  </span>
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      )}
      {others && <p className="sys-meta wo-others">{others}</p>}
    </section>
  );
}
