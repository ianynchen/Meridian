"use client";

import { useEffect, useState } from "react";
import type { components } from "@/lib/generated/api";
import { getDocument } from "@/lib/generated/client";
import type { Summary } from "@/lib/projects";

export type Detail = components["schemas"]["DocumentDetail"];

/** Each document of `docs` read in full, by id, as the answers come.
 * shortcut: one full read for each document, to get the brief and the components; put
 * these in the documents list when a page has more documents than it should load.
 * A new `key` reads them again. */
export function useDetails(
  docs: Summary[],
  key: string,
): {
  details: Record<string, Detail>;
  // The ids of the documents whose last read failed.
  failed: Set<string>;
} {
  const [details, setDetails] = useState<Record<string, Detail>>({});
  const [failed, setFailed] = useState<Set<string>>(new Set());
  const ids = docs.map((d) => d.id).join(" ");
  // biome-ignore lint/correctness/useExhaustiveDependencies: a new key reads again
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
  }, [ids, key]);
  return { details, failed };
}

/** A state in its colour: `ok` done, `work` in work, `you` waits on the owner, `none` not
 * started. */
export function Tag({
  kind,
  children,
}: {
  kind: "ok" | "work" | "none" | "you";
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
