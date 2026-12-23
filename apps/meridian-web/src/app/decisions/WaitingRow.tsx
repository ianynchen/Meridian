import Link from "next/link";
import type { components } from "@/lib/generated/api";
import { BOTH } from "../../lib/applies";
import { appliesTo } from "../../lib/promotion";

type Waiting = components["schemas"]["WaitingOut"];
type Proposal = NonNullable<Waiting["proposal"]>;

const RELATION: Record<Proposal["relation"], string> = {
  new: "new",
  replaces: "replaces",
  partially_replaces: "partially replaces",
  supplements: "supplements",
};

/** "applies to api, worker · replaces “…”", or "no proposal". */
function proposalLine(p: Waiting["proposal"]): string {
  if (!p) return "no proposal";
  const rel = RELATION[p.relation];
  return `${appliesTo(p.applies, BOTH)} · ${
    p.target ? `${rel} “${p.target.outcome}”` : rel
  }`;
}

/** One decision that waits on a person: its text (the name before the id), a muted line for
 * its document, a muted line for the proposal and one Review button. An open form goes in
 * `children`, under the row. */
export function WaitingRow({
  w,
  busy,
  onReview,
  children,
}: {
  w: Waiting;
  busy: boolean;
  onReview: (from: HTMLElement) => void;
  children?: React.ReactNode;
}) {
  return (
    <li>
      <div className="dec">
        <p className="what">
          {w.outcome} <span className="id">{w.item}</span>
        </p>
        <p className="sys-meta">
          From <Link href={`/documents/${w.document_id}`}>{w.document}</Link>
        </p>
        {!w.waits_for_design && (
          <p className="sys-meta">{proposalLine(w.proposal)}</p>
        )}
        {w.waits_for_design && (
          <p className="sys-meta">
            <strong>Waits for a design.</strong> It gets what it applies to when
            the design of its project is ratified.
          </p>
        )}
        {w.waits_for_design && w.domain_open && (
          <p className="sys-meta">
            Waits for the domain <code>{w.proposed_domain}</code>.{" "}
            <Link href="/decisions/domains">Open Domains</Link>
          </p>
        )}
        {!w.waits_for_design && (
          <div className="acts">
            <button
              type="button"
              disabled={busy}
              onClick={(e) => onReview(e.currentTarget)}
            >
              Review<span className="sr-only"> {w.outcome}</span>
            </button>
          </div>
        )}
      </div>
      {children}
    </li>
  );
}
