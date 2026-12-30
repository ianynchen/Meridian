import Link from "next/link";
import type { ReactNode } from "react";
import type { DecisionFinding as Finding } from "@/lib/decisionResults";

/** One difference from a decision: what the code does, what the agent and the reviewer said, and
 * the three acts. It holds no state. `why`: the reason that the acts are off; `off`: another panel
 * is open or a press runs; `children`: the open form or the refusal of the last press. */
export function DecisionFinding({
  f,
  why,
  off,
  sending,
  onSendBack,
  onDefer,
  children,
}: {
  f: Finding;
  why: string | null;
  off: boolean;
  sending: boolean;
  onSendBack: (from: HTMLButtonElement) => void;
  onDefer: (from: HTMLButtonElement) => void;
  children?: ReactNode;
}) {
  const place = f.path && `${f.path}${f.line === null ? "" : `:${f.line}`}`;
  const whyId = `decision-why-${f.id}`;
  const act = {
    disabled: off || why !== null,
    "aria-describedby": why ? whyId : undefined,
  };
  // the acts have the same names in each finding
  const at = place && <span className="sr-only"> at {place}</span>;
  return (
    <li className="wo-finding">
      <h3>The change does not obey a decision</h3>
      <p>
        <Link href={`/decisions/${f.decision_id}`}>{f.outcome}</Link>{" "}
        {f.applies.length > 0 && (
          <span className="sys-meta">
            applies to {f.applies.map((a) => a.name).join(", ")}
          </span>
        )}
      </p>
      {place && <p className="wo-where">{place}</p>}
      <p>{f.scenario}</p>
      {f.handed_over && (
        <p className="wo-refused">Given to the other agent: {f.handed_over}</p>
      )}
      {(f.dispute || f.answer) && (
        <dl className="wo-brief">
          {f.dispute && (
            <>
              <dt>The agent disputes it</dt>
              <dd>{f.dispute}</dd>
            </>
          )}
          {f.answer && (
            <>
              <dt>The reviewer’s answer</dt>
              <dd>{f.answer}</dd>
            </>
          )}
        </dl>
      )}
      {children}
      <div className="wo-acts">
        <button
          type="button"
          {...act}
          onClick={(e) => onSendBack(e.currentTarget)}
        >
          {sending ? "Sending it back…" : "Send back to the coding run"}
          {at}
        </button>
        <Link
          href={`/decisions/${f.decision_id}?change=1`}
          aria-describedby={act["aria-describedby"]}
        >
          Change the decision
          {at}
        </Link>
        <button
          type="button"
          {...act}
          onClick={(e) => onDefer(e.currentTarget)}
        >
          Defer with a reason
          {at}
        </button>
        {why && (
          <span className="sys-meta" id={whyId}>
            {why}
          </span>
        )}
      </div>
    </li>
  );
}
