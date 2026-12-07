"use client";

import { useEffect, useId, useRef } from "react";
import type { components } from "@/lib/generated/api";
import { confirmLines } from "@/lib/systems";

type Detail = components["schemas"]["SystemDetailOut"];

/** The confirmation of a scan, in the page as the work queue's: the repos to scan with
 * their reasons, and the repos that stay as they are. */
export function ScanConfirm({
  detail,
  busy,
  onScan,
  onCancel,
}: {
  detail: Detail;
  busy: boolean;
  onScan: () => void;
  onCancel: () => void;
}) {
  const { title, repos, unchanged } = confirmLines(detail);
  const heading = useRef<HTMLHeadingElement>(null);
  const id = useId();
  useEffect(() => heading.current?.focus(), []);
  return (
    <section className="queue-box" aria-labelledby={id}>
      <h3 id={id} ref={heading} tabIndex={-1}>
        {title}
      </h3>
      <p>
        Sextant builds and reads each repo. One repo takes some minutes; they
        run one after the other.
      </p>
      <ul>
        {repos.map((r) => (
          <li key={r.url}>
            <strong>{r.url}</strong>: {r.reason}
          </li>
        ))}
      </ul>
      {unchanged && <p className="sys-meta">{unchanged}</p>}
      <div className="acts">
        <button type="button" disabled={busy} onClick={onScan}>
          Scan now
        </button>
        <button type="button" onClick={onCancel}>
          Cancel
        </button>
      </div>
    </section>
  );
}
