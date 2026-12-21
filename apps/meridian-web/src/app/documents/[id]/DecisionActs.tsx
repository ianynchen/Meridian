import Link from "next/link";
import type { components } from "@/lib/generated/api";

type Decision = components["schemas"]["DecisionOut"];

/** What a waiting decision shows on the document page: no act. The decision is reviewed (promoted or
 * declined) on the Decisions page, so this is a link to it, or, while its domain is a proposal that
 * nobody has answered, the line that says so and the link to Domains. */
export function DecisionActs({
  decision,
}: {
  decision: Pick<Decision, "domain_open" | "proposed_domain">;
}) {
  if (decision.domain_open)
    return (
      <p>
        Waits for the domain <code>{decision.proposed_domain}</code>.{" "}
        <Link href="/decisions/domains">Open Domains</Link>
      </p>
    );
  return (
    <p>
      <Link href="/decisions">Review in Decisions</Link>
    </p>
  );
}
