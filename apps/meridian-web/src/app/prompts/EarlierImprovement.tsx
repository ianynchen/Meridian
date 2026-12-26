import { useState } from "react";
import { type Improvement, outcomeText } from "../../lib/improvement";
import { reviewedAt } from "../../lib/systemReview";
import { ImprovementView } from "./ImprovementView";

/** An older improvement, folded; its parts are made only when it is open. */
export function EarlierImprovement({ one }: { one: Improvement }) {
  const [open, setOpen] = useState(false);
  return (
    <details onToggle={(e) => setOpen(e.currentTarget.open)}>
      <summary>
        {reviewedAt(one.started_at)}{" "}
        <span className="sys-meta">
          {outcomeText(one)}
          {one.decision === "approved" && ` Approved: version ${one.version}.`}
          {one.decision === "refused" && " Refused."}
        </span>
      </summary>
      {open && <ImprovementView one={one} />}
    </details>
  );
}
