"use client";

import { useEffect, useState } from "react";
import { proposalCount } from "../../lib/domains";
import { createApi } from "../../lib/generated/client";
import { ViewLinks } from "../ViewLinks";

type View = "waits" | "all" | "unpinned" | "domains";

const LINKS: { view: View; name: string; href: string }[] = [
  { view: "waits", name: "Waits on you", href: "/decisions" },
  { view: "all", name: "All", href: "/decisions/all" },
  { view: "unpinned", name: "Not pinned", href: "/decisions/unpinned" },
  { view: "domains", name: "Domains", href: "/decisions/domains" },
];

/** The view links of the Decisions page; Waits on you shows the decisions that wait, All
 * the ones in force, Not pinned those of them that name no system, no module and not everything, and
 * Domains the open proposals (none, or still loading: no count). */
export function Views({
  current,
  proposals,
  waits,
  all,
  unpinned,
}: {
  current: View | null;
  proposals: number | null;
  waits: number | null;
  all: number | null;
  unpinned: number | null;
}) {
  return (
    <ViewLinks
      links={LINKS}
      current={current ?? ""}
      counts={{
        ...(waits ? { waits } : {}),
        ...(all ? { all } : {}),
        ...(unpinned ? { unpinned } : {}),
        ...(proposals ? { domains: proposals } : {}),
      }}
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

/** The number of decisions that wait on a person, read when the page opens; null while
 * loading and when the read fails. */
export function useWaitingCount(): number | null {
  const [n, setN] = useState<number | null>(null);
  useEffect(() => {
    createApi()
      .GET("/decisions/waiting")
      .then(({ data }) => data && setN(data.length))
      .catch(() => {});
  }, []);
  return n;
}

/** The number of decisions in force, read when the page opens; null while loading and
 * when the read fails. */
export function useAllCount(): number | null {
  const [n, setN] = useState<number | null>(null);
  useEffect(() => {
    createApi()
      .GET("/decisions/all")
      .then(({ data }) => data && setN(data.length))
      .catch(() => {});
  }, []);
  return n;
}

/** The number of decisions that name no system or module and are not for everything, read when
 * the page opens; null while loading and when the read fails. */
export function useUnpinnedCount(): number | null {
  const [n, setN] = useState<number | null>(null);
  useEffect(() => {
    createApi()
      .GET("/decisions/unpinned")
      .then(({ data }) => data && setN(data.rows.length))
      .catch(() => {});
  }, []);
  return n;
}
