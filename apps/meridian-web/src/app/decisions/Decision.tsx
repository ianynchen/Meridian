import Link from "next/link";
import type { ReactNode, RefObject } from "react";
import type { components } from "@/lib/generated/api";
import { shortDay } from "../../lib/systems";
import { Relations, stateTag } from "./Relations";

type D = components["schemas"]["DecisionPageOut"];

/** One decision, read-only: its head, facts, text and relations. `children` is the open
 * form, placed under the facts; `onChange` gets the button that opens the form of the scope,
 * `onRevise` opens the one that changes the decision. */
export function Decision({
  d,
  formOpen,
  ready,
  scopesError,
  onChange,
  canRevise,
  domainsError,
  onRevise,
  reviseButton,
  children,
}: {
  d: D;
  formOpen: boolean;
  /** The scopes are read: the button may open the form. */
  ready: boolean;
  /** The read of the scopes failed: the button stays off, and the page says why. */
  scopesError: boolean;
  onChange: (from: HTMLElement) => void;
  /** The scopes and the domains are read: the button may open the form. */
  canRevise: boolean;
  /** The read of the domains failed: the button stays off, and the page says why. */
  domainsError: boolean;
  onRevise: () => void;
  /** A link can open the form too, so the page keeps the button that takes the focus back. */
  reviseButton: RefObject<HTMLButtonElement | null>;
  children: ReactNode;
}) {
  const promoted =
    d.in_force || d.state === "replaced" || d.state === "discarded";
  return (
    <>
      <div className="head">
        <h1>{d.outcome}</h1>
        <div className="act">
          <span className={stateTag(d.state)}>{d.state}</span>
        </div>
      </div>
      <div className="facts">
        <span>
          <strong>Applies to</strong>{" "}
          {d.applies.length
            ? d.applies.map((a) => a.name).join(", ")
            : "not pinned"}
        </span>
        <span>
          <strong>Domain</strong> {d.domain}
        </span>
        {promoted && <span>Promoted {shortDay(d.recorded_at)}</span>}
        {d.discarded && <span>Discarded {shortDay(d.discarded.at)}</span>}
        {d.in_force && (
          <span>
            <button
              type="button"
              className="small"
              disabled={formOpen || !ready}
              onClick={(e) => onChange(e.currentTarget)}
            >
              Change what it applies to
            </button>
            <button
              type="button"
              className="small"
              ref={reviseButton}
              disabled={formOpen || !canRevise}
              onClick={onRevise}
            >
              Change this decision
            </button>
            {scopesError && (
              <span role="alert">
                {" "}
                The systems and modules could not be read. Reload the page.
              </span>
            )}
            {domainsError && (
              <span role="alert">
                {" "}
                The domains could not be read. Reload the page.
              </span>
            )}
          </span>
        )}
      </div>
      {children}
      <dl className="fields">
        <div>
          <dt>Context</dt>
          <dd>{d.scenario}</dd>
        </div>
        <div>
          <dt>Decision</dt>
          <dd>{d.outcome}</dd>
        </div>
        <div>
          <dt>Reasoning</dt>
          <dd>{d.reasoning}</dd>
        </div>
        {d.discarded && (
          <div>
            <dt>Reason for the discard</dt>
            <dd>{d.discarded.reason}</dd>
          </div>
        )}
        {d.options.length > 0 && (
          <div>
            <dt>Options not chosen</dt>
            <dd>
              {d.options.map((o) => (
                <p key={o.option}>{`${o.option}: ${o.why_not}`}</p>
              ))}
            </dd>
          </div>
        )}
        {d.document_id && (
          <div>
            <dt>From</dt>
            <dd>
              <Link href={`/documents/${d.document_id}`}>{d.document}</Link>{" "}
              <span className="sys-meta">{d.item}</span>
            </dd>
          </div>
        )}
      </dl>
      <Relations relations={d.relations} />
    </>
  );
}
