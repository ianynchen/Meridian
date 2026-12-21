import Link from "next/link";
import type { components } from "@/lib/generated/api";

type Decision = components["schemas"]["DecisionOut"];

/** The acts of a waiting decision: Promote and Decline, or, while its domain is a
 * proposal that nobody has answered, the line that says so and the way to the answer. */
export function DecisionActs({
  decision,
  why,
  blocked,
  blockedWhy,
  onWhy,
  onPromote,
  onDecline,
}: {
  decision: Pick<Decision, "domain_open" | "proposed_domain">;
  why: string;
  blocked: boolean;
  blockedWhy: string | undefined;
  onWhy: (text: string) => void;
  onPromote: () => void;
  onDecline: () => void;
}) {
  if (decision.domain_open)
    return (
      <p>
        Waits for the domain <code>{decision.proposed_domain}</code>.{" "}
        <Link href="/decisions/domains">Open Domains</Link>
      </p>
    );
  return (
    <div>
      <button
        type="button"
        disabled={blocked}
        title={blockedWhy}
        onClick={onPromote}
      >
        Promote
      </button>
      <label>
        Reason for declining
        <input value={why} onChange={(e) => onWhy(e.target.value)} />
      </label>
      <button
        type="button"
        disabled={blocked || why.trim() === ""}
        title={why.trim() === "" ? "Write a reason first." : undefined}
        onClick={onDecline}
      >
        Decline
      </button>
    </div>
  );
}
