import type { components } from "@/lib/generated/api";

type Proposal = components["schemas"]["ProposalOut"];

/** One proposed domain: its name and definition, why no registered domain fits, the
 * decisions it is proposed for, and the two ways to answer. */
export function ProposalItem({
  p,
  busy,
  onApprove,
  onUse,
}: {
  p: Proposal;
  busy: boolean;
  onApprove: (from: HTMLElement) => void;
  onUse: (from: HTMLElement) => void;
}) {
  return (
    <li>
      <div>
        <code>{p.name}</code>
      </div>
      <p>{p.definition}</p>
      <p className="sys-meta">Why no registered domain fits: {p.reason}</p>
      <p className="sys-meta">Proposed for</p>
      <ul>
        {p.decisions.map((d) => (
          <li key={d.decision_id}>
            {d.outcome} <span className="sys-meta">{d.document}</span>
          </li>
        ))}
      </ul>
      <div className="acts">
        <button
          type="button"
          disabled={busy}
          onClick={(e) => onApprove(e.currentTarget)}
        >
          Approve<span className="sr-only"> {p.name}</span>
        </button>{" "}
        <button
          type="button"
          disabled={busy}
          onClick={(e) => onUse(e.currentTarget)}
        >
          Use an existing domain<span className="sr-only"> for {p.name}</span>
        </button>
      </div>
    </li>
  );
}
