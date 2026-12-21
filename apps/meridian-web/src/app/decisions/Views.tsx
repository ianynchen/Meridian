"use client";

import { useEffect, useState } from "react";
import { proposalCount } from "../../lib/domains";
import { createApi } from "../../lib/generated/client";
import { ViewLinks } from "../ViewLinks";

type View = "waits" | "domains";

const LINKS: { view: View; name: string; href: string }[] = [
  { view: "waits", name: "Waits on you", href: "/decisions" },
  { view: "domains", name: "Domains", href: "/decisions/domains" },
];

/** The view links of the Decisions page; Domains shows the open proposals (none, or still
 * loading: no count). */
export function Views({
  current,
  proposals,
}: {
  current: View;
  proposals: number | null;
}) {
  return (
    <ViewLinks
      links={LINKS}
      current={current}
      counts={proposals ? { domains: proposals } : null}
    />
  );
}

/** The number of open proposals, read when the page opens; null while loading and when
 * the read fails (the page shows its own error). */
export function useProposalCount(): number | null {
  const [n, setN] = useState<number | null>(null);
  useEffect(() => {
    createApi()
      .GET("/domains")
      .then(({ data }) => data && setN(proposalCount(data)))
      .catch(() => {});
  }, []);
  return n;
}
