"use client";

import { useEffect, useState } from "react";
import type { components } from "@/lib/generated/api";
import { getDocument } from "@/lib/generated/client";
import type { Stage, Summary } from "@/lib/projects";
import { waitingOnYou } from "@/lib/whatNeedsYou";

export type Detail = components["schemas"]["DocumentDetail"];

/** Each document of `docs` read in full, by id, as the answers come.
 * shortcut: one full read for each document, to count its waiting items and to get the
 * brief and the components; put these in the documents list when a page has more
 * documents than it should load. */
export function useDetails(docs: Summary[]): {
  details: Record<string, Detail>;
  // The ids of the documents whose read failed: the pages count them as "not read".
  failed: Set<string>;
} {
  const [details, setDetails] = useState<Record<string, Detail>>({});
  const [failed, setFailed] = useState<Set<string>>(new Set());
  const ids = docs.map((d) => d.id).join(" ");
  useEffect(() => {
    let live = true;
    const fail = (id: string) =>
      live && setFailed((prev) => new Set(prev).add(id));
    for (const id of ids ? ids.split(" ") : [])
      getDocument(id)
        .then(({ data }) => {
          if (!data) fail(id);
          else if (live) setDetails((prev) => ({ ...prev, [id]: data }));
        })
        .catch(() => fail(id));
    return () => {
      live = false;
    };
  }, [ids]);
  return { details, failed };
}

/** What waits on the owner in `docs`: the number of items, the first document that waits,
 * whether a read is still in progress, and how many documents could not be read. */
export function tally(
  docs: Summary[],
  details: Record<string, Detail>,
  failed: Set<string>,
): { waiting: number; first?: Summary; reading: boolean; notRead: number } {
  const counts = docs.map((d) => ({ doc: d, n: waitingIn(details, d.id) }));
  return {
    waiting: counts.reduce((sum, c) => sum + (c.n ?? 0), 0),
    first: counts.find((c) => c.n)?.doc,
    reading: docs.some((d) => !details[d.id] && !failed.has(d.id)),
    notRead: docs.filter((d) => failed.has(d.id)).length,
  };
}

/** " (1 document not read)" when a read failed; "" when none did. */
export function notReadText(count: number): string {
  return count === 0
    ? ""
    : ` (${count} ${count === 1 ? "document" : "documents"} not read)`;
}

/** How many items of the document `id` wait on the owner; null while it is not read. */
export function waitingIn(
  details: Record<string, Detail>,
  id: string,
): number | null {
  const detail = details[id];
  return detail ? waitingOnYou(detail.items).length : null;
}

/** "1 item waits on you" or "3 items wait on you". */
export function waitsText(count: number): string {
  return `${count} ${count === 1 ? "item waits" : "items wait"} on you`;
}

/** A state in its colour: `ok` done, `work` in work, `you` waits on the owner, `none` not
 * started, `nb` not built in Meridian yet. */
export function Tag({
  kind,
  children,
}: {
  kind: Stage["state"] | "you";
  children: React.ReactNode;
}) {
  return <span className={`tag ${kind}`}>{children}</span>;
}

/** The state of a document as a tag: green when ratified, amber for each other state. */
export function StateTag({ doc }: { doc: Summary }) {
  return (
    <>
      <Tag kind={doc.state === "ratified" ? "ok" : "work"}>{doc.state}</Tag>
      {doc.running_run && <Tag kind="work">agent working</Tag>}
    </>
  );
}
