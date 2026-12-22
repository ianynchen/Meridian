import Link from "next/link";
import type { Row } from "../../lib/unpinned";
import { hasProposal, proposalLine } from "../../lib/unpinned";

/** One decision that names no system or module: its text, its source, the proposal, and the
 * buttons of its kind (Approve and Change with a proposal that names something; Choose
 * without) and Discard. A form goes in `children`, under the row; a refusal shows at the row. */
export function UnpinnedRow({
  r,
  busy,
  error,
  onApprove,
  onOpen,
  onDiscard,
  children,
}: {
  r: Row;
  busy: boolean;
  error: string;
  onApprove: () => void;
  onOpen: (from: HTMLElement) => void;
  onDiscard: (from: HTMLElement) => void;
  children?: React.ReactNode;
}) {
  const p = hasProposal(r) ? r.proposal : null;
  const waitId = `wait-${r.decision_id}`;
  const name = <span className="sr-only"> {r.outcome}</span>;
  return (
    <li data-decision={r.decision_id}>
      <div className="dec">
        <p className="what">
          <Link href={`/decisions/${r.decision_id}`}>{r.outcome}</Link>{" "}
          <span className="id">{r.source}</span>
        </p>
        {r.proposal && <p className="sys-meta">{proposalLine(r.proposal)}</p>}
        {p?.domain_open && (
          <p className="sys-meta" id={waitId}>
            Waits for the domain <code>{p.proposed_domain}</code>.{" "}
            <Link href="/decisions/domains">Open Domains</Link>
          </p>
        )}
        {error && <p role="alert">{error}</p>}
        <div className="acts">
          {p ? (
            <>
              <button
                type="button"
                className="small"
                disabled={busy || p.domain_open}
                aria-describedby={p.domain_open ? waitId : undefined}
                onClick={onApprove}
              >
                Approve{name}
              </button>
              <button
                type="button"
                className="small"
                disabled={busy}
                onClick={(e) => onOpen(e.currentTarget)}
              >
                Change{name}
              </button>
            </>
          ) : (
            <button
              type="button"
              className="small"
              disabled={busy}
              onClick={(e) => onOpen(e.currentTarget)}
            >
              Choose{name}
            </button>
          )}
          <button
            type="button"
            className="small"
            disabled={busy}
            onClick={(e) => onDiscard(e.currentTarget)}
          >
            Discard{name}
          </button>
        </div>
      </div>
      {children}
    </li>
  );
}
