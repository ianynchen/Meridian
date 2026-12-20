"use client";

import Link from "next/link";
import { useEffect, useState } from "react";
import { createApi } from "../../lib/generated/client";

type View = "systems" | "modules" | "repos";
export type Counts = { systems: number; modules: number; repos: number };

const LINKS: { view: View; name: string; href: string }[] = [
  { view: "systems", name: "Systems", href: "/systems" },
  { view: "modules", name: "Modules", href: "/systems/modules" },
  { view: "repos", name: "Repos", href: "/systems/repos" },
];

/** The view links of the Systems part, each with its count (none while the counts load). */
export function Views({
  current,
  counts,
}: {
  current: View;
  counts: Counts | null;
}) {
  return (
    <ul className="views">
      {LINKS.map((l) => (
        <li key={l.view}>
          <Link
            href={l.href}
            aria-current={l.view === current ? "page" : undefined}
          >
            {l.name}
            {counts && (
              <>
                {" "}
                <span className="count">{counts[l.view]}</span>
              </>
            )}
          </Link>
        </li>
      ))}
    </ul>
  );
}

/** The three counts of `Views`, read when the page opens and again when `again` changes
 * (a page changes it after a write); null while loading, and
 * when a read fails (the page shows its own error for its own data). */
export function useViewCounts(again = 0): Counts | null {
  const [counts, setCounts] = useState<Counts | null>(null);
  // biome-ignore lint/correctness/useExhaustiveDependencies: `again` only triggers a new read
  useEffect(() => {
    const api = createApi();
    Promise.all([api.GET("/systems"), api.GET("/modules"), api.GET("/repos")])
      .then(([systems, modules, repos]) => {
        if (systems.data && modules.data && repos.data)
          setCounts({
            systems: systems.data.length,
            modules: modules.data.reduce((n, g) => n + g.modules.length, 0),
            repos: repos.data.repos.length,
          });
      })
      .catch(() => {});
  }, [again]);
  return counts;
}
